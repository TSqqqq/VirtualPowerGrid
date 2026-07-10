#!/usr/bin/env python3
"""Build Week07 M03 rule-driven EV-VPP dispatch demo assets.

The demo is intentionally lightweight: it uses existing simulated EV charging
events as state seeds, then applies transparent policy-aware scoring to a small
set of dispatch actions.  The goal is to show how text policy rules can become
constraints, cost terms, reward terms, and carbon/green incentives.
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "weekly_artifacts/week_07_2026-06-13_to_2026-06-19/m03_rule_driven_dispatch_demo"
SIM_DIR = ROOT / "dataset_build/data/simulation"


@dataclass(frozen=True)
class RuleSignal:
    rule_id: str
    title: str
    effect_type: str
    target: str
    explanation: str
    source_category: str
    source_basis: str
    projection_asset: str
    shape_id: str
    outcome_binding: str


@dataclass
class DispatchAction:
    action_id: str
    action_name: str
    action_type: str
    energy_kwh: float
    delay_hours: float = 0.0
    discharge_kwh: float = 0.0
    release_minutes: float = 0.0


def _float(row: dict[str, str], key: str, default: float = 0.0) -> float:
    try:
        value = row.get(key, "")
        return float(value) if value not in ("", None) else default
    except ValueError:
        return default


def _time_label(seconds: float) -> str:
    seconds = seconds % 86400
    hour = int(seconds // 3600)
    minute = int((seconds % 3600) // 60)
    return f"{hour:02d}:{minute:02d}"


def _read_first_matching(
    filename: str,
    predicate,
    fallback_index: int = 0,
) -> dict[str, str]:
    path = SIM_DIR / filename
    fallback: dict[str, str] | None = None
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader):
            if idx == fallback_index:
                fallback = row
            if predicate(row):
                return row
    if fallback is not None:
        return fallback
    raise RuntimeError(f"no rows found in {path}")


def _station_context(scene: str) -> dict[str, Any]:
    contexts = {
        "Office": {
            "station_name": "办公园区 VPP 聚合站",
            "station_type": "办公区公共充电站",
            "grid_status": "午间负荷上升，晚高峰前需要保留部分可调容量",
            "carbon_intensity": 0.62,
            "demand_response_active": True,
            "target_response_kW": 40.0,
            "actual_response_kW": 38.0,
        },
        "Commercial": {
            "station_name": "商圈快充协同站",
            "station_type": "商业综合体快充站",
            "grid_status": "商圈午后负荷较高，充电排队和车位周转压力并存",
            "carbon_intensity": 0.58,
            "demand_response_active": False,
            "target_response_kW": 0.0,
            "actual_response_kW": 0.0,
        },
        "Residential": {
            "station_name": "居民区夜间慢充站",
            "station_type": "居民区公共慢充站",
            "grid_status": "夜间可转移充电空间较大，适合延迟至谷段",
            "carbon_intensity": 0.48,
            "demand_response_active": False,
            "target_response_kW": 0.0,
            "actual_response_kW": 0.0,
        },
        "Highway": {
            "station_name": "高速服务区超快充站",
            "station_type": "高速服务区快充站",
            "grid_status": "补能时效优先，SOC 安全约束优先级最高",
            "carbon_intensity": 0.66,
            "demand_response_active": True,
            "target_response_kW": 80.0,
            "actual_response_kW": 62.0,
        },
        "V2GPeak": {
            "station_name": "VPP 高峰响应聚合站",
            "station_type": "车网互动示范站",
            "grid_status": "晚高峰响应启动，授权车辆可参与 V2G 放电并获得响应收益",
            "carbon_intensity": 0.64,
            "demand_response_active": True,
            "target_response_kW": 60.0,
            "actual_response_kW": 56.0,
        },
    }
    return contexts[scene]


def _scenario_seed_rows() -> list[tuple[str, dict[str, str]]]:
    return [
        (
            "Office",
            _read_first_matching(
                "EV_Dataset_Office.csv",
                lambda r: _float(r, "Overstay_s") > 9000 and _float(r, "Planned_Stay_h") > 5,
            ),
        ),
        (
            "Commercial",
            _read_first_matching(
                "EV_Dataset_Commercial.csv",
                lambda r: 0.5 < _float(r, "Planned_Stay_h") < 3
                and _float(r, "SOC_percent") < 70
                and _float(r, "Rated_Power_kW") >= 60,
            ),
        ),
        (
            "Residential",
            _read_first_matching(
                "EV_Dataset_Residential.csv",
                lambda r: _float(r, "Planned_Stay_h") > 6 and _float(r, "TimeOfDay_s") > 16 * 3600,
            ),
        ),
        (
            "Highway",
            _read_first_matching(
                "EV_Dataset_Highway.csv",
                lambda r: _float(r, "SOC_percent") < 18 and _float(r, "Rated_Power_kW") >= 120,
            ),
        ),
        (
            "V2GPeak",
            _read_first_matching(
                "EV_Dataset_Commercial.csv",
                lambda r: _float(r, "SOC_percent") > 78
                and _float(r, "Planned_Stay_h") > 1.0
                and _float(r, "Rated_Power_kW") >= 60,
            ),
        ),
    ]


def _build_policy_signals() -> list[RuleSignal]:
    return [
        RuleSignal(
            "W07M02_RULE_SOC_SAFE",
            "离站 SOC 安全边界",
            "hard_constraint",
            "Vehicle / V2GDischargeEvent",
            "若预计离站 SOC 低于最低安全边界，则禁止继续放电或过度延迟充电。",
            "engineering_heuristic",
            "Week07 新增经验性调度规则，用于补足车主出行安全约束。",
            "PolicyRule + Shape",
            "SHAPE_SOC_DEPARTURE_SAFE",
            "OUTCOME_BLOCK_ACTION",
        ),
        RuleSignal(
            "W07M02_RULE_VALLEY_CHARGE",
            "低谷时段优先充电",
            "reward_term",
            "ChargingEvent",
            "当车辆停留时间允许时，延迟到谷段充电可降低购电成本并减轻峰段负荷。",
            "policy_library",
            "来自分时电价、需求侧管理和削峰填谷相关规则的调度化改写。",
            "PolicyFact + PolicyRuleSoft",
            "SHAPE_STAY_WINDOW_AND_TARIFF",
            "OUTCOME_ADD_COST_REDUCTION_REWARD",
        ),
        RuleSignal(
            "W07M02_RULE_V2G_PEAK_REWARD",
            "高峰 V2G 放电收益",
            "reward_term",
            "V2GDischargeEvent",
            "车辆具备授权和 SOC 余量时，可在高峰释放电量获得放电收益。",
            "operator_rule",
            "来自 V2G 运营结算和车网互动示范收益规则的调度化改写。",
            "PolicyRule + OutcomeBinding",
            "SHAPE_V2G_SOC_AND_AUTH",
            "OUTCOME_CALCULATE_V2G_REWARD",
        ),
        RuleSignal(
            "W07M02_RULE_DR_VALID",
            "需求响应有效性",
            "hard_constraint",
            "DemandResponseEvent",
            "实际调节量处于应约量 70%-130% 区间时，响应可进入结算。",
            "policy_library",
            "来自需求响应有效调节量与结算条件相关政策规则。",
            "PolicyRuleHard + Shape",
            "SHAPE_DEMAND_RESPONSE_VALID_RATIO",
            "OUTCOME_MARK_SETTLEMENT_ELIGIBLE",
        ),
        RuleSignal(
            "W07M02_RULE_OVERSTAY_FEE",
            "充满后超时占位惩罚",
            "cost_term",
            "ParkingEvent",
            "车辆达到目标 SOC 后继续占位时，调度应优先释放车位或计入占位成本。",
            "operator_rule",
            "来自充电运营平台超时占位费、停车周转规则。",
            "PolicyRuleHard + OutcomeBinding",
            "SHAPE_PARKING_OVERSTAY",
            "OUTCOME_CALCULATE_OVERSTAY_COST",
        ),
        RuleSignal(
            "W07M02_RULE_GREEN_CERT",
            "绿证与低碳收益",
            "carbon_reward",
            "GreenCertificateAsset / DispatchPolicyProfile",
            "绿色电量可折算为绿证或低碳收益，进入调度奖励项。",
            "policy_library",
            "来自绿证、绿电交易和碳收益相关规则的调度化改写。",
            "PolicyFact + OutcomeBinding",
            "SHAPE_GREEN_ENERGY_ACCOUNTING",
            "OUTCOME_ADD_CARBON_REWARD",
        ),
    ]


def _row_to_case(scene: str, row: dict[str, str]) -> dict[str, Any]:
    current_soc = _float(row, "SOC_percent")
    target_soc = _float(row, "Target_SOC_percent")
    battery = _float(row, "Battery_Capacity_kWh")
    rated_power = _float(row, "Rated_Power_kW")
    planned_stay = _float(row, "Planned_Stay_h")
    actual_stay = _float(row, "Actual_Stay_h")
    tariff = _float(row, "Tariff_CNY_per_kWh")
    overstay_minutes = _float(row, "Overstay_s") / 60.0
    gap_kwh = max(0.0, (target_soc - current_soc) / 100.0 * battery)
    context = _station_context(scene)
    minimum_departure_soc = 45.0 if scene != "Highway" else 60.0
    if scene == "Office":
        minimum_departure_soc = 55.0
    if scene == "Residential":
        minimum_departure_soc = 50.0
    if scene == "V2GPeak":
        minimum_departure_soc = 62.0

    return {
        "case_id": f"W07M03_{scene.upper()}_001",
        "scene": scene,
        "case_title": {
            "Office": "办公区长停留车辆参与午间削峰",
            "Commercial": "商圈快充车辆在排队压力下完成快速补能",
            "Residential": "居民区夜间车辆延迟至谷段充电",
            "Highway": "高速低 SOC 车辆优先保障出行安全",
            "V2GPeak": "晚高峰授权车辆参与 V2G 响应",
        }[scene],
        "station": context,
        "vehicle_state": {
            "episode_id": row.get("Episode_ID"),
            "charger_id": row.get("Charger_ID"),
            "time_of_day": _time_label(_float(row, "TimeOfDay_s")),
            "battery_capacity_kWh": round(battery, 2),
            "current_soc_percent": round(current_soc, 2),
            "target_soc_percent": round(target_soc, 2),
            "minimum_departure_soc_percent": minimum_departure_soc,
            "planned_stay_h": round(planned_stay, 2),
            "actual_stay_h": round(actual_stay, 2),
            "parking_grace_h": round(_float(row, "Parking_Grace_h"), 2),
            "rated_power_kW": round(rated_power, 2),
            "tariff_CNY_per_kWh": round(tariff, 2),
            "energy_gap_kWh": round(gap_kwh, 2),
            "overstay_minutes": round(overstay_minutes, 1),
            "weather_code": int(_float(row, "Weather_Code")),
            "human_interference_flag": int(_float(row, "Human_Interference_Flag")),
            "departure_code": int(_float(row, "Departure_Code")),
        },
    }


def _candidate_actions(case: dict[str, Any]) -> list[DispatchAction]:
    scene = case["scene"]
    state = case["vehicle_state"]
    gap = state["energy_gap_kWh"]
    planned_stay = state["planned_stay_h"]
    current_soc = state["current_soc_percent"]
    battery = state["battery_capacity_kWh"]
    v2g_margin = max(0.0, (current_soc - state["minimum_departure_soc_percent"]) / 100.0 * battery)
    actions = [
        DispatchAction("charge_now", "立即充电至目标 SOC", "charge", min(gap, state["rated_power_kW"] * max(0.15, min(planned_stay, 1.0)))),
        DispatchAction("delay_to_valley", "延迟至谷段充电", "delay_charge", gap, delay_hours=2.5),
        DispatchAction("v2g_peak_discharge", "高峰 V2G 放电响应", "v2g_discharge", 0.0, discharge_kwh=min(18.0, v2g_margin)),
        DispatchAction("release_overstay_parking", "释放超时占位车位", "parking_release", 0.0, release_minutes=state["overstay_minutes"]),
    ]
    if scene == "Highway":
        actions.append(DispatchAction("safety_fast_charge", "安全优先快充至最低离站 SOC", "safety_charge", min(gap, 28.0)))
    return actions


def _build_kg_view(case: dict[str, Any]) -> dict[str, Any]:
    state = case["vehicle_state"]
    station = case["station"]
    case_id = case["case_id"].lower()
    nodes = [
        {
            "id": f"veh:{case_id}",
            "type": "Vehicle",
            "label": f"EV {state['episode_id']}",
            "fields": {
                "current_soc_percent": state["current_soc_percent"],
                "target_soc_percent": state["target_soc_percent"],
                "minimum_departure_soc_percent": state["minimum_departure_soc_percent"],
                "battery_capacity_kWh": state["battery_capacity_kWh"],
            },
        },
        {
            "id": f"station:{case_id}",
            "type": "Station",
            "label": station["station_name"],
            "fields": {
                "station_type": station["station_type"],
                "carbon_intensity": station["carbon_intensity"],
                "grid_status": station["grid_status"],
            },
        },
        {
            "id": f"charger:{case_id}",
            "type": "Charger",
            "label": f"Charger {state['charger_id']}",
            "fields": {
                "rated_power_kW": state["rated_power_kW"],
                "tariff_CNY_per_kWh": state["tariff_CNY_per_kWh"],
            },
        },
        {
            "id": f"event:charging:{case_id}",
            "type": "ChargingEvent",
            "label": "ChargingEvent",
            "fields": {
                "time_of_day": state["time_of_day"],
                "planned_stay_h": state["planned_stay_h"],
                "energy_gap_kWh": state["energy_gap_kWh"],
            },
        },
        {
            "id": f"event:parking:{case_id}",
            "type": "ParkingEvent",
            "label": "ParkingEvent",
            "fields": {
                "parking_grace_h": state["parking_grace_h"],
                "overstay_minutes": state["overstay_minutes"],
            },
        },
        {
            "id": f"profile:{case_id}",
            "type": "DispatchPolicyProfile",
            "label": "多目标调度画像",
            "fields": {
                "economic_weight": 0.32,
                "grid_support_weight": 0.26,
                "carbon_weight": 0.22,
                "comfort_weight": 0.14,
                "policy_weight": 0.06,
            },
        },
    ]
    if station["demand_response_active"]:
        nodes.append(
            {
                "id": f"event:dr:{case_id}",
                "type": "DemandResponseEvent",
                "label": "DemandResponseEvent",
                "fields": {
                    "target_response_kW": station["target_response_kW"],
                    "actual_response_kW": station["actual_response_kW"],
                    "response_ratio": round(station["actual_response_kW"] / station["target_response_kW"], 3)
                    if station["target_response_kW"]
                    else 0.0,
                },
            }
        )
    edges = [
        {"source": f"veh:{case_id}", "relation": "uses", "target": f"charger:{case_id}"},
        {"source": f"charger:{case_id}", "relation": "located_at", "target": f"station:{case_id}"},
        {"source": f"event:charging:{case_id}", "relation": "for_vehicle", "target": f"veh:{case_id}"},
        {"source": f"event:parking:{case_id}", "relation": "after_or_during", "target": f"event:charging:{case_id}"},
        {"source": f"profile:{case_id}", "relation": "controls_scoring_for", "target": f"event:charging:{case_id}"},
    ]
    if station["demand_response_active"]:
        edges.append({"source": f"event:dr:{case_id}", "relation": "requests_flexibility_from", "target": f"station:{case_id}"})
    return {"nodes": nodes, "edges": edges}


def _shape_checks_from_hits(action_result: dict[str, Any]) -> list[dict[str, Any]]:
    checks = []
    for hit in action_result["rule_hits"]:
        rule_id = hit["rule_id"]
        effect = hit["effect"]
        if rule_id == "W07M02_RULE_SOC_SAFE":
            target = "Vehicle / V2GDischargeEvent"
            shape_id = "SHAPE_SOC_DEPARTURE_SAFE"
            field_checks = ["current_soc_percent", "minimum_departure_soc_percent", "projected_soc_after_discharge_percent"]
        elif rule_id == "W07M02_RULE_VALLEY_CHARGE":
            target = "ChargingEvent"
            shape_id = "SHAPE_STAY_WINDOW_AND_TARIFF"
            field_checks = ["planned_stay_h", "tariff_CNY_per_kWh", "delay_hours"]
        elif rule_id == "W07M02_RULE_V2G_PEAK_REWARD":
            target = "V2GDischargeEvent"
            shape_id = "SHAPE_V2G_SOC_AND_AUTH"
            field_checks = ["owner_authorization_status", "discharge_kWh", "current_soc_percent"]
        elif rule_id == "W07M02_RULE_DR_VALID":
            target = "DemandResponseEvent"
            shape_id = "SHAPE_DEMAND_RESPONSE_VALID_RATIO"
            field_checks = ["target_response_kW", "actual_response_kW", "response_ratio"]
        elif rule_id == "W07M02_RULE_OVERSTAY_FEE":
            target = "ParkingEvent"
            shape_id = "SHAPE_PARKING_OVERSTAY"
            field_checks = ["overstay_minutes", "overstay_fee_rate_CNY_per_min"]
        elif rule_id == "W07M02_RULE_GREEN_CERT":
            target = "GreenCertificateAsset / ChargingEvent"
            shape_id = "SHAPE_GREEN_ENERGY_ACCOUNTING"
            field_checks = ["energy_kWh", "green_cert_bonus_per_kWh"]
        else:
            target = "DispatchActionContext"
            shape_id = f"SHAPE_{rule_id}"
            field_checks = ["action_context"]
        passed = effect not in {"block"}
        checks.append(
            {
                "shape_id": shape_id,
                "source_rule_id": rule_id,
                "target_type": target,
                "fields_checked": field_checks,
                "passed": passed,
                "effect": effect,
                "message": hit["detail"],
            }
        )
    return checks


def _outcomes_from_action(action_result: dict[str, Any]) -> list[dict[str, Any]]:
    outcomes = []
    if action_result["blocked"]:
        outcomes.append(
            {
                "outcome_binding": "OUTCOME_BLOCK_ACTION",
                "write_to": "DispatchActionContext.blocked",
                "value": True,
                "reason": "硬约束未通过，候选动作不参与最终选择。",
            }
        )
    cost_reward = action_result["cost_reward"]
    if cost_reward["estimated_cost_CNY"]:
        outcomes.append(
            {
                "outcome_binding": "OUTCOME_WRITE_COST_TERM",
                "write_to": "DispatchActionContext.cost_terms.estimated_cost_CNY",
                "value": cost_reward["estimated_cost_CNY"],
                "reason": "将电价、能量需求或快充成本写入调度成本项。",
            }
        )
    if cost_reward["estimated_reward_CNY"]:
        outcomes.append(
            {
                "outcome_binding": "OUTCOME_WRITE_REWARD_TERM",
                "write_to": "DispatchActionContext.reward_terms.estimated_reward_CNY",
                "value": cost_reward["estimated_reward_CNY"],
                "reason": "将 V2G 收益、占位成本避免或响应收益写入调度收益项。",
            }
        )
    for hit in action_result["rule_hits"]:
        if hit["rule_id"] == "W07M02_RULE_GREEN_CERT":
            outcomes.append(
                {
                    "outcome_binding": "OUTCOME_ADD_CARBON_REWARD",
                    "write_to": "DispatchActionContext.carbon_reward",
                    "value": hit["score_delta"],
                    "reason": "绿色电量和绿证收益进入低碳评分。",
                }
            )
        if hit["rule_id"] == "W07M02_RULE_DR_VALID" and hit["effect"] == "satisfy":
            outcomes.append(
                {
                    "outcome_binding": "OUTCOME_MARK_SETTLEMENT_ELIGIBLE",
                    "write_to": "DemandResponseEvent.settlement_eligible",
                    "value": True,
                    "reason": "需求响应比例通过有效性检查，可进入结算。",
                }
            )
    outcomes.append(
        {
            "outcome_binding": "OUTCOME_WRITE_MULTI_OBJECTIVE_SCORE",
            "write_to": "DispatchActionContext.score_total",
            "value": action_result["score_total"],
            "reason": "调度器汇总成本、收益、硬约束和多目标评分。",
        }
    )
    return outcomes


def _score_action(case: dict[str, Any], action: DispatchAction) -> dict[str, Any]:
    state = case["vehicle_state"]
    station = case["station"]
    tariff = state["tariff_CNY_per_kWh"]
    valley_tariff = 1.00
    peak_discharge_price = 1.50
    green_cert_bonus_per_kwh = 0.035
    overstay_fee_rate = 2.0
    minimum_soc = state["minimum_departure_soc_percent"]
    current_soc = state["current_soc_percent"]
    battery = state["battery_capacity_kWh"]
    projected_soc_after_discharge = current_soc - (action.discharge_kwh / battery * 100.0 if battery else 0.0)

    hard_blocked = False
    rule_hits: list[dict[str, Any]] = []
    economic = 0.0
    grid = 0.0
    carbon = 0.0
    comfort = 0.0
    policy = 0.0
    cost = 0.0
    reward = 0.0

    def hit(rule_id: str, effect: str, detail: str, delta: float = 0.0) -> None:
        rule_hits.append({"rule_id": rule_id, "effect": effect, "detail": detail, "score_delta": round(delta, 2)})

    if action.action_type == "charge":
        cost = action.energy_kwh * tariff
        economic = 70 - cost * 1.7
        grid = 48 if tariff <= 1.2 else 36
        carbon = 40 - station["carbon_intensity"] * action.energy_kwh * 0.9
        comfort = 82
        policy = 6
        hit("W07M02_RULE_SOC_SAFE", "satisfy", "立即补能可以保障离站 SOC。", 4)
    elif action.action_type == "delay_charge":
        cost = action.energy_kwh * valley_tariff
        enough_time = state["planned_stay_h"] >= action.delay_hours + min(1.0, action.energy_kwh / max(state["rated_power_kW"], 1.0))
        if not enough_time:
            hard_blocked = True
            hit("W07M02_RULE_SOC_SAFE", "block", "停留时间不足，延迟后可能无法满足离站 SOC。", -100)
        else:
            hit("W07M02_RULE_VALLEY_CHARGE", "reward", "可转移到谷段充电，降低成本并避开高峰。", 14)
            policy += 14
        economic = 78 - cost * 1.2
        grid = 82
        carbon = 62 + action.energy_kwh * green_cert_bonus_per_kwh
        comfort = 68 if action.delay_hours > 2 else 76
        if case["scene"] == "Residential":
            economic += 12
            grid += 10
            carbon += 8
            policy += 6
            hit("W07M02_RULE_VALLEY_CHARGE", "scene_bonus", "居民区长停留夜间车辆更适合转移到谷段慢充。", 10)
    elif action.action_type == "v2g_discharge":
        if action.discharge_kwh <= 0.1 or projected_soc_after_discharge < minimum_soc:
            hard_blocked = True
            hit("W07M02_RULE_SOC_SAFE", "block", "放电后预计 SOC 低于最低离站边界。", -100)
        elif case["scene"] not in {"V2GPeak", "Office"} and state["current_soc_percent"] < state["target_soc_percent"]:
            hard_blocked = True
            hit("W07M02_RULE_SOC_SAFE", "block", "该车辆尚未接近目标 SOC，不宜在普通补能场景中优先放电。", -100)
        else:
            reward = action.discharge_kwh * (peak_discharge_price - valley_tariff)
            hit("W07M02_RULE_V2G_PEAK_REWARD", "reward", "高峰放电产生 V2G 净收益。", 16)
            policy += 16
            if station["demand_response_active"]:
                ratio = station["actual_response_kW"] / station["target_response_kW"] if station["target_response_kW"] else 0
                valid = 0.7 <= ratio <= 1.3
                hit("W07M02_RULE_DR_VALID", "satisfy" if valid else "warn", f"需求响应比例为 {ratio:.2f}。", 8 if valid else -8)
                policy += 8 if valid else -8
        economic = 65 + reward * 4
        grid = 90 if station["demand_response_active"] else 72
        carbon = 78
        comfort = max(35, 78 - action.discharge_kwh * 1.8)
        if case["scene"] == "V2GPeak":
            economic += 10
            grid += 8
            carbon += 6
            policy += 8
            hit("W07M02_RULE_V2G_PEAK_REWARD", "scene_bonus", "晚高峰响应事件中，授权 V2G 车辆被优先调用。", 12)
    elif action.action_type == "parking_release":
        avoid_fee = min(action.release_minutes * overstay_fee_rate, 200.0)
        reward = avoid_fee
        hit("W07M02_RULE_OVERSTAY_FEE", "cost_avoidance", "释放车位可避免继续产生超时占位成本。", min(18, avoid_fee / 8))
        economic = 60 + min(30, avoid_fee / 6)
        grid = 74
        carbon = 45
        comfort = 54
        policy = min(18, avoid_fee / 8)
        if case["scene"] == "Highway" and avoid_fee < 30:
            economic -= 16
            grid -= 8
            policy -= 6
            hit("W07M02_RULE_SOC_SAFE", "priority_adjust", "高速低 SOC 场景中，轻微占位收益低于补能安全需求。", -12)
    elif action.action_type == "safety_charge":
        cost = action.energy_kwh * tariff
        hit("W07M02_RULE_SOC_SAFE", "satisfy", "高速低 SOC 场景优先满足最低离站电量。", 20)
        economic = 55 - cost
        grid = 50
        carbon = 34
        comfort = 95
        policy = 20
        if case["scene"] == "Highway":
            economic += 28
            grid += 18
            carbon += 6
            policy += 24
            hit("W07M02_RULE_SOC_SAFE", "scene_bonus", "高速低 SOC 车辆以出行安全和快速补能为最高优先级。", 24)
    else:
        economic = grid = carbon = comfort = 50

    if action.action_type in {"charge", "delay_charge"} and action.energy_kwh > 0:
        green_bonus = action.energy_kwh * green_cert_bonus_per_kwh
        carbon += green_bonus
        hit("W07M02_RULE_GREEN_CERT", "carbon_reward", "绿色电量/绿证收益进入低碳评分。", green_bonus)

    total = 0.32 * economic + 0.26 * grid + 0.22 * carbon + 0.14 * comfort + 0.06 * policy
    if hard_blocked:
        total = -999.0

    action_context = {
        "action_id": action.action_id,
        "action_type": action.action_type,
        "target_event_types": {
            "charge": ["ChargingEvent"],
            "delay_charge": ["ChargingEvent", "DispatchPolicyProfile"],
            "v2g_discharge": ["V2GDischargeEvent", "DemandResponseEvent", "Vehicle"],
            "parking_release": ["ParkingEvent", "Charger"],
            "safety_charge": ["ChargingEvent", "Vehicle"],
        }.get(action.action_type, ["DispatchActionContext"]),
        "candidate_fields": {
            "energy_kWh": round(action.energy_kwh, 2),
            "delay_hours": round(action.delay_hours, 2),
            "discharge_kWh": round(action.discharge_kwh, 2),
            "release_minutes": round(action.release_minutes, 1),
            "projected_soc_after_discharge_percent": round(projected_soc_after_discharge, 2),
        },
    }
    result = {
        "action_id": action.action_id,
        "action_name": action.action_name,
        "action_type": action.action_type,
        "action_context": action_context,
        "blocked": hard_blocked,
        "score_total": round(total, 2),
        "score_breakdown": {
            "economic": round(max(0, min(economic, 100)), 2),
            "grid_support": round(max(0, min(grid, 100)), 2),
            "carbon_reduction": round(max(0, min(carbon, 100)), 2),
            "user_comfort": round(max(0, min(comfort, 100)), 2),
            "policy_bonus": round(policy, 2),
        },
        "cost_reward": {
            "estimated_cost_CNY": round(cost, 2),
            "estimated_reward_CNY": round(reward, 2),
            "net_value_CNY": round(reward - cost, 2),
            "energy_kWh": round(action.energy_kwh, 2),
            "discharge_kWh": round(action.discharge_kwh, 2),
            "release_minutes": round(action.release_minutes, 1),
        },
        "rule_hits": rule_hits,
        "projected_state_update": {
            "projected_soc_after_discharge_percent": round(projected_soc_after_discharge, 2),
            "load_shifted_to_valley_kWh": round(action.energy_kwh if action.action_type == "delay_charge" and not hard_blocked else 0.0, 2),
            "v2g_response_kWh": round(action.discharge_kwh if action.action_type == "v2g_discharge" and not hard_blocked else 0.0, 2),
            "parking_minutes_released": round(action.release_minutes if action.action_type == "parking_release" else 0.0, 1),
        },
    }
    result["shape_checks"] = _shape_checks_from_hits(result)
    result["outcome_writes"] = _outcomes_from_action(result)
    return result


def _evaluate_case(case: dict[str, Any]) -> dict[str, Any]:
    action_results = [_score_action(case, action) for action in _candidate_actions(case)]
    feasible = [item for item in action_results if not item["blocked"]]
    selected = max(feasible, key=lambda item: item["score_total"]) if feasible else max(action_results, key=lambda item: item["score_total"])
    return {
        **case,
        "kg_runtime_view": _build_kg_view(case),
        "runtime_pipeline": [
            "dataset_build EV 事件字段读取",
            "映射为 Vehicle / Charger / ChargingEvent / ParkingEvent 等图谱对象",
            "为每个候选动作生成 DispatchActionContext",
            "按目标对象和调度接口筛选 PolicyRule 与 Shape",
            "执行 Shape 字段检查并标记 blocked 或 passed",
            "触发 OutcomeBinding 写回成本、收益、结算资格和多目标评分",
            "调度器选择未被硬约束阻断且综合评分最高的动作",
        ],
        "candidate_actions": action_results,
        "selected_action": selected,
        "decision_summary": {
            "selected_action_id": selected["action_id"],
            "selected_action_name": selected["action_name"],
            "why_selected": _decision_reason(selected),
            "score_total": selected["score_total"],
        },
    }


def _decision_reason(action_result: dict[str, Any]) -> str:
    action_id = action_result["action_id"]
    reasons = {
        "charge_now": "当前补能收益稳定，能够较快满足目标 SOC，适用于停留窗口较短或电量安全优先场景。",
        "delay_to_valley": "停留窗口允许转移负荷，谷段电价较低，同时改善电网友好和低碳评分。",
        "v2g_peak_discharge": "车辆具备 SOC 余量且需求响应有效，高峰放电可获得收益并支撑电网。",
        "release_overstay_parking": "车辆已产生明显占位，释放车位能降低占位成本并提升站点周转。",
        "safety_fast_charge": "高速低 SOC 场景下用户出行安全优先，高功率快充优先级最高。",
    }
    return reasons.get(action_id, "该动作在当前多目标评分中综合得分最高。")


def _build_html(result: dict[str, Any]) -> str:
    data_json = json.dumps(result, ensure_ascii=False)
    template = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Week07 M03 EV-VPP 图谱规则调度 Demo</title>
  <style>
    :root {
      --ink: #102325;
      --muted: #647577;
      --paper: #f5efe4;
      --card: rgba(255, 255, 255, .78);
      --line: rgba(16, 35, 37, .14);
      --green: #197a55;
      --teal: #1c8a8a;
      --blue: #245f91;
      --amber: #c87924;
      --red: #b24a3e;
      --shadow: 0 28px 90px rgba(20, 41, 45, .18);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      color: var(--ink);
      font-family: "Avenir Next", "Trebuchet MS", "Noto Sans SC", sans-serif;
      background:
        radial-gradient(circle at 8% 10%, rgba(255, 206, 126, .46), transparent 28rem),
        radial-gradient(circle at 82% 4%, rgba(54, 143, 132, .34), transparent 26rem),
        radial-gradient(circle at 78% 88%, rgba(36, 95, 145, .16), transparent 25rem),
        linear-gradient(135deg, #f7f0e3 0%, #eaf2ed 48%, #f6ead8 100%);
    }
    header {
      padding: 44px min(5vw, 64px) 20px;
    }
    .hero {
      display: grid;
      grid-template-columns: minmax(0, 1.35fr) minmax(280px, .65fr);
      gap: 24px;
      align-items: stretch;
    }
    h1 {
      margin: 0;
      max-width: 1000px;
      font-size: clamp(36px, 5.6vw, 78px);
      line-height: .95;
      letter-spacing: -.06em;
    }
    .lead {
      max-width: 920px;
      margin: 20px 0 0;
      color: var(--muted);
      font-size: 18px;
      line-height: 1.75;
    }
    .panel, .sidebar, .stage, .runtime-card, .rule-card {
      background: var(--card);
      border: 1px solid rgba(255,255,255,.74);
      border-radius: 30px;
      box-shadow: var(--shadow);
      backdrop-filter: blur(18px);
    }
    .panel {
      padding: 22px;
      display: grid;
      gap: 14px;
    }
    .kpi {
      padding: 17px;
      border-radius: 22px;
      background: linear-gradient(135deg, rgba(25,122,85,.12), rgba(36,95,145,.10));
      border: 1px solid var(--line);
    }
    .kpi span, .eyebrow, .mini-label {
      display: block;
      color: var(--muted);
      font-size: 12px;
      letter-spacing: .12em;
      text-transform: uppercase;
    }
    .kpi b {
      display: block;
      margin-top: 7px;
      font-size: 28px;
    }
    main {
      padding: 10px min(5vw, 64px) 64px;
      display: grid;
      grid-template-columns: 300px minmax(0, 1fr);
      gap: 24px;
      align-items: start;
    }
    .sidebar {
      position: sticky;
      top: 18px;
      padding: 18px;
    }
    .case-button {
      width: 100%;
      margin: 8px 0;
      padding: 14px;
      border: 1px solid var(--line);
      border-radius: 18px;
      background: rgba(255,255,255,.58);
      color: var(--ink);
      text-align: left;
      cursor: pointer;
      transition: transform .18s ease, background .18s ease, border-color .18s ease;
    }
    .case-button:hover { transform: translateY(-1px); }
    .case-button.active {
      color: white;
      background: linear-gradient(135deg, #153d3d, #197a55);
      border-color: rgba(255,255,255,.35);
    }
    .case-button strong {
      display: block;
      margin-bottom: 4px;
      font-size: 15px;
    }
    .case-button small { color: inherit; opacity: .78; }
    .stage {
      min-height: 720px;
      overflow: hidden;
    }
    .stage-head {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(260px, 340px);
      gap: 24px;
      padding: clamp(22px, 4vw, 36px);
      background: linear-gradient(135deg, rgba(255,255,255,.62), rgba(232,244,239,.52));
      border-bottom: 1px solid var(--line);
    }
    h2 {
      margin: 8px 0 10px;
      font-size: clamp(26px, 3.2vw, 42px);
      letter-spacing: -.04em;
    }
    .summary-text {
      margin: 0;
      color: var(--muted);
      line-height: 1.75;
    }
    .decision {
      padding: 22px;
      border-radius: 25px;
      color: white;
      background: linear-gradient(135deg, #123b3d, #197a55);
      box-shadow: 0 18px 44px rgba(25, 122, 85, .23);
    }
    .decision span { color: rgba(255,255,255,.70); }
    .decision strong {
      display: block;
      margin: 11px 0 8px;
      font-size: 24px;
      line-height: 1.2;
    }
    .decision em { font-style: normal; color: rgba(255,255,255,.82); }
    .content {
      padding: clamp(20px, 3vw, 32px);
      display: grid;
      gap: 22px;
    }
    .state-grid {
      display: grid;
      grid-template-columns: repeat(6, minmax(120px, 1fr));
      gap: 12px;
    }
    .state-grid div, .node, .edge, .action-card, .trace-box, .pipeline-step {
      border: 1px solid var(--line);
      background: rgba(255,255,255,.56);
      border-radius: 18px;
    }
    .state-grid div { padding: 14px; }
    .state-grid b {
      display: block;
      margin-top: 7px;
      font-size: 16px;
    }
    .section-title {
      display: flex;
      justify-content: space-between;
      gap: 16px;
      align-items: end;
      margin-bottom: 12px;
    }
    .section-title h3 {
      margin: 0;
      font-size: 22px;
      letter-spacing: -.02em;
    }
    .section-title p {
      margin: 0;
      max-width: 680px;
      color: var(--muted);
      line-height: 1.6;
      font-size: 14px;
    }
    .pipeline {
      display: grid;
      grid-template-columns: repeat(7, minmax(120px, 1fr));
      gap: 10px;
    }
    .pipeline-step {
      padding: 13px;
      min-height: 96px;
      position: relative;
    }
    .pipeline-step b {
      display: inline-grid;
      place-items: center;
      width: 26px;
      height: 26px;
      margin-bottom: 8px;
      border-radius: 50%;
      color: white;
      background: var(--blue);
      font-size: 13px;
    }
    .pipeline-step span {
      display: block;
      color: var(--muted);
      font-size: 13px;
      line-height: 1.45;
    }
    .kg-grid {
      display: grid;
      grid-template-columns: minmax(0, 1.25fr) minmax(260px, .75fr);
      gap: 14px;
    }
    .nodes {
      display: grid;
      grid-template-columns: repeat(3, minmax(180px, 1fr));
      gap: 12px;
    }
    .node {
      padding: 15px;
      position: relative;
      overflow: hidden;
    }
    .node::before {
      content: "";
      position: absolute;
      inset: 0 auto 0 0;
      width: 5px;
      background: linear-gradient(var(--green), var(--blue));
    }
    .node h4, .action-card h4, .rule-card h4 {
      margin: 0;
      font-size: 16px;
    }
    .node .type {
      display: inline-block;
      margin: 8px 0;
      padding: 4px 8px;
      border-radius: 999px;
      background: rgba(28,138,138,.12);
      color: var(--teal);
      font-size: 12px;
      font-weight: 700;
    }
    .field-list {
      display: grid;
      gap: 5px;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.35;
    }
    .edges {
      display: grid;
      gap: 9px;
      align-content: start;
    }
    .edge {
      padding: 12px;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.45;
    }
    .edge b {
      color: var(--ink);
      font-size: 13px;
    }
    .action-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(220px, 1fr));
      gap: 12px;
    }
    .action-card {
      padding: 15px;
      cursor: pointer;
      transition: transform .16s ease, border-color .16s ease, background .16s ease;
    }
    .action-card:hover { transform: translateY(-1px); }
    .action-card.active {
      border-color: rgba(25,122,85,.50);
      background: rgba(232, 248, 240, .78);
    }
    .action-card.blocked {
      background: rgba(178, 74, 62, .08);
      opacity: .72;
    }
    .action-top {
      display: flex;
      justify-content: space-between;
      gap: 12px;
    }
    .score {
      flex: 0 0 auto;
      padding: 6px 10px;
      border-radius: 999px;
      color: white;
      background: var(--blue);
      font-size: 13px;
      font-weight: 800;
    }
    .blocked .score { background: var(--red); }
    .metric {
      display: grid;
      grid-template-columns: 46px 40px 1fr;
      gap: 7px;
      align-items: center;
      margin: 9px 0;
      color: var(--muted);
      font-size: 12px;
    }
    .metric i {
      display: block;
      height: 7px;
      border-radius: 999px;
      background: linear-gradient(90deg, var(--amber), var(--green));
    }
    .money {
      margin: 12px 0 0;
      color: var(--muted);
      font-size: 13px;
      line-height: 1.5;
    }
    .trace-grid {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 14px;
    }
    .trace-box {
      padding: 16px;
    }
    .trace-box h4 {
      margin: 0 0 10px;
      font-size: 17px;
    }
    .check, .write, .hit {
      padding: 11px;
      margin: 9px 0;
      border-radius: 14px;
      background: rgba(255,255,255,.58);
      border: 1px solid var(--line);
      color: var(--muted);
      font-size: 13px;
      line-height: 1.5;
    }
    .check.pass { border-color: rgba(25,122,85,.28); }
    .check.fail { border-color: rgba(178,74,62,.35); background: rgba(178,74,62,.07); }
    .tag {
      display: inline-block;
      margin: 0 6px 6px 0;
      padding: 4px 8px;
      border-radius: 999px;
      background: rgba(36,95,145,.11);
      color: var(--blue);
      font-size: 12px;
      font-weight: 700;
    }
    .rules {
      display: grid;
      grid-template-columns: repeat(3, minmax(220px, 1fr));
      gap: 12px;
    }
    .rule-card {
      padding: 16px;
    }
    .rule-card p {
      color: var(--muted);
      line-height: 1.55;
      font-size: 13px;
    }
    .source-policy_library { background: rgba(25,122,85,.12); color: var(--green); }
    .source-operator_rule { background: rgba(200,121,36,.14); color: var(--amber); }
    .source-engineering_heuristic { background: rgba(36,95,145,.12); color: var(--blue); }
    details {
      color: var(--muted);
    }
    pre {
      overflow: auto;
      max-height: 380px;
      padding: 18px;
      border-radius: 18px;
      background: #102325;
      color: #e9f6ef;
      font-size: 12px;
      line-height: 1.55;
    }
    @media (max-width: 1280px) {
      main, .hero, .stage-head, .kg-grid, .trace-grid { grid-template-columns: 1fr; }
      .sidebar { position: static; }
      .state-grid, .nodes, .action-grid, .rules { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .pipeline { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    }
    @media (max-width: 760px) {
      header { padding-top: 30px; }
      .state-grid, .nodes, .action-grid, .rules, .pipeline { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header>
    <div class="hero">
      <div>
        <p class="eyebrow">Week07 M03 · KG Runtime Slice</p>
        <h1>规则在图谱中运行，并驱动 EV-VPP 协同调度</h1>
        <p class="lead">本 demo 将 EV 充电事件映射为图谱对象，再把规则库中的 PolicyRule、运营规则和工程约束转换为 Shape 检查与 OutcomeBinding 写回，展示一次候选动作从生成、校验、评分到选择的完整静态运行切片。</p>
      </div>
      <aside class="panel">
        <div class="kpi"><span>调度案例</span><b id="kpi-case">0</b></div>
        <div class="kpi"><span>候选动作</span><b id="kpi-action">0</b></div>
        <div class="kpi"><span>规则信号</span><b id="kpi-rule">0</b></div>
      </aside>
    </div>
  </header>

  <main>
    <aside class="sidebar">
      <p class="eyebrow">Scenarios</p>
      <div id="case-list"></div>
      <details>
        <summary>完整 JSON 数据</summary>
        <pre id="json-view"></pre>
      </details>
    </aside>

    <section class="stage">
      <div class="stage-head">
        <div>
          <p class="eyebrow" id="case-scene"></p>
          <h2 id="case-title"></h2>
          <p class="summary-text" id="case-summary"></p>
        </div>
        <div class="decision">
          <span>推荐调度动作</span>
          <strong id="selected-action"></strong>
          <em id="selected-score"></em>
        </div>
      </div>

      <div class="content">
        <section>
          <div class="section-title">
            <div>
              <p class="eyebrow">Event State</p>
              <h3>调度事件背景</h3>
            </div>
            <p>从 dataset_build 的 EV 事件字段中读取车辆、站点、充电和停车状态，作为图谱运行时的输入状态。</p>
          </div>
          <div class="state-grid" id="state-grid"></div>
        </section>

        <section>
          <div class="section-title">
            <div>
              <p class="eyebrow">Runtime Pipeline</p>
              <h3>规则在图谱中运行</h3>
            </div>
            <p>当前页面是静态原型，但数据结构按后续动态图谱 runtime 组织：对象映射、动作上下文、规则筛选、Shape 检查、Outcome 写回和调度选择。</p>
          </div>
          <div class="pipeline" id="pipeline"></div>
        </section>

        <section>
          <div class="section-title">
            <div>
              <p class="eyebrow">KG Runtime View</p>
              <h3>图谱对象与关系</h3>
            </div>
            <p>每个案例都生成 Vehicle、Station、Charger、ChargingEvent、ParkingEvent、DispatchPolicyProfile 等对象；规则按目标对象和动作接口被筛选。</p>
          </div>
          <div class="kg-grid">
            <div class="nodes" id="kg-nodes"></div>
            <div class="edges" id="kg-edges"></div>
          </div>
        </section>

        <section>
          <div class="section-title">
            <div>
              <p class="eyebrow">Candidate Actions</p>
              <h3>候选动作评分</h3>
            </div>
            <p>点击任一候选动作，可查看其命中的规则、Shape 检查和 OutcomeBinding 写回结果。硬约束失败的动作会被 blocked，不参与最终推荐。</p>
          </div>
          <div class="action-grid" id="action-grid"></div>
        </section>

        <section>
          <div class="section-title">
            <div>
              <p class="eyebrow">Shape & OutcomeBinding</p>
              <h3>当前动作运行轨迹</h3>
            </div>
            <p>调度评分不是要求所有规则共用一个公式；规则先写入成本、收益、阻断、结算资格或低碳奖励，再由调度器统一聚合。</p>
          </div>
          <div class="trace-grid">
            <div class="trace-box">
              <h4>规则命中</h4>
              <div id="rule-hits"></div>
            </div>
            <div class="trace-box">
              <h4>Shape 检查</h4>
              <div id="shape-checks"></div>
            </div>
            <div class="trace-box">
              <h4>OutcomeBinding 写回</h4>
              <div id="outcome-writes"></div>
            </div>
            <div class="trace-box">
              <h4>动作上下文</h4>
              <div id="action-context"></div>
            </div>
          </div>
        </section>

        <section>
          <div class="section-title">
            <div>
              <p class="eyebrow">Policy Rules</p>
              <h3>参与调度的规则来源</h3>
            </div>
            <p>本 demo 不是将 300+ 条规则全部运行，而是选取已投影规则、运营规则和必要工程约束组成调度切片；后续可按 target object 和 dispatch interface 扩展筛选。</p>
          </div>
          <div class="rules" id="rules"></div>
        </section>
      </div>
    </section>
  </main>

  <script id="demo-data" type="application/json">__DATA_JSON__</script>
  <script>
    const data = JSON.parse(document.getElementById("demo-data").textContent);
    let currentCaseIndex = 0;
    let currentActionId = null;

    const sourceLabels = {
      policy_library: "政策库规则",
      operator_rule: "运营规则",
      engineering_heuristic: "工程约束"
    };

    function el(id) {
      return document.getElementById(id);
    }

    function fmt(value) {
      if (value === null || value === undefined) return "-";
      if (typeof value === "object") return JSON.stringify(value);
      return String(value);
    }

    function renderCaseButtons() {
      el("case-list").innerHTML = data.cases.map((item, idx) => `
        <button class="case-button ${idx === currentCaseIndex ? "active" : ""}" data-case="${idx}">
          <strong>${item.case_title}</strong>
          <small>${item.scene} · ${item.selected_action.action_name}</small>
        </button>
      `).join("");
      document.querySelectorAll(".case-button").forEach(btn => {
        btn.addEventListener("click", () => {
          currentCaseIndex = Number(btn.dataset.case);
          currentActionId = null;
          renderAll();
        });
      });
    }

    function stateItems(caseItem) {
      const s = caseItem.vehicle_state;
      return [
        ["当前时刻", s.time_of_day],
        ["SOC", `${s.current_soc_percent}% → ${s.target_soc_percent}%`],
        ["最低离站 SOC", `${s.minimum_departure_soc_percent}%`],
        ["停留窗口", `${s.planned_stay_h} h`],
        ["当前电价", `${s.tariff_CNY_per_kWh} 元/kWh`],
        ["额定功率", `${s.rated_power_kW} kW`],
        ["能量缺口", `${s.energy_gap_kWh} kWh`],
        ["超时占位", `${s.overstay_minutes} min`],
        ["碳强度", `${caseItem.station.carbon_intensity} kg/kWh`],
        ["需求响应", caseItem.station.demand_response_active ? "启动" : "未启动"],
        ["应约量", `${caseItem.station.target_response_kW} kW`],
        ["实际响应", `${caseItem.station.actual_response_kW} kW`],
      ];
    }

    function renderState(caseItem) {
      el("state-grid").innerHTML = stateItems(caseItem).map(([label, value]) => `
        <div><span class="mini-label">${label}</span><b>${value}</b></div>
      `).join("");
    }

    function renderPipeline(caseItem) {
      el("pipeline").innerHTML = caseItem.runtime_pipeline.map((step, idx) => `
        <div class="pipeline-step"><b>${idx + 1}</b><span>${step}</span></div>
      `).join("");
    }

    function renderKg(caseItem) {
      el("kg-nodes").innerHTML = caseItem.kg_runtime_view.nodes.map(node => `
        <article class="node">
          <h4>${node.label}</h4>
          <span class="type">${node.type}</span>
          <div class="field-list">
            ${Object.entries(node.fields).map(([k, v]) => `<span><b>${k}</b>: ${fmt(v)}</span>`).join("")}
          </div>
        </article>
      `).join("");
      el("kg-edges").innerHTML = caseItem.kg_runtime_view.edges.map(edge => `
        <div class="edge"><b>${edge.source}</b><br>${edge.relation}<br><b>${edge.target}</b></div>
      `).join("");
    }

    function metric(label, value) {
      const width = Math.max(0, Math.min(100, Number(value) || 0));
      return `<div class="metric"><span>${label}</span><b>${value}</b><i style="width:${width}%"></i></div>`;
    }

    function renderActions(caseItem) {
      const selectedId = currentActionId || caseItem.selected_action.action_id;
      const actions = [...caseItem.candidate_actions].sort((a, b) => b.score_total - a.score_total);
      el("action-grid").innerHTML = actions.map(action => {
        const b = action.score_breakdown;
        return `
          <article class="action-card ${action.blocked ? "blocked" : ""} ${action.action_id === selectedId ? "active" : ""}" data-action="${action.action_id}">
            <div class="action-top">
              <h4>${action.action_name}</h4>
              <span class="score">${action.blocked ? "blocked" : action.score_total}</span>
            </div>
            ${metric("经济", b.economic)}
            ${metric("电网", b.grid_support)}
            ${metric("低碳", b.carbon_reduction)}
            ${metric("舒适", b.user_comfort)}
            <p class="money">成本 ${action.cost_reward.estimated_cost_CNY} 元 / 收益 ${action.cost_reward.estimated_reward_CNY} 元 / 净值 ${action.cost_reward.net_value_CNY} 元</p>
          </article>
        `;
      }).join("");
      document.querySelectorAll(".action-card").forEach(card => {
        card.addEventListener("click", () => {
          currentActionId = card.dataset.action;
          renderActions(caseItem);
          renderTrace(caseItem);
        });
      });
    }

    function selectedAction(caseItem) {
      const id = currentActionId || caseItem.selected_action.action_id;
      return caseItem.candidate_actions.find(action => action.action_id === id) || caseItem.selected_action;
    }

    function renderTrace(caseItem) {
      const action = selectedAction(caseItem);
      el("rule-hits").innerHTML = action.rule_hits.map(hit => `
        <div class="hit"><span class="tag">${hit.rule_id}</span><span class="tag">${hit.effect}</span><br>${hit.detail}<br>score_delta: ${hit.score_delta}</div>
      `).join("") || "<p class='summary-text'>当前动作未命中额外规则。</p>";
      el("shape-checks").innerHTML = action.shape_checks.map(check => `
        <div class="check ${check.passed ? "pass" : "fail"}">
          <span class="tag">${check.passed ? "passed" : "blocked"}</span><span class="tag">${check.shape_id}</span>
          <br>target: ${check.target_type}
          <br>fields: ${check.fields_checked.join(", ")}
          <br>${check.message}
        </div>
      `).join("");
      el("outcome-writes").innerHTML = action.outcome_writes.map(write => `
        <div class="write">
          <span class="tag">${write.outcome_binding}</span>
          <br>write_to: ${write.write_to}
          <br>value: ${fmt(write.value)}
          <br>${write.reason}
        </div>
      `).join("");
      el("action-context").innerHTML = `
        <div class="write">
          <span class="tag">${action.action_context.action_type}</span>
          <br>target_event_types: ${action.action_context.target_event_types.join(", ")}
          <br>candidate_fields:
          <pre>${JSON.stringify(action.action_context.candidate_fields, null, 2)}</pre>
        </div>
      `;
    }

    function renderRules() {
      el("rules").innerHTML = data.policy_signals.map(rule => `
        <article class="rule-card">
          <h4>${rule.title}</h4>
          <span class="tag source-${rule.source_category}">${sourceLabels[rule.source_category] || rule.source_category}</span>
          <span class="tag">${rule.effect_type}</span>
          <p>${rule.explanation}</p>
          <p><b>target:</b> ${rule.target}<br><b>shape:</b> ${rule.shape_id}<br><b>outcome:</b> ${rule.outcome_binding}</p>
        </article>
      `).join("");
    }

    function renderAll() {
      const caseItem = data.cases[currentCaseIndex];
      renderCaseButtons();
      el("case-scene").textContent = `${caseItem.scene} · ${caseItem.station.station_type}`;
      el("case-title").textContent = caseItem.case_title;
      el("case-summary").textContent = caseItem.station.grid_status + " " + caseItem.decision_summary.why_selected;
      el("selected-action").textContent = caseItem.selected_action.action_name;
      el("selected-score").textContent = `综合评分 ${caseItem.selected_action.score_total}`;
      renderState(caseItem);
      renderPipeline(caseItem);
      renderKg(caseItem);
      renderActions(caseItem);
      renderTrace(caseItem);
      renderRules();
    }

    el("kpi-case").textContent = `${data.summary.case_count} 个`;
    el("kpi-action").textContent = `${data.summary.candidate_action_count} 个`;
    el("kpi-rule").textContent = `${data.policy_signals.length} 类`;
    el("json-view").textContent = JSON.stringify(data, null, 2);
    renderAll();
  </script>
</body>
</html>
"""
    return template.replace("__DATA_JSON__", data_json)


def _build_html_legacy(result: dict[str, Any]) -> str:
    data_json = json.dumps(result, ensure_ascii=False, indent=2)
    cards_html = []
    for case in result["cases"]:
        selected = case["selected_action"]
        actions_html = []
        for action in sorted(case["candidate_actions"], key=lambda x: x["score_total"], reverse=True):
            blocked = " blocked" if action["blocked"] else ""
            breakdown = action["score_breakdown"]
            bars = "".join(
                f'<div class="metric"><span>{label}</span><b>{value}</b><i style="width:{max(0,min(value,100))}%"></i></div>'
                for label, value in [
                    ("经济", breakdown["economic"]),
                    ("电网", breakdown["grid_support"]),
                    ("低碳", breakdown["carbon_reduction"]),
                    ("舒适", breakdown["user_comfort"]),
                ]
            )
            hits = "".join(
                f'<li><strong>{hit["effect"]}</strong> {hit["detail"]}</li>'
                for hit in action["rule_hits"][:3]
            )
            actions_html.append(
                f"""
                <article class="action{blocked}">
                  <div class="action-head">
                    <h4>{action["action_name"]}</h4>
                    <span class="score">{'禁止' if action["blocked"] else action["score_total"]}</span>
                  </div>
                  <div class="bars">{bars}</div>
                  <p class="money">成本 {action["cost_reward"]["estimated_cost_CNY"]} 元 / 收益 {action["cost_reward"]["estimated_reward_CNY"]} 元 / 净值 {action["cost_reward"]["net_value_CNY"]} 元</p>
                  <ul>{hits}</ul>
                </article>
                """
            )
        state = case["vehicle_state"]
        cards_html.append(
            f"""
            <section class="case-card">
              <div class="case-top">
                <div>
                  <p class="eyebrow">{case["scene"]} · {case["station"]["station_type"]}</p>
                  <h2>{case["case_title"]}</h2>
                  <p>{case["station"]["grid_status"]}</p>
                </div>
                <div class="decision">
                  <span>推荐动作</span>
                  <strong>{selected["action_name"]}</strong>
                  <em>综合评分 {selected["score_total"]}</em>
                </div>
              </div>
              <div class="state-grid">
                <div><span>当前时刻</span><b>{state["time_of_day"]}</b></div>
                <div><span>SOC</span><b>{state["current_soc_percent"]}% → {state["target_soc_percent"]}%</b></div>
                <div><span>停留窗口</span><b>{state["planned_stay_h"]} h</b></div>
                <div><span>当前电价</span><b>{state["tariff_CNY_per_kWh"]} 元/kWh</b></div>
                <div><span>额定功率</span><b>{state["rated_power_kW"]} kW</b></div>
                <div><span>超时占位</span><b>{state["overstay_minutes"]} min</b></div>
              </div>
              <p class="reason">{case["decision_summary"]["why_selected"]}</p>
              <div class="actions">{''.join(actions_html)}</div>
            </section>
            """
        )

    rules_html = "".join(
        f'<li><b>{rule["title"]}</b><span>{rule["effect_type"]}</span><p>{rule["explanation"]}</p></li>'
        for rule in result["policy_signals"]
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Week07 M03 EV-VPP 规则驱动调度 Demo</title>
  <style>
    :root {{
      --ink: #102225;
      --muted: #637476;
      --paper: #f8f4ec;
      --card: rgba(255,255,255,.82);
      --line: rgba(16,34,37,.14);
      --green: #1f8a5b;
      --blue: #256f93;
      --amber: #bd6f1d;
      --red: #b24b3f;
      --shadow: 0 24px 70px rgba(21, 43, 48, .16);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Avenir Next", "Trebuchet MS", "Noto Sans SC", sans-serif;
      color: var(--ink);
      background:
        radial-gradient(circle at 12% 8%, rgba(255, 206, 126, .42), transparent 28rem),
        radial-gradient(circle at 88% 2%, rgba(66, 151, 137, .28), transparent 24rem),
        linear-gradient(135deg, #f8f4ec 0%, #eaf1ed 50%, #f6efe2 100%);
    }}
    header {{
      padding: 56px min(6vw, 72px) 24px;
    }}
    .hero {{
      display: grid;
      grid-template-columns: minmax(0, 1.3fr) minmax(280px, .7fr);
      gap: 28px;
      align-items: stretch;
    }}
    h1 {{
      margin: 0;
      max-width: 920px;
      font-size: clamp(34px, 5vw, 72px);
      line-height: .96;
      letter-spacing: -0.05em;
    }}
    .lead {{
      margin: 22px 0 0;
      max-width: 820px;
      color: var(--muted);
      font-size: 18px;
      line-height: 1.75;
    }}
    .hero-panel, .case-card, .rule-panel {{
      background: var(--card);
      border: 1px solid rgba(255,255,255,.7);
      border-radius: 30px;
      box-shadow: var(--shadow);
      backdrop-filter: blur(18px);
    }}
    .hero-panel {{
      padding: 24px;
      display: grid;
      gap: 16px;
    }}
    .kpi {{
      padding: 18px;
      border-radius: 22px;
      background: linear-gradient(135deg, rgba(31,138,91,.12), rgba(37,111,147,.10));
      border: 1px solid var(--line);
    }}
    .kpi span, .eyebrow, .decision span, .state-grid span {{
      display: block;
      color: var(--muted);
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: .12em;
    }}
    .kpi b {{
      display: block;
      margin-top: 6px;
      font-size: 28px;
    }}
    main {{
      padding: 10px min(6vw, 72px) 72px;
      display: grid;
      gap: 28px;
    }}
    .case-card {{
      padding: clamp(22px, 4vw, 36px);
    }}
    .case-top {{
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(240px, 330px);
      gap: 24px;
      align-items: start;
    }}
    h2 {{
      margin: 8px 0 10px;
      font-size: clamp(24px, 3vw, 38px);
      letter-spacing: -0.035em;
    }}
    .case-top p, .reason {{
      color: var(--muted);
      line-height: 1.7;
    }}
    .decision {{
      padding: 22px;
      border-radius: 24px;
      color: white;
      background: linear-gradient(135deg, #153d3d, #1f8a5b);
      box-shadow: 0 18px 42px rgba(31, 138, 91, .24);
    }}
    .decision span {{ color: rgba(255,255,255,.72); }}
    .decision strong {{
      display: block;
      margin: 12px 0 8px;
      font-size: 24px;
      line-height: 1.2;
    }}
    .decision em {{ font-style: normal; color: rgba(255,255,255,.78); }}
    .state-grid {{
      display: grid;
      grid-template-columns: repeat(6, minmax(120px, 1fr));
      gap: 12px;
      margin: 22px 0;
    }}
    .state-grid div {{
      padding: 14px;
      border: 1px solid var(--line);
      border-radius: 18px;
      background: rgba(255,255,255,.56);
    }}
    .state-grid b {{ display:block; margin-top: 7px; font-size: 16px; }}
    .actions {{
      display: grid;
      grid-template-columns: repeat(4, minmax(220px, 1fr));
      gap: 14px;
      margin-top: 20px;
    }}
    .action {{
      padding: 16px;
      border: 1px solid var(--line);
      border-radius: 22px;
      background: rgba(255,255,255,.58);
    }}
    .action.blocked {{
      opacity: .58;
      background: rgba(178, 75, 63, .08);
    }}
    .action-head {{
      display: flex;
      gap: 12px;
      justify-content: space-between;
      align-items: start;
    }}
    h4 {{ margin: 0; font-size: 17px; }}
    .score {{
      padding: 6px 10px;
      border-radius: 999px;
      color: white;
      background: var(--blue);
      font-size: 13px;
      font-weight: 700;
    }}
    .blocked .score {{ background: var(--red); }}
    .metric {{
      position: relative;
      display: grid;
      grid-template-columns: 42px 44px 1fr;
      align-items: center;
      gap: 8px;
      margin: 10px 0;
      font-size: 12px;
    }}
    .metric i {{
      display: block;
      height: 7px;
      border-radius: 999px;
      background: linear-gradient(90deg, var(--amber), var(--green));
    }}
    .money {{ color: var(--muted); font-size: 13px; }}
    ul {{ padding-left: 18px; color: var(--muted); line-height: 1.55; }}
    .rule-panel {{
      padding: 28px;
    }}
    .rule-list {{
      display: grid;
      grid-template-columns: repeat(3, minmax(220px, 1fr));
      gap: 14px;
      padding: 0;
      list-style: none;
    }}
    .rule-list li {{
      padding: 18px;
      border-radius: 20px;
      background: rgba(255,255,255,.58);
      border: 1px solid var(--line);
    }}
    .rule-list span {{
      display: inline-block;
      margin: 9px 0;
      padding: 4px 9px;
      border-radius: 999px;
      background: rgba(31,138,91,.12);
      color: var(--green);
      font-size: 12px;
      font-weight: 700;
    }}
    details {{
      margin-top: 18px;
      color: var(--muted);
    }}
    pre {{
      overflow: auto;
      max-height: 360px;
      padding: 18px;
      border-radius: 18px;
      background: #102225;
      color: #e9f6ef;
      font-size: 12px;
      line-height: 1.5;
    }}
    @media (max-width: 1180px) {{
      .hero, .case-top {{ grid-template-columns: 1fr; }}
      .state-grid, .actions, .rule-list {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    }}
    @media (max-width: 720px) {{
      header {{ padding-top: 34px; }}
      .state-grid, .actions, .rule-list {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <header>
    <div class="hero">
      <div>
        <p class="eyebrow">Week07 M03 · EV-VPP Rule-Driven Dispatch</p>
        <h1>规则进入调度：从政策卡片到协同决策动作</h1>
        <p class="lead">本页面使用 dataset_build 中的模拟 EV 充电事件构造四类调度场景，并将政策规则投影为硬约束、成本项、收益项和低碳奖励项，展示规则如何影响候选调度动作选择。</p>
      </div>
      <aside class="hero-panel">
        <div class="kpi"><span>调度案例</span><b>{len(result["cases"])} 个</b></div>
        <div class="kpi"><span>候选动作</span><b>{sum(len(c["candidate_actions"]) for c in result["cases"])} 个</b></div>
        <div class="kpi"><span>接入规则信号</span><b>{len(result["policy_signals"])} 类</b></div>
      </aside>
    </div>
  </header>
  <main>
    {''.join(cards_html)}
    <section class="rule-panel">
      <p class="eyebrow">Policy Signals</p>
      <h2>本 demo 使用的规则信号</h2>
      <ul class="rule-list">{rules_html}</ul>
      <details>
        <summary>查看完整 JSON 结果</summary>
        <pre>{data_json}</pre>
      </details>
    </section>
  </main>
</body>
</html>
"""


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    policy_signals = _build_policy_signals()
    cases = [_evaluate_case(_row_to_case(scene, row)) for scene, row in _scenario_seed_rows()]
    scenario = {
        "demo_id": "W07M03_RULE_DRIVEN_DISPATCH_DEMO",
        "input_sources": [
            "dataset_build/data/simulation/EV_Dataset_Office.csv",
            "dataset_build/data/simulation/EV_Dataset_Commercial.csv",
            "dataset_build/data/simulation/EV_Dataset_Residential.csv",
            "dataset_build/data/simulation/EV_Dataset_Highway.csv",
            "weekly_artifacts/week_07_2026-06-13_to_2026-06-19/m02_supplement_projection_rewrite/policy_projection_bundle_w07m02_supplement.json",
        ],
        "policy_signals": [asdict(item) for item in policy_signals],
        "cases": [
            {
                "case_id": case["case_id"],
                "scene": case["scene"],
                "case_title": case["case_title"],
                "station": case["station"],
                "vehicle_state": case["vehicle_state"],
            }
            for case in cases
        ],
    }
    result = {
        "demo_id": scenario["demo_id"],
        "scoring_weights": {
            "economic": 0.32,
            "grid_support": 0.26,
            "carbon_reduction": 0.22,
            "user_comfort": 0.14,
            "policy_bonus": 0.06,
        },
        "policy_signals": scenario["policy_signals"],
        "cases": cases,
        "summary": {
            "case_count": len(cases),
            "candidate_action_count": sum(len(case["candidate_actions"]) for case in cases),
            "selected_actions": [
                {
                    "case_id": case["case_id"],
                    "scene": case["scene"],
                    "selected_action": case["selected_action"]["action_name"],
                    "score_total": case["selected_action"]["score_total"],
                }
                for case in cases
            ],
        },
    }

    (OUT_DIR / "dispatch_scenario.json").write_text(
        json.dumps(scenario, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT_DIR / "dispatch_decision_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT_DIR / "rule_driven_dispatch_demo.html").write_text(
        _build_html(result), encoding="utf-8"
    )
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
