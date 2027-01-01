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
const candidateDir=path.join(root,'build/face_model_candidates');
const candidateManifest=JSON.parse(await fs.readFile(path.join(root,'tool/face_candidate_assets.json'),'utf8'));
const prep=spawnSync(process.platform==='win32'?'python.exe':'python3',['tool/prepare_face_candidates.py'],{cwd:root,encoding:'utf8',windowsHide:true});
if(prep.status!==0)throw Error(prep.stderr||prep.stdout);
const server=http.createServer(async(req,res)=>{
 try {
  const url=new URL(req.url,'http://localhost');
  if(url.pathname==='/genie/probe') {
   res.setHeader('Content-Type','text/html');res.end('<base href="/genie/"><title>Recognition candidate benchmark</title>'); return;
  }
  const name=decodeURIComponent(url.pathname);
  if(name.startsWith('/genie/candidates/')) {
   const filename=path.basename(name);if(!candidateManifest.assets.some(e=>e.name===filename))throw Error('Unknown candidate asset');
   res.setHeader('Content-Type',filename.endsWith('.json')?'application/json':'application/octet-stream');
   res.end(await fs.readFile(path.join(candidateDir,filename)));return;
  }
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
const profile=path.join(root,'build/face-candidates-profile-'+Date.now());
const browser=spawn(process.env.CHROME_EXECUTABLE||'C:/Program Files/Google/Chrome/Application/chrome.exe',[
 '--disable-background-timer-throttling','--disable-renderer-backgrounding','--disable-backgrounding-occluded-windows','--autoplay-policy=no-user-gesture-required',
 '--headless=new','--no-first-run','--no-default-browser-check','--remote-debugging-port=0',
 '--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});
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
 await evaluate(`(async()=>{
  const {Human}=await import('./face/vendor/human/dist/human.esm.js');
  self.candidateHuman=new Human({backend:'webgl',async:false,debug:false,warmup:'none',
   cacheModels:false,cacheSensitivity:0,modelBasePath:new URL('face/vendor/human/models/',location.href).href,
   filter:{enabled:false,return:false,width:640},gesture:{enabled:false},body:{enabled:false},hand:{enabled:false},
   object:{enabled:false},segmentation:{enabled:false},
   face:{enabled:true,detector:{maxDetected:2,rotation:true,return:true,minConfidence:.6,skipFrames:0,skipTime:0},
    mesh:{enabled:true,keepInvalid:true},iris:{enabled:false},attention:{enabled:false},description:{enabled:false},
    emotion:{enabled:false},antispoof:{enabled:false},liveness:{enabled:false}}});
  await candidateHuman.init();await candidateHuman.load();
  self.candidateTf=candidateHuman.tf;self.candidateCrops={};
 })()`);
 const rejected=[];
 for(const fixture of manifest.assets){
  const bytes=await fs.readFile(path.join(fixtureDir,fixture.name));
  const result=await evaluate(`(async()=>{
   let faces=[];
   try{const image=new Image();image.src='data:image/jpeg;base64,${bytes.toString('base64')}';await image.decode();
    const result=await candidateHuman.detect(image);faces=result.face||[];
    if(result.error)throw Error(result.error);
    if(faces.length!==1||!faces[0].tensor)throw Error('Expected one usable face; found '+faces.length);
    const crop=faces[0].tensor;
    candidateCrops[${JSON.stringify(fixture.name)}]={shape:crop.shape,values:Array.from(await crop.data())};
    return {ok:true};
   }catch(error){return {ok:false,error:error.message};}
   finally{for(const face of faces)face.tensor?.dispose();}
  })()`);
  if(!result.ok)rejected.push({name:fixture.name,error:result.error});
  console.log('Human crop',fixture.name,result.ok?'OK':result.error);
 }
 const summarize=(vectors,threshold,metric='cosine')=>{
  const normalize=values=>{const norm=Math.hypot(...values);return values.map(v=>v/norm)};
  const cosine=(a,b)=>{a=normalize(a);b=normalize(b);return a.reduce((sum,v,i)=>sum+v*b[i],0)};
  // Human 3.3.6 match.similarity defaults: multiplier 25, min .2, max .8.
  const humanScore=(a,b)=>{let sum=0;for(let i=0;i<a.length;i++)sum+=(a[i]-b[i])**2;
   const distance=Math.round(100*25*sum)/100;
   if(distance===0)return 1;
   return Math.round(100*Math.max(0,Math.min(1,(1-Math.sqrt(distance)/100-.2)/.6)))/100;};
  const pairs=manifest.pairs.filter(p=>vectors[p.first]&&vectors[p.second]).map(p=>({...p,
   score:metric==='cosine'?cosine(vectors[p.first],vectors[p.second]):humanScore(vectors[p.first],vectors[p.second])}));
  const same=pairs.filter(p=>p.samePerson),different=pairs.filter(p=>!p.samePerson);
  const range=rows=>({min:Math.min(...rows.map(p=>p.score)),max:Math.max(...rows.map(p=>p.score)),mean:rows.reduce((sum,p)=>sum+p.score,0)/rows.length});
  return {metric,threshold,pairsEvaluated:pairs.length,samePairs:same.length,differentPairs:different.length,
   sameRange:range(same),differentRange:range(different),correctMatches:same.filter(p=>p.score>=threshold).length,
   falseMatches:different.filter(p=>p.score>=threshold).length,falseRejects:same.filter(p=>p.score<threshold).length,
   thresholdSweep:[.3,.4,.5,.6,.65,.7,.75,.8,.85,.9,.95,.99].map(t=>({threshold:t,
    falseMatches:different.filter(p=>p.score>=t).length,falseRejects:same.filter(p=>p.score<t).length})),pairs};
 };
 const alignedPath=path.join(fixtureDir,'aligned-public-pixels.json');
 const fivePoint=JSON.parse(await fs.readFile(alignedPath,'utf8'));
 assert.deepEqual(Object.keys(fivePoint).sort(),manifest.assets.map(a=>a.name).sort(),'Five-point fixture coverage mismatch');
 await evaluate('self.fivePointCrops='+JSON.stringify(fivePoint));
 const results=[];
 const variants=[{model:'faceres',crop:'human',mode:'rgb',size:224,dimensions:1024,output:'global_pooling/Mean'},
  {model:'faceres',crop:'fivepoint',mode:'rgb',size:224,dimensions:1024,output:'global_pooling/Mean'},
  {model:'mobileface',crop:'human',mode:'rgb',size:112,dimensions:256,output:'batchnorm0/add_1'},
  {model:'mobileface',crop:'fivepoint',mode:'rgb',size:112,dimensions:256,output:'batchnorm0/add_1'},
  {model:'mobileface',crop:'fivepoint',mode:'bgr',size:112,dimensions:256,output:'batchnorm0/add_1'},
  {model:'mobileface',crop:'human',mode:'bgr',size:112,dimensions:256,output:'batchnorm0/add_1'}];
 for(const variant of variants){
  const loading=await evaluate(`(async()=>{
   const start=performance.now();self.candidateGraph=await candidateTf.loadGraphModel(new URL('candidates/${variant.model}.json',location.href).href);
   return {elapsedMs:performance.now()-start,inputShape:candidateGraph.inputs[0].shape,outputNames:candidateGraph.outputNodes};
  })()`);
  const filenames=await evaluate('Object.keys(candidateCrops)');const runs=[],latencies=[];
  const before=await evaluate('({tensors:candidateTf.memory().numTensors,bytes:candidateTf.memory().numBytes})');
  for(let round=0;round<3;round++){
   const vectors={};
   for(const name of filenames){
    const outcome=await evaluate(`(async()=>{
     const tf=candidateTf,start=performance.now(),crop=candidateCrops[${JSON.stringify(name)}];
     const input=tf.tidy(()=>{let rgb=${variant.crop==='fivepoint'
       ? `tf.div(tf.transpose(tf.tensor(fivePointCrops[${JSON.stringify(name)}],[3,112,112],'float32'),[1,2,0]),255)`
       : "tf.tensor(crop.values,crop.shape,'float32')"};
      rgb=tf.image.resizeBilinear(rgb,[${variant.size},${variant.size}]);
      ${variant.mode==='bgr'?'rgb=tf.reverse(rgb,2);':''}
      return tf.expandDims(tf.mul(rgb,255),0);});
     let output;
     try{output=candidateGraph.execute(input,${JSON.stringify(variant.output)});
      const values=Array.from(await output.data());
      if(values.length!==${variant.dimensions}||values.some(v=>!Number.isFinite(v))||Math.hypot(...values)<1e-12)throw Error('Invalid embedding');
      return {values,elapsedMs:performance.now()-start};
     }finally{input.dispose();if(output)tf.dispose(output);}
    })()`);
    vectors[name]=outcome.values;latencies.push(outcome.elapsedMs);
   }
   runs.push(vectors);console.log(variant.model,variant.crop,variant.mode,'round',round+1,'photos',filenames.length);
  }
  const after=await evaluate('({tensors:candidateTf.memory().numTensors,bytes:candidateTf.memory().numBytes})');
  let drift=0;for(const name of filenames)for(let i=0;i<variant.dimensions;i++)for(let round=1;round<3;round++)drift=Math.max(drift,Math.abs(runs[0][name][i]-runs[round][name][i]));
  const cosine=summarize(runs[0],.65),library=summarize(runs[0],.5,'human-default');
  const sorted=latencies.slice().sort((a,b)=>a-b);
  const result={...variant,loading,photos:filenames.length,repeats:3,maximumRepeatDrift:drift,before,after,
   timingsMs:{median:sorted[Math.floor(sorted.length/2)],p95:sorted[Math.floor(sorted.length*.95)],max:sorted.at(-1)},
   cosine,librarySimilarity:library};
  results.push(result);
  console.log('RESULT',variant.model,variant.crop,variant.mode,JSON.stringify({cosine:{same:cosine.sameRange,different:cosine.differentRange,falseMatches:cosine.falseMatches,falseRejects:cosine.falseRejects},humanScore:{falseMatches:library.falseMatches,falseRejects:library.falseRejects},stableTensors:before.tensors===after.tensors}));
  await evaluate('candidateGraph.dispose()');
 }
 const report={createdAt:new Date().toISOString(),source:manifest.source,identities:manifest.identityGroups.length,
  candidateAssets:candidateManifest,photosRequested:manifest.assets.length,rejected,results,
  limitations:['Desktop Chrome WebGL, not a physical iPhone test.','Thresholds are diagnostic comparisons, not production calibration.',
   'Pairs share photos and people; not an independent production accuracy estimate.',
   'TFJS tensor bytes exclude JavaScript, GPU textures, browser process memory and peak loading allocations.',
   'Crops use Human rotation correction and are normalized internally; raw 0..255 is supplied to model graphs.',
   'FaceRes requests the descriptor output only; age and gender branches are not executed or saved.']};
 await fs.writeFile(path.join(candidateDir,'candidate-results.json'),JSON.stringify(report,null,2));
 console.log('Candidate report:',path.join(candidateDir,'candidate-results.json'));
} finally {ws?.close();browser.kill();server.close();}
