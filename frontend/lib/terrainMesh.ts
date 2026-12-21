/** Regional DEM sampling in the same azimuthal-equidistant frame as hypocenters. */
export type Origin = {latitude:number;longitude:number};
export type TerrainMesh = {vertices:[number,number,number][];triangles:number[][];columns:number;rows:number;low:number[];high:number[];maxElevation:number;spacingKm:number;tileZoom:number};
const R=6371.0088, rad=Math.PI/180;
export function geographicToLocal(lon:number,lat:number,origin:Origin):[number,number]{
  const p=lat*rad,c=origin.latitude*rad,d=(lon-origin.longitude)*rad;
  const angle=Math.acos(Math.max(-1,Math.min(1,Math.sin(c)*Math.sin(p)+Math.cos(c)*Math.cos(p)*Math.cos(d))));
  const f=Math.abs(angle)<1e-10?1:angle/Math.sin(angle);
  return [R*f*Math.cos(p)*Math.sin(d),R*f*(Math.cos(c)*Math.sin(p)-Math.sin(c)*Math.cos(p)*Math.cos(d))];
}
export function localToGeographic(east:number,north:number,origin:Origin):[number,number] {
  const rho=Math.hypot(east,north),c=rho/R,p=origin.latitude*rad;
  if(rho<1e-9)return [origin.longitude,origin.latitude];
  return [origin.longitude+Math.atan2(east*Math.sin(c),rho*Math.cos(p)*Math.cos(c)-north*Math.sin(p)*Math.sin(c))/rad,
    Math.asin(Math.cos(c)*Math.sin(p)+north*Math.sin(c)*Math.cos(p)/rho)/rad];
}
export function terrariumHeight(r:number,g:number,b:number){return r*256+g+b/256-32768;}
function tilePoint(lon:number,lat:number,z:number){const n=2**z;return [(lon+180)/360*n,(1-Math.asinh(Math.tan(Math.max(-85,Math.min(85,lat))*rad))/Math.PI)/2*n];}
const cache=new Map<string,Uint8ClampedArray>();
async function tile(z:number,x:number,y:number,signal:AbortSignal){
  const key=`${z}/${x}/${y}`;if(cache.has(key))return cache.get(key)!;
  const response=await fetch(`https://s3.amazonaws.com/elevation-tiles-prod/terrarium/${key}.png`,{signal:AbortSignal.any([signal,AbortSignal.timeout(20000)])});
  if(!response.ok)throw Error('DEM unavailable');
  const bitmap=await createImageBitmap(await response.blob());
  const canvas=document.createElement('canvas');canvas.width=canvas.height=256;
  const context=canvas.getContext('2d',{willReadFrequently:true});if(!context)throw Error('DEM decoding unavailable');
  context.drawImage(bitmap,0,0,256,256);bitmap.close();
  const pixels=context.getImageData(0,0,256,256).data;
  if(cache.size>=64)cache.delete(cache.keys().next().value!);cache.set(key,pixels);return pixels;
}
export async function loadTerrain(origin:Origin,low:number[],high:number[],signal:AbortSignal):Promise<TerrainMesh>{
  const columns=97,rows=73;
  const samples=Array.from({length:columns*rows},(_,i)=>{
    const east=low[0]+(high[0]-low[0])*(i%columns)/(columns-1),north=low[1]+(high[1]-low[1])*Math.floor(i/columns)/(rows-1);
    return {east,north,ll:localToGeographic(east,north,origin)};
  });
  let z=10;
  const keysAt=(zoom:number)=>new Set(samples.map(s=>{const p=tilePoint(...s.ll,zoom);return `${Math.floor(p[0])}/${Math.floor(p[1])}`;}));
  while(z>0 && keysAt(z).size>16)z--;
  const keys=[...keysAt(z)],pixels=new Map<string,Uint8ClampedArray>();
  await Promise.all(keys.map(async key=>{const [x,y]=key.split('/').map(Number);pixels.set(key,await tile(z,x,y,signal));}));
  let maxElevation=0;
  const vertices=samples.map(s=>{
    const [x,y]=tilePoint(...s.ll,z),data=pixels.get(`${Math.floor(x)}/${Math.floor(y)}`)!;
    const index=(Math.min(255,Math.floor((y%1)*256))*256+Math.min(255,Math.floor((x%1)*256)))*4;
    if(!data[index+3])throw Error('DEM coverage missing');
    const height=Math.max(0,terrariumHeight(data[index],data[index+1],data[index+2]));
    maxElevation=Math.max(maxElevation,height);
    // Land elevation is upward; the ocean remains at the sea-level datum.
    return [s.east,s.north,-height/1000] as [number,number,number];
  });
  const triangles:number[][]=[];
  for(let y=0;y<rows-1;y++)for(let x=0;x<columns-1;x++){const a=y*columns+x;triangles.push([a,a+1,a+columns],[a+1,a+columns+1,a+columns]);}
  return {vertices,triangles,columns,rows,low:[...low],high:[...high],maxElevation,tileZoom:z,spacingKm:Math.max((high[0]-low[0])/(columns-1),(high[1]-low[1])/(rows-1))};
}
export function terrainDepth(mesh:TerrainMesh|null,east:number,north:number){
  if(!mesh || east<mesh.low[0]||east>mesh.high[0]||north<mesh.low[1]||north>mesh.high[1])return 0;
  const x=(east-mesh.low[0])/(mesh.high[0]-mesh.low[0])*(mesh.columns-1),y=(north-mesh.low[1])/(mesh.high[1]-mesh.low[1])*(mesh.rows-1);
  const a=Math.min(mesh.columns-2,Math.floor(x)),b=Math.min(mesh.rows-2,Math.floor(y)),u=x-a,v=y-b;
  const d=(dx:number,dy:number)=>mesh.vertices[(b+dy)*mesh.columns+a+dx][2];
  return d(0,0)*(1-u)*(1-v)+d(1,0)*u*(1-v)+d(0,1)*(1-u)*v+d(1,1)*u*v;
}
/** Continuous hypsometric tint avoids categorical stripes between adjacent DEM cells. */
export function terrainColor(height:number){
 const stops=[[0,57,96,81],[500,100,128,94],[1500,153,155,120],[3000,198,183,156]];
 const h=Math.max(0,Math.min(3000,height));
 const i=stops.findIndex((v,j)=>j<stops.length-1 && h<=stops[j+1][0]);
 const a=stops[Math.max(0,i)],b=stops[Math.max(0,i)+1],u=(h-a[0])/(b[0]-a[0]);
 return `rgb(${[1,2,3].map(j=>Math.round(a[j]+(b[j]-a[j])*u)).join(',')})`;
}

/** Illumination from physical DEM slope; camera exaggeration never changes elevation samples. */
export function terrainFaceColor(vertices:[number,number,number][]){
 const [a,b,c]=vertices;
 const u=[b[0]-a[0],b[1]-a[1],a[2]-b[2]],v=[c[0]-a[0],c[1]-a[1],a[2]-c[2]];
 const n=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];
 if(n[2]<0)for(let i=0;i<3;i++)n[i]*=-1;
 const length=Math.hypot(...n)||1;
 const illumination=.55+.45*Math.max(0,(-.5*n[0]+.5*n[1]+Math.SQRT1_2*n[2])/length);
 const base=terrainColor(-vertices.reduce((s,p)=>s+p[2],0)/3*1000).match(/\d+/g)!.map(Number);
 return `rgb(${base.map(c=>Math.round(c*illumination)).join(',')})`;
}
