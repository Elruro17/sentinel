import json
import httpx
import pytest
from fastapi.testclient import TestClient
from adapters.llm_adapter import Adapter
from main import app,Session,Setting

@pytest.fixture
def authorized(monkeypatch):
    monkeypatch.setenv('ADMIN_DEFAULT_PASSWORD','correct-password')
    monkeypatch.setenv('JWT_SECRET_KEY','s'*40)
    monkeypatch.delenv('AI_CREDENTIAL_SECRET',raising=False)
    client=TestClient(app)
    token=client.post('/api/admin/login',json={'password':'correct-password'}).json()['token']
    yield client,{'Authorization':'Bearer '+token}
    with Session() as session:
        for row in session.query(Setting).filter(Setting.key.like('gemini_configuration_%')).all():session.delete(row)
        session.commit()

@pytest.mark.parametrize('provider,model',[('anthropic','claude-test-model'),('openrouter','other/test-model')])
def test_independent_routing_encryption_discovery(authorized,monkeypatch,provider,model):
    client,headers=authorized
    body={'provider':provider,'model':model,'api_key':'fake-independent-key-123456','enabled':True}
    assert client.put('/api/admin/agent/llm',json=body).status_code==401
    monkeypatch.setattr(Adapter,'list_models',lambda self,key:[{'id':model,'name':model}])
    assert client.post('/api/admin/agent/llm/models',headers=headers,json={'provider':provider,'api_key':body['api_key']}).json()['models'][0]['id']==model
    response=client.put('/api/admin/agent/llm',json=body,headers=headers)
    assert response.status_code==200 and body['api_key'] not in response.text
    assert client.put('/api/admin/agent/llm',json=dict(body,model='google/gemini-test'),headers=headers).status_code==422
    agent=client.get('/api/agent/provider').json()['agents'][0]
    assert agent['mode']==provider and agent['id']=='advanced'
    monkeypatch.setattr(Adapter,'chat_report',lambda self,*args:self.provider+' evidence')
    report=client.post('/api/agent/runs',json={}).json()
    try:assert client.post('/api/agent/chat',json={'agent':'advanced','run_id':report['run_id'],'question':'Explain'}).json()['reply']==provider+' evidence'
    finally:
        with Session() as session:session.delete(session.get(Setting,'agent_run_'+report['run_id']));session.commit()
    with Session() as session:assert body['api_key'] not in session.get(Setting,'gemini_configuration_advanced').value
    other='openrouter' if provider=='anthropic' else 'anthropic'
    assert client.put('/api/admin/agent/llm',json={'provider':other,'model':'claude-test-model','enabled':True},headers=headers).status_code==422

@pytest.mark.parametrize('provider',['anthropic','openrouter'])
def test_geometry_tool_validation_fixed_host(monkeypatch,provider):
    real=httpx.Client; bad=False
    def transport(request):
        assert request.url.host==('api.anthropic.com' if provider=='anthropic' else 'openrouter.ai')
        assert 'secret-test-key' not in str(request.url)
        body=json.loads(request.content);assert len(body['tools'])==1
        args={'coordinates':[]} if bad else {}
        if provider=='anthropic':return httpx.Response(200,json={'stop_reason':'tool_use','content':[{'type':'tool_use','name':'model_observed_layers','input':args}]})
        return httpx.Response(200,json={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'function':{'name':'model_observed_layers','arguments':json.dumps(args)}}]}}]})
    monkeypatch.setattr('adapters.llm_adapter.httpx.Client',lambda **kw:real(transport=httpx.MockTransport(transport),**kw))
    adapter=Adapter(provider)
    assert adapter.request_modeling_tool('test','secret-test-key',{})['tool']=='model_observed_layers'
    bad=True
    with pytest.raises(ValueError):adapter.request_modeling_tool('test','secret-test-key',{})
