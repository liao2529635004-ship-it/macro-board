"""Collect attributed, dated FedWatch snapshots. Never infer a missing probability from market moves."""
import datetime as dt
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
import requests

START = '2026-12-10 03:00'
END = '2027-01-28 03:00'
JAN = '2027-01-27'
FOMC = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
CME = 'https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html'


def east(term):
    query = dict(searchScope='default',sort='default',pageIndex=1,pageSize=40,preTag='<em>',postTag='</em>')
    q = dict(uid='', keyword=term, type=['cmsArticleWebOld'], client='web', clientType='web',
             clientVersion='curr',param={'cmsArticleWebOld':query})
    r = requests.get('https://search-api-web.eastmoney.com/search/jsonp',
                     params=dict(cb='cb',param=json.dumps(q,ensure_ascii=False)),
                     headers={'User-Agent':'Mozilla/5.0','Referer':'https://so.eastmoney.com/'},timeout=8)
    r.raise_for_status()
    text = r.content.decode()
    articles = json.loads(text[text.index('(')+1:text.rindex(')')])['result']['cmsArticleWebOld']
    return [dict(text=re.sub(r'</?em>','',a['content']), stamp=a['date'][:16],
                 url=a['url'],name='东方财富 · '+a['mediaName']) for a in articles]


def parse(a):
    """Accept only complete distributions, independently for each meeting."""
    stamp = a['stamp']
    dt.datetime.strptime(stamp,'%Y-%m-%d %H:%M')
    if not START <= stamp < END or urlsplit(a['url']).scheme != 'https':
        return
    text = re.sub(r'\s+','',a['text']).replace('％','%')
    origin = re.search(r'CME.{0,8}(美联储观察|FedWatch)',text,re.I)
    if not origin:
        return
    text = text[origin.end():]
    pattern = r'(?<!\d)(?:(明年|今年|2027年))?([134])月'
    parts = list(re.finditer(pattern,text))
    odds = {}
    for i,m in enumerate(parts):
        month = m[2]
        if (m[1]=='明年' and stamp[:4]!='2026') or (m[1]=='今年' and stamp[:4]!='2027'):
            continue
        part = text[m.end():parts[i+1].start() if i+1<len(parts) else None].split('。')[0]
        dist = {}
        for h in re.finditer(r'(维持(?:目标)?(?:利率)?(?:不变|在当前水平)|按兵不动|(?:加息|降息)(\d+)(?:个)?(?:基点|bp))(?:的)?概率(?:为|是|达|升至|降至|约为|为约)?(\d+(?:\.\d+)?)%',part,re.I):
            delta = int(h[2] or 0) * (-1 if '降息' in h[1] else 1)
            if delta in dist or delta%25 or delta>int({'1':100,'3':175,'4':250}[month]) or float(h[3])>100:
                dist={}
                break
            dist[delta]=float(h[3])
        if dist and abs(sum(dist.values())-100)<=.21:
            odds[month]=dist
    if '1' not in odds:
        return
    return dict(stamp=stamp,name=a['name'],url=a['url'],p=round(sum(v for k,v in odds['1'].items() if k>0),2),
                tail={m:round(sum(v for k,v in d.items() if k>=50),2) for m,d in odds.items()})


def load_reports(now):
    if now>=END:
        return []
    from fed_stories import stories
    def collect(source):
        try:
            data=source()
        except Exception as e:
            print('FedWatch source unavailable',type(e).__name__)
            return []
        items=[]
        for a in data:
            try:
                x=parse(a)
                if x and x['stamp']<=now:
                    items.append(x)
            except (ValueError,TypeError,KeyError,AttributeError):
                continue
        return items
    terms=['1月加息25个基点的概率','CME美联储观察','明年1月加息' if now[:4]=='2026' else '美联储1月加息']
    with ThreadPoolExecutor(max_workers=4) as pool:
        items=[i for group in pool.map(collect,[stories]+[lambda key=t:east(key) for t in terms]) for i in group]
    return items
