"""Reuse the valuation chart interaction and styling with separate IDs and labels."""
import re
from pathlib import Path
import json

def margin_card(data):
    if not data or not data.get('数据'):
        return '<p class="vhnote">两融历史数据暂不可用，等待下次更新。</p>'
    from valuation_ui import valuation_card
    h=valuation_card(data)
    h=h.replace('id="valhist"','id="marginhist"').replace('vh-','mh-')
    h=h.replace('历史估值倍数','两融余额与市场占比').replace('选择指数或行业','选择两融指标').replace('选择年限','选择两融历史年限')
    h=h.replace('label="A股指数"','label="两融指标"').replace('<optgroup label="申万一级行业"></optgroup>','')
    h=h.replace('<option value="10">近 10 年</option>','<option value="10" selected>近 10 年</option>')
    h=h.replace('合理区间','历史波动区间').replace('— 市盈率（左轴）','— 所选两融指标（左轴，单位见上方）').replace('— 指数点位（右轴）','— 沪深300（右轴）')
    h=h.replace("'<div><i>市盈率</i>'+fmt(pe)","'<div><i>'+D[pick.value].metric+'</i>'+fmt(pe)")
    h=h.replace('<div><i>指数点位</i>','<div><i>沪深300</i>')
    h=re.sub(r'<p class="vhnote" id="mh-cni-link".*?</p>','<p class="vhnote"><a href="https://data.eastmoney.com/rzrq/total.html" target="_blank" rel="noopener noreferrer">查看东方财富两融数据来源</a></p>',h,flags=re.S)
    h=re.sub(r"var links = document.getElementById\('mh-cni-link'\);.*?^   \}\);", '', h, flags=re.S|re.M)
    h=re.sub(r'<p class="vhnote"><b>怎么读：</b>.*?</p>', '<p class="vhnote"><b>怎么读：</b>蓝线为所选两融指标，青线为同期沪深300。绝对值看杠杆资金规模，占比看相对于流通市值的杠杆水平。分位、均值和均值±1个标准差均按所选窗口内的交易日样本计算；波动区间不代表安全水平，高低也不直接代表涨跌。默认近10年，可切换近5年；每日余额及占比各有一个观测值，折线连接已公布的交易日数据。数据已内嵌，断网也能切换查看。</p>',h,flags=re.S)
    return upgrade(h, Path(__file__).parent)

def upgrade(page, folder):
    """Render published closing observations at trading-session intervals, without OHLC synthesis."""
    if 'id="mh-data"' not in page or '#mh-daily{' in page:
        return page
    import pandas as pd
    data = re.search(r'id="mh-data">(.*?)</script>',page,re.S)
    pack = json.loads(data[1])
    raw = {}
    if (folder / 'margin_market_daily.pkl').is_file():
        df = pd.read_pickle(folder / 'margin_market_daily.pkl')
        dates = df['日期'].dt.strftime('%Y-%m-%d')
        raw = dict(zip(dates, zip(df['余额亿元'],df['占比百分数'],df['NEW'])))
    bal, ratio = (pack[n]['p'] for n in ('两融余额','两融余额占流通市值'))
    calendar = [r[0] for r in bal]
    if calendar != sorted(set(calendar)) or calendar != [r[0] for r in ratio]:
        raise ValueError('Margin series have inconsistent trading dates')
    for a,b in zip(bal,ratio):
        row=raw.get(a[0])
        if row and abs(row[0]-a[1])<=.0051 and abs(row[1]-b[1])<=.0051:
            b[1]=round(float(row[1]),4)
            a[2]=b[2]=round(float(row[2]),2)
    encoded=json.dumps(pack,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    tail=page[data.end():]
    end=tail.index('</script>')+len('</script>')
    page=page[:data.start(1)]+encoded+'</script>'+DAILY+tail[end:]
    return (page.replace('两融余额与市场占比</span>', '两融余额与市场占比 · 日线</span>')
        .replace('选择两融历史年限','选择两融日线区间')
        .replace('默认近10年，可切换近5年；','默认近60个交易日，可切换至近10年；')
        .replace('id="mh-metric">市盈率TTM','id="mh-metric">两融余额（亿元）'))

DAILY = r"""
<style>
#mh-daily{display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;padding:10px 0;border-top:1px solid #303945;font-size:13px}
#mh-daily button{font:inherit;color:#d4e1f0;background:#1c2530;cursor:pointer;border:1px solid #394654;border-radius:5px;padding:6px 10px}
#mh-daily button:disabled{opacity:.45;cursor:default}
#mh-controls{display:flex;align-items:center;gap:8px}
#mh-controls b{font-family:var(--fm);font-size:13px}
#mh-read{font-variant-numeric:tabular-nums;color:#dce6f1;display:flex;gap:5px 12px;flex-wrap:wrap}
#mh-read span{white-space:nowrap}
#marginhist #mh-svg{touch-action:pan-y;outline-offset:2px}
#marginhist .vhstat{flex-wrap:wrap}
#marginhist .vhnote a{color:#99ceff}
#marginhist .vhs{display:block;margin:3px 0 0}
#marginhist .vhnote{max-width:none}
@media(max-width:480px){#mh-controls{gap:6px}#mh-daily button{padding:7px 6px}}
#marginhist .vhkv i{font-size:clamp(14px,1.6vw,20px)}
#marginhist #mh-svg .mh-label{font:12px var(--fm);fill:#a6b4c5}
</style>
<script>(function(){
const el=id=>document.getElementById('mh-'+id), D=JSON.parse(el('data').textContent),pick=el('pick'),span=el('span'),svg=el('svg');
const balance=D['两融余额'].p, share=D['两融余额占流通市值'].p;
const dock=document.createElement('div');dock.id='mh-daily';
dock.innerHTML='<div id="mh-controls"><button type="button" id="mh-prev" aria-label="上一交易日">‹ 上一日</button><b id="mh-day"></b><button type="button" id="mh-next" aria-label="下一交易日">下一日 ›</button><button type="button" id="mh-last">最新</button></div><div id="mh-read" aria-live="polite"></div>';
el('wrap').before(dock);
span.replaceChildren();
for(const n of [20,60,120,250,5,10])span.add(new Option('近 '+n+(n<20?' 年':' 个交易日'),String(n),n===60,n===60));
svg.tabIndex=0;svg.setAttribute('aria-label','两融交易日日线，用左右方向键逐日查看');
let selected=balance.length-1,start=0,end=balance.length,W=900,L=60,R=56;
function focus(i){
 selected=Math.max(0,Math.min(balance.length-1,i));
 if(selected<start||selected>=end){draw(false);return}
 const a=balance[selected],b=share[selected],prev=balance[selected-1];
 el('day').textContent=a[0];
 el('prev').disabled=selected===0;
 el('next').disabled=el('last').disabled=selected===balance.length-1;
 const delta=prev?a[1]-prev[1]:null;
 const labels=['余额 '+a[1].toFixed(2)+' 亿元',delta===null?'':'日变动 '+(delta>0?'+':'')+delta.toFixed(2)+' 亿元',
   '占比 '+b[1].toFixed(4)+'%','沪深300 '+a[2].toFixed(2)];
 el('read').replaceChildren(...labels.map((v,j)=>{const t=document.createElement('span');t.textContent=v;
    if(j===1&&delta)t.style.color=delta>0?'#ef6868':'#2dc78c';return t}));
 const x=L+(W-L-R)*(selected-start)/Math.max(end-start-1,1);
 const line=el('cursor');line.setAttribute('x1',x);line.setAttribute('x2',x);
}
function draw(reset=true){
 const it=D[pick.value],list=it.p,key=span.value,ratio=list===share;
 const count=+key>=20?Number(key):list.filter(r=>r[0]>=it.s[key].起).length;
 if(reset)selected=list.length-1;
 end=reset?list.length:Math.min(list.length,Math.max(count,selected+Math.ceil(count/2)));
 start=Math.max(0,end-count);
 const pts=list.slice(start,end),n=pts.length,values=pts.map(v=>v[1]),px=pts.map(v=>v[2]);
 const fmt=v=>v.toFixed(ratio?4:2);
 const mean=values.reduce((s,v)=>s+v,0)/n,sd=Math.sqrt(values.reduce((s,v)=>s+(v-mean)**2,0)/n);
 const latest=values[n-1],pct=100*values.filter(v=>v<=latest).length/n;
 el('sub').textContent=pts[0][0]+' 至 '+pts[n-1][0]+' · '+n+' 个交易日 · 每日一笔';
 el('metric').textContent=it.metric+' · 区间末'; el('cur').textContent=fmt(latest);
 el('pct').textContent=pct.toFixed(1)+'%';el('pct').style.color=pct>=80?'#ef4b4b':pct<=20?'#25b56a':'#e0a63a';
 el('avg').textContent=fmt(mean);el('band').textContent=fmt(mean-sd)+' ~ '+fmt(mean+sd);
 el('minmax').textContent=fmt(Math.min(...values))+' / '+fmt(Math.max(...values));
 el('source').textContent=it.source+' · 两融余额为融资与融券合计，占比按当日 A 股流通市值计算。';
 W=Math.max(300,Math.round(svg.getBoundingClientRect().width));L=ratio?58:54;R=48;
 svg.setAttribute('viewBox','0 0 '+W+' 300');
 const X=i=>L+i*(W-L-R)/Math.max(1,n-1);
 const scale=(a,b)=>{const pad=(b-a)*.1||.01;return {y:v=>20+244*(b+pad-v)/(b-a+2*pad),at:f=>b+pad-f*(b-a+2*pad)}};
 const main=scale(Math.min(...values,mean-sd),Math.max(...values,mean+sd)),ref=scale(Math.min(...px),Math.max(...px));
 const series=(vs,axis,color,width)=>'<polyline fill="none" stroke="'+color+'" stroke-width="'+width+'" points="'+vs.map((v,i)=>X(i).toFixed(2)+','+axis.y(v).toFixed(2)).join(' ')+'"/>';
 let code='<rect x="'+L+'" width="'+(W-L-R)+'" y="'+main.y(mean+sd)+'" height="'+(main.y(mean-sd)-main.y(mean+sd))+'" fill="#4a90d9" opacity=".12"/>';
 for(const f of [0,.25,.5,.75,1]){
   const y=20+f*244;
   code+='<line x1="'+L+'" x2="'+(W-R)+'" y1="'+y+'" y2="'+y+'" stroke="#2a3340"/>'+
    '<text class="mh-label" x="'+(L-5)+'" y="'+(y+4)+'" text-anchor="end">'+main.at(f).toFixed(ratio?4:0)+'</text>'+
    '<text class="mh-label" x="'+(W-R+5)+'" y="'+(y+4)+'">'+ref.at(f).toFixed(0)+'</text>';
 }
 const ticks=W<550?3:6;
 for(let j=0;j<ticks;j++){
   const i=Math.round(j*(n-1)/(ticks-1)),label=n<=250?pts[i][0].slice(5):pts[i][0].slice(0,7);
   code+='<text class="mh-label" x="'+X(i)+'" y="289" text-anchor="'+(j===0?'start':j===ticks-1?'end':'middle')+'">'+label+'</text>';
 }
 code+=series(px,ref,'#2fb39b',1.35)+'<line x1="'+L+'" x2="'+(W-R)+'" y1="'+main.y(mean)+'" y2="'+main.y(mean)+'" stroke="#e0a63a" stroke-dasharray="5 4"/>'+series(values,main,'#549fed',1.85);
 if(n<=60)values.forEach((v,i)=>{code+='<circle cx="'+X(i)+'" cy="'+main.y(v)+'" r="'+(n<=20?3:2)+'" fill="#75baff"/>'});
 svg.innerHTML=code+'<line id="mh-cursor" y1="10" y2="269" stroke="#d6dde5" stroke-dasharray="3 3"/>';
 focus(selected);
}
function point(e){
 const box=svg.getBoundingClientRect(),local=(e.clientX-box.left)*W/box.width;
 focus(start+Math.round(Math.min(1,Math.max(0,(local-L)/(W-L-R)))*(end-start-1)));
}
svg.addEventListener('pointermove',point);svg.addEventListener('pointerdown',point);
svg.addEventListener('keydown',e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();focus(selected+(e.key==='ArrowLeft'?-1:1))}});
el('prev').onclick=()=>focus(selected-1);el('next').onclick=()=>focus(selected+1);el('last').onclick=()=>draw();
pick.onchange=()=>draw(false);span.onchange=()=>draw();
draw();
if(window.ResizeObserver)new ResizeObserver(()=>{if(Math.round(svg.getBoundingClientRect().width)!==W)draw(false)}).observe(svg);
})();</script>
"""
