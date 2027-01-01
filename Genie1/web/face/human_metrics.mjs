// Human FaceMesh eye geometry is not an ML Kit probability or blendshape score.
// Pilot mapping: EAR <= .12 closed, EAR >= .26 open. Calibrate on real phones.
export function humanMetrics(result, width, height) {
  if (result.error) throw Error('Face detection failed. Please retry.');
  const faces = result.face || [];
  if (faces.length !== 1) return {faceCount: faces.length};
  const face = faces[0], points = face.mesh;
  if (!points || points.length < 468) throw Error('Face landmarks are unavailable.');
  const sx = width / result.width, sy = height / result.height;
  const xy = i => [points[i][0] * sx, points[i][1] * sy];
  const distance = (a, b) => Math.hypot(a[0]-b[0], a[1]-b[1]);
  const midpoint = (a, b) => [(a[0]+b[0])/2, (a[1]+b[1])/2];
  const eye = indices => {
    const p = indices.map(xy), span = distance(p[0], p[3]);
    if (span < 1) throw Error('Move closer so both eyes are visible.');
    const ear = (distance(p[1],p[5])+distance(p[2],p[4]))/(2*span);
    return ear;
  };
  const leftEyeAspectRatio=eye([33,160,158,133,153,144]);
  const rightEyeAspectRatio=eye([362,385,387,263,373,380]);
  const openness=ear=>Math.max(0,Math.min(1,(ear-.12)/.14));
  const eyes = [midpoint(xy(33),xy(133)),midpoint(xy(362),xy(263))].sort((a,b)=>a[0]-b[0]);
  const mouth = [xy(61),xy(291)].sort((a,b)=>a[0]-b[0]);
  const left = Math.min(...points.map(p=>p[0]))*sx;
  const right = Math.max(...points.map(p=>p[0]))*sx;
  const top = Math.min(...points.map(p=>p[1]))*sy;
  const bottom = Math.max(...points.map(p=>p[1]))*sy;
  const angle = face.rotation?.angle;
  if (!angle) throw Error('Face pose is unavailable.');
  const degrees = 180/Math.PI;
  const metrics = {
    faceCount:1,left,right,top,bottom,
    leftEyeOpen:openness(leftEyeAspectRatio),
    rightEyeOpen:openness(rightEyeAspectRatio),
    leftEyeAspectRatio,rightEyeAspectRatio,
    yaw:angle.yaw*degrees,pitch:angle.pitch*degrees,roll:angle.roll*degrees,
    faceFraction:Math.min(right-left,bottom-top)/Math.min(width,height),
    centerOffset:Math.max(Math.abs((left+right)/2/width-.5),Math.abs((top+bottom)/2/height-.5)),
    landmarks:[eyes[0],eyes[1],xy(1),mouth[0],mouth[1]],
  };
  if ([...Object.values(metrics).filter(v=>typeof v==='number'),...metrics.landmarks.flat()]
    .some(v=>!Number.isFinite(v))) throw Error('Invalid face geometry.');
  return metrics;
}
