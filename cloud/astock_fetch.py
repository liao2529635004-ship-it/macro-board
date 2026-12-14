#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A股看板取数器：指数多级别技术面 + 国债全曲线 + 宏观 + 政策硬数据 + 新闻联播机械筛选
只输出实际抓到的数据；取不到写 null 并记入数据源状态。"""
import ssl, json, datetime as dt, os
_o=ssl.SSLContext.set_ciphers
def _p(self,c):
    try: return _o(self,c)
    except ssl.SSLError:
        try: return _o(self,c.replace('@SECLEVEL=1','').strip(': ') or 'DEFAULT')
        except ssl.SSLError: return None
ssl.SSLContext.set_ciphers=_p

OUT={"生成时间_UTC":dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
     "数据源状态":{},"指数":{},"国债":{},"宏观":{},"政策":{},"新闻":{},"计算":{},"判断":{}}
def mark(k,ok,m=""): OUT["数据源状态"][k]=("OK" if ok else "FAIL:"+m)

from network_resilience import install as _install_network_retries
_install_network_retries()
import akshare as ak, pandas as pd

# ---------- 技术面 ----------
def ema(s,n): return s.ewm(span=n,adjust=False).mean()
def macd_state(close, unfinished=False):
    dif=ema(close,12)-ema(close,26); dea=ema(dif,9)
    sign=(dif>dea); cross=None
    for i in range(len(sign)-1,0,-1):
        if bool(sign.iloc[i])!=bool(sign.iloc[i-1]): cross=close.index[i]; break
    return {"状态":"金叉" if bool(sign.iloc[-1]) else "死叉",
            "DIF":round(float(dif.iloc[-1]),2),"DEA":round(float(dea.iloc[-1]),2),
            "柱":round(float((dif-dea).iloc[-1]),2),
            "最近交叉":str(cross)[:10] if cross is not None else "样本内无",
            "持续根数":int((sign==sign.iloc[-1])[::-1].cummin().sum()),
            "未走完":bool(unfinished)}
def agg_last(c, freq):
    """按周/月聚合但索引保留真实最后交易日（避免 resample 贴出未来的日历标签）"""
    grp={}
    for d,v in c.items():
        k=(f"{d.isocalendar().year}-W{d.isocalendar().week:02d}" if freq=="W" else d.strftime("%Y-%m"))
        grp[k]=(d,v)
    ks=sorted(grp)
    return pd.Series([grp[k][1] for k in ks], index=[grp[k][0] for k in ks]), ks[-1]
def px_flags(c):
    """位置标记：基于价格序列的事实状态，不含预测"""
    f=[]; cur=float(c.iloc[-1])
    hi250=float(c.tail(250).max()); lo250=float(c.tail(250).min())
    hi20=float(c.tail(20).max()); lo20=float(c.tail(20).min())
    if cur>=hi250: f.append("一年新高")
    elif cur<=lo250: f.append("一年新低")
    elif cur>=hi20: f.append("20日新高")
    elif cur<=lo20: f.append("20日新低")
    r=c.pct_change().dropna(); run=0
    for x in r.iloc[::-1]:
        if x>0 and run>=0: run+=1
        elif x<0 and run<=0: run-=1
        else: break
    if run>=3: f.append("连涨%d天"%run)
    if run<=-3: f.append("连跌%d天"%(-run))
    if len(r) and abs(float(r.iloc[-1]))>=0.02: f.append("单日波动超2%")
    return f
def ma_layout(c):
    m5,m10,m20,m60=[float(c.tail(n).mean()) for n in (5,10,20,60)]
    cur=float(c.iloc[-1])
    if cur>m5>m10>m20: lay="多头排列"
    elif cur<m5<m10<m20: lay="空头排列"
    else: lay="纠缠"
    return {"MA5":round(m5,1),"MA10":round(m10,1),"MA20":round(m20,1),"MA60":round(m60,1),
            "排列":lay,"站上MA20":cur>m20,"站上MA60":cur>m60}

THS_MAP={"电力设备":["电网设备","电池","光伏设备","风电设备","电机","其他电源设备"],"建筑装饰":["建筑装饰"],
 "通信":["通信设备","通信服务"],"计算机":["软件开发","IT服务","计算机设备"],"交通运输":["港口航运","公路铁路运输","物流","机场航运"],
 "公用事业":["电力","燃气"],"建筑材料":["建筑材料"],"机械设备":["工程机械","通用设备","专用设备","自动化设备","轨交设备"],
 "电子":["半导体","元件","光学光电子","消费电子","电子化学品","其他电子"],"家用电器":["白色家电","黑色家电","小家电","厨卫电器"],
 "汽车":["汽车整车","汽车零部件","汽车服务及其他"],"商贸零售":["零售","互联网电商","贸易"],"非银金融":["证券","保险","多元金融"],
 "银行":["银行"],"房地产":["房地产"],"食品饮料":["白酒","饮料制造","食品加工制造"],"社会服务":["旅游及酒店","教育","其他社会服务"],
 "美容护理":["美容护理"],"纺织服饰":["服装家纺","纺织制造"],"轻工制造":["家居用品","包装印刷","造纸"],
 "农林牧渔":["养殖业","种植业与林业","农产品加工"],"传媒":["文化传媒","影视院线","游戏"],"国防军工":["军工电子","军工装备"],
 "煤炭":["煤炭开采加工"],"石油石化":["油气开采及服务","石油加工贸易"],"有色金属":["工业金属","贵金属","小金属","能源金属","金属新材料"],
 "钢铁":["钢铁"],"基础化工":["化学原料","化学制品","化学纤维","塑料制品","橡胶制品","农化制品","非金属材料"],
 "医药生物":["化学制药","生物制品","中药","医疗器械","医疗服务","医药商业"],"环保":["环保设备","环境治理"],"综合":["综合"]}
SW_SECTORS={k:k for k in THS_MAP}
STYLE_FAMILY={"内需消费":["商贸零售","家用电器","汽车","食品饮料","社会服务","美容护理","纺织服饰","轻工制造","农林牧渔"],
 "科技成长":["电子","计算机","通信","传媒","国防军工","电力设备","机械设备"],
 "周期资源":["煤炭","石油石化","有色金属","钢铁","基础化工","建筑材料"],
 "金融地产":["银行","非银金融","房地产","建筑装饰"],
 "公用防御":["公用事业","交通运输","医药生物","环保"]}
from parallel_fetch import Collection
_plan=Collection(sorted({b for group in THS_MAP.values() for b in group}))


def _sina_rt():
    """新浪【完整】报价：含开/高/低/收。
    🔴 2026-09-01 修：原用 s_ 简版只有收盘价，补当日时 open=high=low=close，
    导致当天振幅被记为 0、20日平均振幅系统性偏低约 4 个分位点、约9%的交易日灯档被压低一档且单向偏绿。"""
    import urllib.request
    try:
        r=urllib.request.Request("https://hq.sinajs.cn/list=sh000300,sh000001,sz399001,sh000852",
            headers={"Referer":"https://finance.sina.com.cn/","User-Agent":"Mozilla/5.0"})
        t=urllib.request.urlopen(r,timeout=15).read().decode("gbk")
        out={}
        for line in t.strip().split("\n"):
            if 'hq_str_' in line and '"' in line:
                code=line.split("hq_str_")[1].split("=")[0]
                p=line.split('"')[1].split(",")
                if len(p)>=6 and p[3]:
                    out[code]={"open":float(p[1]),"pc":float(p[2]),"close":float(p[3]),
                               "high":float(p[4]),"low":float(p[5])}
        return out
    except Exception: return {}
_RT=_sina_rt()

def idx_daily(sym):
    """铁律二：腾讯优先 → 新浪日线兜底；若都缺当日，用新浪实时快照补当日收盘（铁律一）"""
    d=None; src=None
    try:
        t=_plan.index(sym)
        if len(t)>100: d=t.rename(columns={"amount":"volume"}); src="腾讯"
    except Exception: pass
    if d is None:
        d=ak.stock_zh_index_daily(symbol=sym).copy(); src="新浪日线"
    # 补当日：交易日收盘后若日线源仍缺今天，用实时快照追加一行
    try:
        today=dt.date.today().isoformat()
        last=str(d["date"].iloc[-1])[:10]
        rt=_RT.get(sym)
        now=dt.datetime.now()
        if rt and last<today and now.weekday()<5 and (now.hour>15 or (now.hour==15 and now.minute>=5)):
            row={c:None for c in d.columns}
            row.update({"date":today,"close":rt["close"],"open":rt["open"],
                        "high":rt["high"],"low":rt["low"]})   # 用真实高低价，勿再合成
            if not (rt["high"]>0 and rt["low"]>0 and rt["high"]>=rt["low"]):
                raise ValueError("实时报价高低价异常，放弃补当日")
            d=pd.concat([d,pd.DataFrame([row])],ignore_index=True)
            src=src+"+实时补当日"
    except Exception: pass
    d["_src"]=src
    return d

IDX=[("上证指数","sh000001"),("深证成指","sz399001"),("沪深300","sh000300"),("中证1000","sh000852")]
for nm,sym in IDX:
    try:
        q=idx_daily(sym)
        q["date"]=pd.to_datetime(q["date"]); q=q.sort_values("date").set_index("date")
        c=q["close"]; cur=float(c.iloc[-1]); prev=float(c.iloc[-2])
        wk,wkk=agg_last(c,"W"); mo,mok=agg_last(c,"M")
        nowd=c.index[-1]
        wk_open=(wkk==f"{nowd.isocalendar().year}-W{nowd.isocalendar().week:02d}")
        mo_open=(mok==nowd.strftime("%Y-%m"))
        amt=float(q["volume"].iloc[-1]) if "volume" in q else None
        _src=str(q["_src"].iloc[-1]) if "_src" in q else "?"
        OUT["指数"][nm]={
            "期":str(c.index[-1])[:10],"源":_src,"收盘":round(cur,2),
            "当日涨跌%":round((cur/prev-1)*100,2),
            "回撤%":round((cur/float(c.tail(250).max())-1)*100,2),
            "MACD日K":macd_state(c.tail(400)),"MACD周K":macd_state(wk,wk_open),"MACD月K":macd_state(mo,mo_open),
            "均线":ma_layout(c),"标记":px_flags(c),
            "近120日":[[str(d)[:10],round(float(v),2)] for d,v in c.tail(120).items()],
            "日线1年":[[str(d)[:10],round(float(v),2)] for d,v in c.tail(250).items()],
            "周线5年":[[str(d)[:10],round(float(v),2)] for d,v in wk.tail(260).items()]}
        mark("指数:"+nm,True)
    except Exception as e:
        OUT["指数"][nm]=None; mark("指数:"+nm,False,str(e)[:70])

# ---------- 决策组件：警戒信号原料 ----------
try:
    act=_plan.economic(ak.stock_market_activity_legu)
    kv={str(r["item"]).strip():r["value"] for _,r in act.iterrows()}
    OUT["计算"]["市场活跃度"]={"上涨家数":float(kv.get("上涨",0)),"下跌家数":float(kv.get("下跌",0)),
        "真实涨停":float(kv.get("真实涨停",0)),"真实跌停":float(kv.get("真实跌停",0)),
        "统计时间":str(kv.get("统计日期",""))[:16]}
    mark("乐咕活跃度",True)
except Exception as e: mark("乐咕活跃度",False,str(e)[:60])
try:
    q=idx_daily("sh000300").tail(1400)
    q["amp"]=(q["high"]-q["low"])/q["close"].shift(1)*100
    a20=q["amp"].rolling(20).mean().dropna()
    cur=float(a20.iloc[-1])
    OUT["计算"]["振幅20日均值%"]=round(cur,2)
    OUT["计算"]["振幅5年分位%"]=round(float((a20<cur).mean()*100),1)
    OUT["计算"]["沪深300_MA200"]=round(float(q["close"].tail(200).mean()),1)
    mark("振幅分位",True)
except Exception as e: mark("振幅分位",False,str(e)[:60])

# ---------- 政策受益板块：同花顺实时行业(90个) 等权归并到 31 大类 vs 沪深300 超额 ----------
# 🔴 2026-09-03：申万官网滞后 1-2 个交易日，改用同花顺行业指数（盘中实时、收盘当天即有历史 K 线）。
#   moomoo 行业板块不可用：本账号为国际版，A 股行情官方不支持（memory: data-source-priority）。东财 push2 在本网络被拒。
#   31 大类名称沿用申万一级口径（政策主线与族群映射不变），每类 = 其同花顺成员行业的等权平均收益。
try:
    import os as _os; _os.environ["NO_PROXY"]="*"
    hs=OUT["指数"].get("沪深300")
    hs_ser=(hs or {}).get("近120日") or []
    def hs_ret(upto, n):
        px=[b for a,b in hs_ser if a<=upto]
        return px[-1]/px[-n-1]-1 if len(px)>n else None
    # 今日实时快照（盘中/盘后同花顺当天涨跌幅），用于历史 K 线尚未含今天时补今日
    _spot={}
    try:
        _sm=ak.stock_board_industry_summary_ths(); _spot={str(r["板块"]):float(r["涨跌幅"]) for _,r in _sm.iterrows()}
    except Exception: pass
    _today=dt.datetime.now().strftime("%Y-%m-%d")
    _hist={}; _hist_amt={}
    for _bn in sorted({b for v in THS_MAP.values() for b in v}):
        try:
            _h=_plan.industry.result()[_bn]
            _c=pd.Series([float(x) for x in _h["收盘价"]],index=[str(x)[:10] for x in _h["日期"]])
            if "成交额" in _h.columns:
                _hist_amt[_bn]=pd.Series([float(x) for x in _h["成交额"]],index=[str(x)[:10] for x in _h["日期"]])
            # 若今天是交易日、历史未含今天但快照有今天涨跌幅 → 补今日收盘
            if _today not in _c.index and _bn in _spot and dt.datetime.now().hour>=15 and dt.datetime.now().weekday()<5:
                _c.loc[_today]=_c.iloc[-1]*(1+_spot[_bn]/100)
            _hist[_bn]=_c
        except Exception: pass
    sec={}
    for nm,members in THS_MAP.items():
        ser=[_hist[b] for b in members if b in _hist]
        if not ser: sec[nm]=None; continue
        idx_=sorted(set.intersection(*[set(x.index) for x in ser]))
        if len(idx_)<3: sec[nm]=None; continue
        rets=sum((x.reindex(idx_).pct_change().fillna(0) for x in ser))/len(ser)
        c=(1+rets).cumprod(); c=[float(x) for x in c]; d_=idx_[-1]
        r1=c[-1]/c[-2]-1 if len(c)>2 else None; r20=c[-1]/c[-21]-1 if len(c)>21 else None; r60=c[-1]/c[-61]-1 if len(c)>61 else None
        b1=hs_ret(d_,1); b20=hs_ret(d_,20); b60=hs_ret(d_,60)
        sec[nm]={"期":d_,"成员":len(ser),
            "当日相对超额%":round((r1-b1)*100,2) if (r1 is not None and b1 is not None) else None,
            "涨20日%":round(r20*100,1) if r20 is not None else None,"涨60日%":round(r60*100,1) if r60 is not None else None,
            "超额20日%":round((r20-b20)*100,1) if (r20 is not None and b20 is not None) else None,
            "超额60日%":round((r60-b60)*100,1) if (r60 is not None and b60 is not None) else None}
    OUT["计算"]["板块超额"]=sec
    # 2026-09-15：给「周总结」用——90 个同花顺行业近 30 个交易日的收盘与成交额
    OUT["计算"]["行业日线"]={b:{"收盘":[[d,round(float(v),3)] for d,v in _hist[b].tail(30).items()],
                              "成交额":([[d,float(v)] for d,v in _hist_amt[b].tail(30).items()] if b in _hist_amt else None)}
                           for b in _hist}
    OUT["计算"]["板块来源"]=f"同花顺行业指数 {len(_hist)}/90 个，等权归并为 31 大类；今日快照 {'有' if _spot else '无'}"
    day_ex={nm:v["当日相对超额%"] for nm,v in sec.items() if v and v.get("当日相对超额%") is not None}
    if day_ex:
        import statistics as _st
        fam={}
        for f,ms in STYLE_FAMILY.items():
            vs=[day_ex[m] for m in ms if m in day_ex]
            if vs: fam[f]={"平均超额%":round(_st.mean(vs),2),"同向上涨数":sum(1 for x in vs if x>=1.0),"成员数":len(vs),"同向下跌数":sum(1 for x in vs if x<=-1.0)}
        OUT["计算"]["族群共振"]=fam
        OUT["计算"]["板块归族"]={m:f for f,ms in STYLE_FAMILY.items() for m in ms}
    okn=sum(1 for v in sec.values() if v)
    mark("行业板块(同花顺)",okn>=25,f"{okn}/{len(THS_MAP)}")
except Exception as e: mark("行业板块(同花顺)",False,str(e)[:60])

# ---------- 国债全曲线（中债官方） ----------
try:
    d0=(dt.date.today()-dt.timedelta(days=45)).strftime("%Y%m%d")
    b=_plan.bonds.result()
    g=b[b["曲线名称"]=="中债国债收益率曲线"].copy().sort_values("日期")
    TENORS=["3月","6月","1年","3年","5年","7年","10年","30年"]
    last=g.iloc[-1]; prev=g.iloc[-2] if len(g)>1 else last
    import datetime as _dt
    tgt=pd.to_datetime(last["日期"])-pd.Timedelta(days=30)
    older=g[pd.to_datetime(g["日期"])<=tgt]
    ago=older.iloc[-1] if len(older) else g.iloc[0]
    OUT["国债"]={"期":str(last["日期"])[:10],
        "曲线_今日":[[t,round(float(last[t]),4)] for t in TENORS if pd.notna(last[t])],
        "曲线_月前":[[t,round(float(ago[t]),4)] for t in TENORS if pd.notna(ago[t])],
        "月前日期":str(ago["日期"])[:10],
        "10年":round(float(last["10年"]),4),"30年":round(float(last["30年"]),4),
        "10年当日bp":round((float(last["10年"])-float(prev["10年"]))*100,1),
        "30年当日bp":round((float(last["30年"])-float(prev["30年"]))*100,1),
        "期限利差30减10bp":round((float(last["30年"])-float(last["10年"]))*100,1),
        "20年说明":"中债官方收益率曲线接口无 20 年期（仅 3月/6月/1年/3年/5年/7年/10年/30年），长端以 30 年呈现"}
    mark("国债曲线",True)
except Exception as e:
    OUT["国债"]=None; mark("国债曲线",False,str(e)[:70])

# ---------- 宏观：PMI/CPI/PPI + M1M2 + 社融 ----------
def head1(key,fn,col):
    try:
        r=_plan.economic(fn).head(1).iloc[0]
        OUT["宏观"][key]={"期":str(r.iloc[0]),"值":(None if pd.isna(r[col]) else float(r[col]))}
        mark("宏观:"+key,True);
    except Exception as e: OUT["宏观"][key]=None; mark("宏观:"+key,False,str(e)[:60])
head1("PPI同比",ak.macro_china_ppi,"当月同比增长")
head1("CPI同比",ak.macro_china_cpi,"全国-同比增长")
head1("制造业PMI",ak.macro_china_pmi,"制造业-指数")
head1("非制造业PMI",ak.macro_china_pmi,"非制造业-指数")
head1("M1同比",ak.macro_china_money_supply,"货币(M1)-同比增长")
head1("M2同比",ak.macro_china_money_supply,"货币和准货币(M2)-同比增长")
head1("新增信贷当月",ak.macro_china_new_financial_credit,"当月")
head1("新增信贷累计同比",ak.macro_china_new_financial_credit,"累计-同比增长")
try:
    cr=_plan.economic(ak.macro_china_new_financial_credit).head(120)
    OUT["计算"]["单月新增贷款序列"]=[[str(r.iloc[0]).replace("年","-").replace("月份",""),
        (None if pd.isna(r["当月"]) else float(r["当月"]))] for _,r in cr.iloc[::-1].iterrows()]
    mark("宏观:贷款序列",True)
except Exception as e: mark("宏观:贷款序列",False,str(e)[:60])
try:
    p=_plan.economic(ak.macro_china_ppi).head(120); q=_plan.economic(ak.macro_china_cpi).head(120); m=_plan.economic(ak.macro_china_pmi).head(120)
    OUT["计算"]["PPI序列"]=[[str(r.iloc[0]),float(r["当月同比增长"])] for _,r in p.iloc[::-1].iterrows()]
    OUT["计算"]["CPI序列"]=[[str(r.iloc[0]),float(r["全国-同比增长"])] for _,r in q.iloc[::-1].iterrows()]
    OUT["计算"]["PMI序列"]=[[str(r.iloc[0]),float(r["制造业-指数"])] for _,r in m.iloc[::-1].iterrows()]
    mark("宏观:序列",True)
except Exception as e: mark("宏观:序列",False,str(e)[:60])
try:
    d=_plan.economic(ak.macro_china_shrzgm).copy(); d["ym"]=d["月份"].astype(str); d=d.sort_values("ym").reset_index(drop=True)
    d["sf"]=pd.to_numeric(d["社会融资规模增量"],errors="coerce")
    d["ln"]=pd.to_numeric(d["其中-人民币贷款"],errors="coerce")
    # 🔴 2026-09-03：商务部源（akshare）停在 202604，东财已下线社融页。改为央行官网「社会融资规模增量统计表」补到最新月：
    #   索引页 /diaochatongjisi/116219/116319/{年}ntjsj/shrzgm/index.html 是服务端渲染，第一个 attachDir .htm 即当年增量表（gb18030）。
    _src="商务部(akshare)"
    try:
        import urllib.request as _ur, io as _io, re as _re
        _hdr={"User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126"}
        _rows=[]
        for _y in (dt.datetime.now().year, dt.datetime.now().year-1):
            try:
                _idx=_ur.urlopen(_ur.Request(f"https://www.pbc.gov.cn/diaochatongjisi/116219/116319/{_y}ntjsj/shrzgm/index.html",headers=_hdr),timeout=30).read().decode("utf-8","ignore")
                _m=_re.findall(r"attachDir/\d{4}/\d{2}/\d+\.htm",_idx)
                if not _m: continue
                _t=_ur.urlopen(_ur.Request("https://www.pbc.gov.cn/diaochatongjisi/"+_m[0],headers=_hdr),timeout=30).read().decode("gb18030","ignore")
                _tb=pd.read_html(_io.StringIO(_t))[0]
                for _,_r in _tb.iterrows():
                    _k=str(_r.iloc[0]).strip()
                    if _re.fullmatch(r"\d{4}\.\d{2}",_k):
                        _rows.append({"ym":_k.replace(".",""),"sf":pd.to_numeric(_r.iloc[1],errors="coerce"),"ln":pd.to_numeric(_r.iloc[2],errors="coerce")})
            except Exception: pass
        if _rows:
            _pb=pd.DataFrame(_rows).dropna(subset=["sf"]).drop_duplicates("ym").sort_values("ym")
            _akmax=d["ym"].max(); _new=_pb[_pb["ym"]>_akmax]
            if len(_new):
                d=pd.concat([d[["ym","sf","ln"]],_new[["ym","sf","ln"]]],ignore_index=True).sort_values("ym").reset_index(drop=True)
                _src=f"商务部(akshare)至{_akmax} + 央行官网至{d['ym'].max()}"
        OUT["宏观"]["社融来源"]=_src
    except Exception as _e: OUT["宏观"]["社融来源"]=_src+f"（央行补数失败:{str(_e)[:40]}）"
    G=1401879.2
    d["r12"]=d["sf"].rolling(12).sum(); d["l12"]=d["ln"].rolling(12).sum()
    d["ci"]=(d["r12"]-d["r12"].shift(12))/G*100; d["cl"]=(d["l12"]-d["l12"].shift(12))/G*100
    v=d.dropna(subset=["ci"]); L=v.iloc[-1]
    OUT["宏观"]["社融最新观测月"]=str(L["ym"])
    OUT["计算"]["信贷脉冲_社融口径%"]=round(float(L["ci"]),2)
    OUT["计算"]["信贷脉冲_贷款口径%"]=round(float(L["cl"]),2)
    OUT["计算"]["12个月滚动新增社融_万亿"]=round(float(L["r12"])/10000,2)
    OUT["计算"]["信贷脉冲序列"]=[[str(r["ym"]),round(float(r["ci"]),2),round(float(r["cl"]),2)] for _,r in v.tail(120).iterrows()]
    r6=d.tail(6)
    OUT["计算"]["社融结构近6月"]=[{"月":str(r["ym"]),"社融亿":round(float(r["sf"])),"贷款亿":round(float(r["ln"])),
        "非贷款占比%":round((1-float(r["ln"])/float(r["sf"]))*100,1) if r["sf"] else None} for _,r in r6.iterrows()]
    mark("宏观:社融",True)
except Exception as e: mark("宏观:社融",False,str(e)[:70])

# ---------- 政策硬数据：LPR + 存准率 ----------
try:
    l=_plan.economic(ak.macro_china_lpr).dropna(subset=["LPR1Y"]).tail(24)
    cur=l.iloc[-1]
    chg=l[(l["LPR1Y"].diff()!=0)|(l["LPR5Y"].diff()!=0)].tail(1)
    OUT["政策"]["LPR"]={"期":str(cur["TRADE_DATE"])[:10],"1年":float(cur["LPR1Y"]),"5年":float(cur["LPR5Y"]),
        "最近一次调整":str(chg.iloc[0]["TRADE_DATE"])[:10] if len(chg) else "近24期未变"}
    mark("政策:LPR",True)
except Exception as e: OUT["政策"]["LPR"]=None; mark("政策:LPR",False,str(e)[:60])
try:
    rr=_plan.economic(ak.macro_china_reserve_requirement_ratio).iloc[0]
    OUT["政策"]["存款准备金率"]={"公布":str(rr["公布时间"]),"生效":str(rr["生效时间"]),
        "大型机构":float(rr["大型金融机构-调整后"]),"调整前":float(rr["大型金融机构-调整前"])}
    mark("政策:存准率",True)
except Exception as e: OUT["政策"]["存款准备金率"]=None; mark("政策:存准率",False,str(e)[:60])

# ---------- 新闻联播：三层机械筛选（排除噪音→大盘级→行业级组合），近14天带缓存 ----------
EXCLUDE_KW=["逝世","去世","讣告","唁电","悼念","吊唁","治丧","遗体","地震","洪涝","洪灾","台风","泥石流",
            "山体滑坡","坠机","空难","沉船","事故","遇难","罹难","火灾","爆炸","抢险","救灾","慰问电",
            "军演","演习","阅兵","体育","奥运","锦标赛","联欢","文艺晚会",
            "会见","会谈","致电","祝贺","国事访问","欢迎仪式","递交国书","宴会","出访","抵达","离京","离境",
            "红色","精神文明","先进事迹","表彰","学习教育","政绩观","宣传思想","文化传承","主题教育","巡回宣讲"]
MARKET_KW=["降准","降息","逆回购","中期借贷便利","存款准备金","贷款市场报价利率","印花税","货币政策","财政政策",
           "专项债","特别国债","国债发行","平准","稳定资本市场","资本市场","股市","证券市场","上市公司",
           "IPO","注册制","退市","并购重组","化债","地方债务","房地产","楼市","中央政治局会议","中央经济工作会议",
           "国务院常务会议","五中全会","三中全会","四中全会","中国人民银行","央行","证监会","金融监管总局",
           "国家发展改革委","发改委","财政部","减税","降费","消费补贴","以旧换新","稳增长","扩大内需","促消费"]
PLAN_KW=["十五五","五年规划"]
PLAN_SUBSTANCE=["产业","投资","项目","建设","规划建议","规划纲要","改革","开放","增长目标"]
IND_WORDS=["人工智能","半导体","芯片","集成电路","新能源","光伏","风电","储能","电动汽车","智能网联","机器人",
           "低空经济","算力","数据要素","数字经济","生物医药","创新药","高端制造","装备制造","航空航天",
           "商业航天","农业","粮食","种业","基建","水利","铁路","核电","电网","特高压","文旅","养老","外贸",
           "跨境电商","矿产","稀土","黄金","石油","天然气","煤炭","钢铁","有色"]
ACTION_KW=["政策","规划","方案","意见","条例","办法","措施","行动","试点","批复","补贴","支持","扶持","专项",
           "标准","牌照","审批","集采","带量采购","整治","监管","立法","法案","关税","出口管制","白名单","目录"]
cache={}
if os.path.exists("news_cache.json"):
    try: cache=json.load(open("news_cache.json"))
    except Exception: cache={}
days=[(dt.date.today()-dt.timedelta(days=i)).strftime("%Y%m%d") for i in range(0,14)]
fetched=0
# 🔴 2026-09-01 修：原逻辑取数失败也写 cache[day]=[]，之后 `if day in cache` 永远跳过，
# 导致新闻联播从 8-25 起卡死 8 天。现在：只缓存有内容的天；空的天每次都重试。
for day in days:
    if cache.get(day): continue          # 只有非空才算已缓存
    try:
        df=ak.news_cctv(date=day)
        items=[{"title":str(r["title"]),"content":str(r["content"])} for _,r in df.iterrows()]
        if items:
            cache[day]=items; fetched+=1
        else:
            cache.pop(day,None)          # 当天尚未播出/无数据 → 不落盘，明天再试
    except Exception:
        cache.pop(day,None)
json.dump(cache,open("news_cache.json","w"),ensure_ascii=False)
avail=[d for d in days if cache.get(d)]
mark("新闻联播",bool(avail),"" if avail else "近14天均无数据")
import re as _re
def classify(it):
    """返回 (级别, 命中词, 行业) 或 None。排除词优先；专栏名【…】不参与匹配；十五五需配实质词。"""
    title=_re.sub(r"【[^】]*】","",it["title"])          # 剥掉专栏名
    if any(k in title for k in EXCLUDE_KW): return None
    text=title+it["content"]
    mk=[k for k in MARKET_KW if k in text]
    plan=[k for k in PLAN_KW if k in text]
    if plan and any(w in it["content"] for w in PLAN_SUBSTANCE): mk=plan+mk
    if mk: return ("大盘级",mk[:5],None)
    inds=[k for k in IND_WORDS if k in text]
    acts=[k for k in ACTION_KW if k in text]
    if inds and acts: return ("行业级",acts[:3],inds[:3])
    return None
if avail:
    latest=avail[0]
    mkt,ind=[],[]
    for it in cache[latest]:
        c=classify(it)
        if not c: continue
        row={"标题":it["title"],"摘录":it["content"][:150],"命中":c[1]}
        if c[0]=="大盘级": mkt.append(row)
        else: row["行业"]=c[2]; ind.append(row)
    OUT["新闻"]["最新日期"]=f"{latest[:4]}-{latest[4:6]}-{latest[6:]}"
    OUT["新闻"]["当日条目总数"]=len(cache[latest])
    OUT["新闻"]["大盘级"]=mkt[:8]
    OUT["新闻"]["行业级"]=ind[:8]
    # 近7天大盘级回看（当日无大新闻时仍有近期上下文）
    recent=[]
    for d_ in avail[1:7]:
        for it in cache[d_]:
            c=classify(it)
            if c and c[0]=="大盘级":
                recent.append({"日":f"{d_[4:6]}-{d_[6:]}","标题":it["title"],"命中":c[1][:3]})
    OUT["新闻"]["近7天大盘级"]=recent[:10]
    # 14天产业词频（保留）
    freq={k:0 for k in IND_WORDS}
    nd=0
    for d_ in avail:
        nd+=1
        blob="".join(it["title"]+it["content"] for it in cache[d_])
        for k in IND_WORDS: freq[k]+=blob.count(k)
    top=sorted(freq.items(),key=lambda x:-x[1])[:12]
    OUT["新闻"]["产业词频14天"]=[[k,v] for k,v in top if v>0]
    OUT["新闻"]["统计天数"]=nd
    OUT["新闻"]["声明"]=("三层机械筛选：先按排除词剔除讣告/灾害/事故/文体类条目；命中大盘级词表（货币财政/资本市场/宏观会议）"
        "归入大盘级；产业词与政策动作词同时命中才归入行业级；其余不显示。全部为原文摘录与固定词表计数，非模型解读")

# ---------- 判断（沿用锁定规则） ----------
try:
    ci=OUT["计算"].get("信贷脉冲_社融口径%"); sq=[x[1] for x in OUT["计算"].get("信贷脉冲序列",[])]
    d3=len(sq)>=3 and sq[-1]<sq[-2]<sq[-3]
    cr=("扩张" if (ci is not None and ci>0 and not d3) else ("收缩" if ci is not None else "未知"))
    OUT["判断"]["信用轴"]=cr
    hs=OUT["指数"].get("沪深300")
    if hs:
        dd=hs["回撤%"]
        OUT["判断"]["六档"]=("牛市" if dd>-10 and hs["收盘"]>hs["均线"]["MA60"] and cr=="扩张"
                            else ("熊市" if dd<=-20 else "震荡"))
        z=OUT["指数"].get("中证1000")
        if z and abs(z["回撤%"]-dd)>7:
            OUT["判断"]["局部"]=("局部熊：小盘显著弱于大盘" if z["回撤%"]<dd else "局部牛：小盘显著强于大盘")
except Exception: pass

# ---------- 指示灯（只用通过历史检验的指标）----------
try:
    import light_calc
    q=idx_daily("sh000300").copy()
    q["date"]=pd.to_datetime(q["date"]); q=q.sort_values("date").set_index("date")
    _c=q["close"].astype(float)
    _hs=OUT["指数"].get("沪深300") or {}
    _ma200=float(_c.tail(200).mean())
    _seq=[x[1] for x in (OUT["计算"].get("信贷脉冲序列") or [])]
    # 🔴 灯必须用「已走完」的周/月K —— 与回测口径一致（回测用 prevm/prevw）
    def _done_macd(series, freq):
        grp={}
        for dt_,v in series.items():
            k=(f"{dt_.isocalendar().year}-W{dt_.isocalendar().week:02d}" if freq=="W" else dt_.strftime("%Y-%m"))
            grp[k]=v
        ks=sorted(grp)
        if len(ks)<40: return None
        vals=pd.Series([grp[k] for k in ks[:-1]])   # 去掉当期未走完
        e12=vals.ewm(span=12,adjust=False).mean(); e26=vals.ewm(span=26,adjust=False).mean()
        dif=e12-e26; dea=dif.ewm(span=9,adjust=False).mean()
        return bool(dif.iloc[-1]>dea.iloc[-1])
    _wk_done=_done_macd(_c,"W"); _mo_done=_done_macd(_c,"M")
    _ef={"收盘跌破200日均线": bool(_c.iloc[-1]<_ma200),
         "距一年高点回撤≥15%": bool((_hs.get("回撤%") or 0)<=-15),
         "周线与月线同时死叉": bool(_wk_done is False and _mo_done is False),
         "信贷脉冲连续3期下行": bool(len(_seq)>=3 and _seq[-1]<_seq[-2]<_seq[-3])}
    OUT["指示灯"]=light_calc.a_lights(_c,q["high"].astype(float),q["low"].astype(float),_ef)
    # 波动预警灯（2026-09-10 按用户要求由上证改为沪深300，与另外两盏灯统一）：
    # 月线死叉 + 波动率 + 轨道。已在沪深300 上重跑全部检验，见 validate/warnlight/hs300b.py。
    try:
        OUT["波动预警灯"]=light_calc.warn_light(_c)   # _c 就是上面取的沪深300 日收盘
        mark("波动预警灯",True)
    except Exception as _e:
        OUT["波动预警灯"]=None; mark("波动预警灯",False,str(_e)[:60])
    OUT["指示灯"]["口径说明"]=("周/月线状态取<strong>最近一个已走完的周期</strong>（当周/当月未走完不计入），"
        f"与十年回测口径一致。当前已走完周线={'金叉' if _wk_done else '死叉'}、已走完月线={'金叉' if _mo_done else '死叉'}。")
    OUT["淘汰指标"]=light_calc.A_REJECT
    # 绿灯的熄火开关：滚动五年方差比（2026-09-08；2026-09-11 审核后移出 FRED 的 try 块——它只用沪深300 收盘，不该被 FRED 失败连累）
    try:
        OUT["方差比"]=light_calc.var_ratio(_c); mark("方差比开关",True)
    except Exception as _e2:
        OUT["方差比"]=None; mark("方差比开关",False,str(_e2)[:60])
    _hist_ok=False
    # 流动性×技术 三色灯（2026-09-03）：需要 FRED 的美2年期(DGS2)、美10年实际利率(DFII10)，按 T-1 对齐
    try:
        def _fred(sid):
            daily=_plan.fred[sid].result().copy()
            daily.index=daily.index+pd.Timedelta(days=1)
            return daily
        _d2=_fred("DGS2"); _r10=_fred("DFII10"); _hist_ok=True
        _sh=_plan.sse.result().copy()
        _sh["d"]=pd.to_datetime(_sh["信用交易日期"].astype(str))
        _mgs=_sh.sort_values("d").set_index("d")["融资余额"].astype(float)   # 上交所融资余额，T-1 发布
        OUT["流动性灯"]=light_calc.liq_light(_c, _c.rolling(200).mean(), _d2, _r10, _mgs)
        # 真实截止日写进结果（审核要求：看板要标出美国利率与两融各自用到哪一天；索引已加过一天，所以减回去）
        OUT["流动性灯"]["美国数据截至"]=str((_d2.dropna().index[-1]-pd.Timedelta(days=1)).date())
        OUT["流动性灯"]["两融截至"]=str(_mgs.dropna().index[-1].date())
        # 缓存存全量（原来只存 400 天：兜底时拿它重算十年历史图会改掉 358 天的灯色）
        json.dump({"d2":[[str(k.date()),float(v)] for k,v in _d2.dropna().items()],
                   "r10":[[str(k.date()),float(v)] for k,v in _r10.dropna().items()]},
                  open("fred_cache.json","w"))
        mark("流动性灯(FRED)",True)
    except Exception as _e:
        # 🔴 兜底：灯的成分是 60 日 / 40 日变化的慢变量，少一两天完全不影响判断。
        # 网络抖一下就让整盏灯消失是过度反应 —— 改用上次成功的缓存，并显式标注数据日期。
        try:
            _cache=json.load(open("fred_cache.json"))
            _d2=pd.Series({pd.Timestamp(a):b for a,b in _cache["d2"]}).sort_index()
            _r10=pd.Series({pd.Timestamp(a):b for a,b in _cache["r10"]}).sort_index()
            _sh=_plan.sse.result().copy()
            _sh["d"]=pd.to_datetime(_sh["信用交易日期"].astype(str))
            _mgs=_sh.sort_values("d").set_index("d")["融资余额"].astype(float)
            OUT["流动性灯"]=light_calc.liq_light(_c, _c.rolling(200).mean(), _d2, _r10, _mgs)
            _obs_end=str((_d2.index[-1]-pd.Timedelta(days=1)).date())
            OUT["流动性灯"]["美国数据截至"]=_obs_end; OUT["流动性灯"]["两融截至"]=str(_mgs.dropna().index[-1].date())
            OUT["流动性灯"]["降级"]=f"FRED 今日取数失败（{str(_e)[:40]}），已用上次成功缓存（美国利率观测截至 {_obs_end}）。灯的成分是60日/40日变化的慢变量，少一两天不影响判断。"
            _hist_ok=len(_d2)>=2500   # 缓存不够长就不重算十年历史图，沿用上一份
            mark("流动性灯(FRED)",True,"降级：用缓存")
        except Exception as _e3:
            OUT["流动性灯"]=None; mark("流动性灯(FRED)",False,f"{str(_e)[:40]}｜缓存也失败:{str(_e3)[:30]}")
    # 趋势描述条已于 2026-09-03 按用户要求移除（对A股无用）
    # 四色灯：把三盏灯合成一个仓位动作（2026-09-10）—— 必须在流动性灯、方差比、波动预警灯都算完之后
    try:
        _ma=_c.rolling(200).mean()
        _extra={"above200":bool(_c.iloc[-1]>_ma.iloc[-1]),"ma200_up":bool(_ma.iloc[-1]>_ma.iloc[-21])}
        OUT["四色灯"]=light_calc.four_light(OUT.get("流动性灯"),OUT.get("方差比"),OUT.get("波动预警灯"),extra=_extra)
        mark("四色灯",OUT["四色灯"] is not None,"" if OUT["四色灯"] else "子灯缺失")
    except Exception as _e4:
        OUT["四色灯"]=None; mark("四色灯",False,str(_e4)[:60])
    # 四色灯历史图的数据：用同一批实时数据逐日重算（2026-09-11 起，不再用静态快照）
    try:
        # 两融接口只返回近几年，历史图需要 2016 年前的两融：早段用与回测同源同值的底稿 margin_base.pkl（上交所融资余额，2010 起），
        # 晚段用今天取到的实时序列；两者重叠期逐日相等（2026-09-11 核对 1994 个共同日零差）
        try:
            _mgb=pd.read_pickle("margin_base.pkl").astype(float)
            _mgs_full=pd.concat([_mgb[_mgb.index<_mgs.index[0]],_mgs]).sort_index()
        except Exception: _mgs_full=_mgs
        if not _hist_ok:
            _Hold=pd.read_pickle("four_hist.pkl")
            if OUT.get("四色灯"):
                OUT["四色灯"]["历史图截至"]=str(_Hold.index[-1].date()); OUT["四色灯"]["历史图末日灯"]=str(_Hold.light.iloc[-1])
                OUT["四色灯"]["历史图沿用上次"]=True
            mark("四色灯历史图",True,"美国利率缓存不够长，历史图沿用上一份")
        else:
            _H=light_calc.four_light_history(_c,_d2,_r10,_mgs_full)
            if OUT.get("四色灯"): OUT["四色灯"]["历史图两融起点"]=str(_mgs_full.dropna().index[0].date())
            _H.to_pickle("four_hist.pkl")
            if OUT.get("四色灯"):
                OUT["四色灯"]["历史图截至"]=str(_H.index[-1].date())
                OUT["四色灯"]["历史图末日灯"]=str(_H.light.iloc[-1])
            mark("四色灯历史图",True)
    except Exception as _e5:
        mark("四色灯历史图",False,str(_e5)[:60])
    mark("指示灯",True)
except Exception as e:
    OUT["指示灯"]=None; mark("指示灯",False,str(e)[:70])

# ---------- 全市场成交额与历史分位（2026-09-20，用户要求）----------
try:
    import turnover_hist
    _to=turnover_hist.build(OUT["计算"].get("行业日线"))
    OUT["成交额"]=_to or {}
    mark("全市场成交额分位",bool(_to),(_to or {}).get("日期",""))
except Exception as _eto:
    OUT["成交额"]={}; mark("全市场成交额分位",False,str(_eto)[:60])

# ---------- 跨境 ETF 溢价率（2026-09-17，用户指定两只）----------
try:
    _ep=_plan.premiums.result()
    OUT["跨境ETF溢价"]=_ep
    _n=len([f for f in (_ep.get("基金") or []) if f.get("当前溢价%") is not None])
    mark("跨境ETF溢价",_n==2,f"{_n}/2")
except Exception as _eep:
    OUT["跨境ETF溢价"]={}; mark("跨境ETF溢价",False,str(_eep)[:60])

# ---------- 规模风向标（2026-09-17）：上证50/沪深300/中证500/中证1000 从大到小，看钱往大票还是小票走 ----------
try:
    _SIZE={"上证50":"sh000016","中证500":"sh000905"}      # 沪深300、中证1000 已在 OUT["指数"] 里
    _sz={}
    for _nm,_sym in _SIZE.items():
        _d=_plan.index(_sym); _d["date"]=pd.to_datetime(_d["date"]); _d=_d.sort_values("date").set_index("date")
        _c2=_d["close"].astype(float)
        _sz[_nm]={"期":str(_c2.index[-1].date()),"收盘":round(float(_c2.iloc[-1]),2),
                  "当日涨跌%":round((float(_c2.iloc[-1])/float(_c2.iloc[-2])-1)*100,2),
                  "近120日":[[str(d)[:10],round(float(v),2)] for d,v in _c2.tail(120).items()]}
    OUT["计算"]["规模指数"]=_sz
    mark("规模指数(上证50/中证500)",len(_sz)==2,f"{len(_sz)}/2")
except Exception as _esz:
    OUT["计算"]["规模指数"]={}; mark("规模指数(上证50/中证500)",False,str(_esz)[:60])

# ---------- 行业估值（2026-09-17）：申万一级 31 个行业的 PE / PEG / 十年分位 ----------
try:
    OUT["板块估值"]=_plan.sectors.result()
    mark("行业估值(申万)",OUT["板块估值"] is not None,"" if OUT["板块估值"] else "无数据")
except Exception as _ev:
    OUT["板块估值"]=None; mark("行业估值(申万)",False,str(_ev)[:60])

# ---------- 历史估值倍数走势（2026-09-20，用户按 Wind 截图要求）----------
try:
    _vh=_plan.valuations.result()
    OUT["估值走势"]=_vh or {}
    mark("历史估值走势",bool(_vh),f"{len((_vh or {}).get('数据') or {})} 项")
except Exception as _evh:
    OUT["估值走势"]={}; mark("历史估值走势",False,str(_evh)[:60])


# 两融余额与流通市值占比：与历史估值同区展示，失败保留已验证缓存。
try:
    OUT["两融历史"] = _plan.margin.result()
except Exception as _emargin:
    OUT["两融历史"] = {}
    print(f"两融历史获取失败：{_emargin}")

try:
    flow = _plan.etfs.result()
    OUT["宽基ETF资金流向"] = flow
    mark("宽基ETF资金流向", bool(flow.get("asof")), "暂无完整交易日")
except Exception as exc:
    OUT["宽基ETF资金流向"] = {}
    mark("宽基ETF资金流向", False, str(exc)[:100])

# ---------- 周总结（2026-09-15）：最近一个完整交易周的涨跌、广度、量能、杠杆、外部环境、四色灯变化 ----------
try:
    import weekly
    OUT["周总结"]=weekly.build(OUT, plan=_plan, mg=globals().get("_mgs"), d2=globals().get("_d2"), r10=globals().get("_r10"))
    mark("周总结",OUT["周总结"] is not None)
except Exception as _ew:
    OUT["周总结"]=None; mark("周总结",False,str(_ew)[:60])

_plan.finish()
ok=sum(1 for v in OUT["数据源状态"].values() if v=="OK")
OUT["数据源汇总"]=f"{ok}/{len(OUT['数据源状态'])} 个数据源成功"
# 🔴 2026-09-03 修：原用 default=str，numpy 布尔会被写成字符串 "False"，
# 而非空字符串在 Python 里恒为真 —— 前端据此判断的地方会全部显示成「是/多头」。
def _jdef(o):
    import numpy as _np
    if isinstance(o,(_np.bool_,)): return bool(o)
    if isinstance(o,(_np.integer,)): return int(o)
    if isinstance(o,(_np.floating,)): return float(o)
    return str(o)
# Atomic commit: failed runs are diagnostic files, never the next published snapshot.
from data_health import errors as _health_errors
_health = _health_errors(OUT)
_target = "astock_data.failed.json" if _health else "astock_data.json"
with open(_target + ".tmp", "w", encoding="utf-8") as _f:
    json.dump(OUT, _f, ensure_ascii=False, indent=1, default=_jdef)
os.replace(_target + ".tmp", _target)
if _health:
    print("取数未通过完整性检查，保留上次正常数据：", "; ".join(_health))
    raise SystemExit(1)
print(OUT["数据源汇总"],"| 新抓新闻联播",fetched,"天")
for k,v in OUT["数据源状态"].items():
    if v!="OK": print("  FAIL",k,v)
print(json.dumps(OUT["判断"],ensure_ascii=False))
