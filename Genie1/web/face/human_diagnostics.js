/* Reports contain runtime measurements only, never images or face embeddings. */
(() => {
  const element=id=>document.getElementById(id),video=element('camera');
  let generation=0,active=false;
  const report={diagnosticVersion:5,browser:navigator.userAgent,secureContext:isSecureContext,stages:[],runs:[],frames:[],events:[],
    blinkPolicy:{openCutoff:.75,closedCutoff:.30,minimumBlinkMs:80,maximumBlinkMs:900,maximumFrameGapMs:650}};
  const render=()=>element('report').textContent=JSON.stringify(report,null,2);
  const status=text=>element('status').textContent=text;
  const buttons=busy=>{element('runtime').disabled=busy;element('start').disabled=busy;};
  addEventListener('genie-face-status',event=>{
    report.events.push({...event.detail,atMs:Math.round(performance.now())});
    if(report.events.length>100)report.events.shift();
    if(event.detail.stage==='live frame requested' && event.detail.cold) {
      status('Preparing the first camera frame. Keep this page open; this can take up to 60 seconds.');
    }
    render();
  });
  function stop(reason='Stopped by user') {
    report.events.push({stage:'camera test stopped',reason,atMs:Math.round(performance.now())});
    if(report.events.length>100)report.events.shift();
    generation++;active=false;genieFace.stop(video);genieFace.release();buttons(false);status('Stopped.');
  }
  addEventListener('message',event=>{
    const frame=document.querySelector('iframe');
    if(event.origin===location.origin && event.source===frame?.contentWindow && event.data?.diagnostic){
      report.stages.push(event.data.diagnostic);render();
    }
  });
  async function run(camera) {
    const current=++generation;active=true;buttons(true);status('Loading face models...');
    try {
      const started=performance.now();await genieFace.warmup();
      if(current!==generation)return;
      const before=await genieFace.stats();
      for(let i=0;i<5;i++) {
        if(current!==generation)return;
        await genieFace.embed(new Float32Array(3*112*112).fill(127.5));
      }
      const after=await genieFace.stats();
      if(current!==generation)return;
      report.runs.push({status:'passed',elapsedMs:Math.round(performance.now()-started),before,after});render();
      if(!camera){status('Models passed. You can now test the camera.');active=false;buttons(false);return;}
      status('Starting your camera...');await genieFace.start(video);
      if(current!==generation){genieFace.stop(video);return;}
      let sawOpen=false,sawClosed=false,blinks=0,lastSampleMs=null,lastRenderMs=0;
      let openBothFrames=0,closedBothFrames=0;
      while(active && current===generation && !document.hidden) {
        const face=JSON.parse(await genieFace.sample(video));
        if(current!==generation)return;
        const sampleTime=face.sampleTimeMs??performance.now();
        report.frames.push({elapsedMs:Math.round(sampleTime-started),faceCount:face.faceCount,
          leftEyeOpen:face.leftEyeOpen,rightEyeOpen:face.rightEyeOpen,
          leftEyeAspectRatio:face.leftEyeAspectRatio,rightEyeAspectRatio:face.rightEyeAspectRatio,
          sampleLatencyMs:face.sampleLatencyMs,
          frameGapMs:lastSampleMs===null?null:sampleTime-lastSampleMs,
          yaw:face.yaw,pitch:face.pitch,trackingId:face.trackingId});
        if(report.frames.length>240)report.frames.shift();
        lastSampleMs=sampleTime;
        if(face.faceCount!==1 || face.landmarksReady===false){
          sawOpen=false;sawClosed=false;
          status(face.landmarksReady===false?'Hold still while eye landmarks recover.':'Keep exactly one face visible.');
        }
        else {
          const open=face.leftEyeOpen>=.75 && face.rightEyeOpen>=.75;
          const closed=face.leftEyeOpen<=.30 && face.rightEyeOpen<=.30;
          if(open)openBothFrames++;
          if(closed)closedBothFrames++;
          if(open){if(sawOpen && sawClosed)blinks++;sawOpen=true;sawClosed=false;}
          if(closed && sawOpen)sawClosed=true;
          status(`Eyes: ${face.leftEyeOpen.toFixed(2)} / ${face.rightEyeOpen.toFixed(2)} | Blinks observed: ${blinks} | Closed frames: ${closedBothFrames} | Sample: ${Math.round(face.sampleLatencyMs??0)} ms`);
          report.camera={faceCount:1,blinksObserved:blinks,openBothFrames,closedBothFrames,lastFrameMs:Date.now()};
        }
        if(performance.now()-lastRenderMs>1000){render();lastRenderMs=performance.now();}
        await new Promise(resolve=>setTimeout(resolve,100));
      }
    } catch(error) {
      if(current!==generation)return;
      report.runs.push({status:'failed',error:error.message});stop('Camera test failed');status(error.message);render();
    }
  }
  element('runtime').onclick=()=>run(false);element('start').onclick=()=>run(true);
  element('stop').onclick=()=>stop();
  addEventListener('pagehide',()=>stop('Page closed or navigated away'));
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop('Page became hidden');});
  element('download').onclick=()=>{
    render();const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
    const link=document.createElement('a');link.href=url;link.download='human-pwa-report.json';link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  render();
})();
