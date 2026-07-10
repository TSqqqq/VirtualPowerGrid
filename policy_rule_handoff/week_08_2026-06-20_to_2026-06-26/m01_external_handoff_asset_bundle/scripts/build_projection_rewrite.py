#!/usr/bin/env python3
"""Build Week07 M02 projection assets for the 95 supplemental rules.

This is an incremental counterpart of Week06 M03.  It keeps the Week06 full
projection package untouched and only rewrites the Week07 supplemental rules
into graph/runtime-oriented projection cards.
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
SOURCE_CSV = ROOT / (
    "weekly_artifacts/week_07_2026-06-13_to_2026-06-19/"
    "m01_rule_library_300_alignment/stage1_rule_card_library_w07m01_supplement_95.csv"
)
OUT_DIR = ROOT / (
    "weekly_artifacts/week_07_2026-06-13_to_2026-06-19/"
    "m02_supplement_projection_rewrite"
)


def contains_any(text: str, words: list[str]) -> bool:
    return any(word in text for word in words)


def compact_text(text: str, max_len: int = 220) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def extract_numeric_signals(text: str) -> list[str]:
    pattern = re.compile(
        r"(?<![A-Za-z0-9])(\d+(?:\.\d+)?\s*(?:%|％|元/千瓦·年|元/千瓦时|元/千瓦|元/分钟|元/小时|元/度|万元|千瓦时|兆瓦时|千瓦|兆瓦|万千瓦|小时|分钟|次|年|日|月|tCO2e|吨|kW|KW|MW|MWh|kWh))"
    )
    values = []
    for match in pattern.finditer(text or ""):
        value = match.group(1).replace(" ", "")
        if value not in values:
            values.append(value)
    return values[:12]


def choose_interface(row: dict[str, str]) -> str:
    text = f"{row.get('rule_title', '')} {row.get('rule_text_canonical', '')} {row.get('applicability_statement', '')} {row.get('topic_bucket', '')}"
    card_type = row.get("card_type", "")

    if contains_any(text, ["清缴", "结算", "清分", "偏差", "绿证费用", "补贴", "收益分配", "履约"]):
        if contains_any(text, ["应", "不得", "足额", "无效", "不予", "取小", "去尾"]):
            return "settlement_terms"
    if contains_any(text, ["奖励", "补贴", "激励", "收益", "优先级", "优先安排", "权重", "碳积分"]):
        return "reward_terms"
    if contains_any(text, ["电价", "价格", "费用", "成本", "费率", "价差", "占用费", "碳价", "绿证价格"]):
        return "cost_terms"
    if contains_any(text, ["准入", "注册", "接入", "登记", "批准", "授权", "协议", "能力", "双向充放电", "最低离站SOC"]):
        return "eligibility_checks"
    if contains_any(text, ["不得", "必须", "需", "应", "无效", "禁止", "限制", "上限", "下限", "时窗", "封顶", "不得重复"]):
        return "hard_constraints"
    if contains_any(text, ["状态", "记录", "更新", "注销", "划转", "提醒", "输出", "分解"]):
        return "state_updates"
    if card_type == "PolicyRuleSoft":
        return "reward_terms"
    if card_type == "PolicyFact":
        return "state_updates"
    return "schema_extension"


def choose_rewritten_type(row: dict[str, str], interface: str) -> str:
    card_type = row.get("card_type", "PolicyFact")
    if card_type == "PolicyFact" and interface in {"eligibility_checks", "hard_constraints", "settlement_terms"}:
        if contains_any(row.get("rule_text_canonical", ""), ["应", "不得", "必须", "需", "按照"]):
            return "PolicyRuleHard"
    return card_type


def add_unique(target: list[str], *items: str) -> None:
    for item in items:
        if item and item not in target:
            target.append(item)


def choose_entities_events(row: dict[str, str], interface: str) -> tuple[list[str], list[str]]:
    text = f"{row.get('rule_title', '')} {row.get('rule_text_canonical', '')} {row.get('applicability_statement', '')} {row.get('topic_bucket', '')}"
    topic = row.get("topic_bucket", "")
    entities: list[str] = []
    events: list[str] = []

    if contains_any(text, ["绿证", "绿电", "绿色电力"]):
        add_unique(entities, "GreenPowerAsset", "GreenCertificateAsset", "MarketParticipant")
        add_unique(events, "GreenPowerTransaction", "GreenCertificateSettlementEvent", "SettlementResult")
    if contains_any(text, ["碳普惠", "碳积分", "减排量"]):
        add_unique(entities, "CarbonInclusionAsset", "CarbonAsset", "Vehicle", "MarketParticipant")
        add_unique(events, "CarbonInclusionTransaction", "CarbonMarketTransaction", "SettlementResult")
    elif contains_any(text, ["碳", "配额", "排放", "tCO2e"]):
        add_unique(entities, "CarbonAsset", "MarketParticipant")
        add_unique(events, "CarbonMarketTransaction", "SettlementResult")
    if contains_any(text, ["需求响应", "响应量", "调节量", "精准响应", "基准功率", "实测负荷"]):
        add_unique(entities, "VirtualPowerPlant", "Aggregator", "PowerUser", "DistributedResource")
        add_unique(events, "DemandResponseEvent", "SettlementResult", "MeasurementCurveEvent")
    if contains_any(text, ["V2G", "车网互动", "放电", "低谷充电", "谷充峰放", "SOC", "车主", "电池健康"]):
        add_unique(entities, "Vehicle", "PolicyAwareCharger", "VirtualPowerPlant", "OwnerPreference")
        add_unique(events, "ChargingEvent", "V2GDischargeEvent", "DispatchPlanEvent")
    if contains_any(text, ["充电", "充电桩", "超时", "占位", "停车", "车位"]):
        add_unique(entities, "Station", "PolicyAwareCharger", "Vehicle")
        add_unique(events, "ChargingEvent", "ParkingEvent")
    if contains_any(text, ["虚拟电厂", "聚合商", "聚合", "备用容量", "可调节容量"]):
        add_unique(entities, "VirtualPowerPlant", "Aggregator", "DistributedResource")
        add_unique(events, "DemandResponseEvent", "DispatchPlanEvent")
    if contains_any(text, ["储能"]):
        add_unique(entities, "StorageAsset", "DistributedResource")
        add_unique(events, "StorageDispatchEvent")

    topic_defaults = {
        "green_certificate": (["GreenCertificateAsset", "GreenPowerAsset"], ["GreenCertificateSettlementEvent"]),
        "green_power_trading": (["GreenPowerAsset", "MarketParticipant"], ["GreenPowerTransaction", "SettlementResult"]),
        "carbon_market": (["CarbonAsset", "MarketParticipant"], ["CarbonMarketTransaction", "SettlementResult"]),
        "carbon_inclusion": (["CarbonInclusionAsset", "Vehicle"], ["CarbonInclusionTransaction"]),
        "demand_response": (["VirtualPowerPlant", "Aggregator", "PowerUser"], ["DemandResponseEvent"]),
        "ev_charging_infrastructure": (["Station", "PolicyAwareCharger", "Vehicle"], ["ChargingEvent"]),
        "virtual_power_plant": (["VirtualPowerPlant", "Aggregator", "DistributedResource"], ["DemandResponseEvent"]),
        "charging_operation": (["Station", "PolicyAwareCharger", "Vehicle"], ["ChargingEvent", "ParkingEvent"]),
        "v2g_operation": (["Vehicle", "PolicyAwareCharger", "VirtualPowerPlant"], ["V2GDischargeEvent"]),
        "dispatch_heuristic": (["DispatchPolicyProfile", "Vehicle", "VirtualPowerPlant"], ["DispatchPlanEvent"]),
    }
    if topic in topic_defaults:
        add_unique(entities, *topic_defaults[topic][0])
        add_unique(events, *topic_defaults[topic][1])

    if not entities:
        add_unique(entities, "PolicyReference", "MarketParticipant")
    if not events:
        if interface == "settlement_terms":
            add_unique(events, "SettlementResult")
        elif interface == "eligibility_checks":
            add_unique(events, "ResourceRegistrationEvent")
        else:
            add_unique(events, "DispatchOptimizationEvent")

    return entities[:7], events[:6]


def camel_to_runtime_type(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).upper()


def target_type_for_runtime(entities: list[str], events: list[str], interface: str) -> str:
    if interface == "settlement_terms":
        return "SETTLEMENT_RESULT"
    if "ParkingEvent" in events:
        return "PARKING"
    if "ChargingEvent" in events and "PolicyAwareCharger" in entities:
        return "CHARGER"
    if "V2GDischargeEvent" in events:
        return "V2G_DISCHARGE_EVENT"
    if "CarbonMarketTransaction" in events:
        return "CARBON_MARKET_TRANSACTION"
    if "CarbonInclusionTransaction" in events:
        return "CARBON_INCLUSION_TRANSACTION"
    if "GreenCertificateSettlementEvent" in events:
        return "GREEN_CERTIFICATE_SETTLEMENT_EVENT"
    if "GreenPowerTransaction" in events:
        return "GREEN_POWER_TRANSACTION"
    if "DemandResponseEvent" in events:
        return "DEMAND_RESPONSE_EVENT"
    if "DispatchPlanEvent" in events:
        return "DISPATCH_PLAN_EVENT"
    if entities:
        return camel_to_runtime_type(entities[0])
    return "POLICY_REFERENCE"


def callback_for(row: dict[str, str], interface: str) -> str:
    text = f"{row.get('rule_title', '')} {row.get('rule_text_canonical', '')} {row.get('applicability_statement', '')}"
    if contains_any(text, ["绿证", "绿电"]):
        return "calculate_green_certificate_settlement"
    if contains_any(text, ["碳普惠", "碳积分", "减排量"]):
        return "calculate_carbon_inclusion_reward"
    if contains_any(text, ["碳", "配额", "清缴", "碳价"]):
        return "calculate_carbon_allowance_balance"
    if contains_any(text, ["70%", "130%", "实际调节量", "基准功率", "响应量"]):
        return "calculate_response_validity_and_settlement"
    if contains_any(text, ["超时", "占位", "停车", "车位"]):
        return "calculate_parking_overstay_fee"
    if contains_any(text, ["V2G", "放电", "谷充峰放"]):
        return "calculate_v2g_net_reward"
    if contains_any(text, ["SOC", "离站", "车主授权", "协议", "双向充放电", "电池健康"]):
        return "check_v2g_dispatch_eligibility"
    if contains_any(text, ["备用容量", "应急备用"]):
        return "update_reserve_capacity_requirement"
    if contains_any(text, ["成本收益分解"]):
        return "explain_dispatch_cost_reward_breakdown"
    if interface == "reward_terms":
        return "calculate_policy_reward"
    if interface == "cost_terms":
        return "calculate_policy_cost_signal"
    if interface == "settlement_terms":
        return "calculate_market_settlement_adjustment"
    if interface == "eligibility_checks":
        return "check_policy_eligibility"
    if interface == "state_updates":
        return "update_policy_state_signal"
    return "evaluate_policy_constraint"


def projection_status(interface: str, entities: list[str], events: list[str], row: dict[str, str], numeric_signals: list[str]) -> str:
    text = f"{row.get('rule_title', '')} {row.get('rule_text_canonical', '')} {row.get('topic_bucket', '')}"
    if row.get("scope") == "experience":
        return "direct_projection"
    if contains_any(text, ["超时", "占位", "V2G", "SOC", "低谷", "放电", "响应量", "调节量", "绿证", "碳价", "碳配额", "清缴", "碳普惠"]):
        if interface in {"hard_constraints", "cost_terms", "reward_terms", "settlement_terms", "eligibility_checks", "state_updates"}:
            return "direct_projection"
    if row.get("card_type") == "PolicyFact" and (numeric_signals or contains_any(text, ["绿证", "碳", "补贴", "价格", "费用", "收益"])):
        return "direct_projection"
    return "extension_needed"


def build_condition_effect(row: dict[str, str], interface: str, entities: list[str], events: list[str], numeric_signals: list[str]) -> tuple[str, str]:
    rule_text = row.get("rule_text_canonical", "")
    subject = entities[0] if entities else "PolicyReference"
    event = events[0] if events else "DispatchOptimizationEvent"
    nums = f"；保留数值信号：{', '.join(numeric_signals)}" if numeric_signals else ""
    quote = compact_text(rule_text, 130)

    if interface == "eligibility_checks":
        return (
            f"IF {subject} is selected for {event} or related dispatch/settlement process.",
            f"THEN check authorization, access, capability or registration requirements derived from “{quote}”{nums}."
        )
    if interface == "hard_constraints":
        return (
            f"IF {subject} participates in {event} and the policy context is active.",
            f"THEN enforce the mandatory constraint described by “{quote}”{nums}."
        )
    if interface == "cost_terms":
        return (
            f"IF dispatch scoring reads cost signals for {subject}/{event}.",
            f"THEN use this rule as a cost or penalty term: “{quote}”{nums}."
        )
    if interface == "reward_terms":
        return (
            f"IF {subject} provides flexibility, green value, carbon value or V2G service in {event}.",
            f"THEN convert this rule into reward, subsidy, priority score or green preference: “{quote}”{nums}."
        )
    if interface == "settlement_terms":
        return (
            f"IF {event} enters settlement, clearing, allowance compliance or subsidy calculation.",
            f"THEN calculate settlement or compliance result according to “{quote}”{nums}."
        )
    if interface == "state_updates":
        return (
            f"IF {subject}/{event} changes policy state, asset state, alert state or reporting state.",
            f"THEN update the corresponding graph fields using “{quote}”{nums}."
        )
    return (
        f"IF {subject} references this policy signal.",
        f"THEN keep it as an extensible graph signal for future scheduling schema: “{quote}”{nums}."
    )


def suggested_fields_for(text: str, interface: str, numeric_signals: list[str]) -> dict[str, str]:
    prefix = {
        "hard_constraints": "constraint",
        "cost_terms": "cost",
        "reward_terms": "reward",
        "eligibility_checks": "eligibility",
        "settlement_terms": "settlement",
        "state_updates": "state",
    }.get(interface, "policy")
    fields = {
        f"{prefix}_applicable": "boolean",
        f"{prefix}_rule_id": "string",
        f"{prefix}_source_doc_id": "string",
    }
    if numeric_signals:
        fields[f"{prefix}_numeric_signals"] = "array<string>"
    if contains_any(text, ["SOC", "离站"]):
        fields.update({"current_soc": "float", "minimum_departure_soc": "float", "expected_departure_time": "datetime"})
    if contains_any(text, ["车主授权", "协议"]):
        fields.update({"owner_authorization_status": "string", "v2g_service_agreement_valid": "boolean"})
    if contains_any(text, ["双向充放电", "V2G"]):
        fields.update({"supports_v2g": "boolean", "v2g_available_power_kW": "float"})
    if contains_any(text, ["电池健康", "放电深度"]):
        fields.update({"daily_discharge_depth_limit": "float", "battery_health_penalty": "float"})
    if contains_any(text, ["绿证"]):
        fields.update({"green_certificate_quantity": "float", "green_certificate_price": "float", "green_certificate_status": "string"})
    if contains_any(text, ["碳普惠", "碳积分"]):
        fields.update({"carbon_inclusion_credit": "float", "carbon_points": "float", "credit_status": "string"})
    if contains_any(text, ["碳", "配额", "清缴"]):
        fields.update({"carbon_allowance_tCO2e": "float", "verified_emission_tCO2e": "float", "allowance_compliance_gap": "float"})
    if contains_any(text, ["超时", "占位"]):
        fields.update({"parking_overstay_minutes": "float", "overstay_fee_rate_CNY_per_min": "float", "overstay_fee_cap_CNY": "float"})
    if contains_any(text, ["响应量", "调节量", "基准功率"]):
        fields.update({"baseline_power_kW": "float", "measured_load_kW": "float", "effective_response_kW": "float"})
    return fields


def extension_hint(entities: list[str], events: list[str], interface: str, row: dict[str, str], numeric_signals: list[str]) -> list[dict[str, Any]]:
    text = f"{row.get('rule_title', '')} {row.get('rule_text_canonical', '')}"
    host = entities[0] if entities else "PolicyReference"
    return [{
        "candidate_name": host,
        "suggested_host_entity": host,
        "suggested_event_context": events[0] if events else "",
        "suggested_fields": suggested_fields_for(text, interface, numeric_signals),
        "dispatch_relevance": f"用于把“{row.get('rule_title', '')}”接入 {interface} 调度接口。",
        "blocker_reason": "新增规则涉及绿证、碳普惠、V2G、SOC、超时占位和需求响应结算，基础 KG 需要增量字段和 callback 承接。",
    }]


def build_projection(row: dict[str, str], index: int) -> dict[str, Any]:
    interface = choose_interface(row)
    rewritten_type = choose_rewritten_type(row, interface)
    entities, events = choose_entities_events(row, interface)
    numeric_signals = extract_numeric_signals(row.get("rule_text_canonical", ""))
    status = projection_status(interface, entities, events, row, numeric_signals)
    condition, effect = build_condition_effect(row, interface, entities, events, numeric_signals)
    callback = callback_for(row, interface)
    target_type = target_type_for_runtime(entities, events, interface)
    source_rule_id = row.get("record_id") or f"w07_supplement_{index:04d}"
    source_text = row.get("rule_text_canonical", "")
    confidence = float(row.get("confidence") or 0.72)
    rewrite_confidence = round(min(0.94, max(0.60, confidence - (0.03 if status == "direct_projection" else 0.08))), 2)
    projection_id = f"W07M02_PRJ_{index:04d}"

    fact = {
        "policy_id": f"W07M02_FACT_{index:04d}",
        "fact_name": f"{row.get('rule_title', '')}投影信号",
        "target_type": target_type,
        "target_filter": {"scope": row.get("scope", ""), "source_doc_id": row.get("doc_id", "")},
        "field_mapping": {
            "policy_signal_id": source_rule_id,
            "policy_signal_title": row.get("rule_title", ""),
            "dispatch_interface": interface,
            "projection_status": status,
            "numeric_signals": numeric_signals,
            "source_topic_bucket": row.get("topic_bucket", ""),
        },
        "source_doc_id": row.get("doc_id", ""),
        "source_clause_text": compact_text(source_text, 260),
        "effective_start": "",
        "effective_end": "",
        "confidence": rewrite_confidence,
    }

    field_base = {
        "eligibility_checks": "eligibility_applicable",
        "hard_constraints": "constraint_applicable",
        "cost_terms": "cost_signal_available",
        "reward_terms": "reward_signal_available",
        "settlement_terms": "settlement_context_available",
        "state_updates": "state_update_context_available",
        "schema_extension": "policy_reference_available",
    }.get(interface, "policy_reference_available")

    shape = {
        "shape_id": f"W07M02_SHAPE_{index:04d}",
        "target_type": target_type,
        "target_filter": {},
        "field_checks": [{"field": field_base, "operator": "exists"}],
        "conjunction": "all",
        "description": f"检查“{row.get('rule_title', '')}”对应的新增调度上下文是否已在图谱对象中记录。",
        "violation_message": f"缺少执行“{row.get('rule_title', '')}”所需的新增图谱字段或事件上下文。",
    }

    outcome_mode = "TRIGGER_CALLBACK"
    if rewritten_type == "PolicyRuleSoft" and interface == "reward_terms":
        outcome_mode = "REWARD_BONUS"
    elif interface == "state_updates":
        outcome_mode = "UPDATE_FIELD"
    elif interface == "eligibility_checks" and rewritten_type == "PolicyRuleHard":
        outcome_mode = "AUDIT_FLAG"

    outcome: dict[str, Any] = {
        "outcome_id": f"W07M02_OUTCOME_{index:04d}",
        "outcome_mode": outcome_mode,
        "message": effect,
        "callback_name": callback if outcome_mode == "TRIGGER_CALLBACK" else None,
        "parameters": {
            "source_rule_id": source_rule_id,
            "dispatch_interface": interface,
            "numeric_signals": numeric_signals,
            "target_entities": entities,
            "target_events": events,
        },
    }
    if outcome_mode == "REWARD_BONUS":
        outcome["score_delta"] = 0.08
    if outcome_mode == "UPDATE_FIELD":
        outcome["target_field"] = "policy_state_update_required"
        outcome["target_value"] = True

    policy_rule = {
        "policy_id": f"W07M02_RULE_{index:04d}",
        "rule_name": f"{row.get('rule_title', '')}增量调度投影规则",
        "rule_strength": "SOFT" if rewritten_type == "PolicyRuleSoft" else "HARD",
        "target_type": target_type,
        "shape_ids": [shape["shape_id"]],
        "outcome_binding_ids": [outcome["outcome_id"]],
        "evaluation_mode": "all",
        "source_doc_id": row.get("doc_id", ""),
        "source_clause_text": compact_text(source_text, 260),
        "confidence": rewrite_confidence,
    }

    kg_projection = {"policy_facts": [fact], "shapes": [], "outcomes": [], "policy_rules": []}
    if rewritten_type in {"PolicyRuleHard", "PolicyRuleSoft"}:
        kg_projection["shapes"].append(shape)
        kg_projection["outcomes"].append(outcome)
        kg_projection["policy_rules"].append(policy_rule)

    return {
        "projection_id": projection_id,
        "source_rule_id": source_rule_id,
        "source_doc_id": row.get("doc_id", ""),
        "source_card_type": row.get("card_type", ""),
        "source_rule_title": row.get("rule_title", ""),
        "source_rule_text_canonical": source_text,
        "source_applicability_statement": row.get("applicability_statement", ""),
        "source_title": row.get("source_title", ""),
        "scope": row.get("scope", ""),
        "priority_tier": row.get("priority_tier", ""),
        "topic_bucket": row.get("topic_bucket", ""),
        "projection_status": status,
        "rewritten_rule_type": rewritten_type,
        "target_entities": entities,
        "target_events": events,
        "dispatch_interface": interface,
        "condition_if": condition,
        "effect_then": effect,
        "numeric_signals": numeric_signals,
        "kg_projection": kg_projection,
        "schema_extension_hints": extension_hint(entities, events, interface, row, numeric_signals),
        "callback_hint": {
            "callback_name": callback,
            "inputs": ["target_entity_state", "target_event_state", "policy_signal", "numeric_signals"],
            "outputs": ["policy_check_result", "dispatch_cost_reward_or_state_update"],
        },
        "rewrite_confidence": rewrite_confidence,
        "manual_review_note": "Week07 增量补充规则按 Week06 投影 schema 改写；用于 300+ 规则库、图谱扩展和调度 demo。",
    }


def flatten_for_csv(item: dict[str, Any]) -> dict[str, Any]:
    flat = {}
    for key, value in item.items():
        if key == "kg_projection":
            flat["kg_projection_json"] = json.dumps(value, ensure_ascii=False, sort_keys=True)
        elif isinstance(value, (list, dict)):
            flat[key] = json.dumps(value, ensure_ascii=False, sort_keys=True)
        else:
            flat[key] = value
    return flat


def build_bundle(projections: list[dict[str, Any]]) -> dict[str, Any]:
    bundle = {
        "bundle_id": "W07M02_SUPPLEMENT_PROJECTION_BUNDLE_001",
        "bundle_name": "Week07 新增规则投影改写导入包",
        "bundle_version": "v1",
        "source_library": str(SOURCE_CSV.relative_to(ROOT)),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "policy_facts": [],
        "shapes": [],
        "outcomes": [],
        "policy_rules": [],
    }
    for item in projections:
        kg = item["kg_projection"]
        bundle["policy_facts"].extend(kg.get("policy_facts", []))
        bundle["shapes"].extend(kg.get("shapes", []))
        bundle["outcomes"].extend(kg.get("outcomes", []))
        bundle["policy_rules"].extend(kg.get("policy_rules", []))
    return bundle


def build_extension_blueprint(projections: list[dict[str, Any]]) -> dict[str, Any]:
    entity_fields: dict[str, dict[str, str]] = defaultdict(dict)
    entity_count: Counter[str] = Counter()
    event_count: Counter[str] = Counter()
    callbacks: Counter[str] = Counter()

    for item in projections:
        entity_count.update(item["target_entities"])
        event_count.update(item["target_events"])
        callbacks[item["callback_hint"]["callback_name"]] += 1
        for hint in item["schema_extension_hints"]:
            host = hint.get("suggested_host_entity") or hint.get("candidate_name")
            for field, shape in hint.get("suggested_fields", {}).items():
                entity_fields[host][field] = shape

    return {
        "blueprint_id": "W07M02_KG_EXTENSION_BLUEPRINT_001",
        "source": "stage1_rule_projection_rewrite_library_w07m02_supplement",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "entity_usage_counts": dict(entity_count.most_common()),
        "event_usage_counts": dict(event_count.most_common()),
        "callback_usage_counts": dict(callbacks.most_common()),
        "recommended_entities": [
            {
                "entity_name": entity,
                "used_by_projection_count": entity_count.get(entity, 0),
                "suggested_fields": fields,
            }
            for entity, fields in sorted(entity_fields.items())
        ],
    }


def write_outputs(projections: list[dict[str, Any]]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    jsonl_path = OUT_DIR / "stage1_rule_projection_rewrite_library_w07m02_supplement.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as f:
        for item in projections:
            f.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")

    csv_path = OUT_DIR / "stage1_rule_projection_rewrite_library_w07m02_supplement.csv"
    rows = [flatten_for_csv(item) for item in projections]
    fieldnames = list(rows[0].keys())
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    bundle = build_bundle(projections)
    (OUT_DIR / "policy_projection_bundle_w07m02_supplement.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    blueprint = build_extension_blueprint(projections)
    (OUT_DIR / "kg_extension_blueprint_w07m02.json").write_text(
        json.dumps(blueprint, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    summary = {
        "summary_id": "W07M02_SUPPLEMENT_PROJECTION_SUMMARY_001",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_library": str(SOURCE_CSV.relative_to(ROOT)),
        "total_projection_cards": len(projections),
        "source_card_type_counts": dict(Counter(item["source_card_type"] for item in projections).most_common()),
        "rewritten_rule_type_counts": dict(Counter(item["rewritten_rule_type"] for item in projections).most_common()),
        "projection_status_counts": dict(Counter(item["projection_status"] for item in projections).most_common()),
        "dispatch_interface_counts": dict(Counter(item["dispatch_interface"] for item in projections).most_common()),
        "target_entity_counts": dict(Counter(entity for item in projections for entity in item["target_entities"]).most_common()),
        "target_event_counts": dict(Counter(event for item in projections for event in item["target_events"]).most_common()),
        "callback_counts": dict(Counter(item["callback_hint"]["callback_name"] for item in projections).most_common()),
        "bundle_counts": {
            "policy_facts": len(bundle["policy_facts"]),
            "shapes": len(bundle["shapes"]),
            "outcomes": len(bundle["outcomes"]),
            "policy_rules": len(bundle["policy_rules"]),
        },
        "representative_projection_ids": [
            "W07M02_PRJ_0002",
            "W07M02_PRJ_0017",
            "W07M02_PRJ_0050",
            "W07M02_PRJ_0065",
            "W07M02_PRJ_0075",
            "W07M02_PRJ_0084",
        ],
    }
    (OUT_DIR / "projection_rewrite_summary_w07m02.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    showcase_ids = set(summary["representative_projection_ids"])
    showcase = [item for item in projections if item["projection_id"] in showcase_ids]
    (OUT_DIR / "projection_rewrite_showcase_w07m02.json").write_text(
        json.dumps({"items": showcase}, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def main() -> None:
    with SOURCE_CSV.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    projections = [build_projection(row, index) for index, row in enumerate(rows, start=1)]
    write_outputs(projections)
    summary = json.loads((OUT_DIR / "projection_rewrite_summary_w07m02.json").read_text(encoding="utf-8"))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
