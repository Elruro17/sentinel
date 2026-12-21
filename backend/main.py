import asyncio
import hmac
import logging
import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal, Annotated
import h3
import jwt
from fastapi import FastAPI, Depends, HTTPException, Query, Request, Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, ConfigDict, SecretStr
from sqlalchemy import create_engine, Column, String, Float, select, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from adapters.feeds import fetch_events
from engine.layers import depth_layer
from engine.clustering import cluster_events
from engine.volumetric import model_volume
from engine.tectonic_profiles import TectonicProfile, default_profile
from engine.fault_inversion import SequenceWindow, StressScenario, analyze_omori, coulomb_hypotheses
from adapters.geodesy_adapter import GeodeticSeries, integrate_convergence, ProviderRequest, PROVIDERS, fetch_provider

Base = declarative_base()
class Event(Base):
    __tablename__ = "events"
    id = Column(String, primary_key=True)
    timestamp = Column(String, index=True)
    latitude = Column(Float)
    longitude = Column(Float)
    depth = Column(Float)
    magnitude = Column(Float)
    magnitude_type = Column(String, nullable=True)
    horizontal_error_km = Column(Float, nullable=True)
    depth_error_km = Column(Float, nullable=True)
    magnitude_error = Column(Float, nullable=True)
    source_id = Column(String, index=True)
    status = Column(String)
    place = Column(String)
    url = Column(String)

class Setting(Base):
    __tablename__ = "settings"
    key = Column(String, primary_key=True)
    value = Column(String)

engine = create_engine(os.getenv("DATABASE_URL", "sqlite:///./sentinel.db"), connect_args={"check_same_thread": False} if os.getenv("DATABASE_URL", "sqlite:").startswith("sqlite:") else {})
Session = sessionmaker(engine)
Base.metadata.create_all(engine)
# Additive upgrade for existing catalogs; never replace events or their identifiers.
if "magnitude_type" not in {c["name"] for c in inspect(engine).get_columns("events")}:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE events ADD COLUMN magnitude_type VARCHAR"))
for error_column in ['horizontal_error_km','depth_error_km','magnitude_error']:
    if error_column not in {c['name'] for c in inspect(engine).get_columns('events')}:
        with engine.begin() as connection:connection.execute(text(f'ALTER TABLE events ADD COLUMN {error_column} FLOAT'))
lock = threading.Lock()
health = {"last_success": None, "last_attempt": None, "error": None, "source": None}

def active_source():
    with Session() as session:
        setting = session.get(Setting, "active_adapter")
        source = setting.value if setting else os.getenv("ACTIVE_ADAPTER", "igc")
    if source not in ("igc", "usgs"):
        raise ValueError("ACTIVE_ADAPTER must be igc or usgs")
    return source

def synchronize():
    with lock:
        source = active_source()
        health.update(last_attempt=datetime.now(timezone.utc).isoformat(), source=source)
        try:
            records = fetch_events(source)
            with Session() as session:
                for record in records:
                    # Validate values before committing the entire feed atomically.
                    NormalizedEvent(**record)
                    session.merge(Event(**record))
                session.commit()
            health.update(last_success=datetime.now(timezone.utc).isoformat(), error=None)
            return len(records)
        except Exception:
            logging.exception("Feed synchronization failed")
            health["error"] = "Source unavailable or invalid. Stored observations remain available."
            raise

async def poll():
    while True:
        try:
            await asyncio.to_thread(synchronize)
            from research.routes import evaluate_due_forecasts
            await asyncio.to_thread(evaluate_due_forecasts)
        except Exception:
            pass
        await asyncio.sleep(300)

@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(poll())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

app = FastAPI(title="Sentinel", version="0.1.0", lifespan=lifespan)
security = HTTPBearer(auto_error=False)

class NormalizedEvent(BaseModel):
    id: str
    timestamp: datetime
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    depth: float = Field(ge=-10, le=800)
    magnitude: float = Field(ge=-3, le=10)
    magnitude_type: str | None = Field(default=None, max_length=20)
    horizontal_error_km: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    depth_error_km: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    magnitude_error: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    source_id: str
    status: str
    place: str
    url: str

class Login(BaseModel):
    email: str | None = Field(default=None,max_length=254)
    password: str = Field(max_length=256,repr=False)

class Configuration(BaseModel):
    active_adapter: Literal["igc", "usgs"]

class ClusteringConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    eps_km: float = Field(default=25.0, ge=0.1, le=200, allow_inf_nan=False)
    depth_eps_km: float = Field(default=3.0, ge=0.1, le=100, allow_inf_nan=False)
    min_samples: int = Field(default=3, ge=2, le=100, strict=True)


def clustering_configuration():
    with Session() as session:
        setting = session.get(Setting, "clustering")
        return ClusteringConfiguration.model_validate_json(setting.value) if setting else ClusteringConfiguration()


@app.get("/api/clustering/config")
def get_clustering_configuration():
    return clustering_configuration()


def admin(credentials: HTTPAuthorizationCredentials = Depends(security)):
    secret = os.getenv("JWT_SECRET_KEY", "")
    if not secret or not credentials:
        raise HTTPException(401, "Admin authentication required")
    try:
        payload = jwt.decode(credentials.credentials, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
        if payload["sub"] != "admin":
            raise ValueError()
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(401, "Invalid or expired token")

def admin_account():
    import json
    with Session() as session:
        row=session.get(Setting,'admin_account')
        return json.loads(row.value) if row else None


def setup_available():
    return (os.getenv('ADMIN_SETUP_ENABLED')=='true' and bool(os.getenv('ADMIN_EMAIL'))
            and len(os.getenv('JWT_SECRET_KEY',''))>=32 and not admin_account()
            and len(os.getenv('ADMIN_DEFAULT_PASSWORD',''))<12)


@app.get('/api/admin/setup')
def admin_setup_status(request: Request, response: Response):
    available=setup_available()
    if available and request.url.hostname in ('127.0.0.1','localhost'):
        nonce=jwt.encode({'sub':'setup','email':os.getenv('ADMIN_EMAIL').lower(),
                         'exp':datetime.now(timezone.utc)+timedelta(minutes=15)},os.environ['JWT_SECRET_KEY'],algorithm='HS256')
        response.set_cookie('sentinel_setup',nonce,httponly=True,samesite='strict',max_age=900,path='/api/admin/setup')
    else:available=False
    response.headers['Cache-Control']='no-store'
    return {'setup_available':available,'email':os.getenv('ADMIN_EMAIL','')}


class AdminSetup(Login):
    model_config=ConfigDict(extra='forbid')
    password: SecretStr = Field(min_length=12,max_length=256,repr=False)
    confirmation: SecretStr = Field(min_length=12,max_length=256,repr=False)


@app.post('/api/admin/setup')
def create_admin(body: AdminSetup, request: Request, response: Response):
    import json,hashlib,secrets
    if request.url.hostname not in ('127.0.0.1','localhost') or request.headers.get('origin') not in ('http://127.0.0.1:3217','http://localhost:3217'):
        raise HTTPException(403,'Initial setup requires the authorized local page')
    try:
        nonce=jwt.decode(request.cookies.get('sentinel_setup',''),os.environ.get('JWT_SECRET_KEY',''),algorithms=['HS256'],options={'require':['exp','sub','email']})
        if nonce['sub']!='setup' or nonce['email']!=os.getenv('ADMIN_EMAIL','').lower():raise ValueError()
    except (jwt.PyJWTError,ValueError):raise HTTPException(403,'Reload the local setup page') from None
    password=body.password.get_secret_value()
    if password!=body.confirmation.get_secret_value():raise HTTPException(422,'Passwords do not match')
    with lock:
        if not setup_available():raise HTTPException(409,'Initial setup is unavailable or already completed')
        if (body.email or '').lower()!=os.environ['ADMIN_EMAIL'].lower():raise HTTPException(403,'This email is not authorized as administrator')
        salt=secrets.token_hex(32)
        digest=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex()
        with Session() as session:
            session.add(Setting(key='admin_account',value=json.dumps({'email':body.email.lower(),'salt':salt,'password_hash':digest,'iterations':600000})))
            session.commit()
    response.delete_cookie('sentinel_setup',path='/api/admin/setup')
    return login(Login(email=body.email,password=password))


@app.post("/api/admin/login")
def login(body: Login):
    import hashlib
    secret=os.getenv('JWT_SECRET_KEY','')
    account=admin_account()
    if account:
        if (body.email or '').lower()!=account['email']:raise HTTPException(401,'Invalid credentials')
        actual=hashlib.pbkdf2_hmac('sha256',body.password.encode(),bytes.fromhex(account['salt']),account['iterations']).hex()
        valid=hmac.compare_digest(actual,account['password_hash'])
    else:
        password=os.getenv('ADMIN_DEFAULT_PASSWORD','')
        if len(password)<12:raise HTTPException(503,'Create the administrator password from the local setup page')
        valid=hmac.compare_digest(body.password.encode(),password.encode())
    if len(secret)<32:raise HTTPException(503,'Configure a JWT secret of at least 32 characters')
    if not valid:raise HTTPException(401,'Invalid credentials')
    return {'token':jwt.encode({'sub':'admin','exp':datetime.now(timezone.utc)+timedelta(minutes=30)},secret,algorithm='HS256')}

@app.get("/api/health")
def status():
    return {"status": "degraded" if health["error"] else "ok", "active_adapter": active_source(), "ingestion": dict(health), "clustering_available": True, "analytical_agent_available": True, "forecast_available": False, "risk_available": False}

@app.get("/api/events")
def events(days: int = Query(30, ge=1, le=365), min_magnitude: float = Query(-3, ge=-3, le=10), layer: Literal["all", "shallow", "intermediate", "deep"] = "all", min_depth: Annotated[float, Query(ge=-10, le=800, allow_inf_nan=False)] = -10, max_depth: Annotated[float, Query(ge=-10, le=800, allow_inf_nan=False)] = 800):
    if min_depth > max_depth:
        raise HTTPException(422, "Minimum depth must not exceed maximum depth")
    cutoff = (datetime.now(timezone.utc)-timedelta(days=days)).isoformat()
    source = active_source()
    with Session() as session:
        rows = session.scalars(select(Event).where(Event.source_id == source, Event.timestamp >= cutoff, Event.magnitude >= min_magnitude, Event.depth >= min_depth, Event.depth <= max_depth).order_by(Event.timestamp.desc()).limit(2000)).all()
        result = []
        for row in rows:
            item = {c.name: getattr(row, c.name) for c in Event.__table__.columns}
            item.update(layer=depth_layer(row.depth), h3_cell=h3.latlng_to_cell(row.latitude, row.longitude, 5))
            if layer == "all" or item["layer"] == layer:
                result.append(item)
    parameters = clustering_configuration()
    clustering, memberships = cluster_events(result, **parameters.model_dump())
    colors = {group["id"]: group["color"] for group in clustering["groups"]}
    for item in result:
        item["cluster_id"] = memberships[item["id"]]
        item["cluster_color"] = colors.get(item["cluster_id"], "#8096a4")
    return {"events": result, "source": source, "ingestion": dict(health), "limit": 2000,
            "clustering": clustering, "volume": model_volume(result, clustering["groups"], parameters.eps_km, parameters.depth_eps_km, tectonic_profile())}

@app.post("/api/admin/sync", dependencies=[Depends(admin)])
def sync():
    try:
        return {"processed": synchronize()}
    except Exception:
        raise HTTPException(502, "Source synchronization failed")

@app.put("/api/admin/config", dependencies=[Depends(admin)])
def configure(body: Configuration):
    with lock, Session() as session:
        session.merge(Setting(key="active_adapter", value=body.active_adapter))
        session.commit()
        health.update(last_success=None, last_attempt=None, error=None, source=body.active_adapter)
    return body


@app.put("/api/admin/clustering", dependencies=[Depends(admin)])
def configure_clustering(body: ClusteringConfiguration):
    with Session() as session:
        session.merge(Setting(key="clustering", value=body.model_dump_json()))
        session.commit()
    return body


def stored_model(key, model):
    with Session() as session:
        setting = session.get(Setting, key)
        return model.model_validate_json(setting.value) if setting else None


def save_model(key, body):
    with lock, Session() as session:
        session.merge(Setting(key=key, value=body.model_dump_json()))
        session.commit()
    return body


def tectonic_profile():
    return stored_model("tectonic_profile_PA", TectonicProfile) or default_profile()


@app.get("/api/tectonics/profile")
def get_tectonic_profile():
    return tectonic_profile()


@app.put("/api/admin/tectonics/profile", dependencies=[Depends(admin)])
def configure_tectonic_profile(body: TectonicProfile):
    return save_model("tectonic_profile_PA", body)


@app.get("/api/geodesy/sources")
def geodetic_sources():
    return {"providers": PROVIDERS, "source_changes_require_admin": True}


@app.put("/api/admin/geodesy/series", dependencies=[Depends(admin)])
def import_geodetic_series(body: GeodeticSeries):
    if body.observations[-1].timestamp > datetime.now(timezone.utc):
        raise HTTPException(422, "Geodetic observations must not extend into the future")
    save_model("geodetic_series", body)
    return integrate_convergence(body)


@app.post("/api/admin/geodesy/providers/sync", dependencies=[Depends(admin)])
def synchronize_geodetic_provider(body: ProviderRequest):
    try:
        result = fetch_provider(body)
    except Exception:
        logging.exception("Geodetic provider synchronization failed")
        raise HTTPException(502, "Geodetic provider unavailable or format invalid; previous snapshot retained")
    import json
    with lock, Session() as session:
        session.merge(Setting(key=f"geodetic_provider_{body.provider}", value=json.dumps(result)))
        session.commit()
    return result


@app.get("/api/geodesy")
def get_geodesy():
    import json
    series = stored_model("geodetic_series", GeodeticSeries)
    with Session() as session:
        snapshots = [json.loads(row.value) for row in session.scalars(select(Setting).where(Setting.key.like("geodetic_provider_%"))).all()]
    return {"series": integrate_convergence(series) if series else {"status": "observations_missing"},
            "snapshots": snapshots, "frame_fusion_available": False}


@app.put("/api/admin/tectonics/sequence", dependencies=[Depends(admin)])
def configure_sequence(body: SequenceWindow):
    if body.end > datetime.now(timezone.utc):
        raise HTTPException(422, "Observation window must not extend into the future")
    return save_model("tectonic_sequence", body)


@app.put("/api/admin/tectonics/stress", dependencies=[Depends(admin)])
def configure_stress(body: StressScenario):
    return save_model("tectonic_stress", body)


@app.get("/api/tectonics/analysis")
def tectonic_analysis():
    profile = tectonic_profile()
    # Independent full active catalog query: display filters must not redefine the sequence.
    with Session() as session:
        rows = session.scalars(select(Event).where(Event.source_id == active_source())).all()
        catalog = [{c.name: getattr(row,c.name) for c in Event.__table__.columns} for row in rows]
    now = datetime.now(timezone.utc)
    return {"profile": profile.model_dump(), "source": active_source(), "catalog_count": len(catalog),
            "omori": analyze_omori(catalog,stored_model("tectonic_sequence",SequenceWindow),profile,now),
            "coulomb": coulomb_hypotheses(stored_model("tectonic_stress",StressScenario),profile),
            "asperities": {"status": "requires_geodetic_coupling_and_slip_inversion"},
            "forecast_available": False, "agent_integrated": True, "agent_type": "deterministic_evidence_workflow", "llm_connected": False,
            "communication_policy": "observations_and_scenarios_no_alarm_or_certainty_claims"}


class AgentScope(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    days: int = Field(30,ge=1,le=365)
    min_magnitude: float = Field(0,ge=-3,le=10)
    layer: Literal['all','shallow','intermediate','deep'] = 'all'
    min_depth: float = Field(-10,ge=-10,le=800)
    max_depth: float = Field(800,ge=-10,le=800)


class AnalysisScope(AgentScope):
    context_event_id: str | None = Field(default=None,min_length=1,max_length=150)
    exposure_radius_km: float = Field(default=50,gt=0,le=250,allow_inf_nan=False)


@app.post('/api/agent/runs')
def run_analytical_agent(body: AnalysisScope):
    from engine.analytical_agent import inspect_evidence
    from uuid import uuid4
    import json
    scope = body.model_dump(exclude={"context_event_id","exposure_radius_km"})
    # Existing event query enforces ordered depth bounds and source isolation.
    from research.routes import status as research_status, evaluations as research_evaluations, list_forecasts as research_forecasts
    observations=events(**scope)
    observations["research"]={"status":research_status(),"evaluations":research_evaluations()["evaluations"],"forecasts":research_forecasts()["forecasts"]}
    from research.physical_routes import summary as physical_summary
    observations["research"]["physical_observations"] = physical_summary()
    if body.context_event_id:
        selected_event=next((e for e in observations['events'] if e['id']==body.context_event_id),None)
        if selected_event is None:raise HTTPException(422,'Selected event is outside the analysis catalog filters')
        from research.routes import context
        observations['research']['selected_event_exposure']={'event_id':selected_event['id'],**context(selected_event['latitude'],selected_event['longitude'],body.exposure_radius_km)}
    report = inspect_evidence(observations,tectonic_analysis(),scope)
    report['run_id'] = str(uuid4())
    # Append-only reports: no current model or coefficients are changed.
    with Session() as session:
        session.add(Setting(key='agent_run_'+report['run_id'],value=json.dumps(report)))
        session.commit()
    return report


@app.get('/api/agent/runs/{run_id}')
def get_agent_run(run_id: str):
    from uuid import UUID
    import json
    try:
        identity = str(UUID(run_id))
    except ValueError:
        raise HTTPException(404,'Report not found')
    with Session() as session:
        row = session.get(Setting,'agent_run_'+identity)
        if row is None:
            raise HTTPException(404,'Report not found')
        return json.loads(row.value)


class GeminiConfiguration(BaseModel):
    model_config = ConfigDict(extra='forbid')
    api_key: SecretStr | None = Field(default=None,repr=False)
    model: str = Field(default='gemini-3.8-flash',pattern=r'^gemini-[a-z0-9.-]{1,80}$')
    enabled: bool = False


def gemini_configuration(slot="primary"):
    import json
    with Session() as session:
        row = session.get(Setting,'gemini_configuration_'+slot)
        return json.loads(row.value) if row else {'model':'gemini-3.8-flash','enabled':False}


def gemini_public_configuration(slot="primary"):
    config = gemini_configuration(slot)
    return {key:config.get(key) for key in ['model','enabled','connection_verified_at','provider']} | {'key_configured':bool(config.get('encrypted_key'))}


@app.get('/api/agent/provider')
def get_agent_provider():
    agents = []
    for slot,label in [('primary','Sentinel'),('advanced','Sentinel Advanced')]:
        config = gemini_public_configuration(slot)
        if config['key_configured'] and config['enabled']:
            agents.append({'id':slot,'label':label,'mode':config.get('provider') or 'gemini',**config})
    if not agents:
        agents = [{'id':'primary','label':'Sentinel','mode':'local',**gemini_public_configuration('primary')}]
    return {'agents':agents}


@app.put('/api/admin/agent/gemini',dependencies=[Depends(admin)])
@app.put('/api/admin/agent/gemini/{slot}',dependencies=[Depends(admin)])
def configure_gemini(body: GeminiConfiguration, slot: Literal['primary','advanced'] = 'primary'):
    from adapters.gemini_adapter import encrypt_key
    import json
    with lock:
        config = gemini_configuration(slot)
        if config.get('provider','gemini') != 'gemini':config={}
        config['provider']='gemini'
        if body.api_key is not None:
            key = body.api_key.get_secret_value().strip()
            if not (20 <= len(key) <= 512) or any(c.isspace() for c in key):
                raise HTTPException(400,'Invalid Gemini API key format')
            try:
                config['encrypted_key'] = encrypt_key(key)
            except ValueError as error:
                raise HTTPException(503,str(error)) from None
            config.pop('connection_verified_at',None)
        if config.get('model') != body.model:
            config.pop('connection_verified_at',None)
        if body.enabled and not config.get('encrypted_key'):
            raise HTTPException(422,'Store a Gemini API key before enabling the provider')
        config.update(model=body.model,enabled=body.enabled)
        with Session() as session:
            row = session.get(Setting,'gemini_configuration_'+slot)
            if row:row.value=json.dumps(config)
            else:session.add(Setting(key='gemini_configuration_'+slot,value=json.dumps(config)))
            session.commit()
    return gemini_public_configuration(slot)


class IndependentLLMConfiguration(BaseModel):
    model_config=ConfigDict(extra='forbid')
    provider: Literal['anthropic','openrouter']
    model: str = Field(min_length=1,max_length=150,pattern=r'^[a-zA-Z0-9._:/-]+$')
    api_key: SecretStr | None = Field(default=None,repr=False)
    enabled: bool = False


@app.get('/api/admin/agent/llm',dependencies=[Depends(admin)])
def independent_llm_config():
    config=gemini_public_configuration('advanced')
    if config.get('provider') not in ('anthropic','openrouter'):
        return {'provider':'anthropic','model':'','enabled':False,'key_configured':False,'connection_verified_at':None}
    return config


@app.put('/api/admin/agent/llm',dependencies=[Depends(admin)])
def configure_independent_llm(body: IndependentLLMConfiguration):
    import json
    from adapters.gemini_adapter import encrypt_key
    if body.model.startswith(('google/','gemini-')) or (body.provider=='anthropic' and not body.model.startswith('claude-')):
        raise HTTPException(422,'Choose a non-Gemini model for the independent agent')
    with lock:
        config=gemini_configuration('advanced')
        if config.get('provider')!=body.provider:config={}
        if body.api_key is not None:
            key=body.api_key.get_secret_value().strip()
            if not 20<=len(key)<=512 or any(c.isspace() for c in key):raise HTTPException(422,'Invalid API key format')
            try:config['encrypted_key']=encrypt_key(key)
            except ValueError as error:raise HTTPException(503,str(error)) from None
            config.pop('connection_verified_at',None)
        if config.get('model')!=body.model:config.pop('connection_verified_at',None)
        if body.enabled and not config.get('encrypted_key'):raise HTTPException(422,'Save a key before enabling this provider')
        config.update(provider=body.provider,model=body.model,enabled=body.enabled)
        with Session() as session:
            session.merge(Setting(key='gemini_configuration_advanced',value=json.dumps(config)))
            session.commit()
    return independent_llm_config()


class ProviderDiscovery(BaseModel):
    model_config=ConfigDict(extra='forbid')
    provider: Literal['anthropic','openrouter']
    api_key: SecretStr = Field(min_length=20,max_length=512,repr=False)


@app.post('/api/admin/agent/llm/models',dependencies=[Depends(admin)])
def discover_independent_models(body: ProviderDiscovery):
    from adapters.llm_adapter import Adapter
    try:return {'models':Adapter(body.provider).list_models(body.api_key.get_secret_value().strip())}
    except Exception:raise HTTPException(502,'Could not load provider models; check key and connection') from None


@app.post('/api/admin/agent/llm/test',dependencies=[Depends(admin)])
def test_independent_llm():
    return test_gemini_connection('advanced')


@app.get('/api/admin/agent/llm/models',dependencies=[Depends(admin)])
def independent_models():
    return get_gemini_models('advanced')


@app.post('/api/admin/agent/gemini/test',dependencies=[Depends(admin)])
@app.post('/api/admin/agent/gemini/{slot}/test',dependencies=[Depends(admin)])
def test_gemini_connection(slot: Literal['primary','advanced'] = 'primary'):
    from adapters.gemini_adapter import decrypt_key,check_connection
    import json
    config = gemini_configuration(slot)
    if not config.get('encrypted_key'):
        raise HTTPException(422,'Provider API key is not configured')
    try:
        from adapters.llm_adapter import for_config
        result = for_config(config).check_connection(config['model'],decrypt_key(config['encrypted_key']))
    except Exception as error:
        # Do not echo provider bodies, URLs, credential values or HTTP exceptions.
        message = str(error) if isinstance(error,ValueError) else 'Selected provider unavailable; try again later'
        raise HTTPException(502,message) from None
    with lock:
        current = gemini_configuration(slot)
        if current.get('encrypted_key') != config.get('encrypted_key') or current['model'] != config['model']:
            raise HTTPException(409,'Provider configuration changed; test again')
        current['connection_verified_at'] = datetime.now(timezone.utc).isoformat()
        with Session() as session:
            session.get(Setting,'gemini_configuration_'+slot).value = json.dumps(current)
            session.commit()
    return result


class ExplanationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    run_id: str
    language: Literal['Spanish','English'] = 'Spanish'
    agent: Literal['primary','advanced'] = 'primary'


@app.post('/api/admin/agent/explain',dependencies=[Depends(admin)])
@app.post('/api/agent/explain')
def explain_agent_report(body: ExplanationRequest):
    from adapters.gemini_adapter import decrypt_key,explain_report
    from uuid import uuid4
    import json
    report = get_agent_run(body.run_id)
    slot = body.agent
    config = gemini_configuration(slot)
    if not config.get('enabled') or not config.get('encrypted_key'):
        raise HTTPException(422,'Enable a configured provider first')
    try:
        from adapters.llm_adapter import for_config
        explanation = for_config(config).explain_report(config['model'],decrypt_key(config['encrypted_key']),report,body.language)
    except Exception:
        raise HTTPException(502,'Selected provider could not complete the explanation; local report remains available') from None
    result = {'id':str(uuid4()),'run_id':report['run_id'],'input_digest':report['input_digest'],
              'model':config['model'],'agent':slot,'language':body.language,'generated_at':datetime.now(timezone.utc).isoformat(),
              'interpretation':'unvalidated_ai_commentary','explanation':explanation,'forecast_available':False}
    with Session() as session:
        session.add(Setting(key='agent_explanation_'+result['id'],value=json.dumps(result)))
        session.commit()
    return result


@app.get('/api/admin/agent/gemini/{slot}',dependencies=[Depends(admin)])
def get_gemini_config(slot: Literal['primary','advanced']):
    return gemini_public_configuration(slot)


@app.get('/api/admin/agent/gemini/{slot}/models',dependencies=[Depends(admin)])
def get_gemini_models(slot: Literal['primary','advanced']):
    from adapters.gemini_adapter import decrypt_key,list_models
    config = gemini_configuration(slot)
    if not config.get('encrypted_key'):
        raise HTTPException(422,'Save a key before loading available models')
    try:
        from adapters.llm_adapter import for_config
        return {'models':for_config(config).list_models(decrypt_key(config['encrypted_key']))}
    except Exception:
        raise HTTPException(502,'Available provider models could not be loaded') from None


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    role: Literal['user','model']
    text: str = Field(min_length=1,max_length=4000)


class ChatRequest(ExplanationRequest):
    question: str = Field(min_length=1,max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list,max_length=10)


@app.post('/api/agent/chat')
def chat_with_agent(body: ChatRequest):
    from adapters.gemini_adapter import decrypt_key,chat_report
    report = get_agent_run(body.run_id)
    config = gemini_configuration(body.agent)
    if not config.get('enabled') or not config.get('encrypted_key'):
        raise HTTPException(422,'Configure and enable the selected provider to start a conversation')
    try:
        from adapters.llm_adapter import for_config
        reply = for_config(config).chat_report(config['model'],decrypt_key(config['encrypted_key']),report,
                            body.language,body.question,[m.model_dump() for m in body.history])
    except Exception:
        raise HTTPException(502,'Selected provider could not respond; evidence report remains available') from None
    return {'agent':body.agent,'model':config['model'],'reply':reply,'run_id':body.run_id,
            'input_digest':report['input_digest'],'interpretation':'unvalidated_ai_commentary','forecast_available':False}


class AgentModelRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scope: AgentScope = Field(default_factory=AgentScope)
    agent: Literal['primary','advanced'] = 'primary'
    event_ids: list[str] = Field(min_length=1,max_length=2000)
    language: Literal['Spanish','English'] = 'Spanish'


@app.post('/api/agent/model')
def model_with_agent(body: AgentModelRequest):
    from adapters.gemini_adapter import decrypt_key,request_modeling_tool,explain_report
    from engine.analytical_agent import inspect_evidence
    from uuid import uuid4
    import json
    observations = events(**body.scope.model_dump())
    requested = set(body.event_ids)
    available = {e['id'] for e in observations['events']}
    if not requested <= available:
        raise HTTPException(409,'Catalog or filters changed; refresh observations and retry modeling')
    catalog = [e for e in observations['events'] if e['id'] in requested]
    groups = []
    for group in observations['clustering']['groups']:
        ids = [identity for identity in group['event_ids'] if identity in requested]
        if ids:groups.append(dict(group,event_ids=ids,count=len(ids)))
    parameters = observations['clustering']['parameters']
    profile = tectonic_profile()
    config = gemini_configuration(body.agent)
    ai_enabled = bool(config.get('enabled') and config.get('encrypted_key'))
    if body.agent == 'advanced' and not ai_enabled:
        raise HTTPException(422,'Second agent is not configured and enabled')
    operation = {'tool':'model_observed_layers','arguments':{},'model':'local_geometry_engine'}
    if ai_enabled:
        try:
            from adapters.llm_adapter import for_config
            operation = for_config(config).request_modeling_tool(config['model'],decrypt_key(config['encrypted_key']),
                {'observation_count':len(catalog),'groups':[{'number':g['number'],'count':g['count']} for g in groups],
                 'parameters':parameters,'profile':profile.model_dump()})
        except Exception:
            raise HTTPException(502,'Selected agent could not invoke modeling; existing view is preserved') from None
    # Tool execution: observed coordinates and protected coefficients only.
    volume = model_volume(catalog,groups,parameters['eps_km'],parameters['depth_eps_km'],profile)
    scoped = dict(observations,events=catalog,volume=volume)
    from research.physical_routes import summary as physical_summary
    scoped['research']={'physical_observations':physical_summary()}
    report = inspect_evidence(scoped,tectonic_analysis(),dict(body.scope.model_dump(),event_ids=sorted(requested)))
    report.update(run_id=str(uuid4()),agent=body.agent,model=operation['model'],operation=operation)
    if ai_enabled:
        try:
            report['ai_commentary'] = for_config(config).explain_report(config['model'],decrypt_key(config['encrypted_key']),report,body.language)
        except Exception:
            report['commentary_status'] = 'unavailable_geometry_preserved'
    with Session() as session:
        session.add(Setting(key='agent_run_'+report['run_id'],value=json.dumps(report)))
        session.commit()
    return {'volume':volume,'report':report,'agent':body.agent,'model':operation['model']}

# Additive civil/research routes; existing endpoints and authentication remain intact.
from research.routes import router as research_router
app.include_router(research_router)
from research.physical_routes import router as physical_router
app.include_router(physical_router)
