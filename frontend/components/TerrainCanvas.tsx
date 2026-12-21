"use client";
import {memo,useLayoutEffect,useMemo,useRef,useState} from "react";
import {terrainFaceColor,type TerrainMesh} from "../lib/terrainMesh";
import {cameraClipMatrix} from "../lib/subsurfaceCamera";
type Vec=[number,number,number];
type Face={indices:number[];color:string};
type Graphics={gl:WebGLRenderingContext;program:WebGLProgram;positions:WebGLBuffer;colors:WebGLBuffer;matrix:WebGLUniformLocation;count:number};
function shader(gl:WebGLRenderingContext,type:number,source:string){
 const result=gl.createShader(type)!;gl.shaderSource(result,source);gl.compileShader(result);
 if(!gl.getShaderParameter(result,gl.COMPILE_STATUS)){gl.deleteShader(result);throw Error('Terrain shader unavailable');}
 return result;
}
/** One GPU draw for the full DEM. SVG retains geographic overlays and event picking. */
function TerrainCanvas({mesh,project}:{mesh:TerrainMesh;project:(p:Vec)=>number[]}){
 const ref=useRef<HTMLCanvasElement>(null),graphics=useRef<Graphics|null>(null);
 const [gpu,setGpu]=useState(true);
 const prepare=(indices:number[])=>{const vertices=indices.map(i=>mesh.vertices[i]);return {indices,color:terrainFaceColor(vertices),land:-vertices.reduce((n,p)=>n+p[2],0)/3>.001};};
 const faces=useMemo(()=>mesh.triangles.map(prepare).filter(f=>f.land),[mesh]);
 const coarse=useMemo(()=>{
  const result:Face[]=[];
  for(let y=0;y<mesh.rows-1;y+=2)for(let x=0;x<mesh.columns-1;x+=2){
   const a=y*mesh.columns+x,b=y*mesh.columns+Math.min(x+2,mesh.columns-1),c=Math.min(y+2,mesh.rows-1)*mesh.columns+x,d=c+b-a;
   for(const indices of [[a,b,c],[b,d,c]]){const face=prepare(indices);if(face.land)result.push(face);}
  }
  return result;
 },[mesh]);
 const maxAbs=useMemo(()=>[0,1,2].map(i=>Math.max(...mesh.vertices.map(p=>Math.abs(p[i])))),[mesh]);
 useLayoutEffect(()=>{
  const canvas=ref.current;if(!canvas || !gpu)return;
  let gl:WebGLRenderingContext|null=null,program:WebGLProgram|null=null,positions:WebGLBuffer|null=null,colors:WebGLBuffer|null=null;
  const lost=(e:Event)=>{e.preventDefault();setGpu(false);};
  canvas.addEventListener('webglcontextlost',lost);
  try{
   gl=canvas.getContext('webgl',{alpha:true,premultipliedAlpha:false,antialias:true});if(!gl)throw Error('WebGL unavailable');
   const vertex=shader(gl,gl.VERTEX_SHADER,'attribute vec3 position; attribute vec3 color; uniform mat4 matrix; varying vec3 tint; void main(){gl_Position=matrix*vec4(position,1.0);tint=color;}');
   const fragment=shader(gl,gl.FRAGMENT_SHADER,'precision mediump float; varying vec3 tint; void main(){gl_FragColor=vec4(tint,0.85);}');
   program=gl.createProgram()!;gl.attachShader(program,vertex);gl.attachShader(program,fragment);gl.linkProgram(program);gl.deleteShader(vertex);gl.deleteShader(fragment);
   if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error('Terrain program unavailable');
   gl.useProgram(program);
   positions=gl.createBuffer()!;colors=gl.createBuffer()!;
   const xyz:number[]=[],rgb:number[]=[];
   for(const face of faces){const color=face.color.match(/\d+/g)!.map(c=>Number(c)/255);for(const i of face.indices){xyz.push(...mesh.vertices[i]);rgb.push(...color);}}
   for(const [buffer,values,name] of [[positions,xyz,'position'],[colors,rgb,'color']] as const){
    gl.bindBuffer(gl.ARRAY_BUFFER,buffer);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(values),gl.STATIC_DRAW);
    const location=gl.getAttribLocation(program,name);gl.enableVertexAttribArray(location);gl.vertexAttribPointer(location,3,gl.FLOAT,false,0,0);
   }
   gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);gl.clearColor(0,0,0,0);
   graphics.current={gl,program,positions,colors,matrix:gl.getUniformLocation(program,'matrix')!,count:xyz.length/3};
  }catch{setGpu(false);}
  return()=>{canvas.removeEventListener('webglcontextlost',lost);graphics.current=null;if(gl){if(positions)gl.deleteBuffer(positions);if(colors)gl.deleteBuffer(colors);if(program)gl.deleteProgram(program);}};
 },[mesh,faces,gpu]);
 useLayoutEffect(()=>{
  const canvas=ref.current;if(!canvas)return;
  const ratio=Math.min(2,window.devicePixelRatio||1);
  if(canvas.width!==880*ratio || canvas.height!==500*ratio){canvas.width=880*ratio;canvas.height=500*ratio;}
  const start=performance.now(),scene=graphics.current;
  if(gpu && scene){
   const {gl}=scene,matrix=cameraClipMatrix(project,maxAbs);
   gl.viewport(0,0,canvas.width,canvas.height);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.uniformMatrix4fv(scene.matrix,false,matrix);gl.drawArrays(gl.TRIANGLES,0,scene.count);
   canvas.dataset.renderer='webgl';canvas.dataset.renderMs=(performance.now()-start).toFixed(2);return;
  }
  if(gpu)return;
  const context=canvas.getContext('2d');if(!context)return;
  const vertices=mesh.vertices.map(project);
  const draw=(items:Face[])=>{
   const began=performance.now();context.setTransform(ratio,0,0,ratio,0,0);context.clearRect(0,0,880,500);context.globalAlpha=.85;context.lineWidth=.4;
   const ordered=items.map(face=>({face,depth:face.indices.reduce((sum,i)=>sum+vertices[i][2],0)})).sort((a,b)=>a.depth-b.depth);
   for(const {face} of ordered){const [a,b,c]=face.indices.map(i=>vertices[i]);
    if(Math.max(a[0],b[0],c[0])<0 || Math.min(a[0],b[0],c[0])>880 || Math.max(a[1],b[1],c[1])<0 || Math.min(a[1],b[1],c[1])>500)continue;
    context.beginPath();context.moveTo(a[0],a[1]);context.lineTo(b[0],b[1]);context.lineTo(c[0],c[1]);context.closePath();context.fillStyle=face.color;context.strokeStyle=face.color;context.fill();context.stroke();
   }
   context.globalAlpha=1;canvas.dataset.renderer='canvas-fallback';canvas.dataset.renderMs=(performance.now()-began).toFixed(2);
  };
  // Software-only fallback reduces display detail during movement, refining after it stops.
  draw(coarse);const timer=setTimeout(()=>draw(faces),160);return()=>clearTimeout(timer);
 },[mesh,faces,coarse,maxAbs,project,gpu]);
 return <foreignObject x="0" y="0" width="880" height="500" pointerEvents="none"><canvas key={gpu?'gpu':'software'} ref={ref} data-terrain-canvas="true" aria-hidden="true" style={{width:'100%',height:'100%',display:'block'}} /></foreignObject>;
}
export default memo(TerrainCanvas);
