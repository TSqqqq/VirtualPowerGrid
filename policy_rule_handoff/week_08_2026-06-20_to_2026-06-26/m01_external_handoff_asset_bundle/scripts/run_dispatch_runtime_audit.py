#!/usr/bin/env python3
"""Audit the Week07 M03 dispatch demo as a runtime-shaped contract.

This script does not try to build another scheduling model.  It checks whether
the M03 output is already organized in a way that can be moved into a dynamic
KG runtime: Shape checks are explicit, OutcomeBinding writes are explicit, and
the selected action is consistent with feasible candidate scores.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
INPUT_PATH = (
    ROOT
    / "weekly_artifacts/week_07_2026-06-13_to_2026-06-19/m03_rule_driven_dispatch_demo/dispatch_decision_result.json"
)
OUT_DIR = ROOT / "weekly_artifacts/week_07_2026-06-13_to_2026-06-19/m04_dispatch_runtime_audit"


SHAPE_CONTRACTS: dict[str, dict[str, Any]] = {
    "SHAPE_SOC_DEPARTURE_SAFE": {
        "target_types": ["Vehicle", "V2GDischargeEvent"],
        "required_fields": [
            "current_soc_percent",
            "minimum_departure_soc_percent",
            "projected_soc_after_discharge_percent",
        ],
        "role": "hard_constraint",
    },
    "SHAPE_STAY_WINDOW_AND_TARIFF": {
        "target_types": ["ChargingEvent", "DispatchPolicyProfile"],
        "required_fields": ["planned_stay_h", "tariff_CNY_per_kWh", "delay_hours"],
        "role": "reward_or_block",
    },
    "SHAPE_V2G_SOC_AND_AUTH": {
        "target_types": ["V2GDischargeEvent", "Vehicle"],
        "required_fields": ["owner_authorization_status", "discharge_kWh", "current_soc_percent"],
        "role": "eligibility_check",
    },
    "SHAPE_DEMAND_RESPONSE_VALID_RATIO": {
        "target_types": ["DemandResponseEvent"],
        "required_fields": ["target_response_kW", "actual_response_kW", "response_ratio"],
        "role": "settlement_check",
    },
    "SHAPE_PARKING_OVERSTAY": {
        "target_types": ["ParkingEvent"],
        "required_fields": ["overstay_minutes", "overstay_fee_rate_CNY_per_min"],
        "role": "cost_term",
    },
    "SHAPE_GREEN_ENERGY_ACCOUNTING": {
        "target_types": ["GreenCertificateAsset", "ChargingEvent", "DispatchPolicyProfile"],
        "required_fields": ["energy_kWh", "green_cert_bonus_per_kWh"],
        "role": "carbon_reward",
    },
}


OUTCOME_CONTRACTS: dict[str, dict[str, Any]] = {
    "OUTCOME_BLOCK_ACTION": {
        "write_prefix": "DispatchActionContext.blocked",
        "role": "constraint_result",
    },
    "OUTCOME_WRITE_COST_TERM": {
        "write_prefix": "DispatchActionContext.cost_terms",
        "role": "cost_term",
    },
    "OUTCOME_WRITE_REWARD_TERM": {
        "write_prefix": "DispatchActionContext.reward_terms",
        "role": "reward_term",
    },
    "OUTCOME_ADD_CARBON_REWARD": {
        "write_prefix": "DispatchActionContext.carbon_reward",
        "role": "carbon_reward",
    },
    "OUTCOME_MARK_SETTLEMENT_ELIGIBLE": {
        "write_prefix": "DemandResponseEvent.settlement_eligible",
        "role": "settlement_state",
    },
    "OUTCOME_WRITE_MULTI_OBJECTIVE_SCORE": {
        "write_prefix": "DispatchActionContext.score_total",
        "role": "scheduler_score",
    },
}


RL_INTERFACE_SEED = {
    "state_terms": [
        "Vehicle.current_soc_percent",
        "Vehicle.minimum_departure_soc_percent",
        "Charger.rated_power_kW",
        "Charger.tariff_CNY_per_kWh",
        "ChargingEvent.planned_stay_h",
        "ChargingEvent.energy_gap_kWh",
        "ParkingEvent.overstay_minutes",
        "Station.carbon_intensity",
        "DemandResponseEvent.response_ratio",
        "DispatchPolicyProfile.target_weights",
    ],
    "action_terms": [
        "charge_now",
        "delay_to_valley",
        "v2g_peak_discharge",
        "release_overstay_parking",
        "safety_fast_charge",
    ],
    "constraint_terms": [
        "DispatchActionContext.blocked",
        "ShapeCheck.passed",
        "Vehicle.minimum_departure_soc_percent",
        "DemandResponseEvent.settlement_eligible",
    ],
    "reward_terms": [
        "DispatchActionContext.cost_terms",
        "DispatchActionContext.reward_terms",
        "DispatchActionContext.carbon_reward",
        "DispatchActionContext.score_total",
    ],
    "transition_terms": [
        "projected_state_update.load_shifted_to_valley_kWh",
        "projected_state_update.v2g_response_kWh",
        "projected_state_update.parking_minutes_released",
        "projected_state_update.projected_soc_after_discharge_percent",
    ],
}


def _read_input() -> dict[str, Any]:
    return json.loads(INPUT_PATH.read_text(encoding="utf-8"))


def _target_has_overlap(shape_target: str, action_targets: list[str]) -> bool:
    tokens = [token.strip() for token in shape_target.replace("/", ",").split(",")]
    # Vehicle is a global state object in every dispatch action.  A Shape may
    # check vehicle safety even when the immediate action target is ChargingEvent
    # or ParkingEvent.
    if "Vehicle" in tokens:
        return True
    return any(token in action_targets for token in tokens)


def _audit_shape(check: dict[str, Any], action: dict[str, Any]) -> dict[str, Any]:
    shape_id = check["shape_id"]
    contract = SHAPE_CONTRACTS.get(shape_id)
    action_targets = action["action_context"]["target_event_types"]
    result = {
        "shape_id": shape_id,
        "source_rule_id": check["source_rule_id"],
        "known_shape": contract is not None,
        "target_overlap": _target_has_overlap(check["target_type"], action_targets),
        "passed": check["passed"],
        "effect": check["effect"],
        "issues": [],
    }
    if contract is None:
        result["issues"].append("unknown_shape")
        return result

    missing_fields = [
        field for field in contract["required_fields"] if field not in check["fields_checked"]
    ]
    if missing_fields:
        result["issues"].append(f"missing_declared_fields:{','.join(missing_fields)}")
    if check["effect"] == "block" and check["passed"]:
        result["issues"].append("block_effect_should_not_pass")
    if check["effect"] != "block" and not check["passed"]:
        result["issues"].append("non_block_effect_failed")
    if not result["target_overlap"] and shape_id != "SHAPE_GREEN_ENERGY_ACCOUNTING":
        result["issues"].append("shape_target_not_in_action_context")
    return result


def _audit_outcome(write: dict[str, Any]) -> dict[str, Any]:
    binding = write["outcome_binding"]
    contract = OUTCOME_CONTRACTS.get(binding)
    result = {
        "outcome_binding": binding,
        "write_to": write["write_to"],
        "known_binding": contract is not None,
        "issues": [],
    }
    if contract is None:
        result["issues"].append("unknown_outcome_binding")
        return result
    if not write["write_to"].startswith(contract["write_prefix"]):
        result["issues"].append("write_target_prefix_mismatch")
    if write.get("value") is None:
        result["issues"].append("empty_write_value")
    return result


def _audit_action(action: dict[str, Any]) -> dict[str, Any]:
    shape_results = [_audit_shape(check, action) for check in action["shape_checks"]]
    outcome_results = [_audit_outcome(write) for write in action["outcome_writes"]]
    outcome_ids = {item["outcome_binding"] for item in action["outcome_writes"]}
    issues: list[str] = []

    if action["blocked"] and "OUTCOME_BLOCK_ACTION" not in outcome_ids:
        issues.append("blocked_action_without_block_outcome")
    if not action["blocked"] and "OUTCOME_BLOCK_ACTION" in outcome_ids:
        issues.append("non_blocked_action_has_block_outcome")
    if "OUTCOME_WRITE_MULTI_OBJECTIVE_SCORE" not in outcome_ids:
        issues.append("missing_score_outcome")
    if action["score_total"] == -999.0 and not action["blocked"]:
        issues.append("negative_sentinel_without_block")
    if action["score_total"] != -999.0 and action["blocked"]:
        issues.append("blocked_action_without_negative_sentinel")

    return {
        "action_id": action["action_id"],
        "action_name": action["action_name"],
        "blocked": action["blocked"],
        "score_total": action["score_total"],
        "shape_audit": shape_results,
        "outcome_audit": outcome_results,
        "issues": issues
        + [
            f"shape:{item['shape_id']}:{issue}"
            for item in shape_results
            for issue in item["issues"]
        ]
        + [
            f"outcome:{item['outcome_binding']}:{issue}"
            for item in outcome_results
            for issue in item["issues"]
        ],
    }


def _audit_case(case: dict[str, Any]) -> dict[str, Any]:
    action_results = [_audit_action(action) for action in case["candidate_actions"]]
    feasible = [item for item in case["candidate_actions"] if not item["blocked"]]
    best_feasible = max(feasible, key=lambda item: item["score_total"]) if feasible else None
    selected = case["selected_action"]
    selected_is_best = bool(best_feasible and selected["action_id"] == best_feasible["action_id"])
    issues = []
    if selected["blocked"]:
        issues.append("selected_action_is_blocked")
    if not selected_is_best:
        issues.append("selected_action_not_best_feasible")
    return {
        "case_id": case["case_id"],
        "scene": case["scene"],
        "node_count": len(case["kg_runtime_view"]["nodes"]),
        "edge_count": len(case["kg_runtime_view"]["edges"]),
        "candidate_action_count": len(case["candidate_actions"]),
        "selected_action_id": selected["action_id"],
        "selected_is_best_feasible": selected_is_best,
        "case_issues": issues,
        "action_audit": action_results,
    }


def _summarize(audit_cases: list[dict[str, Any]]) -> dict[str, Any]:
    actions = [action for case in audit_cases for action in case["action_audit"]]
    shape_audits = [shape for action in actions for shape in action["shape_audit"]]
    outcome_audits = [outcome for action in actions for outcome in action["outcome_audit"]]
    issue_count = sum(len(action["issues"]) for action in actions) + sum(
        len(case["case_issues"]) for case in audit_cases
    )
    return {
        "case_count": len(audit_cases),
        "candidate_action_count": len(actions),
        "selected_action_consistency": sum(
            1 for case in audit_cases if case["selected_is_best_feasible"]
        ),
        "shape_check_count": len(shape_audits),
        "shape_pass_count": sum(1 for item in shape_audits if item["passed"]),
        "shape_block_count": sum(1 for item in shape_audits if not item["passed"]),
        "outcome_write_count": len(outcome_audits),
        "known_shape_count": sum(1 for item in shape_audits if item["known_shape"]),
        "known_outcome_count": sum(1 for item in outcome_audits if item["known_binding"]),
        "audit_issue_count": issue_count,
    }


def _build_contract_package() -> dict[str, Any]:
    return {
        "contract_id": "W07M04_DISPATCH_RUNTIME_CONTRACT",
        "purpose": "Describe the minimal runtime contract needed to move the M03 static dispatch slice into dynamic KG execution.",
        "shape_contracts": SHAPE_CONTRACTS,
        "outcome_contracts": OUTCOME_CONTRACTS,
        "rl_interface_seed": RL_INTERFACE_SEED,
        "runtime_order": [
            "load_graph_state",
            "build_dispatch_action_context",
            "select_applicable_shapes_by_target_type",
            "run_shape_checks",
            "apply_outcome_bindings",
            "aggregate_scheduler_score",
            "write_selected_action_and_projected_state_update",
        ],
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    data = _read_input()
    audit_cases = [_audit_case(case) for case in data["cases"]]
    result = {
        "audit_id": "W07M04_DISPATCH_RUNTIME_AUDIT",
        "input_file": str(INPUT_PATH.relative_to(ROOT)),
        "runtime_contract_file": "dispatch_runtime_contract_w07m04.json",
        "summary": _summarize(audit_cases),
        "cases": audit_cases,
    }
    contract = _build_contract_package()

    (OUT_DIR / "dispatch_runtime_audit_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT_DIR / "dispatch_runtime_contract_w07m04.json").write_text(
        json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
