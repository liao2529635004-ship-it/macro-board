"""Daily observations for rate-risk monitoring. Rates are in percent, not fractions."""
import csv
import datetime as dt
import io
import math
import re
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import requests

_ASIA = ZoneInfo('Asia/Hong_Kong')
_NY = ZoneInfo('America/New_York')
_SYMBOLS = ('us2y', 'hibor', 'cnh', 'ixic', 'spx', 'csi', 'hstech')
_HKMA = 'https://api.hkma.gov.hk/public/market-data-and-statistics/'
_TREASURY = 'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/'
_BOUNDS = {'us2y': (-5, 40), 'hibor': (-5, 50), 'cnh': (1, 20)}
_HEAD = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36'}


def _fetch(url):
    r = requests.get(url, timeout=(3.5, 6), headers=_HEAD)
    r.raise_for_status()
    return r


def _limit(symbol, now):
    # Only accept completed daily bars. Allow time for HK's closing auction.
    local = now.astimezone(_ASIA if symbol in ('csi', 'hstech', 'hibor') else _NY)
    close = {'csi': (15, 5), 'hstech': (16, 12), 'hibor': (11, 15),
             'us2y': (15, 30), 'cnh': (17, 5)}.get(symbol, (16, 5))
    day = local.date() - dt.timedelta(days=int(local.time() < dt.time(*close)))
    while day.weekday() > 4:
        day -= dt.timedelta(days=1)
    return day


def _series(symbol, end, pairs, name, url):
    values = {}
    lo, hi = _BOUNDS.get(symbol, (1, 1000000))
    for date, raw in pairs:
        if raw is None or raw in ('', '.', 'N/A', '--'):
            continue
        day = dt.date.fromisoformat(date)
        if day > end or day.weekday() > 4:
            continue
        value = float(str(raw).replace(',', ''))
        if not math.isfinite(value) or not lo < value < hi:
            raise ValueError('Outside range')
        if date in values and values[date] != value:
            raise ValueError('Inconsistent dates')
        values[date] = value
    if len(values) < 10:
        raise ValueError('Insufficient daily history')
    return {'rows': [[k, values[k]] for k in sorted(values)[-45:]], 'url': url, 'name': name}


def _mdy(value):
    return dt.datetime.strptime(value, '%m/%d/%Y').date().isoformat()


def _treasury(sym, end):
    pairs = []
    for year in (end.year, end.year - 1):
        url = (_TREASURY + f'daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve'
               f'&field_tdr_date_value={year}&page&_format=csv')
        r = _fetch(url)
        rows = csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')))
        pairs.extend((_mdy(x['Date']), x['2 Yr']) for x in rows)
        if len(pairs) >= 45:
            break
    link = _TREASURY + 'TextView?type=daily_treasury_yield_curve&field_tdr_date_value=' + str(end.year)
    return _series(sym, end, pairs, '美国财政部', link)


def _fred(sym, end):
    series = {'us2y': 'DGS2', 'ixic': 'NASDAQCOM', 'spx': 'SP500'}[sym]
    url = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=' + series
    rows = csv.reader(io.StringIO(_fetch(url).content.decode('utf-8-sig')))
    if next(rows)[1] != series:
        raise ValueError('Incorrect series')
    return _series(sym, end, list(rows)[-60:], '美联储 FRED', 'https://fred.stlouisfed.org/series/' + series)


def _hkma(sym, end, bulletin=False):
    if bulletin:
        path = 'monthly-statistical-bulletin/er-ir/hk-interbank-ir-daily?segment=hibor.fixing&pagesize=45'
        date, rate = 'end_of_day', 'ir_1m'
    else:
        path = 'daily-monetary-statistics/daily-figures-interbank-liquidity?pagesize=45'
        date, rate = 'end_of_date', 'hibor_fixing_1m'
    url = _HKMA + path
    records = _fetch(url).json()['result']['records']
    return _series(sym, end, ((r[date], r[rate]) for r in records), '香港金管局 · 1M 定盘', url)


def _nasdaq(sym, end):
    start = end - dt.timedelta(days=68)
    url = f'https://api.nasdaq.com/api/quote/comp/historical?assetclass=index&fromdate={start}&limit=55'
    data = _fetch(url).json()['data']
    if data['symbol'].upper() != 'COMP':
        raise ValueError('Not Nasdaq Composite')
    rows = ((_mdy(x['date']), x['close']) for x in data['tradesTable']['rows'])
    return _series(sym, end, rows, '纳斯达克', 'https://www.nasdaq.com/market-activity/index/comp/historical')


def _tencent(sym, end):
    code = {'ixic': 'us.IXIC', 'spx': 'us.INX', 'csi': 'sh000300', 'hstech': 'hkHSTECH'}[sym]
    url = f'https://web.ifzq.gtimg.cn/appstock/app/kline/kline?param={code},day,,,45,'
    rows = _fetch(url).json()['data'][code]['day']
    return _series(sym, end, ((x[0], x[2]) for x in rows), '腾讯证券', url)


def _sina(sym, end):
    url = 'https://vip.stock.finance.sina.com.cn/forex/api/jsonp.php/var%20x=/NewForexService.getDayKLine?symbol=fx_susdcnh'
    # Sina FX daily bars contain date, open, low, high, close.
    rows = re.findall(r'(\d{4}-\d{2}-\d{2}),([\d.]+),([\d.]+),([\d.]+),([\d.]+)', _fetch(url).text)
    pairs = [(d, c) for d, o, l, h, c in rows[-60:] if float(l) <= float(c) <= float(h)]
    return _series(sym, end, pairs, '新浪外汇', 'https://finance.sina.com.cn/money/forex/hq/USDCNH.shtml')


def _em(sym, end):
    secid = {'cnh': '133.USDCNH', 'hstech': '124.HSTECH', 'spx': '100.SPX', 'csi': '1.000300'}[sym]
    url = ('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=' + secid
           + '&klt=101&fqt=0&lmt=45&end=20500000&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56')
    data = _fetch(url).json()['data']
    if data['code'] != secid.split('.')[1]:
        raise ValueError('Wrong instrument')
    rows = (x.split(',') for x in data['klines'])
    return _series(sym, end, ((x[0], x[2]) for x in rows), '东方财富', url)


def _one(sym, now):
    end = _limit(sym, now)
    providers = {
        'us2y': (_treasury, _fred),
        'hibor': (_hkma, lambda s, d: _hkma(s, d, True)),
        'cnh': (_sina, _em),
        'ixic': (_nasdaq, _tencent, _fred),
        'spx': (_tencent, _em, _fred),
        'csi': (_tencent, _em),
        'hstech': (_tencent, _em)
    }
    best = None
    for fetch in providers[sym]:
        try:
            series = fetch(sym, end)
        except Exception:
            continue
        if best is None or series['rows'][-1][0] > best['rows'][-1][0]:
            best = series
        if best['rows'][-1][0] == end.isoformat() or sym == 'hibor':
            break
    # Do not silently supply old monthly snapshots during a data outage.
    if best and (end - dt.date.fromisoformat(best['rows'][-1][0])).days <= 6:
        return best
    return None


def markets(now=None):
    """Missing or stale series are omitted. Every series has its own actual observation dates."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        raise ValueError('now must include a timezone')
    with ThreadPoolExecutor(max_workers=7) as pool:
        replies = list(pool.map(lambda sym: _one(sym, now), _SYMBOLS))
    return {symbol: series for symbol, series in zip(_SYMBOLS, replies) if series}


if __name__ == '__main__':
    for key, data in markets().items():
        print(key, data['name'], len(data['rows']), data['rows'][-2:])
