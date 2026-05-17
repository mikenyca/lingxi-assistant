from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from typing import Any

from .shared import _compact_text, _deepseek_available, _get_openclaw_model_name, deepseek_call, try_parse_json_object

ALLOWED_PHASES = {
    "search_hint",
    "inspect_candidate",
    "near_target_confirm",
    "move_and_verify",
    "replan",
    "escalate",
    "complete",
}
ALLOWED_COMMANDS = {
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
MAX_AGENT_STEPS = 4
MAX_TOOL_CALLS = 3
MAX_OBSERVATION_READS = 2
OPENCLAW_PROTOCOL_VERSION = "app-contained-v1"
OPENCLAW_NATIVE_BACKEND = "native_openclaw_sdk"
OPENCLAW_EMBEDDED_BACKEND = "embedded_openclaw_loop"


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    executor_type: str

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": dict(self.input_schema),
            "executor_type": self.executor_type,
        }


TOOL_SPECS = [
    ToolSpec("read_goal", "读取结构化 Goal，只读。", {}, "reader"),
    ToolSpec("read_world_state", "读取当前 WorldState，只读。", {}, "reader"),
    ToolSpec("read_observation", "读取当前 Observation 和 candidate_direction，只读。", {}, "reader"),
    ToolSpec("read_short_term_memory", "读取短时记忆 summary、trend、failure pattern，只读。", {}, "reader"),
    ToolSpec("read_execution_context", "读取 execution_gateway、last_action、last_outcome，只读。", {}, "reader"),
    ToolSpec("read_hypotheses", "读取候选假设列表，只读。", {}, "reader"),
    ToolSpec("use_default_decision", "读取当前默认兜底决策，只读。", {}, "reader"),
    ToolSpec(
        "request_execution_action",
        "请求应用通过 Execution Gateway 下发一个动作。",
        {
            "phase": "search_hint|inspect_candidate|near_target_confirm|move_and_verify|replan|escalate|complete",
            "action_type": "observe|move|interaction|safety",
            "command": "raise_camera|turn_left|turn_right|approach_forward|inspect_candidate|approach_target|search_fallback_hint|seek_human_help|stop_navigation",
            "speech_text": "string",
            "params": "object",
            "reason": "string",
            "confidence": "number",
        },
        "proposal",
    ),
    ToolSpec(
        "request_replan",
        "请求应用进入 replan，并通过 Execution Gateway 下发 search_fallback_hint。",
        {"speech_text": "string", "fallback_target": "string", "reason": "string", "confidence": "number"},
        "proposal",
    ),
    ToolSpec(
        "request_escalate",
        "请求应用进入 escalate，并通过 Execution Gateway 下发 seek_human_help。",
        {"speech_text": "string", "fallback_target": "string", "reason": "string", "confidence": "number"},
        "proposal",
    ),
]


def is_available() -> bool:
    return _native_agent_available() or _embedded_agent_available()


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _safe_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return "{}"


def _native_agent_id() -> str:
    return (os.environ.get("OPENCLAW_AGENT_ID") or os.environ.get("OPENCLAW_NATIVE_AGENT_ID") or "indoor-exploration").strip()


def _native_session_prefix() -> str:
    return (os.environ.get("OPENCLAW_SESSION_PREFIX") or "lingxi-explore").strip()


def _load_native_sdk() -> tuple[Any, Any] | tuple[None, None]:
    try:
        from openclaw_sdk import OpenClawClient  # type: ignore

        return OpenClawClient, None
    except Exception as exc:
        return None, exc


def _native_agent_available() -> bool:
    client_cls, _ = _load_native_sdk()
    return client_cls is not None


def _embedded_agent_available() -> bool:
    return _deepseek_available()


async def _native_execute_async(prompt: str, *, session_name: str) -> str:
    client_cls, _ = _load_native_sdk()
    if client_cls is None:
        return ""
    async with client_cls.connect() as client:
        agent = client.get_agent(_native_agent_id(), session_name=session_name or "main")
        result = await agent.execute(prompt)
        return str(getattr(result, "content", "") or "")


def _native_execute(prompt: str, *, session_name: str) -> str:
    try:
        return asyncio.run(_native_execute_async(prompt, session_name=session_name))
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(_native_execute_async(prompt, session_name=session_name))
        finally:
            loop.close()


def get_tool_specs() -> list[dict[str, Any]]:
    return [item.to_public_dict() for item in TOOL_SPECS]


class ToolExecutor:
    def __init__(self, context: dict[str, Any]):
        self.context = context if isinstance(context, dict) else {}
        self.default_decision = self.context.get("default_decision") if isinstance(self.context.get("default_decision"), dict) else {}
        self.default_action = self.default_decision.get("action") if isinstance(self.default_decision.get("action"), dict) else {}

    def execute(self, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = arguments if isinstance(arguments, dict) else {}
        if tool_name == "read_goal":
            return {"goal": self.context.get("goal")}
        if tool_name == "read_world_state":
            return {"world_state": self.context.get("world_state")}
        if tool_name == "read_observation":
            return {"observation": self.context.get("observation"), "candidate_direction": self.context.get("candidate_direction")}
        if tool_name == "read_short_term_memory":
            return {"short_term_memory": self.context.get("short_term_memory")}
        if tool_name == "read_execution_context":
            return {
                "execution_gateway": self.context.get("execution_gateway"),
                "last_action": self.context.get("last_action"),
                "last_outcome": self.context.get("last_outcome"),
            }
        if tool_name == "read_hypotheses":
            return {"hypotheses": self.context.get("hypotheses")}
        if tool_name == "use_default_decision":
            return {"default_decision": self.default_decision}
        if tool_name == "request_execution_action":
            phase = _clean_text(args.get("phase") or self.default_decision.get("phase") or "search_hint")
            if phase not in ALLOWED_PHASES:
                phase = _clean_text(self.default_decision.get("phase") or "search_hint")
            action = _sanitize_action(self.default_action, args)
            if not _clean_text(action.get("speech_text")):
                action["speech_text"] = _clean_text(self.default_action.get("speech_text"))
            return {
                "proposal": {
                    "phase": phase,
                    "action": action,
                    "reason": _compact_text(_clean_text(args.get("reason")), 160),
                    "confidence": round(float(args.get("confidence") or 0.0), 3),
                }
            }
        if tool_name == "request_replan":
            fallback_target = _clean_text(args.get("fallback_target") or "总导览图")
            return {
                "proposal": {
                    "phase": "replan",
                    "action": {
                        "action_type": "observe",
                        "command": "search_fallback_hint",
                        "speech_text": _clean_text(args.get("speech_text")) or f"下一轮先找{fallback_target}。",
                        "params": {"fallback_target": fallback_target},
                    },
                    "reason": _compact_text(_clean_text(args.get("reason")), 160),
                    "confidence": round(float(args.get("confidence") or 0.0), 3),
                }
            }
        if tool_name == "request_escalate":
            fallback_target = _clean_text(args.get("fallback_target") or "人工服务")
            return {
                "proposal": {
                    "phase": "escalate",
                    "action": {
                        "action_type": "interaction",
                        "command": "seek_human_help",
                        "speech_text": _clean_text(args.get("speech_text")) or f"建议优先寻找{fallback_target}。",
                        "params": {"fallback_target": fallback_target},
                    },
                    "reason": _compact_text(_clean_text(args.get("reason")), 160),
                    "confidence": round(float(args.get("confidence") or 0.0), 3),
                }
            }
        return {"error": f"unknown_tool:{tool_name}"}


def _tool_context(
    *,
    goal: dict[str, Any],
    world_state: dict[str, Any],
    observation: dict[str, Any],
    short_term_memory: dict[str, Any],
    execution_gateway: dict[str, Any],
    hypotheses: list[dict[str, Any]],
    last_action: dict[str, Any],
    last_outcome: dict[str, Any],
    event_type: str,
    candidate_direction: str,
    default_decision: dict[str, Any],
) -> dict[str, Any]:
    return {
        "goal": goal if isinstance(goal, dict) else {},
        "world_state": world_state if isinstance(world_state, dict) else {},
        "observation": observation if isinstance(observation, dict) else {},
        "short_term_memory": short_term_memory if isinstance(short_term_memory, dict) else {},
        "execution_gateway": execution_gateway if isinstance(execution_gateway, dict) else {},
        "hypotheses": list(hypotheses or []),
        "last_action": last_action if isinstance(last_action, dict) else {},
        "last_outcome": last_outcome if isinstance(last_outcome, dict) else {},
        "event_type": _clean_text(event_type),
        "candidate_direction": _clean_text(candidate_direction),
        "default_decision": default_decision if isinstance(default_decision, dict) else {},
    }


def _prompt_header(context: dict[str, Any]) -> str:
    return (
        "任务：你是应用内受控 OpenClaw 代理，只能通过工具协议读取上下文并请求动作。\n"
        "强约束：\n"
        "- 你不能直接修改状态机、WorldState、Execution Gateway。\n"
        "- 你不能发明新工具，不能发明新 command。\n"
        "- 你只能输出 JSON object，不要输出解释。\n"
        "- 优先先读工具，再请求动作；最多执行一个最终请求工具。\n"
        "- 如果证据不足，请使用 use_default_decision 或 request_execution_action 请求保守动作。\n"
        "- request_execution_action / request_replan / request_escalate 的结果只是应用侧 proposal，真正执行仍由应用完成。\n"
        "- 你必须关注 short_term_memory 中的 observation_trend、receipt_history、failure_pattern，尤其是 competition_strength、switch_threshold_hint、recovery_suggestion、recovery_priority。\n"
        "输出格式二选一：\n"
        "{\"kind\":\"tool_call\",\"tool\":\"tool_name\",\"arguments\":{...}}\n"
        "{\"kind\":\"final\",\"phase\":\"...\",\"action\":{\"action_type\":\"...\",\"command\":\"...\",\"speech_text\":\"...\",\"params\":{}},\"reason\":\"...\",\"confidence\":0.0}\n"
        f"event_type={_safe_json(context.get('event_type'))}\n"
        f"native_agent_id={_safe_json(_native_agent_id())}\n"
        f"candidate_direction={_safe_json(context.get('candidate_direction'))}\n"
        f"available_tools={_safe_json(get_tool_specs())}\n"
        f"runtime_budget={_safe_json({'max_steps': MAX_AGENT_STEPS, 'max_tool_calls': MAX_TOOL_CALLS, 'max_observation_reads': MAX_OBSERVATION_READS})}"
    )


def _sanitize_action(default_action: dict[str, Any], candidate_action: dict[str, Any] | None) -> dict[str, Any]:
    action = dict(default_action or {})
    payload = candidate_action if isinstance(candidate_action, dict) else {}
    command = _clean_text(payload.get("command"))
    if command not in ALLOWED_COMMANDS:
        return action
    action.update({key: value for key, value in payload.items() if value not in (None, "")})
    return action


def _sanitize_decision(default_decision: dict[str, Any], agent_decision: dict[str, Any] | None) -> dict[str, Any]:
    decision = dict(default_decision or {})
    candidate = agent_decision if isinstance(agent_decision, dict) else {}
    decision["model"] = _get_openclaw_model_name()
    suggested_phase = _clean_text(candidate.get("phase") or "")
    if suggested_phase in ALLOWED_PHASES:
        decision["phase"] = suggested_phase
    decision["action"] = _sanitize_action(decision.get("action") if isinstance(decision.get("action"), dict) else {}, candidate.get("action"))
    reason = _clean_text(candidate.get("reason") or "")
    if reason:
        decision["reason"] = _compact_text(reason, 160)
    try:
        decision["agent_confidence"] = round(float(candidate.get("confidence") or 0.0), 3)
    except Exception:
        decision["agent_confidence"] = 0.0
    decision["engine"] = "openclaw"
    return decision


def _tool_prompt(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    payload = {
        "role": "user",
        "content": "继续。若还缺信息，请调用一个工具；若信息已足够，请输出 final 或请求动作工具。",
    }
    return [*messages, payload]


def _build_final_decision(default_decision: dict[str, Any], payload: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
    decision = _sanitize_decision(default_decision, payload)
    decision["protocol"] = OPENCLAW_PROTOCOL_VERSION
    decision["tool_trace"] = trace
    return decision


def _trace_summary(trace: list[dict[str, Any]]) -> dict[str, Any]:
    steps = len(trace)
    tool_calls = [item for item in trace if item.get("kind") == "tool_call"]
    observation_reads = [item for item in tool_calls if _clean_text(item.get("tool")) == "read_observation"]
    tool_names = [_clean_text(item.get("tool")) for item in tool_calls if _clean_text(item.get("tool"))]
    last_entry = trace[-1] if trace else {}
    status = _clean_text(last_entry.get("kind")) or "not_started"
    if status == "final":
        status = "final"
    elif status == "tool_call":
        status = "proposal_generated" if isinstance((last_entry.get("result") or {}).get("proposal"), dict) else "tool_context_read"
    elif status.startswith("unknown_kind"):
        status = "invalid_kind"
    elif status == "invalid_json":
        status = "invalid_json"
    return {
        "status": status,
        "steps_used": steps,
        "tool_calls_used": len(tool_calls),
        "observation_reads_used": len(observation_reads),
        "tools_used": tool_names,
        "last_tool": tool_names[-1] if tool_names else "",
        "remaining_steps": max(0, MAX_AGENT_STEPS - steps),
        "remaining_tool_calls": max(0, MAX_TOOL_CALLS - len(tool_calls)),
        "remaining_observation_reads": max(0, MAX_OBSERVATION_READS - len(observation_reads)),
    }


def _step_history(trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for item in trace:
        step_kind = _clean_text(item.get("kind"))
        entry = {
            "step": int(item.get("step") or 0),
            "kind": step_kind,
            "tool": _clean_text(item.get("tool")),
            "status": "proposal" if isinstance((item.get("result") or {}).get("proposal"), dict) else step_kind,
        }
        if _clean_text(item.get("tool")):
            entry["summary"] = f"{entry['tool']}:{entry['status']}"
        else:
            entry["summary"] = entry["status"]
        history.append(entry)
    return history


def _runtime_state(trace: list[dict[str, Any]], fallback_reason: str = "", model_available: bool = True, final_decision_source: str = "") -> dict[str, Any]:
    summary = _trace_summary(trace)
    return {
        "protocol": OPENCLAW_PROTOCOL_VERSION,
        "model_available": bool(model_available),
        "status": "heuristic_fallback" if _clean_text(fallback_reason) else summary["status"],
        "fallback_reason": _clean_text(fallback_reason),
        "final_decision_source": _clean_text(final_decision_source) or ("default_fallback" if _clean_text(fallback_reason) else "openclaw_final"),
        "step_budget": {
            "max_steps": MAX_AGENT_STEPS,
            "used_steps": summary["steps_used"],
            "remaining_steps": summary["remaining_steps"],
        },
        "tool_budget": {
            "max_tool_calls": MAX_TOOL_CALLS,
            "used_tool_calls": summary["tool_calls_used"],
            "remaining_tool_calls": summary["remaining_tool_calls"],
        },
        "observation_budget": {
            "max_observation_reads": MAX_OBSERVATION_READS,
            "used_observation_reads": summary["observation_reads_used"],
            "remaining_observation_reads": summary["remaining_observation_reads"],
        },
        "tools_used": summary["tools_used"],
        "last_tool": summary["last_tool"],
        "step_history": _step_history(trace),
    }


def _native_prompt(context: dict[str, Any]) -> str:
    return (
        "You are the native OpenClaw agent for indoor exploration. "
        "You must stay within the application boundary. "
        "Do not directly modify state. "
        "Use only the provided typed tools and output a JSON object.\n"
        "JSON schema:\n"
        "{\"kind\":\"tool_call\",\"tool\":\"tool_name\",\"arguments\":{...}} or "
        "{\"kind\":\"final\",\"phase\":\"...\",\"action\":{\"action_type\":\"...\",\"command\":\"...\",\"speech_text\":\"...\",\"params\":{}},\"reason\":\"...\",\"confidence\":0.0}\n"
        f"context={_safe_json(context)}\n"
        f"available_tools={_safe_json(get_tool_specs())}\n"
        f"budget={_safe_json({'max_steps': MAX_AGENT_STEPS, 'max_tool_calls': MAX_TOOL_CALLS, 'max_observation_reads': MAX_OBSERVATION_READS})}"
    )


def _native_session_name(context: dict[str, Any]) -> str:
    goal = context.get("goal") if isinstance(context.get("goal"), dict) else {}
    goal_code = _clean_text(goal.get("type") or goal.get("label") or "goal").replace(" ", "_")
    event_code = _clean_text(context.get("event_type") or "event").replace(" ", "_")
    return f"{_native_session_prefix()}-{goal_code}-{event_code}"


def _messages_to_native_query(messages: list[dict[str, str]], context: dict[str, Any]) -> str:
    lines = [_native_prompt(context), "", "Conversation turns:"]
    for item in messages:
        role = _clean_text(item.get("role")).upper() or "USER"
        content = str(item.get("content") or "")
        lines.append(f"[{role}]")
        lines.append(content)
    return "\n".join(lines)


def _agent_turn(messages: list[dict[str, str]], context: dict[str, Any]) -> tuple[str, str, str]:
    session_name = _native_session_name(context)
    if _native_agent_available():
        try:
            raw = _native_execute(_messages_to_native_query(messages, context), session_name=session_name)
            if _clean_text(raw):
                return raw, OPENCLAW_NATIVE_BACKEND, session_name
        except Exception:
            pass
    try:
        raw = deepseek_call(
            messages,
            model=_get_openclaw_model_name(),
            temperature=0.1,
            top_p=0.8,
            max_tokens=500,
            timeout=25,
        )
    except Exception:
        raw = ""
    return raw, OPENCLAW_EMBEDDED_BACKEND, session_name


def decide_exploration_action(
    *,
    goal: dict[str, Any],
    world_state: dict[str, Any],
    observation: dict[str, Any],
    short_term_memory: dict[str, Any],
    execution_gateway: dict[str, Any],
    hypotheses: list[dict[str, Any]],
    last_action: dict[str, Any],
    last_outcome: dict[str, Any],
    event_type: str,
    candidate_direction: str,
    default_decision: dict[str, Any],
) -> dict[str, Any]:
    if not is_available():
        fallback = dict(default_decision or {})
        fallback["engine"] = "heuristic"
        fallback["agent_confidence"] = 0.0
        fallback["protocol"] = OPENCLAW_PROTOCOL_VERSION
        fallback["tool_trace"] = []
        fallback["runtime_state"] = _runtime_state([], "model_unavailable", model_available=False, final_decision_source="heuristic_model_unavailable")
        return fallback

    context = _tool_context(
        goal=goal,
        world_state=world_state,
        observation=observation,
        short_term_memory=short_term_memory,
        execution_gateway=execution_gateway,
        hypotheses=hypotheses,
        last_action=last_action,
        last_outcome=last_outcome,
        event_type=event_type,
        candidate_direction=candidate_direction,
        default_decision=default_decision,
    )
    executor = ToolExecutor(context)
    messages = [{"role": "system", "content": _prompt_header(context)}]
    trace: list[dict[str, Any]] = []
    final_payload: dict[str, Any] | None = None
    fallback_reason = ""
    final_decision_source = ""
    backend_used = OPENCLAW_EMBEDDED_BACKEND
    session_name = _native_session_name(context)

    for step in range(MAX_AGENT_STEPS):
        if step == 0:
            messages.append(
                {
                    "role": "user",
                    "content": "先决定是否需要读取工具上下文；如果信息已足够，也可以直接请求动作工具。",
                }
            )
        else:
            messages = _tool_prompt(messages)
        raw, backend_used, session_name = _agent_turn(messages, context)
        obj = try_parse_json_object(raw) if isinstance(raw, str) else None
        if not isinstance(obj, dict):
            trace.append({"step": step + 1, "kind": "invalid_json"})
            fallback_reason = "invalid_json"
            break
        kind = _clean_text(obj.get("kind"))
        if kind == "tool_call":
            tool_name = _clean_text(obj.get("tool"))
            arguments = obj.get("arguments") if isinstance(obj.get("arguments"), dict) else {}
            current_tool_calls = [item for item in trace if item.get("kind") == "tool_call"]
            observation_reads = [item for item in current_tool_calls if _clean_text(item.get("tool")) == "read_observation"]
            if len(current_tool_calls) >= MAX_TOOL_CALLS:
                fallback_reason = "tool_budget_exhausted"
                trace.append({"step": step + 1, "kind": "tool_budget_exhausted", "tool": tool_name})
                break
            if tool_name == "read_observation" and len(observation_reads) >= MAX_OBSERVATION_READS:
                fallback_reason = "observation_budget_exhausted"
                trace.append({"step": step + 1, "kind": "observation_budget_exhausted", "tool": tool_name})
                break
            result = executor.execute(tool_name, arguments)
            trace.append({"step": step + 1, "kind": "tool_call", "tool": tool_name, "arguments": arguments, "result": result})
            messages.append({"role": "assistant", "content": _safe_json(obj)})
            messages.append({"role": "user", "content": f"tool_result={_safe_json(result)}"})
            proposal = result.get("proposal") if isinstance(result.get("proposal"), dict) else None
            if proposal:
                final_payload = proposal
                final_decision_source = f"tool:{tool_name}"
                break
            continue
        if kind == "final":
            final_payload = obj
            trace.append({"step": step + 1, "kind": "final"})
            final_decision_source = "openclaw_final"
            break
        trace.append({"step": step + 1, "kind": f"unknown_kind:{kind or 'empty'}"})
        fallback_reason = "invalid_response_kind"
        break

    if not isinstance(final_payload, dict):
        final_payload = dict(default_decision or {})
        final_payload.setdefault("reason", fallback_reason or "openclaw_unavailable_or_invalid_response")
        final_decision_source = final_decision_source or "default_fallback"
    decision = _build_final_decision(default_decision, final_payload, trace)
    decision["runtime_state"] = _runtime_state(trace, fallback_reason, model_available=True, final_decision_source=final_decision_source)
    decision["backend"] = backend_used
    decision["native_agent_id"] = _native_agent_id() if backend_used == OPENCLAW_NATIVE_BACKEND else ""
    decision["session_name"] = session_name
    return decision
