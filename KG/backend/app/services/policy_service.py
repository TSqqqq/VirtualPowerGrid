"""Policy ingestion boundary.

The first version keeps LLM extraction deterministic and local so the demo can
run without credentials. The extractor interface is intentionally isolated for
later connection to a hosted or local LLM.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.app.models import PolicyCreate, PolicyDraft, PolicyRuleCreate


UTC = timezone.utc


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


class PolicyService:
    def __init__(self) -> None:
        self._policies: dict[str, PolicyDraft] = {}

    def list(self) -> list[PolicyDraft]:
        return list(self._policies.values())

    def create(self, payload: PolicyCreate) -> PolicyDraft:
        policy_id = f"POLICY-{uuid.uuid4().hex[:8].upper()}"
        constraints = self._extract_constraints(payload.content)
        confidence = 0.86 if constraints else 0.35
        timestamp = now_iso()
        draft = PolicyDraft(
            id=policy_id,
            title=payload.title,
            source=payload.source,
            status="待审核",
            content=payload.content,
            constraints=constraints,
            confidence=confidence,
            affected_nodes=self._affected_nodes(constraints),
            created_at=timestamp,
            updated_at=timestamp,
        )
        self._policies[policy_id] = draft
        return draft

    def create_rule(self, payload: PolicyRuleCreate) -> PolicyDraft:
        value = payload.value
        display_value = value * 100 if payload.rule_type == "MAX_LOAD_RATE" and value <= 1 else value
        content = f"{payload.description}（{payload.rule_type} {display_value:g} {payload.unit}）"
        constraint = {
            "target_type": "STATION" if payload.target_station_id else "SYSTEM",
            "target_station_id": payload.target_station_id,
            "constraint_type": payload.rule_type,
            "operator": "<=",
            "value": value,
            "unit": payload.unit,
            "condition": "实时回放期间",
            "source_excerpt": content,
        }
        timestamp = now_iso()
        policy = PolicyDraft(
            id=f"RULE-{uuid.uuid4().hex[:8].upper()}",
            title=payload.title,
            source="系统内置规则",
            status="已发布" if payload.auto_publish else "待审核",
            content=content,
            constraints=[constraint],
            confidence=1.0,
            affected_nodes=[payload.target_station_id] if payload.target_station_id else ["SYSTEM"],
            executable=True,
            rule_type=payload.rule_type,
            enforcement="后端限流与实时告警",
            created_at=timestamp,
            updated_at=timestamp,
        )
        self._policies[policy.id] = policy
        return policy

    def publish(self, policy_id: str) -> PolicyDraft:
        policy = self._policies[policy_id]
        updated = policy.model_copy(update={"status": "已发布", "updated_at": now_iso()})
        self._policies[policy_id] = updated
        return updated

    def rollback(self, policy_id: str) -> PolicyDraft:
        policy = self._policies[policy_id]
        updated = policy.model_copy(update={"status": "已回滚", "updated_at": now_iso()})
        self._policies[policy_id] = updated
        return updated

    @staticmethod
    def _extract_constraints(content: str) -> list[dict[str, Any]]:
        """Extract common demo constraints; replace with an LLM adapter later."""
        constraints: list[dict[str, Any]] = []
        percent_match = re.search(r"(?:负载率|负荷率|load\s*rate)[^0-9]{0,20}(\d+(?:\.\d+)?)\s*%?", content, re.I)
        if percent_match:
            value = float(percent_match.group(1))
            if value <= 1:
                value *= 100
            constraints.append(
                {
                    "target_type": "STATION",
                    "constraint_type": "MAX_LOAD_RATE",
                    "operator": "<=",
                    "value": value / 100,
                    "unit": "ratio",
                    "condition": "政策适用时段",
                    "source_excerpt": percent_match.group(0),
                }
            )
        power_match = re.search(r"(?:功率|power)[^0-9]{0,20}(\d+(?:\.\d+)?)\s*(kw|千瓦)", content, re.I)
        if power_match:
            constraints.append(
                {
                    "target_type": "STATION",
                    "constraint_type": "MAX_POWER_KW",
                    "operator": "<=",
                    "value": float(power_match.group(1)),
                    "unit": "kW",
                    "condition": "政策适用时段",
                    "source_excerpt": power_match.group(0),
                }
            )
        if not constraints:
            constraints.append(
                {
                    "target_type": "STATION",
                    "constraint_type": "REVIEW_REQUIRED",
                    "operator": "manual",
                    "value": None,
                    "unit": None,
                    "condition": "无法从文本中确定可执行数值约束",
                    "source_excerpt": content[:160],
                }
            )
        return constraints

    @staticmethod
    def _affected_nodes(constraints: list[dict[str, Any]]) -> list[str]:
        if any(item.get("constraint_type") != "REVIEW_REQUIRED" for item in constraints):
            return ["Station_1", "Station_2", "Station_3", "Station_4"]
        return []
