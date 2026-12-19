'use strict';
// UI for one utterance at a time. Only the existing chat form can submit a transcript.
const voiceUI=(()=>{
 let speakReplies=false,autoSend=false,opened=false,hadChoice=false,latest=null,chatLast=null;
 const intro={kind:'intro',text:'Hi! What kind of glasses are you looking for? Tell me a style, a budget and your delivery city.'};
 const speaker=new EyewearVoice.Speaker(window,(playing,failed)=>{
  refresh();
  if(failed)notify('Audio is unavailable. Your reply is still on screen.');
 },(offer,done)=>offlineVoice(offer,done));
 const listener=new EyewearVoice.Listener(window,(mode,text)=>{
  if(view!=='chat')return;
  const label=$('#voiceStatus');
  if(label){label.dataset.mode=mode;label.textContent=text}
  refresh();
 },(words,uncertain)=>{
  if(view!=='chat'||document.hidden)return;
  const field=$('#chatText');
  const line=normalizeSpoken(words);
  const prior=field.value.trim();
  const combined=[prior,line].filter(Boolean).join(' ');
  if(combined.length>1024){listener.fail('lengthy');return}
  field.value=combined;field.oninput();
  const maySend=autoSend&&EyewearVoice.recommendAuto(line,uncertain,prior)&&!busy;
  const label=$('#voiceStatus');
  label.dataset.mode='review';
  label.textContent=uncertain?'Please check the transcript. I wasn’t sure about every word.':
    'Check the text, especially the budget and date. Edit it or press Send.';
  refresh();
  if(maySend)$('#chatForm').requestSubmit();
  else if(innerWidth>650)field.focus();
 });
 function stop(){
  listener.cancel();speaker.stop();opened=false;
  refresh();
 }
 function clear(){
  stop();latest=null;chatLast=null;
 }
 function refresh(){
  const active=!!listener.active,playing=!!speaker.current;
  const field=$('#chatText'),mic=$('#chatMic'),box=$('#voiceBox');
  if(mic){
   mic.classList.toggle('listening',active);
   mic.setAttribute('aria-expanded',String(opened));
   mic.setAttribute('aria-label',active?'Cancel listening':opened?'Hide voice controls':'Open voice assistant');
   mic.innerHTML=icon(active?'stop':'mic',21);
  }
  if(field){
   field.readOnly=active;$('#chatSend').disabled=busy||active;
   $('#chatForm').classList.toggle('listening',active);
  }
  if(box){
   box.hidden=!opened;
   box.classList.toggle('active',active);
   $('#startVoice').hidden=!!listener.unavailable();
   $('#startVoice').innerHTML=active?icon('stop',14)+' Finish':icon('mic',16)+' Start listening';
   $('#startVoice').disabled=busy||!!listener.active?.stopping;
   $('#cancelVoice').hidden=!active;
   $('#sampleVoice').hidden=active||playing;
   $('#speakReplies').checked=speakReplies;
   $('#voiceAuto').checked=autoSend;
   $('#voiceAuto').disabled=active||!!listener.unavailable();
   $('#speakReplies').disabled=active;
  }
  for(const btn of $$('[data-action="playVoice"]')){
   btn.disabled=active||(!playing&&!latest);
   const label=playing?'Stop audio':btn.dataset.value==='cart'?'Read cart aloud':'Read aloud';
   btn.innerHTML=icon(playing?'stop':'speaker',16)+' '+label;
   btn.setAttribute('aria-label',label);
  }
 }
 function controls(){
  return `<section id="voiceBox" class="voiceBox" aria-label="Voice shopping" hidden>
  <div class="between"><b class="voiceTitle">${icon('wave',20)} Voice shopping</b>
   <button type="button" class="iconbtn" aria-label="Close voice controls" data-action="hideVoice">${icon('close',17)}</button></div>
  <p class="voiceTip">Speak in English. Your browser may send audio to its speech service. Use fictional details and enter prescriptions in the profile.</p>
  <div class="voiceOptions"><label><input id="speakReplies" type="checkbox">Speak replies</label>
   <label><input id="voiceAuto" type="checkbox">Auto-send clear speech</label></div>
  <div class="voiceButtons"><button type="button" id="startVoice" class="primary" data-action="startVoice">Start listening</button>
  <button type="button" id="sampleVoice" class="textlink" data-action="sampleVoice">Hear sample</button>
  <button type="button" id="cancelVoice" class="textlink" data-action="cancelVoice" hidden>Cancel</button></div>
  <p id="voiceStatus" role="status" aria-live="polite"></p></section>`;
 }
 function readButton(scope=''){
  return button('playVoice',icon('speaker',16)+(scope==='cart'?' Read cart aloud':' Read aloud'),scope,'readAloud');
 }
 function mount(){
  $('#speakReplies').onchange=e=>{
   speakReplies=e.target.checked;hadChoice=true;
   if(!speakReplies)speaker.stop();
  };
  $('#voiceAuto').onchange=e=>{autoSend=e.target.checked};
  refresh();
 }
 function expand(){
  opened=true;
  if(!hadChoice){speakReplies=true;hadChoice=true}
  const unsupported=listener.unavailable();
  const label=$('#voiceStatus');
  label.dataset.mode=unsupported?'error':'idle';
  label.textContent=unsupported?EyewearVoice.notices[unsupported]:'Try “Black rectangle frames under two thousand rupees in Pune.”';
  refresh();
  $('#chatText').blur();
  if(unsupported)$('#sampleVoice').focus();else $('#startVoice').focus();
  $('#messages').scrollTop=$('#messages').scrollHeight;
 }
 function toggle(){
  speaker.stop();
  if(view!=='chat'){
   const field=$('#askText');
   if(!draft&&field.value.trim()){draft=field.value;field.value=''}
   openChat();
  }
  if(listener.active){cancel();return}
  if(opened){stop();return}
  expand();
 }
 function cancel(){
  listener.cancel();
  const label=$('#voiceStatus');
  if(label){label.dataset.mode='idle';label.textContent='Listening cancelled. Your draft is unchanged.'}
  refresh();
 }
 function start(){
  if(busy||!opened||view!=='chat')return;
  if(listener.active){listener.finish();return}
  speaker.stop();listener.start();
 }
 function beforeAsk(){
  stop();
  // Suppress stale narration while a new answer is being verified.
  latest=null;refresh();
 }
 function say(offer,automatic=true){
  latest=offer;
  refresh();
  if(automatic&&speakReplies&&!document.hidden&&!listener.active&&panel.open)play(offer);
 }
 function play(offer){
  if(!offer||listener.active)return;
  const staleChoices=offer.kind==='choices'&&(offer.until<=Date.now()||
    offer.options.some(o=>!proposals.has(o.option_id)));
  if(staleChoices||(offer.quote&&(offer.quote.superseded||offer.quote.until<=Date.now()))){
   speaker.play({kind:'expired',text:'This quote needs checking again. Please request a new quote.'});return
  }
  if(offer.kind==='held'&&(!held||held.until<=Date.now())){
   speaker.play({kind:'expired',text:'The hold is no longer active.'});return
  }
  speaker.play(offer);
 }
 function chatReply(text,details){
  if(!details&&text)details={kind:'answer',text};
  if(!details)return;
  if(details.kind==='quote')details={...details,text:EyewearVoice.summary(details.cart)};
  if(details.kind==='intro')details=intro;
  chatLast=details;
  if(view!=='chat'&&panel.open)return;
  latest=details;
  if(view==='chat')say(details,details.kind!=='intro');
 }
 function cart(auto=false){
  if(!held)return;
  say({kind:'held',cart:held.cart,text:EyewearVoice.summary(held.cart,true)},auto);
 }
 function expire(){
  if(speaker.current?.offer.quote?.until<=Date.now()||speaker.current?.offer.until<=Date.now())speaker.stop();
  if(speaker.current?.offer.kind==='held'&&(!held||held.until<=Date.now()))speaker.stop();
 }
 Object.assign(actions,{
  voice:toggle,startVoice:start,cancelVoice:cancel,hideVoice:stop,
  playVoice:()=>speaker.current?speaker.stop():play(latest||intro),
  sampleVoice:()=>play(intro)
 });
 document.addEventListener('visibilitychange',()=>{
  if(document.hidden){stop()}
 });
 window.addEventListener('pagehide',stop);
 return {controls,readButton,mount,refresh,stop,clear,beforeAsk,chatReply,cart,expire,
  fallback:()=>{latest=chatLast||intro},say};
})();
