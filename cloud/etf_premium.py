#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨境 ETF 的溢价率（2026-09-17 建，用户指定两只）：标普500ETF博时 513500、纳斯达克100ETF招商 159659。

**溢价率是什么**：这两只基金买的是美国股票，它手里那篮子股票值多少钱，叫「净值」；
在上海/深圳交易所买卖它的价格，叫「场内价」。场内价比净值贵多少，就是溢价率：

    溢价率 = 场内价 ÷ 净值 − 1

**为什么要看**：这两只是 QDII（拿国家批的外汇额度去买外国资产），额度用完就限制申购，
新的份额造不出来，套利机制被掐断，价格可以长期比净值贵一大截。溢价越高，说明你为同样一篮子
美国股票多付的钱越多——同样看多美股，溢价 10% 意味着你一进场就先亏这 10%（等溢价回落时体现）。

**口径（2026-09-28 改）**：当前溢价和历史溢价**用同一种算法**——
某一天的场内收盘价 ÷ 基金当天公布的单位净值 − 1。所以「当前」指的是**最近一个既有收盘价又有净值的交易日**，
页面上会把这个日期写出来。QDII 净值一般晚一到两天公布，因此这个日期通常比今天早一两天。
分位＝当前溢价在最近一年这条序列里从低到高排第几；口径一致，分位才可比。
另外单独给一个「最新场内价」（腾讯实时行情），只报价格不算溢价，因为那天的净值还没出来。

🔴 原来当前溢价走东方财富的实时估值 IOPV，2026-09-28 起该接口在本机被拒（Connection aborted），
整块取数失败（0/2）。改成上面这种同口径算法后不再依赖东财。

数据来源：场内收盘价走新浪，单位净值走天天基金净值接口（一页只回 20 条，要翻页），最新场内价走腾讯实时行情。
东方财富的 ETF 接口（实时与历史）在本机都被拒，已全部绕开。
"""
import json, urllib.request, datetime as dt
import pandas as pd, numpy as np

ETFS = [("513500", "标普500ETF博时", "标普500"), ("159659", "纳斯达克100ETF招商", "纳斯达克100")]
NAV_URL = ("https://api.fund.eastmoney.com/f10/lsjz?fundCode={code}"
           "&pageIndex={p}&pageSize={n}&startDate=&endDate=")
HDR = {"Referer": "https://fundf10.eastmoney.com/", "User-Agent": "Mozilla/5.0"}


def _nav(code, pages=14):
    """基金每日单位净值（天天基金 f10 接口）。
    🔴 这个接口不管 pageSize 填多少，一页只回 20 条，只能翻页；14 页约 280 个交易日，够算一年。"""
    from concurrent.futures import ThreadPoolExecutor
    def fetch_page(i):
        req = urllib.request.Request(NAV_URL.format(code=code, n=20, p=i), headers=HDR)
        with urllib.request.urlopen(req, timeout=20) as response:
            d = json.load(response)
        return (d.get("Data") or {}).get("LSJZList") or []

    got = {}
    # Preserve page order and stop on the first empty page, as in the sequential collector.
    with ThreadPoolExecutor(max_workers=3) as pool:
        for rows in pool.map(fetch_page,range(1,pages+1)):
            if not rows: break
            for r in rows:
                if r.get("DWJZ"): got[r["FSRQ"]] = float(r["DWJZ"])
    return pd.Series(got).sort_index()


def _close(code, days=420):
    """场内收盘价。🔴 东财 push2his 在本机被拒（Connection aborted），走新浪。"""
    import akshare as ak
    sym = ("sh" if code.startswith(("5", "6")) else "sz") + code
    h = ak.fund_etf_hist_sina(symbol=sym)
    s = pd.Series({str(d)[:10]: float(v) for d, v in zip(h["date"], h["close"])}).sort_index()
    return s[s.index >= str(dt.date.today() - dt.timedelta(days=days))]


def _pct(series, value):
    s = series.dropna()
    if len(s) < 30 or value is None:
        return None
    return round(float((s <= value).mean() * 100), 1)


def _spot_tx(code):
    """最新场内价（腾讯实时行情，不需要 key）。返回 (价格, 涨跌%, 日期)。"""
    sym = ("sh" if code.startswith(("5", "6")) else "sz") + code
    req = urllib.request.Request(f"https://qt.gtimg.cn/q={sym}", headers={"User-Agent": "Mozilla/5.0"})
    f = urllib.request.urlopen(req, timeout=15).read().decode("gbk").split("~")
    return float(f[3]), float(f[32]), f[30][:8]


def build():
    out = []
    for code, name, track in ETFS:
        row = {"代码": code, "名称": name, "跟踪": track}
        try:
            px, chg, d = _spot_tx(code)
            row.update({"最新场内价": round(px, 3), "当日涨跌%": round(chg, 2),
                        "场内价日期": f"{d[:4]}-{d[4:6]}-{d[6:8]}"})
        except Exception as e:
            row["行情错误"] = str(e)[:50]
        try:
            nav, cls = _nav(code), _close(code)
            df = pd.concat([cls.rename("close"), nav.rename("nav")], axis=1).dropna()
            prem_all = (df["close"] / df["nav"] - 1) * 100
            prem = prem_all[prem_all.index >= str(dt.date.today() - dt.timedelta(days=365))]
            if len(prem) >= 30:
                cur = float(prem.iloc[-1])
                row.update({"当前溢价%": round(cur, 2), "溢价基准日": str(prem.index[-1]),
                            "当日收盘价": round(float(df["close"].iloc[-1]), 3),
                            "当日净值": round(float(df["nav"].iloc[-1]), 4),
                            "一年分位%": _pct(prem, cur), "一年最低%": round(float(prem.min()), 2),
                            "一年最高%": round(float(prem.max()), 2), "一年中位%": round(float(prem.median()), 2),
                            "历史天数": int(len(prem)), "净值截至": str(prem.index[-1]),
                            "近60日": [[d_, round(float(v), 2)] for d_, v in prem.tail(60).items()]})
        except Exception as e:
            row["历史错误"] = str(e)[:50]
        out.append(row)
    return {"生成时间": dt.datetime.now().strftime("%F %T"), "基金": out,
            "口径": {"溢价率": "同一天的场内收盘价 ÷ 基金当天公布的单位净值 − 1；当前值取最近一个既有收盘价又有净值的交易日（页面上写明是哪天），当前与历史同口径",
                   "为什么会有溢价": "两只都是 QDII，外汇额度有限、常年限制申购，新份额造不出来，套利机制被掐断，价格可以长期比净值贵",
                   "怎么用": "溢价越高，买同一篮子美国股票要多付的钱越多；分位说明现在这个溢价在最近一年里算高还是算低",
                   "最新场内价": "腾讯实时行情，只报价格不算溢价——那天的净值还没公布",
                   "来源": "新浪（场内收盘价）、天天基金（每日单位净值）、腾讯（最新场内价）"}}


if __name__ == "__main__":
    r = build()
    for f in r.get("基金", []):
        print(f"{f['名称']}（{f['代码']}，跟踪{f['跟踪']}）")
        print(f"  溢价基准日 {f.get('溢价基准日')}：收盘 {f.get('当日收盘价')} ÷ 净值 {f.get('当日净值')} → 溢价 {f.get('当前溢价%')}%"
              f"  ｜ 最新场内价 {f.get('最新场内价')}（{f.get('场内价日期')}）")
        print(f"  一年：分位 {f.get('一年分位%')}%  区间 {f.get('一年最低%')}% ~ {f.get('一年最高%')}%  "
              f"中位 {f.get('一年中位%')}%  样本 {f.get('历史天数')} 天  净值截至 {f.get('净值截至')}")
        if f.get("错误") or f.get("历史错误"): print("  🔴", f.get("错误"), f.get("历史错误"))
