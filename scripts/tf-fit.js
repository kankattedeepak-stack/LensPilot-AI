import * as tf from '@tensorflow/tfjs-core';
import '@tensorflow/tfjs-backend-cpu';
import {setWasmPaths,setThreadsCount} from '@tensorflow/tfjs-backend-wasm';
import {load} from '@tensorflow-models/face-landmarks-detection/dist/tfjs/detector.js';

export async function makeDetector(base){
 let ready=false;
 try{
  setWasmPaths(base);setThreadsCount(1);
  ready=await tf.setBackend('wasm');
 }catch{/* plain JavaScript is also local */}
 if(!ready)await tf.setBackend('cpu');
 await tf.ready();
 const model=await load({runtime:'tfjs',maxFaces:3,refineLandmarks:false,
  detectorModelUrl:base+'face-detection/model.json',landmarkModelUrl:base+'face-landmarks-detection/model.json'});
 return async function detect(width,height,pixels){
  const input=tf.browser.fromPixels({width,height,data:new Uint8Array(pixels)});
  try{
   const faces=await model.estimateFaces(input,{flipHorizontal:false,staticImageMode:true});
   return faces.map(f=>f.keypoints.map(p=>({x:p.x/width,y:p.y/height,z:p.z/width})));
  }finally{
   input.dispose();model.reset();
  }
 };
}
