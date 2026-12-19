'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {Listener,Speaker,summary,breakdown,pronounce,money,recommendAuto}=require('../web/voice.js');
const {normalizeSpoken}=require('../web/spoken.js');
// Fictional quote used by the browser-only tests.
const cart={
 colour:'black',shape:'rectangle',classification:'eyeframe',lens_kind:'single_vision',
 blue_cut:true,city:'pune',eta_days:5,delivery_date:'2026-12-24',
 pricing:{frame_paise:50000,lens_paise:30000,blue_cut_paise:40000,
          delivery_paise:0,discount_paise:0,total_paise:120000}
};

class Input {
 start(){this.onstart()}
 abort(){this.aborted=true;this.onend()}
 stop(){this.onend()}
 feed(words,final=true,confidence=.95){
  this.onresult({results:[Object.assign([{transcript:words,confidence}],{isFinal:final})]});
 }
}
function setup(env={webkitSpeechRecognition:Input}){
 const drafts=[],states=[];
 const rec=new Listener(env,(...e)=>states.push(e),(text,low)=>drafts.push([normalizeSpoken(text),low]));
 rec.start();
 return {drafts,states,rec,input:rec.active?.input};
}
test('recognition uses Indian English and returns a single final transcript for review',()=>{
 const {rec,input,drafts}=setup();
 assert.equal(input.lang,'en-IN');assert.equal(input.continuous,false);
 input.feed('black glasses',false);
 assert.deepEqual(drafts,[]);
 input.feed('black glasses under two thousand rupees');
 assert.deepEqual(drafts,[]);
 input.onend();input.onend();input.feed('replay');
 assert.deepEqual(drafts,[['black glasses under ₹2000',false]]);assert.equal(rec.active,null);
});
test('late events and cancelled recordings cannot submit drafts',()=>{
 const {rec,input,drafts}=setup({SpeechRecognition:Input});
 input.feed('under 1000');rec.cancel();rec.start();input.onend();input.feed('replacement');
 assert.ok(input.aborted);assert.deepEqual(drafts,[]);
 rec.active.input.feed('up to 849',true,.25);rec.finish();
 assert.deepEqual(drafts,[['up to ₹849',true]]);
});
test('incomplete words, unsupported environments, denials and network errors fail without text',()=>{
 for(const reason of ['no-speech','not-allowed','service-not-allowed','network','audio-capture','aborted']){
  const {rec,input,states,drafts}=setup();
  input.feed('black frames');input.onerror({error:reason});
  assert.equal(rec.active,null);assert.equal(states.at(-1)[0],'error');assert.deepEqual(drafts,[]);
 }
 const {input,states,drafts}=setup();input.feed('under',false);input.onend();
 assert.deepEqual(drafts,[]);assert.equal(states.at(-1)[0],'error');
 for(const env of [{},{isSecureContext:false,SpeechRecognition:Input},{SpeechRecognition:class extends Input{start(){throw Error('busy')}}}]){
  const {rec,states}=setup(env);assert.equal(rec.active,null);assert.equal(states.at(-1)[0],'error');
 }
});
test('mixed or lengthy utterances cannot slip through as completed prompts',()=>{
 const {input,states,drafts}=setup();
 const segment=(transcript,isFinal)=>Object.assign([{transcript,confidence:1}],{isFinal});
 input.onresult({results:[segment('blue cut',true),segment('under',false)]});
 input.onend();assert.equal(states.at(-1)[0],'error');assert.equal(drafts.length,0);
 const long=setup();long.input.feed('x'.repeat(1025));long.input.onend();assert.equal(long.drafts.length,0);
});
test('optional auto send excludes optical terms, uncertain speech and existing drafts',()=>{
 for(const request of ['OD SPH -1.0','PD 63','axis 120','single vision prescription','left eye','minus two','power +1']){
  assert.equal(recommendAuto(request,false,''),false);
 }
 assert.equal(recommendAuto('Black frames',true,''),false);
 assert.equal(recommendAuto('Black frames',false,'old draft'),false);
 assert.equal(recommendAuto('Black frames',false,''),true);
});
test('cart commands stay in the editable draft even at maximum speech confidence',()=>{
 for(const words of [
  'add #1 to cart','buy the cheapest one','select #2 with blue-cut lenses',
  'Can you please put the second one in my bag?','place it in the basket',
  'hold the first one','reserve option number two','choose the first with blue cut',
  'pick number three without blue-cut','please add it','HI, BUY THE CHEAPEST ONE',
  'hello, could you ＡＤＤ the first one','please,ſelect #1 with blue cut',
  'I’ll take the second one','go with the first','book it','purchase that one',
  'pay now','check out','confirm order','charge my card',
  'show me 2-3 samples and add the cheapest one'
 ]){
  const {input,drafts}=setup();
  input.feed(words,true,1);
  input.onend();
  assert.equal(drafts.length,1);
  const [line,uncertain]=drafts[0];
  assert.equal(uncertain,false);
  assert.equal(recommendAuto(line,uncertain,''),false,words);
 }
});
test('automatic voice search and comparison are still available for clear speech',()=>{
 for(const text of ['hi, can you help me find sunglasses?', 'show me 2-3 samples', 'show me two or three samples',
  'compare #1 and #2', 'why the first one?', 'make it under twelve hundred rupees',
  'anything lighter?', 'What is the difference between polarized and UV400?']){
  assert.equal(recommendAuto(normalizeSpoken(text),false,''),true,text);
 }
 for(const text of [undefined,null,'','   ','x'.repeat(1025),'ＰＤ 63',
  'show me 2-3 samples with -2.5','show me 2-3 samples with my prescription']){
  assert.equal(recommendAuto(text,false,''),false);
 }
});
test('spoken pricing matches the exact quote without copying eye data or pretending to hold it',()=>{
 const result=summary(cart);
 assert.match(result,/1200 rupees/);assert.match(result,/blue cut/);assert.match(result,/pune/i);
 assert.match(result,/December/);assert.doesNotMatch(result,/SPH|CYL|PD|63|139|reserved|held/);
 assert.match(summary(cart,true),/demo cart holds/);
 assert.equal(money(84905),'849 rupees and 5 paise');assert.throws(()=>money(1.01));
 assert.equal(pronounce('₹1,199.99, 139 mm.'),'1199 rupees and 99 paise, 139 millimetres.');
 assert.match(breakdown(cart),/500 rupees.*300 rupees.*400 rupees.*1200 rupees/);
});
test('local voices take priority, and no raw answer goes to a remote synthesizer',()=>{
 let active,messages=[],fallback=0;
 const env={SpeechSynthesisUtterance:class{constructor(text){this.text=text}},
  speechSynthesis:{getVoices:()=>[{lang:'en-IN',localService:false},{lang:'en-US',localService:true},{lang:'en-IN',localService:true}],
  speak(u){active=u;u.onstart()},cancel(){active?.onend()}}};
 const player=new Speaker(env,value=>messages.push(value),(o,done)=>{fallback++;done()});
 player.play({kind:'answer',text:'₹800'});assert.equal(active.text,'800 rupees');
 assert.equal(active.lang,'en-IN');assert.equal(active.voice.localService,true);
 player.stop();assert.deepEqual(messages,[true,false]);
 player.play({kind:'intro',text:'hello'});active.onerror();assert.equal(fallback,1);
 env.speechSynthesis.getVoices=()=>[{lang:'en-IN',localService:false}];
 player.play({kind:'intro',text:'new'});assert.equal(fallback,2);assert.equal(active.text,'hello');
});
test('stopping a previous reply leaves the next playback intact',()=>{
 const results=[],callbacks=[];
 const player=new Speaker({},p=>results.push(p),(x,done)=>{callbacks.push(done);return ()=>done(Error('abort'))});
 player.play({kind:'answer'});player.play({kind:'intro'});callbacks[0]();
 assert.equal(player.current.offer.kind,'intro');callbacks[1]();
 assert.deepEqual(results,[true,false,true,false]);
});
