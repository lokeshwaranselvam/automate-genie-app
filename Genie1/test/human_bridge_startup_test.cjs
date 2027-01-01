const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

function setup() {
  const listeners={},timers=new Map(),events=[],frames=[];
  let sequence=0;
  const self={dispatchEvent(event){events.push(event.detail);}};
  const document={hidden:false,
    currentScript:{src:'https://erp.example.test/genie/face/human_bridge.js?model=faceres&eyes=refined'},
    body:{append(frame){frames.push(frame);queueMicrotask(()=>emit(frame,{ready:true}));}},
    createElement(type){
      if(type==='iframe') return {style:{},setAttribute(){},remove(){this.removed=true;},contentWindow:{postMessage(message){this.message=message;}}};
      return {width:0,height:0,getContext(){return {drawImage(){},getImageData(){return {data:new Uint8Array(64).fill(100)};}};}};
    },
  };
  function emit(frame,data) {listeners.message({source:frame.contentWindow,origin:'https://erp.example.test',data});}
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/face/human_bridge.js'),'utf8'),{
    self,document,URL,Map,WeakMap,Error,performance:{now:()=>100},
    CustomEvent:class{constructor(type,options){this.type=type;this.detail=options.detail;}},
    addEventListener(type,callback){listeners[type]=callback;},
    setTimeout(callback,ms){const id=++sequence;timers.set(id,{callback,ms});return id;},
    clearTimeout(id){timers.delete(id);},
    createImageBitmap:async()=>({close(){}}),
  });
  const video={videoWidth:640,videoHeight:480,readyState:2,pause(){},
    srcObject:{getVideoTracks:()=>[{readyState:'live'}],getTracks:()=>[{stop(){}}]}};
  async function flush(){for(let i=0;i<8;i++)await Promise.resolve();}
  async function respond(operation,value){
    await flush();const frame=frames.at(-1),message=frame.contentWindow.message;
    assert.equal(message.operation,operation);emit(frame,{id:message.id,value});await flush();
  }
  return {api:self.genieFace,video,timers,events,frames,flush,respond};
}

test('initial real face gets startup time; normal tracking retains 10 second bound',async()=>{
  const s=setup();const first=s.api.sample(s.video);await s.flush();
  assert.ok([...s.timers.values()].some(t=>t.ms===60000));
  await s.respond('live',{faceCount:1,landmarksReady:true});await first;
  const next=s.api.sample(s.video);await s.flush();
  assert.ok([...s.timers.values()].some(t=>t.ms===10000));
  await s.respond('live',{faceCount:1,landmarksReady:true});await next;
  assert.equal(s.events.filter(e=>e.stage==='live frame received').length,2);
  s.api.release();assert.equal(s.timers.size,0);
});

test('no-face warmup does not falsely mark face mesh as primed',async()=>{
  const s=setup();const first=s.api.sample(s.video);
  await s.respond('live',{faceCount:0});await first;
  const next=s.api.sample(s.video);await s.flush();
  assert.ok([...s.timers.values()].some(t=>t.ms===60000));
  await s.respond('live',{faceCount:1,landmarksReady:false});await next;
  const third=s.api.sample(s.video);await s.flush();
  assert.ok([...s.timers.values()].some(t=>t.ms===60000));
  await s.respond('live',{faceCount:1,landmarksReady:true});await third;s.api.release();
});

test('timeout preserves its cause, releases the frame and allows a fresh attempt',async()=>{
  const s=setup();const pending=s.api.sample(s.video);await s.flush();
  [...s.timers.values()].find(t=>t.ms===60000).callback();
  await assert.rejects(pending,/Initial live camera frame timed out after 60 seconds/);
  assert.equal(s.frames[0].removed,true);
  const retry=s.api.sample(s.video);await s.respond('live',{faceCount:1,landmarksReady:true});await retry;
  assert.equal(s.frames.length,2);s.api.release();
});

test('explicit cancellation still rejects pending camera work immediately',async()=>{
  const s=setup();const pending=s.api.sample(s.video);await s.flush();s.api.stop(s.video);
  await assert.rejects(pending,/Camera stream stopped/);
  assert.equal(s.frames[0].removed,true);
  assert.equal(s.timers.size,0);
});
