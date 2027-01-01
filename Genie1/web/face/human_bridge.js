/* PWA Human/MobileFaceNet bridge. One disposable same-origin WebGL realm. */
(() => {
  const base = new URL('./', document.currentScript.src);
  const faceRes = new URL(document.currentScript.src).searchParams.get('model') === 'faceres';
  const refinedEyes = new URL(document.currentScript.src).searchParams.get('eyes') === 'refined';
  let frame, ready, resolveReady, rejectReady, readyTimer, sequence = 0, livePrimed=false;
  const cameraGenerations = new WeakMap();
  const pending = new Map();
  function diagnostic(stage, details={}) {
    self.dispatchEvent(new CustomEvent('genie-face-status', {detail:{stage,...details}}));
  }
  function release(reason='Face verification stopped. Please retry.') {
    const error=Error(reason);
    diagnostic('runtime released',{reason});
    clearTimeout(readyTimer);
    rejectReady?.(error);
    frame?.remove(); frame=null; ready=null; resolveReady=null; rejectReady=null;
    livePrimed=false;
    for (const entry of pending.values()) {
      clearTimeout(entry.timer);entry.reject(error);
    }
    pending.clear();
  }
  addEventListener('message', ({source,origin,data}) => {
    if (!frame || source!==frame.contentWindow || origin!==base.origin) return;
    if (data?.ready) {clearTimeout(readyTimer);resolveReady?.();return;}
    if (data?.initializationError) {release(data.initializationError);return;}
    if (data?.diagnostic) {console.debug('[Genie face runtime]',data.diagnostic);return;}
    const entry=pending.get(data?.id);
    if (!entry) return;
    pending.delete(data.id);clearTimeout(entry.timer);
    data.error ? entry.reject(Error(data.error)) : entry.resolve(data.value);
  });
  function connect() {
    if (ready) return ready;
    ready = new Promise((resolve,reject)=>{resolveReady=resolve;rejectReady=reject;});
    // The frame needs a DOM for Safari WebGL; avoid display:none and worker DOM shims.
    frame=document.createElement('iframe');
    frame.title='Face processing'; frame.setAttribute('aria-hidden','true');frame.tabIndex=-1;
    frame.style.cssText='position:fixed;left:-10px;top:0;width:1px;height:1px;border:0;pointer-events:none;opacity:0.01';
    const frameUrl=new URL('human_frame.html',base);
    if(faceRes) frameUrl.searchParams.set('model','faceres');
    if(refinedEyes) frameUrl.searchParams.set('eyes','refined');
    frame.src=frameUrl.href;
    frame.onerror=()=>release('Could not load the face-processing frame. Check the connection and retry.');
    document.body.append(frame);
    readyTimer=setTimeout(()=>release('Face-processing frame startup timed out after 30 seconds.'),30000);
    return ready;
  }
  async function request(operation,data={},transfers=[]) {
    try {
      const connection=connect(), requestedFrame=frame;
      await connection;
      if(frame!==requestedFrame) throw Error('Face verification stopped. Please retry.');
      // Blank-canvas warmup does not execute the face mesh. Safari may compile
      // those WebGL shaders only when it sees the first real face.
      const coldLive=operation==='live' && !livePrimed;
      const timeoutMs=operation==='live'?(coldLive?60000:10000):120000;
      const started=performance.now();
      if(operation==='live') diagnostic('live frame requested',{cold:!livePrimed,timeoutMs});
      return await new Promise((resolve,reject)=>{
        const id=++sequence;
        const timer=setTimeout(()=>{
          if(frame===requestedFrame) release(`${coldLive?'Initial live camera frame':operation+' request'} timed out after ${timeoutMs/1000} seconds. Please retry.`);
        },timeoutMs);
        pending.set(id,{operation,resolve:value=>{
          if(operation==='live') {
            if(value?.faceCount===1 && value.landmarksReady!==false) livePrimed=true;
            diagnostic('live frame received',{elapsedMs:Math.round(performance.now()-started),faceCount:value?.faceCount});
          }
          resolve(value);
        },reject,timer});
        try {frame.contentWindow.postMessage({id,operation,...data},base.origin,transfers);}
        catch(error){pending.delete(id);clearTimeout(timer);reject(error);}
      });
    } catch(error) {data.bitmap?.close();throw error;}
  }
  async function warmup() {
    const operation=request('warmup'), requestedFrame=frame;
    try {return await operation;}
    catch(error){if(frame===requestedFrame) release();throw error;}
  }
  function stop(video) {
    cameraGenerations.set(video, (cameraGenerations.get(video) || 0) + 1);
    if([...pending.values()].some(entry=>entry.operation==='live')) {
      release('Camera stream stopped. Please retry.');
    }
    const stream = video.srcObject;
    if (stream) for (const track of stream.getTracks()) track.stop();
    video.pause(); video.srcObject = null;
  }
  function canvas(video) {
    if (!video.videoWidth || !video.videoHeight || video.readyState < 2 || document.hidden ||
        !video.srcObject?.getVideoTracks().some(track => track.readyState === 'live')) {
      throw Error('Camera is not ready. Please retry.');
    }
    const c = document.createElement('canvas');
    c.width = video.videoWidth; c.height = video.videoHeight;
    c.getContext('2d').drawImage(video,0,0); return c;
  }
  self.genieFace = {
    warmup, release, stop,
    stats: () => request('stats'),
    async start(video) {
      if (!isSecureContext || !navigator.mediaDevices?.getUserMedia) {
        throw Error('Camera access requires HTTPS or localhost and a supported browser.');
      }
      const generation = (cameraGenerations.get(video) || 0) + 1;
      cameraGenerations.set(video,generation);
      diagnostic('camera permission requested');
      const stream = await navigator.mediaDevices.getUserMedia({audio:false,
        video:{facingMode:'user',width:{ideal:1280},height:{ideal:960}}});
      try {
        diagnostic('camera stream received');
        if (!video.isConnected || document.hidden || cameraGenerations.get(video) !== generation) {
          throw Error('Camera page is no longer active.');
        }
        video.srcObject = stream; await video.play();
        // HAVE_CURRENT_DATA is sufficient for canvas capture. A paint callback
        // can remain suspended for a valid video in an occluded platform view.
        await new Promise((resolve,reject) => {
          const started = performance.now();
          const check = () => {
            if (cameraGenerations.get(video) !== generation || document.hidden) {
              reject(Error('Camera page is no longer active.'));
            } else if (video.readyState >= 2 && video.videoWidth && video.videoHeight) {
              resolve();
            } else if (performance.now() - started > 10000) {
              reject(Error('The camera did not provide a frame. Please retry.'));
            } else { setTimeout(check,50); }
          };
          check();
        });
        if (cameraGenerations.get(video) !== generation || document.hidden) {
          throw Error('Camera page is no longer active.');
        }
        diagnostic('camera video ready',{width:video.videoWidth,height:video.videoHeight});
      } catch(error) { for (const track of stream.getTracks()) track.stop(); throw error; }
    },
    async sample(video) {
      const sampleStartedMs=performance.now();
      const generation=cameraGenerations.get(video);
      const full = canvas(video);
      const c = document.createElement('canvas');
      const ratio = Math.min(1, 480 / Math.max(full.width, full.height));
      c.width = Math.round(full.width * ratio); c.height = Math.round(full.height * ratio);
      const ctx = c.getContext('2d'); ctx.drawImage(full,0,0,c.width,c.height);
      const pixels = ctx.getImageData(c.width/4,c.height/4,Math.floor(c.width/2),Math.floor(c.height/2)).data;
      let brightness = 0;
      for(let i=0;i<pixels.length;i+=16) brightness += pixels[i]*.299+pixels[i+1]*.587+pixels[i+2]*.114;
      const bitmap = await createImageBitmap(c);
      if(cameraGenerations.get(video)!==generation) {
        bitmap.close();throw Error('Camera stream stopped. Please retry.');
      }
      const face = await request('live',{bitmap,timestamp:performance.now()},[bitmap]);
      face.brightness = brightness/Math.ceil(pixels.length/16);
      face.sampleTimeMs=sampleStartedMs;
      face.sampleLatencyMs=performance.now()-sampleStartedMs;
      return JSON.stringify(face);
    },
    snapshot: video => canvas(video).toDataURL('image/jpeg',.95).split(',')[1],
    async detect(bytes) {
      const bitmap = await createImageBitmap(new Blob([bytes],{type:'image/jpeg'}));
      return JSON.stringify(await request('image',{bitmap},[bitmap]));
    },
    embed: tensor => request('embed',{tensor}),
  };
})();
