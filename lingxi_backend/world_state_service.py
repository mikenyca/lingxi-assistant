from __future__ import annotations

from typing import Any


def build_world_state() -> dict[str, Any]:
    return {
        "current_state": "idle",
        "searched_directions": [],
        "risk_regions": [],
        "failure_count": 0,
        "user_cooperation": "normal",
        "fallback_target": "",
        "last_scene_type": "unknown",
        "last_image_quality": "unknown",
        "last_action_status": "",
        "last_action_id": "",
        "last_action_command": "",
        "last_execution_source": "",
        "last_execution_note": "",
        "last_receipt_matched": False,
        "last_sensor_mode": "",
        "last_device_feedback": {},
        "target_confirmed": False,
    }


def ensure_world_state(runtime: dict[str, Any]) -> dict[str, Any]:
    world_state = runtime.get("world_state")
    defaults = build_world_state()
    if not isinstance(world_state, dict):
        runtime["world_state"] = defaults
        return runtime["world_state"]
    for key, value in defaults.items():
        world_state.setdefault(key, value)
    return world_state


def sync_world_state(runtime: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    world_state = ensure_world_state(runtime)
    world_state["current_state"] = runtime.get("current_state") or "idle"
    world_state["searched_directions"] = list(runtime.get("explored_directions") or [])
    world_state["risk_regions"] = list(runtime.get("blocked_directions") or [])
    world_state["failure_count"] = int(runtime.get("fail_count") or 0)
    world_state["last_scene_type"] = str(observation.get("scene_type") or "unknown")
    world_state["last_image_quality"] = str(observation.get("image_quality") or "unknown")
    return world_state


def apply_action_feedback(runtime: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    world_state = ensure_world_state(runtime)
    normalized = result if isinstance(result, dict) else {}
    status = str(normalized.get("execution_status") or "").strip()
    action_id = str(normalized.get("action_id") or "").strip()
    command = str(normalized.get("command") or "").strip()
    source = str(normalized.get("source") or "").strip()
    note = str(normalized.get("note") or "").strip()
    sensor_mode = str(normalized.get("sensor_mode") or "").strip()
    device_feedback = normalized.get("device_feedback") if isinstance(normalized.get("device_feedback"), dict) else {}
    user_confirmed = bool(normalized.get("user_confirmed"))
    target_confirmed = bool(normalized.get("target_confirmed"))
    world_state["last_action_status"] = status
    world_state["last_action_id"] = action_id
    world_state["last_action_command"] = command
    world_state["last_execution_source"] = source
    world_state["last_execution_note"] = note
    world_state["last_receipt_matched"] = bool(normalized.get("matched_pending_action"))
    world_state["last_sensor_mode"] = sensor_mode
    world_state["last_device_feedback"] = device_feedback
    if target_confirmed:
        world_state["target_confirmed"] = True
    if user_confirmed:
        world_state["user_cooperation"] = "confirmed"
    elif status == "timeout":
        world_state["user_cooperation"] = "timeout"
    elif status in {"spoken", "executed"}:
        world_state["user_cooperation"] = "engaged"
    elif status == "failed":
        world_state["user_cooperation"] = "retry_needed"
    return world_state
