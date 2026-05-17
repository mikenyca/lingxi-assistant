from __future__ import annotations

import re
from typing import Any

from . import execution_gateway as execgateway
from . import openclaw_runtime as openclawmod
from . import perception_service as perceptionmod
from . import policy as policymod
from . import task_service as taskmod
from . import world_state_service as worldstatemod
from .shared import _get_openclaw_model_name

INDOOR_GOAL_ALIASES = dict(taskmod.INDOOR_GOAL_ALIASES)
INDOOR_EXPLORE_GOALS = set(taskmod.INDOOR_EXPLORE_GOALS)
GOAL_CODE_MAP = dict(taskmod.GOAL_CODE_MAP)
GOAL_ALTERNATIVES = dict(taskmod.GOAL_ALTERNATIVES)
GOAL_HINT_TOKENS = dict(taskmod.GOAL_HINT_TOKENS)
SEARCH_SCAN_SEQUENCE = (
    {
        "direction_label": "上方",
        "action_type": "observe",
        "command": "raise_camera",
        "speech_text": "请先把镜头稍微抬高，优先看上方吊牌、箭头和远处导视。",
        "params": {"pitch_delta_deg": 15},
    },
    {
        "direction_label": "左侧",
        "action_type": "observe",
        "command": "turn_left",
        "speech_text": "请缓慢向左转动，观察左前方有没有导视牌、箭头或门牌。",
        "params": {"yaw_delta_deg": 30},
    },
    {
        "direction_label": "右侧",
        "action_type": "observe",
        "command": "turn_right",
        "speech_text": "请缓慢向右转动，观察右前方有没有导视牌、箭头或门牌。",
        "params": {"yaw_delta_deg": 30},
    },
    {
        "direction_label": "前方",
        "action_type": "move",
        "command": "approach_forward",
        "speech_text": "请向前靠近几步，再把镜头对准前方门口或指示牌看一眼。",
        "params": {"steps_hint": 3},
    },
)
STATE_LABELS = {
    "idle": "空闲",
    "goal_parsed": "目标解析",
    "search_hint": "搜索线索",
    "inspect_candidate": "候选复核",
    "decide_direction": "判断方向",
    "move_and_verify": "移动验证",
    "near_target_confirm": "近目标确认",
    "blocked_or_risk": "风险处理中",
    "replan": "重规划",
    "complete": "已完成",
    "escalate": "求助升级",
}
TERMINAL_STATES = {"complete", "escalate"}


def _strip_text(text: Any) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    return value.strip(" ，,。！？!?；;：:\t\r\n")


def extract_goal(text: str) -> str | None:
    return taskmod.extract_goal(text)


def is_exploration_request(text: str) -> bool:
    return taskmod.is_exploration_request(text)


def _direction_label(raw: str) -> str:
    return perceptionmod.direction_label(raw)


def _direction_code(direction_label: str) -> str:
    return perceptionmod.direction_code(direction_label)


def _distance_level(raw: Any) -> str:
    return perceptionmod.distance_level(raw)


def build_goal(goal_type: str) -> dict[str, Any]:
    return taskmod.build_goal(goal_type)


def _build_short_term_memory() -> dict[str, Any]:
    return {
        "summary": "",
        "recent_events": [],
        "observation_trend": {
            "last_scene_type": "",
            "recent_summaries": [],
            "recent_directions": [],
            "recent_risks": [],
            "stable_candidate_direction": "",
            "stable_candidate_count": 0,
            "recent_direction_confidences": [],
            "dominant_direction": "",
            "dominant_direction_confidences": [],
            "confidence_trend": "unknown",
            "direction_strategy_hint": "observe_more",
            "direction_profiles": [],
            "direction_comparison_summary": "",
            "suggested_switch_direction": "",
            "runner_up_direction": "",
            "runner_up_confidence": 0.0,
            "competition_gap": 0.0,
            "competition_strength": "unknown",
            "switch_threshold_hint": "insufficient_data",
        },
        "action_history": {
            "recent_commands": [],
            "last_action_id": "",
            "last_action_command": "",
            "last_action_source": "",
        },
        "receipt_history": {
            "recent_statuses": [],
            "last_receipt_status": "",
            "last_receipt_source": "",
            "auto_detected_count": 0,
            "matched_receipt_count": 0,
        },
        "failure_pattern": {
            "fail_count": 0,
            "recent_failure_reasons": [],
            "recent_failure_types": [],
            "failure_type_counts": {},
            "dominant_failure_type": "",
            "recovery_suggestion": "observe_more",
            "recovery_reason": "",
            "recovery_priority": "medium",
            "replan_count": 0,
            "risk_count": 0,
            "escalate_count": 0,
        },
    }


def build_runtime(goal_type: str = "") -> dict[str, Any]:
    goal = build_goal(goal_type) if goal_type else build_goal("目标")
    return {
        "active": False,
        "goal": goal,
        "goal_type": goal["label"],
        "goal_label": goal["label"],
        "phase": "idle",
        "current_state": "idle",
        "confidence": 0.0,
        "scan_index": 0,
        "fail_count": 0,
        "risk_level": "",
        "candidate_direction": "",
        "clues": [],
        "explored_directions": [],
        "blocked_directions": [],
        "last_observation": "",
        "last_action": {},
        "last_prompt": "",
        "last_outcome": {},
        "last_observation_structured": {},
        "hypotheses": [],
        "observation_buffer": [],
        "agent_runtime": {
            "enabled": bool(openclawmod.is_available()),
            "engine": "openclaw" if openclawmod.is_available() else "heuristic",
            "model": _get_openclaw_model_name() if openclawmod.is_available() else "",
            "protocol": _strip_text(getattr(openclawmod, "OPENCLAW_PROTOCOL_VERSION", "")),
            "backend": "",
            "native_agent_id": "",
            "session_name": "",
            "tool_specs": openclawmod.get_tool_specs() if hasattr(openclawmod, "get_tool_specs") else [],
            "runtime_state": {},
            "last_status": "",
            "step_history": [],
            "observation_budget": {"max_observation_reads": 0, "used_observation_reads": 0, "remaining_observation_reads": 0},
            "final_decision_source": "",
            "last_trace_summary": {"steps_used": 0, "tool_calls_used": 0, "tools_used": []},
            "last_decision": {},
        },
        "short_term_memory": _build_short_term_memory(),
        "execution_gateway": execgateway.ensure_gateway_state({}).copy(),
        "world_state": worldstatemod.build_world_state(),
    }


def get_runtime(nav_state: dict[str, Any]) -> dict[str, Any]:
    runtime = nav_state.get("exploration")
    if not isinstance(runtime, dict):
        runtime = build_runtime()
        nav_state["exploration"] = runtime
    else:
        defaults = build_runtime(runtime.get("goal_type") or runtime.get("goal_label") or "")
        for key, value in defaults.items():
            runtime.setdefault(key, value)
        short_term_memory = runtime.get("short_term_memory")
        if not isinstance(short_term_memory, dict):
            runtime["short_term_memory"] = defaults["short_term_memory"]
        else:
            for key, value in defaults["short_term_memory"].items():
                short_term_memory.setdefault(key, value)
        world_state = runtime.get("world_state")
        if not isinstance(world_state, dict):
            runtime["world_state"] = defaults["world_state"]
        else:
            for key, value in defaults["world_state"].items():
                world_state.setdefault(key, value)
    return runtime


def is_active(nav_state: dict[str, Any]) -> bool:
    runtime = get_runtime(nav_state)
    return bool(nav_state.get("active") and nav_state.get("mode") == "explore" and runtime.get("active"))


def _append_unique(items: list[Any], value: str, limit: int = 6) -> list[str]:
    normalized = [str(item) for item in items if _strip_text(item)]
    clean = _strip_text(value)
    if clean and clean not in normalized:
        normalized.append(clean)
    return normalized[-max(1, int(limit)) :]


def _memory_event_text(event: dict[str, Any]) -> str:
    if not isinstance(event, dict):
        return ""
    event_type = _strip_text(event.get("type"))
    detail = _strip_text(event.get("detail"))
    state = _strip_text(event.get("state"))
    prefix = f"{event_type}:{state}" if event_type and state else event_type or state
    if prefix and detail:
        return f"{prefix} {detail}"
    return prefix or detail


def _memory_bucket(memory: dict[str, Any], key: str, defaults: dict[str, Any]) -> dict[str, Any]:
    bucket = memory.get(key)
    if not isinstance(bucket, dict):
        bucket = dict(defaults)
        memory[key] = bucket
        return bucket
    for item_key, item_value in defaults.items():
        bucket.setdefault(item_key, item_value if not isinstance(item_value, list) else list(item_value))
    return bucket


def _round_confidence(value: Any) -> float:
    try:
        return round(float(value or 0.0), 3)
    except Exception:
        return 0.0


def _confidence_trend(values: list[float]) -> str:
    series = [float(item) for item in values if isinstance(item, (int, float))]
    if len(series) < 2:
        return "insufficient"
    delta = round(series[-1] - series[0], 3)
    swing = max(series) - min(series)
    if delta >= 0.08:
        return "rising"
    if delta <= -0.08:
        return "falling"
    if swing <= 0.06:
        return "stable"
    return "mixed"


def _direction_strategy_hint(direction: str, trend: str, stable_count: int, current_confidence: float) -> str:
    if not _strip_text(direction):
        return "scan_more"
    if trend == "rising" and stable_count >= 2 and current_confidence >= 0.72:
        return "hold_direction"
    if trend == "stable" and stable_count >= 2 and current_confidence >= 0.68:
        return "hold_direction"
    if trend == "falling" and current_confidence <= 0.6:
        return "consider_switch"
    if trend == "mixed" and stable_count <= 1:
        return "compare_directions"
    return "observe_more"


def _failure_type(status: str, reason: str) -> str:
    status_value = _strip_text(status)
    reason_value = _strip_text(reason).lower()
    if status_value == "risk":
        return "risk_block"
    if "timeout" in reason_value:
        return "user_timeout"
    if "action_failed" in reason_value or "failed" in reason_value:
        return "execution_failure"
    if "low_confidence" in reason_value or "insufficient_evidence" in reason_value:
        return "low_confidence"
    if "risk" in reason_value or "hazard" in reason_value:
        return "risk_block"
    if status_value in {"replan", "escalate"}:
        return "perception_gap"
    return "unknown"


def _competition_strength(gap: float) -> str:
    value = abs(float(gap or 0.0))
    if value >= 0.2:
        return "clear_lead"
    if value >= 0.08:
        return "moderate_lead"
    return "close_competition"


def _switch_threshold_hint(competition_strength: str, dominant_trend: str, suggested_switch_direction: str) -> str:
    if _strip_text(suggested_switch_direction):
        return "switch_candidate_ready"
    if competition_strength == "clear_lead" and dominant_trend in {"rising", "stable"}:
        return "keep_current_direction"
    if competition_strength == "close_competition":
        return "need_more_comparison"
    if dominant_trend == "falling":
        return "watch_for_switch"
    return "observe_more"


def _failure_recovery_hint(
    dominant_failure_type: str,
    fail_count: int,
    suggested_switch_direction: str,
    competition_strength: str,
    risk_level: str,
) -> tuple[str, str, str]:
    if _strip_text(risk_level):
        return "replan", "当前存在风险线索，优先换安全观察路径。", "high"
    if dominant_failure_type == "risk_block":
        return "replan", "最近失败主要来自风险阻断，应避开当前路径重新规划。", "high"
    if dominant_failure_type == "user_timeout":
        return "retry_same_action", "最近失败主要是执行超时，先缩短动作或重复同一动作。", "medium"
    if dominant_failure_type == "execution_failure":
        return "retry_same_action", "最近失败主要是动作未执行成功，先重试当前动作并降低动作幅度。", "medium"
    if dominant_failure_type == "low_confidence":
        if _strip_text(suggested_switch_direction):
            return "switch_direction", f"当前主方向证据不足，可转向{suggested_switch_direction}继续验证。", "medium"
        if competition_strength == "close_competition":
            return "switch_direction", "多个方向证据接近，建议切换方向做补充观察。", "medium"
        return "replan", "当前线索长期低置信，建议切换高价值线索或重新规划。", "medium"
    if dominant_failure_type == "perception_gap":
        if fail_count >= 5:
            return "escalate", "连续多轮仍缺少关键证据，建议升级到人工协助。", "high"
        return "replan", "当前感知缺口持续存在，先改找导视牌或服务台。", "medium"
    if fail_count >= 5:
        return "escalate", "连续失败次数过多，建议尽快升级求助。", "high"
    return "observe_more", "当前失败模式尚不明确，先补充观察。", "low"


def _direction_profiles(recent_direction_confidences: list[dict[str, Any]], dominant_direction: str) -> tuple[list[dict[str, Any]], str, str]:
    grouped: dict[str, list[float]] = {}
    for item in recent_direction_confidences:
        direction = _strip_text(item.get("direction"))
        confidence = _round_confidence(item.get("confidence"))
        if not direction or confidence <= 0:
            continue
        grouped.setdefault(direction, []).append(confidence)
    profiles: list[dict[str, Any]] = []
    for direction, confidences in grouped.items():
        series = confidences[-4:]
        trend = _confidence_trend(series)
        latest = series[-1] if series else 0.0
        profiles.append(
            {
                "direction": direction,
                "confidences": series,
                "trend": trend,
                "latest_confidence": latest,
                "is_dominant": direction == dominant_direction,
            }
        )
    profiles.sort(key=lambda item: (0 if item.get("direction") == dominant_direction else 1, -float(item.get("latest_confidence") or 0.0)))
    summary_parts = []
    suggested_switch_direction = ""
    dominant_profile = next((item for item in profiles if bool(item.get("is_dominant"))), None)
    dominant_latest = _round_confidence(dominant_profile.get("latest_confidence")) if isinstance(dominant_profile, dict) else 0.0
    dominant_trend = _strip_text(dominant_profile.get("trend")) if isinstance(dominant_profile, dict) else ""
    for item in profiles[:3]:
        direction = _strip_text(item.get("direction"))
        trend = _strip_text(item.get("trend"))
        confidences = [str(_round_confidence(v)) for v in list(item.get("confidences") or [])]
        latest = _round_confidence(item.get("latest_confidence"))
        summary_parts.append(f"{direction}:{trend}({ '->'.join(confidences) })")
        if (
            direction != dominant_direction
            and trend == "rising"
            and latest >= dominant_latest + 0.08
            and dominant_trend in {"falling", "mixed"}
            and not suggested_switch_direction
        ):
            suggested_switch_direction = direction
    return profiles, " | ".join(summary_parts), suggested_switch_direction


def _refresh_short_term_memory(runtime: dict[str, Any]) -> dict[str, Any]:
    memory = runtime.get("short_term_memory")
    if not isinstance(memory, dict):
        memory = _build_short_term_memory()
        runtime["short_term_memory"] = memory
    events = memory.get("recent_events") if isinstance(memory.get("recent_events"), list) else []
    obs_bucket = _memory_bucket(
        memory,
        "observation_trend",
        {
            "last_scene_type": "",
            "recent_summaries": [],
            "recent_directions": [],
            "recent_risks": [],
            "stable_candidate_direction": "",
            "stable_candidate_count": 0,
            "recent_direction_confidences": [],
            "dominant_direction": "",
            "dominant_direction_confidences": [],
            "confidence_trend": "unknown",
            "direction_strategy_hint": "observe_more",
            "direction_profiles": [],
            "direction_comparison_summary": "",
            "suggested_switch_direction": "",
            "runner_up_direction": "",
            "runner_up_confidence": 0.0,
            "competition_gap": 0.0,
            "competition_strength": "unknown",
            "switch_threshold_hint": "insufficient_data",
        },
    )
    action_bucket = _memory_bucket(
        memory,
        "action_history",
        {"recent_commands": [], "last_action_id": "", "last_action_command": "", "last_action_source": ""},
    )
    receipt_bucket = _memory_bucket(
        memory,
        "receipt_history",
        {
            "recent_statuses": [],
            "last_receipt_status": "",
            "last_receipt_source": "",
            "auto_detected_count": 0,
            "matched_receipt_count": 0,
        },
    )
    failure_bucket = _memory_bucket(
        memory,
        "failure_pattern",
        {
            "fail_count": 0,
            "recent_failure_reasons": [],
            "recent_failure_types": [],
            "failure_type_counts": {},
            "dominant_failure_type": "",
            "recovery_suggestion": "observe_more",
            "recovery_reason": "",
            "recovery_priority": "medium",
            "replan_count": 0,
            "risk_count": 0,
            "escalate_count": 0,
        },
    )
    goal_type = _strip_text(runtime.get("goal_type") or runtime.get("goal_label"))
    phase = _strip_text(runtime.get("phase") or runtime.get("current_state"))
    candidate_direction = _strip_text(runtime.get("candidate_direction"))
    fail_count = int(runtime.get("fail_count") or 0)
    risk_level = _strip_text(runtime.get("risk_level"))
    clues = [item for item in list(runtime.get("clues") or []) if _strip_text(item)][-3:]
    last_action = runtime.get("last_action") if isinstance(runtime.get("last_action"), dict) else {}
    last_receipt = runtime.get("execution_gateway", {}).get("last_receipt") if isinstance(runtime.get("execution_gateway"), dict) else {}
    recent_text = " | ".join(filter(None, [_memory_event_text(item) for item in events[-4:]]))
    recent_observations = [item for item in events if isinstance(item, dict) and _strip_text(item.get("type")) == "observation"][-4:]
    recent_actions = [item for item in events if isinstance(item, dict) and _strip_text(item.get("type")) == "action"][-4:]
    recent_receipts = [item for item in events if isinstance(item, dict) and _strip_text(item.get("type")) == "receipt"][-4:]
    recent_outcomes = [item for item in events if isinstance(item, dict) and _strip_text(item.get("type")) == "outcome"][-6:]
    obs_bucket["last_scene_type"] = _strip_text(runtime.get("last_observation_structured", {}).get("scene_type"))
    obs_bucket["recent_summaries"] = [_strip_text(item.get("detail")) for item in recent_observations if _strip_text(item.get("detail"))][-4:]
    obs_bucket["recent_directions"] = [
        _strip_text(item.get("candidate_direction") or item.get("direction")) for item in recent_observations if _strip_text(item.get("candidate_direction") or item.get("direction"))
    ][-4:]
    obs_bucket["recent_risks"] = [
        _strip_text(risk)
        for item in recent_observations
        for risk in (item.get("risk") or [])
        if _strip_text(risk)
    ][-4:]
    obs_bucket["stable_candidate_direction"] = candidate_direction
    obs_bucket["stable_candidate_count"] = _consistency_count(runtime, _strongest_target_candidate(runtime, runtime.get("last_observation_structured") or {}))
    recent_direction_confidences = []
    for item in recent_observations:
        direction_value = _strip_text(item.get("candidate_direction") or item.get("direction"))
        confidence_value = _round_confidence(item.get("confidence"))
        if direction_value and confidence_value > 0:
            recent_direction_confidences.append({"direction": direction_value, "confidence": confidence_value})
    obs_bucket["recent_direction_confidences"] = recent_direction_confidences[-5:]
    dominant_direction = candidate_direction or (recent_direction_confidences[-1]["direction"] if recent_direction_confidences else "")
    obs_bucket["dominant_direction"] = dominant_direction
    dominant_confidences = [
        _round_confidence(item.get("confidence"))
        for item in recent_direction_confidences
        if _strip_text(item.get("direction")) == dominant_direction
    ][-4:]
    obs_bucket["dominant_direction_confidences"] = dominant_confidences
    current_confidence = _round_confidence(runtime.get("confidence"))
    if not dominant_confidences and current_confidence > 0 and dominant_direction:
        dominant_confidences = [current_confidence]
        obs_bucket["dominant_direction_confidences"] = dominant_confidences
    obs_bucket["confidence_trend"] = _confidence_trend(dominant_confidences)
    obs_bucket["direction_strategy_hint"] = _direction_strategy_hint(
        dominant_direction,
        obs_bucket["confidence_trend"],
        int(obs_bucket["stable_candidate_count"] or 0),
        current_confidence,
    )
    profiles, comparison_summary, suggested_switch_direction = _direction_profiles(recent_direction_confidences, dominant_direction)
    obs_bucket["direction_profiles"] = profiles
    obs_bucket["direction_comparison_summary"] = comparison_summary
    obs_bucket["suggested_switch_direction"] = suggested_switch_direction
    runner_up = next((item for item in profiles if not bool(item.get("is_dominant"))), None)
    runner_up_direction = _strip_text(runner_up.get("direction")) if isinstance(runner_up, dict) else ""
    runner_up_confidence = _round_confidence(runner_up.get("latest_confidence")) if isinstance(runner_up, dict) else 0.0
    dominant_latest = _round_confidence(dominant_confidences[-1]) if dominant_confidences else current_confidence
    competition_gap = round(dominant_latest - runner_up_confidence, 3) if runner_up_direction else dominant_latest
    obs_bucket["runner_up_direction"] = runner_up_direction
    obs_bucket["runner_up_confidence"] = runner_up_confidence
    obs_bucket["competition_gap"] = competition_gap
    obs_bucket["competition_strength"] = _competition_strength(competition_gap)
    obs_bucket["switch_threshold_hint"] = _switch_threshold_hint(
        _strip_text(obs_bucket["competition_strength"]),
        _strip_text(obs_bucket["confidence_trend"]),
        suggested_switch_direction,
    )
    action_bucket["recent_commands"] = [_strip_text(item.get("command")) for item in recent_actions if _strip_text(item.get("command"))][-4:]
    action_bucket["last_action_id"] = _strip_text(last_action.get("action_id"))
    action_bucket["last_action_command"] = _strip_text(last_action.get("command"))
    action_bucket["last_action_source"] = _strip_text(last_action.get("source"))
    receipt_bucket["recent_statuses"] = [_strip_text(item.get("status") or item.get("execution_status")) for item in recent_receipts if _strip_text(item.get("status") or item.get("execution_status"))][-4:]
    receipt_bucket["last_receipt_status"] = _strip_text(last_receipt.get("execution_status"))
    receipt_bucket["last_receipt_source"] = _strip_text(last_receipt.get("source"))
    receipt_bucket["auto_detected_count"] = sum(1 for item in recent_receipts if bool(item.get("auto_detected")))
    receipt_bucket["matched_receipt_count"] = sum(1 for item in recent_receipts if bool(item.get("matched")))
    failure_bucket["fail_count"] = fail_count
    recent_failure_events = [
        item
        for item in recent_outcomes
        if _failure_type(_strip_text(item.get("status")), _strip_text(item.get("reason") or item.get("detail"))) != "unknown"
        and _strip_text(item.get("reason") or item.get("detail"))
    ][-6:]
    failure_bucket["recent_failure_reasons"] = [
        _strip_text(item.get("reason") or item.get("detail"))
        for item in recent_failure_events
    ][-4:]
    recent_failure_types = [
        _failure_type(_strip_text(item.get("status")), _strip_text(item.get("reason") or item.get("detail"))) for item in recent_failure_events
    ]
    failure_counts: dict[str, int] = {}
    for item in recent_failure_types:
        failure_counts[item] = failure_counts.get(item, 0) + 1
    failure_bucket["recent_failure_types"] = recent_failure_types[-4:]
    failure_bucket["failure_type_counts"] = failure_counts
    failure_bucket["dominant_failure_type"] = max(failure_counts, key=failure_counts.get) if failure_counts else ""
    failure_bucket["replan_count"] = sum(1 for item in recent_outcomes if _strip_text(item.get("status")) == "replan")
    failure_bucket["risk_count"] = sum(1 for item in recent_outcomes if _strip_text(item.get("status")) == "risk")
    failure_bucket["escalate_count"] = sum(1 for item in recent_outcomes if _strip_text(item.get("status")) == "escalate")
    recovery_suggestion, recovery_reason, recovery_priority = _failure_recovery_hint(
        _strip_text(failure_bucket["dominant_failure_type"]),
        fail_count,
        _strip_text(obs_bucket["suggested_switch_direction"]),
        _strip_text(obs_bucket["competition_strength"]),
        risk_level,
    )
    failure_bucket["recovery_suggestion"] = recovery_suggestion
    failure_bucket["recovery_reason"] = recovery_reason
    failure_bucket["recovery_priority"] = recovery_priority
    summary_parts = [
        f"目标:{goal_type or '未知'}",
        f"阶段:{phase or 'idle'}",
    ]
    if candidate_direction:
        summary_parts.append(f"候选方向:{candidate_direction}")
    if obs_bucket["stable_candidate_count"]:
        summary_parts.append(f"方向稳定度:{obs_bucket['stable_candidate_count']}")
    if obs_bucket["dominant_direction"]:
        summary_parts.append(f"主方向:{obs_bucket['dominant_direction']}")
    if obs_bucket["confidence_trend"] not in {"", "unknown", "insufficient"}:
        summary_parts.append(f"方向置信趋势:{obs_bucket['confidence_trend']}")
    if obs_bucket["direction_strategy_hint"] not in {"", "observe_more"}:
        summary_parts.append(f"方向策略:{obs_bucket['direction_strategy_hint']}")
    if obs_bucket["direction_comparison_summary"]:
        summary_parts.append(f"方向对比:{obs_bucket['direction_comparison_summary']}")
    if obs_bucket["suggested_switch_direction"]:
        summary_parts.append(f"建议切换:{obs_bucket['suggested_switch_direction']}")
    if obs_bucket["competition_strength"] not in {"", "unknown"}:
        summary_parts.append(f"竞争强度:{obs_bucket['competition_strength']}")
    if obs_bucket["runner_up_direction"]:
        summary_parts.append(f"次优方向:{obs_bucket['runner_up_direction']}({obs_bucket['runner_up_confidence']})")
    if clues:
        summary_parts.append(f"线索:{' / '.join(clues)}")
    if _strip_text(last_action.get("command")):
        summary_parts.append(f"最近动作:{_strip_text(last_action.get('command'))}")
    if _strip_text(last_receipt.get("execution_status")):
        receipt_text = f"最近回执:{_strip_text(last_receipt.get('execution_status'))}"
        if bool(last_receipt.get("auto_detected")):
            receipt_text += "(设备)"
        summary_parts.append(receipt_text)
    if fail_count:
        summary_parts.append(f"失败次数:{fail_count}")
    if risk_level:
        summary_parts.append(f"风险:{risk_level}")
    if failure_bucket["replan_count"]:
        summary_parts.append(f"重规划次数:{failure_bucket['replan_count']}")
    if failure_bucket["escalate_count"]:
        summary_parts.append(f"升级次数:{failure_bucket['escalate_count']}")
    if failure_bucket["dominant_failure_type"]:
        summary_parts.append(f"主要失败类型:{failure_bucket['dominant_failure_type']}")
    if _strip_text(failure_bucket["recovery_suggestion"]) not in {"", "observe_more"}:
        summary_parts.append(f"恢复建议:{failure_bucket['recovery_suggestion']}")
    if recent_text:
        summary_parts.append(f"近期事件:{recent_text}")
    memory["summary"] = "；".join(summary_parts)
    memory["recent_events"] = events[-8:]
    return memory


def _remember_event(runtime: dict[str, Any], event_type: str, detail: str, extra: dict[str, Any] | None = None) -> None:
    memory = runtime.get("short_term_memory")
    if not isinstance(memory, dict):
        memory = _build_short_term_memory()
        runtime["short_term_memory"] = memory
    events = memory.get("recent_events") if isinstance(memory.get("recent_events"), list) else []
    entry = {
        "type": _strip_text(event_type),
        "state": _strip_text(runtime.get("phase") or runtime.get("current_state")),
        "detail": _strip_text(detail),
    }
    if isinstance(extra, dict):
        for key, value in extra.items():
            if value not in (None, "", [], {}):
                entry[key] = value
    events.append(entry)
    memory["recent_events"] = events[-8:]
    _refresh_short_term_memory(runtime)


def _remember_outcome(runtime: dict[str, Any], status: str, reason: str) -> None:
    _remember_event(
        runtime,
        "outcome",
        reason or status,
        {
            "status": _strip_text(status),
            "reason": _strip_text(reason),
        },
    )


def _scene_type(observation: dict[str, Any]) -> str:
    return perceptionmod.scene_type_from_observation(observation)


def _image_quality(observation: dict[str, Any]) -> str:
    return perceptionmod.image_quality_from_observation(observation)


def _extract_ocr_text(observation: dict[str, Any]) -> list[str]:
    return perceptionmod.extract_ocr_text(observation)


def normalize_observation(observation: dict[str, Any], expected_goal: str = "") -> dict[str, Any]:
    return perceptionmod.normalize_exploration_observation(observation, expected_goal=expected_goal)


def _strongest_target_candidate(runtime: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any] | None:
    goal_type = _strip_text(runtime.get("goal_type"))
    if not goal_type:
        return None
    candidates = observation.get("candidates") if isinstance(observation.get("candidates"), list) else []
    goal_items = [item for item in candidates if isinstance(item, dict) and _strip_text(item.get("goal_type")) == goal_type]
    if not goal_items:
        return None
    goal_items.sort(key=lambda item: float(item.get("confidence") or 0.0), reverse=True)
    return goal_items[0]


def _consistency_count(runtime: dict[str, Any], candidate: dict[str, Any] | None) -> int:
    buffer = runtime.get("observation_buffer") if isinstance(runtime.get("observation_buffer"), list) else []
    if not isinstance(candidate, dict):
        return 0
    goal_type = _strip_text(candidate.get("goal_type"))
    direction = _strip_text(candidate.get("direction_label"))
    count = 0
    for item in buffer[-3:]:
        if not isinstance(item, dict):
            continue
        if _strip_text(item.get("goal_type")) == goal_type and _strip_text(item.get("direction_label")) == direction:
            count += 1
    return count


def _next_scan_action(runtime: dict[str, Any]) -> dict[str, Any]:
    index = int(runtime.get("scan_index") or 0)
    action = dict(SEARCH_SCAN_SEQUENCE[index % len(SEARCH_SCAN_SEQUENCE)])
    runtime["scan_index"] = (index + 1) % len(SEARCH_SCAN_SEQUENCE)
    runtime["explored_directions"] = _append_unique(runtime.get("explored_directions") or [], action["direction_label"])
    return action


def _fallback_target(goal_type: str, fail_count: int) -> str:
    alternatives = GOAL_ALTERNATIVES.get(goal_type, [])
    if not alternatives:
        return ""
    if fail_count >= 5 and len(alternatives) >= 2:
        return alternatives[1]
    return alternatives[0]


def _recovery_direction_action(runtime: dict[str, Any], direction_label: str, goal_type: str) -> dict[str, Any]:
    label = _direction_label(direction_label)
    if label in {"左前方", "左侧"}:
        return {
            "action_type": "observe",
            "command": "turn_left",
            "speech_text": f"先切到左侧继续找{goal_type}线索，请缓慢向左转动并观察导视牌。",
            "params": {"yaw_delta_deg": 30},
        }
    if label in {"右前方", "右侧"}:
        return {
            "action_type": "observe",
            "command": "turn_right",
            "speech_text": f"先切到右侧继续找{goal_type}线索，请缓慢向右转动并观察导视牌。",
            "params": {"yaw_delta_deg": 30},
        }
    if label == "上方":
        return {
            "action_type": "observe",
            "command": "raise_camera",
            "speech_text": f"请先抬高镜头，重点看上方吊牌和{goal_type}导视。",
            "params": {"pitch_delta_deg": 15},
        }
    if label == "前方":
        return {
            "action_type": "move",
            "command": "approach_forward",
            "speech_text": f"请向前靠近几步，再确认前方有没有{goal_type}线索。",
            "params": {"steps_hint": 3},
        }
    return _next_scan_action(runtime)


def _priority_text(priority: str, high: str, medium: str, low: str = "") -> str:
    level = _strip_text(priority) or "medium"
    if level == "high":
        return high
    if level == "low" and _strip_text(low):
        return low
    return medium


def _command_retry_text(command: str, priority: str) -> str:
    command_value = _strip_text(command)
    if command_value in {"turn_left", "turn_right"}:
        return _priority_text(priority, "立刻再试一次转向。", "请再试一次刚才的转向动作，幅度小一点。", "可以再试一次刚才的转向。")
    if command_value == "raise_camera":
        return _priority_text(priority, "马上再抬高镜头。", "请再抬高一点镜头，重新观察上方导视。", "可以再抬高一点镜头。")
    if command_value in {"approach_forward", "approach_target"}:
        return _priority_text(priority, "马上再向前靠近一点。", "请再向前靠近一点，重新确认目标线索。", "可以再向前靠近一点。")
    if command_value == "inspect_candidate":
        return _priority_text(priority, "立刻再复核一次当前线索。", "请按刚才提示再复核一次当前线索。", "可以再复核一次当前线索。")
    return _priority_text(priority, "先别换方向，马上再试刚才的动作。", "请按刚才提示再试一次当前动作。", "可以按刚才提示再试一次。")


def _threshold_guided_switch(
    suggestion: str,
    switch_hint: str,
    suggested_direction: str,
    current_action: dict[str, Any] | None,
) -> tuple[str, str]:
    hint = _strip_text(switch_hint)
    direction = _strip_text(suggested_direction)
    if hint in {"switch_candidate_ready", "need_more_comparison"} and direction and suggestion in {"observe_more", "replan"}:
        reason = "多方向竞争已经达到切换条件，先切到更有希望的方向继续验证。" if hint == "switch_candidate_ready" else "当前方向竞争接近，先切到次优方向补充观察。"
        return "switch_direction", reason
    if suggestion == "switch_direction" and hint in {"keep_current_direction", "watch_for_switch"}:
        if isinstance(current_action, dict) and _strip_text(current_action.get("command")):
            return "retry_same_action", "当前主方向仍有优势，先保持当前方向继续验证。"
        return "observe_more", "当前主方向仍有优势，先保持当前方向继续观察。"
    return suggestion, ""


def _recovery_default_decision(
    runtime: dict[str, Any],
    *,
    goal_type: str,
    fallback_target: str,
    current_action: dict[str, Any] | None = None,
    failure_status: str = "",
    failure_reason: str = "",
) -> tuple[str, dict[str, Any], str]:
    memory = _refresh_short_term_memory(runtime)
    failure_bucket = memory.get("failure_pattern") if isinstance(memory.get("failure_pattern"), dict) else {}
    obs_bucket = memory.get("observation_trend") if isinstance(memory.get("observation_trend"), dict) else {}
    suggestion = _strip_text(failure_bucket.get("recovery_suggestion")) or "observe_more"
    reason = _strip_text(failure_bucket.get("recovery_reason")) or "根据近期失败模式调整下一步动作。"
    priority = _strip_text(failure_bucket.get("recovery_priority")) or "medium"
    suggested_direction = _strip_text(obs_bucket.get("suggested_switch_direction") or obs_bucket.get("runner_up_direction"))
    switch_hint = _strip_text(obs_bucket.get("switch_threshold_hint"))
    current_failure_type = _failure_type(failure_status, failure_reason) if _strip_text(failure_status) or _strip_text(failure_reason) else ""
    if current_failure_type and current_failure_type != "unknown":
        suggestion, reason, priority = _failure_recovery_hint(
            current_failure_type,
            int(runtime.get("fail_count") or 0),
            suggested_direction,
            _strip_text(obs_bucket.get("competition_strength")),
            _strip_text(runtime.get("risk_level")),
        )
    threshold_suggestion, threshold_reason = _threshold_guided_switch(suggestion, switch_hint, suggested_direction, current_action)
    if _strip_text(threshold_reason):
        suggestion = threshold_suggestion
        reason = threshold_reason
    if suggestion == "retry_same_action":
        action = current_action if isinstance(current_action, dict) and _strip_text(current_action.get("command")) not in {"seek_human_help", "stop_navigation"} else {}
        if not action:
            action = _next_scan_action(runtime)
        else:
            action = dict(action)
            action["speech_text"] = _command_retry_text(_strip_text(action.get("command")), priority)
        phase = _strip_text(runtime.get("current_state") or runtime.get("phase")) or "search_hint"
        if phase not in {"search_hint", "inspect_candidate", "near_target_confirm", "move_and_verify"}:
            phase = "search_hint"
        return phase, action, reason
    if suggestion == "switch_direction":
        action = _recovery_direction_action(runtime, suggested_direction, goal_type)
        action = dict(action)
        action["speech_text"] = _priority_text(
            priority,
            f"现在切到{_direction_label(suggested_direction) or '另一侧'}，先看导视。",
            action.get("speech_text") or f"先切换方向继续找{goal_type}线索。",
            f"先换个方向看看{goal_type}线索。",
        )
        return "search_hint", action, reason
    if suggestion == "escalate":
        action = {
            "action_type": "interaction",
            "command": "seek_human_help",
            "speech_text": _priority_text(
                priority,
                f"先停下，直接找{fallback_target or '人工服务'}。",
                f"我建议优先寻找{fallback_target or '人工服务'}，或请附近工作人员协助。",
                f"可以优先找{fallback_target or '人工服务'}。",
            ),
            "params": {"fallback_target": fallback_target or "人工服务"},
        }
        return "escalate", action, reason
    if suggestion == "replan":
        action = {
            "action_type": "observe",
            "command": "search_fallback_hint",
            "speech_text": _priority_text(
                priority,
                f"先别走当前方向，改找{fallback_target or '总导览图'}。",
                f"下一轮先找{fallback_target or '总导览图'}或更高价值导视。",
                f"下一轮可以先找{fallback_target or '总导览图'}。",
            ),
            "params": {"fallback_target": fallback_target or "总导览图"},
        }
        return "replan", action, reason
    action = _next_scan_action(runtime)
    return "search_hint", action, reason


def _sync_world_state(runtime: dict[str, Any], observation: dict[str, Any]) -> None:
    worldstatemod.sync_world_state(runtime, observation)


def _set_action(runtime: dict[str, Any], action: dict[str, Any]) -> None:
    phase = _strip_text(runtime.get("phase") or runtime.get("current_state") or "search_hint")
    source = _strip_text(runtime.get("agent_runtime", {}).get("engine") if isinstance(runtime.get("agent_runtime"), dict) else "") or "state_machine"
    plan = execgateway.issue_action(runtime, action, phase=phase, source=source)
    _remember_event(
        runtime,
        "action",
        f"{_strip_text(plan.get('command'))} -> {_strip_text(plan.get('speech_text'))}",
        {
            "action_id": _strip_text(plan.get("action_id")),
            "source": _strip_text(plan.get("source")),
            "command": _strip_text(plan.get("command")),
        },
    )


def _apply_agent_decision(runtime: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
    normalized = decision if isinstance(decision, dict) else {}
    runtime_state = normalized.get("runtime_state") if isinstance(normalized.get("runtime_state"), dict) else {}
    tool_trace = list(normalized.get("tool_trace") or []) if isinstance(normalized.get("tool_trace"), list) else []
    runtime["agent_runtime"] = {
        "enabled": bool(openclawmod.is_available()),
        "engine": _strip_text(normalized.get("engine")) or ("openclaw" if openclawmod.is_available() else "heuristic"),
        "model": _strip_text(normalized.get("model") or _get_openclaw_model_name()),
        "protocol": _strip_text(normalized.get("protocol") or getattr(openclawmod, "OPENCLAW_PROTOCOL_VERSION", "")),
        "backend": _strip_text(normalized.get("backend")),
        "native_agent_id": _strip_text(normalized.get("native_agent_id")),
        "session_name": _strip_text(normalized.get("session_name")),
        "tool_specs": openclawmod.get_tool_specs() if hasattr(openclawmod, "get_tool_specs") else [],
        "runtime_state": runtime_state,
        "last_status": _strip_text(runtime_state.get("status")),
        "step_history": list(runtime_state.get("step_history") or []),
        "observation_budget": dict(runtime_state.get("observation_budget") or {}),
        "final_decision_source": _strip_text(runtime_state.get("final_decision_source")),
        "last_trace_summary": {
            "steps_used": int(runtime_state.get("step_budget", {}).get("used_steps") or len(tool_trace)),
            "tool_calls_used": int(runtime_state.get("tool_budget", {}).get("used_tool_calls") or len([item for item in tool_trace if item.get("kind") == "tool_call"])),
            "tools_used": list(runtime_state.get("tools_used") or []),
        },
        "last_decision": normalized,
    }
    if isinstance(normalized.get("action"), dict) and normalized.get("action"):
        _set_action(runtime, normalized["action"])
    if _strip_text(normalized.get("phase")):
        runtime["phase"] = _strip_text(normalized["phase"])
        runtime["current_state"] = runtime["phase"]
    return normalized


def _decide_with_openclaw(
    runtime: dict[str, Any],
    *,
    event_type: str,
    observation: dict[str, Any],
    default_phase: str,
    default_action: dict[str, Any],
    candidate_direction: str = "",
) -> dict[str, Any]:
    default_decision = {
        "phase": default_phase,
        "action": default_action,
        "reason": "",
        "engine": "heuristic",
        "agent_confidence": 0.0,
    }
    decision = openclawmod.decide_exploration_action(
        goal=runtime.get("goal") if isinstance(runtime.get("goal"), dict) else {},
        world_state=runtime.get("world_state") if isinstance(runtime.get("world_state"), dict) else {},
        observation=observation,
        short_term_memory=runtime.get("short_term_memory") if isinstance(runtime.get("short_term_memory"), dict) else _build_short_term_memory(),
        execution_gateway=runtime.get("execution_gateway") if isinstance(runtime.get("execution_gateway"), dict) else {},
        hypotheses=list(runtime.get("hypotheses") or []),
        last_action=runtime.get("last_action") if isinstance(runtime.get("last_action"), dict) else {},
        last_outcome=runtime.get("last_outcome") if isinstance(runtime.get("last_outcome"), dict) else {},
        event_type=event_type,
        candidate_direction=candidate_direction,
        default_decision=default_decision,
    )
    reviewed_decision = policymod.review_agent_decision(
        default_decision=default_decision,
        candidate_decision=decision,
        confidence=float(runtime.get("confidence") or 0.0),
        fail_count=int(runtime.get("fail_count") or 0),
        risk_level=_strip_text(runtime.get("risk_level")),
        candidate_direction=_strip_text(candidate_direction or runtime.get("candidate_direction")),
        observation=observation,
    )
    reviewed_decision["engine"] = _strip_text(decision.get("engine")) or ("openclaw" if openclawmod.is_available() else "heuristic")
    reviewed_decision["model"] = _strip_text(decision.get("model") or _get_openclaw_model_name())
    reviewed_decision["agent_confidence"] = float(decision.get("agent_confidence") or 0.0)
    if isinstance(decision.get("tool_trace"), list):
        reviewed_decision["tool_trace"] = decision["tool_trace"]
    if isinstance(decision.get("runtime_state"), dict):
        reviewed_decision["runtime_state"] = decision["runtime_state"]
    if _strip_text(decision.get("protocol")):
        reviewed_decision["protocol"] = _strip_text(decision.get("protocol"))
    return _apply_agent_decision(runtime, reviewed_decision)


def _normalize_action_result(runtime: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    return execgateway.normalize_action_receipt(runtime, result if isinstance(result, dict) else {})


def _nav_payload(nav_state: dict[str, Any], status: str, text: str, observation: dict[str, Any] | None = None) -> dict[str, Any]:
    runtime = get_runtime(nav_state)
    explore_summary = {
        "goal_type": runtime.get("goal_type") or "",
        "goal_label": runtime.get("goal_label") or "",
        "phase": runtime.get("phase") or "idle",
        "confidence": round(float(runtime.get("confidence") or 0.0), 3),
        "next_action": _strip_text(runtime.get("last_action", {}).get("speech_text")),
        "candidate_direction": runtime.get("candidate_direction") or "",
        "fail_count": int(runtime.get("fail_count") or 0),
        "risk_level": runtime.get("risk_level") or "",
        "explored_directions": list(runtime.get("explored_directions") or []),
        "blocked_directions": list(runtime.get("blocked_directions") or []),
        "clues": list(runtime.get("clues") or [])[-4:],
        "last_observation": runtime.get("last_observation") or "",
    }
    payload = {
        "action": "speak",
        "text": text,
        "nav": {
            "status": status,
            "active": bool(nav_state.get("active")),
            "mode": "explore",
            "destination": runtime.get("goal_label") or runtime.get("goal_type") or "室内目标",
            "goal": runtime.get("goal"),
            "state_machine": {
                "current_state": runtime.get("current_state") or "idle",
                "current_state_label": STATE_LABELS.get(runtime.get("current_state") or "idle", "空闲"),
                "terminal": (runtime.get("current_state") or "") in TERMINAL_STATES,
            },
            "world_state": runtime.get("world_state"),
            "hypotheses": list(runtime.get("hypotheses") or []),
            "action_plan": runtime.get("last_action") or {},
            "execution_gateway": runtime.get("execution_gateway") or {},
            "outcome": runtime.get("last_outcome") or {},
            "observation_summary": observation or runtime.get("last_observation_structured") or {},
            "agent_runtime": runtime.get("agent_runtime") or {},
            "short_term_memory": runtime.get("short_term_memory") or _build_short_term_memory(),
            "explore": explore_summary,
        },
    }
    return payload


def start_exploration(nav_state: dict[str, Any], goal_type: str) -> dict[str, Any]:
    goal = build_goal(goal_type)
    runtime = build_runtime(goal_type)
    runtime["active"] = True
    runtime["goal"] = goal
    runtime["goal_type"] = goal["label"]
    runtime["goal_label"] = goal["label"]
    runtime["phase"] = "search_hint"
    runtime["current_state"] = "goal_parsed"
    action = _next_scan_action(runtime)
    _apply_agent_decision(runtime, {"phase": "search_hint", "action": action, "engine": "heuristic", "agent_confidence": 0.0})
    runtime["last_outcome"] = {
        "status": "continue",
        "reason": "goal_initialized",
        "should_replan": False,
        "should_escalate": False,
    }
    _remember_event(runtime, "goal", f"启动室内探索，目标是{goal['label']}")
    _remember_outcome(runtime, "continue", "goal_initialized")
    _sync_world_state(runtime, {"scene_type": "goal_bootstrap", "image_quality": "unknown"})
    nav_state.update(
        {
            "active": True,
            "stage": "exploring",
            "mode": "explore",
            "destination_query": goal["label"],
            "destination": {"name": goal["label"], "query": goal["label"], "source": "indoor_explore"},
            "route": {},
            "step_index": 0,
            "last_distance_to_dest": None,
            "last_prompt": runtime["last_prompt"],
            "exploration": runtime,
        }
    )
    text = f"好，我开始帮你找{goal['label']}。先进入主动探索模式。{runtime['last_prompt']}"
    return _nav_payload(nav_state, "exploring", text)


def handle_observation(nav_state: dict[str, Any], observation: dict[str, Any], transcript: str = "", lang: str = "zh-CN") -> dict[str, Any] | None:
    runtime = get_runtime(nav_state)
    if not bool(nav_state.get("active") and nav_state.get("mode") == "explore" and runtime.get("active")):
        return None
    goal_type = _strip_text(runtime.get("goal_type"))
    if not goal_type:
        return None
    structured = normalize_observation(observation, expected_goal=goal_type)
    runtime["last_observation_structured"] = structured
    runtime["last_observation"] = structured.get("summary") or ""
    observation_detail = _strip_text(structured.get("summary")) or _strip_text(structured.get("scene_type"))
    strongest_preview = _strongest_target_candidate(runtime, structured)
    if isinstance(strongest_preview, dict):
        observation_detail = observation_detail or f"{_strip_text(strongest_preview.get('label') or strongest_preview.get('goal_type'))}@{_strip_text(strongest_preview.get('direction_label'))}"
    preview_direction = _strip_text(strongest_preview.get("direction_label")) if isinstance(strongest_preview, dict) else ""
    preview_confidence = _round_confidence(strongest_preview.get("confidence")) if isinstance(strongest_preview, dict) else 0.0
    _remember_event(
        runtime,
        "observation",
        observation_detail or "收到新 observation",
        {
            "scene_type": _strip_text(structured.get("scene_type")),
            "risk": list(structured.get("risk") or [])[:2],
            "ocr_text": list(structured.get("ocr_text") or [])[:2],
            "candidate_direction": preview_direction,
            "direction": preview_direction,
            "confidence": preview_confidence,
        },
    )
    strongest = _strongest_target_candidate(runtime, structured)
    if strongest:
        buffer = runtime.get("observation_buffer") if isinstance(runtime.get("observation_buffer"), list) else []
        buffer.append(strongest)
        runtime["observation_buffer"] = buffer[-4:]
    consistency = _consistency_count(runtime, strongest)
    safety = policymod.assess_observation_safety(structured, observation)
    risk_items = safety["risk_items"]
    risk_text = safety["risk_text"]
    if safety["should_stop"]:
        blocked_direction = _direction_label(strongest.get("direction_label") if isinstance(strongest, dict) else "前方")
        runtime["risk_level"] = safety["risk_level"] or "danger"
        runtime["phase"] = "blocked_or_risk"
        runtime["current_state"] = "blocked_or_risk"
        runtime["blocked_directions"] = _append_unique(runtime.get("blocked_directions") or [], blocked_direction)
        action = {
            "action_type": "safety",
            "command": "stop_and_observe",
            "speech_text": "请先停下，不要继续前进。稍微后退半步，再把镜头转向更开阔的一侧。",
            "params": {"priority": "high"},
        }
        _set_action(runtime, action)
        runtime["last_outcome"] = {
            "status": "risk",
            "reason": risk_text or "detected_risk",
            "should_replan": False,
            "should_escalate": False,
        }
        _remember_outcome(runtime, "risk", runtime["last_outcome"]["reason"])
        _sync_world_state(runtime, structured)
        nav_state["stage"] = "exploring"
        text = f"{risk_text or '我检测到了前方风险'}。{runtime['last_prompt']}"
        return _nav_payload(nav_state, "risk", text, observation=structured)
    if isinstance(strongest, dict):
        direction_label = _direction_label(strongest.get("direction_label") or "")
        confidence = float(strongest.get("confidence") or 0.0)
        runtime["candidate_direction"] = direction_label
        runtime["risk_level"] = ""
        runtime["clues"] = _append_unique(
            runtime.get("clues") or [],
            f"{direction_label}出现{_strip_text(strongest.get('label') or goal_type)}线索",
        )
        runtime["hypotheses"] = [
            {
                "type": strongest.get("type") or GOAL_CODE_MAP.get(goal_type, "unknown"),
                "goal_type": goal_type,
                "direction": strongest.get("direction") or "front",
                "direction_label": direction_label,
                "confidence": policymod.merged_confidence(confidence, consistency),
            }
        ]
        runtime["confidence"] = policymod.merged_confidence(confidence, consistency)
        candidate_state = policymod.decide_candidate_state(
            runtime["confidence"],
            consistency,
            str(structured.get("scene_type") or ""),
            str(strongest.get("distance_level") or ""),
        )
        if candidate_state == "complete":
            runtime["phase"] = "complete"
            runtime["current_state"] = "complete"
            runtime["active"] = False
            nav_state["active"] = False
            nav_state["stage"] = "idle"
            action = {
                "action_type": "interaction",
                "command": "stop_navigation",
                "speech_text": f"已高置信确认{goal_type}就在{direction_label}，请按提示最后靠近并留意周围安全。",
                "params": {"confirm": True},
            }
            _set_action(runtime, action)
            runtime["last_outcome"] = {
                "status": "success",
                "reason": "target_confirmed",
                "should_replan": False,
                "should_escalate": False,
            }
            _remember_outcome(runtime, "success", runtime["last_outcome"]["reason"])
            _sync_world_state(runtime, structured)
            return _nav_payload(nav_state, "completed", runtime["last_prompt"], observation=structured)
        if candidate_state == "near_target_confirm":
            action = {
                "action_type": "move",
                "command": "approach_target",
                "speech_text": f"请朝{direction_label}靠近，并把镜头对准标识再确认一次。",
                "params": {"direction": strongest.get("direction") or "front"},
            }
            decision = _decide_with_openclaw(
                runtime,
                event_type="candidate_detected",
                observation=structured,
                default_phase="near_target_confirm",
                default_action=action,
                candidate_direction=direction_label,
            )
            if runtime.get("phase") not in {"search_hint", "inspect_candidate", "near_target_confirm", "replan", "escalate"}:
                runtime["phase"] = "near_target_confirm"
                runtime["current_state"] = "near_target_confirm"
            runtime["last_outcome"] = {
                "status": "continue",
                "reason": _strip_text(decision.get("reason")) or "high_confidence_candidate",
                "should_replan": False,
                "should_escalate": False,
            }
            _remember_outcome(runtime, "continue", runtime["last_outcome"]["reason"])
            _sync_world_state(runtime, structured)
            nav_state["stage"] = "exploring"
            text = f"我已经捕捉到{goal_type}线索，优先看{direction_label}。{runtime['last_prompt']}"
            return _nav_payload(nav_state, "candidate_found", text, observation=structured)
        action = {
            "action_type": "observe",
            "command": "inspect_candidate",
            "speech_text": f"{direction_label}可能有{goal_type}线索，请靠近后把镜头再抬高一点确认。",
            "params": {"direction": strongest.get("direction") or "front"},
        }
        decision = _decide_with_openclaw(
            runtime,
            event_type="candidate_detected",
            observation=structured,
            default_phase="inspect_candidate",
            default_action=action,
            candidate_direction=direction_label,
        )
        if runtime.get("phase") not in {"search_hint", "inspect_candidate", "near_target_confirm", "replan", "escalate"}:
            runtime["phase"] = "inspect_candidate"
            runtime["current_state"] = "inspect_candidate"
        runtime["last_outcome"] = {
            "status": "continue",
            "reason": _strip_text(decision.get("reason")) or "medium_confidence_candidate",
            "should_replan": False,
            "should_escalate": False,
        }
        _remember_outcome(runtime, "continue", runtime["last_outcome"]["reason"])
        _sync_world_state(runtime, structured)
        nav_state["stage"] = "exploring"
        return _nav_payload(nav_state, "candidate_found", runtime["last_prompt"], observation=structured)
    runtime["fail_count"] = int(runtime.get("fail_count") or 0) + 1
    runtime["confidence"] = 0.0
    runtime["candidate_direction"] = ""
    runtime["risk_level"] = ""
    _refresh_short_term_memory(runtime)
    fallback = _fallback_target(goal_type, int(runtime.get("fail_count") or 0))
    failure_state = policymod.decide_failure_state(int(runtime.get("fail_count") or 0))
    if failure_state == "escalate":
        action = {
            "action_type": "interaction",
            "command": "seek_human_help",
            "speech_text": f"我暂时还不能高置信带你到{goal_type}。建议优先寻找{fallback or '人工服务'}，或请附近工作人员协助。",
            "params": {"fallback_target": fallback or "人工服务"},
        }
        _decide_with_openclaw(
            runtime,
            event_type="low_confidence_failure",
            observation=structured,
            default_phase="escalate",
            default_action=action,
        )
        runtime["phase"] = "escalate"
        runtime["current_state"] = "escalate"
        runtime["active"] = False
        nav_state["active"] = False
        nav_state["stage"] = "idle"
        runtime["last_outcome"] = {
            "status": "escalate",
            "reason": "repeated_low_confidence",
            "should_replan": False,
            "should_escalate": True,
        }
        _remember_outcome(runtime, "escalate", runtime["last_outcome"]["reason"])
        runtime["world_state"]["fallback_target"] = fallback or "人工服务"
        _sync_world_state(runtime, structured)
        return _nav_payload(nav_state, "escalated", runtime["last_prompt"], observation=structured)
    if failure_state == "replan":
        default_phase, action, recovery_reason = _recovery_default_decision(
            runtime,
            goal_type=goal_type,
            fallback_target=fallback or "总导览图",
            current_action=runtime.get("last_action") if isinstance(runtime.get("last_action"), dict) else None,
            failure_status="replan",
            failure_reason="insufficient_evidence",
        )
        if _strip_text(action.get("command")) == "seek_human_help":
            default_phase = "replan"
            action = {
                "action_type": "observe",
                "command": "search_fallback_hint",
                "speech_text": f"我还没有拿到足够线索，下一轮先找{fallback or '总导览图'}或更高价值导视。",
                "params": {"fallback_target": fallback or "总导览图"},
            }
        if _strip_text(action.get("command")) == "search_fallback_hint" and not _strip_text(action.get("speech_text")):
            action["speech_text"] = f"我还没有拿到足够线索，下一轮先找{fallback or '总导览图'}或更高价值导视。"
        runtime["world_state"]["fallback_target"] = fallback or "总导览图"
        decision = _decide_with_openclaw(
            runtime,
            event_type="low_confidence_failure",
            observation=structured,
            default_phase=default_phase,
            default_action=action,
        )
        if runtime.get("phase") not in {"search_hint", "replan"}:
            runtime["phase"] = default_phase if default_phase in {"search_hint", "replan"} else "replan"
            runtime["current_state"] = runtime["phase"]
        runtime["last_outcome"] = {
            "status": "replan" if runtime.get("phase") == "replan" else "continue",
            "reason": _strip_text(decision.get("reason")) or recovery_reason or "insufficient_evidence",
            "should_replan": runtime.get("phase") == "replan",
            "should_escalate": False,
        }
        _remember_outcome(runtime, runtime["last_outcome"]["status"], runtime["last_outcome"]["reason"])
        _sync_world_state(runtime, structured)
        nav_state["stage"] = "exploring"
        payload_status = "replanned" if runtime.get("phase") == "replan" else "exploring"
        return _nav_payload(nav_state, payload_status, runtime["last_prompt"], observation=structured)
    default_phase, action, recovery_reason = _recovery_default_decision(
        runtime,
        goal_type=goal_type,
        fallback_target=fallback or "总导览图",
        current_action=runtime.get("last_action") if isinstance(runtime.get("last_action"), dict) else None,
        failure_status="replan",
        failure_reason="insufficient_evidence",
    )
    decision = _decide_with_openclaw(
        runtime,
        event_type="observation_no_clue",
        observation=structured,
        default_phase=default_phase,
        default_action=action,
    )
    if runtime.get("phase") not in {"search_hint", "replan"}:
        runtime["phase"] = default_phase if default_phase in {"search_hint", "replan"} else "search_hint"
        runtime["current_state"] = runtime["phase"]
    runtime["last_outcome"] = {
        "status": "continue",
        "reason": _strip_text(decision.get("reason")) or recovery_reason or "need_more_observation",
        "should_replan": runtime.get("phase") == "replan",
        "should_escalate": False,
    }
    _remember_outcome(runtime, "continue", runtime["last_outcome"]["reason"])
    _sync_world_state(runtime, structured)
    nav_state["stage"] = "exploring"
    prefix = "这一帧里还没有看到足够明确的目标线索。"
    if runtime["last_observation"]:
        prefix = f"我刚观察到：{runtime['last_observation']}。但还不能确认目标。"
    return _nav_payload(nav_state, "exploring", f"{prefix}{runtime['last_prompt']}", observation=structured)


def request_action(nav_state: dict[str, Any]) -> dict[str, Any] | None:
    runtime = get_runtime(nav_state)
    if not bool(nav_state.get("active") and nav_state.get("mode") == "explore" and runtime.get("active")):
        return None
    text = _strip_text(runtime.get("last_action", {}).get("speech_text")) or f"继续寻找{runtime.get('goal_label') or runtime.get('goal_type') or '目标'}。"
    return _nav_payload(nav_state, "action_requested", text)


def report_action_result(nav_state: dict[str, Any], result: dict[str, Any], lang: str = "zh-CN") -> dict[str, Any] | None:
    runtime = get_runtime(nav_state)
    if not bool(nav_state.get("active") and nav_state.get("mode") == "explore" and runtime.get("active")):
        return None
    outcome = _normalize_action_result(runtime, result)
    worldstatemod.apply_action_feedback(runtime, outcome)
    _remember_event(
        runtime,
        "receipt",
        f"{_strip_text(outcome.get('command'))}:{_strip_text(outcome.get('execution_status'))}",
        {
            "action_id": _strip_text(outcome.get("action_id")),
            "source": _strip_text(outcome.get("source")),
            "matched": bool(outcome.get("matched_pending_action")),
            "status": _strip_text(outcome.get("execution_status")),
            "auto_detected": bool(outcome.get("auto_detected")),
        },
    )
    success = bool(outcome.get("success"))
    note = _strip_text(outcome.get("note") or "")
    execution_status = _strip_text(outcome.get("execution_status") or "")
    if execution_status == "spoken":
        runtime["last_outcome"] = {
            "status": "awaiting_execution",
            "reason": note or "action_announced",
            "should_replan": False,
            "should_escalate": False,
        }
        _remember_outcome(runtime, "awaiting_execution", runtime["last_outcome"]["reason"])
        _sync_world_state(runtime, runtime.get("last_observation_structured") or {})
        text = note or "动作已播报，请按提示完成转向、靠近或观察后继续。"
        return _nav_payload(nav_state, "action_result", text)
    if success:
        if bool(outcome.get("target_confirmed")) and runtime.get("current_state") in {"near_target_confirm", "inspect_candidate"}:
            goal_type = _strip_text(runtime.get("goal_type"))
            direction = _strip_text(runtime.get("candidate_direction")) or "前方"
            runtime["phase"] = "complete"
            runtime["current_state"] = "complete"
            runtime["active"] = False
            nav_state["active"] = False
            nav_state["stage"] = "idle"
            action = {
                "action_type": "interaction",
                "command": "stop_navigation",
                "speech_text": f"已根据你的确认完成{goal_type}定位，目标就在{direction}附近，请注意安全靠近。",
                "params": {"confirm": True},
            }
            _set_action(runtime, action)
            runtime["last_outcome"] = {
                "status": "success",
                "reason": note or "user_confirmed_target",
                "should_replan": False,
                "should_escalate": False,
            }
            _remember_outcome(runtime, "success", runtime["last_outcome"]["reason"])
            _sync_world_state(runtime, runtime.get("last_observation_structured") or {})
            return _nav_payload(nav_state, "completed", runtime["last_prompt"])
        action = runtime.get("last_action") if isinstance(runtime.get("last_action"), dict) and runtime.get("last_action") else {
            "action_type": "observe",
            "command": "inspect_candidate",
            "speech_text": "请继续观察前方线索。",
            "params": {},
        }
        decision = _decide_with_openclaw(
            runtime,
            event_type="action_feedback_success",
            observation=runtime.get("last_observation_structured") if isinstance(runtime.get("last_observation_structured"), dict) else {},
            default_phase="move_and_verify",
            default_action=action,
            candidate_direction=_strip_text(runtime.get("candidate_direction")),
        )
        if runtime.get("phase") not in {"move_and_verify", "search_hint", "inspect_candidate", "near_target_confirm", "replan"}:
            runtime["current_state"] = "move_and_verify"
            runtime["phase"] = "move_and_verify"
        runtime["last_outcome"] = {
            "status": "continue",
            "reason": note or _strip_text(decision.get("reason")) or execution_status or "action_executed",
            "should_replan": False,
            "should_escalate": False,
        }
        _remember_outcome(runtime, "continue", runtime["last_outcome"]["reason"])
        if note:
            runtime["clues"] = _append_unique(runtime.get("clues") or [], note)
        text = note or "动作执行完成，请继续观察前方线索。"
    else:
        runtime["fail_count"] = int(runtime.get("fail_count") or 0) + 1
        _refresh_short_term_memory(runtime)
        fallback = _fallback_target(_strip_text(runtime.get("goal_type")), int(runtime.get("fail_count") or 0))
        runtime["world_state"]["fallback_target"] = fallback or ""
        failure_state = policymod.decide_failure_state(int(runtime.get("fail_count") or 0))
        if failure_state == "escalate":
            runtime["active"] = False
            nav_state["active"] = False
            nav_state["stage"] = "idle"
            action = {
                "action_type": "interaction",
                "command": "seek_human_help",
                "speech_text": f"当前动作连续失败，我建议优先寻找{fallback or '人工服务'}，或向附近工作人员求助。",
                "params": {"fallback_target": fallback or "人工服务"},
            }
            _decide_with_openclaw(
                runtime,
                event_type="action_feedback_failure",
                observation=runtime.get("last_observation_structured") if isinstance(runtime.get("last_observation_structured"), dict) else {},
                default_phase="escalate",
                default_action=action,
            )
            runtime["current_state"] = "escalate"
            runtime["phase"] = "escalate"
            runtime["last_outcome"] = {
                "status": "escalate",
                "reason": note or execution_status or "action_failed",
                "should_replan": False,
                "should_escalate": True,
            }
            _remember_outcome(runtime, "escalate", runtime["last_outcome"]["reason"])
        else:
            default_phase, action, recovery_reason = _recovery_default_decision(
                runtime,
                goal_type=_strip_text(runtime.get("goal_type")),
                fallback_target=fallback or "总导览图",
                current_action=runtime.get("last_action") if isinstance(runtime.get("last_action"), dict) else None,
                failure_status="replan",
                failure_reason=note or execution_status or "action_failed",
            )
            if _strip_text(action.get("command")) == "seek_human_help":
                default_phase = "replan"
                action = {
                    "action_type": "observe",
                    "command": "search_fallback_hint",
                    "speech_text": f"当前动作未产生有效线索，下一轮改为优先找{fallback or '总导览图'}。",
                    "params": {"fallback_target": fallback or "总导览图"},
                }
            if _strip_text(action.get("command")) == "search_fallback_hint" and not _strip_text(action.get("speech_text")):
                action["speech_text"] = f"当前动作未产生有效线索，下一轮改为优先找{fallback or '总导览图'}。"
            decision = _decide_with_openclaw(
                runtime,
                event_type="action_feedback_failure",
                observation=runtime.get("last_observation_structured") if isinstance(runtime.get("last_observation_structured"), dict) else {},
                default_phase=default_phase,
                default_action=action,
            )
            if runtime.get("phase") not in {"search_hint", "replan"}:
                runtime["phase"] = default_phase if default_phase in {"search_hint", "replan"} else "replan"
                runtime["current_state"] = runtime["phase"]
            runtime["last_outcome"] = {
                "status": "replan" if runtime.get("phase") == "replan" else "continue",
                "reason": note or _strip_text(decision.get("reason")) or recovery_reason or execution_status or "action_failed",
                "should_replan": runtime.get("phase") == "replan",
                "should_escalate": False,
            }
            _remember_outcome(runtime, runtime["last_outcome"]["status"], runtime["last_outcome"]["reason"])
            nav_state["stage"] = "exploring"
        text = runtime["last_prompt"]
    _sync_world_state(runtime, runtime.get("last_observation_structured") or {})
    return _nav_payload(nav_state, "action_result", text)
