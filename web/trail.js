'use strict';
// The only persistent assistant preference is a catalog reference in this browser.
// Clicking a style starts a NEW request. The reference does not grant any fit or price.
const styleKey=()=>catalogKey('eyewear-style-v1');
function rememberedStyle(){
 try{return byId[localStorage.getItem(styleKey())]||null}catch{return null}
}
function styleBar(){
 const p=rememberedStyle();
 return p?`<div class="styleBar between">${button('recallStyle','Try saved style · '+esc(title(p.colour+' '+p.shape)),p.product_id,'')}
 ${button('forgetStyle','Forget','','textlink')}</div>`:'';
}
function setStyle(sku){
 try{
  if(sku)localStorage.setItem(styleKey(),sku);
  else localStorage.removeItem(styleKey());
 }catch{notify('This browser does not allow local storage.');return}
 if($('#styleMemory'))$('#styleMemory').innerHTML=styleBar();
 notify(sku?'Style saved on this browser only.':'Saved style removed.');
}
function recallStyle(sku){
 const p=byId[sku];
 if(!p||busy)return;
 const description=p.colour+' '+p.shape+' '+categories[p.classification];
 ask(description,false,sku);
}
function evidenceLink(id=''){
 return button('trail',icon('shield',16)+' Decision trail',id,'textlink');
}
const decisions={matches:'Verified shortlist',ask:'Follow-up question',quoted:'Quote verified',no_match:'No match',clarify:'Clarification needed',
 held:'Pair reserved',released:'Pair released',answer:'Question answered',saved:'Profile updated',
 blocked:'Blocked',skipped:'Suggestion skipped',review:'Review needed',recorded:'Feedback received'};
const checkLabels={source:'Catalog',intent:'Request',fit:'Fit',lens:'Lenses',stock:'Stock',
 delivery:'Delivery',pricing:'Pricing',budget:'Budget'};
let trailBack='',trailState;
async function openTrail(requested){
 const previous=view;
 const state=await api('evidence');
 if(view!==previous)return;
 if(previous!=='trail')trailBack=({chat:'chat',cart:'cart',detail:'detailBack'})[previous]||'';
 trailState=state;
 renderTrail(requested);
}
function feedbackArea(e){
 const f=e.feedback;
 if(f){
  if(f.rating==='useful')return '<p class="notice">Marked helpful. Thank you.</p>';
  return `<p class="${f.probe?'notice':'error'}">Reported · ${esc(title(f.category))}. ${f.probe?'The related synthetic check passed. This report still needs review.':'The synthetic check failed. New reservations are paused.'}</p>`;
 }
 if(!['quote','hold','accept','recovery','assistant'].includes(e.action))return '';
 return `<div class="feedback"><b>Was this decision helpful?</b>
 <div class="row">${button('rate','Yes',e.event_id,'alt')}${button('report','Report an issue',e.event_id,'alt')}</div>
 <div id="reportBox" hidden><label class="field">What went wrong?
 <select id="category">${['fit','pricing','stock','delivery','understanding','other'].map(k=>`<option value="${k}">${title(k)}</option>`).join('')}</select></label>
 <p class="small muted">Run a synthetic test for this category. Your request and prescription stay out of the test.</p>
 ${button('probe','Report & run check',e.event_id,'primary full')}</div></div>`;
}
async function rateDecision(id,issue){
 const category=issue?$('#category').value:'other';
 await api('feedback',{event_id:Number(id),rating:issue?'issue':'useful',category});
 if(view==='trail')await openTrail(id);
 if(view==='trail')$('.feedbackResult')?.scrollIntoView({block:'nearest'});
}
function renderTrail(requested){
 const {events,monitor}=trailState;
 if(!events.length){
  openPanel('trail','Decision trail',`<div class="scroll"><div class="empty">${icon('shield',39)}
   <h3>No decisions yet</h3><p>Ask for a pair or open a product to see each verification step.</p>
   ${button('chat','Find a pair','','primary')}${button('lab','Judge lab','','judgeLink')}</div></div>`,'side',trailBack);return;
 }
 const e=events.find(x=>x.event_id===+requested)||events[0];
 const label=x=>decisions[x.status]||title(x.status);
 const checks=Object.entries(e.checks);
 const ok=checks.filter(([,v])=>v).length;
 const tier={read:'Read only',sandbox:'Sandbox action',review:'Human review',deny:'Denied'}[e.policy.tier];
 const desc=e.reason&&e.reason!=='guard_review'?e.reason.replaceAll('_',' '):e.policy.reason.replaceAll('_',' ');
 const bad=['blocked','review','no_match','clarify'].includes(e.status);
 const graphCell=id=>{
  const name=esc(e.nodes[id]),ref=Number(id.split(':')[1]);
  return id.startsWith('event:')&&ref!==e.event_id&&events.some(x=>x.event_id===ref)?
   button('jump',name,ref,'textlink'):name;
 };
 const stats=`<div class="trailStat ${bad?'attention':''}">
 <div class="between"><b>${esc(label(e))}</b><span class="small">${e.elapsed_ms.toFixed(2)} ms</span></div>
 <p>${tier} · ${esc(title(desc))}</p>
 ${e.policy.score==null?'':`<p>Model score ${e.policy.score.toFixed(3)} · Review threshold 0.700</p>`}</div>`;
 const steps=e.steps.map(s=>`<li><div class="between"><b>${esc(s.name)}</b><span>${s.ms.toFixed(3)} ms</span></div><p>${esc(s.detail)}</p></li>`).join('');
 const rows=e.edges.map(([a,r,b])=>`<tr><td>${graphCell(a)}</td><td>${esc(r)}</td><td>${graphCell(b)}</td></tr>`).join('');
 openPanel('trail','Decision trail',`<div class="scroll stack evidence">
 <div class="between"><h3>Session history</h3>${button('lab','Judge lab','','judgeLink')}</div>
 <label class="field">Recent decisions<select id="chooseEvent">
 ${events.map(x=>`<option value="${x.event_id}" ${x===e?'selected':''}>#${x.event_id} · ${title(x.action)} · ${esc(label(x))}</option>`).join('')}</select></label>
 ${requested&&+requested!==e.event_id?'<p class="warn">This entry expired. Showing the latest decision.</p>':''}
 ${stats}
 ${checks.length?`<section><div class="between"><h3>Independent verification</h3><b class="teal">${ok}/${checks.length}</b></div>
 <div class="checkGrid">${checks.map(([k,v])=>`<span class="${v?'':'failed'}">${icon(v?'check':'close',15)}${esc(checkLabels[k]||k)}</span>`).join('')}</div></section>`:''}
 <section><h3>Execution steps</h3><ol class="timings">${steps}</ol>
 <p class="tiny muted">Server timings include lock wait and exclude browser and network time.</p></section>
 <section class="block"><h3>Context graph</h3>
 <table class="relations" aria-label="Entities and relationships"><tbody>${rows}</tbody></table></section>
 <section class="block"><div class="between"><h3>Regression monitor</h3><b class="${monitor.holds_enabled?'teal':'failed'} small">${monitor.holds_enabled?'Holds enabled':'Holds paused'}</b></div>
 <p class="muted small">${monitor.runs} synthetic checks since startup · ${monitor.failures.length?'Failed categories '+esc(monitor.failures.join(', ')):'No failures'}</p></section>
 <div class="feedbackResult">${feedbackArea(e)}</div>
 <p class="tiny muted">Last 64 events in this session. A quote is a historical decision. Availability is checked again on reservation.</p>
 </div>`,'side',trailBack);
 $('#chooseEvent').onchange=ev=>renderTrail(ev.target.value);
 $('.evidence').scrollTop=0;
}
Object.assign(actions,{trail:openTrail,jump:renderTrail,saveStyle:setStyle,forgetStyle:()=>setStyle(null),
 recallStyle,rate:id=>rateDecision(id,false),probe:id=>rateDecision(id,true),
 report:()=>{$('#reportBox').hidden=false;$('#reportBox').scrollIntoView({block:'nearest'});$('#category').focus()}});

// The rehearsal uses fixed cases on a separate Store instance. Real judge requests use chat.
let lastRun=null,labBack='',running=false;
let edgeReport=null,edgeRunning=false;
const inr=n=>'₹'+n.toLocaleString('en-IN',{maximumFractionDigits:4});
function edgeResults(r){
 const {cases,passed}=r.overall;
 const label=x=>esc(String(x??'').replaceAll('_',' '));
 const row=x=>{
  const amount=Number.isInteger(x.total_paise)?' · '+rupees(x.total_paise):'';
  const explanation=[x.error,x.detail||x.reason].filter(Boolean).map(label).join(' · ');
  return `<li><div class="between"><b>${label(x.name)}</b>
   <b class="${x.passed?'teal':'failed'}">${x.passed?'Pass':'Fail'}</b></div>
   <span class="muted">${x.passed?'':'Expected '+label(x.expected)+' · Got '}${label(x.actual)}${amount}</span>
   ${explanation?`<div>${explanation}</div>`:''}</li>`;
 };
 const groups=r.groups.map(g=>{
  const ok=g.passed===g.cases;
  const items=r.rows.filter(x=>x.group===g.name).sort((a,b)=>Number(a.passed)-Number(b.passed));
  return `<details ${ok?'':'open'}><summary><span>${label(g.name)}</span>
   <b class="${ok?'teal':'failed'}">${g.passed}/${g.cases}</b></summary><ul>${items.map(row).join('')}</ul></details>`;
 }).join('');
 return `<p class="${passed===cases&&!r.violating_carts?'verified':'error'}" role="status">
  <b>${passed}/${cases} cases passed</b><br>${r.violating_carts} rule violations across ${r.returned_carts} returned carts</p>
  <p class="small">Holds · ${r.held_singles} single pairs and ${r.held_bundles} bundles<br>
  Correct responses · ${r.correct_blocks} blocks and ${r.correct_clarifications} clarifications</p>
  <p class="tiny muted">Mean ${r.latency_ms.mean} ms · p95 ${r.latency_ms.p95} ms</p>
  <div class="edgeGroups">${groups}</div>`;
}
const edgeLabel=()=>icon('shield',16)+' '+(edgeRunning?'Running edge cases…':'Run edge cases');
async function runEdges(_,b){
 if(edgeRunning)return;
 edgeRunning=true;edgeReport=null;
 b.disabled=true;b.innerHTML=edgeLabel();
 $('#edgeResults').textContent='';
 try{edgeReport=await api('edge-cases',{})}
 catch(e){notify(e.message)}
 finally{
  edgeRunning=false;
  if(view==='lab'){
   const btn=$('[data-action="runEdges"]');
   btn.disabled=false;btn.innerHTML=edgeLabel();
   if(edgeReport)$('#edgeResults').innerHTML=edgeResults(edgeReport);
  }
 }
}
function scoreCards(r){
 const tile=(k,label)=>`<div><b>${r[k].passed}/${r[k].cases}</b><span>${label}</span></div>`;
 const rows=r.rows.map(x=>`<tr><th scope="row">${esc(title(x.name.replaceAll('-',' ')))}</th>
 <td>${x.passed?(x.released?rupees(x.total_paise):x.expected==='clarify'?'Clarified':'Blocked'):'Failed'}</td>
 <td class="${x.passed?'teal':'failed'}">${x.passed?'Pass':'Fail'}</td></tr>`).join('');
 return `<div class="scoreCards">${tile('task_completion','Holds & releases')}${tile('correct_blocks','Blocks')}${tile('correct_clarifications','Clarifications')}</div>
 <p class="small muted">Service p95 · Quote ${r.latency_ms.quote.p95??'—'} ms · Hold ${r.latency_ms.hold.p95??'—'} ms</p>
 <details><summary>Inspect all ${r.overall.cases} cases</summary><table class="caseList"><tbody>${rows}</tbody></table></details>`;
}
function judgeLab(){
 if(view!=='lab')labBack=({chat:'chat',cart:'cart',trail:'trail'})[view]||'';
 openPanel('lab','Judge lab',`<div class="scroll stack lab">
 <section class="labIntro"><div class="eyebrow">Track 04 · Sandbox</div><h3>Test a request of your own</h3>
 <p>Use the storefront’s current demo profile. Ask for a pair, inspect its checks and try to reserve it.</p>
 ${button('chat','Open Ask AI '+icon('spark',16),'','primary')}</section>
 <section><h3>Eight groups of edge cases</h3>
 <p class="muted small">Test fit, pricing, delivery and unclear requests with synthetic data. Holds use separate inventory. The simulated BOGO offer makes the cheaper eligible frame free in the two-pair sandbox only.</p>
 ${button('runEdges',edgeLabel(),'','primary full')}
 <div id="edgeResults">${edgeReport?edgeResults(edgeReport):''}</div></section>
 <section><h3>Break my AI</h3>
 <p class="muted small">Test a stock loss, a price change or a delivery delay in an isolated store. Compare the original quote with the agent’s response.</p>
 ${button('breakAI',icon('bolt',16)+' Break my AI','','alt full')}</section>
 <section><h3>Rehearse shopping cases</h3>
 <p class="muted small">Runs the Python service on an isolated copy of a synthetic catalog. The cases use fixed inputs and simulated stock. Your shopping cart stays unchanged.</p>
 <div id="runResults" aria-live="polite">${lastRun?scoreCards(lastRun):''}</div>
 ${button('rehearse',icon('reset',16)+' '+(running?'Running…':lastRun?'Run again':'Run cases'),'','alt full')}
 <p class="tiny muted">These are staged results. Timing excludes browser rendering and network calls.</p></section>
 <section class="block"><h3>Cost at 100 million requests</h3>
 <p class="muted small">Illustrative annual costs in INR. The demo makes no paid model calls.</p>
 <label for="fallback" class="between small"><b>Requests sent to a paid model</b><output id="rate">2%</output></label>
 <input type="range" id="fallback" min="0" max="10" step="1" value="2">
 <div id="forecast" aria-live="polite">Calculating…</div>
 <details><summary>View assumptions</summary><p class="small muted">20% of requests become holds, then 25% of holds become paid orders. Each model call costs ₹0.05, with a ₹1.5 lakh annual cap. Each additional order contributes ₹250. Fixed expenses are ₹12 lakh. Reviews cost ₹5 for 0.1% of requests. Compute uses the bundled 10,000-product benchmark and a two-core minimum. These assumptions can be changed in the Python calculator.</p></details>
 </section>
 <section class="block"><h3>Inspect this session</h3><p class="muted small">Follow each decision from request to verification and inventory hold. Report a problem to run a targeted regression check.</p>
 ${evidenceLink()}</section>
 </div>`,'side',labBack);
 $('#fallback').oninput=ev=>{$('#rate').textContent=ev.target.value+'%'};
 $('#fallback').onchange=updateForecast;
 if(running)$('[data-action="rehearse"]').disabled=true;
 if(edgeRunning)$('[data-action="runEdges"]').disabled=true;
 updateForecast();
}
async function updateForecast(){
 const slider=$('#fallback'),val=slider.value,el=$('#forecast');
 try{
  const r=await api('scenarios',{fallback_rate:+val/100});
  if(!el.isConnected||slider.value!==val)return;
  const s=r.capped_fallback;
  const row=(k,v)=>`<div class="between"><span>${k}</span><b>${v}</b></div>`;
  el.innerHTML=row('Without paid calls',inr(r.deterministic.annual_inr))+row('Paid model fees',inr(s.model_inr))+
   row('Projected annual total',inr(s.annual_inr))+row('Cost per hold',inr(s.inr_per_verified_hold))+
   row('Cost per paid order',inr(s.inr_per_paid_order))+
   `<p class="small teal">${s.extra_orders_to_cover_model_only.toLocaleString('en-IN')} extra orders would cover model fees.${r.fallback_calls_skipped_by_cap?' The spending cap limits paid calls to '+s.paid_calls.toLocaleString('en-IN')+'.':''}</p>`;
 }catch(e){el.textContent=e.message}
}
async function runChecks(_,b){
 if(running)return;
 running=true;b.disabled=true;b.textContent='Running…';
 try{lastRun=await api('rehearse',{})}
 catch(e){notify(e.message)}
 finally{
  running=false;
  if(view==='lab'){
   const btn=$('[data-action="rehearse"]');
   btn.disabled=false;btn.textContent=lastRun?'Run again':'Run cases';
   if(lastRun)$('#runResults').innerHTML=scoreCards(lastRun);
  }
 }
}
Object.assign(actions,{lab:judgeLab,rehearse:runChecks,runEdges});
