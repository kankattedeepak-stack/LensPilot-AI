'use strict';
// Preview IDs have no reservation authority. Only a newly verified quote gets a cart button.
const tradeDemo='Brown square metal rimless glasses to Bangalore within 2 days, up to ₹800';
const proposals=new Map();
function daysLabel(n){return n+' day'+(n===1?'':'s')}
function optionLabel(o){
 return o.kind==='budget'?'Allow up to '+rupees(o.after):'Allow '+daysLabel(o.eta_days);
}
function explainChoice(o){
 if(o.kind==='budget')return 'Raise the maximum from '+rupees(o.before)+' to '+rupees(o.after);
 return 'Move the deadline from '+dateLabel(o.before)+' to '+dateLabel(o.after);
}
function promiseComparison(old,next){
 const total=c=>c.pricing?.total_paise??c.total_paise;
 const cost=total(next)-total(old);
 const days=(Date.parse(next.delivery_date)-Date.parse(old.delivery_date))/86400000;
 const money=cost===0?'Same total':rupees(Math.abs(cost))+(cost<0?' less':' more');
 const timing=days===0?'Same date':daysLabel(Math.abs(days))+(days<0?' earlier':' later');
 const column=(c,label)=>`<div><span>${label}</span>
   <b>${rupees(total(c))} all in</b>
   <span>${dateLabel(c.delivery_date)} · ${daysLabel(c.eta_days)}</span>
   <span>${esc(c.node)}</span></div>`;
 return `<section class="promiseCompare" aria-label="Quote changes">
   ${column(old,'Previous quote')}${column(next,'New option')}
   <p>${money} · ${timing}</p></section>`;
}
function optionMarkup(o,test=false,old=null){
 const p=test&&sourceData?.bundled===false?(o.product_id===old?.product_id?old:null):byId[o.product_id];
 return `<div class="tradeOption" ${test?'':'data-option="'+esc(o.option_id)+'"'}>
 ${old?promiseComparison(old,o):`<div class="between"><strong>${rupees(o.total_paise)} <span>in ${daysLabel(o.eta_days)}</span></strong>
 <span class="tradeKind">${o.kind==='budget'?'Budget change':'Later delivery'}</span></div>`}
 <p>${esc(p?title(p.colour+' '+p.shape):o.product_id)} · ${o.width_mm} mm · ${esc(title(o.city))}</p>
 <p>${explainChoice(o)}.</p>
 ${button(test?'tryChoice':'approveOption',optionLabel(o),o.option_id,'alt full')}
 </div>`;
}
function refreshChoices(){
 const now=Date.now();
 for(const el of $$('[data-option]')){
  const active=proposals.get(el.dataset.option);
  const btn=el.querySelector('button');
  if(!active||active.until<=now){
   btn.disabled=true;btn.textContent=active?'Expired · search again':'Previous option';
  }else btn.disabled=busy||!!held;
 }
 const el=$('#trialTimer');
 if(el){
  const left=Number(el.dataset.end)-now;
  el.textContent=left>0?'Test hold · '+duration(left):'Test hold expired';
 }
}
function quoteMessage(q,request,lead='',old=null){
 remember(q,request);lastCart=q.cart;
 const c=q.cart,p=byId[c.product_id];
 const note=lead||(q.intent?.budget_paise!=null?'This pair fits your all-in budget.':'Here’s the closest verified fit I found.');
 message('','quote',`<div class="stack"><b>${esc(note)}</b>${mini(p,`<span class="tiny">${lensLabel(c.lens_kind)}${c.blue_cut?' + blue-cut':''}</span>`)}
   ${old?promiseComparison(old,c):''}${checks(c,q.sample)}${amounts(c)}${actionFor(q)}<div class="evidenceLinks">
   ${button('saveStyle','Remember style',c.product_id,'textlink')}
   ${button('trail','View checks',q.event_id,'textlink')}
   ${button('stressQuote','Test this quote',q.quote_id,'textlink')}</div></div>`,{kind:'quote',cart:c,quote:q});
}
function showProposals(q,request){
 const options=q.options,one=options.length===1;
 for(const o of options)proposals.set(o.option_id,{...o,request,guided:q.guided,until:Date.now()+o.seconds_left*1000});
 const same=!one&&options.every(x=>x.product_id===options[0].product_id);
 const heading=one?'One limit needs your approval':same?'One frame, two ways to get it':'Which limit can change?';
 const words=options.map(o=>rupees(o.total_paise)+' in '+daysLabel(o.eta_days)+'. '+explainChoice(o)+'.').join(' ');
 const prefix=(q.old_cart?'The previous quote changed. ':'No exact match. ')+(one?'You can change one limit.':'Choose one change.');
 message('','quote',`<section class="tradeBlock">
 <h3>${heading}</h3>
 <p class="small">${q.old_cart?'Your cart is still empty.':'No exact match.'} Your fit, prescription and lens choices stay the same.</p>
 ${options.map(o=>optionMarkup(o,false,q.old_cart)).join('')}
 <p class="tiny muted">Choosing an option checks a new quote. Only Add to cart reserves a pair.</p>
 <div class="between">${q.guided?button('assistantReply','Refresh options','Refresh options','textlink'):button('editRequest','Edit request','','textlink')}${button('trail','View checks',q.event_id,'textlink')}</div></section>`,
 {kind:'choices',options,until:Math.min(...options.map(o=>proposals.get(o.option_id).until)),text:prefix+' '+words+' Please select an option on screen.'});
}
async function approveOption(key){
 const plan=proposals.get(key);
 if(busy||!plan||held)return;
 const revision=++chatVersion;
 voiceUI.beforeAsk();busy=true;proposals.clear();
 message(optionLabel(plan),'you');
 try{
  const q=await api('accept',{option_id:key});
  if(revision!==chatVersion)return;
  if(q.status!=='cart')throw Error('This choice needs a new search.');
  if(q.guided){
   Assistant.syncRecovery(q);
   lastText='Refresh options';
   quoteMessage(q,{text:lastText},'Change approved. Check the new total and delivery date before adding.');
   return;
  }
  lastText=q.approved_text;
  message('Updated request · '+lastText,'context');
  quoteMessage(q,{text:lastText,product_id:q.cart.product_id},'Updated terms checked. Review before reserving.');
 }catch(e){
  if(revision===chatVersion)message(e.message,'bot',`<div class="quick">${plan.guided?button('assistantReply','Refresh options','Refresh options',''):button('repeat','Refresh choices','','')}</div>`);
 }finally{if(revision===chatVersion){busy=false;if(view==='chat')renderMessages()}}
}
function showRecovery(key,q,request={}){
 const previous=quotes.get(key);
 const old=q.old_cart||previous?.cart,req=previous?.request||request;
 if(!old)return;
 voiceUI.beforeAsk();chatVersion++;busy=false;lastCart=null;lastText=q.guided?'Refresh options':req.text;
 if(q.guided)Assistant.syncRecovery(q);
 proposals.clear();quotes.forEach(prior=>prior.superseded=true);
 if(view!=='chat')openChat();
 const why='The previous quote changed. Nothing was reserved.';
 message('','context',`<div class="oldDeal"><b>${why}</b></div>`);
 if(q.status==='cart'){
  const c=q.cart;
  const what=c.product_id!==old.product_id?'Another frame meets your original request.':
    c.node!==old.node?'Same frame, new stock location.':'Same frame, updated quote.';
  quoteMessage(q,{...req,product_id:c.product_id},what+' Review the new total and date.',old);
 }else if(q.options?.length)showProposals({...q,old_cart:old},req);
 else message(q.message||q.questions?.join(' ')||'No verified replacement is available.','bot',
   `<div class="quick">${q.guided?button('assistantReply','Refresh options','Refresh options',''):button('editRequest','Edit request','','')}${button('trail','View checks',q.event_id,'')}</div>`,
   {kind:'no_match',reason:q.reason,text:q.message||'Please check your requirements.'});
}
Object.assign(actions,{
 approveOption,
 tradeDemo:()=>ask(tradeDemo,false)
});
