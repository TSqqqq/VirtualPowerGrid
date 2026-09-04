"""Runtime KG projection for the four station telemetry datasets."""

from __future__ import annotations

import copy
import json
import math
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.app.models import (
    EventIngestRequest,
    EventIngestResponse,
    GraphEdge,
    GraphDelta,
    GraphNode,
    GraphSnapshot,
    OverviewMetrics,
    PowerPoint,
    PowerSeries,
    SystemStatus,
    ReplayStatus,
    StationCharger,
    StationChargerResponse,
    StationMetrics,
)
from backend.app.services.data_catalog import DataCatalog, TelemetryRow
from backend.app.services.replay_engine import ReplayEngine


UTC = timezone.utc


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def node_group(node_type: str) -> str:
    value = node_type.upper()
    if value in {"REGION", "GRID_NODE", "STATION", "CHARGER"}:
        return "grid"
    if value in {"VEHICLE", "CAR"}:
        return "vehicle"
    if value in {"CARBON", "CARBON_SOURCE", "CARBON_FACTOR"}:
        return "carbon"
    if value in {"POLICY", "CONSTRAINT"}:
        return "policy"
    return "event"


class KGService:
    """Keep the existing KG topology and project all CSV rows onto it.

    The browser receives compact aggregates, while ``raw_updates_processed``
    counts every source row consumed by the replay engine.
    """

    def __init__(self, kg_path: Path, data_dir: Path, publish_interval_frames: int = 4) -> None:
        self.kg_path = kg_path
        self.data_dir = data_dir
        self._lock = threading.RLock()
        self._subscribers: set[Callable[[dict[str, Any]], None]] = set()
        self._latencies: deque[float] = deque(maxlen=1000)
        self._power_history: deque[dict[str, Any]] = deque(maxlen=180)
        self._recent_events: deque[dict[str, Any]] = deque(maxlen=12)
        self._kg_template = self._load_kg()
        self._kg = copy.deepcopy(self._kg_template)
        self.catalog = DataCatalog(data_dir)
        self._publish_interval_frames = max(1, publish_interval_frames)
        self._events_processed = 0
        self._raw_updates_processed = 0
        self._events_started = 0
        self._events_closed = 0
        self._carbon_intensity = 0.5
        self._sequence = 0
        self._version = 1
        self._last_event_at: str | None = None
        self._sim_second = 0
        self._replay_state = "idle"
        self._active_sessions: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._physical_session_demand: dict[str, dict[tuple[str, str, str], float]] = {}
        self._physical_session_power: dict[str, dict[tuple[str, str, str], float]] = {}
        self._logical_session_state: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._logical_last_row: dict[tuple[str, str, str], TelemetryRow] = {}
        self._active_event_nodes: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._active_event_keys_by_charger: dict[str, set[tuple[str, str, str]]] = {}
        self._last_frame_events: list[dict[str, Any]] = []
        self._pending_event_messages: list[dict[str, Any]] = []
        self._last_node_state: dict[str, GraphNode] = {}
        self._last_edge_state: dict[str, GraphEdge] = {}
        self._policies: dict[str, dict[str, Any]] = {}
        self._charger_station: dict[str, str] = {}
        self._source_to_chargers: dict[tuple[str, str], str] = {}
        self._charger_lookup: dict[str, dict[str, Any]] = {}
        self._station_lookup: dict[str, dict[str, Any]] = {}
        self._build_lookups()
        self._seed_history()
        self.replay = ReplayEngine(self.catalog, self._process_frame, self._on_replay_state)
        self._refresh_serialized_state()

    def _load_kg(self) -> dict[str, Any]:
        try:
            with self.kg_path.open("r", encoding="utf-8") as file:
                return json.load(file)
        except (FileNotFoundError, json.JSONDecodeError):
            return {"RelationType": [], "Entities": {}, "Events": {}, "Relations": {}}

    def _seed_history(self) -> None:
        """Create a compact, non-empty initial chart from the catalog."""
        for stat in self.catalog.stats:
            source_rows = [row for row in self.catalog.rows if row.dataset == stat.name]
            if not source_rows:
                continue
            sample = source_rows[min(len(source_rows) - 1, len(source_rows) // 2)]
            self._power_history.append(
                {
                    "timestamp": now_iso(),
                    "actual_kw": 0.0,
                    "predicted_kw": max(0.0, sample.power_kw),
                    "station_id": stat.station_id,
                }
            )

    def _build_lookups(self) -> None:
        """Index topology once and deterministically map source chargers."""
        self._charger_lookup = {
            str(entity.get("id")): entity
            for entity in self._kg.get("Entities", {}).values()
            if entity.get("type") == "CHARGER" and entity.get("id")
        }
        self._station_lookup = {
            str(entity.get("id")): entity
            for entity in self._kg.get("Entities", {}).values()
            if entity.get("type") == "STATION" and entity.get("id")
        }
        for charger_id in self._charger_lookup:
            station_id = self._station_for_charger(charger_id)
            if station_id:
                self._charger_station[charger_id] = station_id

        # Source charger IDs are local to each CSV. Match sorted source IDs to
        # sorted physical chargers at the corresponding station.
        station_chargers: dict[str, list[str]] = {}
        for charger_id, station_id in self._charger_station.items():
            station_chargers.setdefault(station_id, []).append(charger_id)
        for values in station_chargers.values():
            values.sort(key=self._numeric_suffix)
        source_ids: dict[str, list[str]] = {}
        for row in self.catalog.rows:
            source_ids.setdefault(row.dataset, []).append(row.source_charger_id)
        for dataset, ids in source_ids.items():
            unique_ids = sorted(set(ids), key=self._source_sort_key)
            station_id = next((row.station_id for row in self.catalog.rows if row.dataset == dataset), None)
            if not station_id:
                continue
            for source_id, charger_id in zip(
                unique_ids[: len(station_chargers.get(station_id, []))],
                station_chargers.get(station_id, []),
            ):
                self._source_to_chargers[(dataset, source_id)] = charger_id

        # Some source files intentionally contain more logical charger IDs
        # than the compact topology template has ports. Reuse the physical
        # ports deterministically so every source row still contributes to the
        # aggregate load and update counters.
        for dataset, ids in source_ids.items():
            station_id = next((row.station_id for row in self.catalog.rows if row.dataset == dataset), None)
            available = station_chargers.get(station_id or "", [])
            if not available:
                continue
            for offset, source_id in enumerate(sorted(set(ids), key=self._source_sort_key)):
                self._source_to_chargers.setdefault(
                    (dataset, source_id), available[offset % len(available)]
                )

        # Keep the visual topology compact, but retain a separate logical
        # session for every source charger so all rows can affect counters and
        # lifecycle statistics even when a dataset has more IDs than ports.

    @staticmethod
    def _numeric_suffix(value: str) -> int:
        try:
            return int(str(value).rsplit("_", 1)[-1])
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _source_sort_key(value: str) -> tuple[int, str]:
        try:
            return int(value), str(value)
        except (TypeError, ValueError):
            return 0, str(value)

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            self._subscribers.add(callback)

    def unsubscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            self._subscribers.discard(callback)

    def _publish(self, message: dict[str, Any]) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        for callback in subscribers:
            try:
                callback(message)
            except Exception:
                # A disconnected WebSocket must not interrupt KG updates.
                continue

    def _entity_by_id(self, entity_id: str) -> tuple[str, dict[str, Any]] | None:
        for key, entity in self._kg.get("Entities", {}).items():
            if entity.get("id") == entity_id:
                return key, entity
        for key, entity in self._kg.get("Events", {}).items():
            if entity.get("id") == entity_id:
                return key, entity
        return None

    def _all_entities(self) -> list[dict[str, Any]]:
        return [
            *self._kg.get("Entities", {}).values(),
            *self._kg.get("Events", {}).values(),
        ]

    def _station_for_charger(self, charger_id: str) -> str | None:
        found = self._entity_by_id(charger_id)
        if not found:
            return None
        _, charger = found
        for relation_id in charger.get("attributes", {}).get("src_relation_ids", []):
            relation = self._kg.get("Relations", {}).get(str(relation_id), {})
            if relation.get("type") == "LOCATED_IN":
                target = relation.get("target_id")
                target_entity = self._kg.get("Entities", {}).get(str(target), {})
                return target_entity.get("id")
        return None

    def _station_chargers(self, station_id: str) -> list[dict[str, Any]]:
        return [
            entity
            for charger_id, entity in self._charger_lookup.items()
            if self._charger_station.get(charger_id) == station_id
        ]

    def _node_status(self, entity: dict[str, Any]) -> str:
        attrs = entity.get("attributes", {})
        if attrs.get("is_interference") or attrs.get("policy_violation"):
            return "alert"
        if entity.get("type") == "STATION":
            capacity = as_float(attrs.get("max_power_kW"))
            current = as_float(attrs.get("current_power_kW"))
            if capacity and current / capacity >= 0.8:
                return "critical" if current / capacity >= 0.95 else "warning"
        if entity.get("type") == "CHARGER" and attrs.get("is_occupied"):
            return "active"
        return "normal"

    def install_policy(self, policy: dict[str, Any]) -> None:
        with self._lock:
            if policy.get("status") == "已发布" and policy.get("executable"):
                self._policies[policy["id"]] = dict(policy)
                self._publish({"type": "policy_applied", "policy": policy})

    def remove_policy(self, policy_id: str) -> None:
        with self._lock:
            self._policies.pop(policy_id, None)
            self._publish({"type": "policy_removed", "policy_id": policy_id})

    def _policy_limit(self, station_id: str, charger_id: str, rated: float) -> float | None:
        _ = rated
        limit: float | None = None
        system_power = sum(
            as_float(item.get("attributes", {}).get("current_power_kW"))
            for item in self._charger_lookup.values()
            if item.get("attributes", {}).get("is_occupied")
        )
        for policy in self._policies.values():
            if policy.get("status") != "已发布":
                continue
            for constraint in policy.get("constraints", []):
                target_station = constraint.get("target_station_id")
                if target_station and target_station != station_id:
                    continue
                rule_type = constraint.get("constraint_type")
                value = as_float(constraint.get("value"), 0.0)
                if rule_type == "MAX_POWER_KW":
                    remaining = max(0.0, value - (system_power - as_float(
                        self._charger_lookup.get(charger_id, {}).get("attributes", {}).get("current_power_kW")
                    )))
                    limit = remaining if limit is None else min(limit, remaining)
                elif rule_type == "MAX_CHARGER_POWER_KW" and charger_id:
                    limit = value if limit is None else min(limit, value)
                elif rule_type == "MAX_LOAD_RATE" and station_id in self._station_lookup:
                    capacity = as_float(self._station_lookup[station_id].get("attributes", {}).get("max_power_kW"))
                    if capacity:
                        candidate = capacity * (value / 100 if value > 1 else value)
                        limit = candidate if limit is None else min(limit, candidate)
        return limit

    def _logical_session_key(self, row: TelemetryRow) -> tuple[str, str, str]:
        return (row.dataset, row.episode_id, row.source_charger_id)

    def _set_session_power(
        self,
        key: tuple[str, str, str],
        charger_id: str,
        requested_power: float,
        rated_power: float,
    ) -> float:
        """Allocate one physical port's output among its logical sessions.

        Source rows describe logical episodes, while the compact KG may expose
        fewer physical ports.  A deterministic proportional allocation keeps
        every active episode visible without allowing a reused port to exceed
        its rated power.
        """
        demand = self._physical_session_demand.setdefault(charger_id, {})
        if requested_power <= 0.01:
            demand.pop(key, None)
        else:
            demand[key] = max(0.0, requested_power)
        total_requested = sum(demand.values())
        cap = max(0.0, rated_power)
        factor = min(1.0, cap / total_requested) if total_requested and cap else 0.0
        sessions = self._physical_session_power.setdefault(charger_id, {})
        sessions.clear()
        sessions.update({session_key: value * factor for session_key, value in demand.items()})
        if not demand:
            self._physical_session_demand.pop(charger_id, None)
            self._physical_session_power.pop(charger_id, None)
        return sessions.get(key, 0.0)

    def _reallocate_physical_charger(self, charger_id: str) -> None:
        demand = self._physical_session_demand.get(charger_id, {})
        if not demand:
            self._physical_session_power.pop(charger_id, None)
            return
        rated = max(
            0.0,
            as_float(self._charger_lookup[charger_id].get("attributes", {}).get("rated_power_kW")),
        )
        total_requested = sum(demand.values())
        factor = min(1.0, rated / total_requested) if total_requested and rated else 0.0
        allocated = {key: value * factor for key, value in demand.items()}
        self._physical_session_power[charger_id] = allocated
        for key, effective in allocated.items():
            state = self._logical_session_state.get(key)
            if state is not None:
                state["effective_power_kw"] = effective
            event = self._active_event_nodes.get(key)
            if event is not None:
                event["effective_power_kw"] = round(effective, 5)

    def _set_logical_session(
        self,
        row: TelemetryRow,
        charger_id: str,
        effective_power: float,
        active: bool,
        timestamp: str,
    ) -> tuple[bool, bool]:
        """Update logical session state and return its active transition."""
        key = self._logical_session_key(row)
        previous = self._logical_session_state.get(key, {})
        previous_active = bool(previous.get("active"))
        if active:
            self._logical_session_state[key] = {
                "active": True,
                "charger_id": charger_id,
                "station_id": row.station_id,
                "requested_power_kw": row.power_kw,
                "effective_power_kw": effective_power,
                "soc_percent": row.soc_percent,
                "updated_at": timestamp,
            }
            self._active_sessions[key] = {
                "charger_id": charger_id,
                "station_id": row.station_id,
            }
        else:
            self._logical_session_state.pop(key, None)
            self._active_sessions.pop(key, None)
            self._logical_last_row.pop(key, None)
        return active and not previous_active, previous_active and not active

    def _session_power(self, key: tuple[str, str, str]) -> float:
        session = self._active_sessions.get(key)
        if session is None:
            return 0.0
        return as_float(
            self._physical_session_power.get(str(session.get("charger_id")), {}).get(key)
        )

    def _refresh_physical_charger(self, charger_id: str, timestamp: str) -> tuple[float, bool, bool]:
        charger = self._charger_lookup[charger_id]
        attrs = charger.setdefault("attributes", {})
        previous_active = bool(attrs.get("is_occupied"))
        sessions = self._physical_session_power.get(charger_id, {})
        total_power = sum(sessions.values())
        rated = max(0.0, as_float(attrs.get("rated_power_kW")))
        total_power = min(total_power, rated) if rated else total_power
        active = total_power > 0.01
        attrs.update(
            {
                "is_occupied": active,
                "current_power_kW": round(total_power, 5),
                "last_event_at": timestamp,
            }
        )
        station_id = self._charger_station.get(charger_id)
        if station_id:
            self._refresh_station(station_id)
        return total_power, active, previous_active

    def _reconcile_physical_charger(self, charger_id: str, timestamp: str) -> None:
        """Refresh a port from all logical allocations after a frame update."""
        self._reallocate_physical_charger(charger_id)
        self._refresh_physical_charger(charger_id, timestamp)

    def _evaluate_policies(self, station_id: str, charger_id: str, requested: float, _effective: float) -> None:
        """Record policy transitions without turning telemetry into duplicate events."""
        for policy_id, policy in self._policies.items():
            if policy.get("status") != "已发布":
                continue
            violated = False
            for constraint in policy.get("constraints", []):
                target_station = constraint.get("target_station_id")
                if target_station and target_station != station_id:
                    continue
                kind = constraint.get("constraint_type")
                value = as_float(constraint.get("value"), 0.0)
                if kind in {"MAX_POWER_KW", "MAX_CHARGER_POWER_KW"}:
                    violated = violated or requested > value + 0.01
                elif kind == "MAX_LOAD_RATE":
                    capacity = as_float(self._station_lookup.get(station_id, {}).get("attributes", {}).get("max_power_kW"))
                    violated = violated or bool(capacity and requested > capacity * (value / 100 if value > 1 else value) + 0.01)
                elif kind == "CARBON_INTENSITY":
                    # This rule is a dispatch/alert constraint rather than a
                    # hard kW cap; the current implementation records the
                    # violation and exposes it to the operator UI.
                    violated = violated or self._carbon_intensity > value
            was_violated = policy.get("enforcement_state") == "已触发"
            if violated and not was_violated:
                policy["violation_count"] = int(policy.get("violation_count", 0)) + 1
                policy["last_violation_at"] = now_iso()
                policy["enforcement_state"] = "已触发"
                self._recent_events.appendleft({
                    "id": f"policy-violation-{policy_id}-{self._sequence}", "type": "alert",
                    "title": "政策约束触发", "detail": f"{policy.get('title')} · {charger_id} 已执行限流",
                    "status": "critical", "station_id": station_id, "created_at": now_iso(),
                })
                self._publish({"type": "policy_violation", "policy": policy, "station_id": station_id, "charger_id": charger_id})
            elif not violated and was_violated:
                policy["enforcement_state"] = "已恢复"
                self._recent_events.appendleft({
                    "id": f"policy-recovered-{policy_id}-{self._sequence}", "type": "system",
                    "title": "政策约束恢复", "detail": f"{policy.get('title')} · 当前运行已回到约束范围",
                    "status": "active", "station_id": station_id, "created_at": now_iso(),
                })
                self._publish({"type": "policy_recovered", "policy": policy, "station_id": station_id})

    def _node(self, entity: dict[str, Any]) -> GraphNode:
        attrs = dict(entity.get("attributes", {}))
        entity_type = str(entity.get("type", "UNKNOWN"))
        entity_id = str(entity.get("id", "unknown"))
        metrics: dict[str, float] = {}
        for key in (
            "current_power_kW",
            "max_power_kW",
            "rated_power_kW",
            "current_soc",
            "carbon_emission_kgCO2e",
            "carbon_intensity",
            "load_rate",
            "capacity_headroom_kW",
            "raw_updates",
        ):
            if key in attrs:
                metrics[key] = as_float(attrs[key])
        label = entity_id
        if entity_type == "REGION":
            label = attrs.get("city", entity_id)
        elif entity_type == "STATION":
            label = f"{attrs.get('location', '站点')} · {entity_id}"
        return GraphNode(
            id=entity_id,
            type=entity_type,
            label=label,
            group=node_group(entity_type),
            status=self._node_status(entity),
            metrics=metrics,
            attributes=attrs,
        )

    def _event_node(self, event: dict[str, Any]) -> GraphNode:
        """Serialize a live source event as a visible graph node."""
        event_type = str(event.get("event_type", "CHARGING"))
        event_id = str(event.get("id"))
        power = as_float(event.get("effective_power_kw"))
        return GraphNode(
            id=event_id,
            type=event_type,
            label=str(event.get("label", event_id)),
            group="event",
            status=str(event.get("status", "active")),
            metrics={
                "current_power_kW": power,
                "requested_power_kW": as_float(event.get("requested_power_kw")),
                "current_soc": as_float(event.get("soc_percent")),
            },
            attributes=dict(event),
        )

    def _event_edge(self, event: dict[str, Any]) -> GraphEdge:
        event_id = str(event.get("id"))
        edge_id = f"event-edge:{event_id}"
        return GraphEdge(
            id=edge_id,
            source=event_id,
            target=str(event.get("charger_id")),
            type="ACTIVE_EVENT",
            status=str(event.get("status", "active")),
            attributes={"event_type": event.get("event_type", "CHARGING")},
        )

    def _event_message(self, event: dict[str, Any], event_type: str) -> dict[str, Any]:
        return {
            "type": event_type,
            "event": {
                "id": event.get("id"),
                "type": "started" if event_type == "event_started" else "updated" if event_type == "event_updated" else "closed",
                "title": "充电事件接入" if event_type == "event_started" else "充电事件更新" if event_type == "event_updated" else "充电事件结束",
                "detail": f"{event.get('charger_id')} · {as_float(event.get('effective_power_kw')):.2f} kW",
                "status": event.get("status", "active"),
                "station_id": event.get("station_id"),
                "charger_id": event.get("charger_id"),
                "episode_id": event.get("episode_id"),
                "sim_second": self._sim_second,
                "created_at": now_iso(),
            },
            "node": self._event_node(event).model_dump(),
            "edge": self._event_edge(event).model_dump(),
        }

    def _refresh_serialized_state(self) -> None:
        """Refresh the state used to calculate compact graph deltas."""
        nodes = {node.id: node for node in self._base_graph_nodes(include_events=True)}
        edges = {edge.id: edge for edge in self._base_graph_edges(include_events=True)}
        self._last_node_state = nodes
        self._last_edge_state = edges

    def _active_events_for_charger(self, charger_id: str) -> list[dict[str, Any]]:
        return [
            event for event in self._active_event_nodes.values()
            if event.get("charger_id") == charger_id
        ]

    def _raw_station_power(self, station_id: str) -> float:
        return sum(
            as_float(item.get("attributes", {}).get("current_power_kW"))
            for item in self._station_chargers(station_id)
            if item.get("attributes", {}).get("is_occupied")
        )

    def _base_graph_nodes(self, include_events: bool = False) -> list[GraphNode]:
        entities = self._all_entities()
        nodes = [
            self._node(entity)
            for entity in entities
            if entity.get("type") not in {"PARKING", "CHARGING"}
        ]
        if include_events:
            nodes.extend(self._event_node(event) for event in self._active_event_nodes.values())
        return nodes

    def _base_graph_edges(self, include_events: bool = False) -> list[GraphEdge]:
        edges = self._edges(include_events=False)
        if include_events:
            edges.extend(self._event_edge(event) for event in self._active_event_nodes.values())
        return edges

    def _graph_delta(self) -> dict[str, Any]:
        current_nodes = {node.id: node for node in self._base_graph_nodes(include_events=True)}
        current_edges = {edge.id: edge for edge in self._base_graph_edges(include_events=True)}
        old_nodes = self._last_node_state
        old_edges = self._last_edge_state
        added_nodes = [node for node_id, node in current_nodes.items() if node_id not in old_nodes]
        updated_nodes = [
            node for node_id, node in current_nodes.items()
            if node_id in old_nodes and node.model_dump() != old_nodes[node_id].model_dump()
        ]
        removed_nodes = [node_id for node_id in old_nodes if node_id not in current_nodes]
        added_edges = [edge for edge_id, edge in current_edges.items() if edge_id not in old_edges]
        updated_edges = [
            edge for edge_id, edge in current_edges.items()
            if edge_id in old_edges and edge.model_dump() != old_edges[edge_id].model_dump()
        ]
        removed_edges = [edge_id for edge_id in old_edges if edge_id not in current_edges]
        self._last_node_state = current_nodes
        self._last_edge_state = current_edges
        return {
            "nodes_added": [node.model_dump() for node in added_nodes],
            "nodes_updated": [node.model_dump() for node in updated_nodes],
            "nodes_removed": removed_nodes,
            "edges_added": [edge.model_dump() for edge in added_edges],
            "edges_updated": [edge.model_dump() for edge in updated_edges],
            "edges_removed": removed_edges,
        }

    def _edges(self, include_events: bool = False) -> list[GraphEdge]:
        result: list[GraphEdge] = []
        for relation in self._kg.get("Relations", {}).values():
            source = self._kg.get("Entities", {}).get(str(relation.get("source_id")))
            if source is None and include_events:
                source = self._kg.get("Events", {}).get(str(relation.get("source_id")))
            target = self._kg.get("Entities", {}).get(str(relation.get("target_id")))
            if source is None or target is None:
                continue
            if not include_events and source.get("type") in {"PARKING", "CHARGING"}:
                continue
            result.append(
                GraphEdge(
                    id=str(relation.get("id", uuid.uuid4().hex)),
                    source=str(source.get("id")),
                    target=str(target.get("id")),
                    type=str(relation.get("type", "RELATED")),
                    status="normal",
                    attributes={"source_type": source.get("type"), "target_type": target.get("type")},
                )
            )
        return result

    def snapshot(self, include_events: bool = False) -> GraphSnapshot:
        with self._lock:
            nodes = self._base_graph_nodes(include_events=include_events)
            edges = self._base_graph_edges(include_events=include_events)
            return GraphSnapshot(nodes=nodes, edges=edges, updated_at=now_iso(), version=self._version)

    def overview(self) -> OverviewMetrics:
        with self._lock:
            chargers = list(self._charger_lookup.values())
            stations = list(self._station_lookup.values())
            capacity = sum(as_float(s.get("attributes", {}).get("max_power_kW")) for s in stations)
            total_power = min(
                capacity,
                max(
                    0.0,
                    sum(
                        as_float(c.get("attributes", {}).get("current_power_kW"))
                        for c in chargers
                        if c.get("attributes", {}).get("is_occupied")
                    ),
                ),
            )
            active = len(self._active_sessions)
            active_events = len(self._active_event_nodes)
            emissions = sum(as_float(e.get("attributes", {}).get("carbon_emission_kgCO2e")) for e in self._kg.get("Events", {}).values())
            latencies = list(self._latencies)
            average = sum(latencies) / len(latencies) if latencies else 0.0
            ordered = sorted(latencies)
            p95 = ordered[min(len(ordered) - 1, math.ceil(len(ordered) * 0.95) - 1)] if ordered else 0.0
            return OverviewMetrics(
                total_power_kw=round(total_power, 2),
                capacity_kw=round(capacity, 2),
                load_rate=round(total_power / capacity, 4) if capacity else 0.0,
                active_sessions=active,
                online_chargers=len(chargers),
                carbon_emission_kg=round(emissions, 3),
                carbon_intensity=round(self._carbon_intensity, 3),
                average_response_ms=round(average, 2),
                p95_response_ms=round(p95, 2),
                events_processed=self._events_processed,
                raw_updates_processed=self._raw_updates_processed,
                events_started=self._events_started,
                events_closed=self._events_closed,
                capacity_status=self._capacity_status(total_power, capacity),
                active_events=active_events,
                updated_at=now_iso(),
            )

    @staticmethod
    def _capacity_status(power: float, capacity: float) -> str:
        ratio = power / capacity if capacity else 0.0
        if ratio >= 0.999:
            return "limited"
        if ratio >= 0.95:
            return "critical"
        if ratio >= 0.8:
            return "warning"
        if ratio >= 0.6:
            return "elevated"
        return "normal"

    def _validate_station_id(self, station_id: str | None) -> str | None:
        if station_id and station_id not in self._station_lookup:
            raise KeyError(f"station not found: {station_id}")
        return station_id

    def station_metrics(self, station_id: str | None = None) -> list[StationMetrics]:
        with self._lock:
            self._validate_station_id(station_id)
            stations = (
                [self._station_lookup[station_id]]
                if station_id and station_id in self._station_lookup
                else list(self._station_lookup.values())
            )
            result: list[StationMetrics] = []
            for station in stations:
                sid = str(station.get("id"))
                attrs = station.setdefault("attributes", {})
                capacity = max(0.0, as_float(attrs.get("max_power_kW")))
                chargers = self._station_chargers(sid)
                current = min(capacity, max(0.0, self._raw_station_power(sid)))
                occupied = sum(bool(item.get("attributes", {}).get("is_occupied")) for item in chargers)
                active_events = sum(
                    1 for event in self._active_event_nodes.values()
                    if event.get("station_id") == sid
                )
                total_ports = int(as_float(attrs.get("num_port"), len(chargers)))
                dataset = next(
                    (stat.name for stat in self.catalog.stats if stat.station_id == sid),
                    None,
                )
                result.append(
                    StationMetrics(
                        station_id=sid,
                        location=str(attrs.get("location", "UNKNOWN")),
                        dataset=dataset,
                        current_power_kw=round(current, 2),
                        capacity_kw=round(capacity, 2),
                        load_rate=min(1.0, round(current / capacity, 4)) if capacity else 0.0,
                        active_sessions=sum(
                            1 for key in self._active_sessions
                            if key[0] != "manual"
                            and self._active_sessions[key].get("station_id") == sid
                        ) + sum(
                            1 for key in self._active_sessions
                            if key[0] == "manual"
                            and self._active_sessions[key].get("station_id") == sid
                        ),
                        available_ports=max(0, total_ports - occupied),
                        total_ports=total_ports,
                        status=self._capacity_status(current, capacity),
                        raw_updates=sum(
                            int(as_float(item.get("attributes", {}).get("raw_updates")))
                            for item in chargers
                        ),
                        active_events=active_events,
                    )
                )
            return result

    def station_charger_state(self, station_id: str) -> StationChargerResponse:
        with self._lock:
            self._validate_station_id(station_id)
            chargers = self._station_chargers(station_id)
            items = [
                StationCharger(
                    charger_id=str(charger.get("id")),
                    current_power_kw=round(as_float(charger.get("attributes", {}).get("current_power_kW")), 5),
                    is_occupied=bool(charger.get("attributes", {}).get("is_occupied")),
                    status=self._node_status(charger),
                    current_soc=round(as_float(charger.get("attributes", {}).get("current_soc")), 2),
                    active_events=self._active_events_for_charger(str(charger.get("id"))),
                )
                for charger in chargers
            ]
            return StationChargerResponse(
                station_id=station_id,
                total_power_kw=round(
                    min(
                        max(0.0, as_float(self._station_lookup[station_id].get("attributes", {}).get("max_power_kW"))),
                        max(0.0, self._raw_station_power(station_id)),
                    ),
                    2,
                ),
                raw_total_power_kw=self._raw_station_power(station_id),
                chargers=items,
            )

    def recent_events(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._recent_events)

    def status(self) -> SystemStatus:
        with self._lock:
            return SystemStatus(
                connected=True,
                simulator_running=self.replay.running,
                last_event_at=self._last_event_at,
                version=self._version,
                replay=self.replay_status(),
            )

    def ingest(self, payload: EventIngestRequest) -> EventIngestResponse:
        started = time.perf_counter()
        with self._lock:
            charger_found = self._entity_by_id(payload.charger_id)
            if charger_found is None:
                raise KeyError(f"charger not found: {payload.charger_id}")
            _, charger = charger_found
            station_id = payload.station_id or self._station_for_charger(payload.charger_id)
            self._apply_measurement(
                charger_id=payload.charger_id,
                station_id=station_id,
                power_kw=payload.power_kw,
                soc=payload.soc,
                target_soc=payload.target_soc,
                timestamp=payload.timestamp or now_iso(),
                source_row=None,
            )
            if payload.power_kw > 0.01:
                manual_key = ("manual", "manual", payload.charger_id)
                self._active_event_nodes[manual_key] = {
                    "id": f"EVT:manual:{payload.charger_id}", "event_type": "CHARGING",
                    "label": f"实时充电 · {payload.charger_id}", "charger_id": payload.charger_id,
                    "station_id": station_id, "status": "active", "effective_power_kw": payload.power_kw,
                    "requested_power_kw": payload.power_kw, "soc_percent": payload.soc,
                    "updated_at": now_iso(),
                }
                self._active_event_keys_by_charger.setdefault(payload.charger_id, set()).add(manual_key)
            else:
                manual_key = ("manual", "manual", payload.charger_id)
                self._active_event_nodes.pop(manual_key, None)
                self._active_event_keys_by_charger.get(payload.charger_id, set()).discard(manual_key)
            if station_id:
                station_found = self._entity_by_id(station_id)
                if station_found:
                    _, station = station_found
                    self._refresh_station(station.get("id", station_id))
            self._sequence += 1
            self._version += 1
            self._events_processed += 1
            self._raw_updates_processed += 1
            self._last_event_at = payload.timestamp or now_iso()
            elapsed_ms = (time.perf_counter() - started) * 1000
            self._latencies.append(elapsed_ms)
            self._power_history.append(
                {
                    "timestamp": self._last_event_at,
                    "actual_kw": self.overview().total_power_kw,
                    "predicted_kw": None,
                    "station_id": station_id,
                }
            )
            metric_update = self.overview()
            updates = [self._node(charger)]
            if station_id:
                station_found = self._entity_by_id(station_id)
                if station_found:
                    updates.append(self._node(station_found[1]))
            message = {
                "type": "node_update",
                "sequence": self._sequence,
                "timestamp": now_iso(),
                "nodes": [node.model_dump() for node in updates],
                "metrics": metric_update.model_dump(),
                "recent_events": self.recent_events(),
                "event_messages": [],
            }
            delta = self._graph_delta()
            message["graph_delta"] = delta
        self._publish(message)
        return EventIngestResponse(
            event_id=f"live-{self._sequence}",
            sequence=self._sequence,
            processing_ms=round(elapsed_ms, 3),
            node_updates=updates,
            metric_update=metric_update,
            recent_events=self.recent_events(),
            graph_delta=GraphDelta.model_validate(delta),
        )

    def power_series(self, station_id: str | None = None, horizon_minutes: int = 30) -> PowerSeries:
        with self._lock:
            self._validate_station_id(station_id)
            history = [
                item
                for item in self._power_history
                if station_id is None or item.get("station_id") == station_id
            ]
            if not history:
                current_station = next(
                    (item for item in self.station_metrics(station_id) if item.station_id == station_id),
                    None,
                ) if station_id else None
                history = [{
                    "timestamp": now_iso(),
                    "actual_kw": current_station.current_power_kw if current_station else 0.0,
                    "predicted_kw": 0.0,
                    "station_id": station_id,
                }]
            actual_values = [as_float(item.get("actual_kw")) for item in history]
            baseline = sum(actual_values[-10:]) / max(1, len(actual_values[-10:]))
            points: list[PowerPoint] = []
            for item in history[-60:]:
                actual = item.get("actual_kw")
                points.append(
                    PowerPoint(
                        timestamp=item["timestamp"],
                        actual_kw=as_float(actual) if actual is not None else None,
                    )
                )
            # Lightweight baseline forecast; a model adapter can replace this.
            last_actual = actual_values[-1] if actual_values else baseline
            for index in range(1, min(horizon_minutes, 60) + 1):
                factor = 1 + 0.03 * math.sin(index / 4)
                predicted = max(0.0, (0.7 * last_actual + 0.3 * baseline) * factor)
                points.append(
                    PowerPoint(
                        timestamp=f"+{index} min",
                        predicted_kw=round(predicted, 2),
                        upper_kw=round(predicted * 1.12, 2),
                        lower_kw=round(max(0.0, predicted * 0.88), 2),
                    )
                )
            return PowerSeries(
                station_id=station_id,
                points=points,
                model="baseline-v1（可替换为现有模型）",
                capacity_kw=round(
                    sum(
                        as_float(item.get("attributes", {}).get("max_power_kW"))
                        for item_id, item in self._station_lookup.items()
                        if station_id is None or item_id == station_id
                    ),
                    2,
                ),
                current_power_kw=round(
                    self.overview().total_power_kw
                    if station_id is None
                    else next(
                        (item.current_power_kw for item in self.station_metrics(station_id)),
                        0.0,
                    ),
                    2,
                ),
                updated_at=now_iso(),
            )

    def _mapped_charger_id(self, row: TelemetryRow) -> str | None:
        return self._source_to_chargers.get((row.dataset, row.source_charger_id))

    def _append_replay_event(
        self,
        event_type: str,
        title: str,
        detail: str,
        row: TelemetryRow,
        status: str,
        charger_id: str | None,
    ) -> None:
        event = {
            "id": f"replay-{self._events_processed}-{uuid.uuid4().hex[:6]}",
            "type": event_type,
            "title": title,
            "detail": detail,
            "status": status,
            "station_id": row.station_id,
            "charger_id": charger_id,
            "episode_id": row.episode_id,
            "sim_second": self._sim_second,
            "created_at": now_iso(),
        }
        self._recent_events.appendleft(event)

    def _activate_event(self, row: TelemetryRow, charger_id: str, effective_power: float) -> None:
        key = (row.dataset, row.episode_id, row.source_charger_id)
        charger_keys = self._active_event_keys_by_charger.setdefault(charger_id, set())
        event = self._active_event_nodes.get(key)
        if event is None:
            event = {
                "id": f"EVT:{row.dataset}:{row.episode_id}:{row.source_charger_id}",
                "event_type": "CHARGING",
                "label": f"充电 · {row.source_charger_id}",
                "charger_id": charger_id,
                "station_id": row.station_id,
                "episode_id": row.episode_id,
                "source_charger_id": row.source_charger_id,
                "status": "active",
                "started_at": now_iso(),
            }
            self._active_event_nodes[key] = event
            charger_keys.add(key)
        event.update(
            {
                "status": "active",
                "effective_power_kw": round(effective_power, 5),
                "requested_power_kw": round(row.power_kw, 5),
                "soc_percent": row.soc_percent,
                "updated_at": now_iso(),
            }
        )
        self._reallocate_physical_charger(charger_id)
        event["effective_power_kw"] = round(
            self._physical_session_power.get(charger_id, {}).get(key, effective_power),
            5,
        )

    def _deactivate_event(self, row: TelemetryRow) -> dict[str, Any] | None:
        key = (row.dataset, row.episode_id, row.source_charger_id)
        event = self._active_event_nodes.pop(key, None)
        if event is not None:
            self._active_event_keys_by_charger.get(str(event.get("charger_id")), set()).discard(key)
            charger_id = str(event.get("charger_id"))
            if not self._active_event_keys_by_charger.get(charger_id):
                self._active_event_keys_by_charger.pop(charger_id, None)
        return event

    def _apply_measurement(
        self,
        charger_id: str,
        station_id: str | None,
        power_kw: float,
        soc: float,
        target_soc: float,
        timestamp: str,
        source_row: TelemetryRow | None,
    ) -> tuple[float, bool, bool]:
        charger = self._charger_lookup[charger_id]
        attrs = charger.setdefault("attributes", {})
        rated = max(0.0, as_float(attrs.get("rated_power_kW")))
        requested = max(0.0, power_kw)
        limited = min(requested, rated) if rated else requested
        policy_limit = self._policy_limit(station_id or "", charger_id, rated)
        if policy_limit is not None:
            limited = min(limited, max(0.0, policy_limit))
        key = self._logical_session_key(source_row) if source_row is not None else ("manual", "manual", charger_id)
        logical_requested = limited
        logical_active = logical_requested > 0.01
        if logical_active:
            self._physical_session_demand.setdefault(charger_id, {})[key] = logical_requested
        else:
            self._physical_session_demand.setdefault(charger_id, {}).pop(key, None)
        logical_started, logical_closed = self._set_logical_session(
            source_row
            if source_row is not None
            else TelemetryRow(
                dataset="manual", location="", station_id=station_id or "",
                episode_id="manual", source_charger_id=charger_id,
                time_of_day_s=0, battery_capacity_kwh=0, voltage_v=0,
                current_a=0, power_kw=requested, soc_percent=soc,
                rated_power_kw=rated, charger_type_code=0,
                target_soc_percent=target_soc, planned_stay_h=0,
                actual_stay_h=0, parking_grace_h=0, tariff_cny_per_kwh=0,
                day_type_code=0, weather_code=0, holiday_flag=0,
                human_interference_flag=0, departure_code=0, overstay_s=0,
                charger_voltage_class_v=0, source_index=-1,
            ),
            charger_id,
            limited,
            logical_active,
            timestamp,
        )
        self._reallocate_physical_charger(charger_id)
        limited = self._physical_session_power.get(charger_id, {}).get(key, 0.0)
        _, active, previous_active = self._refresh_physical_charger(charger_id, timestamp)
        attrs.update(
            {
                "is_occupied": active,
                "current_power_kW": round(as_float(attrs.get("current_power_kW")), 5),
                "requested_power_kW": round(requested, 5),
                "curtailed_power_kW": round(max(0.0, requested - limited), 5),
                "current_soc": min(100.0, max(0.0, soc)),
                "target_soc": min(100.0, max(0.0, target_soc)),
                "last_event_at": timestamp,
                "raw_updates": int(as_float(attrs.get("raw_updates"))) + 1,
            }
        )
        if source_row is not None:
            self._logical_last_row[key] = source_row
            source_attrs = source_row.as_attributes()
            source_attrs.update(
                {
                    "current_power_kW": round(as_float(attrs.get("current_power_kW")), 5),
                    "requested_power_kW": round(requested, 5),
                    "curtailed_power_kW": round(max(0.0, requested - limited), 5),
                    "is_occupied": active,
                    "current_soc": min(100.0, max(0.0, soc)),
                    "target_soc": min(100.0, max(0.0, target_soc)),
                    "raw_updates": int(as_float(attrs.get("raw_updates"))),
                }
            )
            attrs.update(source_attrs)
            if source_row.carbon_intensity is not None:
                self._carbon_intensity = max(0.0, as_float(source_row.carbon_intensity, self._carbon_intensity))
        self._evaluate_policies(station_id or "", charger_id, requested, limited)
        _ = logical_started, logical_closed
        return limited, logical_active, previous_active

    def _refresh_station(self, station_id: str) -> None:
        station = self._station_lookup.get(station_id)
        if station is None:
            return
        attrs = station.setdefault("attributes", {})
        chargers = self._station_chargers(station_id)
        capacity = max(0.0, as_float(attrs.get("max_power_kW")))
        current = sum(
            as_float(item.get("attributes", {}).get("current_power_kW"))
            for item in chargers
            if item.get("attributes", {}).get("is_occupied")
        )
        occupied = sum(bool(item.get("attributes", {}).get("is_occupied")) for item in chargers)
        ports = int(as_float(attrs.get("num_port"), len(chargers)))
        attrs.update(
            {
                "current_power_kW": round(min(current, capacity), 5),
                "load_rate": min(1.0, round(current / capacity, 5)) if capacity else 0.0,
                "available_ports": max(0, ports - occupied),
                "active_sessions": occupied,
                "capacity_status": self._capacity_status(current, capacity),
            }
        )

    def station_charger_breakdown(self, station_id: str) -> list[dict[str, Any]]:
        with self._lock:
            result = []
            for charger_id, charger in self._charger_lookup.items():
                if self._charger_station.get(charger_id) != station_id:
                    continue
                attrs = charger.get("attributes", {})
                result.append({
                    "charger_id": charger_id,
                    "current_power_kw": round(as_float(attrs.get("current_power_kW")), 2),
                    "is_occupied": bool(attrs.get("is_occupied")),
                    "status": self._node_status(charger),
                    "current_soc": round(as_float(attrs.get("current_soc")), 2),
                    "active_events": [event for event in self._active_event_nodes.values() if event.get("charger_id") == charger_id],
                })
            return result

    def graph_snapshot_for_station(self, station_id: str | None = None) -> GraphSnapshot:
        with self._lock:
            self._validate_station_id(station_id)
            if not station_id:
                return self.snapshot(include_events=True)
            allowed = {station_id}
            allowed.update(
                charger_id for charger_id, sid in self._charger_station.items() if sid == station_id
            )
            for relation in self._kg.get("Relations", {}).values():
                source = self._kg.get("Entities", {}).get(str(relation.get("source_id")), {})
                target = self._kg.get("Entities", {}).get(str(relation.get("target_id")), {})
                if target.get("id") == station_id:
                    allowed.add(str(source.get("id")))
                if source.get("id") == station_id:
                    allowed.add(str(target.get("id")))
            nodes = [node for node in self._base_graph_nodes(include_events=True) if node.id in allowed or node.attributes.get("station_id") == station_id]
            node_ids = {node.id for node in nodes}
            edges = [edge for edge in self._base_graph_edges(include_events=True) if edge.source in node_ids and edge.target in node_ids]
            return GraphSnapshot(nodes=nodes, edges=edges, updated_at=now_iso(), version=self._version)

    def _process_frame(self, rows: list[TelemetryRow], sim_second: int, total_frames: int) -> None:
        started = time.perf_counter()
        with self._lock:
            self._sim_second = sim_second
            self._last_frame_events = []
            frame_keys = {(row.dataset, *row.key) for row in rows}
            touched_chargers: set[str] = set()
            touched_stations: set[str] = set()
            frame_latest: dict[tuple[str, str, str], TelemetryRow] = {}
            for row in rows:
                frame_latest[(row.dataset, row.episode_id, row.source_charger_id)] = row
                charger_id = self._mapped_charger_id(row)
                if charger_id is None:
                    continue
                self._raw_updates_processed += 1
            for row in frame_latest.values():
                if row.carbon_intensity is not None:
                    self._carbon_intensity = row.carbon_intensity
            sidecar_intensity = self.catalog.carbon_intensity_at(float(sim_second))
            if sidecar_intensity is not None:
                self._carbon_intensity = sidecar_intensity
            latest_by_session: dict[tuple[str, str, str], TelemetryRow] = {}
            for row in frame_latest.values():
                latest_by_session[self._logical_session_key(row)] = row
            for key, row in latest_by_session.items():
                charger_id = self._mapped_charger_id(row)
                if charger_id is None:
                    continue
                previous_event = self._active_event_nodes.get(key)
                limited, active, _ = self._apply_measurement(
                    charger_id, row.station_id, row.power_kw, row.soc_percent,
                    row.target_soc_percent, now_iso(), row
                )
                logical_active = row.is_active
                logical_started = logical_active and previous_event is None
                logical_closed = not logical_active and previous_event is not None
                if logical_started:
                    self._events_started += 1
                    self._append_replay_event("started", "充电事件接入", f"{charger_id} · {limited:.1f} kW", row, "active", charger_id)
                elif logical_closed:
                    self._events_closed += 1
                    self._append_replay_event("closed", "充电事件结束", f"{charger_id} · 功率已回落至 0 kW", row, "closed", charger_id)
                if logical_active:
                    self._activate_event(row, charger_id, limited)
                    current_event = self._active_event_nodes.get(key)
                    if current_event is not None:
                        self._last_frame_events.append(self._event_message(
                            current_event,
                            "event_started" if logical_started else "event_updated",
                        ))
                else:
                    closed_event = self._deactivate_event(row)
                    if closed_event is not None:
                        closed_event["status"] = "closed"
                        self._last_frame_events.append(self._event_message(closed_event, "event_closed"))
                touched_chargers.add(charger_id)
                touched_stations.add(row.station_id)

            # A session absent from the next frame has departed. Because several
            # logical source sessions can share one compact physical charger,
            # only clear the port after all sessions mapped to it have gone.
            active_source_keys = {
                self._logical_session_key(row)
                for row in frame_latest.values()
                if row.is_active
            }
            for key, session in list(self._active_sessions.items()):
                if key in frame_keys or key[0] == "manual":
                    continue
                charger_id = str(session.get("charger_id", ""))
                if key in active_source_keys:
                    continue
                station_id = self._charger_station.get(charger_id)
                if charger_id not in self._charger_lookup:
                    continue
                charger_attrs = self._charger_lookup[charger_id].setdefault("attributes", {})
                old_soc = as_float(charger_attrs.get("current_soc"))
                synthetic = TelemetryRow(
                    dataset=key[0], location="", station_id=station_id or "", episode_id=key[1],
                    source_charger_id=key[2], time_of_day_s=0, battery_capacity_kwh=0,
                    voltage_v=0, current_a=0, power_kw=0, soc_percent=old_soc, rated_power_kw=0,
                    charger_type_code=0, target_soc_percent=old_soc, planned_stay_h=0,
                    actual_stay_h=0, parking_grace_h=0, tariff_cny_per_kwh=0, day_type_code=0,
                    weather_code=0, holiday_flag=0, human_interference_flag=0, departure_code=0,
                    overstay_s=0, charger_voltage_class_v=0, source_index=-1,
                )
                self._physical_session_demand.get(charger_id, {}).pop(key, None)
                self._logical_session_state.pop(key, None)
                self._active_sessions.pop(key, None)
                self._reallocate_physical_charger(charger_id)
                self._refresh_physical_charger(charger_id, now_iso())
                self._events_closed += 1
                self._append_replay_event("closed", "充电事件结束", f"{charger_id} · 会话离站，功率已清零", synthetic, "closed", charger_id)
                closed_event = self._deactivate_event(synthetic)
                if closed_event is not None:
                    closed_event["status"] = "closed"
                    self._last_frame_events.append(self._event_message(closed_event, "event_closed"))
                touched_chargers.add(charger_id)
                if station_id:
                    touched_stations.add(station_id)

            # Reconcile every touched physical port after all logical rows in
            # the frame have been applied.  This makes allocations independent
            # of source-row iteration order and keeps station totals exact.
            for charger_id in touched_chargers:
                self._reconcile_physical_charger(charger_id, now_iso())

            for station_id in touched_stations:
                self._refresh_station(station_id)
            self._events_processed += len(rows)
            self._sequence += 1
            self._version += 1
            self._last_event_at = now_iso()
            self._latencies.append((time.perf_counter() - started) * 1000)
            metric_update = self.overview()
            self._power_history.append(
                {"timestamp": self._last_event_at, "actual_kw": metric_update.total_power_kw, "station_id": None}
            )
            for station_metric in self.station_metrics():
                self._power_history.append(
                    {
                        "timestamp": self._last_event_at,
                        "actual_kw": station_metric.current_power_kw,
                        "station_id": station_metric.station_id,
                    }
                )
            should_publish = sim_second == 1 or sim_second % self._publish_interval_frames == 0 or sim_second == total_frames
            if not should_publish:
                self._pending_event_messages.extend(self._last_frame_events)
                return
            updates = [self._node(self._charger_lookup[cid]) for cid in touched_chargers if cid in self._charger_lookup]
            updates.extend(self._node(self._station_lookup[sid]) for sid in touched_stations if sid in self._station_lookup)
            message = {
                "type": "replay_frame", "sequence": self._sequence, "timestamp": self._last_event_at,
                "sim_second": sim_second, "total_seconds": total_frames, "raw_rows_in_frame": len(rows),
                "raw_updates_processed": self._raw_updates_processed, "nodes": [node.model_dump() for node in updates],
                "metrics": metric_update.model_dump(), "station_metrics": [item.model_dump() for item in self.station_metrics()],
                "recent_events": self.recent_events(), "power": self.power_series().model_dump(),
                "event_messages": [*self._pending_event_messages, *self._last_frame_events],
            }
            self._pending_event_messages.clear()
            message["graph_delta"] = self._graph_delta()
            if metric_update.capacity_status in {"warning", "critical", "limited"}:
                message["capacity_alert"] = {
                    "status": metric_update.capacity_status,
                    "load_rate": metric_update.load_rate,
                    "power_kw": metric_update.total_power_kw,
                    "capacity_kw": metric_update.capacity_kw,
                    "threshold": 1.0 if metric_update.capacity_status == "limited" else 0.95 if metric_update.capacity_status == "critical" else 0.8,
                }
        self._publish(message)

    def _on_replay_state(self, state: str, frame_index: int, total_frames: int) -> None:
        with self._lock:
            self._replay_state = state
            if state == "started":
                self._recent_events.appendleft({
                    "id": f"replay-{uuid.uuid4().hex[:8]}", "type": "system", "title": "全量数据回放开始",
                    "detail": f"四类站点 · {self.catalog.total_rows:,} 行源数据", "status": "active",
                    "sim_second": 0, "created_at": now_iso(),
                })
            elif state == "completed":
                self._recent_events.appendleft({
                    "id": f"replay-{uuid.uuid4().hex[:8]}", "type": "system", "title": "一分钟回放完成",
                    "detail": f"已处理 {self._raw_updates_processed:,} 行遥测数据", "status": "closed",
                    "sim_second": total_frames, "created_at": now_iso(),
                })
            message = {
                "type": f"replay_{state}", "sequence": self._sequence, "timestamp": now_iso(),
                "sim_second": frame_index, "total_seconds": total_frames, "raw_rows_total": self.catalog.total_rows,
                "raw_updates_processed": self._raw_updates_processed, "metrics": self.overview().model_dump(),
                "recent_events": self.recent_events()[:8],
            }
        self._publish(message)

    def replay_status(self) -> ReplayStatus:
        with self._lock:
            frame_index = self.replay.frame_index if hasattr(self, "replay") else 0
            return ReplayStatus(
                state=self._replay_state,
                sim_second=self.replay.elapsed_seconds if hasattr(self, "replay") else 0,
                total_seconds=self.catalog.total_frames,
                raw_rows_total=self.catalog.total_rows,
                raw_updates_processed=self._raw_updates_processed,
                frame_rows=len(self.catalog.frame(max(0, frame_index - 1))),
            )

    def start_replay(self) -> bool:
        # Starting a completed replay begins a new run. Without resetting the
        # projection here, the second run would append another full
        # ``catalog.total_rows`` to the previous counter and the UI could show
        # 2x (or more) processed source rows.
        with self._lock:
            completed = self._replay_state == "completed" and not self.replay.running
            exhausted = self.replay.elapsed_seconds >= self.catalog.total_frames and not self.replay.running
        if completed or exhausted:
            self.reset(auto_start=False)
        return self.replay.start(interval_seconds=1.0)

    def stop_replay(self) -> bool:
        return self.replay.stop()

    def reset(self, auto_start: bool = True) -> None:
        self.replay.reset()
        with self._lock:
            self._kg = copy.deepcopy(self._kg_template)
            self._charger_station.clear()
            self._source_to_chargers.clear()
            self._active_sessions.clear()
            self._physical_session_demand.clear()
            self._physical_session_power.clear()
            self._logical_session_state.clear()
            self._logical_last_row.clear()
            self._latencies.clear()
            self._power_history.clear()
            self._recent_events.clear()
            self._active_event_nodes.clear()
            self._active_event_keys_by_charger.clear()
            self._last_frame_events.clear()
            self._pending_event_messages.clear()
            self._last_node_state.clear()
            self._last_edge_state.clear()
            self._events_processed = 0
            self._raw_updates_processed = 0
            self._events_started = 0
            self._events_closed = 0
            self._carbon_intensity = 0.5
            self._policies.clear()
            self._sequence = 0
            self._version += 1
            self._last_event_at = None
            self._sim_second = 0
            self._replay_state = "idle"
            self._build_lookups()
            self._seed_history()
            self._refresh_serialized_state()
        if auto_start:
            self.start_replay()

    def start_simulator(self, interval_seconds: float = 1.0) -> bool:
        _ = interval_seconds
        return self.start_replay()

    def stop_simulator(self) -> bool:
        return self.stop_replay()
