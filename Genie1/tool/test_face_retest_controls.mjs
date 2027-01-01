import http from 'node:http';
import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn,spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const root=path.resolve(import.meta.dirname,'..');
const testDir=path.join(root,'build/face_browser_test');
await fs.mkdir(testDir,{recursive:true});
const manifest=JSON.parse(await fs.readFile(path.join(root,'tool/face_retest_fixtures.json'),'utf8'));
const fixtureDir=path.join(root,'build/face_retest');await fs.mkdir(fixtureDir,{recursive:true});
for(const fixture of manifest.assets) {
 const file=path.join(fixtureDir,fixture.name);
 let bytes;try{bytes=await fs.readFile(file);}catch{}
 if(!bytes || createHash('sha256').update(bytes).digest('hex')!==fixture.sha256) {
  const response=await fetch(fixture.url);assert(response.ok);bytes=Buffer.from(await response.arrayBuffer());
  assert.equal(createHash('sha256').update(bytes).digest('hex'),fixture.sha256);await fs.writeFile(file,bytes);
 }
}
// Validate the exact runtime/model bytes before numerical comparisons.
const faceAssets=JSON.parse(await fs.readFile(path.join(root,'tool/face_assets.json'),'utf8'));
for(const entry of faceAssets.filter(e=>e.directory==='human'||e.path?.startsWith('human/'))) {
 for(const [name,expected] of Object.entries(entry.checksums)) {
  const file=path.join(root,'web/face/vendor',entry.directory||'',name);
  assert.equal(createHash('sha256').update(await fs.readFile(file)).digest('hex'),expected,'Pinned asset mismatch: '+name);
 }
}
const dart=process.env.DART_EXECUTABLE || (process.platform==='win32'?'C:/flutter/bin/cache/dart-sdk/bin/dart.exe':'dart');
const compiled=spawnSync(dart,['compile','js','-DPWA_HUMAN_TEST=true','tool/browser_face_retest_probe.dart','-o','build/face_browser_test/retest_probe.dart.js'],{cwd:root,encoding:'utf8',windowsHide:true});
if(compiled.status!==0)throw Error(compiled.stderr||compiled.stdout);

const server=http.createServer(async(req,res)=>{
 try {
  const url=new URL(req.url,'http://localhost');
  if(url.pathname==='/genie/probe') {
   res.setHeader('Content-Type','text/html');res.end('<base href="/genie/"><video id="camera" muted autoplay playsinline></video><script src="face/human_bridge.js"></script><script src="test/retest_probe.dart.js"></script>'); return;
  }
  const name=decodeURIComponent(url.pathname);
  if(name.startsWith('/genie/assets/assets/face_recognition/')) { res.end(await fs.readFile(path.join(root,'assets/face_recognition',path.basename(name))));return; }
  const base=name.startsWith('/genie/test/')?path.join(root,'build/face_browser_test'):name.startsWith('/genie/face/')?path.join(root,'web'):path.join(root,'build/web');
  const file=path.resolve(base,name.replace(/^\/genie\/(?:test\/)?/,''));
  if(!file.startsWith(base+path.sep)) throw Error('Invalid path');
  const mime={'.html':'text/html','.json':'application/json','.js':'text/javascript','.mjs':'text/javascript','.wasm':'application/wasm','.jpg':'image/jpeg'};
  res.setHeader('Content-Type',mime[path.extname(file)]||'application/octet-stream'); res.end(await fs.readFile(file));
 } catch(error) {res.statusCode=404;res.end('Missing test asset');}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const port=server.address().port;
const profile=path.join(root,'build/face-retest-profile-'+Date.now());
const fakeVideo=path.join(testDir,'blank-camera.y4m');
const frame=Buffer.concat([Buffer.from('FRAME\n'),Buffer.alloc(640*480,127),Buffer.alloc(640*480/2,128)]);
await fs.writeFile(fakeVideo,Buffer.concat([Buffer.from('YUV4MPEG2 W640 H480 F20:1 Ip A1:1 C420\n'),...Array(40).fill(frame)]));
const browser=spawn(process.env.CHROME_EXECUTABLE||'C:/Program Files/Google/Chrome/Application/chrome.exe',[
 '--disable-background-timer-throttling','--disable-renderer-backgrounding','--disable-backgrounding-occluded-windows','--autoplay-policy=no-user-gesture-required',
 '--headless=new','--no-first-run','--no-default-browser-check','--remote-debugging-port=0',
 '--use-fake-device-for-media-stream','--use-file-for-fake-video-capture='+fakeVideo,'--use-fake-ui-for-media-stream','--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});
let ws;
try {
 let debugPort;
 for(let i=0;i<100;i++) {try {debugPort=Number((await fs.readFile(path.join(profile,'DevToolsActivePort'),'utf8')).split('\n')[0]);break;}catch{}await new Promise(r=>setTimeout(r,100));}
 const pages=await(await fetch(`http://localhost:${debugPort}/json/list`)).json();
 ws=new WebSocket(pages.find(p=>p.type==='page').webSocketDebuggerUrl);
 await new Promise((r,j)=>{ws.onopen=r;ws.onerror=j;});
 let id=0;const pending=new Map();const requested=[];
 ws.onmessage=({data})=>{const m=JSON.parse(data);if(m.method==='Network.requestWillBeSent') requested.push(m.params.request.url);if(m.method==='Runtime.consoleAPICalled' && m.params.type==='error') console.log('Browser:',m.params.args.map(a=>a.value).join(' '));if(m.id){const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(Error(JSON.stringify(m.error))):p.resolve(m.result);}};
 function cdp(method,params={}) {return new Promise((resolve,reject)=>{const key=++id;pending.set(key,{resolve,reject});ws.send(JSON.stringify({id:key,method,params}));});}
 await cdp('Network.enable');await cdp('Runtime.enable');
 await cdp('Page.navigate',{url:`http://localhost:${port}/genie/probe`});
 async function evaluate(expression){const r=await cdp('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;}
 for(let i=0;i<100;i++){if(await evaluate('!!self.genieFace'))break;await new Promise(r=>setTimeout(r,100));}
 console.log('Loading pinned Human + MobileFaceNet for expanded public-fixture tests...');
 assert.equal(await evaluate('genieFace.warmup()'),true);
 await evaluate('self.retestPixels={};self.retestVectors={};');
 const prepared=[],rejected=[];
 for(const fixture of manifest.assets) {
  const bytes=await fs.readFile(path.join(fixtureDir,fixture.name));
  const result=await evaluate(`(async()=>{
   try {const value=JSON.parse(await prepareRetestFace('${bytes.toString('base64')}'));
    retestPixels[${JSON.stringify(fixture.name)}]=value.tensor;delete value.tensor;
    return {ok:true,...value};
   } catch(error){return {ok:false,error:error.message};}
  })()`);
  if(result.ok) prepared.push({name:fixture.name,...result});else rejected.push({name:fixture.name,...result});
  console.log('Aligned',fixture.name,result.ok?'OK':result.error);
 }
 if(prepared.length<2)throw Error('Not enough single-face fixtures were detected.');
 const summarize=(vectors,threshold=.65)=>{
  const pairs=manifest.pairs.filter(p=>vectors[p.first]&&vectors[p.second]).map(p=>({
   ...p,score:vectors[p.first].reduce((sum,v,i)=>sum+v*vectors[p.second][i],0),
  }));
  const same=pairs.filter(p=>p.samePerson),different=pairs.filter(p=>!p.samePerson);
  const range=rows=>({min:Math.min(...rows.map(p=>p.score)),max:Math.max(...rows.map(p=>p.score)),
   mean:rows.reduce((sum,p)=>sum+p.score,0)/rows.length});
  return {evaluatedPairs:pairs.length,samePersonPairs:same.length,differentPersonPairs:different.length,
   samePerson:range(same),differentPerson:range(different),
   trueMatchesAtThreshold:same.filter(p=>p.score>=threshold).length,falseMatchesAtThreshold:different.filter(p=>p.score>=threshold).length,
   falseRejectsAtThreshold:same.filter(p=>p.score<threshold).length,
   thresholds:[.5,.65,.8,.9,.95,.99,.999,.9999].map(threshold=>({threshold,
    falseMatches:different.filter(p=>p.score>=threshold).length,falseRejects:same.filter(p=>p.score<threshold).length})),
   pairs};
 };
 const pixels=await evaluate('retestPixels');
 await fs.writeFile(path.join(fixtureDir,'aligned-public-pixels.json'),JSON.stringify(pixels));
 const require=createRequire(import.meta.url);
 const ort=require(path.join(root,'build/face_native_probe/node_modules/onnxruntime-node'));
 const session=await ort.InferenceSession.create(path.join(root,'assets/face_recognition/sface_2021dec.onnx'),{executionProviders:['cpu']});
 const nativeVectors={};
 try {
  for(const {name} of prepared){
   const result=await session.run({data:new ort.Tensor('float32',Float32Array.from(pixels[name]),[1,3,112,112])});
   const values=Array.from(result.fc1.data),norm=Math.hypot(...values);
   assert.equal(values.length,128);assert(Number.isFinite(norm)&&norm>1e-12);
   nativeVectors[name]=values.map(v=>v/norm);
  }
 } finally {await session.release();}
 const sface={model:'opencv-sface-2021dec-int8bq-v1',backend:'onnxruntime-node CPU',runtimeVersion:require(path.join(root,'build/face_native_probe/node_modules/onnxruntime-node/package.json')).version,threshold:.5,...summarize(nativeVectors,.5)};
 console.log('SFace positive control:',JSON.stringify({same:sface.samePerson,different:sface.differentPerson,falseMatches:sface.falseMatchesAtThreshold,falseRejects:sface.falseRejectsAtThreshold}));
 // Independent Human pipeline control: no Dart five-point alignment, no
 // application embedding bridge; use the library's built-in normalized crop.
 await evaluate(`(async()=>{
  const {Human}=await import('./face/vendor/human/dist/human.esm.js');
  self.originalHuman=new Human({backend:'webgl',async:false,debug:false,warmup:'none',
   cacheModels:false,cacheSensitivity:0,modelBasePath:new URL('face/vendor/human/models/',location.href).href,
   filter:{enabled:false,return:false,width:640},gesture:{enabled:false},body:{enabled:false},hand:{enabled:false},
   object:{enabled:false},segmentation:{enabled:false},
   face:{enabled:true,detector:{maxDetected:2,rotation:true,return:false,minConfidence:.6,skipFrames:0,skipTime:0},
    mesh:{enabled:true,keepInvalid:true},iris:{enabled:false},attention:{enabled:false},description:{enabled:false},
    emotion:{enabled:false},antispoof:{enabled:false},liveness:{enabled:false},
    mobilefacenet:{enabled:true,modelPath:'mobilefacenet.json',skipFrames:0,skipTime:0}}});
  await originalHuman.init();await originalHuman.load();
 })()`);
 const directVectors={},directRejected=[];
 for(const fixture of manifest.assets){
  const bytes=await fs.readFile(path.join(fixtureDir,fixture.name));
  const result=await evaluate(`(async()=>{
   try{const photo=new Image();photo.src='data:image/jpeg;base64,${bytes.toString('base64')}';await photo.decode();
    const result=await originalHuman.detect(photo);
    if(result.error)throw Error(result.error);
    if(result.face.length!==1)throw Error('Face count '+result.face.length);
    const values=result.face[0].embedding,norm=Math.hypot(...values);
    if(values.length!==192||!Number.isFinite(norm)||norm<1e-12)throw Error('Invalid embedding');
    return {ok:true,vector:values.map(v=>v/norm)};
   }catch(error){return {ok:false,error:error.message};}
  })()`);
  if(result.ok)directVectors[fixture.name]=result.vector;else directRejected.push({name:fixture.name,error:result.error});
  console.log('Original Human crop',fixture.name,result.ok?'OK':result.error);
 }
 const direct={model:'Human built-in MobileFaceNet',backend:'webgl',threshold:.65,photos:Object.keys(directVectors).length,
  rejected:directRejected,...summarize(directVectors)};
 console.log('Original Human crop control:',JSON.stringify({same:direct.samePerson,different:direct.differentPerson,falseMatches:direct.falseMatchesAtThreshold,falseRejects:direct.falseRejectsAtThreshold}));
 const report={createdAt:new Date().toISOString(),dataset:manifest.source,photos:prepared.length,rejected,sface,directHuman:direct,
  limitations:['Public fixture controls, not real employee or iPhone validation.','Recognition-only alignment bypasses capture pose and eye quality gates.']};
 await fs.writeFile(path.join(fixtureDir,'control-results.json'),JSON.stringify(report,null,2));
 await evaluate('genieFace.release()');
 console.log('Control report:',path.join(fixtureDir,'control-results.json'));
} finally {ws?.close();browser.kill();server.close();}
