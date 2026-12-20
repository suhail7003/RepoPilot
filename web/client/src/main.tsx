import React,{useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {QueryClient,QueryClientProvider,useQuery} from '@tanstack/react-query';
import './style.css';
type Excerpt={id:string;path:string;start:number;end:number;symbol:string;text?:string;github_url?:string};
type Citation={evidence_id:string;start:number;end:number};
type Design={claims:{text:string;citations:Citation[]}[];assumptions:string[];risks:string[];suggested_tests:string[];follow_up_question:string};
type Proposal={id:string;digest:string;base_sha:string;diff:string;state:string};
type Run={status:string;request:{provider:string;task:string};snapshot?:{repository:string;commit:string;coverage:{fetched:number;partial:boolean}};ranking?:{enhanced:Excerpt[];baseline:Excerpt[]};result?:{design?:Design;evidence:Excerpt[];proposal?:Proposal;error?:string;patch_error?:string;usage?:unknown;review?:unknown}};
type Event={sequence:number;stage:string;message:string};
type Summary={id:string;status:string;task:string};
const active=new Set(['queued','snapshotting','analyzing','exploring','designing','reviewing']);
async function request<T>(url:string,opts?:RequestInit):Promise<T>{const r=await fetch(url,opts);const body=await r.json();if(!r.ok)throw Error(typeof body.detail==='string'?body.detail:'Request failed');return body as T}
function mutation(method:string,token:string,body:unknown):RequestInit{return{method,headers:{'Content-Type':'application/json','X-CSRF-Token':token},body:JSON.stringify(body)}}
function App(){
 const [csrf,setCsrf]=useState(''),[id,setId]=useState(()=>localStorage.getItem('repopilot_run')||'');
 const [sample,setSample]=useState(true),[repo,setRepo]=useState(''),[ref,setRef]=useState(''),[task,setTask]=useState('Page 1 returns records 11-20 when the page size is 10.'),[provider,setProvider]=useState('replay'),[mode,setMode]=useState('explain');
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[collapsed,setCollapsed]=useState(false),[tab,setTab]=useState('Overview'),[ranking,setRanking]=useState<'enhanced'|'baseline'>('enhanced'),[excerpt,setExcerpt]=useState<Excerpt|null>(null),[highlight,setHighlight]=useState<[number,number]|null>(null);
 const gridRef=useRef<HTMLCanvasElement>(null);
 useEffect(()=>{
  const canvas=gridRef.current;
  if(!canvas)return;
  const ctx=canvas.getContext('2d');
  if(!ctx)return;
  const motion=window.matchMedia('(prefers-reduced-motion: reduce)');
  const workspace=canvas.parentElement;
  if(!workspace)return;
  let frame=0, width=0, height=0, left=0, top=0, x=-1000, y=-1000, targetX=0, targetY=0, dx=0, dy=0, targetDx=0, targetDy=0, lastX=0, lastY=0, lastTime=0, previousFrame=0, hasPointer=false;
  const draw=(time:number)=>{
   frame=0;
   const elapsed=previousFrame?Math.min(time-previousFrame,50):16.67;
   previousFrame=time;
   const positionEase=1-Math.exp(-elapsed/100);
   const distortionEase=1-Math.exp(-elapsed/180);
   if(hasPointer){x+=(targetX-x)*positionEase;y+=(targetY-y)*positionEase}
   dx+=(targetDx-dx)*distortionEase;dy+=(targetDy-dy)*distortionEase;
   targetDx*=Math.exp(-elapsed/220);targetDy*=Math.exp(-elapsed/220);
   ctx.clearRect(0,0,width,height);
   const warp=(px:number,py:number):[number,number]=>{
    const dist=Math.hypot(px-x,py-y);
    const weight=Math.exp(-(dist*dist)/(2*120*120));
    return [px+dx*weight,py+dy*weight];
   };
   ctx.lineWidth=1;ctx.strokeStyle='rgba(139,148,158,0.16)';
   for(let axis=0;axis<2;axis++){
    const max=axis===0?width:height, length=axis===0?height:width;
    for(let line=0;line<=max+40;line+=40){
     ctx.beginPath();
     for(let t=0;t<=length+10;t+=10){
      const [px,py]=axis===0?warp(line,t):warp(t,line);
      if(t===0)ctx.moveTo(px+.5,py+.5);else ctx.lineTo(px+.5,py+.5);
     }
     ctx.stroke();
    }
   }
   if(Math.abs(dx)+Math.abs(dy)+Math.abs(targetDx)+Math.abs(targetDy)>.08 || (hasPointer&&Math.hypot(targetX-x,targetY-y)>.2))frame=requestAnimationFrame(draw);
   else previousFrame=0;
  };
  const schedule=()=>{if(!frame)frame=requestAnimationFrame(draw)};
  const resize=()=>{
   const rect=workspace.getBoundingClientRect();
   left=Math.max(0,rect.left);top=Math.max(0,rect.top);
   const right=Math.min(window.innerWidth,rect.right),bottom=Math.min(window.innerHeight,rect.bottom);
   width=Math.max(0,right-left);height=Math.max(0,bottom-top);
   Object.assign(canvas.style,{left:`${left}px`,top:`${top}px`,width:`${width}px`,height:`${height}px`});
   const ratio=Math.min(window.devicePixelRatio||1,2);
   canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);ctx.setTransform(ratio,0,0,ratio,0,0);schedule();
  };
  const move=(event:PointerEvent)=>{
   if(event.pointerType!=='mouse'||motion.matches)return;
   if(event.clientX<left||event.clientX>left+width||event.clientY<top||event.clientY>top+height){hasPointer=false;targetDx=targetDy=0;schedule();return}
   const px=event.clientX-left,py=event.clientY-top;
   if(hasPointer){const elapsed=Math.max(8,event.timeStamp-lastTime);targetDx=Math.max(-14,Math.min(14,(px-lastX)*16/elapsed));targetDy=Math.max(-14,Math.min(14,(py-lastY)*16/elapsed))}
   else{x=px;y=py}
   targetX=lastX=px;targetY=lastY=py;lastTime=event.timeStamp;hasPointer=true;schedule();
  };
  const reset=()=>{hasPointer=false;targetDx=targetDy=0;schedule()};
  const leave=(event:PointerEvent)=>{if(!event.relatedTarget)reset()};
  const preference=()=>{if(motion.matches){hasPointer=false;dx=dy=targetDx=targetDy=0;schedule()}};
  const observer=new ResizeObserver(resize);observer.observe(workspace);
  window.addEventListener('resize',resize);window.addEventListener('scroll',resize,{passive:true});window.addEventListener('pointermove',move,{passive:true});document.addEventListener('pointerout',leave);window.addEventListener('blur',reset);motion.addEventListener('change',preference);resize();
  return()=>{cancelAnimationFrame(frame);observer.disconnect();window.removeEventListener('resize',resize);window.removeEventListener('scroll',resize);window.removeEventListener('pointermove',move);document.removeEventListener('pointerout',leave);window.removeEventListener('blur',reset);motion.removeEventListener('change',preference)};
 },[]);
 useEffect(()=>{request<{csrf_token:string}>('/api/session').then(x=>setCsrf(x.csrf_token)).catch(e=>setError(e.message))},[]);
 const q=useQuery({queryKey:['run',id],queryFn:()=>request<Run>('/api/runs/'+encodeURIComponent(id)),enabled:!!id&&!!csrf,refetchInterval:q=>active.has(q.state.data?.status||'')?1000:false});
 const events=useQuery({queryKey:['events',id],queryFn:()=>request<{events:Event[]}>('/api/runs/'+encodeURIComponent(id)+'/events?after=0'),enabled:!!id&&!!csrf,refetchInterval:()=>active.has(q.data?.status||'')?1000:false});
 const history=useQuery({queryKey:['history'],queryFn:()=>request<{runs:Summary[]}>('/api/runs'),enabled:!!csrf,refetchInterval:()=>active.has(q.data?.status||'')?1000:false});
 useEffect(()=>{if(q.data&&!active.has(q.data.status)){void events.refetch();void history.refetch()}},[q.data?.status]);
 const run=q.data,design=run?.result?.design,proposal=run?.result?.proposal,coverage=run?.snapshot?.coverage;
 const readable=(s:string)=>s.replace(/_/g,' ');
 function reset(){setId('');setExcerpt(null);setError('');setTab('Overview');localStorage.removeItem('repopilot_run')}
 async function start(){setBusy(true);setError('');try{const r=await request<{run_id:string}>('/api/runs',mutation('POST',csrf,{sample,repository:repo,ref:ref||null,task,provider,mode}));setId(r.run_id);localStorage.setItem('repopilot_run',r.run_id);setExcerpt(null);setTab('Overview');void history.refetch()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function action(a:'cancel'|'delete'){try{await request('/api/runs/'+encodeURIComponent(id)+(a==='cancel'?'/cancel':''),mutation(a==='cancel'?'POST':'DELETE',csrf,{}));if(a==='delete')reset();else{await q.refetch();await events.refetch()}await history.refetch()}catch(e){setError((e as Error).message)}}
 async function decide(d:string){if(!proposal)return;setBusy(true);try{await request('/api/proposals/'+encodeURIComponent(proposal.id)+'/decision',mutation('POST',csrf,{digest:proposal.digest,decision:d}));await q.refetch()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function show(item:Excerpt,range:[number,number]|null=null){try{setExcerpt(await request<Excerpt>('/api/runs/'+encodeURIComponent(id)+'/evidence/'+encodeURIComponent(item.id)));setHighlight(range);setTab('Source')}catch(e){setError((e as Error).message)}}
 return <div className={'app '+(collapsed?'collapsed':'')}><aside className="sidebar"><div className="brand"><span className="logo">R</span>{!collapsed&&<strong>RepoPilot</strong>}<button className="icon" aria-label="Toggle sidebar" onClick={()=>setCollapsed(!collapsed)}>☰</button></div><button className="new" onClick={reset}>{collapsed?'+':'+  New investigation'}</button>{!collapsed&&<><div className="side-label">Recent</div>{history.data?.runs.map(x=><button className={'history '+(x.id===id?'selected':'')} key={x.id} onClick={()=>{setId(x.id);setExcerpt(null);setTab('Overview');localStorage.setItem('repopilot_run',x.id)}}><span>{x.task}</span><small>● {readable(x.status)}</small></button>)}{!history.data?.runs.length&&<p className="muted">No investigations yet</p>}</>}</aside><main className="workspace"><canvas ref={gridRef} className="background-grid" aria-hidden="true"/><header className="topbar"><div><span className="muted">Workspace</span><span className="slash">/</span><strong>{run?.snapshot?.repository||'Investigation'}</strong>{run?.snapshot&&<span className="commit">{run.snapshot.commit.slice(0,8)}</span>}</div>{run&&<span className="status">● {readable(run.status)}</span>}</header><div className="content">{(error||q.error)&&<div className="notice error" role="alert">{error||(q.error as Error).message}</div>}
 {!id&&<div className="form-wrap"><div className="heading"><span className="eyebrow">REPOSITORY INVESTIGATION</span><h1>What are we looking into?</h1><p>Explore a codebase with evidence-backed answers.</p></div><section className="form-card"><label>Public repository<input value={repo} disabled={sample} placeholder="owner/repository" onChange={e=>setRepo(e.target.value)}/></label><label>Branch or commit <span className="muted">Optional</span><input value={ref} disabled={sample} placeholder="Default branch" onChange={e=>setRef(e.target.value)}/></label><label>Investigation<textarea value={task} placeholder="What would you like to investigate?" onChange={e=>setTask(e.target.value)}/></label><div className="form-row"><label>Mode<select value={mode} onChange={e=>setMode(e.target.value)}><option value="explain">Explain</option><option value="fix">Propose fix</option></select></label><label>Provider<select value={provider} onChange={e=>setProvider(e.target.value)}><option value="replay">Replay — scripted sample</option><option value="claude">Claude API</option></select></label></div><label className="check"><input type="checkbox" checked={sample} onChange={e=>setSample(e.target.checked)}/> Use offline pagination sample</label><div className="form-footer"><small>{provider==='claude'?'Source excerpts are sent to Anthropic; usage charges apply.':'Replay is scripted and does not use AI.'}</small><button className="primary" disabled={!csrf||busy} onClick={start}>Run investigation →</button></div></section></div>}
 {id&&!run&&<div className="empty">Loading investigation…</div>}{run&&<div className="results"><div className="result-heading"><div><span className="eyebrow">INVESTIGATION</span><h1>{run.request.task||'Investigation'}</h1><p>{run.request.provider==='replay'?'Replay · scripted sample':'Claude API'}{coverage&&` · ${coverage.fetched} files fetched`}</p></div><button className="secondary" onClick={()=>action(active.has(run.status)?'cancel':'delete')}>{active.has(run.status)?'Cancel':'Delete'}</button></div>{coverage?.partial&&<div className="notice warning">Partial snapshot: some files were not fetched.</div>}{active.has(run.status)&&<div className="progress"><span className="spinner"/><div><strong>{readable(run.status)}</strong><p>{events.data?.events.slice(-1)[0]?.message}</p></div></div>}
 <nav className="tabs" aria-label="Investigation views">{['Overview','Source',...(proposal?['Patch']:[]),'Activity'].map(t=><button key={t} className={tab===t?'selected':''} onClick={()=>setTab(t)}>{t}</button>)}</nav>
 {tab==='Overview'&&<div className="view"><h2>Findings</h2>{run.result?.error&&<div className="notice error">{run.result.error}</div>}{run.result?.patch_error&&<div className="notice error">{run.result.patch_error}</div>}{design?.claims.map((c,i)=><article className="finding" key={i}><p>{c.text}</p><div className="citations">{c.citations.map((v,j)=>{const e=run.result?.evidence.find(x=>x.id===v.evidence_id);return e?<button key={j} onClick={()=>show(e,[v.start,v.end])}>{e.path}:{v.start}–{v.end} ↗</button>:null})}</div></article>)}{!design?.claims.length&&<div className="empty">{active.has(run.status)?'Findings will appear here.':'No findings available.'}</div>}{([['Assumptions',design?.assumptions],['Risks',design?.risks],['Suggested tests',design?.suggested_tests]] as [string,string[]|undefined][]).map(([n,v])=>v?.length?<section className="details" key={n}><h3>{n}</h3><ul>{v.map((x,i)=><li key={i}>{x}</li>)}</ul></section>:null)}{design?.follow_up_question&&<div className="notice info">{design.follow_up_question}</div>}{proposal&&<button className="secondary" onClick={()=>setTab('Patch')}>Review proposed patch →</button>}</div>}
 {tab==='Source'&&<div className="source-layout"><div className="source-list"><div className="list-head"><h2>Excerpts</h2><select aria-label="Ranking" value={ranking} onChange={e=>setRanking(e.target.value as 'enhanced'|'baseline')}><option value="enhanced">Enhanced</option><option value="baseline">Original question</option></select></div>{run.ranking?.[ranking].map(x=><button className={'source-item '+(excerpt?.id===x.id?'selected':'')} key={x.id} onClick={()=>show(x)}><strong>{x.path}</strong><span>{x.symbol||'Source'} · {x.start}–{x.end}</span></button>)}</div><div className="code-panel"><div className="code-head"><strong>{excerpt?.path||'Select an excerpt'}</strong>{excerpt&&<div className="actions"><button onClick={()=>navigator.clipboard.writeText(excerpt.text||'').catch(()=>setError('Could not copy source.'))}>Copy</button>{excerpt.github_url&&<a href={excerpt.github_url} target="_blank" rel="noreferrer">GitHub ↗</a>}</div>}</div>{excerpt&&<pre className="code">{(excerpt.text||'').split(/\r\n|\n|\r/).map((line,i)=><span className={'code-line '+(highlight&&i+excerpt.start>=highlight[0]&&i+excerpt.start<=highlight[1]?'highlight':'')} key={i}><span className="line-number">{i+excerpt.start}</span>{line||' '}{'\n'}</span>)}</pre>}</div></div>}
 {tab==='Patch'&&proposal&&<div className="view"><div className="patch-heading"><div><h2>Proposed patch</h2><p>Base {proposal.base_sha.slice(0,12)}</p></div><span className="status">{readable(proposal.state)}</span></div><div className="notice warning">Source and syntax checks passed · Tests not run</div><pre className="diff" data-testid="patch-diff">{(proposal.diff.match(/[^\n]*\n|[^\n]+$/g)||[]).map((line,i)=><span key={i} className={line.startsWith('+')&&!line.startsWith('+++')?'added':line.startsWith('-')&&!line.startsWith('---')?'removed':''}>{line}</span>)}</pre><div className="actions"><button className="primary" disabled={busy||proposal.state!=='awaiting_decision'} onClick={()=>decide('approve')}>Approve download</button><button className="secondary" disabled={busy||proposal.state!=='awaiting_decision'} onClick={()=>decide('reject')}>Reject</button>{proposal.state==='approved'&&<a href={'/api/proposals/'+encodeURIComponent(proposal.id)+'/patch'}>Download approved patch ↓</a>}{proposal.state==='rejected'&&<span className="muted">Rejected. Download disabled.</span>}</div></div>}
 {tab==='Activity'&&<div className="view"><h2>Activity</h2><div className="timeline">{events.data?.events.map(e=><div className="event" key={e.sequence}><span>●</span><div><strong>{readable(e.stage)}</strong><p>{e.message}</p></div></div>)}</div>{!!run.result?.usage&&<section className="details"><h3>Usage</h3><pre>{JSON.stringify(run.result.usage,null,2)}</pre></section>}{!!run.result?.review&&<details className="details"><summary>Review details</summary><pre>{JSON.stringify(run.result.review,null,2)}</pre></details>}</div>}</div>}</div></main></div>
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient()}><App/></QueryClientProvider>);

