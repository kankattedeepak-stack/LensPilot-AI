'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {headerOK,visibility,fromFile}=require('../web/fit-photo.js');
const {sensitivity}=require('../web/fit-geometry.js');
const fs=require('node:fs');
const path=require('node:path');
const root=path.resolve(__dirname,'../web/assets');
test('decodes only supported picture signatures, independent of extensions',async()=>{
 assert.equal(headerOK(fs.readFileSync(path.join(root,'fit-sample.png'))),true);
 assert.equal(headerOK(fs.readFileSync(path.join(root,'campaign.webp'))),true);
 assert.equal(headerOK(Buffer.from([255,216,255,1,1,1,1,1,1,1,1,1])),true);
 for(const nope of ['<svg onload="alert(1)">','not an image','']){
  assert.equal(headerOK(Buffer.from(nope)),false);
  await assert.rejects(()=>fromFile(new Blob([nope],{type:'image/jpeg'})),/JPEG/);
 }
 await assert.rejects(()=>fromFile({size:16*1024*1024}),/15 MB/);
});
test('dark, overexposed and flat pictures should request another shot',()=>{
 for(const n of [0,15,100,249,255])assert.ok(visibility(new Uint8Array(64).fill(n)));
 assert.equal(visibility(Uint8Array.from([64,20,30,255,232,199,209,255])),'');
});
test('a slight change in scale can cross the size chart boundary',()=>{
 const example={ok:true,width:1122,height:1402,segments:Object.fromEntries(['temple','jaw','height','cheek','forehead'].map(name=>[name,{px:516.20}]))};
 const a={x:100,y:30},b={x:492.7,y:30};
 const r=sensitivity(example,a,b,100);assert.ok(r.crosses&&r.low<=128.5&&r.high>=135);
 assert.equal(sensitivity(example,a,a,100),null);
});
test('both model manifests resolve to nonempty local weights',()=>{
 for(const id of ['face-detection','face-landmarks-detection']){
  const base=path.join(root,'vision',id), model=JSON.parse(fs.readFileSync(path.join(base,'model.json')));
  assert.equal(model.format,'graph-model');
  for(const group of model.weightsManifest)for(const fname of group.paths){
   assert.match(fname,/^[a-z0-9-]+\.bin$/);
   assert.ok(fs.statSync(path.join(base,fname)).size>100000);
  }
 }
});
