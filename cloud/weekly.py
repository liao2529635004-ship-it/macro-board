#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A股看板「周总结」（2026-09-15 建）。

只做「事实拆解」，不做因果猜测：
  ① 最近一个完整交易周（周一到周五）各指数涨跌、前一周对比、逐日走势
  ② 广度：90 个同花顺行业里涨了几个、跌了几个、中位数，领涨领跌前五及其成交额变化
  ③ 量能：两市（上证+深成）日均成交额 vs 前一周；沪市融资余额周变化
  ④ 外部环境：美国 2 年/10 年国债、10 年实际利率、布伦特原油、VIX 恐慌指数、恒生/恒生科技的周变化
  ⑤ 四色灯与三盏子灯本周每天的颜色
  ⑥ 「数据怎么说」：按固定门槛机械生成的几句话（门槛写死在下面，不看结果调）
  ⑦ 本周大事：新闻联播里的大盘级条目（自动）+ weekly_notes.json 里人工整理、带出处的外部事件（可选）
"""
import os, json, datetime as dt, urllib.request, csv, io
import pandas as pd, numpy as np

DIR = os.path.dirname(os.path.abspath(__file__))
EXTRA_IDX = {"上证50": "sh000016", "中证500": "sh000905", "创业板指": "sz399006", "科创50": "sh000688"}
FRED_IDS = {"美2年期国债": "DGS2", "美10年期国债": "DGS10", "美10年实际利率": "DFII10", "布伦特原油": "DCOILBRENTEU", "VIX恐慌指数": "VIXCLS"}

# 「数据怎么说」的固定门槛（写死，不看结果调）
TH_BREADTH_WEAK = 0.30      # 行业上涨占比 < 30% 算普跌
TH_NARROW = 3.0             # 领涨第一名比中位数高 3 倍以上的绝对差（百分点）且上涨占比低 → 行情很窄
TH_RATE_BP = 15             # 美 2 年期一周上行 ≥15 个基点算明显收紧
TH_OIL = 5.0                # 布伦特一周涨 ≥5% 算明显上涨
TH_TURNOVER = 5.0           # 成交额周变化超过 ±5% 才算放量/缩量
TH_HK_WORSE = 1.0           # 恒生科技比沪深300 多跌 1 个百分点以上
TH_MARGIN = 0.3             # 融资余额周变化绝对值 <0.3% 算基本持平
NEWS_NOISE = ("联播快讯", "通电话", "会见", "会谈")


def _ser(rows):
    return pd.Series({pd.Timestamp(a): float(b) for a, b in rows}).sort_index()


def _pct(a, b):
    try:
        return round((float(b) / float(a) - 1) * 100, 2)
    except Exception:
        return None


def last_full_week(dates):
    """dates: 升序交易日（Timestamp）。返回最近一个「已经走完」的交易周的日期列表，以及前一个交易周。"""
    s = pd.Series(dates, index=dates)
    key = s.map(lambda d: (d.isocalendar()[0], d.isocalendar()[1]))
    weeks = list(dict.fromkeys(key.tolist()))
    last_day = dates[-1]
    cur = weeks[-1]
    cur_days = [d for d, k in zip(dates, key) if k == cur]
    # 一周算「走完」的判断（2026-09-28 修）：
    # 🔴 原来只认「最后一个交易日是周五」，碰上中秋这种周五休市（2026-09-25）就永远判为没走完，
    # 周总结会一直停在上上周。现在先看它是不是本自然周：不是本周＝早就走完了；
    # 是本周的话，才要求「周五收盘后」或「已经到周末」。
    now = dt.datetime.now()
    today = now.date()
    this_week = (today.isocalendar()[0], today.isocalendar()[1])
    if cur != this_week:
        done = True
    else:
        done = (last_day.weekday() == 4 and (now.date() > last_day.date() or now.hour >= 15)) or today.weekday() >= 5
    if not done and len(weeks) >= 2:
        cur = weeks[-2]
    wi = weeks.index(cur)
    w_days = [d for d, k in zip(dates, key) if k == cur]
    p_days = [d for d, k in zip(dates, key) if k == weeks[wi - 1]] if wi >= 1 else []
    return w_days, p_days


def _fred(sid, start):
    url=f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
    if start:
        url+='&cosd='+start
    raw=urllib.request.urlopen(url, timeout=15).read().decode()
    rows = [[a, float(b)] for a, b in list(csv.reader(io.StringIO(raw)))[1:] if len(b) and b not in (".", "NA")]
    return _ser(rows)


def _asof(s, d):
    s = s[s.index <= d]
    return float(s.iloc[-1]) if len(s) else None


def build(OUT, mg=None, d2=None, r10=None, plan=None):
    import akshare as ak
    IX = OUT.get("指数") or {}
    hs = IX.get("沪深300") or {}
    base = _ser(hs.get("日线1年") or [])
    if len(base) < 15:
        return None
    w, p = last_full_week(list(base.index))
    if not w or not p:
        return None
    d0, d1, p0 = p[-1], w[-1], (p[0] - pd.Timedelta(days=1))
    res = {"周": f"{w[0].strftime('%Y-%m-%d')} → {w[-1].strftime('%Y-%m-%d')}", "起": str(w[0].date()), "止": str(d1.date()),
           "对比基准日": str(d0.date()), "交易日数": len(w)}

    # ① 指数
    rows = []
    series = {nm: _ser((IX.get(nm) or {}).get("日线1年") or []) for nm in ["上证指数", "深证成指", "沪深300", "中证1000"]}
    amts = {}
    for nm, sym in EXTRA_IDX.items():
        try:
            d = plan.index(sym) if plan else ak.stock_zh_index_daily_tx(symbol=sym); d["date"] = pd.to_datetime(d["date"]); d = d.set_index("date").sort_index()
            series[nm] = d["close"].astype(float)
        except Exception:
            pass
    for nm in ["上证指数", "深证成指"]:
        try:
            sym = {"上证指数": "sh000001", "深证成指": "sz399001"}[nm]
            d = plan.index(sym) if plan else ak.stock_zh_index_daily_tx(symbol=sym)
            d["date"] = pd.to_datetime(d["date"]); d = d.set_index("date").sort_index()
            amts[nm] = d["amount"].astype(float)
        except Exception:
            pass
    order = ["上证指数", "上证50", "沪深300", "深证成指", "中证500", "中证1000", "创业板指", "科创50"]
    for nm in order:
        c = series.get(nm)
        if c is None or len(c) == 0 or d1 not in c.index or d0 not in c.index:
            continue
        prev_base = c[c.index < p[0]]
        daily = c[(c.index >= d0) & (c.index <= d1)].pct_change().dropna() * 100
        rows.append({"指数": nm, "周涨跌%": _pct(c[d0], c[d1]),
                     "前一周%": (_pct(prev_base.iloc[-1], c[d0]) if len(prev_base) else None),
                     "逐日": [[x.strftime("%m-%d"), round(float(v), 2)] for x, v in daily.items()]})
    res["指数"] = rows

    # ② 广度：90 个同花顺行业
    LH = (OUT.get("计算") or {}).get("行业日线") or {}
    ind = []
    for b, v in LH.items():
        c = _ser(v.get("收盘") or [])
        ks = set(c.index)
        if d0 not in ks or d1 not in ks:
            continue
        r = _pct(c[d0], c[d1]); am = None
        if v.get("成交额"):
            a = _ser(v["成交额"])
            aw = a[(a.index >= w[0]) & (a.index <= d1)].mean(); ap = a[(a.index >= p[0]) & (a.index <= p[-1])].mean()
            am = _pct(ap, aw) if ap and ap == ap else None
        ind.append({"行业": b, "周涨跌%": r, "成交额变化%": am})
    if ind:
        df = pd.DataFrame(ind).sort_values("周涨跌%")
        up = int((df["周涨跌%"] > 0).sum()); n = len(df)
        res["广度"] = {"行业数": n, "上涨": up, "下跌": int((df["周涨跌%"] < 0).sum()), "上涨占比": round(up / n, 3),
                      "中位数%": round(float(df["周涨跌%"].median()), 2),
                      "领涨": df.tail(5).iloc[::-1].to_dict("records"), "领跌": df.head(5).to_dict("records"),
                      "跌幅超3%的行业数": int((df["周涨跌%"] <= -3).sum())}

    # ③ 量能与杠杆
    if len(amts) == 2:
        tot = amts["上证指数"].add(amts["深证成指"], fill_value=0)
        aw = tot[(tot.index >= w[0]) & (tot.index <= d1)].mean(); ap = tot[(tot.index >= p[0]) & (tot.index <= p[-1])].mean()
        res["成交额"] = {"周日均较前周%": _pct(ap, aw), "说明": "上证指数与深证成指成交额相加，只比较变化，不报绝对值"}
    if mg is not None and len(mg):
        m = pd.Series(mg).astype(float).sort_index()
        a0, a1 = _asof(m, d0), _asof(m, d1)
        if a0 and a1:
            res["融资余额"] = {"口径": "上交所融资余额", "周初亿": round(a0 / 1e8), "周末亿": round(a1 / 1e8),
                           "周变化亿": round((a1 - a0) / 1e8), "周变化%": _pct(a0, a1),
                           "截至": str(m[m.index <= d1].index[-1].date())}

    # ④ 外部环境（美国数据用不晚于周五的最后一个观测）
    ext = []
    start = (d0 - pd.Timedelta(days=40)).strftime("%Y-%m-%d")
    for nm, sid in FRED_IDS.items():
        try:
            s = plan.fred[sid].result() if plan else _fred(sid, start)
            a0, a1 = _asof(s, d0), _asof(s, d1)
            if a0 is None or a1 is None:
                continue
            if "国债" in nm or "利率" in nm:
                ext.append({"项目": nm, "周初": a0, "周末": a1, "变化": round((a1 - a0) * 100), "单位": "个基点"})
            else:
                ext.append({"项目": nm, "周初": a0, "周末": a1, "变化": _pct(a0, a1), "单位": "%"})
        except Exception:
            pass
    for nm, sym in {"恒生指数": "HSI", "恒生科技": "HSTECH"}.items():
        try:
            d = ak.stock_hk_index_daily_sina(symbol=sym); d["date"] = pd.to_datetime(d["date"]); d = d.set_index("date").sort_index()
            c = d["close"].astype(float)
            a0, a1 = _asof(c, d0), _asof(c, d1)
            ext.append({"项目": nm, "周初": round(a0, 2), "周末": round(a1, 2), "变化": _pct(a0, a1), "单位": "%"})
        except Exception:
            pass
    res["外部"] = ext

    # ⑤ 四色灯本周每天
    try:
        H = pd.read_pickle(os.path.join(DIR, "four_hist.pkl"))
        H = H[(H.index >= w[0]) & (H.index <= d1)]
        res["四色灯逐日"] = [[x.strftime("%m-%d"), str(r.light), str(r.liq_light)] for x, r in H.iterrows()]
    except Exception:
        res["四色灯逐日"] = []

    # ⑥ 数据怎么说（固定门槛，机械生成）
    say = []
    ix = {r["指数"]: r for r in rows}
    br = res.get("广度") or {}
    if ix:
        dn = [r["指数"] for r in rows if (r["周涨跌%"] or 0) < 0]
        say.append(f"主要指数 {len(rows)} 个里有 {len(dn)} 个下跌。" + ("" if not rows else
                   f"跌得最多的是{min(rows, key=lambda r: r['周涨跌%'])['指数']}（{min(r['周涨跌%'] for r in rows):+.2f}%），"
                   f"表现最好的是{max(rows, key=lambda r: r['周涨跌%'])['指数']}（{max(r['周涨跌%'] for r in rows):+.2f}%）。"))
    if br:
        txt = f"{br['行业数']} 个行业里只有 {br['上涨']} 个上涨、{br['下跌']} 个下跌，涨跌幅中位数 {br['中位数%']:+.2f}%，" \
              f"{br['跌幅超3%的行业数']} 个行业跌超 3%。"
        if br["上涨占比"] < TH_BREADTH_WEAK:
            txt = "普跌：" + txt + "指数跌幅不大，但多数股票和行业跌得比指数深。"
        say.append(txt)
        top = br["领涨"][0] if br.get("领涨") else None
        if top and br["上涨占比"] < TH_BREADTH_WEAK and (top["周涨跌%"] - br["中位数%"]) >= TH_NARROW:
            say.append(f"赚钱面很窄：领涨的{top['行业']}涨 {top['周涨跌%']:+.2f}%，比行业中位数高 {top['周涨跌%'] - br['中位数%']:.1f} 个百分点，其余大多在跌。")
    tv = (res.get("成交额") or {}).get("周日均较前周%")
    if tv is not None:
        if tv <= -TH_TURNOVER:
            say.append(f"缩量下跌：两市日均成交额比前一周少 {abs(tv):.1f}%，是买的人少了，不是恐慌性抛售放量。")
        elif tv >= TH_TURNOVER:
            say.append(f"放量：两市日均成交额比前一周多 {tv:.1f}%。")
        else:
            say.append(f"成交额和前一周差不多（{tv:+.1f}%）。")
    mgw = res.get("融资余额")
    if mgw:
        if abs(mgw["周变化%"]) < TH_MARGIN:
            say.append(f"杠杆资金基本持平：沪市融资余额一周变化 {mgw['周变化亿']:+d} 亿元（{mgw['周变化%']:+.2f}%，数据截至 {mgw['截至']}）。")
        else:
            say.append(f"杠杆资金{'在撤' if mgw['周变化亿'] < 0 else '在加'}：沪市融资余额一周{'减少' if mgw['周变化亿'] < 0 else '增加'} {abs(mgw['周变化亿'])} 亿元（{mgw['周变化%']:+.2f}%，数据截至 {mgw['截至']}）。")
    e = {x["项目"]: x for x in ext}
    if "美2年期国债" in e and e["美2年期国债"]["变化"] >= TH_RATE_BP:
        t = f"外部利率明显收紧：美国 2 年期国债收益率一周上行 {e['美2年期国债']['变化']} 个基点（{e['美2年期国债']['周初']:.2f}% → {e['美2年期国债']['周末']:.2f}%）"
        if "美10年实际利率" in e:
            t += f"，10 年实际利率上行 {e['美10年实际利率']['变化']} 个基点"
        say.append(t + "。这正是四色灯里「保险灯」看的方向。")
    if "布伦特原油" in e and (e["布伦特原油"]["变化"] or 0) >= TH_OIL:
        say.append(f"油价大涨：布伦特原油一周涨 {e['布伦特原油']['变化']:+.1f}%（{e['布伦特原油']['周初']:.1f} → {e['布伦特原油']['周末']:.1f} 美元）。")
    if "恒生科技" in e and "沪深300" in ix and e["恒生科技"]["变化"] is not None:
        gap = e["恒生科技"]["变化"] - ix["沪深300"]["周涨跌%"]
        if gap <= -TH_HK_WORSE:
            say.append(f"港股跌得更多：恒生科技一周 {e['恒生科技']['变化']:+.2f}%，比沪深300 多跌 {abs(gap):.1f} 个百分点——对海外利率更敏感的市场跌得更深，和外部收紧的方向一致。")
    fl = res.get("四色灯逐日") or []
    if fl:
        ls = [x[1] for x in fl]
        say.append("四色灯本周：" + ("每天都是「" + ls[0] + "」" if len(set(ls)) == 1 else "、".join(f"{d} {l}" for d, l, _ in fl)) + "。")
    res["数据怎么说"] = say

    # ⑦ 本周大事
    news = []
    for it in ((OUT.get("新闻") or {}).get("近7天大盘级") or []):
        dd = it.get("日", "")
        try:
            day = pd.Timestamp(f"{d1.year}-{dd}")
        except Exception:
            continue
        if w[0] <= day <= d1 and not any(k in it.get("标题", "") for k in NEWS_NOISE):
            news.append({"日": dd, "标题": it.get("标题", ""), "来源": "新闻联播（自动筛选的大盘级条目）"})
    res["国内大事"] = news
    try:
        notes = json.load(open(os.path.join(DIR, "weekly_notes.json"), encoding="utf-8"))
        res["外部事件"] = notes.get(res["止"]) or []
    except Exception:
        res["外部事件"] = []
    return res


if __name__ == "__main__":
    A = json.load(open(os.path.join(DIR, "astock_data.json"), encoding="utf-8"))
    print(json.dumps(build(A), ensure_ascii=False, indent=1)[:6000])
