"""Public news synopses reporting CME FedWatch, not a direct exchange feed."""
import datetime as dt
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
import requests

CST = dt.timezone(dt.timedelta(hours=8))
TOPIC = 'https://api3.cls.cn/share/subject/3140'
NEWS = ('https://api.cnfin.com/roll/query/getNewsList.htm?queryId='
        '3618537139,3618537138,3618537137,3618537136,3618537135,3618537134,3618537133,3618537132,3618537130'
        '&type=title&sourceType=0,1,2,3,4,5&tableName=a_cj_portal_news'
        '&fields=TitleCN,PublishedAt,Summary,WapUrl,SourceUrl&pageNo=0&pageSize=500&date=')


def _get(url):
    r = requests.get(url, timeout=(4, 7), headers={'User-Agent': 'Mozilla/5.0'})
    r.raise_for_status()
    return r.content.decode('utf-8-sig')


def _match(text):
    return ('CME' in text.upper() or '芝商所' in text) and any(
        k in text for k in ('美联储观察', 'FedWatch', '美联储利率')) and '%' in text.replace('％','%')


def _cls():
    doc = BeautifulSoup(_get(TOPIC), 'html.parser')
    for row in doc.select('li.subject-list-telegraph'):
        body = row.select_one('.subject-list-text-content')
        anchor = row.select_one('a[href^="/share/article/"]')
        stamp = row.select_one('[data-ctime]')
        if not (body and anchor and stamp):
            continue
        text = body.get_text(' ', strip=True)
        article = re.match(r'/share/article/(\d+)(?:\?|$)', anchor['href'])
        if article and _match(text):
            date = dt.datetime.fromtimestamp(int(stamp['data-ctime']), CST)
            yield dict(text=text, stamp=date.strftime('%Y-%m-%d %H:%M'),
                       url='https://www.cls.cn/detail/' + article[1], name='财联社')


def _cnfin(day):
    feed = json.loads(json.loads(_get(NEWS + day.isoformat()))['data'])
    for row in feed['results']:
        text = html.unescape(re.sub('<[^>]+>', '', ' '.join(
            row.get(k) or '' for k in ('TitleCN', 'Summary')))).strip()
        if not _match(text):
            continue
        url = (row.get('SourceUrl') or '').replace('http://', 'https://', 1)
        stamp = dt.datetime.strptime(row['PublishedAt'], '%Y-%m-%d %H:%M:%S')
        if stamp.date() == day and re.fullmatch(r'https://www\.cnfin\.com/kx/detail/\d{8}/\d+_\d+\.html',url):
            yield dict(text=text, stamp=stamp.strftime('%Y-%m-%d %H:%M'), url=url, name='中国金融信息网')


_FX_LINK = re.compile(
    r'<a\s+id="aid(\d{18})"[^>]*href="(https://www\.fx678\.com/C/\d{8}/\d{18}\.html)"[^>]*>(.*?)</a>',
    re.S)


def _fx(today):
    # Public archive pages of 汇通财经. News IDs encode the Beijing publication time.
    today_id = today.strftime('%Y%m%d')
    seen = set()
    for page in range(1, 8):
        url = 'https://www.fx678.com/kx/' + ('' if page==1 else 'p/' + str(page))
        try:
            entries = _FX_LINK.findall(_get(url))
        except requests.RequestException:
            if page == 1:
                raise
            break
        if not entries:
            break
        for news_id, href, raw in entries:
            if news_id in seen or not href.endswith('/'+news_id[:8]+'/'+news_id+'.html'):
                continue
            seen.add(news_id)
            if not _match(raw):
                continue
            text = BeautifulSoup(raw, 'html.parser').get_text(' ', strip=True)
            text = re.sub(r'^【[^】]*】\s*', '', text)
            if _match(text) and '概率' in text and ('维持利率' in text or '利率不变' in text):
                stamp = dt.datetime.strptime(news_id[:14], '%Y%m%d%H%M%S')
                yield dict(text=text, stamp=stamp.strftime('%Y-%m-%d %H:%M'), url=href, name='汇通财经')
        if min(row[0][:8] for row in entries) < today_id:
            break


def stories():
    today = dt.datetime.now(CST).date()
    days = [today - dt.timedelta(days=i) for i in range(5)]
    # Include Friday and Saturday on Mondays (US Friday close in Beijing).
    queries = [(_cls, ()), (_fx, (today,))] + [(_cnfin, (d,)) for d in days if d.weekday()!=6][:3]
    result = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = [(fn,pool.submit(lambda f,a: list(f(*a)), fn,args)) for fn,args in queries]
        for fn, task in tasks:
            try:
                result.extend(task.result())
            except Exception as exc:
                print('FedWatch news unavailable',fn.__name__,type(exc).__name__)
    return sorted(result,key=lambda x:x['stamp'],reverse=True)
