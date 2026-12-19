# Photo fit · Profile creation

Start with `python server.py --open` in the extracted folder. The default Python server hosts the application and the bundled model. No extra installation, API key or external vision service is needed to run the feature.

## Quick demonstration

1. Click **Find my fit** on the home page, or open **My fit and prescription → Find my fit from a photo**. In chat, “What is my face shape?” opens a shortcut.
2. Choose **Try the sample portrait**. The same model that reads chosen photos analyzes this fictional portrait. A simulated 100 mm illustration provides a sample scale. Click a measurement to highlight it.
3. Choose **Adjust ruler marks**. Select **Point A** and press **Shift + Right Arrow** once. Observe the sensitivity of width and size to a ten-pixel adjustment. Choose **Reset → Use this scale**. Shape is a suggestion and the second option may be close.
4. Choose **Use shape & width** to bring the figures into the profile. Review the fictional values, tick the confirmation box and choose **Save profile**. This clears old quotes. If a pair is held, remove it before editing.
5. Ask for black rectangle frames under Rs 2,000 with blue-cut lenses to Pune by Friday. Check the candidate or refusal against the confirmed width.
6. Use **Restore demo values → Save profile** before repeating the original wide-face or negotiation examples.

## Your own test photo

Use a well-lit, straight-on image showing the entire face. Select a JPEG, PNG or WebP image up to 15 MB, or choose **Use camera** and grant temporary permission. For the camera, open the server on localhost or 127.0.0.1. The camera stops on capture, cancel or when the tab goes into the background. Camera support depends on the device. The manual fields remain available.

- Without a scale, the five spans are in image pixels. **Use shape only** clears the old demo width. Fill in your independently measured width and confirm before saving.
- For approximate millimetres, put a level ruler parallel to the camera just below the chin at the same depth as the temples. Keep it visible during capture. Do not use a card containing personal details. Select **Measure with a ruler**, mark two ticks, enter the known distance between them (30–200 mm) and choose **Use this scale**. Drag points, or select a point and use arrow keys to move by one image pixel. Hold Shift to move by ten.
- Perspective, head rotation, lenses, lighting, operator error and reference placement affect accuracy. A ten-pixel scale change is a sensitivity experiment, not a statistical confidence interval. Check measurements independently. The demonstration width range is 126–200 mm. Unsupported values prompt a recheck.
- Outputs are approximate styling and sizing suggestions. Never use them to obtain a prescription, PD, clinical fit or a real purchase guarantee. Front-facing photos do not measure temple arm length or nose fit. The app leaves PD and prescription untouched. Use fictional prescription data in this demo.

## Implementation and privacy

The browser decodes an image to a working canvas with a maximum long side of 1,440 pixels. A dedicated worker runs a local face detector and face mesh on a CPU backend. It checks for one face, scale, framing and pose. The shape code compares three span ratios with seven illustrative templates. It returns a second possibility and flags close matches. This is a hand-written styling heuristic. It has no validated population accuracy.

The reference scale uses measured span in pixels × known reference length in mm ÷ marked reference span in pixels. Width uses two temple landmarks. Derived spans include forehead, cheek, jaw and outline height. The UI rounds to 0.5 mm for the form. That step size does not establish precision.

The page does not send or persist the selected photo, mesh or ruler points. The worker terminates after analysis and the scanner releases its canvas on exit. Saving sends the reviewed profile, source flag and confirmation to the local server. The server retains the current fit source in the demo session and strips extra metadata before quoting. The server cannot independently validate the submitted photo or the scale. The separate voice-input service may depend on browser speech recognition.

Run `python verify_release.py` to repeat the local tests. With Node.js 20+ installed the suite includes geometry, calibration and image-input tests. Real photo accuracy and device cameras require separate validation. See [vision component notes](VISION_COMPONENTS.md) for provenance.
