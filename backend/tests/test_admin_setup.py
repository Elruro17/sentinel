import json
import pytest
from fastapi.testclient import TestClient
from main import app,Session,Setting

@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv('ADMIN_EMAIL','sentinel-admin@example.test')
    monkeypatch.setenv('ADMIN_SETUP_ENABLED','true')
    monkeypatch.setenv('JWT_SECRET_KEY','s'*40)
    monkeypatch.delenv('ADMIN_DEFAULT_PASSWORD',raising=False)
    yield TestClient(app,base_url='http://127.0.0.1:3217')
    with Session() as session:
        row=session.get(Setting,'admin_account')
        if row:session.delete(row);session.commit()

def test_user_creates_password_once_and_login_requires_email(setup):
    status=setup.get('/api/admin/setup')
    assert status.json()=={'setup_available':True,'email':'sentinel-admin@example.test'}
    assert 'HttpOnly' in status.headers['set-cookie'] and 'SameSite=strict' in status.headers['set-cookie']
    headers={'Origin':'http://127.0.0.1:3217'}
    body={'email':'sentinel-admin@example.test','password':'test-password-1234','confirmation':'test-password-1234'}
    assert setup.post('/api/admin/setup',json=body).status_code==403
    assert setup.post('/api/admin/setup',json=body,headers={'Origin':'https://attacker.example'}).status_code==403
    assert setup.post('/api/admin/setup',json=dict(body,email='someone@example.com'),headers=headers).status_code==403
    assert setup.post('/api/admin/setup',json=dict(body,confirmation='another-password'),headers=headers).status_code==422
    assert setup.post('/api/admin/setup',json=body,headers=headers).status_code==200
    with Session() as session:
        value=session.get(Setting,'admin_account').value
        assert body['password'] not in value and json.loads(value)['iterations']==600000
    assert not setup.get('/api/admin/setup').json()['setup_available']
    assert setup.post('/api/admin/setup',json=body,headers=headers).status_code in (403,409)
    assert setup.post('/api/admin/login',json={'email':'wrong@example.com','password':body['password']}).status_code==401
    assert setup.post('/api/admin/login',json={'email':body['email'],'password':'wrong-password'}).status_code==401
    assert setup.post('/api/admin/login',json={'email':body['email'].lower(),'password':body['password']}).status_code==200

def test_setup_disabled_and_nonlocal(setup,monkeypatch):
    monkeypatch.setenv('ADMIN_SETUP_ENABLED','false')
    assert not setup.get('/api/admin/setup').json()['setup_available']
    monkeypatch.setenv('ADMIN_SETUP_ENABLED','true')
    assert not TestClient(app,base_url='http://public.example').get('/api/admin/setup').json()['setup_available']
