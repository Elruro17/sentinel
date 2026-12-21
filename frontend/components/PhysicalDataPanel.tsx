"use client";
import {useCallback,useEffect,useState} from "react";
type Station={id:string;latitude:number;longitude:number;sample_count:number;start:string;end:string;age_days:number;source:string;station_page:string};
type Sample={timestamp:string;relative_enu_mm:number[];sigma_enu_mm:number[]};
type PhysicalState={stations:Station[];fault_patch_count:number;usgs:{event_id?:string;event_url?:string;event?:{magnitude:number;timestamp:string};location_uncertainty?:Record<string,string|null>};
  fault_model:{properties?:Record<string,string>;physical_context?:{published_input_counts:Record<string,number>;velocity_layers:unknown[]}};phases:{pick_count?:number;arrival_count?:number};radar:{count?:number;displacement_available?:boolean};
  prediction:{status?:string;station_predictions?:{id:string;predicted_enu_mm:number[];post_event_series_available:boolean}[]}};
export default function PhysicalDataPanel({english,token}:{english:boolean;token:string}){
 const t=(es:string,en:string)=>english?en:es;
 const [data,setData]=useState<PhysicalState|null>(null),[source,setSource]=useState('gnss'),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
 const [stationId,setStationId]=useState(''),[series,setSeries]=useState<{samples:Sample[];baseline_epoch:string}|null>(null);
 const [eventId,setEventId]=useState('us6000u18k'),[latitude,setLatitude]=useState(7.65),[longitude,setLongitude]=useState(-80.55);
 const [start,setStart]=useState('2026-09-01'),[end,setEnd]=useState('2026-10-12'),[physicalInput,setPhysicalInput]=useState('');
 const load=useCallback(async()=>{try{const r=await fetch('/api/physical/status');if(!r.ok)throw Error();setData(await r.json());}catch{setMessage(t('Datos físicos no disponibles.','Physical data unavailable.'));}},[english]);
 useEffect(()=>{load();const timer=setInterval(load,60000);return()=>clearInterval(timer);},[load]);
 useEffect(()=>{if(!stationId){setSeries(null);return;}const c=new AbortController();setSeries(null);fetch(`/api/physical/gnss/${encodeURIComponent(stationId)}`,{signal:c.signal}).then(r=>r.ok?r.json():null).then(setSeries).catch(()=>{});return()=>c.abort();},[stationId,data]);
 const date=(value:string)=>new Intl.DateTimeFormat(english?'en-US':'es-PA',{timeZone:'UTC',dateStyle:'medium'}).format(new Date(value));
 async function run(path:string,body:unknown){
  setBusy(true);setMessage(t('Descargando o calculando…','Downloading or calculating…'));
  try{const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json',Authorization:`Bearer ${token}`},body:JSON.stringify(body)});const d=await r.json();
   if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:d.detail?.message||t('Revisa fechas, geometría y datos disponibles.','Check dates, geometry and available data.'));
   await load();setMessage(t('Datos guardados con procedencia.','Data saved with provenance.'));
  }catch(e){setMessage(e instanceof Error?e.message:'Error');}finally{setBusy(false);}
 }
 const samples=series?.samples||[];
 const max=Math.max(1,...samples.flatMap(s=>s.relative_enu_mm.map(Math.abs)));
 const first=samples.length?Date.parse(samples[0].timestamp):0,last=samples.length?Date.parse(samples[samples.length-1].timestamp):1;
 return <section className="research-panel" aria-label={t('Datos físicos e inversión','Physical data and inversion')}>
  <div className="eyebrow">PHYSICAL OBSERVATIONS / FAULT INVERSION</div>
  <h3>{t('Mediciones y geometría de ruptura.','Measurements and rupture geometry.')}</h3>
  <p>{t('GNSS mide posiciones del terreno; USGS aporta productos sísmicos y un modelo de ruptura publicado. Las imágenes SAR requieren procesamiento para obtener desplazamiento InSAR.','GNSS measures ground positions; USGS provides seismic products and a published rupture model. SAR scenes require processing to obtain InSAR displacement.')}</p>
  <div className="research-grid">
   <article><strong>GNSS · NGL IGS20</strong><p>{data?.stations.length??'…'} {t('series importadas con covarianza E/N/U','imported series with E/N/U covariance')}</p><a href="https://geodesy.unr.edu/PlugNPlayPortal.php" target="_blank" rel="noopener noreferrer">Nevada Geodetic Laboratory</a></article>
   <article><strong>USGS · ComCat</strong><p>{data?.usgs.event_id||t('Sin importar','Not imported')} · {data?.fault_patch_count??0} {t('subfallas publicadas','published subfaults')} · {data?.phases.pick_count??0} {t('lecturas de llegada','arrival picks')}</p>{data?.usgs.event_url&&<a href={data.usgs.event_url} target="_blank" rel="noopener noreferrer">{t('Evento y productos originales','Original event and products')}</a>}</article>
   <article><strong>Sentinel‑1 · ASF</strong><p>{data?.radar.count??0} {t('escenas SAR en la consulta; aún sin desplazamiento InSAR procesado.','SAR scenes in the query; no processed InSAR displacement yet.')}</p><a href="/api/physical/radar" target="_blank">{t('Fechas, órbitas y cobertura','Dates, orbits and coverage')}</a></article>
  </div>
  <label>{t('Explorar fuente física','Explore physical source')}<select value={source} onChange={e=>setSource(e.target.value)}><option value="gnss">GNSS · NGL</option><option value="usgs">USGS · ComCat</option><option value="radar">Sentinel‑1 · ASF</option></select></label>
  {source==='gnss'&&<>
   <p>{t('Estas posiciones históricas no son una medida del deslizamiento del sismo. Para ajustarlo hacen falta épocas antes y después del evento, además de corregir tendencia, ruido y cambios de equipo.','Historical positions are not earthquake-slip measurements. Fitting requires pre/post-event epochs and correction of trends, noise and equipment changes.')}</p>
   <label>{t('Serie de estación','Station series')}<select value={stationId} onChange={e=>setStationId(e.target.value)}><option value="">{t('Selecciona estación','Select station')}</option>{data?.stations.map(s=><option key={s.id}>{s.id}</option>)}</select></label>
   <div className="research-grid">{data?.stations.map(s=><article key={s.id}><strong>{s.id}</strong><p>{s.latitude.toFixed(4)}°, {s.longitude.toFixed(4)}° · {s.sample_count} {t('épocas','epochs')}</p><p>{date(s.start)} → {date(s.end)} UTC · {s.age_days} {t('días desde último dato','days since last epoch')}</p><a href={s.station_page} target="_blank" rel="noopener noreferrer">{t('Estación original','Original station')}</a> · <a href={`/api/physical/gnss/${s.id}`} target="_blank">JSON</a></article>)}</div>
   {samples.length>0&&<figure className="gnss-series"><figcaption>{stationId} · {t('Posición relativa al primer dato mostrado (mm), no desplazamiento coseísmico','Position relative to first displayed epoch (mm), not coseismic displacement')}</figcaption><svg viewBox="0 0 650 200" role="img" aria-label={t('Posición GNSS E/N/U en el tiempo','GNSS E/N/U position over time')}><line x1="25" y1="100" x2="630" y2="100" stroke="#557780"/>{['#67caff','#ffdf68','#c88bff'].map((color,c)=><polyline key={color} points={samples.map(s=>`${25+600*(Date.parse(s.timestamp)-first)/Math.max(1,last-first)},${100-80*s.relative_enu_mm[c]/max}`).join(' ')} fill="none" stroke={color} strokeWidth="1.2"/>)}<text x="25" y="15" fill="#c4e2df">±{max.toFixed(1)} mm</text><text x="25" y="195" fill="#c4e2df">{date(samples[0].timestamp)}</text><text x="500" y="195" fill="#c4e2df">{date(samples[samples.length-1].timestamp)}</text></svg><p><span style={{color:'#67caff'}}>E</span> · <span style={{color:'#ffdf68'}}>N</span> · <span style={{color:'#c88bff'}}>U</span> · IGS20</p></figure>}
  </>}
  {source==='usgs'&&<>
   <p>{t('La ruptura USGS se puede activar en el visor 3D. Es una inversión publicada por USGS, separada de la triangulación de Sentinel y del catálogo IGC activo.','The USGS rupture can be toggled in the 3D viewer. It is a published USGS inversion, separate from Sentinel triangulation and the active IGC catalog.')}</p>
   <p>{t('Errores del origen USGS, sin transferirlos a ubicaciones IGC','USGS origin errors, not assigned to IGC locations')}: H {data?.usgs.location_uncertainty?.horizontal_km??'—'} km · Z {data?.usgs.location_uncertainty?.depth_km??'—'} km.</p>
   <p>{t('Rumbo / buzamiento','Strike / dip')}: {data?.fault_model.properties?.['model-strike']??'—'}° / {data?.fault_model.properties?.['model-dip']??'—'}° · {t('Deslizamiento máximo publicado','Published maximum slip')}: {data?.fault_model.properties?.['maximum-slip']??'—'} m.</p>
   <p>{t("Datos usados por USGS", "USGS input data")}: {Object.entries(data?.fault_model.physical_context?.published_input_counts||{}).map(([k,v])=>`${k}: ${v}`).join(" · ")} · {data?.fault_model.physical_context?.velocity_layers.length??0} {t("capas del modelo de velocidades publicado (no las bandas de visualización).", "published velocity-model layers (separate from visualization bands).")}</p>
   <a href="/api/physical/fault-model" target="_blank">{t('Geometría y deslizamiento JSON','Geometry and slip JSON')}</a> · <a href="/api/physical/phases" target="_blank">{t('Fases y códigos de estaciones; ondas aún sin descargar','Phases and station codes; waveforms not yet downloaded')}</a>
  </>}
  <fieldset disabled={!token||busy}><legend>{t('Actualizar fuente · solo Admin','Update source · Admin only')}</legend>
   {source!=='usgs'&&<div className="research-grid"><label>{t('Latitud','Latitude')}<input type="number" min="-90" max="90" step=".01" value={latitude} onChange={e=>setLatitude(Number(e.target.value))}/></label><label>{t('Longitud','Longitude')}<input type="number" min="-180" max="180" step=".01" value={longitude} onChange={e=>setLongitude(Number(e.target.value))}/></label></div>}
   {source==='usgs'&&<label>ComCat ID<input value={eventId} onChange={e=>setEventId(e.target.value)}/></label>}
   {source==='radar'&&<div className="research-grid"><label>{t('Desde (UTC)','From (UTC)')}<input type="date" value={start} onChange={e=>setStart(e.target.value)}/></label><label>{t('Hasta (UTC)','Until (UTC)')}<input type="date" value={end} onChange={e=>setEnd(e.target.value)}/></label></div>}
   <button onClick={()=>run(`/api/admin/physical/${source}/sync`,source==='usgs'?{event_id:eventId}:source==='radar'?{latitude,longitude,start:`${start}T00:00:00Z`,end:`${end}T00:00:00Z`}:{latitude,longitude,radius_km:250,history_days:365,station_limit:8})}>{t('Descargar datos públicos','Download public data')}</button>
  </fieldset>
  <details><summary>{t('De la falla al movimiento superficial · cálculo físico','From fault slip to surface movement · physical calculation')}</summary>
   <p>{t('Semiespacio elástico cutde: predice E/N/U en las estaciones usando el deslizamiento USGS publicado y ν=0.25. Es un escenario de respuesta, no una comparación con mediciones posteriores.','Elastic cutde half-space: predicts station E/N/U using published USGS slip and ν=0.25. This is a response scenario, not a post-event measurement fit.')}</p>
   <button disabled={!token||busy} onClick={()=>run('/api/admin/physical/forward',{poisson_ratio:.25})}>{t('Calcular respuesta · Admin','Calculate response · Admin')}</button>
   {data?.prediction.station_predictions?.map(s=><p key={s.id}>{s.id} · E/N/U: {s.predicted_enu_mm.map(v=>v.toFixed(1)).join(' / ')} mm · {s.post_event_series_available?t('Hay épocas posteriores; revisar cobertura antes de ajustar.','Post-event epochs exist; check coverage before fitting.'):t('Faltan épocas GNSS posteriores para comparar.','Post-event GNSS epochs missing for comparison.')}</p>)}
  </details>
  <details><summary>{t('Ajustar deslizamiento con GNSS · Admin','Fit slip with GNSS · Admin')}</summary><p>{t('JSON: origin, patches (id, cuatro corners_lon_lat_depth_km y rake_deg), poisson_ratio, regularization, window_days. El operador se genera desde la geometría. Rechaza datos sin cobertura antes/después o modelos con más incógnitas que información independiente.','JSON: origin, patches (id, four corners_lon_lat_depth_km and rake_deg), poisson_ratio, regularization, window_days. The operator is generated from geometry. Missing pre/post coverage or insufficient independent constraints reject the fit.')}</p><textarea rows={6} value={physicalInput} disabled={!token||busy} onChange={e=>setPhysicalInput(e.target.value)} aria-label={t('Geometría para inversión GNSS (JSON)','GNSS inversion geometry (JSON)')}/><button disabled={!token||busy||!physicalInput.trim()} onClick={()=>{try{run('/api/admin/physical/invert-gnss',JSON.parse(physicalInput));}catch{setMessage(t('JSON inválido.','Invalid JSON.'));}}}>{t('Validar y ajustar','Validate and fit')}</button></details>
  {message&&<p role="status">{message}</p>}
 </section>;
}
