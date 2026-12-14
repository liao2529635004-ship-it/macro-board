#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A股行业估值（2026-09-17 建）：申万一级 31 个行业的市盈率、市净率、股息率，
以及各自在最近 10 年里处在什么位置（历史分位），外加一个用同一份数据推出来的 PEG。

数据：申万宏源指数官方指标（akshare），symbol="一级行业"，含收盘指数、市盈率、市净率、股息率。
  · 历史：**月频**（`index_analysis_monthly_sw`，每月最后一个交易日），10 年约 120 个点，缓存在 `sector_val_hist.pkl`，
    每月只需补一次。日频区间接口实测取一年以上要十几分钟，不适合放进每日管线，所以历史用月末取样。
  · 当前：**日频**当天快照（`index_analysis_daily_sw` 取单日），几秒即可。两个接口同一天的数值完全一致（已核对）。

指标口径（写进看板，不要在别处再解释一遍）：
- **市盈率**：申万官方口径，滚动最近四个季度（TTM）。
- **历史分位**：当前市盈率在「最近 10 年该行业每个**月末**的市盈率」里从低到高排在百分之几。
  0% = 十年最便宜，100% = 十年最贵。按月末取样约 120 个点，不足 10 年的按已有历史算，并标注实际年数。
- **盈利同比（推算）**：用指数点位除以市盈率得到「每点指数对应的盈利」，再和一年前比。
  这是从价格与市盈率反推的，等价于成分股滚动四季度净利润的同比，**不是分析师预测**。
- **PEG**：市盈率 ÷ 盈利同比（百分数）。盈利同比 ≤0 时不算 PEG（写「盈利在下滑」），
  因为分母为负会得到没有意义的负数。PEG 用的是**已经发生的盈利增速**，不是未来预期，
  所以它只回答「现在的估值相对过去一年的盈利增长贵不贵」。
"""
import os, json, datetime as dt
import pandas as pd, numpy as np

DIR = os.path.dirname(os.path.abspath(__file__))
HIST = os.path.join(DIR, "sector_val_hist.pkl")
YEARS = 10
COLS = ["发布日期", "指数代码", "指数名称", "收盘指数", "市盈率", "市净率", "股息率"]


def _clean(d):
    if d is None or len(d) == 0:
        return pd.DataFrame(columns=COLS)
    d = d[[c for c in COLS if c in d.columns]].copy()
    d["发布日期"] = pd.to_datetime(d["发布日期"])
    for c in ["收盘指数", "市盈率", "市净率", "股息率"]:
        if c in d: d[c] = pd.to_numeric(d[c], errors="coerce")
    return d


def _month(date):
    import akshare as ak
    return _clean(ak.index_analysis_monthly_sw(symbol="一级行业", date=date))


def _today_snap(date):
    import akshare as ak
    return _clean(ak.index_analysis_daily_sw(symbol="一级行业", start_date=date, end_date=date))


def load_hist(rebuild_years=YEARS, today=None):
    """月末历史：缓存有就只补缺的月份；没有就建 rebuild_years 年（约 120 次请求，只发生一次）。"""
    today = pd.Timestamp(today or dt.date.today())
    ends = pd.date_range(end=today, periods=rebuild_years * 12 + 2, freq="ME")
    ends = [e for e in ends if e <= today]
    h = pd.read_pickle(HIST) if os.path.exists(HIST) else pd.DataFrame(columns=COLS)
    have = set(pd.to_datetime(h["发布日期"]).dt.to_period("M").astype(str)) if len(h) else set()
    need = [e for e in ends if str(e.to_period("M")) not in have]
    from concurrent.futures import ThreadPoolExecutor
    def fetch_month(e):
        # 🔴 月末若是周末或假日，接口返回空——往前退最多 6 天找当月最后一个交易日
        for back in range(0, 7):
            d = (e - pd.Timedelta(days=back))
            if d.month != e.month: break
            try:
                p = _month(d.strftime("%Y%m%d"))
            except Exception:
                p = None
            if p is not None and len(p):
                return p
        return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        got = [p for p in pool.map(fetch_month, need) if p is not None]
    if got:
        h = pd.concat([h] + got, ignore_index=True).drop_duplicates(["发布日期", "指数代码"], keep="last")
        temp = HIST + '.' + str(os.getpid()) + '.tmp'
        h.to_pickle(temp)
        os.replace(temp,HIST)
    return h


def _pctile(series, value):
    s = series.dropna()
    if len(s) < 36 or value is None or value != value:
        return None
    return round(float((s <= value).mean() * 100), 1)


def build(today=None):
    h = load_hist(today=today)
    if h is None or len(h) == 0:
        return None
    # 当天日频快照（最新估值），接在月末历史后面
    snap = pd.DataFrame(columns=COLS)
    for back in range(0, 6):
        d = (pd.Timestamp(today or dt.date.today()) - pd.Timedelta(days=back)).strftime("%Y%m%d")
        try:
            snap = _today_snap(d)
        except Exception:
            snap = pd.DataFrame(columns=COLS)
        if len(snap): break
    if len(snap):
        h = pd.concat([h, snap], ignore_index=True).drop_duplicates(["发布日期", "指数代码"], keep="last")
    h = h.sort_values("发布日期")
    asof = h["发布日期"].max()
    # 🔴 申万 2021 年改过一级行业分类（采掘→煤炭/石油石化、化工→基础化工、休闲服务→社会服务 等）。
    # 只保留「最新这一天仍在发布」的行业，旧分类不混进来；新分类历史因此不足 10 年，按实际年数算分位并标注。
    live = set(h.loc[h["发布日期"] == asof, "指数名称"])
    win = h[(h["发布日期"] >= asof - pd.DateOffset(years=YEARS)) & (h["指数名称"].isin(live))]
    rows = []
    for name, g in win.groupby("指数名称"):
        g = g.sort_values("发布日期")
        cur = g.iloc[-1]
        pe, pb, dv, px = cur["市盈率"], cur["市净率"], cur.get("股息率"), cur["收盘指数"]
        if pe is None or pe != pe or pe <= 0:
            continue
        e = g["收盘指数"] / g["市盈率"]                      # 每点指数对应的盈利
        e = e.replace([np.inf, -np.inf], np.nan)
        e.index = g["发布日期"].values
        yr = asof - pd.DateOffset(years=1)
        prev = e[e.index <= yr]
        gro = (float(e.iloc[-1]) / float(prev.iloc[-1]) - 1) * 100 if len(prev) and prev.iloc[-1] > 0 and e.iloc[-1] > 0 else None
        peg = round(pe / gro, 2) if (gro is not None and gro > 0) else None
        pe_s = g["市盈率"].where(g["市盈率"] > 0)
        rows.append({
            "行业": name, "代码": str(cur["指数代码"]),
            "市盈率": round(float(pe), 1), "市盈率分位": _pctile(pe_s, pe),
            "市净率": round(float(pb), 2) if pb == pb else None, "市净率分位": _pctile(g["市净率"].where(g["市净率"] > 0), pb),
            "股息率": round(float(dv), 2) if dv is not None and dv == dv else None,
            "盈利同比": round(gro, 1) if gro is not None else None,
            "PEG": peg,
            "十年最低": round(float(pe_s.min()), 1) if pe_s.notna().any() else None,
            "十年最高": round(float(pe_s.max()), 1) if pe_s.notna().any() else None,
            "十年中位": round(float(pe_s.median()), 1) if pe_s.notna().any() else None,
            "年数": round(len(g) / 12, 1), "满十年": bool(len(g) >= 115),
            "指数点位": round(float(px), 1),
            "曲线": [[str(pd.Timestamp(d).date()), round(float(v), 1)] for d, v in
                     zip(g["发布日期"].values, g["市盈率"].values) if v == v and v > 0][-130:],
        })
    if not rows:
        return None
    rows.sort(key=lambda r: (r["市盈率分位"] is None, r["市盈率分位"] if r["市盈率分位"] is not None else 0))
    short = [r["行业"] for r in rows if not r["满十年"]]
    # 全市场参照：申万 A 指若在同一份数据里没有，就用 31 个行业的中位数
    med_pe = float(np.median([r["市盈率"] for r in rows]))
    med_q = float(np.median([r["市盈率分位"] for r in rows if r["市盈率分位"] is not None]))
    cheap = [r["行业"] for r in rows if (r["市盈率分位"] or 100) <= 20]
    rich = [r["行业"] for r in rows if (r["市盈率分位"] or 0) >= 80]
    peg_ok = [r for r in rows if r["PEG"] is not None and 0 < r["PEG"] <= 1]
    return {
        "asof": str(asof.date()), "行业数": len(rows), "历史年数": round(len(win["发布日期"].unique()) / 12, 1),
        "行业": rows,
        "汇总": {"市盈率中位数": round(med_pe, 1), "分位中位数": round(med_q, 1),
               "便宜(分位≤20%)": cheap, "贵(分位≥80%)": rich,
               "PEG小于1": [r["行业"] for r in peg_ok],
               "历史不足十年": short},
        "口径": {
            "市盈率": "申万宏源官方口径，滚动最近四个季度（TTM）",
            "历史分位": f"当前值在最近 {YEARS} 年该行业每个月末的市盈率里从低到高的位置；0% 最便宜、100% 最贵",
            "盈利同比": "用「指数点位 ÷ 市盈率」得到每点指数对应的盈利，再与一年前比较——是已经发生的增速，不是分析师预测",
            "PEG": "市盈率 ÷ 盈利同比（百分数）。盈利同比不为正时不计算。用的是过去一年的增速，不代表未来",
            "来源": "申万宏源指数官方指标（akshare，一级行业）：历史用月末值，当前用当天日频快照，两者同一天数值一致",
            "取样": "历史分位按月末取样（10 年约 120 个点），不是每个交易日",
            "分类变更": "申万 2021 年调整过一级行业分类（采掘拆成煤炭与石油石化、化工改名基础化工、休闲服务改名社会服务等）。看板只保留当前仍在发布的行业；改名后的行业历史不足 10 年，分位按它自己的实际年数算，表里标注实际年数",
        },
    }


if __name__ == "__main__":
    r = build()
    if not r:
        print("🔴 没取到数据")
    else:
        print(f"✅ {r['asof']}，{r['行业数']} 个行业，历史 {r['历史年数']} 年")
        print(f"{'行业':<8}{'PE':>7}{'分位':>7}{'PB':>6}{'股息%':>7}{'盈利同比%':>10}{'PEG':>7}")
        for x in r["行业"]:
            print(f"{x['行业']:<8}{x['市盈率']:>7.1f}{(x['市盈率分位'] if x['市盈率分位'] is not None else float('nan')):>6.0f}%"
                  f"{(x['市净率'] or float('nan')):>6.2f}{(x['股息率'] or float('nan')):>7.2f}"
                  f"{(x['盈利同比'] if x['盈利同比'] is not None else float('nan')):>10.1f}{(x['PEG'] if x['PEG'] is not None else float('nan')):>7.2f}")
        print("便宜：", "、".join(r["汇总"]["便宜(分位≤20%)"]) or "无")
        print("贵：", "、".join(r["汇总"]["贵(分位≥80%)"]) or "无")
