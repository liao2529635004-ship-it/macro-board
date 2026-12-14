"""Run the existing collector in a fresh workspace and stage only the audited public view."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
BUILD = Path(os.environ['RUNNER_TEMP']) / 'risk-dashboard'
STATE = ROOT / 'state'
WORK = Path(os.environ['RUNNER_TEMP']) / 'collector'
SLUG = 'mpqy6blpgusy'


def run(*args):
    subprocess.run([sys.executable, *args], cwd=WORK, timeout=1200, check=True)


def prepare():
    shutil.copytree(BUILD / 'seed', WORK, dirs_exist_ok=True)
    if STATE.exists():
        shutil.copytree(STATE, WORK, dirs_exist_ok=True)
    shutil.copytree(BUILD / 'pipeline', WORK, dirs_exist_ok=True)
    shutil.copyfile(ROOT / 'cloud/etf_flow_history.py', WORK / 'etf_flow_history.py')
    shutil.copyfile(ROOT / 'cloud/public_prices.py', WORK / 'public_prices.py')
    # GitHub may evict a cache. Recover the official observations from the published chart.
    import pandas as pd
    saved = (ROOT / SLUG / 'index.html').read_text()
    values = json.loads(re.search('id="vh-data">(.*?)</script>', saved, re.S)[1])
    points = values['创业板综指']['p']
    path = WORK / 'chinext_official_ttm_hist.pkl'
    prior = pd.read_pickle(path)
    observations = pd.DataFrame(points, columns=['日期', '滚动市盈率', '指数'])
    observations['日期'] = pd.to_datetime(observations['日期'])
    merged = pd.concat([observations.dropna(), prior]).drop_duplicates('日期', keep='last')
    merged.sort_values('日期').to_pickle(path)


def collect():
    run('astock_fetch.py')
    run('usstock_all.py')
    run('decision.py')
    data = json.loads((WORK / 'astock_data.json').read_text())
    market_day = data['指数']['沪深300']['期']
    now = dt.datetime.now()
    for attempt in range(5):
        run('metals_fetch.py')
        metals = json.loads((WORK / 'metals_data.json').read_text())
        days = [(metals['金银'].get(k) or {}).get('期', '') for k in ('黄金', '白银')]
        if min(days) >= market_day:
            break
        if now.time() < dt.time(15, 30) or attempt == 4:
            raise RuntimeError('Waiting for same-day Shanghai Gold Exchange data')
        time.sleep(360)
    run('astock_render2.py')
    run('merge_split.py')
    run('audit2.py', 'a_all.json', 'astock_board.html')


def stage():
    page = (WORK / 'astock_board.html').read_text()
    previous = (ROOT / SLUG / 'index.html').read_text()
    for key in ('ef-data', 'mh-data', 'vh-data'):
        pattern = 'id="' + key + '">(.*?)</script>'
        new = json.loads(re.search(pattern, page, re.S)[1])
        old = json.loads(re.search(pattern, previous, re.S)[1])
        if key == 'ef-data' and new['asof'] < old['asof']:
            raise RuntimeError('ETF coverage regressed')
        if key != 'ef-data' and not set(old).issubset(new):
            raise RuntimeError('Missing chart series')
    site = ROOT / 'public'
    (site / SLUG).mkdir(parents=True, exist_ok=True)
    for name in ('index.html', 'robots.txt', '.nojekyll'):
        shutil.copyfile(ROOT / name, site / name)
    (site / SLUG / 'index.html').write_text('<meta name="robots" content="noindex,nofollow">\n' + page)
    STATE.mkdir(exist_ok=True)
    for pattern in ('*.pkl', '*cache.json', 'astock_data.json', 'metals_data.json', 'usstock_data.json'):
        for path in WORK.glob(pattern):
            shutil.copyfile(path, STATE / path.name)
    archive = STATE / 'archive'
    archive.mkdir(exist_ok=True)
    for p in sorted((WORK / 'archive').glob('decision_*.json'))[-2:]:
        shutil.copyfile(p, archive / p.name)


if __name__ == '__main__':
    prepare()
    collect()
    stage()
