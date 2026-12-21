from fastapi.testclient import TestClient
from main import app, Session, Setting

client = TestClient(app)


def test_report_is_persisted_retrievable_and_cannot_mutate_model():
    before = client.get('/api/tectonics/profile').json()
    result = client.post('/api/agent/runs',json={'days':30,'min_depth':0,'max_depth':30})
    assert result.status_code == 200
    report = result.json()
    try:
        assert report['status'] == 'active'
        assert report['agent_type'] == 'deterministic_evidence_workflow'
        assert not report['llm_connected'] and not report['forecast_available']
        assert not report['model_mutation_allowed']
        assert len(report['input_digest']) == 64
        assert report['provenance']['filters']['min_depth'] == 0
        assert client.get('/api/agent/runs/'+report['run_id']).json() == report
        assert client.get('/api/tectonics/profile').json() == before
        assert client.post('/api/agent/runs',json={'min_depth':30,'max_depth':2}).status_code == 422
        assert client.post('/api/agent/runs',json={'plane_residual_km':9}).status_code == 422
        assert client.get('/api/agent/runs/invalid').status_code == 404
    finally:
        with Session() as session:
            row = session.get(Setting,'agent_run_'+report['run_id'])
            session.delete(row)
            session.commit()


def test_agent_identifies_repeated_depths_and_unsupported_observations():
    from engine.analytical_agent import inspect_evidence
    observations = {'source':'test','events':[dict(id=str(i),depth=10) for i in range(6)],
        'clustering':{'parameters':{'eps_km':25}}, 'volume':{'layer_meshes':[
        dict(triangles=[],group_id='a',number=1,status='insufficient_support',supported_event_count=0,unsupported_event_count=6)],
        'moment_coverage':{'unknown_or_non_mw':6}}}
    tectonics = {'profile':{},'omori':{'status':'sequence_missing'},'coulomb':{'status':'stress_inputs_missing'},'asperities':{'status':'requires_inversion'}}
    report = inspect_evidence(observations,tectonics,{})
    findings = {f['code']:f for f in report['findings']}
    assert findings['repeated_depths']['evidence'] == [{'depth_km':10,'count':6}]
    assert findings['mesh_support']['evidence']['unsupported_event_count'] == 6
    assert report['triangle_count'] == 0
