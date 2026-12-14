const ORIGIN = 'https://liao2529635004-ship-it.github.io';
const URL_BASE = 'https://api.github.com/repos/liao2529635004-ship-it/macro-board/actions/workflows/risk-board.yml';
const WINDOW = 20 * 60000;
async function gh(env, path, method = 'GET') {
  const r = await fetch(URL_BASE+path,{
    method, headers:{'User-Agent':'qx-risk-refresh',Accept:'application/vnd.github+json',
      'X-GitHub-Api-Version':'2026-03-10',Authorization:'Bearer '+env.GH_DISPATCH,
      'Content-Type':'application/json'},
    body:method==='POST'?JSON.stringify({ref:'main'}):undefined,signal:AbortSignal.timeout(8500),
    redirect:'manual'
  });
  if(!r.ok)throw new Error('github-'+r.status);
  return r.status===204?{}:r.json();
}
async function breadth() {
  const r=await fetch('https://legulegu.com/stockdata/market-activity',{
    headers:{Accept:'text/html','User-Agent':'Mozilla/5.0 (compatible; QX-RiskBoard/1.0)'},signal:AbortSignal.timeout(6500)});
  if(!r.ok)throw new Error('market-'+r.status);
  const html=await r.text();
  const asof=html.match(/class="market-activity-time"[^>]*>\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})(?::\d{2})?/);
  const table=html.match(/<table\b[^>]*>([\s\S]*?)<\/table>/i);
  if(!asof||!table)throw new Error('format');
  const data=table[1].replace(/<[^>]*>/g,' ').trim().split(/\s+/);
  const values=['上涨','下跌','真实涨停','真实跌停'].map(k=>{
    const i=data.indexOf(k);
    return i<0?NaN:Number(data[i+1].replaceAll(',',''));
  });
  const [up,down,limitUp,limitDown]=values;
  if(values.some(v=>!Number.isInteger(v)||v<0||v>12000)||up+down<100||limitUp>up||limitDown>down)throw new Error('format');
  return {asof:asof[1],values};
}
export class Gate {
  constructor(ctx,env){this.ctx=ctx;this.env=env;this.pending={}}
  async fetch(req){
    const path=new URL(req.url).pathname;
    const key=path==='/breadth'?'breadth':'board';
    if(!this.pending[key]){
      this.pending[key]=this.process(key,path==='/refresh').finally(()=>{delete this.pending[key]});
    }
    let data=await this.pending[key];
    if(path==='/refresh'&&data.state==='idle')data=await this.processRefresh();
    return Response.json(data,{status:data.state==='error'?503:200});
  }
  async processRefresh(){
    if(!this.pending.board)this.pending.board=this.process('board',true).finally(()=>{delete this.pending.board});
    return this.pending.board;
  }
  async process(key,trigger){
    const now=Date.now(),storage=this.ctx.storage;
    const prior=await storage.get(key);
    const reuse=prior&&(prior.state==='running'||prior.state==='error'||
      (prior.state==='success'&&now-prior.start<WINDOW)||(prior.state==='failure'&&now-prior.start<300000));
    if(prior&&now-prior.checked<(key==='breadth'?45000:18000)&&(!trigger||reuse))return prior;
    let result;
    try{
      if(key==='breadth')result={state:'ready',...await breadth()};
      else if(!this.env.GH_DISPATCH)result={state:'error',reason:'setup'};
      else {
        const list=(await gh(this.env,'/runs?branch=main&per_page=12')).workflow_runs;
        // A queued interface deployment must not mask an ongoing data refresh.
        const updates=list.filter(x=>['schedule','workflow_dispatch'].includes(x.event));
        const active=updates.find(x=>x.status==='in_progress')||updates.find(x=>x.status!=='completed');
        const run=active||updates[0];
        const start=run?Date.parse(run.created_at):0;
        const recent=run&&now-start<WINDOW;
        if(active || (recent && (run.conclusion==='success'||now-start<300000)) || (!trigger&&run)){
          result={state:active?'running':run.conclusion==='success'?'success':'failure',id:run.id,start};
        }else if(prior?.sent && now-prior.sent<60000){
          result={...prior,state:'running'};
        }else if(trigger){
          await storage.put(key,{state:'running',start:now,sent:now,checked:now});
          const response=await gh(this.env,'/dispatches','POST');
          result={state:'running',id:response.workflow_run_id||null,start:now,sent:now};
        }else result={state:'idle'};
      }
    }catch(e){
      const reason=/^(github-|market-)\d+$|^format$/.test(e.message)?e.message:(e.name==='TypeError'?'network':e.name==='SyntaxError'?'invalid':'upstream');
      result={state:'error',reason};
    }
    result.checked=now;
    await storage.put(key,result);
    return result;
  }
}
export default {
  // UTC 08:30 = Shanghai 16:30, after the Hong Kong closing auction.
  async scheduled(event,env){
    if(event.scheduledTime >= Date.parse('2027-01-27T19:00:00Z'))return;
    const gate=env.GATE.get(env.GATE.idFromName('macro-board-v1'));
    const res=await gate.fetch('https://gate/refresh');
    const result=await res.json();
    if(!res.ok||!['running','success'].includes(result.state))throw Error('Daily FOMC refresh unavailable');
    console.log('FOMC daily check',result.state,result.id);
  },
  async fetch(request,env){
    const u=new URL(request.url),path=u.pathname;
    if(request.headers.get('Origin')!==ORIGIN||u.search||!['/refresh','/status','/breadth'].includes(path))
      return new Response('Not found',{status:404});
    const headers={'Access-Control-Allow-Origin':ORIGIN,'Vary':'Origin','Cache-Control':'no-store',
      'Access-Control-Allow-Methods':'POST, GET, OPTIONS','Content-Type':'application/json'};
    if(request.method==='OPTIONS')return new Response(null,{status:204,headers});
    if(request.method!==(path==='/refresh'?'POST':'GET'))return new Response(null,{status:405,headers});
    const obj=env.GATE.get(env.GATE.idFromName('macro-board-v1'));
    const res=await obj.fetch('https://gate'+path);
    return new Response(res.body,{status:res.status,headers});
  }
};
