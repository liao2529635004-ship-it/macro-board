"""Run the existing collector in a fresh workspace and stage only the audited public view."""
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from intraday import inject
import manual
import margin_ui
import fed_panel
import sge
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
    start=time.perf_counter()
    env=dict(os.environ, PYTHONUNBUFFERED='1', TQDM_DISABLE='1')
    subprocess.run([sys.executable, *args], cwd=WORK, timeout=1200, check=True, env=env)
    print(f'[perf] {Path(args[0]).name} {time.perf_counter()-start:.1f}s', flush=True)


def baseline():
    # The deployed Pages artifact can be newer than the repository snapshot.
    saved = (ROOT / SLUG / 'index.html').read_text()
    if os.getenv('GITHUB_ACTIONS') == 'true':
        import requests
        owner, repo = os.environ['GITHUB_REPOSITORY'].split('/')
        url = f'https://{owner.lower()}.github.io/{repo}/{SLUG}/'
        try:
            res = requests.get(url, timeout=20)
            res.raise_for_status()
            saved = res.content.decode('utf-8')
        except requests.RequestException:
            if not (STATE / 'last-good.html').exists():
                raise
            saved = (STATE / 'last-good.html').read_text()
    return saved


def chart(page, key):
    return json.loads(re.search('id="' + key + '">(.*?)</script>', page, re.S)[1])


def prepare():
    shutil.copytree(BUILD / 'seed', WORK, dirs_exist_ok=True)
    if STATE.exists():
        shutil.copytree(STATE, WORK, dirs_exist_ok=True, ignore=shutil.ignore_patterns('preview.json'))
    shutil.copytree(BUILD / 'pipeline', WORK, dirs_exist_ok=True)
    for module in ('etf_flow_history.py','public_prices.py','astock_fetch.py','weekly.py','parallel_fetch.py',
                   'valuation_hist.py','sector_val.py','etf_premium.py'):
        shutil.copyfile(ROOT / 'cloud' / module, WORK / module)
    # GitHub may evict a cache. Recover the official observations from the published chart.
    import pandas as pd
    saved = baseline()
    (WORK / 'previous.html').write_text(saved)
    values = chart(saved, 'vh-data')

    def restore(name, prior, columns):
        observations = pd.DataFrame(values[name]['p'], columns=columns)
        observations['日期'] = pd.to_datetime(observations['日期'])
        merged = pd.concat([observations.dropna(subset=columns[:2]), prior])
        return merged.drop_duplicates('日期', keep='last').sort_values('日期').reset_index(drop=True)

    path = WORK / 'chinext_official_ttm_hist.pkl'
    restore('创业板综指', pd.read_pickle(path), ['日期', '滚动市盈率', '指数']).to_pickle(path)
    path = WORK / 'overseas_val_hist.pkl'
    prior = pd.read_pickle(path)
    for name in prior:
        prior[name] = restore(name, prior[name], ['日期', 'pe', 'px'])
    pd.to_pickle(prior, path)


def collect():
    if os.getenv('GITHUB_EVENT_NAME') == 'workflow_dispatch':
        manual.prepare_manual(WORK, dt.datetime.now())
    previous = json.loads((WORK / 'astock_data.json').read_text())
    # These have independent input and output files. The audit waits for both.
    with ThreadPoolExecutor(max_workers=1) as pool:
        us = pool.submit(run, str(ROOT / 'cloud/us_ticker.py'))
        run('astock_fetch.py')
        us.result()
    data = json.loads((WORK / 'astock_data.json').read_text())
    manual.check(data, previous)
    market_day = data['指数']['沪深300']['期']
    if (WORK / 'preview.json').exists():
        # Gold and silver settlement need not arrive before the intraday equity quote.
        market_day = data['指数']['沪深300']['近120日'][-2][0]
    now = dt.datetime.now()
    prior_day = next(d for d, price in reversed(data['指数']['沪深300']['近120日']) if d < market_day)
    pending = False
    manual_request = os.getenv('GITHUB_EVENT_NAME') == 'workflow_dispatch'
    for attempt in range(5):
        run(str(ROOT / 'cloud/sge.py'), market_day, prior_day)
        metals = json.loads((WORK / 'metals_data.json').read_text())
        days = [(metals['金银'].get(k) or {}).get('期', '') for k in ('黄金', '白银')]
        if min(days) >= market_day and len(set(days)) == 1:
            break
        # Manual visits can fall between the A-share and SGE publications.
        # Only allow a pending state for today's unavailable closes, never older quotes.
        if (manual_request and market_day == now.date().isoformat()
                and attempt >= 1 and prior_day <= min(days) < market_day
                and max(days) <= market_day
                and all(metals['数据源状态'].get('上金所:' + k) == 'OK' for k in ('黄金', '白银'))):
            sge.withhold(WORK, market_day)
            pending = True
            break
        if now.time() < dt.time(15) or attempt == 4:
            raise RuntimeError('Waiting for same-day Shanghai Gold Exchange data')
        time.sleep(10 if manual_request and not attempt else 360)
    run('decision.py')
    run('astock_render2.py')
    if pending:
        sge.label_pending(WORK, market_day)
    run('merge_split.py')
    run('audit2.py', 'a_all.json', 'astock_board.html')


def stage(fed=None):
    page = (WORK / 'astock_board.html').read_text()
    previous = (WORK / 'previous.html').read_text()
    for key in ('ef-data', 'mh-data', 'vh-data'):
        new, old = chart(page, key), chart(previous, key)
        if key == 'ef-data':
            if new['asof'] < old['asof']:
                raise RuntimeError('ETF coverage regressed')
            continue
        for name, prior in old.items():
            points = new.get(name, {}).get('p', [])
            if not points or points[-1][0] < prior['p'][-1][0]:
                raise RuntimeError(f'Missing or stale chart series: {name}')
    publish_html(page, WORK, fed)
    STATE.mkdir(exist_ok=True)
    (STATE / "last-good.html").write_text(page)
    for pattern in ('*.pkl', '*cache.json', 'astock_data.json', 'metals_data.json', 'usstock_data.json'):
        for path in WORK.glob(pattern):
            if path.name=='metals_data.json' and json.loads(path.read_text()).get('待更新'):
                continue
            if (WORK / 'preview.json').exists() and path.name in ('four_hist.pkl','turnover_hist.pkl'):
                continue
            shutil.copyfile(path, STATE / path.name)
    if (WORK / 'preview.json').exists():
        shutil.copyfile(WORK / 'preview.json', STATE / 'preview.json')
        return
    (STATE / 'preview.json').unlink(missing_ok=True)
    archive = STATE / 'archive'
    archive.mkdir(exist_ok=True)
    for p in sorted((WORK / 'archive').glob('decision_*.json'))[-2:]:
        shutil.copyfile(p, archive / p.name)


def publish_html(page, directory=STATE, fed=None):
    site = ROOT / 'public'
    (site / SLUG).mkdir(parents=True, exist_ok=True)
    for name in ('index.html', 'robots.txt', '.nojekyll'):
        shutil.copyfile(ROOT / name, site / name)
    base = directory / 'astock_data.json'
    data = json.loads(base.read_text()) if base.exists() else {}
    spot = directory / 'preview.json'
    quotes = json.loads(spot.read_text()) if spot.exists() else {}
    page = margin_ui.upgrade(page, directory)
    target = site / SLUG / 'fed.json'
    if fed is None:
        panel = fed_panel.build(directory, target)
    else:
        panel = fed.result()
    page = fed_panel.replace(page, panel)
    print('FedWatch section staged independently of the valuation and ETF charts')
    (site / SLUG / 'index.html').write_text('<meta name="robots" content="noindex,nofollow">\n' + inject(page, data, quotes))


def template_change():
    if os.getenv('GITHUB_EVENT_NAME') != 'push':
        return False
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    return event['head_commit']['message'].startswith('[ui] ')


if __name__ == '__main__':
    if template_change() and (STATE / 'last-good.html').exists():
        page = (STATE / 'last-good.html').read_text()
        current = baseline()
        for key in ('ef-data', 'mh-data', 'vh-data'):
            if chart(page, key) != chart(current, key) and chart(margin_ui.upgrade(page, STATE), key) != chart(current, key):
                raise RuntimeError('Cached charts differ from live charts')
        if re.search(r'class="eyebrow">([^<]+)', page)[1] != re.search(r'class="eyebrow">([^<]+)', current)[1]:
            raise RuntimeError('Cached report timestamp differs from live report')
        print('Only updating the interface on the last audited snapshot')
        publish_html(page)
    else:
        prepare()
        # FedWatch and the dashboard use separate cache files. Publish only after all checks.
        with ThreadPoolExecutor(max_workers=1) as pool:
            fed = pool.submit(fed_panel.build, WORK, ROOT / 'public' / SLUG / 'fed.json')
            collect()
            stage(fed)
