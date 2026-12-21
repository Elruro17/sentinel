from datetime import datetime,timezone,timedelta
import numpy as np
import pytest
from fastapi.testclient import TestClient
from adapters.physical_observations import parse_tenv3,parse_fault_geojson,parse_phases,preferred_product,parse_fsp_context
from engine.elastic_dislocation import Origin,FaultPatch,green_matrix,invert_physical,estimate_gnss_steps

def test_tenv3_units_covariance_and_missing_coverage():
    now=datetime(2026,10,12,tzinfo=timezone.utc);start=now-timedelta(days=20)
    text='\n'.join(f'AZUE 26OCT0{i} 2026.75 {61312+i} 2440 1 -80.4 -3500 {i/1000} 879750 {i/500} 55 {i/250} 0 .001 .002 .003 .2 -.1 .1 7.95 -80.43 55' for i in range(3))
    data=parse_tenv3(text,'AZUE',start,now)
    assert data['samples'][-1]['relative_enu_mm']==pytest.approx([2,4,8])
    c=np.array(data['samples'][0]['covariance_enu_mm2']);assert c[0,1]==pytest.approx(.4)
    assert c[0,2]==pytest.approx(-.3)
    assert not data['coseismic_displacement_available']
    with pytest.raises(ValueError):parse_tenv3(text.replace(' .001 ',' 0 '),'AZUE',start,now)
    with pytest.raises(ValueError):parse_tenv3(text,'AZUE',now,now)
    assert not estimate_gnss_steps({'stations':[dict(data,sha256='source')]},now.isoformat())['stations']

def model():
    origin=Origin(latitude=7.6,longitude=-80.6)
    patch=FaultPatch(id='p1',corners_lon_lat_depth_km=[(-80.59,7.6,2),(-80.61,7.6,2),(-80.61,7.61,3),(-80.59,7.61,3)],rake_deg=-20)
    stations=[{'id':str(i),'latitude':lat,'longitude':lon,'covariance_enu_mm2':[[1,.3,0],[.3,2,.1],[0,.1,3]]} for i,(lat,lon) in enumerate([(7.58,-80.6),(7.62,-80.6),(7.6,-80.65)])]
    return origin,patch,stations

def test_physical_green_units_linearity_gls_and_rank():
    origin,patch,stations=model();g=green_matrix(origin,[patch],stations,.25)
    assert g.shape==(9,1) and np.isfinite(g).all() and np.linalg.norm(g)>1
    for s,v in zip(stations,(g[:,0]*1.75).reshape(3,3)):s['displacement_enu_mm']=v.tolist()
    result=invert_physical(origin,[patch],stations,.25,0)
    assert result['patches'][0]['slip_m']==pytest.approx(1.75,abs=1e-10)
    assert result['weighted_residual_norm']<1e-9
    assert result['resolution_matrix'][0][0]==pytest.approx(1)
    assert not result['forecast_available']
    twin=patch.model_copy(update={'id':'p2'})
    with pytest.raises(ValueError,match='independent constraints'):invert_physical(origin,[patch,twin],stations,.25,100)
    with pytest.raises(ValueError):green_matrix(origin,[patch],stations,.5)

def test_halfspace_free_surface_traction_and_coordinate_scaling():
    from cutde import halfspace
    triangles=np.array([[[-1000.,0.,-2000.],[0.,1000.,-3000.],[1000.,0.,-2000.]]])
    points=np.array([[500.,-500.,0.],[2500.,0.,0.]]);slip=np.array([[1.,.2,0.]])
    displacement=halfspace.disp_free(points,triangles,slip,.25)
    assert halfspace.disp_free(points*1000,triangles*1000,slip,.25)==pytest.approx(displacement,abs=1e-10)
    assert halfspace.disp_free(points,triangles,slip*2,.25)==pytest.approx(displacement*2,abs=1e-10)
    stress=halfspace.strain_to_stress(halfspace.strain_free(points,triangles,slip,.25),30e9,.25)
    assert np.max(np.abs(stress[:,[2,4,5]]))<1e-6

def test_usgs_versions_fault_units_and_phase_picks():
    assert preferred_product({'origin':[{'preferredWeight':2,'updateTime':3,'status':'DELETE'},{'preferredWeight':1,'updateTime':4},{'preferredWeight':1,'updateTime':5}]},'origin')['updateTime']==5
    f={'features':[{'geometry':{'type':'Polygon','coordinates':[[[-80,7,2000],[-80.1,7,2000],[-80.1,7.1,3000],[-80,7.1,3000],[-80,7,2000]]]},'properties':{'slip':2,'rake':-20}}]}
    p=parse_fault_geojson(f);assert p[0]['corners_lon_lat_depth_km'][0][2]==2 and p[0]['slip_m']==2
    xml=b'<q xmlns="http://quakeml.org/xmlns/bed/1.2"><pick publicID="p"><time><value>2026-10-09T18:00:00Z</value></time><waveformID networkCode="IU" stationCode="ANMO"/><phaseHint>P</phaseHint></pick><arrival/></q>'
    parsed=parse_phases(xml);assert parsed['pick_count']==1 and parsed['arrival_count']==1
    assert parsed['picks'][0]['waveform_id']['stationCode']=='ANMO'
    assert not parsed['waveforms_downloaded']

def test_physical_source_and_parameter_writes_are_admin_only():
    from main import app
    client=TestClient(app)
    assert client.get('/api/physical/status').status_code==200
    assert client.post('/api/admin/physical/gnss/sync',json={}).status_code==401
    assert client.post('/api/admin/physical/usgs/sync',json={'event_id':'us6000u18k'}).status_code==401
    assert client.post('/api/admin/physical/forward',json={}).status_code==401
    assert client.get('/api/physical/gnss/XXXX').status_code==404


def test_published_velocity_structure_and_input_usage_are_not_observations():
    text="% Data : BODY SURF GNSS IMAGERY\n% NoS : 71 62 0 0\n% [km] [km/s] [km/s] [g/cm^3]\n% 0 6 3.5 2.7 1200 600\n% 15 7.5 4.2 3 1200 600\n% ---\n"
    context=parse_fsp_context(text)
    assert context['published_input_counts']['GNSS']==0
    assert context['velocity_layers'][1]['depth_km']==15
    assert not context['independent_Sentinel_inversion']
