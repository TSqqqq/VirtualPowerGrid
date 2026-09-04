"""FastAPI entry point for the lightweight vehicle-grid-carbon system."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

# Allow `python backend/app/main.py` as well as `uvicorn backend.app.main:app`.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.models import EventIngestRequest, ForecastRequest, PolicyCreate, PolicyRuleCreate
from backend.app.services.kg_service import KGService
from backend.app.services.policy_service import PolicyService


app = FastAPI(title="车·网·碳实时知识图谱系统", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

kg_service = KGService(ROOT / "grid_kg.json", ROOT / "data")
policy_service = PolicyService()


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/status")
def status() -> Any:
    return kg_service.status()


@app.get("/api/kg/snapshot")
def kg_snapshot(include_events: bool = True, station_id: str | None = None) -> Any:
    try:
        return kg_service.graph_snapshot_for_station(station_id) if station_id else kg_service.snapshot(include_events=include_events)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/metrics/overview")
def metrics_overview() -> Any:
    return kg_service.overview()


@app.get("/api/metrics/latency")
def metrics_latency() -> dict[str, Any]:
    metrics = kg_service.overview()
    return {
        "average_ms": metrics.average_response_ms,
        "p95_ms": metrics.p95_response_ms,
        "threshold_ms": 5000,
        "status": "normal" if metrics.p95_response_ms <= 5000 else "warning",
        "updated_at": metrics.updated_at,
    }


@app.get("/api/replay/status")
def replay_status() -> Any:
    return kg_service.replay_status()


@app.post("/api/replay/start")
def start_replay() -> dict[str, Any]:
    return {"started": kg_service.start_replay(), "replay": kg_service.replay_status()}


@app.post("/api/replay/stop")
def stop_replay() -> dict[str, Any]:
    return {"stopped": kg_service.stop_replay(), "replay": kg_service.replay_status()}


@app.post("/api/replay/reset")
def reset_replay() -> dict[str, Any]:
    kg_service.reset(auto_start=True)
    return {"status": "reset", "replay": kg_service.replay_status()}


@app.get("/api/stations")
def stations(station_id: str | None = None) -> Any:
    try:
        return kg_service.station_metrics(station_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/stations/{station_id}/power-series")
def station_power_series(station_id: str, horizon_minutes: int = 30) -> Any:
    try:
        return kg_service.power_series(station_id=station_id, horizon_minutes=horizon_minutes)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/stations/{station_id}/chargers")
def station_chargers(station_id: str) -> Any:
    if station_id not in {item.station_id for item in kg_service.station_metrics()}:
        raise HTTPException(status_code=404, detail="站点不存在")
    return kg_service.station_charger_state(station_id)


@app.get("/api/events/recent")
def recent_events() -> Any:
    return {"events": kg_service.recent_events()}


@app.post("/api/events")
def ingest_event(payload: EventIngestRequest) -> Any:
    try:
        return kg_service.ingest(payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/power/series")
def power_series(station_id: str | None = None, horizon_minutes: int = 30) -> Any:
    try:
        return kg_service.power_series(station_id=station_id, horizon_minutes=horizon_minutes)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/forecast/power")
def forecast_power(payload: ForecastRequest) -> Any:
    try:
        return kg_service.power_series(
            station_id=payload.station_id,
            horizon_minutes=payload.horizon_minutes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/simulator/start")
def start_simulator() -> dict[str, Any]:
    return {"started": kg_service.start_simulator()}


@app.post("/api/simulator/stop")
def stop_simulator() -> dict[str, Any]:
    return {"stopped": kg_service.stop_simulator()}


@app.post("/api/simulator/reset")
def reset_simulator() -> dict[str, str]:
    kg_service.stop_simulator()
    kg_service.reset(auto_start=True)
    return {"status": "reset"}


@app.get("/api/policies")
def list_policies() -> Any:
    return policy_service.list()


@app.post("/api/policies")
def create_policy(payload: PolicyCreate) -> Any:
    return policy_service.create(payload)


@app.post("/api/policies/rules")
def create_policy_rule(payload: PolicyRuleCreate) -> Any:
    policy = policy_service.create_rule(payload)
    if policy.status == "已发布":
        kg_service.install_policy(policy.model_dump())
    return policy


@app.post("/api/policies/upload")
async def upload_policy(file: UploadFile = File(...)) -> Any:
    content = (await file.read()).decode("utf-8", errors="ignore")
    title = file.filename or "导入政策"
    return policy_service.create(PolicyCreate(title=title, source=title, content=content))


@app.post("/api/policies/{policy_id}/publish")
def publish_policy(policy_id: str) -> Any:
    try:
        policy = policy_service.publish(policy_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="政策不存在") from exc
    kg_service._publish({"type": "policy_applied", "policy": policy.model_dump()})
    kg_service.install_policy(policy.model_dump())
    return policy


@app.post("/api/policies/{policy_id}/rollback")
def rollback_policy(policy_id: str) -> Any:
    try:
        policy = policy_service.rollback(policy_id)
        kg_service.remove_policy(policy.id)
        return policy
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="政策不存在") from exc


@app.websocket("/ws/realtime")
async def realtime_socket(websocket: WebSocket) -> None:
    await websocket.accept()
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def enqueue(message: dict[str, Any]) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, message)

    kg_service.subscribe(enqueue)
    try:
        await websocket.send_json(
            {
                "type": "snapshot",
                "snapshot": kg_service.snapshot(include_events=True).model_dump(),
                "metrics": kg_service.overview().model_dump(),
                "replay": kg_service.replay_status().model_dump(),
                "station_metrics": [item.model_dump() for item in kg_service.station_metrics()],
                "recent_events": kg_service.recent_events(),
            }
        )
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=20)
                await websocket.send_json(message)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "heartbeat"})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        kg_service.unsubscribe(enqueue)


# Serve a built frontend when one exists. In development Vite serves the UI.
frontend_dist = ROOT / "frontend" / "dist"
if frontend_dist.exists():
    app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")

    @app.get("/{path:path}")
    def frontend(path: str) -> FileResponse:
        candidate = frontend_dist / path
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(frontend_dist / "index.html")
