'use strict';
// No document, fetch, checkout tools or credentials here. A final transcript is text, never an action.
const EyewearVoice = (() => {
 const notices={
  'not-allowed':'Microphone access was denied. Allow it in your site settings or type instead.',
  'service-not-allowed':'Speech recognition is blocked here. Try a local browser or type instead.',
  'audio-capture':'No microphone is available. Connect one or type your request.',
  'no-speech':'I didn’t catch that. Try speaking closer to your microphone.',
  'language-not-supported':'Indian English speech recognition is unavailable here. Try typing instead.',
  network:'The speech service is unreachable. Check your connection or type instead.',
  aborted:'Listening stopped. No request was sent.',
  timeout:'Listening timed out. Please try again.',
  unsupported:'This browser cannot take voice input. Use keyboard dictation or type instead.',
  insecure:'Open the store on localhost or HTTPS to use a microphone.',
  lengthy:'That request is too long. Please try a shorter one.',
  other:'Speech recognition stopped. Try again or type your request.'
 };
 class Listener {
  constructor(env,update,complete){
   this.env=env;this.update=update;this.complete=complete;
   this.active=null;this.timer=null;
  }
  unavailable(){
   if(this.env.isSecureContext===false)return 'insecure';
   if(!(this.env.SpeechRecognition||this.env.webkitSpeechRecognition))return 'unsupported';
   return '';
  }
  cancel(){
   const run=this.active;
   this.active=null;
   clearTimeout(this.timer);
   if(run)try{run.input.abort()}catch{}
  }
  fail(reason){
   this.cancel();
   this.update('error',notices[reason]||notices.other);
  }
  start(){
   if(this.active)return;
   const unsupported=this.unavailable();
   if(unsupported){this.fail(unsupported);return}
   try{
    const Recognition=this.env.SpeechRecognition||this.env.webkitSpeechRecognition;
    const input=new Recognition();
    input.lang='en-IN';input.continuous=false;input.interimResults=true;input.maxAlternatives=1;
    const run={input,final:'',interim:false,uncertain:false,stopping:false};
    this.active=run;
    const current=()=>run===this.active;
    input.onstart=()=>{if(current()&&!run.stopping)this.update('listening','Listening…')};
    input.onresult=event=>{
     if(!current())return;
     // Results contain the whole recognition session, including earlier final fragments.
     const parts=Array.from(event.results);
     const words=parts.map(part=>part[0].transcript.trim()).join(' ').trim();
     if(words.length>1024){this.fail('lengthy');return}
     run.interim=parts.some(p=>!p.isFinal);
     run.uncertain=parts.some(p=>!(p[0].confidence>=0.75));
     run.final=run.interim?'':words;
     this.update('transcribing',words||'Listening…');
    };
    input.onerror=event=>{if(current())this.fail(event.error)};
    input.onnomatch=()=>{if(current())this.fail('no-speech')};
    input.onend=()=>{
     if(!current())return;
     clearTimeout(this.timer);this.active=null;
     if(!run.final||run.interim){this.update('error',notices['no-speech']);return}
     this.complete(run.final,run.uncertain);
    };
    this.update('starting','Waiting for microphone access…');
    this.timer=setTimeout(()=>{if(current())this.fail('timeout')},30000);
    input.start();
   }catch(e){this.fail(e.name==='NotAllowedError'?'not-allowed':'other')}
  }
  finish(){
   const run=this.active;
   if(!run||run.stopping)return;
   run.stopping=true;clearTimeout(this.timer);
   this.update('finishing','Finishing…');
   this.timer=setTimeout(()=>{if(run===this.active)this.fail('timeout')},4500);
   try{run.input.stop()}catch{this.fail('other')}
  }
 }
 function money(n){
  if(!Number.isSafeInteger(n)||n<0)throw new Error('Invalid quote amount');
  const whole=Math.trunc(n/100),change=n%100;
  return whole+(whole===1?' rupee':' rupees')+(change?' and '+change+(change===1?' paisa':' paise'):'');
 }
 function pronounce(text){
  return text.replace(/₹([\d,]+)(?:\.(\d{1,2}))?/g,(_,r,p='')=>
   money(Number(r.replaceAll(',',''))*100+Number(p.padEnd(2,'0'))))
   .replace(/(\d)\s*mm\b/gi,'$1 millimetres').replaceAll('blue-cut','blue cut');
 }
 function summary(c,held=false){
  const item=c.colour+' '+c.shape+' '+(c.classification==='sunglasses'?'sunglasses':'glasses');
  const price=money(c.pricing.total_paise);
  const lens=(c.lens_kind==='plano'?'zero power':'single vision')+(c.blue_cut?' and blue cut':'');
  const day=new Date(c.delivery_date+'T12:00:00Z').toLocaleDateString('en-IN',
    {weekday:'long',month:'long',day:'numeric',timeZone:'UTC'});
  return (held?'Your demo cart holds ':'I found ')+item+' with '+lens+'. The total is '+price+
   ', including delivery. Estimated demo delivery to '+c.city+' by '+day+'. '+
   (held?'No order has been placed.':'Review the quote before adding it to your cart.');
 }
 function breakdown(c){
  const p=c.pricing;
  return 'Frame, '+money(p.frame_paise)+'. Lenses, '+money(p.lens_paise)+'. '+
   (c.blue_cut?'Blue cut, '+money(p.blue_cut_paise)+'. ':'')+
   (p.delivery_paise?'Delivery, '+money(p.delivery_paise)+'. ':'Free delivery. ')+
   (p.discount_paise?'Discount, '+money(p.discount_paise)+'. ':'')+
   'The quoted total was '+money(p.total_paise)+'.';
 }
 function recommendAuto(text,uncertain,hasDraft){
  if(hasDraft||uncertain||typeof text!=='string'||!text.trim()||text.length>1024)return false;
  const line=text.normalize('NFKC').toLowerCase().replace(/\s+/g,' ');
  // Keep this conservative superset of cart_command.py verbs in sync. Even
  // high-confidence commands must stay editable until the shopper presses Send.
  const action=/\b(?:add|put|place|reserve|hold|buy|select|choose|pick|take|book|purchase|order|checkout|check out|go with|confirm|pay|charge|cart|basket|bag)\b/;
  const optical=/\b(?:sph|sphere|cyl|cylinder|axis|pd|pd_mm|pupillary|diopt(?:re|er)s?|prescription|astigmatism|power|right eye|left eye|minus|plus|rx|od|os)\b|[+−-]\s*\d/;
  // “2-3 samples” is a count range. Leave every other sign and all action
  // words untouched, including extra clauses after the sample request.
  const reviewText=line.replace(/\b(\d{1,2})\s*-\s*(\d{1,2}) (?=samples?\b|options?\b|examples?\b)/g,'$1 to $2 ');
  return !action.test(line)&&!optical.test(reviewText);
 }
 class Speaker {
  constructor(env,changed,backup){
   this.env=env;this.changed=changed;this.backup=backup;this.current=null;
   try{env.speechSynthesis?.getVoices()}catch{}
  }
  stop(){
   const run=this.current;
   if(!run)return;
   this.current=null;clearTimeout(run.timer);
   try{run.cancel?.()}catch{}
   this.changed(false);
  }
  play(offer){
   this.stop();
   const run={offer};this.current=run;
   this.changed(true);
   const done=err=>{
    if(this.current!==run)return;
    clearTimeout(run.timer);this.current=null;
    this.changed(false,!!err);
   };
   const fallback=()=>{
    if(this.current!==run||run.offline)return;
    run.offline=true;clearTimeout(run.timer);
    try{run.cancel?.()}catch{}
    try{run.cancel=this.backup(offer,done)}catch{done(true)}
   };
   try{
    const synth=this.env.speechSynthesis;
    const voices=(synth?.getVoices()||[]).filter(v=>v.localService&&/^en(?:[-_]|$)/i.test(v.lang));
    const voice=voices.find(v=>/^en[-_]in$/i.test(v.lang))||voices.find(v=>v.default)||voices[0];
    if(!voice||!this.env.SpeechSynthesisUtterance){fallback();return}
    const utterance=new this.env.SpeechSynthesisUtterance(pronounce(offer.text));
    utterance.lang=voice.lang;utterance.voice=voice;utterance.rate=1;
    run.cancel=()=>synth.cancel();
    utterance.onstart=()=>clearTimeout(run.timer);
    utterance.onend=()=>{if(!run.offline)done(false)};
    utterance.onerror=fallback;
    run.timer=setTimeout(fallback,3500);
    synth.speak(utterance);
   }catch{fallback()}
  }
 }
 return {Listener,Speaker,notices,summary,breakdown,pronounce,money,recommendAuto};
})();
if(typeof module!=='undefined')module.exports=EyewearVoice;
