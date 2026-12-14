"""One refresh, one snapshot per source. No live quotes are served from disk."""
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
import time
import pandas as pd
import akshare as ak

CORE=('sh000300','sh000001','sz399001','sh000852')
FIELDS=['open','high','low','close','amount']
ROOT=Path(__file__).resolve().parent


def merge_bars(old,new):
    # Always replace the entire overlap (even the most recent partial trading day).
    if len(new)<10 or new.date.duplicated().any() or not new.date.is_monotonic_increasing:
        raise ValueError('missing or duplicate quotes')
    left=old[old.date>=new.date.iloc[0]]
    if len(left)<5 or not left.date.isin(new.date).all():
        raise ValueError('missing overlap')
    anchor=left.iloc[:-1].set_index('date')[FIELDS]
    incoming=new.set_index('date').loc[anchor.index,FIELDS]
    if not ((anchor==incoming)|(anchor.isna() & incoming.isna())).all().all():
        raise ValueError('history revised')
    return pd.concat([old[old.date<new.date.iloc[0]],new],ignore_index=True)


def index_quotes(symbol,today):
    path=ROOT/('tx_daily_'+symbol+'.pkl')
    end=today.strftime('%Y%m%d')
    if symbol not in CORE:
        # These four supplementary indices only feed the 120-day strip and two weekly returns.
        recent=ak.stock_zh_index_daily_tx(symbol=symbol,start_date=(today-dt.timedelta(days=370)).strftime('%Y%m%d'),end_date=end)
        if len(recent)>=120:
            return recent
        return ak.stock_zh_index_daily_tx(symbol=symbol)
    cached=None
    merged=None
    if path.is_file():
        try:
            candidate=pd.read_pickle(path)
            if (len(candidate)<1500 or candidate.attrs.get('symbol')!=symbol
                    or not candidate.date.is_monotonic_increasing or candidate.date.duplicated().any()
                    or candidate.date.iloc[-1]>today or not set(FIELDS).issubset(candidate.columns)):
                raise ValueError('invalid base')
            cached=candidate
            since=(cached.date.iloc[-1]-dt.timedelta(days=60)).strftime('%Y%m%d')
            delta=ak.stock_zh_index_daily_tx(symbol=symbol,start_date=since,end_date=end)
            merged=merge_bars(cached,delta)
        except Exception as exc:
            print('[perf] full reload',symbol,type(exc).__name__,flush=True)
    if merged is None:
        merged=ak.stock_zh_index_daily_tx(symbol=symbol)
        if cached is not None and len(cached) and cached.attrs.get('symbol')==symbol:
            if merged.empty or merged.date.max()<cached.date.max() or merged.date.min()>cached.date.min():
                raise ValueError('history regressed')
    # Partition only by confirmed raw data; never write the later intraday overlay.
    if len(merged)>1500 and merged.date.is_monotonic_increasing and not merged.date.duplicated().any():
        merged.attrs['symbol']=symbol
        with tempfile.NamedTemporaryFile(dir=ROOT,delete=False) as f:
            merged.to_pickle(f)
        os.replace(f.name,path)
    return merged


def module_build(name,**kwargs):
    from importlib import import_module
    return import_module(name).build(**kwargs)


def timed(name,fn,*args,**kwargs):
    t=time.perf_counter()
    try:
        return fn(*args,**kwargs)
    finally:
        print(f'[perf] {name} {time.perf_counter()-t:.1f}s',flush=True)


def industry_history(names,start,end):
    def get(name):
        try:
            frame=ak.stock_board_industry_index_ths(symbol=name,start_date=start,end_date=end)
            if len(frame)>0:
                return frame
        except Exception:
            pass
        return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        frames=dict(zip(names,pool.map(get,names)))
    for key in names:
        if frames[key] is None:
            frames[key]=get(key)
    return frames


class Collection:
    def __init__(self,industries):
        import weekly
        self.started=time.perf_counter()
        self.today=dt.date.today()
        self.main=ThreadPoolExecutor(max_workers=6)
        self.tx=ThreadPoolExecutor(max_workers=4)
        self.rates=ThreadPoolExecutor(max_workers=3)
        self.quotes={s:self.tx.submit(timed,s,index_quotes,s,self.today) for s in (*CORE,*weekly.EXTRA_IDX.values())}
        self.industry=self.main.submit(timed,'THS',industry_history,industries,
            (self.today-dt.timedelta(days=140)).strftime('%Y%m%d'),self.today.strftime('%Y%m%d'))
        self.sectors=self.main.submit(timed,'SW',module_build,'sector_val')
        self.valuations=self.main.submit(timed,'valuations',self.valuation)
        self.etfs=self.main.submit(timed,'ETF',module_build,'etf_flow_history')
        self.premiums=self.main.submit(timed,'premiums',module_build,'etf_premium')
        self.margin=self.main.submit(timed,'margin',module_build,'margin_history')
        self.sse=self.main.submit(timed,'SSE',ak.stock_margin_sse,start_date='20150101',end_date=self.today.strftime('%Y%m%d'))
        self.fred={sid:self.rates.submit(timed,sid,self.rate,sid) for sid in weekly.FRED_IDS.values()}
        self.macro={fn:self.main.submit(fn) for fn in (
            ak.macro_china_ppi,ak.macro_china_cpi,ak.macro_china_pmi,ak.macro_china_money_supply,
            ak.macro_china_new_financial_credit,ak.macro_china_shrzgm,ak.macro_china_lpr,
            ak.macro_china_reserve_requirement_ratio,ak.stock_market_activity_legu)}
        self.bonds=self.main.submit(timed,'bonds',ak.bond_china_yield,
            start_date=(self.today-dt.timedelta(days=45)).strftime('%Y%m%d'),end_date=self.today.strftime('%Y%m%d'))

    def valuation(self):
        return module_build('valuation_hist',sector_future=self.sectors)

    def rate(self,sid):
        import weekly
        # Weekly returns and daily signals share actual observation dates. T+1 applies only to signals.
        full=sid in ('DGS2','DFII10')
        start=None if full else (self.today-dt.timedelta(days=100)).isoformat()
        for attempt in range(3):
            try:
                s=weekly._fred(sid,start)
                if s.empty or not s.index.is_monotonic_increasing or (full and len(s)<2500):
                    raise ValueError('Incomplete FRED history')
                return s
            except Exception:
                if attempt==2:
                    raise
                time.sleep(1+attempt)

    def index(self,symbol):
        return self.quotes[symbol].result().copy()

    def economic(self,fn):
        return self.macro[fn].result().copy()

    def finish(self):
        for pool in (self.main,self.tx,self.rates):
            pool.shutdown()
        print(f'[perf] A-share pipeline {time.perf_counter()-self.started:.1f}s',flush=True)
