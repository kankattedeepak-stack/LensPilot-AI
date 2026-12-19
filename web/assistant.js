'use strict';
// The browser displays signed selections only after Python has rechecked the SKU.
// Speech and typing use the same form. The browser never computes a match score.
const Assistant=(()=>{
 let active=false, fresh=true, mode='', list='', prefs=[], edits=[], lastAnswer=0, question='';
 const header=()=>`<div class="studioHead">
  <div class="row"><button class="logo" id="panelTitle" data-action="chat" aria-label="Lenskart shopping assistant"><img src="/assets/icon.svg" alt="">lenskart <span>AI</span></button>
  ${button('resetChat','<span aria-hidden="true">＋</span> New chat','','studioNew')}</div>
  <div class="studioNav">${button('browseFrames','Browse frames '+icon('chevron',16),'','studioBrowse')}
   <button class="iconbtn" data-action="profile" title="My fit and prescription" aria-label="My fit and prescription">${icon('user')}</button>
   <button class="iconbtn" data-action="wishlist" title="Saved frames" aria-label="Saved frames">${icon('heart')}</button>
   <button class="iconbtn" data-action="cart" title="Verified cart" aria-label="Open verified cart">${icon('bag')}<b class="counter" id="studioCount" ${held?'':'hidden'}>1</b></button>
  </div></div>`;
 const art=[
  [{classification:'sunglasses',shape:'aviator',colour:'gold',material:'metal'},'Sunglasses','I want sunglasses'],
  [{shape:'rectangle',colour:'black'},'Everyday glasses','I need glasses'],
  [{shape:'round',colour:'blue'},'Blue-cut glasses','Blue-cut eyeglasses']
 ];
 const home=()=>`<div class="studioIntro">
   <div class="sparkBadge" aria-hidden="true">${icon('spark',34)}</div>
   <h1>Let’s find your <em>next pair.</em></h1>
   <p>Tell me what you’re looking for. I’ll check fit, price and delivery.</p>
  </div>`;
 function starters(){
  return `<div id="starters"><div class="studioStarters">${art.map(([frame,name,text])=>
   button('assistantReply',`<span class="imageStage" aria-hidden="true">${photo(frame)}</span><span class="starterLabel">${name}<span aria-hidden="true">↗</span></span>`,text,'starter')).join('')}</div>
   <div id="styleMemory">${styleBar()}</div></div>`;
 }
 function open(){
  active=true;
  voiceUI.stop();
  document.body.append($('#status'));$('#status').hidden=true;
  view='chat';
  panel.className='studio';
  panel.innerHTML=header()+`<div class="studioMain">
    <div class="snapshotStatus" data-snapshot role="status">${snapshotContent()}</div>
    ${home()}
    <div id="studioPrefs" aria-label="Your requirements"></div>
    <div id="messages" role="log" aria-label="Shopping conversation" aria-live="polite"></div>
    <div class="studioDock">${voiceUI.controls()}
     <form class="compose" id="chatForm">
      <textarea rows="1" id="chatText" maxlength="1024" aria-label="Message AI shopping assistant" placeholder="Try “I want sunglasses” or describe your ideal pair…" required></textarea>
      <div class="composerTools">
       ${button('findFit',icon('scan',18)+' Find my fit','','fitTool')}
       <span class="toolSpace"></span>
       <button class="micBtn" type="button" id="chatMic" data-action="voice" aria-controls="voiceBox" title="Speak your message">${icon('mic',20)}</button>
       <button class="send" id="chatSend" aria-label="Send message">${icon('up')}</button>
      </div>
     </form>
     <div id="afterForm">${voiceUI.readButton()}${button('editRequest','Edit last message','','plain')} ${evidenceLink()}${button('lab','Judge lab','','plain')}</div>
    </div>
    ${starters()}
   </div>
   <div class="studioFoot"><span>Demo store · No real orders or payments</span>${button('lab','Judge lab','','plain')}${button('about','How it works','','plain')}</div>`;
  if(!panel.open)panel.showModal();
  const t=$('#chatText');t.value=draft;
  t.oninput=()=>{draft=t.value;t.style.height='auto';t.style.height=Math.min(t.scrollHeight,135)+'px'};
  t.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('#chatForm').requestSubmit()}};
  $('#chatForm').onsubmit=e=>{
   e.preventDefault();
   if(busy||t.readOnly||!t.value.trim())return;
   const value=t.value.trim();
   t.value='';t.oninput();
   send(value);
  };
  voiceUI.fallback();voiceUI.mount();render();t.oninput();
  if(innerWidth>740)t.focus({preventScroll:true});
 }
 function render(){
  const box=$('#messages');
  if(view!=='chat'||!box)return;
  const intro=messages.length===0;
  panel.classList.toggle('welcome',intro);
  $('#studioPrefs').innerHTML=prefs.map((x,i)=>edits[i]?`<button type="button" data-action="assistantReply" title="${esc(edits[i])}" data-value="${esc(edits[i])}">${esc(x)}</button>`:`<span>${esc(x)}</span>`).join('');
  $('#chatText').placeholder=intro?'Try “I want sunglasses” or describe your ideal pair…':(
    {budget:'Type a budget, like 2000',eta:'Try “5 days” or “by Friday”',city:'Type your delivery city',style:'Try “black round” or “any style”',
     results:'Compare frames, choose a number or change a requirement…',fit:'Confirm your fit or enter your width in mm',lens:'Try “zero power”'}[question]||'Message Lenskart AI…');
  box.innerHTML=`<div class="thread">${messages.join('')}${busy?'<div role="status" class="thinking">'+icon('spark',17)+' Checking…</div>':''}</div>`;
  for(const group of box.querySelectorAll('[data-round]')){
   const old=Number(group.dataset.round)!==lastAnswer;
   group.hidden=old;
   for(const b of group.querySelectorAll('button'))b.disabled=busy||old;
  }
  for(const el of box.querySelectorAll('[data-list]')){
   const old=el.dataset.list!==list;
   el.classList.toggle('previous',old);
   for(const b of el.querySelectorAll('[data-action="chooseRank"]')){b.disabled=busy||old;if(old)b.textContent='Previous search'}
  }
  tick();voiceUI.refresh();
  // Keep the first recommendation and explanation visible even for a tall response.
  const last=box.querySelector('.bubble:last-child');
  if(last&&last.offsetHeight>box.clientHeight-24){
   box.scrollTop=last.getBoundingClientRect().top-box.getBoundingClientRect().top+box.scrollTop-14;
  }else box.scrollTop=box.scrollHeight;
 }
 function quick(values,step){
  if(!values?.length&&step!=='fit')return '';
  let html=(values||[]).map(value=>{
   let label=value;
   if(value==='Find my fit')return button('findFit',icon('scan',17)+' Find my fit','','replyPill');
   if(value==='Demo fit')label='Demo fit · 136 mm';
   if(value==='Use saved fit')label='Use saved fit · '+user.width_mm+' mm';
   return button('assistantReply',esc(label),value,'replyPill');
  }).join('');
  if(step==='fit')html+=button('findFit',icon('scan',17)+' Use a photo','','replyPill')+button('profile','Edit profile','','replyPill');
  return `<div class="quick guidedChoices" data-round="${lastAnswer}">${html}</div>`;
 }
 function rankCard(m,i,set,tie){
  const c=m.cart,p=byId[c.product_id],n=i+1;
  const points=m.points;
  const score=`<strong class="percent">${m.score}% match</strong>`;
  const pic=`<div class="imageStage">${photo(p,true,false)}<span class="rankNo">#${n}${tie?' · Joint top':i===0?' · Top pick':''}</span>${saveButton(c.product_id)}</div>`;
  return `<article class="rankCard ${i===0?'winner':''}">
   ${pic}
   <div class="rankCopy"><div class="rankLine"><b>${esc(title(c.brand))}</b>${score}</div>
    <p>${esc(title(c.colour))} · ${esc(title(c.shape))} · ${c.fit.width_mm} mm</p>
    <div class="rankCost"><b>${rupees(c.pricing.total_paise)} total</b><span>By ${dateLabel(c.delivery_date)}</span></div>
    ${i===0?`<p class="winningReason">${esc(m.why)}</p>`:''}
    <details><summary>Score &amp; price details</summary>
     <div class="rankParts">${[['Width',points.fit,50],['Price',points.price,30],['Delivery',points.delivery,20]].map(([k,v,max])=>
       `<div><span>${k}</span><meter min="0" max="${max}" value="${v}"></meter><b>${v}/${max}</b></div>`).join('')}</div>
     <p>${esc(m.why)}</p><p>Bridge ${c.fit.bridge_mm} mm · Lens ${c.fit.lens_mm} mm · Temple ${c.fit.temple_mm} mm</p>
     <p>${esc(p?.name)} · SKU ${esc(c.product_id)} · ${esc(c.node)}</p>${amounts(c)}
    </details>
    <button class="${i===0?'primary':'alt'}" data-action="chooseRank" data-value="${set}:${n}">Choose #${n} ${icon('chevron',15)}</button>
   </div></article>`;
 }
 function recommendations(r){
  const explanation=`<details class="scoring"><summary>How do the percentages work?</summary>
   <p>All these frames passed your requirements. A closer width earns up to 50 points, a lower all-in price up to 30 and earlier delivery up to 20. This shopping score can’t guarantee physical fit.</p>
   <p>Each millimetre of width difference costs 5 points. Price and delivery use the unused share of your budget and days. Open limits use ₹5,000 and 7 days as reference values. Exact-date matches get the full 20 delivery points.</p></details>`;
  return `<div class="reviewHeader">${icon('shield',17)} Fit, lenses, stock, delivery and total checked</div>
   <section class="rankSet" data-list="${r.list_id}" aria-label="Ranked frame recommendations">${r.matches.map((m,i)=>rankCard(m,i,r.list_id,r.matches[1]?.score===r.matches[0].score&&m.score===r.matches[0].score)).join('')}</section>${explanation}`;
 }
 function compareCards(r){
  return `<section class="pairCompare" data-list="${r.list_id}" aria-label="Compare these frames">${r.comparison.map(({rank,cart:c,score})=>{
   const p=byId[c.product_id];
   return `<article>
    <div class="imageStage">${photo(p,true,false)}<span class="rankNo">#${rank}</span></div>
    <div class="pairInfo">
     <b>${esc(title(c.brand))}</b>
     <span>${esc(title(c.colour))} · ${esc(title(c.shape))}</span>
     <span>${esc(title(p?.material))}</span>
     <span>${c.fit.width_mm} mm wide · ${c.fit.bridge_mm} mm bridge</span>
     <strong>${score}% match</strong>
     <div><b>${rupees(c.pricing.total_paise)} total</b><br>By ${dateLabel(c.delivery_date)}</div>
     ${button('chooseRank','Choose #'+rank,r.list_id+':'+rank,'alt')}
    </div></article>`;
  }).join('')}</section>`;
 }
 function markOld(){
  proposals.clear();quotes.forEach(q=>q.superseded=true);
  lastCart=null;
 }
 function syncRecovery(q){
  mode='guided';fresh=false;question=q.step||'results';lastAnswer++;
  list=q.list_id||'';prefs=q.summary_parts||[];edits=q.edits||[];
  markOld();
 }
 function reset(){
  fresh=true;mode='';question='';list='';prefs=[];edits=[];lastAnswer=0;awaitingStyle=false;
  voiceUI.clear();markOld();messages=[];busy=false;chatVersion++;lastText='';draft='';open();
 }
 function browse(){
  active=false;closePanel();window.scrollTo(0,0);
 }
 function profileSaved(){
  prefs=[];edits=[];list='';question='';
  if(messages.length){
   lastAnswer++;
   message('I’ve saved your profile. Continue with your updated fit or start a new search.','bot',
    quick(['Use saved fit','Start over'],''));
  }
  open();
 }
 async function send(raw,restart=false,origin=''){
  const text=raw.trim();
  if(!text||busy)return;
  if(view!=='chat')open();
  if(/^((a )?new chat|start over|reset|restart)$/i.test(text)){reset();return}
  // A pending saved-style prompt may still require the single-pair endpoint.
  const useLegacy=mode==='legacy'&&awaitingStyle&&!restart;
  if(useLegacy){await ask(text);return}
  voiceUI.beforeAsk();
  lastText=text;
  message(text,'you');
  if(/^(?:(?:what(?: is|’s|'s)|find|measure|detect|check|scan) my face (?:shape|type|width)|face scan|i (?:don't|don’t|do not) know my face shape)[?!.]?$/i.test(text)){
   message('I can estimate your face shape from a photo. Use a ruler for a width estimate, then review the measurements before saving.','bot',
    button('findFit',icon('scan',16)+' Find my fit','','alt'));return
  }
  const version=++chatVersion;
  const request={text:normalizeSpoken(text),restart:restart||fresh};
  if(origin){request.list_id=origin;request.restart=false}
  else if(list&&!request.restart&&!/^refresh options$/i.test(text))request.list_id=list;
  mode='guided';busy=true;proposals.clear();render();
  try{
   const r=await api('assistant',request);
   if(version!==chatVersion)return;
   if(r.status==='recovery'&&r.recovery){showRecovery(null,r.recovery,request);return}
   fresh=false;
   if(r.summary_parts){prefs=r.summary_parts;edits=r.edits||[]}
   if(r.rephrase&&ai){
    let wording;
    try{wording=(await api('rephrase',{text:request.text})).suggestion}catch{}
    if(version!==chatVersion)return;
    if(wording){
     r.message='Did you mean “'+wording+'”?';
     r.choices=[wording,...r.choices];
    }
   }
   if(r.step)question=r.step;
   lastAnswer++;
   if(r.status!=='answer'){
    markOld();
    list=r.list_id||'';
   }
   if(r.status==='matches'){
    const spoken=r.message+(r.matches.length>1?' Say compare 1 and 2, or show 1.':' Say show 1 for details.');
    message(r.message,'recommend',recommendations(r)+quick(r.choices,r.step),{kind:'answer',text:spoken});
   }else if(r.status==='held'){
    recordCart(r.held);lastCart=r.cart;
    const c=r.cart;
    message('','quote',`<div class="stack chosen">
     <b>${icon('shield',18)} Reserved in your demo cart</b>
     ${mini(byId[c.product_id])}<div>${esc(r.message)}</div>
     <details class="scoring"><summary>See price breakdown</summary>${amounts(c)}</details>
     ${button('cart','View verified cart','','primary')}
     ${button('trail','View checks',r.event_id,'textlink')}</div>`,
     {kind:'held',cart:c,text:r.message,until:held.until});
   }else if(r.open_cart){
    message(r.message,'bot');
    await showCart();
   }else if(r.comparison?.length===2){
    message(r.message,'recommend',compareCards(r)+quick(r.choices,r.step),{kind:'answer',text:r.message});
   }else if(r.status==='cart'){
    remember(r,request);lastCart=r.cart;
    const c=r.cart;
    message('','quote',`<div class="stack chosen"><b>${esc(r.message)}</b>
     ${mini(byId[c.product_id])}${r.sample?'<p class="small">Sample shopper · 136 mm oval fit · Zero power</p>':''}
     ${checks(c,r.sample)}${amounts(c)}${actionFor(r)}
     <div class="evidenceLinks">${button('assistantReply','Back to results','Refresh options','textlink')}${button('saveStyle','Remember style',c.product_id,'textlink')}${button('trail','View checks',r.event_id,'textlink')}${button('stressQuote','Test this quote',r.quote_id,'textlink')}</div></div>`,{kind:'quote',cart:c,quote:r});
   }else{
    message(r.message||'Tell me a little more about the frames you want.','bot',quick(r.choices,r.step),{kind:r.status==='ask'?'clarify':'answer',text:r.message});
   }
  }catch(e){
   if(e.recovery&&version===chatVersion){showRecovery(null,e.recovery,request);return}
   if(e.status===409&&version===chatVersion)list='';
   if(version===chatVersion)message(e.message,'bot',button('assistantReply','Refresh options','Refresh options','textlink'));
  }finally{
   if(version===chatVersion){
    busy=false;render();
    if(view==='chat'&&innerWidth>700)$('#chatText').focus({preventScroll:true});
   }
  }
 }
 function legacy(){
  mode='legacy';fresh=true;list='';prefs=[];edits=[];question='';lastAnswer++;
 }
 Object.assign(actions,{
  assistantReply:v=>send(v),
  chooseRank:key=>{const [id,n]=key.split(':');if(id===list)send('Show '+n,false,id)},
  browseFrames:browse,
  repeat:()=>mode==='legacy'?ask(lastText,false):send(lastText),
 });
 return {open,render,reset,browse,send,legacy,profileSaved,syncRecovery,active:()=>active};
})();
