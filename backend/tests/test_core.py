from datetime import datetime, timezone
from fastapi.testclient import TestClient
from main import app, Session, Event, health
from adapters.feeds import parse_igc, parse_usgs
from engine.layers import depth_layer

client = TestClient(app)

def test_depth_boundaries():
    assert [depth_layer(x) for x in [0, 15, 15.01, 30, 30.01]] == ["shallow", "shallow", "intermediate", "intermediate", "deep"]

def test_igc_time_and_revision_identity():
    def html(lat, status):
        return f"<table><tr><td>{status}</td><td>2026-10-10</td><td>1:45:05PM</td><td>{lat}</td><td>-80.6</td><td>15km</td><td>4.6</td><td>Panamá</td></tr></table>"
    a, b = parse_igc(html(7.5, "PRELIMINAR"))[0], parse_igc(html(7.6, "REVISADO"))[0]
    assert a["timestamp"] == "2026-10-10T18:45:05+00:00"
    assert a["id"] == b["id"] and b["status"] == "reviewed"

def test_usgs_coordinates_and_null_magnitude():
    feature = {"id":"abc", "properties":{"time":0,"mag":3,"status":"reviewed"}, "geometry":{"coordinates":[-80,8,20]}}
    event = parse_usgs({"features":[feature]})[0]
    assert event["latitude"] == 8 and event["longitude"] == -80
    feature["properties"]["mag"] = None
    assert parse_usgs({"features":[feature]}) == []

def test_admin_denied_and_login(monkeypatch):
    assert client.put("/api/admin/config", json={"active_adapter":"usgs"}).status_code == 401
    monkeypatch.setenv("ADMIN_DEFAULT_PASSWORD", "correct-password")
    monkeypatch.setenv("JWT_SECRET_KEY", "s"*40)
    assert client.post("/api/admin/login",json={"password":"incorrect"}).status_code == 401
    token = client.post("/api/admin/login",json={"password":"correct-password"}).json()["token"]
    assert client.put("/api/admin/config",headers={"Authorization":f"Bearer {token}"},json={"active_adapter":"invalid"}).status_code == 422


def test_persistence_filters_and_source_isolation(monkeypatch):
    monkeypatch.setenv("ACTIVE_ADAPTER", "igc")
    from main import events
    stamp = datetime.now(timezone.utc).isoformat()
    with Session() as session:
        for identity, source, depth in [("igc:a", "igc", 15), ("igc:b", "igc", 30), ("usgs:a", "usgs", 5)]:
            session.merge(Event(id=identity, source_id=source, timestamp=stamp, latitude=8, longitude=-80, depth=depth, magnitude=4, status="reviewed", place="Panama", url="https://example.org"))
        session.commit()
    result = events(days=1, min_magnitude=3, layer="shallow")
    assert len(result["events"]) == 1
    assert result["events"][0]["id"] == "igc:a"
    assert result["events"][0]["h3_cell"]

def test_ingestion_failure_retains_observations(monkeypatch):
    import main
    import pytest
    def unavailable(source):
        raise RuntimeError("offline")
    monkeypatch.setattr(main, "fetch_events", unavailable)
    with pytest.raises(RuntimeError):
        main.synchronize()
    assert main.health["error"] is not None
    with Session() as session:
        session.merge(Event(id="igc:retained", source_id="igc", timestamp=datetime.now(timezone.utc).isoformat(), latitude=8, longitude=-80, depth=10, magnitude=4, status="reviewed", place="Panama", url="https://example.org"))
        session.commit()
    assert main.events(days=1, min_magnitude=3, layer="all")["events"]

def test_malformed_igc_is_not_silently_accepted():
    import pytest
    with pytest.raises(ValueError):
        parse_igc("<html>Maintenance</html>")
