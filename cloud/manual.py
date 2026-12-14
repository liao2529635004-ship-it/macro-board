"""Manual refresh: keep live index estimates separate from final daily observations."""
import datetime as dt
import json
from pathlib import Path
import re

SYMS = ['sh000001', 'sz399001', 'sh000300', 'sh000852', 'sh000016', 'sh000905']


def fetch_quotes(now):
    import requests
    for host in ['qt.gtimg.cn', 'web.sqt.gtimg.cn']:
        try:
            r = requests.get('https://' + host + '/q=' + ','.join(SYMS), timeout=9)
            r.raise_for_status()
            quotes = {}
            for symbol, body in re.findall(r'v_((?:sh|sz)\d{6})="([^"]+)"', r.content.decode('gbk')):
                fields = body.split('~')
                if fields[2] != symbol[2:]:
                    continue
                stamp = dt.datetime.strptime(fields[30], '%Y%m%d%H%M%S')
                if stamp.date() != now.date() or not dt.time(9, 30) <= stamp.time() < dt.time(15):
                    continue
                price, prior, opening, high, low = [float(fields[i]) for i in (3, 4, 5, 33, 34)]
                if 0 < low <= price <= high and prior > 0 and low <= opening <= high:
                    quotes[symbol] = dict(close=price, pc=prior, open=opening, high=high, low=low,
                                          stamp=stamp.isoformat(sep=' '))
            if set(quotes) == set(SYMS):
                return quotes
        except Exception as exc:
            print('Intraday source not available:', type(exc).__name__)
    return {}


def enable(work, quotes):
    path = work / 'astock_fetch.py'
    code = path.read_text()
    anchor = '    d["_src"]=src'
    size = '_d=_plan.index(_sym);'
    if size not in code:
        size = '_d=ak.stock_zh_index_daily_tx(symbol=_sym);'
    if code.count(anchor) != 1 or code.count(size) != 1:
        raise ValueError('Unexpected collector version')
    (work / 'preview.json').write_text(json.dumps(quotes))
    code = code.replace('_RT=_sina_rt()', '_RT=json.load(open("preview.json"))')
    code = code.replace(anchor, '''    rt=_RT[sym]
    day=rt['stamp'][:10]
    d=d[pd.to_datetime(d['date']) < pd.Timestamp(day)].copy()
    if abs(float(d['close'].iloc[-1])-rt['pc'])>0.05:
        raise ValueError('Intraday price does not match previous close')
    row={'date':day, **{k:rt[k] for k in ('open','high','low','close')}}
    d=pd.concat([d,pd.DataFrame([row])],ignore_index=True)
    src+=' + 腾讯盘中试算 '+rt['stamp']
    d["_src"]=src''')
    code = code.replace(size, '_d=idx_daily(_sym);')
    path.write_text(code)


def prepare_manual(work, now):
    if now.weekday() < 5 and dt.time(9, 30) <= now.time() < dt.time(15):
        quotes = fetch_quotes(now)
        if quotes:
            enable(work, quotes)


def check(data, previous):
    month=data.get('宏观', {}).get('社融最新观测月')
    credit=data.get('判断', {}).get('信用轴')
    current=data.get('计算', {}).get('市场活跃度', {})
    old=previous.get('计算', {}).get('市场活跃度', {})
    if not month or month < previous.get('宏观', {}).get('社融最新观测月','') or credit not in ('扩张','收缩'):
        raise ValueError('Credit data missing or older than the last report')
    if not current.get('统计时间') or current['统计时间'] < old.get('统计时间', ''):
        raise ValueError('Market breadth missing or older than the last report')
    if current['上涨家数'] + current['下跌家数'] < 100:
        raise ValueError('Market breadth incomplete')
