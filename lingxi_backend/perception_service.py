from __future__ import annotations

from typing import Any

from .task_service import GOAL_CODE_MAP, GOAL_HINT_TOKENS, clean_text
from .vision import analyze_frame_async


def direction_label(raw: str) -> str:
    value = clean_text(raw)
    lowered = value.lower()
    if value in {"左前方", "左侧"} or lowered in {"left", "left_front"}:
        return "左前方"
    if value in {"右前方", "右侧"} or lowered in {"right", "right_front"}:
        return "右前方"
    if value in {"上方"} or lowered in {"up", "up_front", "top"}:
        return "上方"
    if value in {"后方"} or lowered in {"back", "rear"}:
        return "后方"
    if value in {"前方", "正前方"} or lowered in {"front", "forward", "center"}:
        return "前方"
    if "左" in value:
        return "左前方"
    if "右" in value:
        return "右前方"
    if "上" in value:
        return "上方"
    if "后" in value:
        return "后方"
    return "前方"


def direction_code(label: str) -> str:
    mapping = {
        "左前方": "left_front",
        "右前方": "right_front",
        "上方": "up_front",
        "后方": "back",
        "前方": "front",
    }
    return mapping.get(direction_label(label), "front")


def distance_level(raw: Any) -> str:
    value = clean_text(raw).lower()
    if value in {"near", "close", "近", "nearby"}:
        return "near"
    if value in {"far", "远"}:
        return "far"
    return "mid"


def scene_type_from_observation(observation: dict[str, Any]) -> str:
    if not isinstance(observation, dict):
        return "unknown"
    hazard_level = clean_text(observation.get("hazard_level")).lower()
    if hazard_level == "danger":
        return "risk_avoidance"
    candidates = observation.get("goal_candidates")
    if isinstance(candidates, list) and candidates:
        return "wayfinding_sign"
    detections = observation.get("detections")
    if isinstance(detections, list) and any(clean_text(item.get("class")) == "门" for item in detections if isinstance(item, dict)):
        return "near_target_confirmation"
    return "general_search"


def image_quality_from_observation(observation: dict[str, Any]) -> str:
    if not isinstance(observation, dict):
        return "unknown"
    if observation.get("need_retake"):
        return "poor"
    if clean_text(observation.get("retake_instruction")):
        return "fair"
    return "good"


def extract_ocr_text(observation: dict[str, Any]) -> list[str]:
    if not isinstance(observation, dict):
        return []
    if isinstance(observation.get("ocr_text"), list):
        return [clean_text(item) for item in observation.get("ocr_text") if clean_text(item)]
    vision = clean_text(observation.get("vision"))
    if not vision:
        return []
    matches: list[str] = []
    for goal_tokens in GOAL_HINT_TOKENS.values():
        for token in goal_tokens:
            if token in vision:
                matches.append(token)
    deduped: list[str] = []
    for token in matches:
        if token and token not in deduped:
            deduped.append(token)
    return deduped[:6]


def normalize_exploration_observation(observation: dict[str, Any], expected_goal: str = "") -> dict[str, Any]:
    raw = observation if isinstance(observation, dict) else {}
    ocr_text = extract_ocr_text(raw)
    candidates: list[dict[str, Any]] = []
    goal_candidates = raw.get("goal_candidates")
    if isinstance(goal_candidates, list):
        for item in goal_candidates[:8]:
            if not isinstance(item, dict):
                continue
            goal_type = clean_text(item.get("goal_type") or item.get("type"))
            label = clean_text(item.get("label") or goal_type)
            current_direction = direction_label(item.get("direction") or "")
            confidence = round(max(0.0, min(0.99, float(item.get("confidence") or 0.0))), 3)
            candidates.append(
                {
                    "type": GOAL_CODE_MAP.get(goal_type or expected_goal, "unknown"),
                    "goal_type": goal_type or expected_goal,
                    "label": label or goal_type or expected_goal,
                    "direction": direction_code(current_direction),
                    "direction_label": current_direction,
                    "distance_level": distance_level(item.get("distance_level") or ""),
                    "confidence": confidence,
                }
            )
    if expected_goal:
        for token in GOAL_HINT_TOKENS.get(expected_goal, ()):
            if token in ocr_text and not any(item.get("goal_type") == expected_goal for item in candidates):
                candidates.append(
                    {
                        "type": GOAL_CODE_MAP.get(expected_goal, "unknown"),
                        "goal_type": expected_goal,
                        "label": token,
                        "direction": "front",
                        "direction_label": "前方",
                        "distance_level": "mid",
                        "confidence": 0.88,
                    }
                )
    risk_tags = raw.get("risk_tags") if isinstance(raw.get("risk_tags"), list) else []
    risk = [clean_text(tag) for tag in risk_tags if clean_text(tag)]
    alert = clean_text(raw.get("alert"))
    if alert and alert not in risk:
        risk.append(alert)
    return {
        "scene_type": scene_type_from_observation(raw),
        "candidates": candidates[:6],
        "ocr_text": ocr_text[:6],
        "risk": risk[:6],
        "image_quality": image_quality_from_observation(raw),
        "summary": clean_text(raw.get("vision")),
    }


def format_exploration_observation(observation: dict[str, Any]) -> dict[str, Any]:
    obj = observation if isinstance(observation, dict) else {}
    goal_candidates = obj.get("goal_candidates", []) if isinstance(obj.get("goal_candidates"), list) else []
    risk_tags = obj.get("risk_tags", []) if isinstance(obj.get("risk_tags"), list) else []
    scene_type = obj.get("scene_type", "")
    if not scene_type:
        if any(str(tag) in {"stairs", "immediate_hazard"} for tag in risk_tags):
            scene_type = "risk_avoidance"
        elif goal_candidates:
            scene_type = "wayfinding_sign"
        else:
            scene_type = "general_search"
    candidates = obj.get("candidates", []) if isinstance(obj.get("candidates"), list) else []
    if not candidates and goal_candidates:
        candidates = goal_candidates
    ocr_text = obj.get("ocr_text", []) if isinstance(obj.get("ocr_text"), list) else []
    if not ocr_text and goal_candidates:
        ocr_text = [str(item.get("label") or "").strip() for item in goal_candidates if isinstance(item, dict)]
    return {
        "vision": obj.get("vision", ""),
        "hazard_level": obj.get("hazard_level", ""),
        "alert": obj.get("alert", ""),
        "goal_candidates": goal_candidates,
        "candidates": candidates,
        "scene_type": scene_type,
        "ocr_text": ocr_text,
        "risk_tags": risk_tags,
        "detections": obj.get("detections", []),
        "direction": obj.get("direction", {}),
        "image_quality": obj.get("image_quality", ""),
    }


async def analyze_exploration_image(img: bytes) -> dict[str, Any]:
    return await analyze_frame_async(img, task="explore")
