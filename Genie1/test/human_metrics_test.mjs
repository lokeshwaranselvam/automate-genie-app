import {test} from 'node:test';
import assert from 'node:assert/strict';
import {humanMetrics} from '../web/face/human_metrics.mjs';

function fixture(open=true) {
  const points=Array.from({length:468},()=>[50,50,0]);
  points[10]=[50,10,0];points[152]=[50,90,0];points[234]=[10,50,0];points[454]=[90,50,0];
  for(const [indices,x] of [[[33,160,158,133,153,144],25],[[362,385,387,263,373,380],65]]) {
    const h=open?4:.4;
    const positions=[[x-10,40],[x-5,40-h],[x+5,40-h],[x+10,40],[x+5,40+h],[x-5,40+h]];
    indices.forEach((index,i)=>points[index]=positions[i]);
  }
  points[61]=[35,70];points[291]=[65,70];points[1]=[50,55];
  return {width:100,height:100,face:[{mesh:points,rotation:{angle:{yaw:.1,pitch:-.1,roll:0}}}]};
}
test('Human eye geometry distinguishes open and closed eyes without inventing probabilities',()=>{
  const open=humanMetrics(fixture(true),100,100),closed=humanMetrics(fixture(false),100,100);
  assert(open.leftEyeOpen>=.75 && open.rightEyeOpen>=.75);
  assert(closed.leftEyeOpen<=.30 && closed.rightEyeOpen<=.30);
  assert(Math.abs(open.leftEyeAspectRatio-.4)<1e-9);
  assert(Math.abs(closed.leftEyeAspectRatio-.04)<1e-9);
});
test('Detector resizing preserves pixel landmarks, face fraction, and pose units',()=>{
  const face=humanMetrics(fixture(),200,200);
  assert.equal(face.left,20);assert.equal(face.right,180);
  assert.equal(face.faceFraction,.8);assert.equal(face.centerOffset,0);
  assert.deepEqual(face.landmarks,[[50,80],[130,80],[100,110],[70,140],[130,140]]);
  assert(Math.abs(face.yaw-5.72958)<.001);
});
test('Extra faces, missing mesh/pose, failed detector, and nonfinite geometry fail closed',()=>{
  const sample=fixture();
  assert.deepEqual(humanMetrics({...sample,face:[]},100,100),{faceCount:0});
  assert.deepEqual(humanMetrics({...sample,face:[sample.face[0],sample.face[0]]},100,100),{faceCount:2});
  for(const alter of [s=>s.error='failed',s=>s.face[0].mesh=[],s=>delete s.face[0].rotation,
    s=>s.face[0].rotation.angle.yaw=NaN,s=>s.width=0]) {
    const invalid=fixture();alter(invalid);assert.throws(()=>humanMetrics(invalid,100,100));
  }
});
