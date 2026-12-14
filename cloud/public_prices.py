"""Backfill ETF closes from unadjusted daily bars when no Tushare key is configured."""
import datetime as dt
import math
from concurrent.futures import ThreadPoolExecutor
import time
import requests

SINA = 'https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData'
ENDPOINT = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'


def closes(symbol):
    for attempt in range(3):
        try:
            if attempt != 1:
                result = requests.get(SINA, params={'symbol': symbol, 'scale': 240,
                                                    'ma': 'no', 'datalen': 160}, timeout=12)
                result.raise_for_status()
                pairs = [(row['day'], row['close']) for row in result.json()]
            else:
                result = requests.get(ENDPOINT, params={'param': symbol + ',day,,,160,'}, timeout=12)
                result.raise_for_status()
                pairs = [(row[0], row[2]) for row in result.json()['data'][symbol]['day']]
            bars = {dt.date.fromisoformat(day).strftime('%Y%m%d'): float(price) for day, price in pairs}
            if not bars or not all(math.isfinite(x) and x > 0 for x in bars.values()):
                raise ValueError('Invalid price series')
            return bars
        except (ValueError, KeyError, TypeError, requests.RequestException):
            if attempt == 2:
                raise
            time.sleep(2 + attempt)


def update(cache, etf):
    now = dt.datetime.now()
    today = now.strftime('%Y%m%d')
    days = cache['dates']
    bars = closes('sh000300')
    if days[-1] < min(bars):
        raise ValueError('Calendar no longer overlaps cached history')
    days.extend(sorted(day for day in bars if days[-1] < day <= today))
    raw = cache['raw']
    _, listed = etf._cohort(cache)
    needed = {}
    for prev, day in zip(days, days[1:]):
        record = raw.setdefault(day, {})
        if day == today and now.hour < 15:
            continue
        expected = etf._expected(day, 'price', listed, cache['exits'])
        for code in expected.difference(record.get('price', {})):
            needed.setdefault(code, []).append((prev, day))

    def collect(code):
        try:
            return code, closes(('sz' if code.startswith('1') else 'sh') + code)
        except (ValueError, KeyError, TypeError, requests.RequestException):
            return code, {}

    with ThreadPoolExecutor(max_workers=5) as pool:
        for code, prices in pool.map(collect, needed):
            for prev, day in needed[code]:
                if prev in prices and day in prices:
                    raw[day].setdefault('price', {})[code] = [prices[day], prices[prev]]
