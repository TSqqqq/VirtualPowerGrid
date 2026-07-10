#!/usr/bin/env python3
"""Run Week07 M02 incremental projection import demo."""

from __future__ import annotations

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
EXT_DIR = ROOT / "weekly_artifacts/week_07_2026-06-13_to_2026-06-19/m02_supplement_projection_rewrite/src"
if str(EXT_DIR) not in sys.path:
    sys.path.insert(0, str(EXT_DIR))

from ev_vpp_week07_extension import (  # noqa: E402
    CarbonAsset,
    CarbonInclusionAsset,
    CarbonInclusionTransaction,
    CarbonMarketTransaction,
    DemandResponseEvent,
    DispatchPolicyProfile,
    EVVPPGraph,
    GreenCertificateSettlementEvent,
    OwnerPreference,
    ParkingPolicyContext,
    PolicyAwareCharger,
    SettlementResult,
    V2GDischargeEvent,
    build_week07_runtime_from_bundle,
    runtime_counts,
)


BUNDLE_PATH = ROOT / (
    "weekly_artifacts/week_07_2026-06-13_to_2026-06-19/"
    "m02_supplement_projection_rewrite/policy_projection_bundle_w07m02_supplement.json"
)
OUT_PATH = ROOT / (
    "weekly_artifacts/week_07_2026-06-13_to_2026-06-19/"
    "m02_supplement_projection_rewrite/week07_m02_supplement_import_demo_result.json"
)


def apply_first_matching_fact(runtime, target_entity, fact_prefix: str) -> dict:
    for fact_id, fact in runtime.policy_facts.items():
        if fact_id.startswith(fact_prefix) and fact.target_type == target_entity.type:
            return runtime.apply_policy_fact(fact_id, target_entity)
    return {"applied": False, "message": f"no_fact_with_prefix:{fact_prefix}", "target_type": target_entity.type}


def evaluate_rule(runtime, rule_id: str, target_entity) -> dict:
    result = runtime.evaluate_rule(rule_id, target_entity)
    if hasattr(result, "to_dict"):
        return result.to_dict()
    return result


def main() -> None:
    runtime = build_week07_runtime_from_bundle(BUNDLE_PATH)
    graph = EVVPPGraph()

    green_settlement = graph.add_event(SettlementResult(
        "w07_settlement_green",
        settlement_context_available=True,
        green_certificate_quantity=12.0,
        green_certificate_price=35.0,
        scope="national",
        source_doc_id="W07SRC002",
    ))
    carbon_settlement = graph.add_event(SettlementResult(
        "w07_settlement_carbon",
        settlement_context_available=True,
        carbon_allowance_tCO2e=80.0,
        verified_emission_tCO2e=95.0,
        scope="national",
        source_doc_id="W07SRC003",
    ))
    green_event = graph.add_event(GreenCertificateSettlementEvent(
        "w07_evt_green_reward",
        green_certificate_quantity=12.0,
        green_certificate_price=35.0,
        settlement_context_available=True,
        reward_signal_available=True,
        scope="experience",
        source_doc_id="W07SRC015",
    ))
    carbon_asset = graph.add_entity(CarbonAsset(
        "w07_asset_carbon",
        carbon_allowance_tCO2e=80.0,
        verified_emission_tCO2e=95.0,
        settlement_context_available=True,
    ))
    demand_response = graph.add_event(DemandResponseEvent(
        "w07_evt_demand_response",
        baseline_power_kW=120.0,
        measured_load_kW=82.0,
        target_response_kW=40.0,
        actual_response_kW=38.0,
        constraint_applicable=True,
        settlement_context_available=True,
        scope="shanghai",
        source_doc_id="W07SRC010",
    ))
    response_event = graph.add_event(V2GDischargeEvent(
        "w07_evt_v2g",
        discharge_energy_kWh=18.0,
        peak_discharge_price_CNY_per_kWh=1.2,
        valley_charge_cost_CNY_per_kWh=0.3,
        reward_signal_available=True,
        constraint_applicable=True,
    ))
    parking = graph.add_entity(ParkingPolicyContext(
        "w07_parking_overstay",
        parking_overstay_minutes=26.0,
        overstay_fee_rate_CNY_per_min=2.0,
        overstay_fee_cap_CNY=200.0,
        cost_signal_available=True,
        constraint_applicable=True,
        scope="operator",
        source_doc_id="W07SRC012",
    ))
    charger = graph.add_entity(PolicyAwareCharger(
        "w07_charger_overstay",
        parking_overstay_minutes=26.0,
        overstay_fee_rate_CNY_per_min=2.0,
        overstay_fee_cap_CNY=200.0,
        cost_signal_available=True,
        constraint_applicable=True,
        scope="operator",
        source_doc_id="W07SRC014",
    ))
    owner_pref = graph.add_entity(OwnerPreference(
        "w07_owner_pref",
        current_soc=0.72,
        minimum_departure_soc=0.55,
        owner_authorization_status="authorized",
        eligibility_applicable=True,
        constraint_applicable=True,
    ))
    carbon_inclusion = graph.add_entity(CarbonInclusionAsset(
        "w07_carbon_inclusion_asset",
        carbon_inclusion_credit=32.0,
        reward_signal_available=True,
        settlement_context_available=True,
    ))
    carbon_market = graph.add_event(CarbonMarketTransaction(
        "w07_evt_carbon_market",
        carbon_inclusion_credit=32.0,
        eligibility_applicable=True,
        settlement_context_available=True,
        scope="shanghai",
        source_doc_id="W07SRC007",
    ))
    dispatch_profile = graph.add_entity(DispatchPolicyProfile(
        "w07_dispatch_profile",
        reward_signal_available=True,
        constraint_applicable=True,
        state_update_context_available=True,
    ))

    fact_targets = [
        ("W07M02_FACT_0002", green_settlement),
        ("W07M02_FACT_0017", carbon_settlement),
        ("W07M02_FACT_0050", demand_response),
        ("W07M02_FACT_0065", parking),
        ("W07M02_FACT_0075", charger),
        ("W07M02_FACT_0084", green_event),
        ("W07M02_FACT_0035", carbon_market),
    ]
    fact_apply_results = [
        apply_first_matching_fact(runtime, target, prefix)
        for prefix, target in fact_targets
    ]

    rule_targets = [
        ("W07M02_RULE_0002", green_settlement),
        ("W07M02_RULE_0017", carbon_settlement),
        ("W07M02_RULE_0050", demand_response),
        ("W07M02_RULE_0065", parking),
        ("W07M02_RULE_0075", charger),
        ("W07M02_RULE_0084", green_event),
    ]
    rule_evaluation_results = [
        evaluate_rule(runtime, rule_id, target)
        for rule_id, target in rule_targets
        if rule_id in runtime.policy_rules
    ]

    result = {
        "demo_id": "W07M02_SUPPLEMENT_IMPORT_DEMO_001",
        "bundle_path": str(BUNDLE_PATH.relative_to(ROOT)),
        "runtime_counts": runtime_counts(runtime),
        "graph_counts": {
            "entities": len(graph.entities),
            "events": len(graph.events),
            "relations": len(graph.relations),
        },
        "fact_apply_results": fact_apply_results,
        "rule_evaluation_results": rule_evaluation_results,
        "selected_state_after_import": {
            "green_settlement": green_settlement.to_dict(),
            "carbon_settlement": carbon_settlement.to_dict(),
            "green_event": green_event.to_dict(),
            "carbon_asset": carbon_asset.to_dict(),
            "carbon_market": carbon_market.to_dict(),
            "demand_response": demand_response.to_dict(),
            "v2g_event": response_event.to_dict(),
            "parking": parking.to_dict(),
            "charger": charger.to_dict(),
            "owner_pref": owner_pref.to_dict(),
            "carbon_inclusion": carbon_inclusion.to_dict(),
            "dispatch_profile": dispatch_profile.to_dict(),
        },
    }
    OUT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
