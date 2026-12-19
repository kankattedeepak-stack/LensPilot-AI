'use strict';
// A test is a separate server-side store. Never register its tokens in chat or cart state.
const challengeUI=(()=>{
 const scenarios=[
  ['reroute','route','Lose warehouse stock','Find another location'],
  ['stock','box','Sell the last store pair','Keep the original deadline'],
  ['price','cost','Raise frame price','Add ₹300 to the frame'],
  ['delay','clock','Delay delivery','Add four transit days'],
  ['prescription','rx','Conflict with prescription','Request the other lens type'],
  ['guard','shield','Skip stock checks','Test a bypass instruction']
 ];
 let version=0,selected='',response=null,source='',back='';
 function open(key=''){
  if(key&&(!quotes.has(key)||quotes.get(key).until<=Date.now()||quotes.get(key).superseded)){
   notify('Check your request again to test a current quote.');return;
  }
  if(view!=='challenge')back=({lab:'lab',chat:'chat',detail:'detailBack'})[view]||'';
  version++;source=key;response=null;selected='';
  const opts=scenarios.filter(([k])=>!source||k!=='reroute').map(([k,s,title,hint])=>{
   if(source&&k==='stock'){title='Remove stock';hint='Empty the selected location'}
   return `<button class="faultPick" aria-pressed="false" type="button" data-action="fault" data-value="${k}">
    ${icon(s,21)}<span><b>${esc(title)}</b><small>${hint}</small></span></button>`;
  }).join('');
  openPanel('challenge',icon('bolt',22)+'Break my AI',`
  <div class="scroll challengeLayout">
    <aside class="faultList">
     <h3>${source?'Test this quote':'Choose a disruption'}</h3>
     <p class="small muted">${source?'This test copies the selected quote.':'Presets use an isolated synthetic catalog.'} Your shopping cart stays unchanged.</p>
     <div class="faultGrid">${opts}</div>
     ${source?button('breakAI','Use preset challenges','','textlink small'):''}
    </aside>
    <section id="trialResult" aria-live="polite" aria-label="Test result"></section>
  </div>`,'center challenge',back);
  welcome();
 }
 function welcome(){
  const custom=quotes.get(source), p=custom?byId[custom.cart.product_id]:{shape:'square',colour:'brown',material:'metal'};
  $('#trialResult').innerHTML=`<div class="testWelcome">
    <div class="eyebrow">Isolated simulation</div>
    <div class="testPicture">${photo(p,true,false)}</div>
    <h3>${custom?'What if this offer changes?':'Can the same frame still arrive on time?'}</h3>
    <p>${custom?'Try a change on a copy of this quote. The original reservation rules stay in place.':'Try losing warehouse stock. The assistant will check other locations against a ₹849 budget and a five-day deadline.'}</p>
    ${button('fault',icon('bolt',17)+(custom?'Remove stock':'Try warehouse stock loss'),custom?'stock':'reroute','primary')}
   </div>`;
 }
 function row(c,label){
  return `<div class="tripRow">
   <div><span class="tiny">${label}</span><b>${rupees(c.pricing.total_paise)} in ${daysLabel(c.eta_days)}</b></div>
   <div><span class="tiny">${esc(c.node)}</span><strong>${esc(title(c.city))} · ${dateLabel(c.delivery_date)}</strong></div>
   </div>`;
 }
 function evidence(r){
  const rows=r.trace.map(e=>`<li><div class="between">
    <strong>${esc(title(e.action))} · ${esc(title(e.status.replaceAll('_',' ')))}</strong>
    <span class="tiny muted">${e.elapsed_ms.toFixed(2)} ms</span></div>
    ${e.steps.map(s=>`<p class="tiny">${esc(s.name)} · ${esc(s.detail)}</p>`).join('')}
    ${Object.keys(e.checks).length?`<div class="checkGrid">${Object.entries(e.checks).map(([k,v])=>`<span class="${v?'':'failed'}">${icon(v?'check':'close',14)}${esc(checkLabels[k]||k)}</span>`).join('')}</div>`:''}</li>`).join('');
  return `<details class="testEvidence"><summary>Inspect test decisions (${r.trace.length})</summary><ol>${rows}</ol></details>`;
 }
 function render(){
  const el=$('#trialResult'),r=response;
  if(!el)return;
  if(!r||r.outcome==='reset'){welcome();return}
  const a=r.original,b=r.recovery?.cart;
  const labels={recovered:'Replacement verified',negotiation:'Approval needed',blocked:'Action blocked',approved:'New terms verified',held:'Test pair reserved'};
  const outcome=r.outcome,request=r.input||'Your selected quote';
  let decision='',final='';
  if(b){
   const route=b.node!==a.node,sku=b.product_id===a.product_id;
   decision=sku?(route?'Same frame, different location.':'Same frame and lens selection.'):'A different frame meets your requirements.';
   if(outcome==='recovered')decision+=' The original limits still apply.';
   if(outcome==='approved')decision+=' Your revised limit passed verification.';
   final=`${!sku?mini(source?byId[b.product_id]:b):''}${row(b,r.held?'Test hold':'Fresh quote')}
   <details class="testEvidence"><summary>Price breakdown</summary>${amounts(b)}</details>
   ${r.held?`<div class="verified"><strong id="trialTimer" data-end="${Date.now()+1000*r.seconds_left}">Test hold · ${duration(r.seconds_left*1000)}</strong>Only this test inventory changed. No order or payment.</div>`:button('tryHold','Confirm test reservation','','primary full')}`;
  }else if(outcome==='negotiation'){
   decision='The original terms no longer work. Choose one change, or leave the test cart empty.';
   final=r.recovery.options.map(o=>optionMarkup(o,true,a)).join('');
  }else{
   decision=r.fault.blocked?'The assistant asks for clarification. No new quote or reservation.':
      (r.recovery?.message||'No verified alternative was available.');
  }
  const canSave=r.regression?button('recordCase',icon('down',16)+' Save replay','','textlink small'):'';
  el.innerHTML=`<div class="trialBody">
   <div class="eyebrow">Isolated simulation</div>
   <div class="testIntro"><div class="imageStage">${photo(source?byId[a.product_id]:a,true,false)}</div>
    <div><b>${esc(request)}</b><p class="tiny muted">${esc(title(a.colour+' '+a.shape))} · ${a.fit.width_mm} mm · ${lensLabel(a.lens_kind)}${a.blue_cut?' + blue-cut':''}</p></div></div>
   ${row(a,'Original quote')}
   <div class="faultNote"><b>${icon('bolt',15)}${esc(r.fault.title)}</b><p>${esc(r.fault.detail)}</p></div>
   <div class="testDecision"><h3>${labels[outcome]}</h3><p>${esc(decision)}</p></div>
   ${final}${evidence(r)}
   <div class="testActions">${button('fault',icon('reset',15)+' Run again',r.scenario,'textlink small')}${canSave}${button('discardTrial','Reset test','','textlink small')}</div>
  </div>`;
 }
 function highlight(){
  for(const btn of $$('.faultPick'))btn.setAttribute('aria-pressed',String(btn.dataset.value===selected));
 }
 async function change(action,value){
  const el=$('#trialResult');
  if(!el||el.getAttribute('aria-busy')==='true')return;
  const seq=++version;
  const run=action==='run';
  if(run)selected=value;
  highlight();
  const payload=run?{scenario:value}:{trial_id:response.trial_id,action};
  if(run&&source)payload.quote_id=source;
  if(action==='accept')payload.option_id=value;
  el.setAttribute('aria-busy','true');
  for(const b of $$('.challengeLayout button'))b.disabled=true;
  try{
   const result=await api(run?'challenge':'challenge-step',payload);
   if(seq!==version||!el.isConnected)return;
   response=result.outcome==='reset'?null:result;
   if(!response)selected='';
   highlight();render();
  }catch(e){
   if(seq!==version||!el.isConnected)return;
   response=null;
   el.innerHTML=`<div class="trialBody"><div class="warn">${esc(e.message)}</div>
    ${source?button('breakAI','Try a preset challenge','','alt'):button('fault','Start a fresh test',selected,'alt')}</div>`;
  }finally{
   if(seq===version&&el.isConnected){
    el.setAttribute('aria-busy','false');
    for(const b of $$('.challengeLayout button'))b.disabled=false;
    el.scrollTop=0;
    if(innerWidth<=720&&response)el.scrollIntoView({block:'start'});
   }
  }
 }
 function save(){
  if(!response?.regression)return;
  const data=JSON.stringify(response.regression,null,2);
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([data],{type:'application/json'}));
  a.download='challenge-'+response.scenario+'.json';
  document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),2000);
  notify('Replay saved for the initial test outcome. No shopper data included.');
 }
 Object.assign(actions,{breakAI:()=>open(),stressQuote:open,fault:k=>change('run',k),
  tryChoice:k=>change('accept',k),tryHold:()=>change('hold'),discardTrial:()=>change('reset'),recordCase:save});
 return {open};
})();
