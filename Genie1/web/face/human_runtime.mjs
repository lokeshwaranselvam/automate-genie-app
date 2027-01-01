// Runs in a same-origin iframe with a real DOM/WebGL context. Removing the
// iframe releases the whole runtime on logout, failure, or explicit cleanup.
import {Human} from './vendor/human/dist/human.esm.js';
import {humanMetrics} from './human_metrics.mjs';
import {FaceContinuity} from './face_metrics.mjs';

const base = new URL('./',import.meta.url);
const faceRes = new URLSearchParams(location.search).get('model') === 'faceres';
const refinedEyes = faceRes && new URLSearchParams(location.search).get('eyes') === 'refined';
const modelName = faceRes ? 'FaceRes' : 'MobileFaceNet';
const dimensions = faceRes ? 1024 : 192;
const modelVersion = faceRes ? 'human-faceres-fivepoint-rgb-1024-v1' : 'human-mobilefacenet-192-rgb-v1';
let human, recognition, loading;
const continuity = new FaceContinuity();
async function stage(name, action) {
  const started = performance.now();
  try {
    const value = await action();
    parent.postMessage({diagnostic:{stage:name,status:'passed',elapsedMs:Math.round(performance.now()-started)}},location.origin);
    return value;
  } catch (error) {
    throw Error(`[${name}] ${error?.message || 'Initialization failed.'}`);
  }
}
export function initialize() {
  return loading ??= (async()=>{
    human = new Human({
      backend:'webgl',debug:false,async:false,warmup:'none',
      modelBasePath:new URL('vendor/human/models/',base).href,
      cacheModels:false,cacheSensitivity:0,deallocate:true,
      filter:{enabled:false,return:false,width:0,height:0},
      gesture:{enabled:false},body:{enabled:false},hand:{enabled:false},
      object:{enabled:false},segmentation:{enabled:false},
      face:{enabled:true,
        detector:{modelPath:'blazeface.json',maxDetected:2,minConfidence:.6,
          rotation:false,return:false,skipFrames:0,skipTime:0},
        mesh:{enabled:true,modelPath:'facemesh.json',keepInvalid:true},
        iris:{enabled:false},attention:{enabled:refinedEyes,modelPath:'facemesh-attention.json'},description:{enabled:false},
        emotion:{enabled:false},antispoof:{enabled:false},liveness:{enabled:false},
      },
    });
    await stage('Human WebGL initialization',()=>human.init());
    if (human.tf.getBackend() !== 'webgl') throw Error('WebGL is required for this PWA face model.');
    await stage('Human face detector and mesh loading',()=>human.load());
    if(refinedEyes && !human.config.face.attention.enabled) {
      throw Error('Refined eye landmarks are unavailable in this browser.');
    }
    recognition = await stage(`${modelName} loading`,()=>human.tf.loadGraphModel(
      new URL(`vendor/human/models/${faceRes ? 'faceres' : 'mobilefacenet'}.json`,base).href));
    const expectedShape=faceRes?'224,224,3':'112,112,3';
    if (recognition.inputs.length!==1 || recognition.inputs[0].shape.slice(1).join(',')!==expectedShape) {
      throw Error(`The installed ${modelName} input is incompatible.`);
    }
    await stage(`${modelName} warmup`,()=>embed(new Float32Array(3*112*112).fill(127.5),true));
    const blank = document.createElement('canvas');blank.width=256;blank.height=256;
    await stage('Human detector warmup',()=>human.detect(blank));
    return true;
  })();
}

async function embed(values, ready=false) {
  if (!ready) await initialize();
  if (values.length !== 3*112*112 || values.some(v=>!Number.isFinite(v))) throw Error('Invalid aligned face tensor.');
  const tf=human.tf;
  // Dart supplies five-point aligned 112px RGB NCHW 0..255.
  // FaceRes uses raw RGB NHWC resized to 224px; do not apply Sirius normalization.
  const input=tf.tidy(()=>{
    const rgb=tf.transpose(tf.tensor(values,[3,112,112],'float32'),[1,2,0]);
    if(faceRes) return tf.expandDims(tf.image.resizeBilinear(rgb,[224,224]),0);
    return tf.div(tf.sub(tf.expandDims(rgb,0),127.5),128);
  });
  let output;
  try {
    output=recognition.execute(input,faceRes?'global_pooling/Mean':'embeddings');
    const vector=Array.from(await output.data());
    const norm=Math.hypot(...vector);
    if (vector.length!==dimensions || !Number.isFinite(norm) || norm<1e-12) throw Error(`Invalid ${modelName} output.`);
    return vector.map(v=>v/norm);
  } finally {input.dispose();if(output) tf.dispose(output);}
}

export async function execute(message) {
  await initialize();
  if (message.operation==='warmup') return true;
  if (message.operation==='embed') return embed(message.tensor,true);
  if (message.operation==='stats') return {backend:human.tf.getBackend(),tensors:human.tf.memory().numTensors,
    modelVersion,dimensions,eyeLandmarks:refinedEyes?'attention':'standard'};
  if (!['live','image'].includes(message.operation)) throw Error('Unknown face operation.');
  const bitmap=message.bitmap;
  try {
    // Bound detector textures even when checking a high-resolution reference.
    const ratio=Math.min(1,640/Math.max(bitmap.width,bitmap.height));
    const canvas=document.createElement('canvas');
    canvas.width=Math.round(bitmap.width*ratio);canvas.height=Math.round(bitmap.height*ratio);
    canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height);
    const result=await human.detect(canvas);
    const incomplete = result.face?.length===1 && (result.face[0].mesh?.length??0)<468;
    if(message.operation==='live' && incomplete) {
      // A weak frame is not a completed blink and must reset continuity. Still
      // images continue to fail closed in humanMetrics rather than being matched.
      continuity.observe({faceCount:0});
      return {faceCount:1,landmarksReady:false,trackingId:null};
    }
    const face={...humanMetrics(result,bitmap.width,bitmap.height),landmarksReady:true};
    if (message.operation==='live') face.trackingId=continuity.observe(face);
    return face;
  } finally {bitmap.close();}
}
