# Bundled vision components

The example portrait was generated for this demonstration. It depicts a fictional adult. The ruler shown on that sample is an SVG illustration in the user interface.

The unmodified graph weights in `web/assets/vision` come from these MediaPipe model releases.

- [Face Detection, TF.js short v1](https://www.kaggle.com/models/mediapipe/face-detection/tfJs/short/1)
- [Face Landmarks Detection, TF.js face mesh v1](https://www.kaggle.com/models/mediapipe/face-landmarks-detection/tfJs/face-mesh/1)

The compiled browser bundle includes [TensorFlow.js](https://github.com/tensorflow/tfjs) core, converter, CPU and WebAssembly backends 4.22.0, [face detection](https://github.com/tensorflow/tfjs-models/tree/master/face-detection) 1.0.3 and [face landmark detection](https://github.com/tensorflow/tfjs-models/tree/master/face-landmarks-detection) 1.0.6. TensorFlow and MediaPipe authors, Apache 2.0. See [license](MEDIAPIPE_LICENSE.txt) and [additional notices](VISION_NOTICES.txt). The bundler retained embedded notices in mesh.js. A small project shim selects only the TensorFlow.js detection path. The app uses no biometric identification or expression matching.

## Optional developer build

The app runs without npm. If rebuilding the bundled runtime, copy `scripts/tf-fit.js` and `scripts/face-detection-shim.js` into a temporary build directory. From inside that directory run these commands.

```sh
npm init -y
npm install --ignore-scripts --no-audit --no-fund @tensorflow-models/face-landmarks-detection@1.0.6 @tensorflow-models/face-detection@1.0.3 @tensorflow/tfjs@4.22.0 @tensorflow/tfjs-backend-wasm@4.22.0 esbuild@0.25.4
npx esbuild tf-fit.js --bundle --format=iife --global-name=LocalMesh --alias:@tensorflow-models/face-detection=./face-detection-shim.js --minify --legal-comments=eof --outfile=mesh.js
```

Copy mesh.js and the three WebAssembly files from the installed backend's dist directory into web/assets/vision. Keep the graph manifest and weights in each respective subdirectory.
