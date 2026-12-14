"""Fetch the US index strip for the A-share page, independent of the separate US report."""
from concurrent.futures import ThreadPoolExecutor
import csv
import datetime as dt
import io
import json
import math
from pathlib import Path

import akshare as ak
import requests

INDEX = {'标普500': ('SP500', '.INX'), '纳斯达克': ('NASDAQCOM', '.IXIC'), '道琼斯': ('DJIA', '.DJI')}


def quote(name):
    code, symbol = INDEX[name]
    bars = {}
    today = dt.date.today()
    try:
        r = requests.get('https://fred.stlouisfed.org/graph/fredgraph.csv',
                         params={'id': code, 'cosd': (today - dt.timedelta(days=30)).isoformat()}, timeout=15)
        r.raise_for_status()
        for day, value in list(csv.reader(io.StringIO(r.text)))[1:]:
            if value not in ('.', '', 'NA'):
                bars[dt.date.fromisoformat(day)] = float(value)
    except Exception as exc:
        print(name, 'FRED', type(exc).__name__)
    try:
        frame = ak.index_us_stock_sina(symbol=symbol)
        for _, row in frame.tail(10).iterrows():
            day = dt.date.fromisoformat(str(row['date'])[:10])
            bars.setdefault(day, float(row['close']))
    except Exception as exc:
        print(name, '新浪', type(exc).__name__)
    days = sorted(d for d, v in bars.items() if d < today and math.isfinite(v) and v > 0)
    if len(days) < 2 or (today - days[-1]).days > 5:
        raise ValueError('美股行情不完整或过期 ' + name)
    last, prev = bars[days[-1]], bars[days[-2]]
    return {'期': days[-1].isoformat(), '收盘': round(last, 2), '当日涨跌%': round(100*(last/prev-1), 2)}


if __name__ == '__main__':
    with ThreadPoolExecutor(max_workers=3) as pool:
        data = dict(zip(INDEX, pool.map(quote, INDEX)))
    if len({v['期'] for v in data.values()}) != 1:
        raise ValueError('美股指数日期不一致')
    print(data)
    Path('usstock_data.json').write_text(json.dumps({
        '指数': data, '数据源状态': {key: 'OK' for key in data}, '数据源汇总': '3/3 个数据源成功'
    }, ensure_ascii=False))
