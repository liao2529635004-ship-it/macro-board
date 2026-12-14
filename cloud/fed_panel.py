"""Self-contained card shared by desktop, installed pipeline and GitHub Pages."""
from html import escape
from pathlib import Path
import re
import datetime as dt
from fed_signal import collect, save, NAMES, REGIONS, LABELS, ZONE, RED, signed_pct
from fed_news import CME, FOMC, END

CSS = """<style>
#fed-pricing{--fl:#98a9be;font-size:12.5px;color:#dce4ef;font-variant-numeric:tabular-nums;line-height:1.5}
#fed-pricing[data-state=red]{--fl:#ff7478}#fed-pricing[data-state=yellow]{--fl:#f5c256}#fed-pricing[data-state=green]{--fl:#41d6a0}
#fed-pricing .flead{display:flex;align-items:center;gap:9px;flex-wrap:wrap;margin:1px 0 7px}
#fed-pricing .flight{color:var(--fl);display:inline-flex;align-items:center;gap:6px;font-size:14px;font-weight:650}
#fed-pricing .flight:before{content:'';width:9px;height:9px;border-radius:50%;background:var(--fl);box-shadow:0 0 0 3px color-mix(in srgb,var(--fl) 14%, transparent);margin-left:3px}
#fed-pricing .flead small{flex:1 0 145px;font-size:12px;color:#b4c0d0}
#fed-pricing .fnums{display:grid;grid-template-columns:1fr 1fr;gap:14px;background:#10161e;padding:7px 10px;border-radius:5px}
#fed-pricing .fnums b{font:600 21px/1.34 var(--fm);display:inline-block;margin-right:7px;color:#eff5ff}
#fed-pricing .fnums b.frisk{color:var(--fl)}
#fed-pricing .fnums small,#fed-pricing .fmuted{color:#9aabbe;font-size:11.5px}
#fed-pricing .frow{display:block;border-bottom:1px solid #27303a;padding:5px 0;font-size:12px}
#fed-pricing .frow em{font-style:normal;color:#b9c9db}
#fed-pricing .fjudgement{border-left:3px solid #78aeff;padding:1px 0 1px 9px;margin:2px 0 10px}
#fed-pricing .fjudgement strong{display:block;font-size:15px;color:#f1f6ff}
#fed-pricing .fjudgement small{color:#c4d1e2;font-size:12px}
#fed-pricing .fverdict{display:flex;align-items:center;justify-content:space-between;gap:5px}
#fed-pricing .fverdict strong{font-size:12.5px;color:#e9f0fa}
#fed-pricing .fverdict time{font-size:11px;color:#9aabbe}
#fed-pricing .fverdict b{font-size:13px}
#fed-pricing .fchanges{display:flex;flex-wrap:wrap;gap:0 8px;color:#b9c9db;font-size:11.5px}
#fed-pricing .fchanges .fdatum:last-child{margin-left:auto}
#fed-pricing .flead{margin:8px 0 1px}
#fed-pricing .flead small{line-height:1.35}
#fed-pricing .fverdict strong[data-ok="1"]{color:#41d6a0}
#fed-pricing .fdim{color:#a7b8ce}
#fed-pricing .fpos{color:#fa8888}#fed-pricing .fneg{color:#5acea2}
#fed-pricing a{color:#89bdfd;text-decoration:none}#fed-pricing a:hover{text-decoration:underline}
#fed-pricing summary{cursor:pointer;list-style:revert;font-weight:500;font-size:12px;color:#a7cbfa;padding:0;background:none;border:0}
#fed-pricing details{padding:0;margin:6px 0 0;background:none;border:0}
#fed-pricing .fobs{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 7px;padding:4px 0;border-bottom:1px solid #27303a}
#fed-pricing .fdesc{margin:6px 0;color:#b5c4d6;font-size:12px;line-height:1.6}
#fed-pricing .fnums small{display:block}#fed-pricing .fnums span,#fed-pricing .fdatum{display:inline-block;white-space:nowrap}
#fed-pricing h4{flex-wrap:wrap;gap:2px}
@media(max-width:510px){#fed-pricing .fnums{padding:6px;gap:5px}#fed-pricing .fnums small{display:block}}
#fed-pricing .freason{font-size:12px;color:#c5d6ea;margin-top:2px}
#fed-pricing .fcriteria{margin-top:2px;font-size:12px;line-height:1.55;color:#c5d0df}
#fed-pricing .fcriteria summary{font-size:11.5px;width:fit-content;min-height:18px}
#fed-pricing .fcriteria[open]{padding:6px 8px;background:#101720;border:1px solid #2a394b;border-radius:5px;margin-top:4px}
#fed-pricing .fcheck,#fed-pricing .fline{display:flex;align-items:center;justify-content:space-between;gap:4px;flex-wrap:wrap}
#fed-pricing .fcheck{color:#eef4fc;padding-top:6px;margin-top:6px;border-top:1px solid #283646;margin-bottom:3px}
#fed-pricing .fline{margin-bottom:3px}
#fed-pricing .fline b{margin-left:auto;font-family:var(--fm);font-weight:500;color:#dce7f5}
#fed-pricing .ftest{color:#f4c879;font-size:11.5px;min-width:42px;text-align:right}
#fed-pricing .ftest[data-pass="1"]{color:#65d7ae}
#fed-pricing .fcriteria .fmuted{margin-top:5px}
#fed-pricing .frow{padding:7px 0}
</style>"""
def link(url,title):
    if not url.startswith('https://'):
        return escape(title)
    return f'<a href="{escape(url,quote=True)}" target="_blank" rel="noopener noreferrer">{escape(title)} ↗</a>'


def stat(key,v):
    if not v:
        return '待补'
    precision={'hibor':5,'cnh':4}.get(key,2)
    return f"{v['value']:,.{precision}f}" + ('%' if key in ['us2y','hibor'] else '')


def move(key,v):
    if not v:
        return '—'
    value=v['diff']
    unit=' bp' if key in ('us2y','hibor') else '%'
    return f'{value:+.2f}{unit}'


def criteria(region,market):
    if 'index_rule' not in region:
        return ''
    def badge(ok):
        word='已达标' if ok else '未达标' if ok is False else '待核实'
        return f'<span class="ftest" data-pass="{int(bool(ok))}">{word}</span>'
    out=f'''<details class="fcriteria"><summary aria-label="{escape(market)}判断标准与依据"><span>判断标准与依据</span></summary>
    <div class="fcheck"><b>加息概率 &gt; 95%</b>{badge(region['probability_pass'])}</div>
    <div>{escape(region['probability_reason'])}</div>
    <div class="fcheck"><b>单日、近 3 个交易日涨跌幅均 ≥ 0%</b></div>
    <div>{escape(region['index_rule'])}</div>'''
    for row in region['checks']:
        margin=row['margin']
        gap=f"高出 {margin:,.2f} 点" if margin>0 else f"低了 {-margin:,.2f} 点" if margin<0 else '恰好达标'
        out+=f'''<div class="fcheck"><b>{escape(row['name'])} · {row['day'][5:]} 收盘 {row['close']:,.2f}</b></div>
        <div class="fline"><span>较前收 {row['prior_close']:,.2f}</span><b>{escape(signed_pct(row['daily']))}</b>{badge(row['daily_pass'])}</div>
        <div class="fline"><span>较 {row['base'][5:]} 的 {row['three_close']:,.2f}</span><b>{escape(signed_pct(row['three']))}</b>{badge(row['three_pass'])}</div>
        <div>本次收盘需至少 {row['required']:,.2f} 点，实际{gap}。</div>'''
    if not region['checks']:
        out+='<div>收盘数据尚未核齐，暂不比较。</div>'
    if region.get('timing_note'):
        out+=f'<div class="fmuted">{escape(region["timing_note"])}</div>'
    out+=f'''<div class="fcheck"><b>利率或汇率的交叉验证</b></div>
    <div>{escape(region['aux_rule'])}</div><div>{escape(region['aux_reason'])}</div>
    <div class="fmuted">辅助指标不单独决定定价结论。比较点位随交易日滚动。</div></details>'''
    return out


def render(d):
    state=d['state']
    current=d.get('cur') if state!='done' else None
    metrics=d['metrics']
    label=LABELS[state]
    verdict=d['pricing']
    inside=f'''<div class="fjudgement"><strong>1 月加息 · {escape(verdict['summary'])}</strong>
    <small>{escape(verdict['reason'])}</small></div>'''
    warning=f'<div class="flead"><b class="flight">{label}</b><small>{escape(d["note"])}</small></div>'
    p=f"{current['p']:g}%" if current else '—'
    peak=d.get('peak') if current else None
    peak_name=('1 月单次' if peak=='1' else f'至 {peak} 月累计') if peak else '累计'
    delta=f"较前次 {d['diff']:+g} 个百分点" if current and d.get('diff') is not None else '暂无对照'
    risk=f"{d['tail']:g}%" if current else '—'
    inside+=f'''<div class="fnums"><div>1 月加息概率<br><b>{p}</b><small>{delta}</small></div>
    <div>{peak_name} ≥ 50 bp<br><b class="frisk">{risk}</b><small>预警线 {RED:g}%</small></div></div>'''
    short={'ixic':'纳综','spx':'标普','hstech':'恒生科技','csi':'沪深300','cnh':'USD/CNH','hibor':'HIBOR','us2y':'美债2Y'}
    def ticker(k,reference_day=None):
        aux=reference_day is not None
        item=metrics.get(k)
        color='fdim' if aux or not item or item['stale'] else 'fpos' if item['diff']>0 else 'fneg' if item['diff']<0 else 'fdim'
        detail=escape(NAMES[k]+' '+(item['day'] if item else '')+' '+stat(k,item))
        if aux and item and item['day'][5:]!=reference_day:
            detail_day=' '+item['day'][5:]
        else:
            detail_day=''
        return f'<span class="fdatum" title="{detail}">{short[k]}{detail_day} <span class="{color}">{move(k,item)}</span></span>'
    for region_name, keys, aux in REGIONS:
        region=d['regions'][region_name]
        trend=region['trend']
        days={metrics[k]['day'][5:] for k in keys if k in metrics}
        day=next(iter(days)) if len(days)==1 and trend!='待核实' else '待核实'
        status=region['pricing']
        inside+=f'''<div class="frow"><div class="fverdict"><b>{region_name} <time>{day}</time></b>
         <em>{trend}</em><strong data-ok="{int(status=='已充分定价')}">{status}</strong></div>
         <div class="fchanges">{"".join(ticker(k) for k in keys)}{ticker(aux,day)}</div>
         <div class="freason">{escape(region['reason'])}</div>{criteria(region,region_name)}</div>'''
    inside+=warning
    when='引述 '+current['stamp'][5:] if current else '无当期引述'
    inside+=f'<details><summary>CME FedWatch · {when}　数据、来源与判定</summary>'
    inside+=f'<div class="fdesc">{link(CME,"CME FedWatch")}　{link(FOMC,"2027 年 1 月 27 日议息")}<br>概率取自公开快讯转述，时间为北京时间。各市场按当地日期使用最近收盘或已公布定盘。</div>'
    if current:
        for x in d['reports'][:2]:
            tails=' · '.join(f'{k} 月 ≥50 bp {v:g}%' for k,v in sorted(x['tail'].items()))
            inside+=f'<div class="fobs"><div>{x["stamp"]} · {link(x["url"],x["name"])}<br>1 月加息 {x["p"]:g}% · {tails}</div></div>'
    for region,keys,aux in REGIONS:
        inside+=f'<div class="fdesc"><b>{region}</b>　{d["regions"][region]["trend"]} · {d["regions"][region]["context"]}</div>'
        for k in (*keys,aux):
            x=metrics.get(k)
            if not x:
                inside+=f'<div class="fobs">{NAMES[k]} · 缺数据</div>'
                continue
            stamp=x['day']+(' · 滞后' if x['stale'] else '')
            inside+=f'''<div class="fobs"><div>{link(x['url'],NAMES[k])}<br><span class="fmuted">{escape(x['source'])} · {stamp}</span></div>
            <div style="text-align:right">{stat(k,x)}<br>{move(k,x)}</div></div>'''
    inside+=f'''<div class="fdesc">各地单独判断 1 月加息是否已充分定价，要求概率超过 95% 且当地股指企稳。红灯优先提示较大幅度或后续多次加息风险，单独判断。1 月单次或截至随后两次会议已披露的累计加息 ≥ 50 bp 概率，任一达到 {RED:g}% 即亮红灯。各期限单独比较，不相加。未披露的期限不作估计。</div>
    <div class="fdesc">绿灯要求 1 月加息概率严格超过 95%，三地指数当日和近 3 个交易日累计均不跌。黄灯要求加息概率较上一发布日上升，至少两个市场连续两日下跌。美股两项指数须同时满足。利率、汇率用于交叉观察。无触发或数据不足时保持灰灯。</div>
    <div class="fdesc">月度目标利率区间的市场隐含概率仅供观察，不能证明价格已完全反映风险。1 bp 为 0.01 个百分点。</div></details>'''
    return wrap(state,d['checked'],inside)


def wrap(state,stamp,body):
    return f'''<section id="fed-pricing" class="tp" style="grid-column:span 5;container-type:inline-size" data-state="{state}" data-checked="{stamp}">{CSS}<h4>美联储加息 · 三地定价<span>{stamp[5:]} 检查</span></h4><div class="tpb">{body}</div>
<script>(()=>{{const el=document.currentScript.parentElement;
function check(){{const now=new Date(Date.now()+28800000).toISOString().slice(0,16).replace('T',' ');
if(now.slice(0,10)>el.dataset.checked.slice(0,10)||now>='{END}'){{const ended=now>='{END}';el.dataset.state=ended?'done':'missing';
for(const node of el.querySelectorAll('.fjudgement,.freason,.fcriteria,.fverdict strong'))node.style.display='none';
el.querySelector('.flight').textContent=ended?'会议已结束':'上次快照';
el.querySelector('.flead small').textContent='以下为历史观测，暂不作为当前提醒。';}}}}
check();setInterval(check,60000)}})();</script></section>'''


def build(directory,public=None):
    try:
        d=collect(directory)
        panel=render(d)
        if public:
            save(public,d)
            Path(public).chmod(0o644)
        return panel
    except Exception as exc:
        print('Fed signal unavailable:',type(exc).__name__)
        return wrap('missing',dt.datetime.now(ZONE).strftime('%Y-%m-%d %H:%M'),
            '<div class="flead"><b class="flight">待核实</b><small>本轮采集未完成，暂停提醒。</small></div>'+link(CME,'核查 CME FedWatch'))


def replace(page,panel):
    pattern=r'<section (?:class="tp" style="grid-column:span 5"><h4>规模风向标|id="fed-pricing" ).*?</section>'
    page,n=re.subn(pattern,lambda _:panel,page,flags=re.S)
    if n!=1 or page.count('id="fed-pricing"')!=1:
        raise ValueError('Expected one FedWatch card')
    return page
