'use strict';
// One still photo per worker. No GPU, webcam access, persistence or external hosts.
self.onmessage=async ({data:{width,height,pixels}})=>{
 try{
  importScripts('/assets/vision/mesh.js','/fit-geometry.js');
  const detect=await LocalMesh.makeDetector(self.location.origin+'/assets/vision/');
  const faces=await detect(width,height,pixels);
  // Return a 2-D contour and spans only. The mesh dies with this worker.
  self.postMessage(FitGeometry.analyze(faces,width,height));
 }catch(error){
  console.error('Local fit model:',String(error?.message||error).slice(0,200));
  self.postMessage({ok:false,error:'Could not load the local face model. Extract all files, then open the Python server in Chrome or Edge.'});
 }finally{self.close()}
};
