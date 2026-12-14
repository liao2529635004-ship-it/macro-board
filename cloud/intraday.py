"""Add user-initiated, read-only index quotes without changing audited observations."""
from pathlib import Path

HERE = Path(__file__).parent
TITLE = '<h1><span class="acc">A股</span>大盘看板</h1>'
START, END = '<!-- qx-live:start -->', '<!-- qx-live:end -->'


def inject(page):
    if START in page:
        head, _, tail = page.partition(START)
        _, marker, tail = tail.partition(END)
        if not marker:
            raise ValueError('Incomplete quote panel')
        page = head + TITLE + tail
    if page.count(TITLE) != 1:
        raise ValueError('Dashboard title not found')
    html = (HERE / 'quotes.html').read_text() + (HERE / 'market.html').read_text()
    return page.replace(TITLE, START + html + END)
