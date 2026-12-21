import test from 'node:test';
import assert from 'node:assert/strict';
import {localToGeographic,geographicToLocal,terrariumHeight,loadTerrain,terrainDepth} from '../lib/terrainMesh.ts';
import {referenceScale,magnitudeColor,dragElevation,cameraClipMatrix} from '../lib/subsurfaceCamera.ts';

test('local inverse preserves physical distance and direction around Panama',()=>{
 const origin={latitude:7.631,longitude:-80.879},rad=Math.PI/180;
 for(const [east,north] of [[50,-20],[-150,80],[0,100]]){
  const [lon,lat]=localToGeographic(east,north,origin),a=origin.latitude*rad,b=lat*rad,d=(lon-origin.longitude)*rad;
  const projected=geographicToLocal(lon,lat,origin);
  assert.ok(Math.abs(projected[0]-east)<1e-6 && Math.abs(projected[1]-north)<1e-6);
  const distance=6371.0088*Math.acos(Math.sin(a)*Math.sin(b)+Math.cos(a)*Math.cos(b)*Math.cos(d));
  const bearing=Math.atan2(Math.sin(d)*Math.cos(b),Math.cos(a)*Math.sin(b)-Math.sin(a)*Math.cos(b)*Math.cos(d));
  assert.ok(Math.abs(distance-Math.hypot(east,north))<1e-6);
  assert.ok(Math.abs(bearing-Math.atan2(east,north))<1e-9);
 }
});
test('reference framing stays fixed while zoom magnifies screen distances',()=>{
 const base=referenceScale([-100,-50,0],[100,50,20]);
 const distance=(zoom)=>Math.abs(25*base*zoom-(-25)*base*zoom);
 assert.equal(distance(8),distance(1)*8);
 assert.notEqual(magnitudeColor(2.5),magnitudeColor(5.5));
 assert.equal(terrariumHeight(137,219,68),2523.265625);
});
test('decoded terrain is above the sea datum in kilometer coordinates, missing DEM rejects',async()=>{
 const old={fetch:globalThis.fetch,document:globalThis.document,createImageBitmap:globalThis.createImageBitmap};
 let missing=false;
 globalThis.fetch=async()=>({ok:!missing,blob:async()=>new Blob()});
 globalThis.createImageBitmap=async()=>({close(){}});
 const pixels=new Uint8ClampedArray(256*256*4);
 for(let i=0;i<pixels.length;i+=4){pixels[i]=132;pixels[i+1]=176;pixels[i+3]=255;}
 globalThis.document={createElement:()=>({getContext:()=>({drawImage(){},getImageData:()=>({data:pixels})})})};
 try{
  const mesh=await loadTerrain({latitude:7.6,longitude:-80.8},[-10,-10,0],[10,10,20],new AbortController().signal);
  assert.equal(mesh.maxElevation,1200);
  assert.equal(terrainDepth(mesh,0,0),-1.2);
  assert.equal(mesh.triangles.length,(mesh.columns-1)*(mesh.rows-1)*2);
  missing=true;
  await assert.rejects(()=>loadTerrain({latitude:9,longitude:-75},[-5,-5,0],[5,5,20],new AbortController().signal));
 }finally{Object.assign(globalThis,old);}
});

test('vertical navigation has exact screen displacement at any pitch and zoom, bounded to +30/-50 km',()=>{
 for(const tilt of [-80,0,25,80]) for(const zoom of [1,8]) for(const exaggeration of [1,8]){
  const scale=2*zoom,dy=3;
  const next=dragElevation(-10,dy,scale,exaggeration,tilt);
  assert.ok(Math.abs((next+10)*scale*exaggeration*Math.cos(tilt*Math.PI/180)-dy)<1e-10);
 }
 assert.equal(dragElevation(0,1e6,1,1,0),30);
 assert.equal(dragElevation(0,-1e6,1,1,0),-50);
});


test('GPU terrain stays aligned with SVG camera under pan, zoom and vertical exaggeration',()=>{
 for(const yaw of [-135,-25,80])for(const tilt of [-70,0,55])for(const zoom of [1,8]){
  const cy=Math.cos(yaw*Math.PI/180),sy=Math.sin(yaw*Math.PI/180),ct=Math.cos(tilt*Math.PI/180),st=Math.sin(tilt*Math.PI/180);
  const project=([e,n,d])=>{const a=(e-35)*cy-(n+20)*sy,b=(e-35)*sy+(n+20)*cy,z=(d-13)*8;return [440+a*zoom,250+(z*ct-b*st)*zoom,b*ct+z*st];};
  const m=cameraClipMatrix(project,[200,100,60]);
  for(const p of [[0,0,0],[100,-50,-2],[-150,90,50]]){
   const clip=[0,1,2].map(r=>m[r]*p[0]+m[4+r]*p[1]+m[8+r]*p[2]+m[12+r]);
   const expected=project(p);
   assert.ok(Math.abs(clip[0]-(2*expected[0]/880-1))<1e-5);
   assert.ok(Math.abs(clip[1]-(1-2*expected[1]/500))<1e-5);
   assert.ok(Math.abs(clip[2])<1);
  }
 }
});
