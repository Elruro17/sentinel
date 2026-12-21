/** Fixed ×1 reference. Vertical exaggeration must never change zoom scale. */
export function referenceScale(low:number[],high:number[]){
  const yaw=-25*Math.PI/180,tilt=25*Math.PI/180;
  const width=Math.abs(Math.cos(yaw))*(high[0]-low[0])+Math.abs(Math.sin(yaw))*(high[1]-low[1]);
  const north=Math.abs(Math.sin(yaw))*(high[0]-low[0])+Math.abs(Math.cos(yaw))*(high[1]-low[1]);
  const height=(high[2]-low[2])*Math.cos(tilt)+north*Math.sin(tilt);
  return Math.min(720/Math.max(10,width),370/Math.max(10,height));
}
export const MAGNITUDE_COLORS=['#67caff','#ffdf68','#ff9d4d','#f36a72','#c88bff'];
export function magnitudeColor(m:number){return MAGNITUDE_COLORS[m<3?0:m<4?1:m<5?2:m<6?3:4];}

/** Vertical dragging moves elevation, never northing. Range is a camera control, not an event filter. */
export function dragElevation(initial:number,dy:number,scale:number,exaggeration:number,tilt:number){
  return Math.max(-50,Math.min(30,initial+dy/(scale*exaggeration*Math.cos(tilt*Math.PI/180))));
}

/** Same affine camera as the SVG, converted to WebGL clip coordinates (column major). */
export function cameraClipMatrix(project:(p:[number,number,number])=>number[],maxAbs:number[]){
 const origin=project([0,0,0]);
 const axes=([[1,0,0],[0,1,0],[0,0,1]] as [number,number,number][]).map(p=>project(p).map((v,i)=>v-origin[i]));
 const depthScale=Math.abs(origin[2])+axes.reduce((sum,a,i)=>sum+Math.abs(a[2])*maxAbs[i],0)+1;
 return new Float32Array([...axes.flatMap(a=>[2*a[0]/880,-2*a[1]/500,-a[2]/depthScale,0]),2*origin[0]/880-1,1-2*origin[1]/500,-origin[2]/depthScale,1]);
}
