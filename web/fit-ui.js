'use strict';
// The scanner is a second dialog. Closing it leaves the original form and its draft intact.
const FitUI=(()=>{
 const modal=$('#fitDialog'), find=sel=>modal.querySelector(sel);
 const getForm=()=>$('#profileForm');
 const labels={temple:'Face width',cheek:'Cheek width',forehead:'Forehead',jaw:'Jaw width',height:'Face height'};
 const names=Object.keys(labels);
 const range=(n,max)=>Math.min(Math.max(n,0),max);
 const band=mm=>mm<130?'Extra narrow':mm<134?'Narrow':mm<138?'Medium':mm<142?'Wide':'Extra wide';
 const btn=(id,content,cls='alt')=>'<button type="button" class="'+cls+'" data-fit="'+id+'">'+content+'</button>';
 let phase='',job=0,stream=null,canvas=null,result=null,scaled=null,sample=false,marks=[],known='',active=-1,drag=-1;
 let line='temple',selected='',sampleOnly=false;
 function review(form,source,confirmed=false){
  const box=form.querySelector('#photoReview'),approval=form.querySelector('#confirmPhoto');
  form.dataset.fitSource=source||'';
  box.hidden=!source;approval.required=!!source;approval.checked=!!source&&confirmed;
  if(!source)return;
  const w=form.elements.width_mm.value;
  const note=source==='photo_scale'?'Photo estimate. Check the width against a separate measurement before saving.':
   !w?'Photo shape only. Enter your measured face width in millimetres.':'Suggested shape with a manually entered width.';
  form.querySelector('#sourceNote').textContent=note+' Your prescription and PD stay separate.';
 }
 function bind(form,source){
  review(form,source,!!source);
  form.elements.width_mm.addEventListener('input',()=>{
   if(form.dataset.fitSource)review(form,'photo_shape');
  });
  form.elements.face_shape.addEventListener('change',()=>{
   if(form.dataset.fitSource)review(form,form.dataset.fitSource);
  });
 }
 function stopCamera(){
  if(stream)stream.getTracks().forEach(t=>t.stop());
  stream=null;
  const video=find('video');
  if(video){video.pause();video.srcObject=null}
 }
 function clearImage(){
  stopCamera();job++;FitPhoto.forget();pending=null;
  if(canvas)canvas.width=canvas.height=0;
  canvas=null;result=null;scaled=null;sample=false;sampleOnly=false;marks=[];known='';active=drag=-1;selected='';line='temple';
 }
 function leave(){
  if(!modal.open)return;
  clearImage();phase='';modal.close();modal.replaceChildren();
 }
 function open(){
  if(!getForm()||modal.open)return;
  voiceUI.stop();
  modal.innerHTML=`<div class="panelTop"><div class="row">
   <button type="button" data-fit="exit" class="iconbtn" aria-label="Back to profile">${icon('back')}</button>
   <h2 id="fitTitle">${icon('scan',24)} Photo fit</h2></div>
   <button type="button" class="iconbtn" aria-label="Close photo fit" data-fit="exit">${icon('close')}</button></div>
   <input hidden type="file" accept="image/jpeg,image/png,image/webp" id="fitFile">
   <div class="fitLayout scroll"><div class="fitVisual"></div>
    <section class="fitSteps" aria-live="polite"></section>
   </div>`;
  find('#fitFile').onchange=e=>{
   const file=e.target.files[0];e.target.value='';
   if(file)analyze(()=>FitPhoto.fromFile(file));
  };
  home();modal.showModal();
 }
 function screen(mode,visual,steps){
  phase=mode;
  const left=find('.fitVisual'), right=find('.fitSteps');
  left.innerHTML=visual;right.innerHTML=steps;
  find('.fitLayout').scrollTop=0;
  const heading=right.querySelector('h3');
  if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true})}
 }
 function home(error=''){
  clearImage();
  screen('home',`<div class="fitWelcome">
    <img src="/assets/fit-sample.png" alt="Example of a front-facing portrait with a level head">
    <div class="faceGuide" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
    <span class="onPic">Sample portrait</span></div>`,
   `<div class="fitKicker">Private · On this device</div>
    <h3>Find your face shape</h3>
    <p>Take a photo or choose one to see your face outline and proportions.</p>
    ${error?'<div class="warn" role="alert">'+esc(error)+'</div>':''}
    <ul class="fitTips"><li>Face the camera at eye level in even light.</li>
    <li>Remove glasses and keep hair off your face.</li>
    <li>For millimetres, include a horizontal ruler just below the chin, as far from the camera as your temples. Keep it parallel to the camera.</li></ul>
    <div class="fitBtns">${btn('upload',icon('upload',19)+'Choose photo','primary')}${btn('camera',icon('camera',19)+'Use camera')}</div>
    ${btn('sample','Try the sample portrait','textlink sampleLink')}
    <p class="fitHint">${icon('shield',16)}<span>Photos stay in this tab and are discarded on exit. Only the fit you approve goes into your demo profile. Use your own photo or the sample.</span></p>
    ${btn('exit','Enter fit manually','textlink fitManual')}`);
 }
 async function camera(){
  clearImage();
  const id=job;
  if(!navigator.mediaDevices?.getUserMedia){
   home('Camera access is unavailable. Use a photo, or open the app on localhost in your browser.');return;
  }
  screen('camera',`<div class="fitLive"><video muted autoplay playsinline aria-label="Camera preview"></video></div>`,
   `<div class="fitKicker">Camera preview</div><h3>Look straight ahead</h3>
    <p>Keep your head level and your whole face in view. Include a ruler below your chin at the same distance from the camera as your face if you want a width estimate.</p>
    <p class="fitHint" id="camNote">Waiting for camera access…</p>
    ${btn('snap',icon('camera',20)+'Take photo','primary full')}${btn('home','Cancel','textlink')}`);
  const capture=find('[data-fit="snap"]');capture.disabled=true;
  try{
   const video=find('video');
   const next=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:'user',width:{ideal:1280},height:{ideal:960}}});
   if(id!==job){next.getTracks().forEach(t=>t.stop());return}
   stream=next;video.srcObject=stream;
   await video.play();
   if(id!==job)return;
   capture.disabled=false;find('#camNote').textContent='When you take a photo, the camera will switch off.';
   stream.getVideoTracks()[0].addEventListener('ended',()=>{
    if(id===job&&phase==='camera')home('Camera disconnected. Try another photo or reopen the camera.');
   },{once:true});
  }catch{if(id===job)home('Camera access failed. Allow camera access for this page, or choose a photo instead.')}
 }
 async function analyze(read,isSample=false){
  clearImage();sample=isSample;
  const id=job,current=()=>id===job&&modal.open;
  screen('analyze','<div id="pictureArea"></div>',
   `<div class="fitKicker">On-device scan</div><h3>Checking your photo…</h3>
    <p>Looking for one face and measuring its proportions. The first scan loads the local model.</p>
    <progress aria-label="Analyzing photo"></progress>${btn('home','Cancel','textlink')}`);
  try{
   const image=await read();
   if(!current()){image.width=image.height=0;return}
   canvas=image;attach();
   const measurement=await FitPhoto.inspect(canvas,current);
   if(!current())return;
   result=measurement;selected=result.shape;
   if(sample){
    // A fixed illustrated scale for this synthetic image only. It is never used for a user photo.
    const {a,b}=demoRuler();
    marks=[a,b];known='100';const check=FitGeometry.calibrate(result,a,b,100);
    if(check.ok){scaled=check;sampleOnly=true}
   }
   report();
  }catch(err){if(current())home(err.message||'This image could not be measured. Try a clearer front-facing photo.')}
 }
 function capture(){
  let image;
  try{image=FitPhoto.fromVideo(find('video'))}
  catch{home('The camera was not ready. Please take another picture.');return}
  analyze(()=>image);
 }
 function demoRuler(){
  const w=canvas.width,h=canvas.height;
  return {a:{x:.325*w,y:.826*h},b:{x:.675*w,y:.826*h}};
 }
 function attach(){
  const frame=find('#pictureArea');
  const ratio=canvas.width/canvas.height;
  frame.style.setProperty('--fit-aspect',String(ratio));
  canvas.setAttribute('aria-label',sample?'Fictional sample portrait':'Your selected portrait');
  canvas.setAttribute('role','img');
  frame.prepend(canvas);
 }
 function draw(){
  const w=canvas.width,h=canvas.height;
  const thickness=Math.min(w,h)/220;
  const xy=p=>p.x+','+p.y;
  const dot=(p,size,cl)=>`<circle cx="${p.x}" cy="${p.y}" r="${size}" class="${cl}"/>`;
  const seg=(a,b,cl)=>`<line class="${cl}" x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}"/>`;
  let svg='';
  if(sample){
   const {a,b}=demoRuler(),u=(b.x-a.x)/100,y=a.y;
   svg+=`<g fill="#fffdf3"><rect rx="${u*1.5}" x="${a.x-u*4}" y="${y-5*u}" width="${108*u}" height="${20*u}"/></g>`;
   for(let i=0;i<=100;i+=2)svg+=seg({x:a.x+u*i,y:y-5*u},{x:a.x+i*u,y:y+(i%10===0?6:0)*u},'tickmark');
   svg+=`<text x="${w/2}" y="${y+13*u}" fill="#131947" font-weight="bold" font-size="${u*7}" text-anchor="middle">100 mm · demo</text>`;
  }
  if(phase==='report'){
   const pts=result.outline.map(xy).join(' '),s=result.segments[line];
   svg+=`<polygon class="contour" points="${pts}"/>`+seg(s.a,s.b,'baseline')+seg(s.a,s.b,'measure');
   for(const p of [s.a,s.b])svg+=dot(p,thickness*2.45,'measureDot');
  }else if(phase==='ruler'){
   if(marks.length===2)svg+=seg(marks[0],marks[1],'baseline')+seg(marks[0],marks[1],'measure');
   marks.forEach((p,i)=>{
    svg+=dot(p,thickness*(active===i?4.6:3.7),'markRing')+dot(p,thickness*1.4,'measureDot');
    svg+=`<text class="letter" x="${p.x}" y="${p.y+(p.y>thickness*16?-7:12)*thickness}" font-size="${7*thickness}" text-anchor="middle">${i?'B':'A'}</text>`;
   });
  }
  const overlay=find('.fitLines');overlay.setAttribute('viewBox','0 0 '+w+' '+h);
  overlay.style.setProperty('--stroke',thickness);overlay.innerHTML=svg;
 }
 function imageStage(){
  return `<div id="pictureArea"><svg class="fitLines" aria-hidden="true"></svg></div>
    <div class="fitCaption">${sample?'Sample · Simulated ruler':'Photo stays on this device'}${btn('home','Change photo','textlink')}</div>`;
 }
 function report(){
  const {shape,alternate,uncertain,reason,segments}=result;
  const entries=names.map(k=>{
   const label=labels[k];
   const value=scaled?scaled.mm[k]+' mm':Math.round(segments[k].px)+' px';
   return btn('line-'+k,`<span>${label}</span><b>${value}</b>`,'fitMetric');
  }).join('');
  const size=scaled?`<p class="fitSize">${icon('ruler',19)} ${band(scaled.width_mm)} · ${scaled.width_mm} mm estimated</p>`:'';
  const test=scaled&&FitGeometry.sensitivity(result,marks[0],marks[1],Number(known));
  const caution=test?.crosses?
   `<p class="fitCaution">Changing the reference by 10 image pixels gives ${test.low}–${test.high} mm, crossing a size boundary. ${sample?'This shows why scale matters.':'Check the width independently.'}</p>`:'';
  const source=scaled?
    (sampleOnly?'The sample uses an illustrated 100 mm ruler. These dimensions are fictional.':'Estimated from the marked reference. Check against a separate measurement before using.') :
    'Pixels describe proportions. For millimetres, mark a ruler in this photo or enter your measured width in the profile.';
  screen('report',imageStage(),
  `<div class="fitKicker">${sample?'Fictional sample':'Photo analysis'} · Shape suggestion</div>
   <h3 id="fitShapeTitle">${title(selected)} face</h3>
   <p>${title(shape)} is the closest match. ${esc(reason)} ${uncertain?'The outline is also close to '+title(alternate).toLowerCase()+'. Review both.':''}</p>
   <div class="shapePick" aria-label="Select your preferred shape">
    ${[shape,alternate].map(k=>btn('shape-'+k,title(k),'fitPick')).join('')}
    <small>Editable in profile</small></div>
   ${size}
   <div class="fitMetrics" aria-label="Select a measurement to highlight it on the portrait">${entries}</div>
   <p class="small muted">${source}</p>${caution}
   ${btn('ruler',icon('ruler',18)+(scaled?'Adjust ruler marks':'Measure with a ruler'),'alt full')}
   ${btn('apply',scaled?'Use shape & width':'Use shape only','primary full')}
   ${scaled&&!sample?btn('onlyShape','Use shape only','textlink'):''}
   <p class="fitPrivacy">Review before saving. PD and lens power are never estimated.</p>`);
  attach();highlight();
 }
 function highlight(){
  find('#fitShapeTitle').textContent=title(selected)+' face';
  for(const b of modal.querySelectorAll('.fitMetric,.fitPick'))
   b.setAttribute('aria-pressed',String(['line-'+line,'shape-'+selected].includes(b.dataset.fit)));
  draw();
 }
 function ruler(){
  const visual=imageStage();
  screen('ruler',visual,
   `<div class="fitKicker">Set photo scale</div><h3>Mark two ruler ticks</h3>
   <p>${sample?'The sample has an illustrated 100 mm scale. Adjust the two marks or reset them to the ends of the scale.':'Tap two widely spaced marks on a level ruler in your photo. It must be at the same distance from the camera as your temples.'}</p>
   <label class="field">Distance between marks (mm)
    <input type="number" inputmode="decimal" id="fitLength" min="30" max="200" step="any" value="${esc(known)}" placeholder="e.g. 100" ${sample?'readonly':''}></label>
   <div class="fitBtns pointTools">${btn('mark0','Point A','fitPick')}${btn('mark1','Point B','fitPick')}${btn('resetMarks',sample?'Reset':'Clear','textlink')}</div>
   <p class="small muted">Tap to place points. Drag to refine or use arrow keys on the selected point. Hold Shift for larger moves.</p>
   <div id="scaleFeedback" role="status"></div>
   ${btn('measure','Use this scale','primary full')}${btn('cancelMarks','Back to results','textlink')}
   <p class="fitPrivacy">No ruler in the photo? Choose “Use shape only” in the results and enter a measured width manually.</p>`);
  attach();
  const frame=find('#pictureArea');frame.classList.add('markMode');
  frame.addEventListener('pointerdown',startPoint);
  frame.addEventListener('pointermove',movePoint);
  frame.addEventListener('pointerup',endPoint);
  frame.addEventListener('pointercancel',endPoint);
  find('#fitLength').oninput=e=>{known=e.target.value;previewScale()};
  active=marks.length<2?marks.length:0;
  previewScale();
 }
 function previewScale(){
  const msg=find('#scaleFeedback'), check=FitGeometry.calibrate(result,marks[0],marks[1],Number(known));
  const apply=find('[data-fit="measure"]');apply.disabled=!check.ok;
  msg.className=check.ok?'fitSize':'small muted';
  msg.textContent=check.ok?'Estimated face width · '+check.width_mm+' mm':
   marks.length<2?'Tap the photo to place point '+(marks.length?'B.':'A.'):check.error;
  for(const i of [0,1]){
   const point=find('[data-fit="mark'+i+'"]');
   point.setAttribute('aria-pressed',String(i===active));
   point.disabled=i>marks.length;
  }
  draw();return check;
 }
 function mapped(e){
  const rect=find('#pictureArea').getBoundingClientRect();
  return {x:range((e.clientX-rect.left)*canvas.width/rect.width,canvas.width),
          y:range((e.clientY-rect.top)*canvas.height/rect.height,canvas.height)};
 }
 function startPoint(e){
  if(!e.isPrimary||e.button!==0)return;
  const frame=e.currentTarget,p=mapped(e),r=19*canvas.width/frame.getBoundingClientRect().width;
  const closest=marks.findIndex(t=>Math.hypot(t.x-p.x,t.y-p.y)<r);
  if(closest>=0)active=closest;
  drag=e.pointerId;
  frame.setPointerCapture(drag);
  marks[active]=p;previewScale();
 }
 function movePoint(e){
  if(e.pointerId!==drag)return;
  marks[active]=mapped(e);previewScale();
 }
 function endPoint(e){
  if(e.pointerId!==drag)return;
  drag=-1;if(marks.length===1)active=1;
  previewScale();
 }
 function apply(){
  const form=getForm();if(!form)return leave();
  form.elements.face_shape.value=selected;
  form.elements.width_mm.value=scaled?scaled.width_mm:'';
  review(form,scaled?'photo_scale':'photo_shape');
  form.querySelector('#profileError').hidden=true;
  leave();
  const target=form.elements.width_mm;
  target.focus();target.scrollIntoView({block:'center'});
 }
 let pending=null;
 modal.addEventListener('click',e=>{
  const b=e.target.closest('[data-fit]');if(!b||b.disabled)return;
  const id=b.dataset.fit;
  if(id==='home')home();
  else if(id==='exit')leave();
  else if(id==='camera')camera();
  else if(id==='upload')find('#fitFile').click();
  else if(id==='snap')capture();
  else if(id==='sample')analyze(FitPhoto.fromSample,true);
  else if(id==='apply')apply();
  else if(id==='onlyShape'){scaled=null;apply()}
  else if(id.startsWith('line-')){line=id.slice(5);highlight()}
  else if(id.startsWith('shape-')){selected=id.slice(6);highlight()}
  else if(id==='ruler'){pending={marks:marks.map(p=>({...p})),known};ruler()}
  else if(id==='cancelMarks'){marks=pending.marks;known=pending.known;pending=null;report()}
  else if(id==='measure'){
   const check=previewScale();if(!check.ok)return;
   scaled=check;line='temple';sampleOnly=sample;pending=null;report();
  }else if(id==='mark0'||id==='mark1'){active=Number(id.at(-1));previewScale()}
  else if(id==='resetMarks'){
   marks=sample?Object.values(demoRuler()):[];active=0;previewScale();
  }
 });
 modal.addEventListener('keydown',e=>{
  if(phase!=='ruler'||!/^mark[01]$/.test(e.target.dataset.fit))return;
  const move={ArrowUp:[0,-1],ArrowDown:[0,1],ArrowLeft:[-1,0],ArrowRight:[1,0]}[e.key];
  if(!move)return;
  e.preventDefault();
  active=Number(e.target.dataset.fit.at(-1));
  const p=marks[active]||{x:canvas.width*(active ? .7 : .3),y:canvas.height*.8};
  const step=e.shiftKey?10:1;
  marks[active]={x:range(p.x+move[0]*step,canvas.width),y:range(p.y+move[1]*step,canvas.height)};
  previewScale();
 });
 modal.addEventListener('cancel',e=>{e.preventDefault();leave()});
 
 document.addEventListener('visibilitychange',()=>{
  if(document.hidden&&phase==='camera')home('Camera paused while the tab was hidden. Reopen it to continue.');
 });
 window.addEventListener('pagehide',leave);
 return {bind,open,reset:form=>review(form,null)};
})();
