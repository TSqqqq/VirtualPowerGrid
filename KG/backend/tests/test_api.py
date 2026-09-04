from fastapi.testclient import TestClient
from pathlib import Path

from backend.app.main import app
from backend.app.models import EventIngestRequest
from backend.app.services.kg_service import KGService


client = TestClient(app)


def test_health_and_snapshot():
    assert client.get("/api/health").json() == {"status": "ok"}
    response = client.get("/api/kg/snapshot")
    assert response.status_code == 200
    body = response.json()
    assert "nodes" in body
    assert "edges" in body
    assert any(node["type"] == "STATION" for node in body["nodes"])


def test_overview_and_power_series():
    overview = client.get("/api/metrics/overview")
    assert overview.status_code == 200
    assert overview.json()["capacity_kw"] >= 0
    power = client.get("/api/power/series?horizon_minutes=15")
    assert power.status_code == 200
    assert power.json()["points"]


def test_policy_lifecycle():
    created = client.post(
        "/api/policies",
        json={
            "title": "高峰负载约束",
            "source": "测试",
            "content": "高峰时段站点负载率不得超过 80%",
        },
    )
    assert created.status_code == 200
    policy = created.json()
    assert policy["constraints"][0]["constraint_type"] == "MAX_LOAD_RATE"

    published = client.post(f"/api/policies/{policy['id']}/publish")
    assert published.status_code == 200
    assert published.json()["status"] == "已发布"


def test_catalog_uses_all_source_rows_and_frames():
    service = KGService(Path("grid_kg.json"), Path("data"))
    assert service.catalog.total_rows == 869883
    assert service.catalog.total_frames == 60
    assert {item["location"] for item in service.catalog.station_summary()} == {
        "HIGHWAY", "RESIDENTIAL", "OFFICE", "COMMERCIAL"
    }


def test_replay_releases_power_and_respects_capacity():
    service = KGService(Path("grid_kg.json"), Path("data"))
    for index in range(service.catalog.total_frames):
        service._process_frame(service.catalog.frame(index), index + 1, service.catalog.total_frames)
        metrics = service.overview()
        assert metrics.total_power_kw <= metrics.capacity_kw
        assert 0 <= metrics.load_rate <= 1
    metrics = service.overview()
    assert metrics.raw_updates_processed == service.catalog.total_rows
    assert metrics.total_power_kw == 0
    assert metrics.active_sessions == 0
    assert metrics.events_closed > 0


def test_station_filter_returns_one_station():
    service = KGService(Path("grid_kg.json"), Path("data"))
    stations = service.station_metrics("Station_1")
    assert len(stations) == 1
    assert stations[0].station_id == "Station_1"


def test_station_power_matches_physical_charger_sum():
    service = KGService(Path("grid_kg.json"), Path("data"), publish_interval_frames=1)
    service._process_frame(service.catalog.frame(0), 1, service.catalog.total_frames)
    station = service.station_metrics("Station_1")[0]
    breakdown = service.station_charger_state("Station_1")
    charger_sum = round(sum(item.current_power_kw for item in breakdown.chargers if item.is_occupied), 2)
    assert station.current_power_kw == charger_sum
    assert breakdown.total_power_kw == charger_sum


def test_graph_delta_removes_closed_event_nodes_and_edges():
    service = KGService(Path("grid_kg.json"), Path("data"), publish_interval_frames=1)
    messages = []
    service.subscribe(messages.append)
    for index in range(service.catalog.total_frames):
        service._process_frame(service.catalog.frame(index), index + 1, service.catalog.total_frames)
    assert any(message.get("graph_delta", {}).get("nodes_removed") for message in messages)
    assert any(message.get("graph_delta", {}).get("edges_removed") for message in messages)


def test_builtin_rule_is_executable_and_applies_limit():
    service = KGService(Path("grid_kg.json"), Path("data"))
    policy = {
        "id": "RULE-TEST",
        "status": "已发布",
        "executable": True,
        "title": "单桩测试限流",
        "constraints": [{"constraint_type": "MAX_CHARGER_POWER_KW", "value": 1, "target_station_id": None}],
    }
    service.install_policy(policy)
    charger_id = next(iter(service._charger_lookup))
    station_id = service._charger_station[charger_id]
    service.ingest(EventIngestRequest(charger_id=charger_id, station_id=station_id, power_kw=10, soc=50))
    assert service._charger_lookup[charger_id]["attributes"]["current_power_kW"] <= 1.01
