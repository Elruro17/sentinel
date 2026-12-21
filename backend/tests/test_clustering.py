from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from engine.clustering import cluster_events
from main import app, Session, Setting, Event, ClusteringConfiguration


def event(identity, lat, lon, depth=10, magnitude=3):
    return {"id": identity, "latitude": lat, "longitude": lon, "depth": depth,
            "magnitude": magnitude, "timestamp": "2026-10-10T12:00:00+00:00"}


def test_groups_statistics_noise_and_input_order():
    observations = [event("a", 8, -80, 5, 4.5), event("b", 8.01, -80, 15), event("c", 8.02, -80, 35),
                    event("d", 9, -81), event("e", 9.01, -81), event("f", 9.02, -81), event("noise", 0, 0)]
    result, memberships = cluster_events(observations, eps_km=5, min_samples=3, depth_eps_km=40)
    assert len(result["groups"]) == 2
    assert result["noise_count"] == 1 and result["analyzed_count"] == 7
    assert memberships["noise"] is None
    group = next(group for group in result["groups"] if "a" in group["event_ids"])
    assert group["count"] == 3 and group["max_magnitude"] == 4.5
    assert group["min_depth"] == 5 and group["max_depth"] == 35
    assert cluster_events(list(reversed(observations)), eps_km=5, min_samples=3, depth_eps_km=40) == (result, memberships)


def test_distance_is_kilometers_and_not_degrees():
    # 0.1 degree latitude is approximately 11.1 km.
    points = [event("a", 8, -80), event("b", 8.1, -80)]
    assert len(cluster_events(points, eps_km=12, min_samples=2)[0]["groups"]) == 1
    assert len(cluster_events(points, eps_km=10, min_samples=2)[0]["groups"]) == 0


def test_dateline_distance_and_spherical_center():
    points = [event("a", 0, 179.99), event("b", 0, -179.99)]
    result, _ = cluster_events(points, eps_km=3, min_samples=2)
    assert len(result["groups"]) == 1
    assert abs(result["groups"][0]["longitude"]) > 179


def test_empty_and_insufficient_observations():
    assert cluster_events([])[0]["groups"] == []
    result, membership = cluster_events([event("single", 8, -80)])
    assert result["noise_count"] == 1 and membership == {"single": None}


@pytest.mark.parametrize("parameters", [{"eps_km":0}, {"eps_km":201}, {"eps_km":float("nan")}, {"depth_eps_km":0}, {"depth_eps_km":101}, {"depth_eps_km":float("inf")},
                                        {"min_samples":1}, {"min_samples":101}, {"min_samples":2.5}])
def test_parameter_limits(parameters):
    with pytest.raises(ValueError):
        ClusteringConfiguration(**parameters)


def test_admin_only_parameters_persist_and_apply(monkeypatch):
    client = TestClient(app)
    body = {"eps_km": 12, "min_samples": 2, "depth_eps_km": 40}
    assert client.put("/api/admin/clustering", json=body).status_code == 401
    assert client.get("/api/clustering/config").status_code == 200
    monkeypatch.setenv("ADMIN_DEFAULT_PASSWORD", "test-admin-password")
    monkeypatch.setenv("JWT_SECRET_KEY", "x" * 40)
    token = client.post("/api/admin/login", json={"password":"test-admin-password"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.put("/api/admin/clustering", json={"eps_km":-1, "min_samples":2}, headers=headers).status_code == 422
    assert client.put("/api/admin/clustering", json=body, headers=headers).status_code == 200
    assert client.get("/api/clustering/config").json() == body
    stamp = datetime.now(timezone.utc).isoformat()
    try:
        with Session() as session:
            for identity, depth in [("cluster:shallow", 5), ("cluster:deep", 40)]:
                session.merge(Event(id=identity, latitude=8, longitude=-80, depth=depth, magnitude=9,
                                    timestamp=stamp, source_id="igc", status="reviewed", place="test", url="https://example.org"))
            session.commit()
        all_layers = client.get("/api/events?min_magnitude=8").json()
        assert all_layers["clustering"]["parameters"] == body
        assert all_layers["clustering"]["groups"][0]["count"] == 2
        assert all(item["cluster_id"] for item in all_layers["events"])
        depth_filtered = client.get("/api/events?min_magnitude=8&min_depth=5&max_depth=5").json()
        assert len(depth_filtered["events"]) == 1
        assert depth_filtered["volume"]["points"][0]["position"][2] == 5
        assert depth_filtered["clustering"]["noise_count"] == 1
        assert client.get("/api/events?min_depth=20&max_depth=10").status_code == 422
        filtered = client.get("/api/events?min_magnitude=8&layer=shallow").json()
        assert filtered["clustering"]["groups"] == []
        assert filtered["clustering"]["noise_count"] == 1
        assert filtered["events"][0]["cluster_id"] is None
    finally:
        with Session() as session:
            setting = session.get(Setting, "clustering")
            if setting:
                session.delete(setting)
            for identity in ["cluster:shallow", "cluster:deep"]:
                item = session.get(Event, identity)
                if item:
                    session.delete(item)
            session.commit()


def test_neighbor_chaining_can_span_beyond_eps():
    observations = [event(str(index), 8 + index * 0.05, -80) for index in range(4)]
    result, _ = cluster_events(observations, eps_km=6, min_samples=2)
    assert len(result["groups"]) == 1
    assert result["groups"][0]["count"] == 4


def test_same_epicenter_different_depths_separate_and_vertical_boundary():
    points = [event("a",8,-80,5),event("b",8,-80,8),event("c",8,-80,40),event("d",8,-80,42)]
    result, membership = cluster_events(points, min_samples=2, depth_eps_km=3)
    assert len(result["groups"]) == 2
    assert membership["a"] == membership["b"] != membership["c"] == membership["d"]
    assert len(cluster_events(points[:2], min_samples=2, depth_eps_km=2.9)[0]["groups"]) == 0
