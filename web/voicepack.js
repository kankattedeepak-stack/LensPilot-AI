'use strict';
// Local English fallback. The browser requests only allowlisted static assets.
// Neither the chat transcript nor profile fields are turned into requests.
const offlineVoice = (() => {
 const root='/assets/voice/';
 let context=null,manifest=null;
 function clipsFor(offer,known){
  const kind=offer?.kind;
  if(kind==='choices'){
   const items=offer.options;
   if(!Array.isArray(items)||items.length<1||items.length>2)return ['no_match'];
   const parts=[];
   for(const o of items){
    if(!['budget','deadline'].includes(o?.kind)||!Number.isSafeInteger(o.total_paise)||
       o.total_paise<0||!Number.isSafeInteger(o.eta_days)||o.eta_days<0||
       typeof o.city!=='string'||!/^[a-z]+$/.test(o.city))return ['no_match'];
    parts.push('change-'+o.kind,'price-'+o.total_paise,'route-'+o.city+'-'+o.eta_days);
   }
   parts.push('change-review');
   return parts.every(k=>known.has(k))?parts:['no_match'];
  }
  if(kind==='no_match'){
   const id='no_match-'+offer.reason;
   return [known.has(id)?id:'no_match'];
  }
  if(kind==='breakdown'){
   const p=offer.cart?.pricing;
   if(!p||!['frame','lens','blue_cut','delivery','discount','total'].every(k=>{
    const n=p[k+'_paise'];return Number.isSafeInteger(n)&&n>=0;
   }))return ['breakdown'];
   const sum=p.frame_paise+p.lens_paise+p.blue_cut_paise+p.delivery_paise-p.discount_paise;
   if(!Number.isSafeInteger(sum)||sum!==p.total_paise)return ['breakdown'];
   const parts=['frame-'+p.frame_paise,'lens-'+p.lens_paise];
   if(p.blue_cut_paise)parts.push('coating-'+p.blue_cut_paise);
   parts.push('delivery-'+p.delivery_paise);
   if(p.discount_paise)parts.push('discount-'+p.discount_paise);
   parts.push('price-'+p.total_paise);
   return parts.every(k=>known.has(k))?parts:['breakdown'];
  }
  if(kind==='held'){
   const {pricing,city,eta_days}=offer.cart||{};
   const parts=['price-'+pricing?.total_paise,'route-'+city+'-'+eta_days];
   if(!Number.isSafeInteger(pricing?.total_paise)||!Number.isSafeInteger(eta_days)
      ||!parts.every(k=>known.has(k)))return ['held'];
   return ['held',...parts];
  }
  if(kind!=='quote'){
   const basic=['intro','empty','released','expired','error','answer','clarify'];
   return [basic.includes(kind)?kind:'unknown'];
  }
  const c=offer.cart;
  const amount=c?.pricing?.total_paise;
  if(!Number.isSafeInteger(amount)||amount<0||!Number.isSafeInteger(c?.eta_days)
     ||![c?.colour,c?.shape,c?.city].every(v=>typeof v==='string'&&/^[a-z ]+$/.test(v))
     ||typeof c?.blue_cut!=='boolean')return ['quote'];
  const style='style-'+(c.colour+'-'+c.shape).replaceAll(' ','-');
  const clips=[style,...(c.blue_cut?['blue-cut']:[]),'price-'+amount,'route-'+c.city+'-'+c.eta_days];
  // A missing clip must never trigger a partial quote or a rounded amount.
  return clips.every(k=>known.has(k))?clips:['quote'];
 }
 async function read(path){
  const r=await fetch(root+path,{credentials:'omit',mode:'same-origin',redirect:'error'});
  if(!r.ok)throw Error('Voice clip unavailable');
  return r;
 }
 function allowed(){
  if(!manifest){
   manifest=read('clips.json').then(r=>r.json()).then(ids=>new Set(ids))
    .catch(error=>{manifest=null;throw error});
  }
  return manifest;
 }
 function play(offer,done){
  let ended=false,playback;
  const sources=[];
  const timer=setTimeout(()=>finish(Error('Audio playback timed out')),6500);
  function finish(error){
   if(ended)return;
   ended=true;clearTimeout(timer);clearTimeout(playback);
   for(const source of sources){
    source.onended=null;
    try{source.stop()}catch{}
    try{source.disconnect()}catch{}
   }
   done(error);
  }
  async function start(){
   const Audio=globalThis.AudioContext||globalThis.webkitAudioContext;
   if(!Audio)throw Error('Web Audio unavailable');
   if(!context||context.state==='closed')context=new Audio();
   const ctx=context;
   // Resume during the original tap before the first asynchronous fetch.
   const ready=ctx.state==='running'?Promise.resolve():ctx.resume();
   const [known]=await Promise.all([allowed(),ready]);
   if(ended)return;
   const ids=clipsFor(offer,known);
   const buffers=await Promise.all(ids.map(async id=>{
    if(!known.has(id)||!/^[a-z0-9_-]+$/.test(id))throw Error('Unknown voice clip');
    const file=await read(id+'.mp3');
    return ctx.decodeAudioData(await file.arrayBuffer());
   }));
   if(ended)return;
   let when=ctx.currentTime+0.02;
   buffers.forEach((buffer,i)=>{
    const src=ctx.createBufferSource();
    sources.push(src);
    src.buffer=buffer;
    src.connect(ctx.destination);
    if(i===buffers.length-1)src.onended=()=>finish();
    src.start(when);
    when+=buffer.duration+0.025;
   });
   // A blocked audio context can stay suspended without an error event.
   clearTimeout(timer);
   playback=setTimeout(()=>finish(Error('Audio playback stalled')),Math.ceil((when-ctx.currentTime+3)*1000));
  }
  start().catch(finish);
  return ()=>finish(Object.assign(Error('Playback cancelled'),{name:'AbortError'}));
 }
 return Object.assign(play,{clipsFor});
})();
if(typeof module!=='undefined')module.exports=offlineVoice;
else globalThis.offlineVoice=offlineVoice;
