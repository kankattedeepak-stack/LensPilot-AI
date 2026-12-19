'use strict';
// Project the local face mesh into the pixels of the original canvas. Depth is
// a pose cue only. No model coordinate or average face size sets a physical scale.
const FitGeometry = (() => {
  const oval = [10,338,297,332,284,251,389,356,454,323,361,288,397,365,379,378,400,377,
                152,148,176,149,150,136,172,58,132,93,234,127,162,21,54,103,67,109];
  const lines = {temple:[127,356], cheek:[234,454], jaw:[172,397],
                 height:[10,152], forehead:[21,251]};
  const fail = error => ({ok:false,error});
  const hasXY = p => Number.isFinite(p?.x) && Number.isFinite(p?.y);
  const span = (a,b) => Math.hypot(b.x-a.x,b.y-a.y);
  const level = (a,b) => Math.abs(b.y-a.y) <= Math.abs(b.x-a.x)*Math.tan(12*Math.PI/180);

  // Illustrative styling templates, not learned labels or clinical categories.
  // Ratios use the mesh forehead boundary rather than an inferred hairline.
  // Each row gives height, forehead and jaw spans divided by cheek span.
  const styles = [
    ['oval',      1.22, .925, .77, 'The face is longer than wide and the jaw tapers gently.'],
    ['round',     1.06, .915, .78, 'The height and cheek width are similar, with a softer taper.'],
    ['square',    1.12, .945, .86, 'A broad jaw accompanies a relatively short face outline.'],
    ['heart',     1.23, .975, .69, 'The upper face is broad and the outline narrows towards the chin.'],
    ['oblong',    1.40, .925, .77, 'The outline is elongated and tapers towards the chin.'],
    ['diamond',   1.26, .845, .70, 'The cheek line stands out between a narrower forehead and jaw.'],
    ['rectangle', 1.36, .945, .86, 'The face is elongated and the jaw stays relatively broad.']
  ];
  function suggest({height,forehead,jaw,cheek}){
    const ranked = styles.map(([shape,h,f,j,reason]) => ({
      shape,reason,
      distance:Math.hypot((height.px/cheek.px-h)/.11,
                          (forehead.px/cheek.px-f)/.062,
                          (jaw.px/cheek.px-j)/.068)
    })).sort((a,b) => a.distance-b.distance);
    const [best,second] = ranked;
    // Flag close calls and outlines unlike any template. Distances are not probabilities.
    return {shape:best.shape, alternate:second.shape, reason:best.reason,
            uncertain:second.distance-best.distance < .38 || best.distance > 1.6};
  }

  function analyze(faces,width,height){
    if(!Array.isArray(faces) || !faces.length)
      return fail('No face found. Try a brighter, front-facing photo without glasses.');
    if(faces.length !== 1) return fail('More than one face found. Choose a photo of one person.');
    const mesh = faces[0];
    const unclear = 'The outline is unclear. Retake the photo with your forehead, cheeks and chin visible.';
    if(!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width<=0 || height<=0 ||
       !Array.isArray(mesh) || mesh.length<468) return fail(unclear);
    // Do not retain the input mesh or read iris locations.
    const points = {};
    for(const i of [...oval,33,263,1]){
      const point = mesh[i];
      if(!hasXY(point) || !Number.isFinite(point.z)) return fail(unclear);
      points[i]={x:point.x*width,y:point.y*height};
    }
    const outline = oval.map(i => points[i]);
    const margin = .01*Math.min(width,height);
    if(Object.values(points).some(({x,y}) => x<margin || x>width-margin || y<margin || y>height-margin))
      return fail('Part of your face is near the edge. Step back to include the full outline.');
    const segments = {};
    for(const [name,[i,j]] of Object.entries(lines)){
      const a=points[i], b=points[j];
      segments[name]={a,b,px:span(a,b)};
    }
    const w=segments.cheek.px, h=segments.height.px;
    if(w<Math.max(130, .18*Math.min(width,height)) || h<140)
      return fail('Your face is too small in this photo. Move closer or use a higher resolution.');
    const left=points[33], right=points[263], eyeSpan=span(left,right);
    if(eyeSpan<.38*w || eyeSpan>.82*w || h<.85*w || h>1.8*w) return fail(unclear);
    if(!level(left,right)) return fail('Keep your eyes level and your head upright, then try again.');
    // Resolve in the eye-line basis so a small roll or mirrored selfie does not
    // look like yaw. Opposite-side depth differences help detect a turned head.
    const ux=(right.x-left.x)/eyeSpan, uy=(right.y-left.y)/eyeSpan;
    const cx=(right.x+left.x)/2, cy=(right.y+left.y)/2;
    const across = p => (p.x-cx)*ux + (p.y-cy)*uy;
    const down = p => ((p.y-cy)*ux - (p.x-cx)*uy)*Math.sign(ux);
    const depthGap = (i,j) => Math.abs(mesh[i].z-mesh[j].z)*width;
    const turned = 'Look straight into the camera and keep both sides of your face visible.';
    if(Math.abs(across(points[1]))>.16*eyeSpan || depthGap(127,356)>.28*w ||
       Math.abs(across(points[10])-across(points[152]))>.17*w) return fail(turned);
    for(const key of ['temple','cheek','jaw','forehead']){
      const {a,b}=segments[key];
      if(Math.abs(across(a)+across(b))>.20*w || Math.abs(down(a)-down(b))>.12*w)
        return fail(turned);
    }
    const browHeight=-down(points[10])/h, noseLevel=down(points[1])/h;
    if(browHeight<.19 || browHeight>.48 || noseLevel<.08 || noseLevel>.34 ||
       depthGap(10,152)>.4*h) return fail('Hold the camera at eye level and keep your chin level.');
    if(segments.temple.px<.78*w || segments.temple.px>1.18*w ||
       segments.jaw.px<.48*w || segments.jaw.px>1.09*w ||
       segments.forehead.px<.60*w || segments.forehead.px>1.18*w ||
       down(segments.forehead.a)>=down(segments.temple.a) ||
       down(segments.jaw.a)<=down(segments.cheek.a)) return fail(unclear);
    return {ok:true, ...suggest(segments), segments, outline, width, height};
  }

  function calibrate(result,a,b,knownMm){
    if(!result?.ok || !Number.isSafeInteger(result.width) || !Number.isSafeInteger(result.height) ||
       !Object.keys(lines).every(k => Number.isFinite(result.segments?.[k]?.px) && result.segments[k].px>0))
      return fail('Start with a clear photo of one face.');
    if(!Number.isFinite(knownMm) || knownMm<30 || knownMm>200)
      return fail('Enter the actual length between your marks, from 30 to 200 mm.');
    if(![a,b].every(p => hasXY(p) && p.x>=0 && p.x<=result.width && p.y>=0 && p.y<=result.height))
      return fail('Mark both ends of the reference on the photo.');
    const pixels=span(a,b);
    if(pixels<60) return fail('The marks are too close. Choose a longer reference or a clearer photo.');
    if(!level(a,b)) return fail('The reference needs to be horizontal. Retake the photo with it level.');
    const scale=knownMm/pixels, raw=result.segments.temple.px*scale;
    // Validate before rounding. Never force an out-of-range estimate into a supported size.
    if(raw<126-1e-9 || raw>200+1e-9)
      return fail('The estimated width is outside 126–200 mm. Check your marks and length or enter a measured width manually.');
    const mm={};
    for(const k of Object.keys(lines)) mm[k]=Math.round(result.segments[k].px*scale*2)/2;
    return {ok:true, width_mm:mm.temple, mm};
  }
  // Change the reference span by 10 source pixels to demonstrate sensitivity.
  // This is a deterministic perturbation, never a statistical error bound.
  function sensitivity(result,a,b,knownMm){
    const check=calibrate(result,a,b,knownMm);
    if(!check.ok)return null;
    const px=span(a,b),factor=result.segments.temple.px*knownMm;
    const low=Math.floor(factor/(px+10)*2)/2, high=Math.ceil(factor/(px-10)*2)/2;
    return {low,high,crosses:low<126||high>200||[130,134,138,142].some(n=>low<n&&high>=n)};
  }
  return Object.freeze({analyze,calibrate,sensitivity});
})();
if(typeof module!=='undefined' && module.exports) module.exports=FitGeometry;
else globalThis.FitGeometry=FitGeometry;
