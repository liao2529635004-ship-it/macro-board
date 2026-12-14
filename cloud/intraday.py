"""Add user-initiated, read-only index quotes without changing audited observations."""
from pathlib import Path
import re

HERE = Path(__file__).parent
TITLE = '<h1><span class="acc">A股</span>大盘看板</h1>'
START, END = '<!-- qx-live:start -->', '<!-- qx-live:end -->'


def inject(page, data=None, quotes=None):
    if START in page:
        head, _, tail = page.partition(START)
        _, marker, tail = tail.partition(END)
        if not marker:
            raise ValueError('Incomplete quote panel')
        page = head + TITLE + tail
    if page.count(TITLE) != 1:
        raise ValueError('Dashboard title not found')
    html = (HERE / 'quotes.html').read_text() + (HERE / 'market.html').read_text()
    data = data or {}
    month = str(data.get('宏观', {}).get('社融最新观测月', ''))
    if re.fullmatch(r'\d{6}', month):
        page = page.replace('信用轴 <strong>', '信用灯（社融 ' + month[:4] + '-' + month[4:] + '）<strong>', 1)
    if quotes:
        asof = min(row['stamp'] for row in quotes.values())
        if not re.fullmatch(r'[0-9: -]{19}', asof):
            raise ValueError('Invalid intraday timestamp')
        html = html + '<div class="qx-preview">盘中试算 · ' + asof + ' 起的腾讯行情。指数、技术指标和四色灯使用未收盘价格，收盘版会重新计算。</div>'
        page = page.replace('仓位动作 · 四色灯', '仓位动作 · 四色灯（盘中试算）',1)
        page = page.replace('<th class="num">收盘</th>', '<th class="num">盘中价</th>', 1)
    return page.replace(TITLE, START + html + END)
