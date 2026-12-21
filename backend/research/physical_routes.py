"""Additive Admin source ingestion and observable physical products, separate from active catalog."""
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from research.routes import load,store,core,require_admin,append_record
from adapters.physical_observations import PhysicalScope,RadarScope,fetch_gnss,fetch_radar,fetch_usgs_event
from engine.elastic_dislocation import Origin,FaultPatch,published_prediction,estimate_gnss_steps,invert_physical

router=APIRouter(prefix='/api')

def summary():
    gnss=load('physical_gnss',{});event=load('physical_usgs',{});radar=load('physical_radar',{})
    return {'gnss':{k:v for k,v in gnss.items() if k not in ['stations','velocity_inventory']},
            'stations':[{k:v for k,v in s.items() if k!='samples'} for s in gnss.get('stations',[])],
            'usgs':{k:v for k,v in event.items() if k not in ['fault_model','phases']},
            'fault_model':{k:v for k,v in (event.get('fault_model') or {}).items() if k not in ['patches','fsp']},
            'fault_patch_count':len((event.get('fault_model') or {}).get('patches',[])),
            'phases':{k:v for k,v in (event.get('phases') or {}).items() if k!='picks'},
            'radar':{k:v for k,v in radar.items() if k!='features'},'prediction':load('physical_prediction',{}),
            'independent_inversion':load('physical_inversion_summary',{}),'source_changes_require_admin':True}

@router.get('/physical/status')
def status():return summary()

@router.get('/physical/gnss/{station_id}')
def station(station_id:str):
    result=next((s for s in load('physical_gnss',{}).get('stations',[]) if s['id']==station_id),None)
    if not result:raise HTTPException(404,'GNSS station not imported')
    return result

@router.get('/physical/fault-model')
def fault_model():return load('physical_usgs',{}).get('fault_model') or {'status':'not_imported'}

@router.get('/physical/phases')
def phases():return load('physical_usgs',{}).get('phases') or {'status':'not_imported'}

@router.get('/physical/radar')
def radar():return load('physical_radar',{})

@router.post('/admin/physical/gnss/sync',dependencies=[Depends(require_admin)])
def sync_gnss(body:PhysicalScope):
    try:data=fetch_gnss(body)
    except Exception:raise HTTPException(502,'GNSS unavailable or invalid; previous snapshot retained') from None
    with core().lock:
        store('physical_gnss',data)
        store('geodetic_provider_unr_midas',data['velocity_inventory'])
        store('physical_prediction',{'status':'source_changed_recalculation_required'})
        store('physical_inversion_summary',{'status':'source_changed_new_inversion_required'})
    return summary()

class EventRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    event_id:str=Field(pattern=r'^[a-z]{2}[a-zA-Z0-9]{3,25}$')

@router.post('/admin/physical/usgs/sync',dependencies=[Depends(require_admin)])
def sync_usgs(body:EventRequest):
    try:data=fetch_usgs_event(body.event_id)
    except Exception:raise HTTPException(502,'USGS physical products unavailable or invalid; previous snapshot retained') from None
    with core().lock:
        store('physical_usgs',data)
        store('physical_prediction',{'status':'source_changed_recalculation_required'})
        store('physical_inversion_summary',{'status':'source_changed_new_inversion_required'})
    return summary()

@router.post('/admin/physical/radar/sync',dependencies=[Depends(require_admin)])
def sync_radar(body:RadarScope):
    try:data=fetch_radar(body)
    except Exception:raise HTTPException(502,'ASF catalog unavailable or invalid; previous snapshot retained') from None
    with core().lock:store('physical_radar',data)
    return summary()

class ForwardRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    poisson_ratio:float=Field(default=.25,gt=0,lt=.5)

@router.post('/admin/physical/forward',dependencies=[Depends(require_admin)])
def forward(body:ForwardRequest):
    try:data=published_prediction(load('physical_usgs',{}),load('physical_gnss',{}),body.poisson_ratio)
    except ValueError as e:raise HTTPException(422,str(e)) from None
    data['created_at']=datetime.now(timezone.utc).isoformat()
    with core().lock:store('physical_prediction',data)
    return data

class InversionRequest(ForwardRequest):
    origin:Origin
    patches:list[FaultPatch]=Field(min_length=1,max_length=100)
    regularization:float=Field(default=0,ge=0,le=100000)
    window_days:int=Field(default=7,ge=1,le=30)

@router.post('/admin/physical/invert-gnss',dependencies=[Depends(require_admin)])
def invert(body:InversionRequest):
    event=load('physical_usgs',{}).get('event')
    if not event:raise HTTPException(422,'Import the corresponding USGS event first')
    observations=estimate_gnss_steps(load('physical_gnss',{}),event['timestamp'],body.window_days)
    try:data=invert_physical(body.origin,body.patches,observations['stations'],body.poisson_ratio,body.regularization)
    except ValueError as e:raise HTTPException(422,{'message':str(e),'coverage':observations['excluded']}) from None
    data.update(provenance={'request':body.model_dump(),'observations':observations},event_id=load('physical_usgs',{})['event_id'],created_at=datetime.now(timezone.utc).isoformat())
    with core().lock:
        saved=append_record('physical_inversion_',data)
        store('physical_inversion_summary',{k:v for k,v in saved.items() if k not in ['green_mm_per_meter','resolution_matrix','provenance']})
    return saved
