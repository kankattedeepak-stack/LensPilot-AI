// The browser build ships only the TensorFlow.js path. The unused WebGL
// implementation and third-party script loader are deliberately omitted.
import {load} from './node_modules/@tensorflow-models/face-detection/dist/tfjs/detector.js';
export const SupportedModels={MediaPipeFaceDetector:'MediaPipeFaceDetector'};
export function createDetector(name,config){
 if(name!==SupportedModels.MediaPipeFaceDetector || config.runtime!=='tfjs')throw new Error('Unknown detector');
 return load(config);
}
