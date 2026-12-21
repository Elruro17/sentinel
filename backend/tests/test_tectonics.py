import math
from datetime import datetime, timedelta, timezone
import numpy as np
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from adapters.geodesy_adapter import GeodeticSeries, integrate_convergence, parse_midas, parse_euler_poles, euler_velocity
from engine.fault_inversion import seismic_moment_nm, omori_integral, analyze_omori, SequenceWindow, StressScenario, coulomb_hypotheses
from engine.tectonic_profiles import TectonicProfile
from engine.volumetric import model_volume
from main import app, Session, Setting

client = TestClient(app)

def series():
    return dict(source="test observations",reference_frame="IGS20",moving_plate="Cocos",latitude=8,longitude=-80,normal_enu=[1,0,0],observations=[
        dict(timestamp="2024-01-01T00:00:00Z",moving_velocity_mm_year=[10,0,0],reference_velocity_mm_year=[2,0,0]),
        dict(timestamp="2024-12-31T06:00:00Z",moving_velocity_mm_year=[14,0,0],reference_velocity_mm_year=[2,0,0])])

def test_geodesy_integral_units_and_orientation():
    s=GeodeticSeries(**series())
    result=integrate_convergence(s)
    assert result['projected_displacement_mm']==pytest.approx(10)
    assert not result['elastic_strain_available']
    s.normal_enu=(-1,0,0)
    assert integrate_convergence(s)['projected_displacement_mm']==pytest.approx(-10)

@pytest.mark.parametrize('change',['order','naive','normal','nan'])
def test_geodetic_series_rejects_ambiguous_inputs(change):
    body=series()
    if change=='order':body['observations'].reverse()
    if change=='naive':body['observations'][0]['timestamp']='2024-01-01'
    if change=='normal':body['normal_enu']=[2,0,0]
    if change=='nan':body['observations'][0]['moving_velocity_mm_year']=[float('nan'),0,0]
    with pytest.raises(ValidationError):GeodeticSeries(**body)

def test_moment_only_known_mw_and_partial_voxel_coverage():
    assert seismic_moment_nm(4,'mww')==pytest.approx(10**15.05)
    assert seismic_moment_nm(4,'ml') is None
    assert seismic_moment_nm(4,None) is None
    events=[dict(id=str(i),latitude=8,longitude=-80,depth=5,magnitude=4,magnitude_type=m) for i,m in enumerate(['mw',None])]
    volume=model_volume(events,[],profile=TectonicProfile(moment_weighting=True))
    assert volume['voxels'][0]['count']==2
    assert volume['voxels'][0]['moment_event_count']==1
    assert volume['voxels'][0]['moment_nm']==pytest.approx(10**15.05)
    assert volume['voxel_weight']=='seismic_moment_nm'
    assert volume['moment_coverage']['unknown_or_non_mw']==1
    events[0]['magnitude_type']='ml'
    assert model_volume(events,[],profile=TectonicProfile(moment_weighting=True))['voxel_weight']=='observation_count'

@pytest.mark.parametrize('p',[1,1+1e-10,.5,2])
def test_omori_integral_matches_quadrature(p):
    from scipy.integrate import quad
    assert omori_integral(0,10,.05,p)==pytest.approx(quad(lambda t:(t+.05)**(-p),0,10)[0],rel=1e-7)

def test_omori_excludes_foreshocks_future_and_below_completeness():
    origin=datetime(2026,1,1,tzinfo=timezone.utc)
    def event(identity,t,mag=4,lat=8):return dict(id=identity,timestamp=t.isoformat(),magnitude=mag,latitude=lat,longitude=-80)
    window=SequenceWindow(mainshock_id='main',start=origin,end=origin+timedelta(days=2),completeness_magnitude=3,horizon_days=1,latitude=8,longitude=-80,radius_km=50)
    events=[event('main',origin)]+[event(str(i),origin+timedelta(hours=i+1)) for i in range(20)]
    events += [event('before',origin-timedelta(seconds=1)),event('future',origin+timedelta(days=3)),event('low',origin+timedelta(hours=1),2),event('far',origin+timedelta(hours=1),4,20)]
    result=analyze_omori(events,window,TectonicProfile(),origin+timedelta(days=2))
    assert result['sample_count']==20 and result['expected_count_after_window']>0
    assert result['validated_forecast'] is False
    assert analyze_omori(events,window,TectonicProfile(),origin)['status']=='observation_window_in_future'
    assert analyze_omori(events[1:],window,TectonicProfile(),origin+timedelta(days=2))['status']=='mainshock_not_in_catalog'
    assert analyze_omori(events[:4],window,TectonicProfile(),origin+timedelta(days=2))['status']=='insufficient_sequence'

def stress(delta=2):
    return dict(source='synthetic test tensor',samples=[dict(id='a',latitude=8,longitude=-80,depth_km=10,stress_tensor_mpa=[[delta,3,0],[3,0,0],[0,0,0]],normal_end=[1,0,0],slip_end=[0,1,0],pore_pressure_change_mpa=1)])

def test_coulomb_sign_units_pressure_and_no_padding():
    result=coulomb_hypotheses(StressScenario(**stress()),TectonicProfile())
    assert len(result['hypotheses'])==1
    assert result['hypotheses'][0]['delta_coulomb_mpa']==pytest.approx(4.2)
    assert not result['validated_forecast']
    body=stress(-20)
    assert coulomb_hypotheses(StressScenario(**body),TectonicProfile())['hypotheses']==[]
    assert coulomb_hypotheses(None,TectonicProfile())['hypotheses']==[]

@pytest.mark.parametrize('change',['asymmetric','parallel','nonunit','nan'])
def test_coulomb_rejects_incompatible_geometry(change):
    body=stress();s=body['samples'][0]
    if change=='asymmetric':s['stress_tensor_mpa'][0][1]=7
    if change=='parallel':s['slip_end']=[1,0,0]
    if change=='nonunit':s['normal_end']=[2,0,0]
    if change=='nan':s['pore_pressure_change_mpa']=float('nan')
    with pytest.raises(ValidationError):StressScenario(**body)

def test_coulomb_max_twenty_positive_supplied_points():
    body=stress();base=body['samples'][0]
    body['samples']=[dict(base,id=str(i),longitude=-80+i*.01) for i in range(30)]
    assert len(coulomb_hypotheses(StressScenario(**body),TectonicProfile())['hypotheses'])==20

def test_midas_columns_units_longitude_and_euler_rotation():
    columns=['TEST','MIDAS5','2020','2026','6','10','10','10','.01','.02','-.001','.001','.002','.003']+['0']*10+['8','280','0']
    rows=parse_midas(' '.join(columns))
    assert rows[0]['longitude']==-80 and rows[0]['velocity_enu_mm_year']==[10,20,-1]
    assert euler_velocity([90,0,1],0,0)[0]==pytest.approx(6371e6*math.pi/180/1e6)
    result=parse_euler_poles('90 0 1 CO\n90 0 2 NZ\n90 0 0 PM',8,-80)
    assert result['relative_to_panama_mm_year']['Nazca'][0]==pytest.approx(2*result['relative_to_panama_mm_year']['Cocos'][0])
    with pytest.raises(ValueError):parse_midas('broken')
    with pytest.raises(ValueError):parse_euler_poles('90 0 1 CO',8,-80)

@pytest.mark.parametrize('path,method,body',[
    ('tectonics/profile','put',{}),('tectonics/sequence','put',{}),('tectonics/stress','put',{}),
    ('geodesy/series','put',{}),('geodesy/providers/sync','post',{'provider':'unr_midas'})])
def test_all_physical_writes_require_admin(path,method,body):
    assert getattr(client,method)('/api/admin/'+path,json=body).status_code==401


def test_admin_profile_controls_analysis_without_changing_old_contract(monkeypatch):
    monkeypatch.setenv('ADMIN_DEFAULT_PASSWORD','correct-password')
    monkeypatch.setenv('JWT_SECRET_KEY','s'*40)
    token=client.post('/api/admin/login',json={'password':'correct-password'}).json()['token']
    headers={'Authorization':'Bearer '+token}
    try:
        body=TectonicProfile(plane_residual_km=.5,omori_p=1.2).model_dump()
        assert client.put('/api/admin/tectonics/profile',json=body,headers=headers).status_code==200
        assert client.get('/api/tectonics/analysis').json()['profile']['omori_p']==1.2
        result=client.get('/api/events').json()
        assert {'events','clustering','volume','ingestion','source','limit'}<=result.keys()
        assert result['volume']['profile']['plane_residual_km']==.5
        assert client.get('/api/health').json()['forecast_available'] is False
        body['friction_coefficient']=2
        assert client.put('/api/admin/tectonics/profile',json=body,headers=headers).status_code==422
        assert client.get('/api/tectonics/profile').json()['friction_coefficient']==.4
    finally:
        with Session() as s:
            row=s.get(Setting,'tectonic_profile_PA')
            if row:s.delete(row);s.commit()


def test_provider_failure_retains_snapshot(monkeypatch):
    import main
    monkeypatch.setenv('ADMIN_DEFAULT_PASSWORD','correct-password');monkeypatch.setenv('JWT_SECRET_KEY','s'*40)
    token=client.post('/api/admin/login',json={'password':'correct-password'}).json()['token'];headers={'Authorization':'Bearer '+token}
    monkeypatch.setattr(main,'fetch_provider',lambda request:dict(provider=request.provider,reference_frame='IGS20',stations=[]))
    assert client.post('/api/admin/geodesy/providers/sync',headers=headers,json={'provider':'unr_midas'}).status_code==200
    def fail(request):raise ValueError('broken format')
    monkeypatch.setattr(main,'fetch_provider',fail)
    assert client.post('/api/admin/geodesy/providers/sync',headers=headers,json={'provider':'unr_midas'}).status_code==502
    assert client.get('/api/geodesy').json()['snapshots'][0]['provider']=='unr_midas'
    assert client.get('/api/geodesy/sources').json()['source_changes_require_admin']


def test_stress_extremes_and_future_geodesy_are_rejected(monkeypatch):
    body=stress();body['samples'][0]['stress_tensor_mpa'][0][0]=1e300
    with pytest.raises(ValidationError):StressScenario(**body)
    monkeypatch.setenv('ADMIN_DEFAULT_PASSWORD','correct-password');monkeypatch.setenv('JWT_SECRET_KEY','s'*40)
    token=client.post('/api/admin/login',json={'password':'correct-password'}).json()['token']
    body=series();body['observations'][-1]['timestamp']='2099-01-01T00:00:00Z'
    assert client.put('/api/admin/geodesy/series',headers={'Authorization':'Bearer '+token},json=body).status_code==422
