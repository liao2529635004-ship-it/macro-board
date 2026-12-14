"""Cross-check the SGE daily chart against its separate official close table."""
import datetime as dt
import json
import runpy
import sys

URL = 'https://www.sge.com.cn/sjzx/quotation_daily_new'
INSTRUMENTS = ('Au99.99', 'Ag(T+D)')


def closes(day):
    from bs4 import BeautifulSoup
    import requests
    dt.date.fromisoformat(day)
    response = requests.get(URL, params={'start_date':day, 'end_date':day},
                            headers={'User-Agent':'Mozilla/5.0'}, timeout=14)
    response.raise_for_status()
    rows = BeautifulSoup(response.content, 'html.parser').select('table tr')
    result = {}
    columns = {}
    for row in rows:
        cells = [cell.get_text(strip=True).replace(',', '') for cell in row.select('th,td')]
        if cells[:2] == ['日期','合约']:
            columns = {key:cells.index(key) for key in ('开盘价','最高价','最低价','收盘价')}
        if not columns or len(cells)<6 or cells[0]!=day or cells[1] not in INSTRUMENTS:
            continue
        op,high,low,close = (float(cells[i]) for i in columns.values())
        if not (0<low<=op<=high and low<=close<=high) or cells[1] in result:
            raise ValueError('Inconsistent SGE daily trading range')
        result[cells[1]] = dict(date=dt.date.fromisoformat(day),open=op,close=close,low=low,high=high)
    return result


def run(day, prior):
    import akshare as ak
    import pandas as pd
    primary = ak.spot_hist_sge
    other = None

    def history(symbol):
        nonlocal other
        data = primary(symbol=symbol)
        last = str(data['date'].max())[:10]
        if last >= day or last != prior:
            return data
        if other is None:
            try:
                other = closes(day)
            except Exception as exc:
                print('SGE daily table unavailable:',type(exc).__name__)
                other = {}
        if symbol not in other:
            return data
        print('SGE official close table:', day, symbol)
        return pd.concat([data,pd.DataFrame([other[symbol]])], ignore_index=True)

    ak.spot_hist_sge = history
    try:
        runpy.run_path('metals_fetch.py',run_name='__main__')
    finally:
        ak.spot_hist_sge=primary


def withhold(work, day):
    """When a close is not available, keep it out of the current-price fields."""
    dt.date.fromisoformat(day)
    file = work / 'metals_data.json'
    message = day+' 收盘数据待更新'
    pending = {'数据源汇总':'0/3 个数据源成功',
               '数据源状态':{k:message for k in ('上金所:黄金','上金所:白银','金银比')},
               '金银':{}, '计算':{}, '待更新':day}
    file.write_text(json.dumps(pending,ensure_ascii=False))
    print('No verified SGE close yet. Withholding metals for this manual update:',day)


def label_pending(work, day):
    page = work / 'astock_board.html'
    html = page.read_text()
    link = f'{URL}?start_date={day}&amp;end_date={day}'
    notice = (f'<p class="fine">上金所 {day} 的黄金、白银收盘价尚未核齐，本次暂不显示金银报价和金银比。'
              f'<a href="{link}" target="_blank" rel="noopener noreferrer">查看上金所每日行情</a></p>')
    html = html.replace('</header>',notice+'</header>',1)
    html = html.replace('三、金银贵金属','三、金银贵金属 · 等待上金所收盘数据',1)
    page.write_text(html)


if __name__=='__main__':
    run(*sys.argv[1:])
