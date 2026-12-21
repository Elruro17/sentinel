from datetime import datetime,timedelta,timezone
import math
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from fastapi.testclient import TestClient
from main import app,Session,Setting
from research.exposure import aggregate_raster,population_geojson,context_at
from research.forecasting import ForecastScope,issue_forecast,evaluate_forecast
from research.inversion import SlipInput,invert_slip


def test_population_conservation_nodata_shared_query(tmp_path):
 path=tmp_path/'counts.tif';values=np.array([[10,20],[-9999,0]],dtype='float32')
 with rasterio.open(path,'w',driver='GTiff',width=2,height=2,count=1,dtype='float32',crs='EPSG:4326',transform=from_origin(-81,8,.2,.2),nodata=-9999) as dataset:dataset.write(values,1)
 result=aggregate_raster(path)
 assert result['total_known_population']==30
 assert sum(c['nodata_pixels'] for c in result['cells'])==1
 assert any(c['population'] is None for c in result['cells'])
 assert sum(f['properties']['population'] or 0 for f in population_geojson(result)['features'])==30
 nearby=context_at(result,{},7.8,-80.8,100)
 assert nearby['known_population']==30 and nearby['nodata_pixels']==1
 assert context_at(result,{},0,0,1)['known_population'] is None


def test_prospective_forecast_no_future_leakage_and_maturity():
 now=datetime(2026,10,11,tzinfo=timezone.utc)
 past=[dict(id=f'e{i}',timestamp=(now-timedelta(hours=i+1)).isoformat(),latitude=7.6,longitude=-80.6,magnitude=4,depth=8,source_id='igc') for i in range(30)]
 future=dict(past[0],id='future',timestamp=(now+timedelta(hours=1)).isoformat())
 forecast=issue_forecast(past+[future],ForecastScope(latitude=7.6,longitude=-80.6,training_days=2,horizon_hours=24),now)
 assert forecast['model']['parameters']['training_count']==30
 assert 'future' not in {e['id'] for e in forecast['training_snapshot']}
 assert forecast['expected_count']==15
 with pytest.raises(ValueError):evaluate_forecast(forecast,past+[future],now)
 evaluated=evaluate_forecast(forecast,past+[future],now+timedelta(days=1))
 assert evaluated['observed_count']==1 and math.isfinite(evaluated['negative_log_score'])
 assert evaluated['adjustment']['automatic_parameter_change'] is False


def test_physical_slip_solver_and_identifiability():
 body=SlipInput(observation_mm=[2,6,4],sigma_mm=[1,1,1],green_mm_per_meter=[[1,0],[0,2],[1,1]],patch_ids=['a','b'],green_source='synthetic test operator',observation_source='synthetic displacement fixture',reference_frame='IGS20',epoch='test-2026')
 result=invert_slip(body)
 assert np.allclose([p['slip_m'] for p in result['patches']],[14/9,26/9])
 assert not result['asperities_inferred']
 with pytest.raises(ValueError):invert_slip(body.model_copy(update={'green_mm_per_meter':[[1,1],[2,2],[3,3]]}))


def test_research_permissions_and_immutable_review(monkeypatch):
 monkeypatch.setenv('JWT_SECRET_KEY','s'*40);monkeypatch.setenv('ADMIN_DEFAULT_PASSWORD','correct-password')
 client=TestClient(app)
 assert client.get('/api/research/status').status_code==200
 assert client.post('/api/admin/research/forecasts',json={'latitude':7.6,'longitude':-80.6}).status_code==401
 assert client.post('/api/admin/exposure/infrastructure/sync').status_code==401
 headers={'Authorization':'Bearer '+client.post('/api/admin/login',json={'password':'correct-password'}).json()['token']}
 from research.routes import append_record
 evaluation=append_record('research_evaluation_',{'forecast_id':'immutable-id','observed_count':2})
 try:
  body={'evaluation_id':evaluation['id'],'decision':'request_more_evidence','rationale':'More held-out intervals are needed'}
  assert client.post('/api/admin/research/adjustment-reviews',json=body).status_code==401
  result=client.post('/api/admin/research/adjustment-reviews',headers=headers,json=body).json()
  assert not result['parameter_changes_applied']
  with Session() as session:assert 'request_more_evidence' not in session.get(Setting,'research_evaluation_'+evaluation['id']).value
 finally:
  with Session() as session:
   for row in session.query(Setting).filter(Setting.key.like('research_evaluation_%')|Setting.key.like('research_review_%')).all():session.delete(row)
   session.commit()


def test_matured_trial_auto_evaluates_once_after_successful_ingestion(monkeypatch):
 import main
 from research.routes import append_record,evaluate_due_forecasts
 now=datetime.now(timezone.utc);issued=now-timedelta(days=2)
 past=[dict(id=f'fixture{i}',timestamp=(issued-timedelta(hours=i+1)).isoformat(),latitude=7.6,longitude=-80.6,magnitude=4,depth=8,source_id='igc') for i in range(30)]
 forecast=issue_forecast(past,ForecastScope(latitude=7.6,longitude=-80.6,training_days=2,horizon_hours=24),issued)
 forecast['source']='igc';record=append_record('research_forecast_',forecast)
 monkeypatch.setattr(main,'active_source',lambda:'igc')
 monkeypatch.setitem(main.health,'last_success',now.isoformat())
 try:
  assert evaluate_due_forecasts()==1
  assert evaluate_due_forecasts()==0
 finally:
  with Session() as session:
   for row in session.query(Setting).filter(Setting.key.like('research_forecast_%')|Setting.key.like('research_evaluation_%')).all():session.delete(row)
   session.commit()


def test_geofabrik_poi_filter_and_polygon_center(monkeypatch):
 import io,zipfile,shapefile,httpx
 from research.exposure import fetch_geofabrik_facilities
 parts={}
 for stem,kind,polygon in [('gis_osm_pois_free_1','hospital',False),('gis_osm_pois_a_free_1','fire_station',True)]:
  buffers={suffix:io.BytesIO() for suffix in ['shp','shx','dbf']}
  writer=shapefile.Writer(**buffers,shapeType=shapefile.POLYGON if polygon else shapefile.POINT)
  writer.field('osm_id','C');writer.field('fclass','C');writer.field('name','C')
  if polygon:writer.poly([[[-81,7],[-81,7.2],[-80.8,7.2],[-80.8,7],[-81,7]]])
  else:writer.point(-80,8)
  writer.record('1',kind,'Test facility');writer.close()
  for suffix,buffer in buffers.items():parts[stem+'.'+suffix]=buffer.getvalue()
 archive=io.BytesIO()
 with zipfile.ZipFile(archive,'w') as z:
  for name,data in parts.items():z.writestr(name,data)
 real=httpx.Client
 def handle(request):
  assert request.url.host=='download.geofabrik.de'
  return httpx.Response(200,content=archive.getvalue(),headers={'last-modified':'Sat, 10 Oct 2026 00:31:34 GMT'})
 monkeypatch.setattr('research.exposure.httpx.Client',lambda **kw:real(transport=httpx.MockTransport(handle),**kw))
 result=fetch_geofabrik_facilities()
 assert len(result['features'])==2
 assert np.allclose(result['features'][1]['geometry']['coordinates'],[-80.9,7.1])
 assert not result['features'][0]['properties']['officially_verified']
