import json
import httpx
import pytest
from fastapi.testclient import TestClient
from main import app,Session,Setting
import adapters.gemini_adapter as gemini

client=TestClient(app)

@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv('ADMIN_DEFAULT_PASSWORD','correct-password')
    monkeypatch.setenv('JWT_SECRET_KEY','s'*40)
    monkeypatch.delenv('AI_CREDENTIAL_SECRET',raising=False)
    token=client.post('/api/admin/login',json={'password':'correct-password'}).json()['token']
    yield {'Authorization':'Bearer '+token}
    with Session() as session:
        for row in session.query(Setting).filter(Setting.key.like('gemini_configuration_%')).all():session.delete(row)
        session.commit()


def test_secret_encryption_permissions_and_optional_agent(configured,monkeypatch):
    key='test-private-credential-123456'
    assert client.put('/api/admin/agent/gemini/primary',json={'api_key':key}).status_code==401
    assert client.post('/api/admin/agent/gemini/primary/test').status_code==401
    assert client.get('/api/admin/agent/gemini/primary/models').status_code==401
    assert len(client.get('/api/agent/provider').json()['agents'])==1
    for slot in ['primary','advanced']:
        response=client.put('/api/admin/agent/gemini/'+slot,headers=configured,json={'api_key':key,'enabled':slot=='primary','model':'gemini-3.8-flash'})
        assert response.status_code==200 and key not in response.text
        with Session() as session:
            data=session.get(Setting,'gemini_configuration_'+slot).value
            assert key not in data
            assert gemini.decrypt_key(json.loads(data)['encrypted_key'])==key
    # Stored but disabled secondary is invisible; enabled secondary is selectable.
    assert len(client.get('/api/agent/provider').json()['agents'])==1
    assert client.put('/api/admin/agent/gemini/advanced',headers=configured,json={'enabled':True,'model':'gemini-test-pro'}).status_code==200
    agents=client.get('/api/agent/provider').json()['agents']
    assert len(agents)==2 and agents[1]['model']=='gemini-test-pro'
    assert key not in json.dumps(agents)
    client.put('/api/admin/agent/gemini/primary',headers=configured,json={'enabled':False})
    only=client.get('/api/agent/provider').json()['agents']
    assert len(only)==1 and only[0]['id']=='advanced'

    monkeypatch.setattr(gemini,'check_connection',lambda model,credential: {'status':'verified','model':model})
    assert client.post('/api/admin/agent/gemini/advanced/test',headers=configured).status_code==200
    assert client.get('/api/admin/agent/gemini/advanced',headers=configured).json()['connection_verified_at']
    client.put('/api/admin/agent/gemini/advanced',headers=configured,json={'enabled':True,'model':'gemini-another-pro'})
    assert client.get('/api/admin/agent/gemini/advanced',headers=configured).json()['connection_verified_at'] is None


def test_chat_and_analysis_use_selected_model_without_mutating_configuration(configured,monkeypatch):
    key='test-private-credential-123456'
    for slot,model in [('primary','gemini-3.8-flash'),('advanced','gemini-test-pro')]:
        client.put('/api/admin/agent/gemini/'+slot,headers=configured,json={'api_key':key,'model':model,'enabled':True})
    called=[]
    def explanation(model,credential,report,language):
        called.append((model,credential))
        return {'summary':'Evidence only','limitations':['No forecast'],'next_checks':['Review uncertainties']}
    monkeypatch.setattr(gemini,'explain_report',explanation)
    monkeypatch.setattr(gemini,'chat_report',lambda model,credential,*args: model+' evidence response')
    before=client.get('/api/tectonics/profile').json()
    report=client.post('/api/agent/runs',json={}).json()
    try:
        request={'run_id':report['run_id'],'agent':'advanced'}
        result=client.post('/api/agent/explain',json=request).json()
        assert result['model']=='gemini-test-pro'
        assert called==[('gemini-test-pro',key)]
        result=client.post('/api/agent/chat',json={**request,'question':'What inputs are missing?','history':[]}).json()
        assert result['model']=='gemini-test-pro' and 'evidence response' in result['reply']
        assert client.get('/api/tectonics/profile').json()==before
        assert client.get('/api/agent/runs/'+report['run_id']).json()==report
        assert client.post('/api/agent/chat',json={**request,'question':'x'*2001}).status_code==422
        assert client.post('/api/agent/explain',json={**request,'model':'gemini-override'}).status_code==422
    finally:
        with Session() as session:
            session.delete(session.get(Setting,'agent_run_'+report['run_id']));session.commit()


def test_forced_modeling_tool_rejects_coordinates_and_changed_parameters(monkeypatch):
    response={'candidates':[{'content':{'parts':[{'functionCall':{'name':'model_observed_layers','args':{}}}]}}]}
    captured=[]
    class FakeClient:
        def __init__(self,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def post(self,url,**kwargs):
            captured.append((url,kwargs))
            return httpx.Response(200,json=response)
    monkeypatch.setattr(gemini.httpx,'Client',FakeClient)
    assert gemini.request_modeling_tool('gemini-3.8-flash','secret',{})['tool']=='model_observed_layers'
    url,request=captured[0]
    assert url.startswith('https://generativelanguage.googleapis.com/') and 'secret' not in url
    assert request['headers']['x-goog-api-key']=='secret'
    response['candidates'][0]['content']['parts'][0]['functionCall']['args']={'horizontal_km':200,'vertices':[]}
    with pytest.raises(ValueError):gemini.request_modeling_tool('gemini-3.8-flash','secret',{})


def test_modeling_tool_runs_only_on_requested_catalog_and_preserves_admin_gates(monkeypatch,configured):
    import main
    from engine.volumetric import model_volume
    catalog=[dict(id=str(i),latitude=8+x*.01,longitude=-80+y*.01,depth=z,magnitude=3,cluster_id='g') for i,(x,y,z) in enumerate([(0,0,5),(1,0,5),(0,1,5),(0,0,20),(1,0,20),(0,1,20)])]
    groups=[{'id':'g','event_ids':[e['id'] for e in catalog],'number':1,'color':'#65d8d0','count':6}]
    parameters={'eps_km':25,'depth_eps_km':3,'min_samples':3}
    payload={'events':catalog,'source':'synthetic','clustering':{'groups':groups,'parameters':parameters},'volume':model_volume(catalog,groups)}
    monkeypatch.setattr(main,'events',lambda **kwargs:payload)
    monkeypatch.setattr(main,'tectonic_analysis',lambda: {'profile':{},'asperities':{'status':'pending'},'omori':{'status':'pending'},'coulomb':{'status':'pending'}})
    request={'event_ids':[e['id'] for e in catalog],'agent':'primary'}
    result=client.post('/api/agent/model',json=request)
    assert result.status_code==200
    mesh=result.json()['volume']['layer_meshes'][0]
    assert len(mesh['triangles'])==2 and mesh['vertical_limit_km']==3 and mesh['horizontal_limit_km']==25
    assert result.json()['model']=='local_geometry_engine'
    assert client.post('/api/agent/model',json={**request,'event_ids':['missing']}).status_code==409
    assert client.post('/api/agent/model',json={**request,'agent':'advanced'}).status_code==422
    client.put('/api/admin/agent/gemini/advanced',headers=configured,json={'api_key':'test-private-credential-123456','model':'gemini-test-pro','enabled':True})
    calls=[]
    def invoke(model,*args):
        calls.append(model);return {'tool':'model_observed_layers','arguments':{},'model':model}
    monkeypatch.setattr(gemini,'request_modeling_tool',invoke)
    monkeypatch.setattr(gemini,'explain_report',lambda *args:{'summary':'Evidence','limitations':[],'next_checks':[]})
    advanced=client.post('/api/agent/model',json={**request,'agent':'advanced'})
    assert advanced.status_code==200 and calls==['gemini-test-pro']
    assert advanced.json()['volume']['layer_meshes']==result.json()['volume']['layer_meshes']
    with Session() as session:
        for run in [result.json()['report']['run_id'],advanced.json()['report']['run_id']]:session.delete(session.get(Setting,'agent_run_'+run))
        session.commit()
