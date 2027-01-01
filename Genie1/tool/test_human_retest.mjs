import http from 'node:http';
import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn,spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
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
 const repeated=[];
 for(let round=0;round<3;round++) {
  const vectors={};
  for(const {name} of prepared) vectors[name]=await evaluate(`genieFace.embed(Float32Array.from(retestPixels[${JSON.stringify(name)}]))`);
  repeated.push(vectors);
  console.log('Completed original PWA embedding pass',round+1,'photos:',Object.keys(vectors).length);
 }
 const summarize=(vectors)=>{
  const pairs=manifest.pairs.filter(p=>vectors[p.first]&&vectors[p.second]).map(p=>({
   ...p,score:vectors[p.first].reduce((sum,v,i)=>sum+v*vectors[p.second][i],0),
  }));
  const same=pairs.filter(p=>p.samePerson),different=pairs.filter(p=>!p.samePerson);
  const range=rows=>({min:Math.min(...rows.map(p=>p.score)),max:Math.max(...rows.map(p=>p.score)),
   mean:rows.reduce((sum,p)=>sum+p.score,0)/rows.length});
  return {evaluatedPairs:pairs.length,samePersonPairs:same.length,differentPersonPairs:different.length,
   samePerson:range(same),differentPerson:range(different),
   trueMatchesAt065:same.filter(p=>p.score>=.65).length,falseMatchesAt065:different.filter(p=>p.score>=.65).length,
   falseRejectsAt065:same.filter(p=>p.score<.65).length,
   thresholds:[.5,.65,.8,.9,.95,.99,.999,.9999].map(threshold=>({threshold,
    falseMatches:different.filter(p=>p.score>=threshold).length,falseRejects:same.filter(p=>p.score<threshold).length})),
   pairs};
 };
 const runs=repeated.map(summarize);
 let maximumRepeatDrift=0;
 for(const {name} of prepared)for(let i=0;i<192;i++)maximumRepeatDrift=Math.max(maximumRepeatDrift,
  Math.abs(repeated[0][name][i]-repeated[1][name][i]),Math.abs(repeated[0][name][i]-repeated[2][name][i]));
 // Direct graph execution in the same browser/TFJS instance rules out bridge
 // serialization and caches; CPU is an independent numerical backend control.
 await evaluate(`(async()=>{
  const realm=document.querySelector('iframe').contentWindow;
  const module=await realm.eval("import('./vendor/human/dist/human.esm.js')");
  const instance=new module.Human();self.retestTf=instance.tf;
  self.retestGraph=await retestTf.loadGraphModel(new URL('face/vendor/human/models/mobilefacenet.json',location.href).href);
  self.executeRetest=async(name,mode)=>{
   const tf=retestTf;
   const input=tf.tidy(()=>{
    let rgb=tf.transpose(tf.tensor(retestPixels[name],[3,112,112],'float32'),[1,2,0]);
    if(mode.startsWith('bgr'))rgb=tf.reverse(rgb,2);
    let batch=tf.expandDims(rgb,0);
    if(mode.endsWith('zeroone'))return tf.div(batch,255);
    if(mode.endsWith('raw'))return batch;
    if(mode==='rgb-prewhiten'){
      const {mean,variance}=tf.moments(batch);
      return tf.div(tf.sub(batch,mean),tf.maximum(tf.sqrt(variance),1/Math.sqrt(3*112*112)));
    }
    return tf.div(tf.sub(batch,127.5),128);
   });
   let output;
   try {output=retestGraph.execute(input,'embeddings');const values=Array.from(await output.data());
    const magnitude=Math.hypot(...values);
    if(values.length!==192||!Number.isFinite(magnitude)||magnitude<1e-12)throw Error('Invalid model output.');
    return values.map(v=>v/magnitude);
   } finally {input.dispose();if(output)tf.dispose(output);}
  };
 })()`);
 const investigations=[];
 for(const [backend,mode] of [['webgl','rgb-minusone'],['cpu','rgb-minusone'],
   ['webgl','rgb-zeroone'],['webgl','rgb-raw'],['webgl','bgr-minusone'],['webgl','bgr-zeroone'],['webgl','rgb-prewhiten']]) {
  await evaluate(`retestTf.setBackend(${JSON.stringify(backend)})`);
  const vectors={};
  for(const {name} of prepared) vectors[name]=await evaluate(`executeRetest(${JSON.stringify(name)},${JSON.stringify(mode)})`);
  const summary=summarize(vectors);
  let baselineDrift=0;
  if(mode==='rgb-minusone')for(const {name} of prepared)for(let i=0;i<192;i++)baselineDrift=Math.max(baselineDrift,Math.abs(vectors[name][i]-repeated[0][name][i]));
  investigations.push({backend,preprocessing:mode,maximumDriftFromPwa:mode==='rgb-minusone'?baselineDrift:null,...summary});
  console.log(backend,mode,JSON.stringify({same:summary.samePerson,different:summary.differentPerson,falseMatches:summary.falseMatchesAt065}));
 }
 await evaluate('retestGraph.dispose();genieFace.release()');
 const inputHash=createHash('sha256');
 for(const file of ['web/face/human_runtime.mjs','web/face/human_bridge.js','web/face/human_metrics.mjs','tool/browser_face_retest_probe.dart'])inputHash.update(await fs.readFile(path.join(root,file)));
 const report={createdAt:new Date().toISOString(),dataset:manifest.source,labelsSource:manifest.labelsUrl,
  model:'human-mobilefacenet-192-rgb-v1',testSourceSha256:inputHash.digest('hex'),
  identityCount:manifest.identityGroups.length,photosRequested:manifest.assets.length,photosAligned:prepared.length,prepared,rejected,
  repeats:3,maximumRepeatDrift,baseline:runs[0],repeatSummaries:runs.map(({pairs,...rest})=>rest),investigations,
  identityValidationPassed:runs.every(r=>r.falseMatchesAt065===0&&r.falseRejectsAt065===0),
  limitations:['Small public fixture set; not an employee-fleet accuracy estimate.',
    'Recognition-only alignment bypasses capture pose/eye/quality rejection to isolate model behavior.',
    'Desktop Chrome CPU/WebGL; physical iPhone and total memory are not measured.',
    'Input format variants are diagnostic controls, not validated alternative contracts.']};
 await fs.writeFile(path.join(fixtureDir,'expanded-results.json'),JSON.stringify(report,null,2));
 const md=['# Expanded MobileFaceNet investigation','',
  `Dataset: ${manifest.source}`,`Aligned ${prepared.length}/${manifest.assets.length} photos. Rejected: ${rejected.length}.`,
  `Three PWA passes; maximum element drift: ${maximumRepeatDrift}.`,'',
  '| Test | Same-person pairs | Different-person pairs | False matches at 0.65 | False rejects at 0.65 |',
  '|---|---:|---:|---:|---:|',
  ...investigations.map(r=>`| ${r.backend} / ${r.preprocessing} | ${r.samePersonPairs} | ${r.differentPersonPairs} | ${r.falseMatchesAt065} | ${r.falseRejectsAt065} |`),
  '',...report.limitations.map(l=>'- '+l),'',
  'Detailed per-pair scores and exclusion reasons: expanded-results.json. No employee images or credentials were used.'];
 await fs.writeFile(path.join(fixtureDir,'expanded-results.md'),md.join('\n')+'\n');
 console.log('Expanded report:',path.join(fixtureDir,'expanded-results.json'));
 console.log('Decision:',report.identityValidationPassed?'sample checks passed':'experimental model remains disabled for attendance');
 if(!report.identityValidationPassed)process.exitCode=1;
} finally {ws?.close();browser.kill();server.close();}
