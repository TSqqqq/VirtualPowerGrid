"""Week07 incremental EV-VPP KG extension for supplemental policy rules.

This module extends the Week06 demo runtime without modifying it.  It adds the
extra high-level abstractions surfaced by the Week07 supplemental rules:
green certificates, carbon inclusion, owner preferences, and dispatch policy
profiles.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable


ROOT = Path(__file__).resolve().parents[4]
WEEK06_EXT = ROOT / "weekly_artifacts/week_06_2026-06-06_to_2026-06-12/m04_kg_high_level_abstraction_code/src"
if str(WEEK06_EXT) not in sys.path:
    sys.path.insert(0, str(WEEK06_EXT))

from ev_vpp_extension import (  # noqa: E402
    CarbonAsset,
    CarbonMarketTransaction,
    DemandResponseEvent,
    EVVPPBaseEntity,
    EVVPPBaseEvent,
    EVVPPGraph,
    GreenPowerAsset,
    MarketParticipant,
    PolicyAwareCharger,
    PolicyReference,
    SettlementResult,
    V2GDischargeEvent,
    Vehicle,
    VirtualPowerPlant,
    build_runtime_from_bundle,
    load_projection_bundle,
    register_projection_bundle,
    runtime_counts,
)
from src.policy_model import PolicyRuntime  # noqa: E402


class GreenCertificateAsset(EVVPPBaseEntity):
    def __init__(self, e_id: str, **kwargs: Any):
        defaults = {
            "green_certificate_quantity": 0.0,
            "green_certificate_price": 0.0,
            "green_certificate_status": "available",
            "settlement_applicable": False,
            "reward_signal_available": False,
        }
        defaults.update(kwargs)
        super().__init__(e_id=e_id, e_type="GREEN_CERTIFICATE_ASSET", **defaults)


class CarbonInclusionAsset(EVVPPBaseEntity):
    def __init__(self, e_id: str, **kwargs: Any):
        defaults = {
            "carbon_inclusion_credit": 0.0,
            "carbon_points": 0.0,
            "credit_status": "available",
            "reward_signal_available": False,
            "settlement_context_available": False,
        }
        defaults.update(kwargs)
        super().__init__(e_id=e_id, e_type="CARBON_INCLUSION_ASSET", **defaults)


class OwnerPreference(EVVPPBaseEntity):
    def __init__(self, e_id: str, **kwargs: Any):
        defaults = {
            "owner_id": "",
            "owner_authorization_status": "unknown",
            "v2g_service_agreement_valid": False,
            "minimum_departure_soc": 0.0,
            "expected_departure_time": None,
            "comfort_penalty_weight": 0.0,
            "eligibility_applicable": False,
            "constraint_applicable": False,
        }
        defaults.update(kwargs)
        super().__init__(e_id=e_id, e_type="OWNER_PREFERENCE", **defaults)


class DispatchPolicyProfile(EVVPPBaseEntity):
    def __init__(self, e_id: str, **kwargs: Any):
        defaults = {
            "policy_profile_name": "",
            "carbon_weight": 0.0,
            "green_power_weight": 0.0,
            "v2g_reward_weight": 0.0,
            "reserve_capacity_ratio": 0.0,
            "cost_reward_breakdown_required": True,
            "reward_signal_available": False,
            "constraint_applicable": False,
            "state_update_context_available": False,
        }
        defaults.update(kwargs)
        super().__init__(e_id=e_id, e_type="DISPATCH_POLICY_PROFILE", **defaults)


class ParkingPolicyContext(EVVPPBaseEntity):
    def __init__(self, e_id: str, **kwargs: Any):
        defaults = {
            "parking_overstay_minutes": 0.0,
            "overstay_fee_rate_CNY_per_min": 0.0,
            "overstay_fee_cap_CNY": 0.0,
            "cost_signal_available": False,
            "constraint_applicable": False,
        }
        defaults.update(kwargs)
        super().__init__(e_id=e_id, e_type="PARKING", **defaults)


class GreenCertificateSettlementEvent(EVVPPBaseEvent):
    def __init__(self, e_id: str, **kwargs: Any):
        defaults = {
            "contract_energy_MWh": 0.0,
            "grid_feed_energy_MWh": 0.0,
            "user_consumed_energy_MWh": 0.0,
            "green_certificate_price": 0.0,
            "settlement_context_available": False,
        }
        defaults.update(kwargs)
        super().__init__(e_id=e_id, e_type="GREEN_CERTIFICATE_SETTLEMENT_EVENT", **defaults)


class CarbonInclusionTransaction(EVVPPBaseEvent):
    def __init__(self, e_id: str, **kwargs: Any):
        defaults = {
            "carbon_inclusion_credit": 0.0,
            "carbon_points": 0.0,
            "settlement_context_available": False,
            "reward_signal_available": False,
        }
        defaults.update(kwargs)
        super().__init__(e_id=e_id, e_type="CARBON_INCLUSION_TRANSACTION", **defaults)


def _extract_first_number(signals: list[str]) -> float:
    for signal in signals:
        cleaned = ""
        for char in signal:
            if char.isdigit() or char == ".":
                cleaned += char
        if cleaned:
            try:
                return float(cleaned)
            except ValueError:
                continue
    return 0.0


def make_week07_policy_callback(callback_name: str) -> Callable[..., dict[str, Any]]:
    """Create callbacks with small but visible scheduling/settlement effects."""

    def _callback(target_entity, outcome_binding, evaluation_result=None, **_kwargs):
        params = outcome_binding.parameters
        numeric_signals = params.get("numeric_signals", [])
        first_value = _extract_first_number(numeric_signals)
        result = {
            "callback_name": callback_name,
            "source_rule_id": params.get("source_rule_id"),
            "dispatch_interface": params.get("dispatch_interface"),
            "numeric_signals": numeric_signals,
            "status": "executed",
        }

        if callback_name == "calculate_green_certificate_settlement":
            quantity = getattr(target_entity, "green_certificate_quantity", 1.0) or 1.0
            price = getattr(target_entity, "green_certificate_price", 0.0) or first_value
            result["settlement_amount_CNY"] = round(quantity * price, 4)
            setattr(target_entity, "settlement_amount_CNY", result["settlement_amount_CNY"])
        elif callback_name == "calculate_carbon_allowance_balance":
            allowance = getattr(target_entity, "carbon_allowance_tCO2e", 0.0) or 0.0
            emission = getattr(target_entity, "verified_emission_tCO2e", 0.0) or 0.0
            gap = round(emission - allowance, 4)
            result["allowance_compliance_gap"] = gap
            setattr(target_entity, "allowance_compliance_gap", gap)
        elif callback_name == "calculate_carbon_inclusion_reward":
            credit = getattr(target_entity, "carbon_inclusion_credit", 0.0) or first_value
            result["carbon_reward_score"] = round(credit * 0.1, 4)
            setattr(target_entity, "carbon_reward_score", result["carbon_reward_score"])
        elif callback_name == "calculate_response_validity_and_settlement":
            target = getattr(target_entity, "target_response_kW", 0.0) or 0.0
            actual = getattr(target_entity, "actual_response_kW", 0.0) or 0.0
            ratio = actual / target if target else 0.0
            result["response_ratio"] = round(ratio, 4)
            result["valid_response"] = 0.7 <= ratio <= 1.3
            setattr(target_entity, "valid_response", result["valid_response"])
        elif callback_name == "calculate_parking_overstay_fee":
            minutes = getattr(target_entity, "parking_overstay_minutes", 0.0) or first_value
            rate = getattr(target_entity, "overstay_fee_rate_CNY_per_min", 0.0) or 2.0
            cap = getattr(target_entity, "overstay_fee_cap_CNY", 0.0) or 200.0
            fee = min(minutes * rate, cap)
            result["parking_overstay_fee_CNY"] = round(fee, 4)
            setattr(target_entity, "parking_overstay_fee_CNY", result["parking_overstay_fee_CNY"])
        elif callback_name == "calculate_v2g_net_reward":
            discharge = getattr(target_entity, "discharge_energy_kWh", 0.0) or 10.0
            peak_price = getattr(target_entity, "peak_discharge_price_CNY_per_kWh", 1.2)
            valley_cost = getattr(target_entity, "valley_charge_cost_CNY_per_kWh", 0.3)
            result["v2g_net_reward_CNY"] = round(discharge * (peak_price - valley_cost), 4)
            setattr(target_entity, "v2g_net_reward_CNY", result["v2g_net_reward_CNY"])
        elif callback_name == "check_v2g_dispatch_eligibility":
            current_soc = getattr(target_entity, "current_soc", 0.0) or 0.0
            min_soc = getattr(target_entity, "minimum_departure_soc", 0.0) or 0.0
            authorized = getattr(target_entity, "owner_authorization_status", "") == "authorized"
            result["eligible"] = current_soc >= min_soc and authorized
            setattr(target_entity, "v2g_dispatch_eligible", result["eligible"])
        elif callback_name == "update_reserve_capacity_requirement":
            current = getattr(target_entity, "reserve_capacity_ratio", 0.0) or 0.0
            setattr(target_entity, "reserve_capacity_ratio", max(current, 0.1))
            result["reserve_capacity_ratio"] = getattr(target_entity, "reserve_capacity_ratio")
        elif callback_name == "explain_dispatch_cost_reward_breakdown":
            result["breakdown_required"] = True
            setattr(target_entity, "cost_reward_breakdown_required", True)
        else:
            current_score = getattr(target_entity, "dispatch_priority_score", 0.0) or 0.0
            if params.get("dispatch_interface") == "reward_terms":
                setattr(target_entity, "dispatch_priority_score", current_score + 1.0)

        setattr(target_entity, f"{callback_name}_result", result)
        setattr(target_entity, "last_policy_callback", callback_name)
        return result

    return _callback


def register_week07_callbacks_from_runtime(runtime: PolicyRuntime) -> None:
    callback_names = {
        outcome.callback_name
        for outcome in runtime.outcome_bindings.values()
        if getattr(outcome, "callback_name", None)
    }
    for callback_name in sorted(callback_names):
        runtime.register_callback(callback_name, make_week07_policy_callback(callback_name))


def build_week07_runtime_from_bundle(bundle_path: str | Path) -> PolicyRuntime:
    runtime = PolicyRuntime()
    register_projection_bundle(runtime, load_projection_bundle(bundle_path))
    register_week07_callbacks_from_runtime(runtime)
    return runtime


__all__ = [
    "CarbonAsset",
    "CarbonMarketTransaction",
    "CarbonInclusionAsset",
    "CarbonInclusionTransaction",
    "DemandResponseEvent",
    "DispatchPolicyProfile",
    "EVVPPGraph",
    "GreenCertificateAsset",
    "GreenCertificateSettlementEvent",
    "GreenPowerAsset",
    "MarketParticipant",
    "OwnerPreference",
    "ParkingPolicyContext",
    "PolicyAwareCharger",
    "PolicyReference",
    "SettlementResult",
    "V2GDischargeEvent",
    "Vehicle",
    "VirtualPowerPlant",
    "build_runtime_from_bundle",
    "build_week07_runtime_from_bundle",
    "runtime_counts",
]
