'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {analyze,calibrate}=require('../web/fit-geometry.js');

// Synthetic projected outlines exercise the geometry only. They do not estimate
// end-to-end landmark accuracy, real-world millimetre error or styling accuracy.
function fixture({w=800,h=960,cheek=400,length=1.23,brow=.92,jaw=.77,
                  roll=0,mirror=false,dx=0,dy=0}={}){
  const points=Array.from({length:478},()=>({x:.5,y:.5,z:0}));
  const angle=roll*Math.PI/180, c=Math.cos(angle), s=Math.sin(angle);
  function place(i,x,fraction,z){
    const y=(fraction-.5)*length*cheek;
    x*=cheek*(mirror?-1:1);
    points[i]={x:.5+(x*c-y*s+dx)/w,y:.5+(x*s+y*c+dy)/h,z:z*cheek/w};
  }
  function pair(i,j,width,fraction,z){
    place(i,-width/2,fraction,z);
    place(j, width/2,fraction,z);
  }
  place(10,0,0,-.04);
  place(152,0,1,-.04);
  place(1,0,.53,-.2);
  pair(33,263,.60,.32,-.04);
  pair(21,251,brow,.16,.07);
  pair(127,356,1,.34,.11);
  pair(234,454,1,.43,.12);
  pair(172,397,jaw,.81,.07);
  return {points,inspect:()=>analyze([points],w,h)};
}
const pt=(x,y=25)=>({x,y});
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-8, a+' ≠ '+b);
function reject(result,pattern){
  assert.equal(result.ok,false);
  assert.match(result.error,pattern);
  assert.deepEqual(Object.keys(result).sort(),['error','ok']);
}

test('single frontal face returns outline and spans in canvas pixels without a physical size',()=>{
  const {points,inspect}=fixture();
  const original=structuredClone(points);
  const got=inspect();
  assert.equal(got.ok,true);
  assert.equal(got.outline.length,36);
  for(const point of got.outline)assert.deepEqual(Object.keys(point),['x','y']);
  assert.deepEqual(Object.keys(got.segments).sort(),['cheek','forehead','height','jaw','temple']);
  for(const [key,want] of Object.entries({temple:400,cheek:400,jaw:308,forehead:368,height:492})){
    const line=got.segments[key];
    close(line.px,want);
    close(Math.hypot(line.b.x-line.a.x,line.b.y-line.a.y),want);
  }
  assert.equal(got.width_mm,undefined);
  assert.equal(got.mm,undefined);
  assert.equal(got.pd_mm,undefined);
  assert.equal(got.mesh,undefined);
  assert.deepEqual(points,original);
});

test('seven synthetic proportion patterns have editable, distinct first and second suggestions',()=>{
  const cases={oval:[1.22,.92,.77],round:[1.08,.91,.77],square:[1.10,.94,.87],
    heart:[1.25,.98,.69],oblong:[1.39,.92,.77],diamond:[1.24,.84,.71],rectangle:[1.35,.94,.87]};
  for(const [shape,[length,brow,jaw]] of Object.entries(cases)){
    const r=fixture({length,brow,jaw}).inspect();
    assert.equal(r.shape,shape);
    assert.ok(r.alternate in cases);
    assert.notEqual(r.shape,r.alternate);
    assert.equal(r.uncertain,false);
    assert.ok(r.reason.length>10);
  }
  const between=fixture({length:1.14,brow:.92,jaw:.775}).inspect();
  assert.equal(between.uncertain,true);
  assert.deepEqual([between.shape,between.alternate].sort(),['oval','round']);
});

test('small rolls, mirroring, aspect ratio and framing preserve shape and ratios',()=>{
  const base=fixture().inspect();
  for(const mirror of [true,false]) for(const roll of [-10,0,10]){
    const x=fixture({cheek:290,mirror,roll,w:1200,h:650,dx:110,dy:20}).inspect();
    assert.equal(x.ok,true);
    assert.equal(x.shape,base.shape);
    for(const key in base.segments) close(x.segments[key].px/290,base.segments[key].px/400);
  }
});

test('zero, multiple, missing or corrupted landmarks never yield a template',()=>{
  const {points}=fixture();
  reject(analyze([],800,960),/No face/);
  reject(analyze([points,points],800,960),/one person/);
  for(const faces of [[null],[[...points.slice(0,355)]],[Array(478)]])
    reject(analyze(faces,800,960),/unclear/);
  for(const value of [0,-2,Infinity,'800',null]) reject(analyze([points],value,960),/unclear/);
  for(const [key,value] of [['x',NaN],['y',Infinity],['z',undefined]]){
    const f=fixture();
    f.points[33][key]=value;
    reject(f.inspect(),/unclear/);
  }
});

test('cropping, tiny faces and extreme poses produce specific retake advice',()=>{
  reject(fixture({dx:199}).inspect(),/edge/);
  reject(fixture({dy:-232}).inspect(),/edge/);
  reject(fixture({cheek:95}).inspect(),/too small/);
  reject(fixture({cheek:190,w:1800,h:1150}).inspect(),/too small/);
  reject(fixture({roll:-19}).inspect(),/eyes level/);
  const turned=fixture();
  turned.points[356].z+=.19;
  reject(turned.inspect(),/straight/);
  const skew=fixture();
  skew.points[1].x+=.13;
  reject(skew.inspect(),/straight/);
  const chin=fixture();
  chin.points[152].z+=.33;
  reject(chin.inspect(),/eye level/);
  const jaw=fixture();
  jaw.points[172].y-=.11;
  reject(jaw.inspect(),/straight/);
});

test('calibration uses the marked reference and temple span, independent of image resolution',()=>{
  const f=fixture();
  f.points[127].x+=.01;
  f.points[356].x-=.01;
  const r=f.inspect(), original=structuredClone(r);
  const size=calibrate(r,pt(40),pt(320),100);
  assert.deepEqual(size,{ok:true,width_mm:137,mm:{temple:137,cheek:143,jaw:110,height:175.5,forehead:131.5}});
  assert.deepEqual(size,calibrate(r,pt(320),pt(40),100));
  assert.deepEqual(r,original);
  const first=calibrate(fixture().inspect(),pt(40),pt(240),69.4);
  const second=calibrate(fixture({w:400,h:480,cheek:200}).inspect(),pt(20),pt(120),69.4);
  assert.deepEqual(first,second);
  assert.equal(first.width_mm,139);
  assert.equal(first.pd_mm,undefined);
});

test('rejects bad scale, missing or off-canvas marks, and a noticeably tilted reference',()=>{
  const r=fixture().inspect();
  reject(calibrate({ok:false},pt(10),pt(210),70),/clear photo/);
  for(const n of [null,'70',NaN,Infinity,-20,0,29.99,201])
    reject(calibrate(r,pt(10),pt(210),n),/actual length/);
  for(const p of [null,pt(-1),pt(NaN),pt(801),pt(200,961)])
    reject(calibrate(r,pt(10),p,70),/both ends/);
  reject(calibrate(r,pt(10),pt(10),70),/too close/);
  reject(calibrate(r,pt(10),pt(68),70),/too close/);
  reject(calibrate(r,pt(10),pt(210,110),70),/horizontal/);
  assert.equal(calibrate(r,pt(10),pt(210,45),70).ok,true);
});

test('unsupported estimates are blocked before rounding to the nearest half millimetre',()=>{
  const result=fixture().inspect();
  const estimate=n=>calibrate(result,pt(0),pt(200),n/2);
  for(const n of [125.99,200.01,75,330]) reject(estimate(n),/outside/);
  for(const n of [126,137.5,200]) assert.equal(estimate(n).width_mm,n);
});
