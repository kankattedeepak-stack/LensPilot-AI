'use strict';
// Only the local, static model and WASM files are fetched. Pixels never enter the API.
const FitPhoto=(()=>{
 let cancel=null;
 const samplePath='/assets/fit-sample.png';
 function forget(){
  if(cancel)cancel();
 }
 function run(width,height,data){
  forget();
  return new Promise((resolve,reject)=>{
   const worker=new Worker('/fit-worker.js');
   const timer=setTimeout(()=>finish(null,'The local scan timed out. Try a smaller portrait or enter a measured width.'),30000);
   function finish(result,error){
    clearTimeout(timer);worker.terminate();cancel=null;
    if(error)reject(Error(error));else resolve(result);
   }
   cancel=()=>finish(null);
   worker.onmessage=e=>finish(e.data);
   worker.onerror=()=>finish(null,'Could not start a local scan. Check the extracted files or use manual entry.');
   worker.postMessage({width,height,pixels:data.buffer},[data.buffer]);
  });
 }
 function raster(source,w,h){
  if(!w||!h||Math.min(w,h)<240)throw Error('Use a larger photo, at least 240 pixels on each side.');
  if(w*h>50000000||Math.max(w,h)>14000)throw Error('This photo is too large. Try a smaller portrait.');
  const canvas=document.createElement('canvas');
  const k=Math.min(1,1440/Math.max(w,h));
  canvas.width=Math.round(w*k);canvas.height=Math.round(h*k);
  const g=canvas.getContext('2d',{alpha:false,willReadFrequently:true});
  g.fillStyle='#fff';g.fillRect(0,0,canvas.width,canvas.height);
  g.drawImage(source,0,0,canvas.width,canvas.height);
  return canvas;
 }
 function headerOK(a){
  if(a.length<12)return false;
  return (a[0]===255&&a[1]===216&&a[2]===255)||
   [137,80,78,71,13,10,26,10].every((b,i)=>a[i]===b)||
   (String.fromCharCode(...a.slice(0,4))==='RIFF'&&String.fromCharCode(...a.slice(8,12))==='WEBP');
 }
 async function fromFile(file){
  if(!file||file.size>15*1024*1024)throw Error('Please choose a portrait smaller than 15 MB.');
  if(!headerOK(new Uint8Array(await file.slice(0,12).arrayBuffer())))
   throw Error('Please use a JPEG, PNG or WebP photo. You can also take a picture here.');
  let bitmap;
  try{bitmap=await createImageBitmap(file,{imageOrientation:'from-image'})}
  catch{throw Error('I couldn’t open that picture. Try another JPEG, PNG or WebP.')}
  try{return raster(bitmap,bitmap.width,bitmap.height)}finally{bitmap.close()}
 }
 async function fromSample(){
  const image=new Image();image.src=samplePath;
  try{await image.decode()}catch{throw Error('The sample photo is missing. Extract the entire ZIP and try again.')}
  return raster(image,image.naturalWidth,image.naturalHeight);
 }
 function fromVideo(video){return raster(video,video.videoWidth,video.videoHeight)}
 function visibility(data){
  let sum=0,sq=0;
  for(let i=0;i<data.length;i+=4){
   const y=.2126*data[i]+.7152*data[i+1]+.0722*data[i+2];
   sum+=y;sq+=y*y;
  }
  const n=data.length/4,avg=sum/n;
  if(avg<18||avg>243||sq/n-avg*avg<80)return 'I can’t see enough detail. Use even light and keep your full face visible.';
  return '';
 }
 async function inspect(canvas,active){
  if(!active())return null;
  const {width,height}=canvas;
  const {data}=canvas.getContext('2d').getImageData(0,0,width,height);
  const problem=visibility(data);
  if(problem)throw Error(problem);
  const result=await run(width,height,data);
  if(!active()||!result)return null;
  if(!result.ok)throw Error(result.error);
  return result;
 }
 return {fromFile,fromSample,fromVideo,inspect,forget,headerOK,visibility};
})();
if(typeof module!=='undefined')module.exports=FitPhoto;
