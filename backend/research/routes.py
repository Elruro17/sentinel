"""Additive research API: source writes/model assumptions remain Admin-only."""
import json
import math
from datetime import datetime,timezone
from hashlib import sha256
from uuid import uuid4,UUID
import h3
from fastapi import APIRouter,Depends,HTTPException,Query
from pydantic import BaseModel,Field,ConfigDict,model_validator
from sqlalchemy import select
from fastapi.security import HTTPBearer,HTTPAuthorizationCredentials

def core():
 import main
 return main

def require_admin(credentials:HTTPAuthorizationCredentials=Depends(HTTPBearer(auto_error=False))):
 return core().admin(credentials)
from research.exposure import SOURCES,fetch_population,fetch_facilities,population_geojson,context_at
from research.forecasting import ForecastScope,issue_forecast,evaluate_forecast
from research.inversion import SlipInput,invert_slip
router=APIRouter(prefix='/api')

def load(key,default=None):
 with core().Session() as session:
  row=session.get(core().Setting,key);return json.loads(row.value) if row else default

def store(key,data):
 with core().Session() as session:
  session.merge(core().Setting(key=key,value=json.dumps(data,allow_nan=False)));session.commit()

def catalog(source=None):
 with core().Session() as session:
  return [{c.name:getattr(e,c.name) for c in core().Event.__table__.columns} for e in session.scalars(select(core().Event).where(core().Event.source_id==(source or core().active_source()))).all()]

def append_record(prefix,data):
 data['id']=str(uuid4());store(prefix+data['id'],data);return data

def record(prefix,identity):
 try:key=str(UUID(identity))
 except ValueError:raise HTTPException(404,'Record not found') from None
 result=load(prefix+key)
 if result is None:raise HTTPException(404,'Record not found')
 return result

@router.get('/research/status')
def status():
 population=load('population_snapshot',{});facilities=load('infrastructure_snapshot',{});records=catalog()
 return {'population':{k:v for k,v in population.items() if k!='cells'},'population_cells':len(population.get('cells',[])),
 'infrastructure':{k:v for k,v in facilities.items() if k not in ('features','type')},'facility_count':len(facilities.get('features',[])),
 'population_sources':SOURCES,'quality':{'catalog_count':len(records),'horizontal_errors_known':sum(e.get('horizontal_error_km') is not None for e in records),'depth_errors_known':sum(e.get('depth_error_km') is not None for e in records)},
 'inversion':{'solver':'weighted_linear_slip','observations_configured':load('latest_slip_id') is not None,'requires':['GNSS displacement and standard errors','physical Green matrix from fault geometry/elastic model','reference frame and epoch'],'operator_generator_available':True,'physical_operator_endpoint':'/api/admin/physical/invert-gnss','independent_observed_fit_available':load('physical_inversion_summary',{}).get('status')=='experimental_generated_elastic_operator'},
 'forecast_workflow':{'available':True,'validation':'experimental_unvalidated','alerts_enabled':False,'automatic_adjustment':False,'automatic_evaluation_after_ingestion':True}}

@router.get('/exposure/layers')
def layers():
 return {'population':population_geojson(load('population_snapshot',{})), 'infrastructure':load('infrastructure_snapshot',{'type':'FeatureCollection','features':[]})}

@router.get('/exposure/context')
def context(latitude:float=Query(ge=-90,le=90,allow_inf_nan=False),longitude:float=Query(ge=-180,le=180,allow_inf_nan=False),radius_km:float=Query(default=50,gt=0,le=250,allow_inf_nan=False)):
 return context_at(load('population_snapshot',{}),load('infrastructure_snapshot',{}),latitude,longitude,radius_km)

class PopulationSelection(BaseModel):
 model_config=ConfigDict(extra='forbid')
 source:str
@router.post('/admin/exposure/population/sync',dependencies=[Depends(require_admin)])
def population_sync(body:PopulationSelection):
 if body.source not in SOURCES or body.source=='custom_h3':raise HTTPException(422,'Choose a registered downloadable source')
 try:result=fetch_population(body.source)
 except Exception:raise HTTPException(502,'Population provider unavailable or invalid; previous dataset retained') from None
 with core().lock:store('population_snapshot',result)
 return {k:v for k,v in result.items() if k!='cells'}

class PopulationCell(BaseModel):
 model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
 cell:str
 population:float|None=Field(ge=0)
 @model_validator(mode='after')
 def valid_cell(self):
  if not h3.is_valid_cell(self.cell) or h3.get_resolution(self.cell)!=6:raise ValueError('Use valid H3 resolution 6 cells')
  return self
class PopulationImport(BaseModel):
 model_config=ConfigDict(extra='forbid')
 year:int=Field(ge=1900,le=2100)
 reference:str=Field(min_length=5,max_length=1000)
 license:str=Field(min_length=3,max_length=200)
 cells:list[PopulationCell]=Field(min_length=1,max_length=20000)
 @model_validator(mode='after')
 def unique_cells(self):
  if len({c.cell for c in self.cells})!=len(self.cells):raise ValueError('Duplicate population cells')
  return self
@router.put('/admin/exposure/population/import',dependencies=[Depends(require_admin)])
def import_population(body:PopulationImport):
 cells=[c.model_dump() for c in body.cells];result={'source':'custom_h3','metadata':{'name':'Admin population dataset','year':body.year,'reference':body.reference,'license':body.license,'units':'people_per_cell','nodata_semantics':'null means unavailable'},'cells':cells,'h3_resolution':6,
 'total_known_population':math.fsum(c['population'] or 0 for c in cells),'sha256':sha256(body.model_dump_json().encode()).hexdigest(),'retrieved_at':datetime.now(timezone.utc).isoformat()}
 with core().lock:store('population_snapshot',result)
 return {'status':'imported','cells':len(cells)}

class InfrastructureSelection(BaseModel):
 model_config=ConfigDict(extra='forbid')
 provider:str=Field(default='geofabrik',pattern='^(geofabrik|overpass)$')

@router.post('/admin/exposure/infrastructure/sync',dependencies=[Depends(require_admin)])
def infrastructure_sync(body:InfrastructureSelection|None=None):
 try:result=fetch_facilities(body.provider if body else 'geofabrik')
 except Exception:raise HTTPException(502,'Infrastructure provider unavailable; previous snapshot retained') from None
 with core().lock:store('infrastructure_snapshot',result)
 return {'count':len(result['features']),'retrieved_at':result['retrieved_at']}

@router.post('/admin/research/forecasts',dependencies=[Depends(require_admin)])
def issue(body:ForecastScope):
 source=core().active_source()
 try:data=issue_forecast(catalog(source),body,datetime.now(timezone.utc))
 except ValueError as error:raise HTTPException(422,str(error)) from None
 data['source']=source
 return append_record('research_forecast_',data)

@router.get('/research/forecasts')
def list_forecasts():
 with core().Session() as session:
  forecasts=[json.loads(r.value) for r in session.scalars(select(core().Setting).where(core().Setting.key.like('research_forecast_%'))).all()]
 return {'forecasts':[{k:v for k,v in f.items() if k!='training_snapshot'} for f in sorted(forecasts,key=lambda f:f['issued_at'],reverse=True)[:50]],'validated_forecast':False}

@router.get('/research/forecasts/{identity}')
def get_forecast(identity:str):return record('research_forecast_',identity)

@router.post('/research/forecasts/{identity}/evaluate')
def evaluate(identity:str):
 forecast=record('research_forecast_',identity)
 if forecast['source']!=core().active_source():raise HTTPException(409,'Restore the original source and synchronize observations before evaluating')
 end=datetime.fromisoformat(forecast['target_end'])
 last=core().health.get('last_success')
 if datetime.now(timezone.utc)>=end and (not last or datetime.fromisoformat(last)<end):raise HTTPException(409,'Successful source ingestion after target closure is required')
 try:data=evaluate_forecast(forecast,catalog(forecast['source']),datetime.now(timezone.utc))
 except ValueError as error:raise HTTPException(409,str(error)) from None
 data['forecast_id']=forecast['id'];data['observational_coverage_status']='provisional_feed_completeness_not_verified';return append_record('research_evaluation_',data)

@router.get('/research/evaluations')
def evaluations():
 with core().Session() as session:records=[json.loads(r.value) for r in session.scalars(select(core().Setting).where(core().Setting.key.like('research_evaluation_%'))).all()]
 return {'evaluations':[{k:v for k,v in r.items() if k!='observation_snapshot'} for r in sorted(records,key=lambda r:r['evaluated_at'],reverse=True)[:50]]}

@router.post('/admin/research/slip-inversions',dependencies=[Depends(require_admin)])
def invert(body:SlipInput):
 try:data=invert_slip(body)
 except ValueError as error:raise HTTPException(422,str(error)) from None
 data['created_at']=datetime.now(timezone.utc).isoformat();result=append_record('slip_inversion_',data);store('latest_slip_id',result['id']);return result

@router.get('/research/slip-inversions/latest')
def latest_slip():
 identity=load('latest_slip_id');return record('slip_inversion_',identity) if identity else {'status':'physical_inputs_missing'}

class AdjustmentReview(BaseModel):
 model_config=ConfigDict(extra='forbid')
 evaluation_id:str
 decision:str=Field(pattern='^(request_more_evidence|reject|approve_future_trial)$')
 rationale:str=Field(min_length=10,max_length=2000)
@router.post('/admin/research/adjustment-reviews',dependencies=[Depends(require_admin)])
def review_adjustment(body:AdjustmentReview):
 evaluation=record('research_evaluation_',body.evaluation_id)
 return append_record('research_review_',dict(body.model_dump(),forecast_id=evaluation['forecast_id'],created_at=datetime.now(timezone.utc).isoformat(),
  parameter_changes_applied=False,interpretation='review_only_new_trial_requires_new_Admin_forecast'))

@router.get('/research/adjustment-reviews')
def reviews():
 with core().Session() as session:result=[json.loads(r.value) for r in session.scalars(select(core().Setting).where(core().Setting.key.like('research_review_%'))).all()]
 return {'reviews':sorted(result,key=lambda r:r['created_at'],reverse=True)[:50]}

class FacilityPoint(BaseModel):
 model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
 id:str=Field(min_length=1,max_length=150)
 name:str=Field(min_length=1,max_length=300)
 latitude:float=Field(ge=-90,le=90)
 longitude:float=Field(ge=-180,le=180)
 kind:str=Field(pattern='^(hospital|clinic|fire_station|police|emergency_station)$')
class FacilityImport(BaseModel):
 model_config=ConfigDict(extra='forbid')
 source:str=Field(min_length=3,max_length=200)
 reference:str=Field(min_length=5,max_length=1000)
 license:str=Field(min_length=3,max_length=200)
 snapshot_at:str
 facilities:list[FacilityPoint]=Field(min_length=1,max_length=20000)
 @model_validator(mode='after')
 def dated_and_unique(self):
  date=datetime.fromisoformat(self.snapshot_at)
  if date.tzinfo is None or date>datetime.now(timezone.utc):raise ValueError('Use an aware, nonfuture snapshot date')
  if len({f.id for f in self.facilities})!=len(self.facilities):raise ValueError('Duplicate facility IDs')
  return self
@router.put('/admin/exposure/infrastructure/import',dependencies=[Depends(require_admin)])
def import_facilities(body:FacilityImport):
 features=[{'type':'Feature','geometry':{'type':'Point','coordinates':[f.longitude,f.latitude]},'properties':{'id':f.id,'name':f.name,'kind':f.kind,'source':body.source,'officially_verified':False}} for f in body.facilities]
 snapshot={'type':'FeatureCollection','features':features,'source':body.source,'reference':body.reference,'license':body.license,'snapshot_at':body.snapshot_at,'retrieved_at':datetime.now(timezone.utc).isoformat(),'coverage':'Admin_supplied_inventory_not_independently_verified'}
 with core().lock:store('infrastructure_snapshot',snapshot)
 return {'count':len(features),'status':'imported'}


def evaluate_due_forecasts():
 """After successful ingestion, score each matured active-source trial once."""
 with core().Session() as session:
  forecasts=[json.loads(r.value) for r in session.scalars(select(core().Setting).where(core().Setting.key.like('research_forecast_%'))).all()]
  evaluated={json.loads(r.value).get('forecast_id') for r in session.scalars(select(core().Setting).where(core().Setting.key.like('research_evaluation_%'))).all()}
 count=0;now=datetime.now(timezone.utc)
 for forecast in forecasts:
  if forecast['id'] in evaluated or forecast['source']!=core().active_source() or datetime.fromisoformat(forecast['target_end'])>now:continue
  evaluate(forecast['id']);count+=1
 return count
