"""API data models for the lightweight vehicle-grid-carbon demo."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class GraphNode(BaseModel):
    id: str
    type: str
    label: str
    group: Literal["vehicle", "grid", "carbon", "policy", "event"]
    status: str = "normal"
    metrics: dict[str, float] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    type: str
    status: str = "normal"
    metrics: dict[str, float] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)


class GraphSnapshot(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    updated_at: str
    version: int


class OverviewMetrics(BaseModel):
    total_power_kw: float
    capacity_kw: float
    load_rate: float
    active_sessions: int
    online_chargers: int
    carbon_emission_kg: float
    carbon_intensity: float
    average_response_ms: float
    p95_response_ms: float
    events_processed: int
    raw_updates_processed: int = 0
    events_started: int = 0
    events_closed: int = 0
    capacity_status: str = "normal"
    active_events: int = 0
    updated_at: str


class PowerPoint(BaseModel):
    timestamp: str
    actual_kw: float | None = None
    predicted_kw: float | None = None
    upper_kw: float | None = None
    lower_kw: float | None = None


class PowerSeries(BaseModel):
    station_id: str | None = None
    points: list[PowerPoint]
    model: str
    capacity_kw: float = 0.0
    current_power_kw: float = 0.0
    updated_at: str


class StationCharger(BaseModel):
    charger_id: str
    current_power_kw: float
    is_occupied: bool
    status: str
    current_soc: float
    active_events: list[dict[str, Any]] = Field(default_factory=list)


class StationChargerResponse(BaseModel):
    station_id: str
    total_power_kw: float
    chargers: list[StationCharger]
    raw_total_power_kw: float | None = None


class ForecastRequest(BaseModel):
    station_id: str | None = None
    horizon_minutes: int = Field(default=30, ge=5, le=120)


class PolicyCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    source: str = "用户导入"
    content: str = Field(min_length=1)


class PolicyRuleCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1)
    rule_type: Literal["MAX_LOAD_RATE", "MAX_POWER_KW", "MAX_CHARGER_POWER_KW", "CARBON_INTENSITY"]
    value: float = Field(gt=0)
    unit: str = "ratio"
    target_station_id: str | None = None
    auto_publish: bool = True


class PolicyDraft(BaseModel):
    id: str
    title: str
    source: str
    status: str
    content: str
    constraints: list[dict[str, Any]]
    confidence: float
    affected_nodes: list[str]
    executable: bool = False
    rule_type: str | None = None
    enforcement: str | None = None
    violation_count: int = 0
    last_violation_at: str | None = None
    enforcement_state: str = "未触发"
    created_at: str
    updated_at: str


class EventIngestRequest(BaseModel):
    charger_id: str
    station_id: str | None = None
    power_kw: float = Field(ge=0)
    soc: float = Field(ge=0, le=100)
    target_soc: float = Field(default=80, ge=0, le=100)
    carbon_intensity: float = Field(default=0.5, ge=0)
    timestamp: str | None = None


class EventIngestResponse(BaseModel):
    event_id: str
    sequence: int
    processing_ms: float
    node_updates: list[GraphNode]
    metric_update: OverviewMetrics
    recent_events: list[dict[str, Any]] = Field(default_factory=list)
    graph_delta: "GraphDelta | None" = None


class SystemStatus(BaseModel):
    connected: bool
    simulator_running: bool
    last_event_at: str | None
    version: int
    replay: "ReplayStatus | None" = None


class StationMetrics(BaseModel):
    station_id: str
    location: str
    dataset: str | None = None
    current_power_kw: float
    capacity_kw: float
    load_rate: float
    active_sessions: int
    available_ports: int
    total_ports: int
    status: str
    raw_updates: int = 0
    active_events: int = 0


class ReplayStatus(BaseModel):
    state: str
    sim_second: int
    total_seconds: int
    raw_rows_total: int
    raw_updates_processed: int
    frame_rows: int


class GraphDelta(BaseModel):
    nodes_added: list[GraphNode] = Field(default_factory=list)
    nodes_updated: list[GraphNode] = Field(default_factory=list)
    nodes_removed: list[str] = Field(default_factory=list)
    edges_added: list[GraphEdge] = Field(default_factory=list)
    edges_updated: list[GraphEdge] = Field(default_factory=list)
    edges_removed: list[str] = Field(default_factory=list)
