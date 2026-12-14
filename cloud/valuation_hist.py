#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""指数历史估值保留来源实际发布的交易日观测，行业维持月末取样。
均值、标准差和分位均在实际展示的同频样本上重新计算。旧抓取函数仅保留兼容，build不再调用。"""
import os, datetime as dt
import pandas as pd, numpy as np

DIR = os.path.dirname(os.path.abspath(__file__))
IDX_HIST = os.path.join(DIR, "index_val_hist.pkl")
SECT_HIST = os.path.join(DIR, "sector_val_hist.pkl")
INDICES = ["沪深300", "上证50", "中证500", "中证1000"]   # 乐咕只覆盖这四个宽基
DEFAULT = "沪深300"
OVS_HIST = os.path.join(DIR, "overseas_val_hist.pkl")
# 港股、美股（2026-09-28 用户要求加）：市盈率来自蛋卷基金指数估值（约每周一个点，2016 年起；恒生科技 2020-07 起），
# 点位来自新浪。🔴 道琼斯、纳斯达克综合指数在蛋卷没有估值，免费源里也找不到可靠的市盈率历史，所以没加；
# 纳斯达克用纳指100代替——它是纳斯达克里最大的 100 家非金融公司，市场上说「纳指估值」通常就指它。
OVERSEAS = [("恒生指数", "HKHSI", "hk", "HSI", "港股"), ("恒生科技", "HKHSTECH", "hk", "HSTECH", "港股"),
            ("标普500", "SP500", "us", ".INX", "美股"), ("纳斯达克100", "NDX", "us", ".NDX", "美股")]


def _idx_hist(force=False):
    """指数月末市盈率与点位。乐咕这张表是月末取样 + 最新一天，2005 年起，一次请求一个指数。
    结果缓存到本地，每天只补新增的月份（比较行数，变了就整张覆盖）。"""
    import akshare as ak
    cache = pd.read_pickle(IDX_HIST) if os.path.exists(IDX_HIST) else None
    out = {}
    for nm in INDICES:
        old = None if cache is None else cache.get(nm)
        try:
            d = ak.stock_index_pe_lg(symbol=nm)
            d = d[["日期", "指数", "滚动市盈率"]].copy()
            d["日期"] = pd.to_datetime(d["日期"])
            out[nm] = d.dropna().sort_values("日期")
        except Exception:
            if old is None:
                continue
            out[nm] = old                                  # 取不到就用昨天缓存的，不让整块消失
    if out:
        pd.to_pickle(out, IDX_HIST)
    return out


def _dj_pe(code):
    """蛋卷基金的指数市盈率历史。返回 Series(日期 → PE)。"""
    import json, urllib.request
    req = urllib.request.Request(f"https://danjuanfunds.com/djapi/index_eva/pe_history/{code}?day=all",
                                 headers={"User-Agent": "Mozilla/5.0", "Referer": "https://danjuanfunds.com/"})
    d = json.load(urllib.request.urlopen(req, timeout=25))
    L = (d.get("data") or {}).get("index_eva_pe_growths") or []
    # 🔴 ts 是北京时间零点的毫秒数，用 UTC 解会差一天，按 +8 小时换算
    return pd.Series({pd.Timestamp(x["ts"], unit="ms") + pd.Timedelta(hours=8): float(x["pe"]) for x in L if x.get("pe")}).sort_index()


def _level(mkt, sym):
    import akshare as ak
    d = ak.stock_hk_index_daily_sina(symbol=sym) if mkt == "hk" else ak.index_us_stock_sina(symbol=sym)
    return pd.Series(d["close"].astype(float).values, index=pd.to_datetime(d["date"])).sort_index()


def _ovs_hist(include_levels=False):
    """雪球长历史通常约每周一条。保留每日抓取中出现的额外观测，按同日收盘对齐。"""
    from pathlib import Path
    path = Path(OVS_HIST)
    cache = pd.read_pickle(path) if path.exists() else {}
    level_path = path.with_name('overseas_close_daily.pkl')
    closes = pd.read_pickle(level_path) if level_path.exists() else {}
    out = dict(cache)
    for nm, code, mkt, sym, _ in OVERSEAS:
        try:
            levels = _level(mkt, sym)
            levels = levels[(levels > 0) & (levels.index <= pd.Timestamp(dt.date.today()))]
            previous_levels = closes.get(nm)
            if previous_levels is not None:
                levels = pd.concat([previous_levels, levels])
            levels = levels[~levels.index.duplicated(keep='last')].sort_index()
            if len(levels) < 250:
                raise ValueError('日收盘历史不足')
            closes[nm] = levels
        except Exception as exc:
            print(f'{nm}日收盘更新失败，沿用同源缓存：{exc}')
        try:
            levels = closes[nm]
            pe = _dj_pe(code)
            if len(pe) < 30:
                raise ValueError('雪球估值历史不足')
            pe.index = pe.index.normalize()
            # Older caches used the closest prior close on market holidays.
            # Keep valuation dates, leaving the close empty if that exchange was shut.
            prior = cache.get(nm, pd.DataFrame(columns=['日期', 'pe']))
            series = pd.concat([prior.set_index('日期')['pe'], pe])
            series = series[~series.index.duplicated(keep='last')].sort_index()
            dates = series.index
            frame = pd.DataFrame({'日期': dates, 'pe': series.values, 'px': levels.reindex(dates).values})
            frame = frame[frame['pe'].notna() & (frame['pe'] > 0)]
            if len(frame) < 30 or (not prior.empty and frame['日期'].max() < prior['日期'].max()):
                raise ValueError('估值与同日行情覆盖不足')
            out[nm] = frame
        except Exception as exc:
            print(f'{nm}估值更新失败，沿用同源缓存：{exc}')
    if out:
        temp = path.with_suffix('.tmp')
        pd.to_pickle(out, temp)
        temp.replace(path)
    if closes:
        temp = level_path.with_suffix('.tmp')
        pd.to_pickle(closes, temp)
        temp.replace(level_path)
    return (out, closes) if include_levels else out


def _series(dates, pe, px, years, asof, min_points=12):
    """截出最近 years 年，算均值/标准差/分位，打包成前端要画的那几条线。"""
    start = asof - pd.DateOffset(years=years)
    m = [i for i, d in enumerate(dates) if start <= d <= asof and pe[i] == pe[i] and pe[i] > 0]
    if len(m) < min_points:
        return None
    ds = [dates[i] for i in m]; ps = [float(pe[i]) for i in m]; xs = [round(float(px[i]), 1) if pd.notna(px[i]) else None for i in m]
    arr = np.array(ps)
    mean, sd = float(arr.mean()), float(arr.std(ddof=0))
    cur = ps[-1]
    return {
        "点": [[d.strftime("%Y-%m-%d"), round(p, 2), x] for d, p, x in zip(ds, ps, xs)],
        "当前": round(cur, 2), "均值": round(mean, 2),
        "区间下": round(mean - sd, 2), "区间上": round(mean + sd, 2),
        "分位": round(float((arr <= cur).mean() * 100), 1),
        "最低": round(float(arr.min()), 2), "最高": round(float(arr.max()), 2),
        "样本月数": len(ps), "起": ds[0].strftime("%Y-%m-%d"), "止": ds[-1].strftime("%Y-%m-%d"),
        "取样": "月末及最新快照", "窗口起": start.strftime("%Y-%m-%d"),
    }


def build(today=None, sector_snap=None, sector_future=None):
    """sector_snap：当天的行业估值快照（sector_val.build() 的结果），用来把行业那条线接到今天，
    否则行业只到上个月末，和看板上「行业估值」卡片的当前值对不上。"""
    asof = pd.Timestamp(today or dt.date.today())
    items = {}

    from index_weekly_history import daily, SOURCE, NOTE, CODES
    from composite_valuation import star_history, chinext_history, chinext_levels, META as composite_meta
    histories = daily()
    for name, fetch in [('科创板综指', star_history), ('创业板综指', chinext_history)]:
        try:
            histories[name] = fetch()
        except Exception as exc:
            print(f'{name}官方估值更新失败：{exc}')
    for nm, raw in histories.items():
        if nm == '科创板综指':
            raw = raw[raw['日期'] >= pd.Timestamp('2025-01-20')]
        d = raw[raw['日期'] <= asof].sort_values('日期')
        if d.empty: continue
        args = (list(d['日期']), list(d['滚动市盈率']), list(d['指数']))
        windows = {'all': _series(*args, 10, asof, min_points=1)} if nm in ('科创板综指', '创业板综指') else {str(y): _series(*args, y, asof) for y in (5, 10)}
        windows = {k:v for k,v in windows.items() if v}
        for v in windows.values():
            v['取样'] = '日频（交易日收盘）'
        if not windows: continue
        grp = next((g+'指数' for n,_,_,_,g in OVERSEAS if n==nm), '指数')
        meta = dict(composite_meta[nm]) if nm in composite_meta else {'代码':CODES[nm], '来源':SOURCE, '指标':'市盈率TTM', '说明':NOTE}
        if nm == '创业板综指':
            meta.update({'来源':'国证指数官网：PE（滚动）及同日收盘点位','历史标签':'已积累的官方日值',
                         '说明':'保留本地历次采集的国证官方交易日快照。历史缺口留空，窗口起止与样本数见上方。'})
            for v in windows.values():
                v['取样'] = '已采集交易日'
        item = {'类型':grp, '窗口':windows, **meta}
        if nm == '创业板综指':
            try:
                levels = chinext_levels(asof)
                item['点位日线'] = [[day.strftime('%Y-%m-%d'), round(float(level), 1)] for day, level in levels.items()]
                for years in (5, 10):
                    v = _series(*args, years, asof, min_points=1)
                    if v:
                        v['取样'] = '已采集交易日'
                        windows[str(years)] = v
                item['说明'] += '右轴为国证每日收盘。切换近5年或近10年可查看更长的点位历史。'
            except Exception as exc:
                print(f'创业板综指数全历史行情暂缺：{exc}')
        items[nm] = item

    # 雪球基金发布的是历史估值观测值，日期不一定是周末。
    overseas, closes = _ovs_hist(include_levels=True)
    for nm, raw in overseas.items():
        d = raw.sort_values("日期")
        d = d[d["日期"] <= asof]
        windows = {}
        for y in (5, 10):
            v = _series(list(d["日期"]), list(d["pe"]), list(d["px"]), y, asof)
            if v:
                v["取样"] = "来源观测日（历史主要为周频）"
                windows[str(y)] = v
        if windows:
            group = next(g for n,_,_,_,g in OVERSEAS if n == nm)
            levels = closes.get(nm)
            daily_points = []
            if levels is not None:
                levels = levels[(levels.index >= asof - pd.DateOffset(years=10)) & (levels.index <= asof)]
                daily_points = [[d.strftime('%Y-%m-%d'), round(float(px), 1)] for d, px in levels.items()]
            items[nm] = {"类型":group+"指数", "窗口":windows, "指标":"市盈率TTM", "点位日线":daily_points,
                         "来源":"雪球基金（蛋卷）指数估值；指数点位来自新浪财经",
                         "说明":"雪球基金估值中心公布PE-TTM口径，注明主要数据来源为Wind。左轴按雪球实际估值日期绘制，早期以周频为主，每日积累新观测。右轴按新浪行情的逐交易日收盘点位绘制。取数失败沿用同源历史，截止日见图。"}

    # Domestic and overseas index histories do not require the sector snapshot.
    # Wait only here, before opening the sector file and appending today's rows.
    if sector_future is not None:
        try:
            sector_snap = sector_future.result()
        except Exception as exc:
            print('行业估值快照不可用',type(exc).__name__)
    if os.path.exists(SECT_HIST):
        h = pd.read_pickle(SECT_HIST)
        h["发布日期"] = pd.to_datetime(h["发布日期"])
        live = set(h.loc[h["发布日期"] == h["发布日期"].max(), "指数名称"])
        snap = {}
        if sector_snap and sector_snap.get("行业"):
            sd = pd.Timestamp(sector_snap.get("asof"))
            snap = {r["行业"]: (sd, r.get("市盈率"), r.get("指数点位")) for r in sector_snap["行业"]}
        for nm, g in h[h["指数名称"].isin(live)].groupby("指数名称"):
            g = g.sort_values("发布日期")
            dts, pes, pxs = list(g["发布日期"]), list(g["市盈率"]), list(g["收盘指数"])
            sp = snap.get(nm)
            if sp and sp[1] and sp[0] > dts[-1]:
                dts.append(sp[0]); pes.append(sp[1]); pxs.append(sp[2])
            w = {y: _series(dts, pes, pxs, y, asof) for y in (5, 10)}
            if w[5] or w[10]:
                items[nm] = {"类型": "行业", "窗口": {str(k): v for k, v in w.items() if v}}

    if not items:
        return None
    return {
        "生成时间": dt.datetime.now().strftime("%F %T"), "默认": DEFAULT if DEFAULT in items else next(iter(items)),
        "指数列表": [n for n in INDICES + ["创业板综指", "科创板综指"] if n in items],
        "港股列表": [n for n, _, _, _, g in OVERSEAS if g == "港股" and n in items],
        "美股列表": [n for n, _, _, _, g in OVERSEAS if g == "美股" and n in items],
        "行业列表": sorted([n for n, v in items.items() if v["类型"] == "行业"]),
        "数据": items,
        "口径": {"市盈率": "滚动市盈率（TTM，最近四个季度净利润）；中证指数逐交易日取样；创业板综指按国证官方日快照累计；港股和美股按雪球基金实际发布的估值日期取样；行业使用申万宏源官方指标、月末取样",
               "历史均值": "所选窗口内这条市盈率序列的平均值",
               "合理区间": "均值上下各一个标准差，只是这条序列自己大部分时间待的范围，不代表落在里面就合理",
               "超过历史数据": "当前市盈率在所选窗口里从低到高的位置，越大代表现在越贵",
               "限制": "港美股的长历史和行业月末序列可能遗漏交易日极值，各项截止日期见图；行业历史从 2016 年 7 月起、恒生科技从 2020 年 7 月起；道琼斯与纳斯达克综合没有可靠的免费市盈率历史，没收录，纳斯达克用纳指100代替；盈利塌陷时市盈率会飙高，这时的「贵」来自分母不是价格"},
    }


if __name__ == "__main__":
    r = build()
    if not r:
        print("🔴 没数据"); raise SystemExit
    print(f"✅ {len(r['数据'])} 个可选项（指数 {len(r['指数列表'])}、行业 {len(r['行业列表'])}），默认 {r['默认']}")
    for nm in r["指数列表"]:
        for y in ("5", "10"):
            w = r["数据"][nm]["窗口"].get(y)
            if w:
                print(f"  {nm} 近{y}年：当前 {w['当前']}  均值 {w['均值']}  区间 {w['区间下']}~{w['区间上']}  "
                      f"分位 {w['分位']}%  {w['起']}→{w['止']}（{w['样本月数']} 个观测）")
