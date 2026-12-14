"""Estimate daily net ETF subscriptions for the seven baskets used in the A-share flow study."""
import concurrent.futures as cf
import fcntl
import datetime as dt
import io
import json
import math
import os
import sys
import re
import tempfile
from pathlib import Path

import pandas as pd
import requests

# Fixed cohort from the 2026-12-01 fund-by-fund study. Codes followed by listing dates.
COHORT = {
    "沪深300": (
        "159300:20240605 159330:20240819 159393:20250310 159673:20230717 159919:20120528 "
        "159925:20130411 510300:20120528 510310:20130325 510320:20250425 510330:20130116 "
        "510350:20190816 510360:20150909 510370:20201027 510380:20180207 510390:20180126 "
        "515130:20200511 515310:20191225 515330:20191226 515350:20200207 515360:20191101 "
        "515380:20200323 515390:20200110 515660:20191224 561930:20240920 563520:20241118 "
    ),
    "中证500": (
        "159337:20240920 159500:20250829 159820:20200824 159922:20130315 159935:20140121 "
        "159968:20191031 159982:20200220 510500:20130315 510510:20130524 510530:20200103 "
        "510550:20190116 510560:20150703 510570:20200812 510580:20150914 510590:20180504 "
        "512500:20150529 512510:20150612 515190:20200527 515530:20201109 515550:20191225 "
        "561350:20210901 563750:20251030 "
    ),
    "中证1000": (
        "159629:20220803 159633:20220804 159845:20210331 512100:20161104 516300:20210324 "
        "560010:20220804 560110:20220808 "
    ),
    "上证50": (
        "510050:20050223 510100:20191009 510190:20110110 510600:20180920 510680:20151215 "
        "510710:20150615 510800:20180115 510850:20190306 510950:20240510 530000:20240913 "
        "530050:20241204 "
    ),
    "上证综指": (
        "510140:20260703 510210:20110325 510760:20200909 510910:20260603 510980:20231201 "
        "530060:20260210 "
    ),
    "创业板指": (
        "159205:20250612 159247:20260202 159808:20200904 159810:20200710 159821:20201029 "
        "159908:20181210 159915:20111209 159948:20160531 159952:20170519 159956:20180307 "
        "159957:20180104 159958:20180119 159964:20190419 159971:20190702 159977:20190927 "
    ),
    "科创50": (
        "588000:20201116 588040:20250414 588050:20201116 588060:20210729 588080:20201116 "
        "588090:20201116 588150:20211220 588180:20210701 588280:20211029 588720:20250415 "
        "588840:20250310 588870:20250127 588940:20250603 588950:20250124 589150:20260106 "
        "589360:20260626 589850:20250811 "
    ),
}
GROUPS = {name: [item.split(':')[0] for item in values.split()] for name, values in COHORT.items()}
LISTED = dict(item.split(':') for values in COHORT.values() for item in values.split())
CACHE = Path(__file__).with_name('etf_flow_daily_cache.json')
START = '20260529'  # prior-session anchor for the first displayed day (2026-06-01)
SH_PAGE = 'https://www.sse.com.cn/market/funddata/volumn/etfvolumn/'
SZ_PAGE = 'https://www.szse.cn/market/fund/volume/etf/index.html'
PRICE_PAGE = 'https://tushare.pro/document/2?doc_id=127'
HEADERS = {'User-Agent': 'Mozilla/5.0'}


def _token():
    return os.environ['TUSHARE_TOKEN'].strip()


def _tushare(api, params, fields):
    r = requests.post('https://api.tushare.pro', json={
        'api_name': api, 'token': _token(), 'params': params, 'fields': fields,
    }, timeout=12)
    r.raise_for_status()
    j = r.json()
    if j.get('code') != 0 or j.get('data') is None:
        raise ValueError(api + '未返回有效数据')
    data = j['data']
    return [dict(zip(data['fields'], row)) for row in data['items']]


# Exact 100% benchmarks observed in the initial exchange-verified basket, including aliases.
BENCHMARKS = {
    '沪深300': ('沪深300指数',), '中证500': ('中证500指数', '中证小盘500指数'),
    '中证1000': ('中证1000指数',), '上证50': ('上证50指数', '上海证券交易所50成份指数'),
    '上证综指': ('上证综合指数', '上海证券交易所综合指数'),
    '创业板指': ('创业板指数', '创业板指数P'), '科创50': ('上证科创板50成份指数',),
}


def _membership(cache):
    additions = cache.setdefault('additions', {})
    exits = cache.setdefault('exits', {})
    try:
        active = _tushare('fund_basic', {'market':'E', 'status':'L'},
                          'ts_code,name,benchmark,fund_type,invest_type,list_date')
        closed = _tushare('fund_basic', {'market':'E', 'status':'D'}, 'ts_code,delist_date')
        if not active or not closed:
            raise ValueError('上市或退市清单缺失')
        exact = {text+ending: name for name, aliases in BENCHMARKS.items()
                 for text in aliases for ending in ('×100%', '收益率×100%')}
        for row in active:
            code = row['ts_code'][:6]
            date, name = row['list_date'] or '', row['name'] or ''
            group = exact.get(row['benchmark'])
            if (code not in LISTED and date > '20261201' and re.fullmatch(r'\d{8}',date)
                and row['fund_type'] == '股票型' and row['invest_type'] == '被动指数型'
                and name.endswith('ETF') and not re.search('增强|策略|联接|杠杆|反向',name)
                and group and row['ts_code'].endswith(('.SH', '.SZ'))):
                additions[code] = [group,date]
        for row in closed:
            code, date = row['ts_code'][:6], row['delist_date']
            if (code in LISTED or code in additions) and date:
                exits[code] = date
    except Exception as exc:
        print('ETF产品清单沿用已核范围：', type(exc).__name__)


def _cohort(cache):
    groups = {name:list(codes) for name,codes in GROUPS.items()}
    listed = LISTED.copy()
    for code,(name,date) in cache.get('additions',{}).items():
        groups[name].append(code)
        listed[code] = date
    return groups,listed


def _retrieve(day, source, listed):
    iso = dt.datetime.strptime(day, '%Y%m%d').date().isoformat()
    if source == 'sh':
        r = requests.get('https://query.sse.com.cn/commonQuery.do', params={
            'isPagination': 'true', 'pageHelp.pageSize': 10000, 'pageHelp.pageNo': 1,
            'pageHelp.beginPage': 1, 'pageHelp.endPage': 1, 'pageHelp.cacheSize': 1,
            'sqlId': 'COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L', 'STAT_DATE': iso,
        }, headers={**HEADERS, 'Referer': SH_PAGE}, timeout=12)
        r.raise_for_status()
        raw = [(row['SEC_CODE'], round(float(row['TOT_VOL']) * 10000))
               for row in r.json()['result'] if row['STAT_DATE'] == iso and row['SEC_CODE'] in listed]
    elif source == 'sz':
        r = requests.get('https://www.szse.cn/api/report/ShowReport', params={
            'SHOWTYPE': 'xlsx', 'CATALOGID': 'scsj_fund_jjgm', 'TABKEY': 'tab1',
            'txtStart': iso, 'txtEnd': iso, 'jjlb': 'ETF',
        }, headers={**HEADERS, 'Referer': SZ_PAGE}, timeout=15)
        r.raise_for_status()
        frame = pd.read_excel(io.BytesIO(r.content), dtype={'基金代码': str})
        raw = [(code, int(float(str(count).replace(',', '')))) for code, count, date in
               zip(frame['基金代码'], frame['基金规模(份)'], frame['日期'])
               if code in listed and str(date)[:10] == iso]
    else:
        rows = _tushare('fund_daily', {'trade_date': day}, 'ts_code,trade_date,pre_close,close')
        raw = [(row['ts_code'][:6], [float(row['close']), float(row['pre_close'])]) for row in rows
               if row['trade_date'] == day and row['ts_code'][:6] in listed and row['close'] and row['pre_close']]
    values = dict(raw)
    if len(values) != len(raw):
        raise ValueError('重复基金记录')
    for item in values.values():
        nums = item if isinstance(item, list) else [item]
        if not all(math.isfinite(n) and n > 0 for n in nums):
            raise ValueError('份额或价格无效')
    return values


def _expected(day, source, listed, exits):
    return {code for code,date in listed.items() if date <= day < exits.get(code,"99999999") and (
        source == 'price' or (source == 'sz') == code.startswith('1'))}


def _write(cache):
    with tempfile.NamedTemporaryFile(mode='w', dir=CACHE.parent, delete=False) as f:
        try:
            json.dump(cache, f, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            Path(f.name).unlink(missing_ok=True)
            raise
    os.replace(f.name, CACHE)


def _split_records(year, listed):
    url = 'https://fund.eastmoney.com/Data/funddataIndex_Interface.aspx'
    events = {}
    page = pages = 1
    while page <= pages:
        r = requests.get(url, params={'dt':'9', 'page':page, 'rank':'FSRQ', 'sort':'desc',
                                      'gs':'', 'ftype':'指数型-股票', 'year':year}, timeout=10)
        r.raise_for_status()
        header = re.search(r'var pageinfo\s*=\s*(\[[^;]+\])', r.text)
        rows = re.search(r'var jjcf_data\s*=\s*(\[.*?\]);?', r.text)
        if not header or not rows:
            raise ValueError('拆分清单未返回')
        pages = int(json.loads(header[1])[0])
        data = json.JSONDecoder().raw_decode(r.text[rows.start(1):])[0]
        for code, _, date, _, ratio, *_ in data:
            if code in listed and date[:4] == str(year) and float(ratio) > 0:
                events.setdefault(date.replace('-', ''), {})[code] = float(ratio)
        page += 1
    return events


def _refresh(cache):
    now = dt.datetime.now()
    today = now.strftime('%Y%m%d')
    if os.getenv('TUSHARE_TOKEN', '').strip():
        try:
            calendar = _tushare('trade_cal', {'exchange':'SSE', 'start_date':START, 'end_date':today,
                                             'is_open':'1'}, 'cal_date')
            days = sorted({row['cal_date'] for row in calendar})
            if not days or days[0] != START or not set(cache['dates']).issubset(days):
                raise ValueError('交易日历覆盖不足')
            cache['dates'] = days
        except Exception as exc:
            if not cache['dates']:
                raise
            print('ETF资金日历沿用已有交易日期：', type(exc).__name__)
    days = cache['dates']
    if os.getenv('TUSHARE_TOKEN', '').strip():
        _membership(cache)
    _, listed = _cohort(cache)
    splits = cache.setdefault('splits', {})
    splits.setdefault('20260727', {})['588940'] = 2.0  # 富国基金 2026-07-28 拆分结果公告
    years = {int(today[:4])}
    # Backfill missing historical years once and recheck the current year each run.
    seen = set(cache.get('splitYears', []))
    years.update(set(range(int(START[:4]), int(today[:4]))) - seen)
    for year in sorted(years):
        try:
            for date, values in _split_records(year, listed).items():
                splits.setdefault(date, {}).update(values)
            seen.add(year)
        except Exception as exc:
            print('ETF拆分沿用已核记录：', type(exc).__name__)
    cache['splitYears'] = sorted(seen)
    pending = []
    for day in days:
        row = cache['raw'].setdefault(day, {})
        if day == today and now.hour < 15:
            continue
        sources = ['sh', 'sz']
        if os.getenv('TUSHARE_TOKEN', '').strip():
            sources.append('price')
        for source in sources:
            expected = _expected(day, source, listed, cache['exits'])
            missing = not expected.issubset(row.get(source, {}))
            # Recheck recently published days for exchange corrections.
            if missing or day in days[-3:]:
                pending.append((day, source))

    def fetch(job):
        day, source = job
        try:
            return day, source, _retrieve(day, source, listed)
        except Exception as exc:
            print('ETF资金历史', day, source, type(exc).__name__, flush=True)
            return day, source, {}
    # Keep retries possible on the next refresh, and never replace complete rows with partial ones.
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        for i,(day,source,new) in enumerate(pool.map(fetch,pending),1):
            current = cache['raw'][day].get(source, {})
            if new and set(current).issubset(new):
                cache['raw'][day][source] = new
            if i % 40 == 0:
                _write(cache)
    _write(cache)
    return cache


def _assemble(cache):
    groups,listed = _cohort(cache)
    exits = cache.get('exits', {})
    rows = {}
    latest = None
    # Convert the exchange-traded price on a split record date to the closing share units.
    # Some funds start trading at the new quotation on the following session.
    splits = cache.get('splits', {})
    bases = {}
    for prev, day in zip(cache['dates'], cache['dates'][1:]):
        for c, factor in splits.get(day, {}).items():
            old = cache['raw'].get(prev, {}).get('price', {}).get(c)
            new = cache['raw'].get(day, {}).get('price', {}).get(c)
            if not old or not new:
                bases[day, c] = None
            elif math.isclose(new[1], old[0] / factor, abs_tol=.0011):
                bases[day, c] = 1.
            elif math.isclose(new[1], old[0], abs_tol=.0011):
                bases[day, c] = factor
            else:
                bases[day, c] = None
    for prev, day in zip(cache['dates'], cache['dates'][1:]):
        a = cache['raw'].get(prev, {})
        b = cache['raw'].get(day, {})
        amounts = {}
        coverage = {}
        for name, codes in groups.items():
            # First listing-day creation is outside the secondary-market comparison window.
            eligible = [c for c in codes if listed[c] <= prev and day < exits.get(c, '99999999')]
            flows = []
            for c in eligible:
                source = 'sz' if c.startswith('1') else 'sh'
                q0, q1 = a.get(source, {}).get(c), b.get(source, {}).get(c)
                p0, p1 = a.get('price', {}).get(c), b.get('price', {}).get(c)
                if None in (q0,q1,p0,p1):
                    continue
                base0, base1 = bases.get((prev,c),1.), bases.get((day,c),1.)
                if not base0 or not base1:
                    continue
                ratio = splits.get(day, {}).get(c, 1.)
                previous = p0[0] / (base0 * ratio)
                close = p1[0] / base1
                reference = p1[1] / base1
                # Quarantine unexplained breaks instead of recording a denomination change as flow.
                if abs(reference/previous - 1) > .10 or abs(close/reference - 1) > .22:
                    continue
                flows.append((q1-q0*ratio)*(previous+close)/2e8)
            coverage[name] = [len(flows), len(eligible)]
            amounts[name] = round(math.fsum(flows), 8) if eligible and len(flows)==len(eligible) else None
        complete = all(value is not None for value in amounts.values())
        total = round(math.fsum(amounts.values()),8) if complete else None
        iso = dt.datetime.strptime(day,'%Y%m%d').date().isoformat()
        rows[iso] = {'total':total, 'groups':amounts, 'coverage':coverage}
        if complete:
            latest = iso
    return {'groups':list(GROUPS), 'days':rows, 'sources':[
        ['上交所 · ETF基金规模（总份额）', SH_PAGE],
        ['深交所 · ETF规模（基金份额）', SZ_PAGE],
        ['新浪财经 · ETF 日收盘价', 'https://finance.sina.com.cn/fund/quotes/510300/bc.shtml'],
        ['腾讯财经 · ETF 日收盘价', 'https://gu.qq.com/sh510300'],
        ['Tushare · 历史收盘价', PRICE_PAGE],
        ['Tushare · 基金基本信息', 'https://tushare.pro/document/2?doc_id=19'],
        ['天天基金 · 基金份额拆分记录', 'https://fund.eastmoney.com/data/fundchaifen.html'],
    ], 'asof':latest, 'cohortAsOf':'2026-12-01', 'initialUniverse':len(LISTED),
        'universe':sum(date <= cache['dates'][-1] < exits.get(c,'99999999')
                                   for c,date in listed.items())}


def build():
    # launchd jobs and manual refreshes can run concurrently. Each manual staging directory
    # has its own cache; serialize the read/merge/replace sequence within each directory.
    prior_file = CACHE.with_name('astock_data.json')
    prior = json.loads(prior_file.read_text(encoding='utf-8')).get('宽基ETF资金流向', {}) if prior_file.exists() else {}
    with open(CACHE.with_suffix('.lock'), 'a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        cache = json.loads(CACHE.read_text()) if CACHE.exists() else {'dates':[], 'raw':{}}
        if not os.getenv('TUSHARE_TOKEN', '').strip():
            from public_prices import update
            try:
                update(cache, sys.modules[__name__])
            except (ValueError, KeyError, TypeError, requests.RequestException) as error:
                print('ETF 日行情更新异常', type(error).__name__)
        result = _assemble(_refresh(cache))
        if prior.get('asof', '') > (result.get('asof') or ''):
            return prior
        return result
