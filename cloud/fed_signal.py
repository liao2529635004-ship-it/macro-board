"""January FOMC observation, kept apart from the trading-position signal."""
import datetime as dt
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os
import tempfile
from fed_markets import markets, _limit
from fed_news import END, START, JAN, load_reports

ZONE = dt.timezone(dt.timedelta(hours=8))
RED = 10
REGIONS = [('美股',('ixic','spx'),'us2y'),('A股',('csi',),'cnh'),('港股',('hstech',),'hibor')]
NAMES = dict(us2y='美国 2 年期国债',cnh='美元兑离岸人民币',hibor='1 个月 HIBOR',
             ixic='纳斯达克综合',spx='标普 500',csi='沪深 300',hstech='恒生科技')
LABELS = dict(red='超预期风险',green='充分定价',yellow='仍在定价',watch='观察中',missing='待核实',done='会议已结束')


def weekdays(old, new):
    start = dt.date.fromisoformat(old)
    return sum((new-dt.timedelta(days=n)).weekday()<5 for n in range(max(0,(new-start).days)))


def summarize(series,now):
    info={}
    for k,item in series.items():
        rows=item['rows']
        last,prev,prev2,back=[v for d,v in reversed(rows[-4:])]
        day=rows[-1][0]
        rate=k in ('us2y','hibor')
        end=_limit(k,now)
        diff=round((last-prev)*100 if rate else (last/prev-1)*100,6)
        info[k]=dict(value=last,day=day,prior_close=prev,three_close=back,three_day=rows[-4][0],diff=diff,three=round((last/back-1)*100,5),
                     stale=weekdays(day,end)>int(k=='hibor') or day>end.isoformat(),
                     rising=last>prev,steady=last>=prev and last>=back,down=last<prev<prev2,
                     url=item['url'],source=item['name'])
    return info


AUX_RULES = {
    'us2y': ('短端美债收益率', '收益率上行时，观察两项美股指数能否同时守住前收盘和三日前的点位。', '短端收益率上升', '短端收益率回落'),
    'cnh': ('离岸汇率', '美元兑离岸人民币上升表示人民币走弱，此时看沪深 300 能否保持企稳。', '离岸人民币走弱', '离岸人民币走强'),
    'hibor': ('港元拆息', '一个月 HIBOR 上升表示港元短期拆息提高，此时看恒生科技能否保持企稳。', '港元拆息上升', '港元拆息回落')
}
INDEX_RULES = {
    '美股':'纳斯达克综合与标普 500 必须同时满足两个条件，单个指数反弹不算整体企稳。',
    'A股':'沪深 300 同时满足两个条件，才判定 A 股企稳。',
    '港股':'恒生科技同时满足两个条件，才判定港股科技板块企稳。它代表本看板跟踪的港股表现。'
}


def explain_market(name,keys,aux,region,metrics,cur,stale,ended):
    """Give every market the same probability test, plus its own observed closes and context."""
    if ended:
        region.update(reason='议息窗口已结束，暂停定价判断。',checks=[])
        return
    valid=bool(cur) and not stale
    probability=cur['p'] if valid else None
    passed=probability>95 if valid else None
    if not valid:
        ptext='当日概率待核实。'
    elif passed:
        ptext=f'1 月加息概率 {probability:g}%，已超过 95%。'
    elif probability==95:
        ptext='1 月加息概率恰好为 95%，须严格超过才达标。'
    else:
        ptext=f'1 月加息概率 {probability:g}%，距 95% 还差 {95-probability:.4g} 个百分点，须超过该线。'
    details=[]
    aligned=region['trend']!='待核实'
    for key in keys:
        x=metrics.get(key)
        if not x or x['stale'] or not aligned:
            continue
        required=max(x['prior_close'],x['three_close'])
        details.append(dict(key=key,name=NAMES[key],close=x['value'],day=x['day'],
                            daily=x['diff'],three=x['three'],daily_pass=x['value']>=x['prior_close'],
                            three_pass=x['value']>=x['three_close'],base=x['three_day'],
                            prior_close=x['prior_close'],three_close=x['three_close'],
                            required=required,margin=round(x['value']-required,6)))
    steady=region['trend']=='企稳'
    if not aligned:
        reason='指数收盘数据缺失、过期或日期不一致，暂停判断。'
    elif not valid:
        reason='缺少当日概率快讯，仅显示指数表现。'
    elif steady:
        if len(keys)>1:
            movement='两指数单日、近 3 日均未下跌'
        else:
            x=details[0]
            movement=f"近 3 日 {signed_pct(x['three'])}，单日也未下跌"
        reason=movement+('，概率也已达标。' if passed else '，仅概率未达标。')
    else:
        names={'ixic':'纳综','spx':'标普','csi':'沪深 300','hstech':'恒生科技'}
        def missed(field):
            bad=[names[x['key']] for x in details if not x[field]]
            return '两指数' if len(bad)==2 else '、'.join(bad)
        one,three=missed('daily_pass'),missed('three_pass')
        if one and one==three:
            reason=one+'单日和近 3 日均下跌'
        elif one and three:
            reason=f'{one}单日下跌，{three}近 3 日仍下跌'
        elif three:
            reason=f'{three}单日止跌，近 3 日仍下跌'
        else:
            reason=f'{one}单日下跌，企稳条件未满足'
        reason+= '，概率已过线。' if passed else '，概率也未过线。'
    a=metrics.get(aux)
    title,guide,up,down=AUX_RULES[aux]
    if not a or a['stale']:
        cross=f'{title}数据待补，暂不作交叉验证。'
    else:
        diff=a['diff']
        desc=up if diff>0 else down if diff<0 else title+'持平'
        delta=signed_pct(diff) if aux=='cnh' else f'{diff:+.2f} bp'
        cross=f"{NAMES[aux]}（{a['day'][5:]}）{delta}，{desc}。"
        if not aligned or a['day']!=details[0]['day']:
            cross+='日期未对齐，仅作背景参考。'
        elif diff>0:
            cross+=('同期股指仍企稳。' if steady else '同期股指未企稳，不能单凭同向变化判断原因。')
        elif diff<0:
            cross+=('股指企稳时压力有所缓和，仍需观察压力回升时的表现。' if steady else '即便这一压力有所缓和，股指仍未企稳。')
    region.update(reason=reason,checks=details,probability_pass=passed,probability_reason=ptext,
                  index_rule=INDEX_RULES[name],aux_rule=guide,aux_reason=cross)


def signed_pct(n):
    if 0<abs(n)<0.005:
        return '涨幅不足 0.005%' if n>0 else '跌幅不足 0.005%'
    return f'{n:+.2f}%' if n else '0.00%'


def pricing_verdict(regions, metrics, cur, stale, ended):
    """Assess January separately from the cumulative >=50bp risk warning."""
    hurdle = cur is not None and cur['p'] > 95
    confirmed, pending = [], []
    for name, keys, aux in REGIONS:
        region = regions[name]
        trend = region['trend']
        if ended:
            verdict='已结束'
        elif stale or not cur or trend == '待核实':
            verdict='待核实'
            pending.append(name)
        else:
            steady = trend == '企稳'
            verdict = '已充分定价' if hurdle and steady else '未充分定价'
            if hurdle and steady:
                confirmed.append(name)
        region['pricing']=verdict
        explain_market(name,keys,aux,region,metrics,cur,stale,ended)
        if not ended and not stale and cur and region['checks']:
            day=region['checks'][0]['day']
            if day<cur['stamp'][:10]:
                region['timing_note']='本次股市收盘日早于快讯发布日期，无法据此判断快讯发布后的市场反应。'
    if ended:
        title,why='1 月会议已结束','会前判断已停止。'
    elif stale or not cur:
        title,why='三地定价待核实','等待当天的加息概率。'
    else:
        if pending:
            title=f'{len(confirmed)} 地已充分定价，{len(pending)} 地待核实'
        elif len(confirmed)==3:
            title='三地均已充分定价'
        elif confirmed:
            title='仅'+'、'.join(confirmed)+'已充分定价'
        else:
            title='三地均未充分定价'
        if not hurdle:
            why=f"1 月加息概率为 {cur['p']:g}%，未超过 95% 门槛。"
        elif pending:
            why='、'.join(pending)+'收盘数据待核实。'
        elif len(confirmed)==3:
            why='1 月加息概率超过 95%，三地股指均企稳。'
        else:
            why='、'.join(k for k in regions if k not in confirmed)+'尚未满足企稳条件。'
    return dict(summary=title,reason=why,confirmed=confirmed,pending=pending)


def assess(reports,series,now):
    stamp=now.astimezone(ZONE).strftime('%Y-%m-%d %H:%M')
    # Compare the latest available complete distribution for each separate publication day.
    by_day={}
    for r in sorted(reports,key=lambda x:(x['stamp'],len(x['tail']))):
        if not START<=r['stamp']<=stamp or r['stamp']>=END:
            continue
        if not (0<=r['p']<=100 and 0<=r['tail']['1']<=r['p'] and all(0<=v<=100 for v in r['tail'].values())):
            continue
        day=r['stamp'][:10]
        old=by_day.get(day)
        if old and old['p']==r['p'] and len(old['tail'])>len(r['tail']):
            continue
        by_day[day]=r
    obs=list(by_day.values())[::-1]
    cur=obs[0] if obs else None
    prev=obs[1] if len(obs)>1 else None
    diff=round(cur['p']-prev['p'],3) if prev else None
    metrics=summarize(series,now)
    regions={}
    for name,keys,indicator in REGIONS:
        values=[metrics.get(k) for k in keys]
        trend='分化' if len(values)>1 else '震荡'
        if not all(values) or len({x['day'] for x in values})>1 or any(x['stale'] for x in values):
            trend='待核实'
        elif all(x['steady'] for x in values):
            trend='企稳'
        elif all(x['down'] for x in values):
            trend='连跌'
        elif all(x['diff']>=0 for x in values):
            trend='回升'
        elif all(x['diff']<0 for x in values):
            trend='回落'
        aux=metrics.get(indicator)
        context='待核实' if not aux or aux['stale'] else (
            ('人民币走弱' if indicator=='cnh' else '利率上行') if aux['diff']>0 else
            ('人民币走强' if indicator=='cnh' else '利率回落') if aux['diff']<0 else '持平')
        regions[name]=dict(trend=trend,context=context)
    trends=[v['trend'] for v in regions.values()]
    gaps=[k for k in NAMES if k not in metrics or metrics[k]['stale']]
    peak=max(cur['tail'],key=cur['tail'].get) if cur else None
    risk=cur['tail'][peak] if cur else None
    today=now.astimezone(ZONE).date()
    stale=not cur or cur['stamp'][:10]!=today.isoformat()
    prior_ok=prev is not None and weekdays(prev['stamp'][:10],today)<=1
    if stamp>=END:
        state,note='done','1 月议息窗口已结束，已停止使用会前概率。'
    elif stale:
        state,note='missing','暂无今天的 CME 引述，历史快照只供对照。'
    elif risk>=RED:
        horizon='1 月单次' if peak=='1' else f'至 {peak} 月累计'
        state,note='red',f'{horizon}加息至少 50 bp 的概率为 {risk:g}%，达到 {RED:g}% 预警线。'
    elif '3' not in cur['tail']:
        state,note='missing','缺少后续会议的完整概率分布。'
    elif gaps or '待核实' in trends:
        state,note='missing','部分收盘数据待补，暂不判断三地是否企稳。'
    elif cur['p']>95 and trends.count('企稳')==3:
        state,note='green','1 月加息概率超过 95%，三地股指均已企稳。'
    elif prior_ok and diff>0 and trends.count('连跌')>=2:
        state,note='yellow','1 月加息概率上升，至少两个市场连续两日下跌。'
    else:
        state,note='watch','暂未触发三档提醒。'
    if state=='red' and gaps:
        note+='部分行情待补，红灯仅依据利率概率。'
    pricing=pricing_verdict(regions,metrics,cur,stale,stamp>=END)
    if not stale and stamp<END and prev and diff is not None:
        direction='上升' if diff>0 else '下降' if diff<0 else '持平'
        change=(f"{direction} {abs(diff):g} 个百分点" if diff else direction)
        for region in regions.values():
            region['probability_reason']=f"较 {prev['stamp'][5:10]} 的 {prev['p']:g}% {change}。"+region['probability_reason']
    return dict(checked=stamp,meeting=JAN,state=state,label=LABELS[state],note=note,pricing=pricing,
                metrics=metrics,regions=regions,cur=cur,prev=prev,diff=diff,stale=stale,
                red_threshold=RED,missing=gaps,peak=peak,tail=risk,prior_ok=prior_ok,
                reports=obs[:15])


def save(path,data):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=path.parent,delete=False) as f:
        json.dump(data,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    os.replace(f.name,path)


def collect(directory,now=None):
    now=now or dt.datetime.now(ZONE)
    file=Path(directory)/'fed_watch_cache.json'
    try:
        cache=json.loads(file.read_text())
    except (OSError,ValueError):
        cache={}
    with ThreadPoolExecutor(max_workers=2) as pool:
        task=pool.submit(load_reports,now.astimezone(ZONE).strftime('%Y-%m-%d %H:%M'))
        quotes=markets(now)
        items=task.result()
    rows=cache.get('series',{})
    for k,item in quotes.items():
        if k not in rows or item['rows'][-1][0]>=rows[k]['rows'][-1][0]:
            rows[k]=item
    reports=cache.get('reports',[])+items
    result=assess(reports,rows,now)
    save(file,dict(reports=result['reports'],series=rows))
    print('FOMC', result['checked'],result['label'],'markets',len(result['metrics']),
          'news',len(items),'asof',(result['cur'] or {}).get('stamp'),'missing',result['missing'])
    return result
