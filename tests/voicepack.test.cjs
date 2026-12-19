'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const dir=path.resolve(__dirname,'../web/assets/voice');
const clips=JSON.parse(fs.readFileSync(path.join(dir,'clips.json')));
const known=new Set(clips);
const pack=require('../web/voicepack.js');
// Fictional quote used by the browser-only tests.
const cart={
 colour:'black',shape:'rectangle',classification:'eyeframe',lens_kind:'single_vision',
 blue_cut:true,city:'pune',eta_days:5,delivery_date:'2026-12-24',
 pricing:{frame_paise:50000,lens_paise:30000,blue_cut_paise:40000,
          delivery_paise:0,discount_paise:0,total_paise:120000}
};
const quote={kind:'quote',cart};

test('published manifest points to packaged nonempty MP3s',()=>{
 assert.equal(known.size,clips.length);
 for(const key of known){
  assert.match(key,/^[a-z0-9_-]+$/);
  const bytes=fs.readFileSync(path.join(dir,key+'.mp3'));
  assert.ok(bytes.length>600);
  assert.ok(bytes.toString('ascii',0,3)==='ID3'||bytes[0]===0xff);
 }
});
test('spoken price and ETA use the exact quote and omit profile information',()=>{
 assert.deepEqual(pack.clipsFor(quote,known),['style-black-rectangle','blue-cut','price-120000','route-pune-5']);
 const other={...cart,shape:'aviator',colour:'gunmetal',city:'bengaluru',eta_days:2,
              blue_cut:false,pricing:{total_paise:84900}};
 assert.deepEqual(pack.clipsFor({kind:'quote',cart:other},known),
                  ['style-gunmetal-aviator','price-84900','route-bengaluru-2']);
 for(const mutation of [{pricing:{total_paise:119999}},{pricing:{total_paise:120000.1}},
                           {pricing:{total_paise:'120000'}},{city:'../other'},{eta_days:0},{shape:null}]){
  assert.deepEqual(pack.clipsFor({kind:'quote',cart:{...cart,...mutation}},known),['quote']);
 }
 assert.deepEqual(pack.clipsFor({kind:'no_match',reason:'budget'},known),['no_match-budget']);
 assert.deepEqual(pack.clipsFor({kind:'expired',cart},known),['expired']);
 assert.deepEqual(pack.clipsFor({kind:'held',cart},known),['held','price-120000','route-pune-5']);
 assert.deepEqual(pack.clipsFor({kind:'route-pune-5'},known),['unknown']);
});
test('negotiation reads all exact choices or skips the whole comparison',()=>{
 const budget={kind:'budget',total_paise:84900,city:'bengaluru',eta_days:2};
 const wait={...budget,kind:'deadline',total_paise:80000,eta_days:5};
 const read=options=>pack.clipsFor({kind:'choices',options},known);
 assert.deepEqual(read([budget,wait]),['change-budget','price-84900','route-bengaluru-2',
   'change-deadline','price-80000','route-bengaluru-5','change-review']);
 assert.deepEqual(read([wait]),['change-deadline','price-80000','route-bengaluru-5','change-review']);
 for(const change of [{total_paise:84901},{total_paise:'84900'},{eta_days:9},{city:'../other'},{kind:'unknown'}]){
  assert.deepEqual(read([budget,{...wait,...change}]),['no_match']);
 }
});
test('playback schedules in order and ends once, including after cancellation',async t=>{
 const old=global.fetch;
 t.after(()=>{global.fetch=old;delete global.AudioContext});
 const src=[],requests=[];
 global.fetch=async (url,options)=>{
  requests.push(url);
  assert.equal(options.credentials,'omit');
  assert.match(url,/^\/assets\/voice\/[a-z0-9_-]+\.(json|mp3)$/);
  return {ok:true,json:async()=>clips,arrayBuffer:async()=>new ArrayBuffer(2)};
 };
 global.AudioContext=class{
  constructor(){this.currentTime=2;this.destination={};this.state='suspended'}
  async resume(){this.state='running'}
  async decodeAudioData(){return {duration:1.5}}
  createBufferSource(){
   const source={start(when){this.when=when},connect(){},stop(){this.stopped=true},disconnect(){}};
   src.push(source);
   return source;
  }
 };
 const calls=[];
 const stop=pack(quote,e=>calls.push(e));
 await new Promise(setImmediate);
 assert.equal(src.length,4);
 assert.ok(src[3].when>src[2].when+1.5);
 assert.equal(requests.length,5);
 src[3].onended();stop();
 assert.deepEqual(calls,[undefined]);
 const cancel=pack(quote,e=>calls.push(e.name));
 cancel();cancel();
 await new Promise(setImmediate);
 assert.deepEqual(calls,[undefined,'AbortError']);
 assert.equal(src.length,4);
 const stopIntro=pack({kind:'intro'},e=>calls.push(e.name));
 await new Promise(setImmediate);
 assert.equal(src.length,5);
 stopIntro();
 assert.equal(src[4].stopped,true);
 assert.deepEqual(calls,[undefined,'AbortError','AbortError']);
 global.fetch=async()=>({ok:false});
 const err=await new Promise(resolve=>pack(quote,resolve));
 assert.match(err.message,/unavailable/);
});

test('breakdown uses source line items, discounts and total without rounding',()=>{
 const items=pricing=>pack.clipsFor({kind:'breakdown',cart:{pricing}},known);
 assert.deepEqual(items(cart.pricing),['frame-50000','lens-30000','coating-40000','delivery-0','price-120000']);
 assert.deepEqual(items({...cart.pricing,discount_paise:5000,total_paise:115000}),
                  ['frame-50000','lens-30000','coating-40000','delivery-0','discount-5000','price-115000']);
 assert.deepEqual(items({...cart.pricing,blue_cut_paise:0,delivery_paise:4900,total_paise:84900}),
                  ['frame-50000','lens-30000','delivery-4900','price-84900']);
 assert.deepEqual(items({...cart.pricing,discount_paise:1,total_paise:119999}),['breakdown']);
 assert.deepEqual(items({...cart.pricing,total_paise:0}),['breakdown']);
});
