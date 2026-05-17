from __future__ import annotations

from typing import Any

ACTION_CONFIRMATION_RULES = {
    "approach_target": {"requires_confirmation": True, "frontend_mode": "confirm_target", "expected_statuses": ["confirmed", "timeout"]},
    "inspect_candidate": {"requires_confirmation": True, "frontend_mode": "confirm_step", "expected_statuses": ["executed", "timeout"]},
    "seek_human_help": {"requires_confirmation": True, "frontend_mode": "confirm_step", "expected_statuses": ["executed", "timeout"]},
    "stop_and_observe": {"requires_confirmation": False, "frontend_mode": "announce_only", "expected_statuses": ["spoken", "executed"]},
    "turn_left": {
        "requires_confirmation": False,
        "frontend_mode": "device_turn",
        "expected_statuses": ["executed", "spoken", "timeout"],
        "sensor_mode": "heading_delta",
        "direction": "left",
        "target_delta_deg": 30,
        "tolerance_deg": 12,
        "timeout_ms": 7000,
    },
    "turn_right": {
        "requires_confirmation": False,
        "frontend_mode": "device_turn",
        "expected_statuses": ["executed", "spoken", "timeout"],
        "sensor_mode": "heading_delta",
        "direction": "right",
        "target_delta_deg": 30,
        "tolerance_deg": 12,
        "timeout_ms": 7000,
    },
    "raise_camera": {
        "requires_confirmation": False,
        "frontend_mode": "device_pitch",
        "expected_statuses": ["executed", "spoken", "timeout"],
        "sensor_mode": "pitch_delta",
        "direction": "up",
        "target_delta_deg": 12,
        "tolerance_deg": 8,
        "timeout_ms": 6000,
    },
    "approach_forward": {
        "requires_confirmation": False,
        "frontend_mode": "device_steps",
        "expected_statuses": ["executed", "spoken", "timeout"],
        "sensor_mode": "step_delta",
        "target_steps": 3,
        "min_step_delta": 2,
        "timeout_ms": 9000,
    },
    "search_fallback_hint": {"requires_confirmation": False, "frontend_mode": "announce_only", "expected_statuses": ["spoken", "executed"]},
    "stop_navigation": {"requires_confirmation": False, "frontend_mode": "announce_only", "expected_statuses": ["spoken", "executed", "confirmed"]},
}
ALLOWED_EXECUTION_STATUS = {"spoken", "executed", "confirmed", "failed", "timeout"}


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def ensure_gateway_state(runtime: dict[str, Any]) -> dict[str, Any]:
    gateway = runtime.get("execution_gateway")
    defaults = {
        "sequence": 0,
        "pending_action_id": "",
        "last_plan": {},
        "last_receipt": {},
    }
    if not isinstance(gateway, dict):
        runtime["execution_gateway"] = defaults
        return runtime["execution_gateway"]
    for key, value in defaults.items():
        gateway.setdefault(key, value)
    return gateway


def _command_policy(command: str) -> dict[str, Any]:
    policy = ACTION_CONFIRMATION_RULES.get(command, {})
    expected_statuses = policy.get("expected_statuses") if isinstance(policy.get("expected_statuses"), list) else ["spoken", "executed"]
    return {
        "requires_confirmation": bool(policy.get("requires_confirmation")),
        "frontend_mode": _clean_text(policy.get("frontend_mode") or "announce_only"),
        "expected_statuses": expected_statuses,
        "timeout_ms": int(policy.get("timeout_ms") or (15000 if bool(policy.get("requires_confirmation")) else 8000)),
        "sensor_mode": _clean_text(policy.get("sensor_mode")),
        "direction": _clean_text(policy.get("direction")),
        "target_delta_deg": float(policy.get("target_delta_deg") or 0.0),
        "tolerance_deg": float(policy.get("tolerance_deg") or 0.0),
        "target_steps": int(policy.get("target_steps") or 0),
        "min_step_delta": int(policy.get("min_step_delta") or 0),
    }


def issue_action(runtime: dict[str, Any], action: dict[str, Any], phase: str, source: str = "state_machine") -> dict[str, Any]:
    gateway = ensure_gateway_state(runtime)
    gateway["sequence"] = int(gateway.get("sequence") or 0) + 1
    action_id = f"act-{gateway['sequence']}"
    command = _clean_text(action.get("command"))
    policy = _command_policy(command)
    plan = {
        "action_id": action_id,
        "phase": _clean_text(phase),
        "action_type": _clean_text(action.get("action_type")),
        "command": command,
        "speech_text": _clean_text(action.get("speech_text")),
        "params": action.get("params") if isinstance(action.get("params"), dict) else {},
        "source": _clean_text(source) or "state_machine",
        "feedback": policy,
    }
    gateway["pending_action_id"] = action_id
    gateway["last_plan"] = plan
    runtime["last_action"] = plan
    runtime["last_prompt"] = plan["speech_text"]
    return plan


def normalize_action_receipt(runtime: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    gateway = ensure_gateway_state(runtime)
    pending_plan = gateway.get("last_plan") if isinstance(gateway.get("last_plan"), dict) else {}
    raw = result if isinstance(result, dict) else {}
    execution_status = _clean_text(raw.get("execution_status") or raw.get("status")).lower()
    if execution_status not in ALLOWED_EXECUTION_STATUS:
        execution_status = "executed" if bool(raw.get("success", True)) else "failed"
    user_confirmed = bool(raw.get("user_confirmed"))
    if user_confirmed and execution_status not in {"failed", "timeout"}:
        execution_status = "confirmed"
    receipt = {
        "action_id": _clean_text(raw.get("action_id") or pending_plan.get("action_id")),
        "phase": _clean_text(raw.get("phase") or pending_plan.get("phase")),
        "action_type": _clean_text(raw.get("action_type") or pending_plan.get("action_type")),
        "command": _clean_text(raw.get("command") or pending_plan.get("command")),
        "execution_status": execution_status,
        "source": _clean_text(raw.get("source") or "frontend"),
        "note": _clean_text(raw.get("note")),
        "user_confirmed": user_confirmed,
        "target_confirmed": bool(raw.get("target_confirmed") or raw.get("target_visible")),
        "sensor_mode": _clean_text(raw.get("sensor_mode") or pending_plan.get("feedback", {}).get("sensor_mode")),
        "device_feedback": raw.get("device_feedback") if isinstance(raw.get("device_feedback"), dict) else {},
        "auto_detected": bool(raw.get("auto_detected")),
        "success": execution_status in {"spoken", "executed", "confirmed"} and not bool(raw.get("success") is False),
        "matched_pending_action": _clean_text(raw.get("action_id") or pending_plan.get("action_id")) == _clean_text(gateway.get("pending_action_id")),
    }
    gateway["last_receipt"] = receipt
    if receipt["matched_pending_action"] and execution_status in {"executed", "confirmed", "failed", "timeout"}:
        gateway["pending_action_id"] = ""
    return receipt
