from __future__ import annotations

from typing import Any

RISK_STOP_TAGS = {"immediate_hazard", "stairs"}
CONFIDENCE_BONUS_STEP = 0.04
CONFIDENCE_BONUS_MAX = 0.08
NEAR_TARGET_CONFIRM_THRESHOLD = 0.75
COMPLETE_CONFIDENCE_THRESHOLD = 0.90
REPLAN_FAIL_THRESHOLD = 3
ESCALATE_FAIL_THRESHOLD = 5
AGENT_ALLOWED_PHASES = {
    "search_hint",
    "inspect_candidate",
    "near_target_confirm",
    "move_and_verify",
    "replan",
    "escalate",
    "complete",
}
AGENT_ALLOWED_COMMANDS = {
    "raise_camera",
    "turn_left",
    "turn_right",
    "approach_forward",
    "inspect_candidate",
    "approach_target",
    "search_fallback_hint",
    "seek_human_help",
    "stop_navigation",
}


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def merged_confidence(base_confidence: float, consistency_count: int) -> float:
    try:
        base = float(base_confidence or 0.0)
    except Exception:
        base = 0.0
    bonus = min(max(0, int(consistency_count)) * CONFIDENCE_BONUS_STEP, CONFIDENCE_BONUS_MAX)
    return round(min(0.99, max(0.0, base + bonus)), 3)


def assess_observation_safety(structured_observation: dict[str, Any], raw_observation: dict[str, Any]) -> dict[str, Any]:
    structured = structured_observation if isinstance(structured_observation, dict) else {}
    raw = raw_observation if isinstance(raw_observation, dict) else {}
    risk_items = structured.get("risk") if isinstance(structured.get("risk"), list) else []
    clean_risk_items = [_clean_text(item) for item in risk_items if _clean_text(item)]
    hazard_level = _clean_text(raw.get("hazard_level")).lower()
    should_stop = hazard_level == "danger" or any(item in RISK_STOP_TAGS for item in clean_risk_items)
    return {
        "should_stop": should_stop,
        "risk_items": clean_risk_items,
        "risk_text": "、".join(clean_risk_items[:2]),
        "risk_level": "danger" if should_stop else (_clean_text(raw.get("hazard_level")) or ""),
    }


def decide_candidate_state(confidence: float, consistency_count: int, scene_type: str, distance_level: str) -> str:
    scene = _clean_text(scene_type)
    distance = _clean_text(distance_level).lower()
    if consistency_count >= 2 and (scene == "near_target_confirmation" or distance == "near" or float(confidence or 0.0) >= COMPLETE_CONFIDENCE_THRESHOLD):
        return "complete"
    if float(confidence or 0.0) >= NEAR_TARGET_CONFIRM_THRESHOLD:
        return "near_target_confirm"
    return "inspect_candidate"


def decide_failure_state(fail_count: int) -> str:
    count = max(0, int(fail_count or 0))
    if count >= ESCALATE_FAIL_THRESHOLD:
        return "escalate"
    if count >= REPLAN_FAIL_THRESHOLD:
        return "replan"
    return "search_hint"


def review_agent_decision(
    *,
    default_decision: dict[str, Any],
    candidate_decision: dict[str, Any],
    confidence: float,
    fail_count: int,
    risk_level: str = "",
    candidate_direction: str = "",
    observation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    default = dict(default_decision or {})
    candidate = dict(candidate_decision or {})
    reviewed = dict(default)
    policy_notes: list[str] = []
    clean_risk = _clean_text(risk_level)
    clean_direction = _clean_text(candidate_direction)
    structured_observation = observation if isinstance(observation, dict) else {}
    scene_type = _clean_text(structured_observation.get("scene_type"))
    default_phase = _clean_text(default.get("phase")) or "search_hint"
    proposed_phase = _clean_text(candidate.get("phase")) or default_phase
    proposed_action = candidate.get("action") if isinstance(candidate.get("action"), dict) else {}
    proposed_command = _clean_text(proposed_action.get("command"))
    reviewed_phase = default_phase

    if proposed_phase not in AGENT_ALLOWED_PHASES:
        policy_notes.append(f"phase:{proposed_phase or 'unknown'} not_allowed")
        proposed_phase = default_phase

    can_complete = (
        proposed_phase == "complete"
        and default_phase == "complete"
        and float(confidence or 0.0) >= COMPLETE_CONFIDENCE_THRESHOLD
        and scene_type in {"near_target_confirmation", "wayfinding_sign"}
    )
    can_near_confirm = proposed_phase == "near_target_confirm" and (
        float(confidence or 0.0) >= NEAR_TARGET_CONFIRM_THRESHOLD or default_phase == "near_target_confirm"
    )
    can_escalate = proposed_phase == "escalate" and (
        max(0, int(fail_count or 0)) >= ESCALATE_FAIL_THRESHOLD or default_phase == "escalate"
    )
    can_replan = proposed_phase == "replan" and (
        bool(clean_risk) or max(0, int(fail_count or 0)) >= REPLAN_FAIL_THRESHOLD or default_phase in {"replan", "escalate"}
    )

    if proposed_phase == "complete":
        if can_complete:
            reviewed_phase = "complete"
        else:
            policy_notes.append("phase:complete blocked_by_policy")
    elif proposed_phase == "near_target_confirm":
        if can_near_confirm:
            reviewed_phase = "near_target_confirm"
        else:
            policy_notes.append("phase:near_target_confirm blocked_by_policy")
    elif proposed_phase == "escalate":
        if can_escalate:
            reviewed_phase = "escalate"
        else:
            policy_notes.append("phase:escalate blocked_by_policy")
    elif proposed_phase == "replan":
        if can_replan:
            reviewed_phase = "replan"
        else:
            policy_notes.append("phase:replan blocked_by_policy")
    else:
        reviewed_phase = proposed_phase

    if proposed_action and proposed_command in AGENT_ALLOWED_COMMANDS:
        allow_action = True
        if proposed_command == "stop_navigation" and reviewed_phase != "complete":
            allow_action = False
        elif proposed_command == "seek_human_help" and reviewed_phase != "escalate":
            allow_action = False
        elif proposed_command == "approach_target" and reviewed_phase not in {"near_target_confirm", "move_and_verify"}:
            allow_action = False
        elif proposed_command == "inspect_candidate" and not clean_direction and reviewed_phase == "inspect_candidate":
            allow_action = default_phase == "inspect_candidate"
        elif proposed_command == "search_fallback_hint" and reviewed_phase not in {"replan", "search_hint"}:
            allow_action = False
        if allow_action:
            reviewed["action"] = dict(default.get("action") or {})
            reviewed["action"].update({key: value for key, value in proposed_action.items() if value not in (None, "")})
        else:
            policy_notes.append(f"command:{proposed_command} blocked_by_policy")
    elif proposed_action:
        policy_notes.append(f"command:{proposed_command or 'unknown'} not_allowed")

    reviewed["phase"] = reviewed_phase
    reviewed["policy_review"] = {
        "accepted_phase": reviewed_phase,
        "accepted_command": _clean_text((reviewed.get("action") or {}).get("command")),
        "used_default_phase": reviewed_phase == default_phase,
        "used_default_action": _clean_text((reviewed.get("action") or {}).get("command")) == _clean_text((default.get("action") or {}).get("command")),
        "notes": policy_notes,
    }
    return reviewed
