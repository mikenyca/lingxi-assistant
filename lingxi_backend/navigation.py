from __future__ import annotations

import math
import os
import re
import time
import json
import urllib.parse
import urllib.request
from threading import Lock
from typing import Any

from . import exploration as exploremod

AMAP_BASE = "https://restapi.amap.com"
WAKE_WORDS = ("开启导航模块",)
DEFAULT_NEARBY_MAP = {
    "医院": "医院",
    "门诊": "医院",
    "诊所": "诊所",
    "地铁": "地铁站",
    "地铁站": "地铁站",
    "公交站": "公交车站",
    "车站": "火车站",
    "火车站": "火车站",
    "超市": "超市",
    "便利店": "便利店",
    "商店": "商店",
    "商场": "商场",
    "药店": "药店",
    "厕所": "公共厕所",
    "公厕": "公共厕所",
}
NAV_VERBS = (
    "带我去",
    "帮我去",
    "导航到",
    "导航去",
    "导航至",
    "前往",
    "去往",
    "去到",
    "去",
    "到",
    "我要去",
    "我想去",
    "请带我去",
    "请导航到",
)
FOLLOWUP_NEXT = ("下一步", "继续", "下一条", "下一句", "下一段", "接下来", "后面呢")
FOLLOWUP_REPEAT = ("重复", "再说一遍", "重说", "再播一遍", "说话呀", "说话啊", "继续说", "再说一下", "怎么走", "后来我该怎么走", "接下来怎么走", "后面怎么走")
FOLLOWUP_REPLAN = ("重新规划", "重算", "重新导航", "重新来", "重来")
FOLLOWUP_STOP = (
    "结束导航",
    "退出导航",
    "停止导航",
    "别导了",
    "取消导航",
    "结束步行导航",
    "退出步行导航",
    "停止步行导航",
    "结束出行导航",
    "退出出行导航",
    "停止出行导航",
    "结束探索",
    "退出探索",
    "停止探索",
    "结束探索模式",
    "退出探索模式",
    "停止探索模式",
    "结束自主探索模式",
    "退出自主探索模式",
    "停止自主探索模式",
)
QUESTION_WORDS = ("天气", "几点", "新闻", "笑话", "介绍", "解释", "为什么", "什么", "怎么", "能不能", "可以吗")
EXPLORE_CONTINUE_WORDS = ("继续探索", "继续找", "继续寻找", "继续观察", "重新找", "再找找")
PLACE_TOKENS = (
    "路",
    "街",
    "巷",
    "村",
    "站",
    "广场",
    "公园",
    "医院",
    "学校",
    "大学",
    "商场",
    "超市",
    "药店",
    "酒店",
    "大厦",
    "中心",
    "小区",
    "机场",
    "火车站",
    "地铁站",
    "体育馆",
    "图书馆",
    "银行",
    "厕所",
    "公厕",
    "入口",
    "出口",
    "门口",
    "桥",
    "隧道",
)
INDOOR_GOAL_ALIASES = dict(exploremod.INDOOR_GOAL_ALIASES)
INDOOR_EXPLORE_GOALS = set(exploremod.INDOOR_EXPLORE_GOALS)
EXPLORE_SCAN_SEQUENCE = (
    ("forward", "请向前直走一小段，我会观察正前方的通道和门。"),
    ("left", "请往左转，观察左侧是否有走廊、门洞或开阔空间。"),
    ("right", "请往右转，观察右侧是否有走廊、门洞或开阔空间。"),
    ("forward", "请继续沿着当前通道前进，注意脚下和前方障碍。"),
)
GOAL_OBSERVATION_HINTS = {
    "厕所": ("厕所", "卫生间", "洗手间", "公厕", "wc", "WC"),
    "服务台": ("服务台", "咨询台", "前台", "导诊台"),
    "电梯": ("电梯", "升降机"),
    "出口": ("出口", "安全出口", "出入口"),
}

_RUNTIME_LOCK = Lock()
_RUNTIME_STATE: dict[str, Any] = {
    "initialized": False,
    "startup_count": 0,
    "shutdown_count": 0,
    "amap_key_configured": False,
    "last_init_at": 0.0,
    "last_shutdown_at": 0.0,
    "last_init_error": "",
}
_CACHE_LOCK = Lock()
_CACHE_TTL_SEC = 20.0
_NAV_CACHE: dict[str, dict[str, Any]] = {}


def _nav_key() -> str | None:
    for name in ("AMAP_WEB_API_KEY", "AMAP_WEB_KEY", "AMAP_KEY", "AMAP_API_KEY"):
        value = os.environ.get(name)
        if value:
            value = value.strip().strip('"').strip("'")
            if value:
                return value
    return None


def has_amap_key() -> bool:
    return _nav_key() is not None


def get_runtime_status() -> dict[str, Any]:
    with _RUNTIME_LOCK:
        status = dict(_RUNTIME_STATE)
    status["wake_words"] = list(WAKE_WORDS)
    return status


def initialize_navigation(key: str | None = None) -> dict[str, Any]:
    api_key = _strip_text(key or _nav_key() or "")
    with _RUNTIME_LOCK:
        _RUNTIME_STATE["initialized"] = True
        _RUNTIME_STATE["startup_count"] = int(_RUNTIME_STATE.get("startup_count") or 0) + 1
        _RUNTIME_STATE["amap_key_configured"] = bool(api_key)
        _RUNTIME_STATE["last_init_at"] = time.time()
        _RUNTIME_STATE["last_init_error"] = ""
    return get_runtime_status()


def shutdown_navigation() -> dict[str, Any]:
    with _RUNTIME_LOCK:
        _RUNTIME_STATE["initialized"] = False
        _RUNTIME_STATE["shutdown_count"] = int(_RUNTIME_STATE.get("shutdown_count") or 0) + 1
        _RUNTIME_STATE["last_shutdown_at"] = time.time()
    return get_runtime_status()


def ensure_navigation_ready(key: str | None = None) -> dict[str, Any]:
    status = get_runtime_status()
    if status.get("initialized"):
        return status
    return initialize_navigation(key=key)


def _strip_text(text: str) -> str:
    value = re.sub(r"\s+", " ", (text or "")).strip()
    value = value.strip(" ，,。！？!?；;：:\t\r\n")
    return value


def _has_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _to_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return float(value)
    except Exception:
        return None


def _geo_pair(lat: Any, lon: Any) -> tuple[float, float] | None:
    la = _to_float(lat)
    lo = _to_float(lon)
    if la is None or lo is None:
        return None
    if abs(la) < 0.01 and abs(lo) < 0.01:
        return None
    return la, lo


def _request_json(url: str, timeout: int = 10) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "Lingxi/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except Exception:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _cache_get(key: str):
    now = time.time()
    with _CACHE_LOCK:
        item = _NAV_CACHE.get(key)
        if not isinstance(item, dict):
            return None
        if now > float(item.get("expires_at") or 0.0):
            _NAV_CACHE.pop(key, None)
            return None
        return item.get("value")


def _cache_set(key: str, value: Any, ttl: float = _CACHE_TTL_SEC):
    with _CACHE_LOCK:
        _NAV_CACHE[key] = {"value": value, "expires_at": time.time() + max(1.0, float(ttl))}


def _cache_key(prefix: str, *parts: Any) -> str:
    normalized = [prefix]
    for part in parts:
        if isinstance(part, float):
            normalized.append(f"{part:.5f}")
        else:
            normalized.append(_strip_text(str(part)))
    return "|".join(normalized)


def contains_wake_word(text: str) -> bool:
    value = _strip_text(text)
    return any(word in value for word in WAKE_WORDS)


def remove_wake_word(text: str) -> str:
    value = _strip_text(text)
    for word in WAKE_WORDS:
        value = value.replace(word, " ")
    return _strip_text(value)


def _remove_nav_prefix(text: str) -> str:
    value = _strip_text(text)
    for prefix in NAV_VERBS:
        if value.startswith(prefix):
            value = _strip_text(value[len(prefix):])
            break
    value = re.sub(r"^(?:请|麻烦|帮我|我想|我需要|我准备|现在|直接|马上|立刻|赶紧)?", "", value)
    value = _strip_text(value)
    return value


def is_followup_next(text: str) -> bool:
    value = _strip_text(text)
    return any(token in value for token in FOLLOWUP_NEXT)


def is_followup_repeat(text: str) -> bool:
    value = _strip_text(text)
    return any(token in value for token in FOLLOWUP_REPEAT)


def is_followup_replan(text: str) -> bool:
    value = _strip_text(text)
    return any(token in value for token in FOLLOWUP_REPLAN)


def is_followup_stop(text: str) -> bool:
    value = _strip_text(text)
    return any(token in value for token in FOLLOWUP_STOP)


def _is_valid_nearby_candidate(raw: str) -> bool:
    value = _strip_text(raw)
    if not value:
        return False
    blocked_tokens = ("热点", "新闻", "时事", "热搜", "天气", "气温", "温度", "时间", "日期", "星期", "礼拜", "头条", "要闻")
    if any(token in value for token in blocked_tokens):
        return False
    if any(token in value for token in QUESTION_WORDS):
        return False
    if value in DEFAULT_NEARBY_MAP:
        return True
    if len(value) <= 3 and re.search(r"[\u4e00-\u9fff]", value):
        return True
    if any(token in value for token in PLACE_TOKENS):
        return True
    if re.search(r"[0-9]", value):
        return True
    return False


def extract_nearby_keyword(text: str) -> str | None:
    value = _strip_text(text)
    if _is_valid_nearby_candidate(value) and value in DEFAULT_NEARBY_MAP:
        return DEFAULT_NEARBY_MAP[value]
    m = re.search(r"(?:最近|附近)(?:的)?([^，。！？!?；;: ]{1,8})", value)
    if m:
        raw = _strip_text(m.group(1))
        if _is_valid_nearby_candidate(raw):
            return DEFAULT_NEARBY_MAP.get(raw, raw)
    m = re.search(r"(?:最近|附近|找|去找|带我找|帮我找)([^，。！？!?；;: ]{1,8})", value)
    if m:
        raw = _strip_text(m.group(1))
        if _is_valid_nearby_candidate(raw):
            return DEFAULT_NEARBY_MAP.get(raw, raw)
    return None


def extract_destination(text: str) -> str | None:
    value = _strip_text(text)
    value = remove_wake_word(value)
    value = _remove_nav_prefix(value)
    value = re.sub(r"^(?:到|去|前往|导航到|导航去|导航至|带我去|帮我去|我要去|我想去|请带我去|请导航到)\s*", "", value)
    value = _strip_text(value)
    if not value:
        return None
    if value in DEFAULT_NEARBY_MAP:
        return None
    return value


def _looks_like_place_text(text: str) -> bool:
    value = _strip_text(text)
    if not value:
        return False
    if len(value) <= 3 and re.search(r"[\u4e00-\u9fff]", value):
        return True
    if any(token in value for token in PLACE_TOKENS):
        return True
    if re.search(r"[0-9]", value):
        return True
    return False


def _parse_location(location: str) -> tuple[float | None, float | None]:
    value = _strip_text(location)
    if not value or "," not in value:
        return None, None
    first, second = value.split(",", 1)
    lon = _to_float(first)
    lat = _to_float(second)
    if lon is None or lat is None:
        return None, None
    return lat, lon


def _fmt_distance(meters: float | int | None) -> str:
    value = _to_float(meters)
    if value is None or value < 0:
        return "未知距离"
    if value >= 1000:
        return f"{value / 1000:.1f}公里"
    return f"{int(round(value))}米"


def _fmt_duration(seconds: float | int | None) -> str:
    value = _to_float(seconds)
    if value is None or value < 0:
        return "未知时间"
    minutes = max(1, int(round(value / 60)))
    if minutes >= 60:
        hours = minutes // 60
        rem = minutes % 60
        return f"{hours}小时{rem}分钟" if rem else f"{hours}小时"
    return f"{minutes}分钟"


def _clean_instruction(text: str) -> str:
    value = _strip_text(text)
    value = value.replace(";", "，")
    value = value.replace("；", "，")
    value = re.sub(r"\s*，\s*", "，", value)
    value = re.sub(r"\s+", "", value)
    return value


def _build_state() -> dict[str, Any]:
    return {
        "active": False,
        "stage": "idle",
        "mode": "route",
        "destination_query": "",
        "origin_query": "",
        "origin": {},
        "destination": {},
        "route": {},
        "step_index": 0,
        "last_distance_to_dest": None,
        "updated_at": 0.0,
        "last_prompt": "",
        "exploration": _build_exploration_state(),
    }


def _build_exploration_state(goal_type: str = "") -> dict[str, Any]:
    return exploremod.build_runtime(_strip_text(goal_type))


def _get_exploration_state(state: dict[str, Any]) -> dict[str, Any]:
    return exploremod.get_runtime(state)


def is_exploration_active(session: dict[str, Any]) -> bool:
    state = _get_state(session)
    return exploremod.is_active(state)


def _extract_indoor_goal(text: str) -> str | None:
    return exploremod.extract_goal(_strip_text(text))


def _is_indoor_exploration_request(text: str) -> bool:
    return exploremod.is_exploration_request(_strip_text(text))


def _is_explore_mode_command(text: str) -> bool:
    value = _strip_text(text)
    if not value:
        return False
    return any(token in value for token in ("自主探索模式", "探索模式", "室内探索模式", "开始探索", "开启探索"))


def _observation_text(observation: dict[str, Any]) -> str:
    if not isinstance(observation, dict):
        return ""
    parts: list[str] = []
    vision = _strip_text(str(observation.get("vision") or ""))
    if vision:
        parts.append(vision)
    goal_candidates = observation.get("goal_candidates") if isinstance(observation.get("goal_candidates"), list) else []
    for item in goal_candidates[:3]:
        if not isinstance(item, dict):
            continue
        label = _strip_text(str(item.get("label") or item.get("type") or ""))
        direction = _strip_text(str(item.get("direction") or ""))
        if label and direction:
            parts.append(f"{direction}{label}")
        elif label:
            parts.append(label)
    detections = observation.get("detections") if isinstance(observation.get("detections"), list) else []
    names = []
    for det in detections[:6]:
        if not isinstance(det, dict):
            continue
        name = _strip_text(str(det.get("class") or ""))
        if name:
            names.append(name)
    if names:
        parts.append("检测到" + "、".join(names))
    return _strip_text("，".join(part for part in parts if part))


def _direction_from_text(text: str) -> str:
    value = _strip_text(text)
    if not value:
        return ""
    if "左" in value:
        return "左前方"
    if "右" in value:
        return "右前方"
    if "上" in value:
        return "上方"
    if "前" in value:
        return "前方"
    if "后" in value:
        return "后方"
    return ""


def _append_unique_text(items: list[Any], value: str, limit: int = 6) -> list[str]:
    current = [str(item) for item in items if _has_text(item)]
    clean = _strip_text(value)
    if clean and clean not in current:
        current.append(clean)
    return current[-max(1, int(limit)) :]


def _next_exploration_action(explore: dict[str, Any]) -> str:
    index = int(explore.get("scan_index") or 0)
    label, prompt = EXPLORE_SCAN_SEQUENCE[index % len(EXPLORE_SCAN_SEQUENCE)]
    explore["scan_index"] = (index + 1) % len(EXPLORE_SCAN_SEQUENCE)
    explore["last_action"] = prompt
    explore["explored_directions"] = _append_unique_text(
        explore.get("explored_directions") if isinstance(explore.get("explored_directions"), list) else [],
        label,
    )
    return prompt


def _exploration_risk(observation: dict[str, Any]) -> tuple[str, str]:
    if not isinstance(observation, dict):
        return "", ""
    hazard_level = _strip_text(str(observation.get("hazard_level") or "")).lower()
    risk_tags = observation.get("risk_tags") if isinstance(observation.get("risk_tags"), list) else []
    tags = [str(tag).strip().lower() for tag in risk_tags if _has_text(tag)]
    if hazard_level == "danger":
        alert = _strip_text(str(observation.get("alert") or ""))
        return "danger", alert or "前方存在风险，请先停下并重新观察。"
    if "stairs" in tags:
        return "danger", "我看到了楼梯风险，请先停下，不要继续前进。"
    if "crowded" in tags:
        return "caution", "前方人流较密集，请先放慢速度并保持观察。"
    return "", ""


def _goal_clue(goal_type: str, observation: dict[str, Any]) -> dict[str, Any]:
    text = _observation_text(observation)
    direction = _direction_from_text(text)
    lowered = text.lower()
    goal_candidates = observation.get("goal_candidates") if isinstance(observation.get("goal_candidates"), list) else []
    for item in goal_candidates:
        if not isinstance(item, dict):
            continue
        item_goal = _strip_text(str(item.get("goal_type") or item.get("type") or ""))
        if item_goal == goal_type:
            item_direction = _strip_text(str(item.get("direction") or "")) or direction
            confidence = max(0.55, min(0.98, float(item.get("confidence") or 0.0)))
            label = _strip_text(str(item.get("label") or goal_type))
            return {
                "matched": True,
                "confidence": confidence,
                "direction": item_direction,
                "description": f"{item_direction or '前方'}出现{label}线索",
            }
    for token in GOAL_OBSERVATION_HINTS.get(goal_type, ()):
        if token.lower() in lowered:
            return {
                "matched": True,
                "confidence": 0.92,
                "direction": direction,
                "description": f"{direction or '前方'}出现“{token}”线索",
            }
    detections = observation.get("detections") if isinstance(observation.get("detections"), list) else []
    names = {_strip_text(str(item.get("class") or "")) for item in detections if isinstance(item, dict)}
    if goal_type == "出口" and "门" in names:
        return {"matched": True, "confidence": 0.62, "direction": direction or "前方", "description": "前方疑似有出口门体"}
    if goal_type == "电梯" and "门" in names:
        return {"matched": True, "confidence": 0.58, "direction": direction or "前方", "description": "前方有成组门体，疑似电梯区域"}
    if goal_type in {"厕所", "服务台"} and "门" in names:
        return {"matched": False, "confidence": 0.35, "direction": direction or "前方", "description": "前方存在门体，但目标仍未确认"}
    return {"matched": False, "confidence": 0.0, "direction": direction, "description": ""}


def _exploration_nav_meta(state: dict[str, Any], status: str) -> dict[str, Any]:
    return (exploremod.request_action(state) or {"nav": {"status": status, "mode": "explore"}}).get("nav", {})


def _make_exploration_payload(state: dict[str, Any], status: str, text: str) -> dict[str, Any]:
    payload = exploremod.request_action(state)
    if not isinstance(payload, dict):
        return {"action": "speak", "text": text, "nav": {"status": status, "mode": "explore"}}
    payload["text"] = text
    payload["nav"]["status"] = status
    return payload


def _start_indoor_exploration(session: dict[str, Any], state: dict[str, Any], goal_type: str) -> dict[str, Any]:
    payload = exploremod.start_exploration(state, _strip_text(goal_type) or "目标")
    _save_state(session, state)
    return payload


def handle_exploration_observation(session: dict[str, Any], observation: dict[str, Any], transcript: str = "", lang: str = "zh-CN") -> dict[str, Any] | None:
    state = _get_state(session)
    payload = exploremod.handle_observation(state, observation, transcript=transcript, lang=lang)
    _save_state(session, state)
    return payload


def request_exploration_action(session: dict[str, Any]) -> dict[str, Any] | None:
    state = _get_state(session)
    payload = exploremod.request_action(state)
    _save_state(session, state)
    return payload


def report_exploration_action_result(session: dict[str, Any], result: dict[str, Any], lang: str = "zh-CN") -> dict[str, Any] | None:
    state = _get_state(session)
    payload = exploremod.report_action_result(state, result, lang=lang)
    _save_state(session, state)
    return payload


def _get_state(session: dict[str, Any]) -> dict[str, Any]:
    state = session.get("navigation")
    if not isinstance(state, dict):
        state = _build_state()
        session["navigation"] = state
    else:
        for key, value in _build_state().items():
            state.setdefault(key, value)
    state["updated_at"] = time.time()
    return state


def _save_state(session: dict[str, Any], state: dict[str, Any]) -> None:
    state["updated_at"] = time.time()
    session["navigation"] = state


def _clear_state(session: dict[str, Any]) -> None:
    session["navigation"] = _build_state()


def _extract_city_from_regeo(data: dict[str, Any]) -> str:
    regeocode = data.get("regeocode") if isinstance(data.get("regeocode"), dict) else {}
    component = regeocode.get("addressComponent") if isinstance(regeocode.get("addressComponent"), dict) else {}
    city = _strip_text(str(component.get("city") or component.get("province") or ""))
    return city


def reverse_geocode(lat: float, lon: float, key: str | None = None) -> dict[str, Any] | None:
    api_key = key or _nav_key()
    if not api_key:
        return None
    cache_key = _cache_key("regeo", lat, lon)
    cached = _cache_get(cache_key)
    if isinstance(cached, dict):
        return dict(cached)
    url = AMAP_BASE + "/v3/geocode/regeo?" + urllib.parse.urlencode(
        {
            "location": f"{lon},{lat}",
            "key": api_key,
            "extensions": "base",
            "radius": 1000,
            "roadlevel": 0,
        },
        encoding="utf-8",
    )
    data = _request_json(url, timeout=10)
    regeocode = data.get("regeocode") if isinstance(data.get("regeocode"), dict) else {}
    address = _strip_text(str(regeocode.get("formatted_address") or ""))
    component = regeocode.get("addressComponent") if isinstance(regeocode.get("addressComponent"), dict) else {}
    pois = regeocode.get("pois") if isinstance(regeocode.get("pois"), list) else []
    result = {
        "address": address,
        "city": _extract_city_from_regeo(data),
        "pois": pois,
        "raw": data,
        "component": component,
    }
    _cache_set(cache_key, result, ttl=15.0)
    return result


def geocode_address(address: str, city: str | None = None, key: str | None = None) -> dict[str, Any] | None:
    api_key = key or _nav_key()
    target = _strip_text(address)
    if not api_key or not target:
        return None
    cache_key = _cache_key("geo", target, city or "")
    cached = _cache_get(cache_key)
    if isinstance(cached, dict):
        return dict(cached)
    params = {
        "address": target,
        "key": api_key,
    }
    if city:
        params["city"] = _strip_text(city)
    url = AMAP_BASE + "/v3/geocode/geo?" + urllib.parse.urlencode(params, encoding="utf-8")
    data = _request_json(url, timeout=10)
    geocodes = data.get("geocodes") if isinstance(data.get("geocodes"), list) else []
    if not geocodes:
        return None
    first = geocodes[0] if isinstance(geocodes[0], dict) else {}
    location = _strip_text(str(first.get("location") or ""))
    lat, lon = _parse_location(location)
    if lat is None or lon is None:
        return None
    result = {
        "name": _strip_text(str(first.get("formatted_address") or target)),
        "address": _strip_text(str(first.get("formatted_address") or target)),
        "city": _strip_text(str(first.get("city") or city or "")),
        "district": _strip_text(str(first.get("district") or "")),
        "location": {"lat": lat, "lon": lon},
        "raw": first,
    }
    _cache_set(cache_key, result, ttl=60.0)
    return result


def search_place_text(keyword: str, city: str | None = None, limit: int = 5, key: str | None = None) -> list[dict[str, Any]]:
    api_key = key or _nav_key()
    target = _strip_text(keyword)
    if not api_key or not target:
        return []
    cache_key = _cache_key("place_text", target, city or "", limit)
    cached = _cache_get(cache_key)
    if isinstance(cached, list):
        return list(cached)
    params = {
        "key": api_key,
        "keywords": target,
        "offset": max(1, min(10, int(limit))),
        "page": 1,
        "extensions": "base",
    }
    if city:
        params["city"] = _strip_text(city)
    url = AMAP_BASE + "/v3/place/text?" + urllib.parse.urlencode(params, encoding="utf-8")
    data = _request_json(url, timeout=10)
    pois = data.get("pois") if isinstance(data.get("pois"), list) else []
    items: list[dict[str, Any]] = []
    for item in pois[: max(1, min(10, int(limit)))]:
        if not isinstance(item, dict):
            continue
        lat, lon = _parse_location(str(item.get("location") or ""))
        if lat is None or lon is None:
            continue
        items.append(
            {
                "name": _strip_text(str(item.get("name") or target)),
                "address": _strip_text(str(item.get("address") or target)),
                "city": _strip_text(str(item.get("cityname") or city or "")),
                "district": _strip_text(str(item.get("adname") or "")),
                "location": {"lat": lat, "lon": lon},
                "raw": item,
            }
        )
    _cache_set(cache_key, items, ttl=30.0)
    return items


def _normalize_destination_query(text: str) -> str:
    value = extract_destination(text) or _strip_text(text)
    value = re.sub(r"^(?:那个|这个|我要去|我想去|帮我去|带我去|去一下|去一趟)\s*", "", value)
    value = re.sub(r"(?:啊|呀|呢|吧|嘛|哦|噢|哈)+$", "", value)
    return _strip_text(value)


def search_nearby_places(lat: float, lon: float, keyword: str, radius: int = 3000, limit: int = 6, key: str | None = None) -> list[dict[str, Any]]:
    api_key = key or _nav_key()
    target = _strip_text(keyword)
    if not api_key or not target:
        return []
    cache_key = _cache_key("nearby", lat, lon, target, radius, limit)
    cached = _cache_get(cache_key)
    if isinstance(cached, list):
        return list(cached)
    url = AMAP_BASE + "/v3/place/around?" + urllib.parse.urlencode(
        {
            "key": api_key,
            "location": f"{lon},{lat}",
            "keywords": target,
            "radius": max(500, int(radius)),
            "sortrule": "distance",
            "offset": max(1, min(20, int(limit))),
            "page": 1,
            "extensions": "base",
        },
        encoding="utf-8",
    )
    data = _request_json(url, timeout=10)
    pois = data.get("pois") if isinstance(data.get("pois"), list) else []
    items: list[dict[str, Any]] = []
    for item in pois[: max(1, min(10, int(limit)))]:
        if not isinstance(item, dict):
            continue
        location = _strip_text(str(item.get("location") or ""))
        item_lat, item_lon = _parse_location(location)
        items.append(
            {
                "name": _strip_text(str(item.get("name") or "")),
                "address": _strip_text(str(item.get("address") or "")),
                "distance_m": _to_float(item.get("distance")),
                "lat": item_lat,
                "lon": item_lon,
                "type": _strip_text(str(item.get("type") or "")),
                "tel": _strip_text(str(item.get("tel") or "")),
                "raw": item,
            }
        )
    items.sort(key=lambda x: float(x.get("distance_m") or 10**9))
    _cache_set(cache_key, items, ttl=20.0)
    return items


def walking_route(origin_lat: float, origin_lon: float, destination_lat: float, destination_lon: float, key: str | None = None) -> dict[str, Any] | None:
    api_key = key or _nav_key()
    if not api_key:
        return None
    cache_key = _cache_key("walk", origin_lat, origin_lon, destination_lat, destination_lon)
    cached = _cache_get(cache_key)
    if isinstance(cached, dict):
        return dict(cached)
    url = AMAP_BASE + "/v3/direction/walking?" + urllib.parse.urlencode(
        {
            "origin": f"{origin_lon},{origin_lat}",
            "destination": f"{destination_lon},{destination_lat}",
            "key": api_key,
            "extensions": "all",
        },
        encoding="utf-8",
    )
    data = _request_json(url, timeout=12)
    route = data.get("route") if isinstance(data.get("route"), dict) else {}
    paths = route.get("paths") if isinstance(route.get("paths"), list) else []
    if not paths:
        return None
    path = paths[0] if isinstance(paths[0], dict) else {}
    steps_raw = path.get("steps") if isinstance(path.get("steps"), list) else []
    steps: list[dict[str, Any]] = []
    for idx, item in enumerate(steps_raw):
        if not isinstance(item, dict):
            continue
        instruction = _clean_instruction(str(item.get("instruction") or item.get("assistant_action") or ""))
        if not instruction:
            continue
        steps.append(
            {
                "index": idx,
                "instruction": instruction,
                "distance_m": _to_float(item.get("distance")) or 0.0,
                "duration_s": _to_float(item.get("duration")) or 0.0,
                "polyline": _strip_text(str(item.get("polyline") or "")),
                "assistant_action": _strip_text(str(item.get("assistant_action") or "")),
                "road": _strip_text(str(item.get("road") or "")),
                "raw": item,
            }
        )
    if not steps:
        return None
    result = {
        "distance_m": _to_float(path.get("distance")) or 0.0,
        "duration_s": _to_float(path.get("duration")) or 0.0,
        "steps": steps,
        "origin": {"lat": origin_lat, "lon": origin_lon},
        "destination": {"lat": destination_lat, "lon": destination_lon},
        "raw": data,
    }
    _cache_set(cache_key, result, ttl=20.0)
    return result


def _route_speech(route: dict[str, Any], destination_name: str) -> str:
    steps = route.get("steps") if isinstance(route.get("steps"), list) else []
    summary = [
        f"已开始步行导航，终点是{destination_name}。",
        f"全程约{_fmt_distance(route.get('distance_m'))}，预计{_fmt_duration(route.get('duration_s'))}。",
    ]
    if steps:
        first = steps[0] if isinstance(steps[0], dict) else {}
        first_text = _strip_text(str(first.get("instruction") or ""))
        if first_text:
            summary.append(f"先走第一步：{first_text}。")
    summary.append("你可以继续说下一步、重复，或者重新规划。")
    return "".join(summary)


def _current_destination_name(destination: dict[str, Any], fallback: str = "目的地") -> str:
    if not isinstance(destination, dict):
        return fallback
    for key in ("name", "address", "query"):
        value = _strip_text(str(destination.get(key) or ""))
        if value:
            return value
    return fallback


def _polyline_to_points(polyline: str) -> list[dict[str, float]]:
    points: list[dict[str, float]] = []
    for item in str(polyline or "").split(";"):
        raw = item.strip()
        if not raw or "," not in raw:
            continue
        lon_text, lat_text = raw.split(",", 1)
        lat = _to_float(lat_text)
        lon = _to_float(lon_text)
        if lat is None or lon is None:
            continue
        if points:
            prev = points[-1]
            if abs(prev["lat"] - lat) < 1e-7 and abs(prev["lon"] - lon) < 1e-7:
                continue
        points.append({"lat": lat, "lon": lon})
        if len(points) >= 240:
            break
    return points


def _route_preview_points(route: dict[str, Any]) -> list[dict[str, float]]:
    steps = route.get("steps") if isinstance(route.get("steps"), list) else []
    points: list[dict[str, float]] = []
    for step in steps[:20]:
        if not isinstance(step, dict):
            continue
        for point in _polyline_to_points(str(step.get("polyline") or "")):
            if points:
                prev = points[-1]
                if abs(prev["lat"] - point["lat"]) < 1e-7 and abs(prev["lon"] - point["lon"]) < 1e-7:
                    continue
            points.append(point)
            if len(points) >= 240:
                return points
    return points


def _turn_hint_from_instruction(text: str) -> str:
    value = _strip_text(text)
    if not value:
        return "straight"
    if "掉头" in value:
        return "uturn"
    if "左后方" in value:
        return "left_back"
    if "右后方" in value:
        return "right_back"
    if "左转" in value or "靠左" in value or "向左" in value:
        return "left"
    if "右转" in value or "靠右" in value or "向右" in value:
        return "right"
    if "直行" in value or "继续" in value or "前行" in value or "向前" in value:
        return "straight"
    if "到达" in value:
        return "arrive"
    return "straight"


def _nav_payload_meta(state: dict[str, Any], status: str) -> dict[str, Any]:
    route = state.get("route") if isinstance(state.get("route"), dict) else {}
    destination = state.get("destination") if isinstance(state.get("destination"), dict) else {}
    steps = route.get("steps") if isinstance(route.get("steps"), list) else []
    step_index = int(state.get("step_index") or 0)
    step_index = max(0, min(step_index, max(len(steps) - 1, 0)))
    current_step = steps[step_index] if steps and isinstance(steps[step_index], dict) else {}
    current_instruction = _strip_text(str(current_step.get("instruction") or ""))
    current_road = _strip_text(str(current_step.get("road") or ""))
    last_distance = _to_float(state.get("last_distance_to_dest"))
    remaining_distance = last_distance if last_distance is not None else (_to_float(route.get("distance_m")) or 0.0)
    return {
        "status": status,
        "active": bool(state.get("active")),
        "mode": state.get("mode") or "route",
        "step_index": step_index,
        "steps_total": len(steps),
        "destination": _current_destination_name(destination),
        "distance_m": route.get("distance_m"),
        "duration_s": route.get("duration_s"),
        "remaining_distance_m": remaining_distance,
        "current_instruction": current_instruction,
        "current_road": current_road,
        "turn_hint": _turn_hint_from_instruction(current_instruction),
        "is_replanned": status == "replanned",
        "route_points": _route_preview_points(route),
        "origin_point": route.get("origin") if isinstance(route.get("origin"), dict) else {},
        "destination_point": route.get("destination") if isinstance(route.get("destination"), dict) else {},
        "steps": steps[:8],
    }


def _make_nav_payload(state: dict[str, Any], status: str, text: str) -> dict[str, Any]:
    return {
        "action": "speak",
        "text": text,
        "nav": _nav_payload_meta(state, status),
    }


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def _resolve_origin(session: dict[str, Any], lat: Any, lon: Any, origin_text: str | None = None, key: str | None = None) -> dict[str, Any] | None:
    pair = _geo_pair(lat, lon)
    if pair is not None:
        la, lo = pair
        reverse = reverse_geocode(la, lo, key=key)
        city = reverse.get("city") if isinstance(reverse, dict) else ""
        return {
            "lat": la,
            "lon": lo,
            "name": (reverse or {}).get("address") if isinstance(reverse, dict) else "",
            "city": city,
            "source": "geo",
        }
    text = _strip_text(origin_text or "")
    if not text:
        return None
    city = ""
    nav_state = session.get("navigation") if isinstance(session.get("navigation"), dict) else {}
    if isinstance(nav_state, dict):
        origin_state = nav_state.get("origin") if isinstance(nav_state.get("origin"), dict) else {}
        origin_city = origin_state.get("city") if isinstance(origin_state.get("city"), str) else ""
        if origin_city.strip():
            city = origin_city.strip()
    geo = geocode_address(text, city=city, key=key)
    if not geo:
        return None
    loc = geo.get("location") if isinstance(geo.get("location"), dict) else {}
    la = _to_float(loc.get("lat"))
    lo = _to_float(loc.get("lon"))
    if la is None or lo is None:
        return None
    return {
        "lat": la,
        "lon": lo,
        "name": geo.get("name") or text,
        "city": geo.get("city") or city,
        "source": "voice",
    }


def _resolve_destination(query: str, origin_city: str | None = None, key: str | None = None) -> dict[str, Any] | None:
    clean_query = _normalize_destination_query(query)
    geo = geocode_address(clean_query, city=origin_city, key=key)
    if not geo and origin_city:
        geo = geocode_address(clean_query, key=key)
    if not geo:
        places = search_place_text(clean_query, city=origin_city, key=key)
        geo = places[0] if places else None
    if not geo:
        return None
    loc = geo.get("location") if isinstance(geo.get("location"), dict) else {}
    la = _to_float(loc.get("lat"))
    lo = _to_float(loc.get("lon"))
    if la is None or lo is None:
        return None
    return {
        "lat": la,
        "lon": lo,
        "name": geo.get("name") or clean_query,
        "address": geo.get("address") or clean_query,
        "city": geo.get("city") or origin_city or "",
        "source": "geocode",
        "query": clean_query,
    }


def _start_route_navigation(session: dict[str, Any], state: dict[str, Any], origin: dict[str, Any], destination: dict[str, Any], key: str | None = None) -> dict[str, Any]:
    try:
        route = walking_route(origin["lat"], origin["lon"], destination["lat"], destination["lon"], key=key)
    except Exception:
        route = None
    if not route:
        state["active"] = True
        state["stage"] = "awaiting_destination"
        state["destination_query"] = _current_destination_name(destination, "")
        state["origin"] = origin
        state["origin_query"] = origin.get("name") or state.get("origin_query") or ""
        _save_state(session, state)
        return {
            "action": "speak",
            "text": "我暂时没能规划出到这个地点的步行路线，请换个更具体的终点再试一次。",
            "nav": {"status": "awaiting_destination", "active": True, "mode": "route", "destination": _current_destination_name(destination, "")},
        }
    state.update(
        {
            "active": True,
            "stage": "navigating",
            "mode": "route",
            "origin": origin,
            "destination": destination,
            "route": route,
            "step_index": 0,
            "last_distance_to_dest": None,
            "last_prompt": "",
            "updated_at": time.time(),
        }
    )
    _save_state(session, state)
    speech = _route_speech(route, _current_destination_name(destination))
    return {
        "action": "speak",
        "text": speech,
        "nav": _nav_payload_meta(state, "navigating"),
    }


def _start_nearby_navigation(session: dict[str, Any], state: dict[str, Any], origin: dict[str, Any], keyword: str, key: str | None = None) -> dict[str, Any]:
    places = search_nearby_places(origin["lat"], origin["lon"], keyword, key=key)
    if not places:
        state["active"] = False
        state["stage"] = "idle"
        _save_state(session, state)
        return {
            "action": "speak",
            "text": f"我没有找到附近的{keyword}，你可以换个更明确的地点名称。",
            "nav": {"status": "failed"},
        }
    target = places[0]
    if target.get("lat") is None or target.get("lon") is None:
        state["active"] = False
        state["stage"] = "idle"
        _save_state(session, state)
        return {
            "action": "speak",
            "text": f"我找到了{keyword}，但没拿到它的位置。你可以再说一次更具体的名字。",
            "nav": {"status": "failed"},
        }
    destination = {
        "lat": target["lat"],
        "lon": target["lon"],
        "name": target.get("name") or keyword,
        "address": target.get("address") or "",
        "city": origin.get("city") or "",
        "source": "nearby",
        "query": keyword,
    }
    route = walking_route(origin["lat"], origin["lon"], destination["lat"], destination["lon"], key=key)
    if not route:
        state["active"] = False
        state["stage"] = "idle"
        _save_state(session, state)
        return {
            "action": "speak",
            "text": f"我找到了最近的{keyword}，但暂时没法规划步行路线。",
            "nav": {"status": "failed"},
        }
    state.update(
        {
            "active": True,
            "stage": "navigating",
            "mode": "nearby",
            "origin": origin,
            "destination": destination,
            "route": route,
            "step_index": 0,
            "last_distance_to_dest": None,
            "last_prompt": "",
            "updated_at": time.time(),
        }
    )
    _save_state(session, state)
    speech = f"我找到最近的{keyword}，名称是{destination['name']}。" + _route_speech(route, destination["name"])
    return {
        "action": "speak",
        "text": speech,
        "nav": _nav_payload_meta(state, "navigating"),
    }


def _arm_indoor_exploration(session: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    runtime = _build_exploration_state("")
    runtime["active"] = True
    runtime["phase"] = "idle"
    runtime["current_state"] = "idle"
    runtime["last_prompt"] = "自主探索模式已开启，请直接说出你要找的目标，例如厕所、服务台、电梯或出口。"
    state.update(
        {
            "active": True,
            "stage": "awaiting_explore_goal",
            "mode": "explore",
            "origin": {},
            "origin_query": "",
            "route": {},
            "destination": {},
            "destination_query": "",
            "step_index": 0,
            "last_distance_to_dest": None,
            "last_guidance_at": 0.0,
            "last_prompt": runtime["last_prompt"],
            "exploration": runtime,
            "updated_at": time.time(),
        }
    )
    _save_state(session, state)
    return {
        "action": "speak",
        "text": runtime["last_prompt"],
        "nav": {"status": "awaiting_goal", "active": True, "mode": "explore", "destination": "请说出探索目标"},
    }


def _ask_for_origin(session: dict[str, Any], state: dict[str, Any], prompt: str) -> dict[str, Any]:
    state["active"] = True
    state["stage"] = "awaiting_origin"
    state["last_prompt"] = prompt
    _save_state(session, state)
    return {
        "action": "speak",
        "text": prompt,
        "nav": {
            "status": "awaiting_origin",
            "active": True,
            "mode": state.get("mode") or "route",
            "destination": _current_destination_name(state.get("destination") or {}, ""),
        },
    }


def _ask_for_destination(session: dict[str, Any], state: dict[str, Any], prompt: str) -> dict[str, Any]:
    state["active"] = True
    state["stage"] = "awaiting_destination"
    state["last_prompt"] = prompt
    _save_state(session, state)
    return {
        "action": "speak",
        "text": prompt,
        "nav": {"status": "awaiting_destination", "active": True, "mode": "route"},
    }


def _resume_from_waiting(session: dict[str, Any], state: dict[str, Any], transcript: str, lat: Any, lon: Any, key: str | None = None) -> dict[str, Any] | None:
    if state.get("mode") == "explore" and state.get("stage") == "awaiting_explore_goal":
        goal = _extract_indoor_goal(transcript)
        if goal:
            return _start_indoor_exploration(session, state, goal)
        if is_followup_stop(transcript):
            _clear_state(session)
            return {"action": "speak", "text": "好的，已经退出自主探索模式。", "nav": {"status": "stopped", "active": False, "mode": "explore"}}
        return {
            "action": "speak",
            "text": "自主探索模式已开启，请直接说出你要找的目标，例如厕所、服务台、电梯或出口。",
            "nav": {"status": "awaiting_goal", "active": True, "mode": "explore", "destination": "请说出探索目标"},
        }

    if state.get("stage") == "awaiting_destination":
        state["active"] = True
        state["mode"] = _strip_text(str(state.get("mode") or "")) or "route"
    destination_query = _strip_text(str(state.get("destination_query") or ""))
    origin_query = _strip_text(str(state.get("origin_query") or ""))
    origin = None
    destination = None
    if state.get("stage") == "awaiting_origin":
        origin = _resolve_origin(session, lat, lon, transcript, key=key)
        if not origin:
            return {
                "action": "speak",
                "text": "我还没听清你现在的位置，请再说具体一点，比如附近的地标、车站或商店名字。",
                "nav": {"status": "awaiting_origin", "active": True, "mode": state.get("mode") or "route"},
            }
        destination = state.get("destination") if isinstance(state.get("destination"), dict) else {}
        if not destination and destination_query:
            destination = _resolve_destination(destination_query, origin.get("city") or None, key=key)
        if not destination:
            state["active"] = False
            state["stage"] = "idle"
            _save_state(session, state)
            return {
                "action": "speak",
                "text": "我还没有终点信息，请重新说一次你要去哪里。",
                "nav": {"status": "failed"},
            }
        return _start_route_navigation(session, state, origin, destination, key=key)

    if state.get("stage") == "awaiting_destination":
        candidate_text = _normalize_destination_query(transcript)
        nearby_keyword = extract_nearby_keyword(candidate_text)
        if nearby_keyword:
            origin = _resolve_origin(session, lat, lon, origin_query or None, key=key)
            if not origin:
                state["mode"] = "nearby"
                state["destination_query"] = nearby_keyword
                return _ask_for_origin(session, state, "我现在拿不到你的位置，请直接告诉我你现在在哪里。")
            return _start_nearby_navigation(session, state, origin, nearby_keyword, key=key)

        origin = _resolve_origin(session, lat, lon, origin_query or None, key=key)
        destination = _resolve_destination(candidate_text, origin.get("city") if origin else None, key=key)
        if not destination and destination_query:
            destination = _resolve_destination(destination_query, origin.get("city") if origin else None, key=key)
        if not destination:
            return {
                "action": "speak",
                "text": "我没有听清终点，请再说一次你想去的地方。",
                "nav": {"status": "awaiting_destination", "active": True, "mode": state.get("mode") or "route"},
            }
        if not origin:
            return _ask_for_origin(session, state, "我现在拿不到你的位置，请直接告诉我你现在在哪里。")
        return _start_route_navigation(session, state, origin, destination, key=key)

    return None


def handle_navigation(session: dict[str, Any], transcript: str, lat: Any = "", lon: Any = "", lang: str = "zh-CN", key: str | None = None) -> dict[str, Any] | None:
    ensure_navigation_ready(key=key)
    text = _strip_text(transcript)
    if not text:
        return None
    state = _get_state(session)
    explore = _get_exploration_state(state)
    nav_key = key or _nav_key()
    if is_followup_stop(text):
        if state.get("mode") == "explore":
            _clear_state(session)
            return {"action": "speak", "text": "好的，已经结束室内探索。", "nav": {"status": "stopped", "active": False, "mode": "explore"}}
        if state.get("active") or state.get("stage") in ("awaiting_origin", "awaiting_destination", "awaiting_explore_goal"):
            _clear_state(session)
            return {"action": "speak", "text": "好的，已经结束导航。", "nav": {"status": "stopped", "active": False}}

    if _is_explore_mode_command(text):
        inline_goal = _extract_indoor_goal(text)
        if inline_goal:
            return _start_indoor_exploration(session, state, inline_goal)
        return _arm_indoor_exploration(session, state)

    if state.get("stage") in ("awaiting_origin", "awaiting_destination", "awaiting_explore_goal"):
        response = _resume_from_waiting(session, state, text, lat, lon, key=nav_key)
        if response is not None:
            return response

    if state.get("active"):
        if state.get("mode") == "explore" and explore.get("active"):
            new_goal = _extract_indoor_goal(text)
            if new_goal and new_goal != _strip_text(str(explore.get("goal_type") or "")):
                return _start_indoor_exploration(session, state, new_goal)
            if is_followup_stop(text):
                _clear_state(session)
                return {
                    "action": "speak",
                    "text": "好的，已经结束室内探索。",
                    "nav": {"status": "stopped", "active": False, "mode": "explore"},
                }
            if is_followup_repeat(text):
                prompt = _strip_text(str(explore.get("last_prompt") or state.get("last_prompt") or ""))
                if not prompt:
                    prompt = f"继续寻找{explore.get('goal_label') or explore.get('goal_type') or '目标'}。"
                return _make_exploration_payload(state, "exploring", prompt)
            if is_followup_replan(text) or any(token in text for token in EXPLORE_CONTINUE_WORDS):
                explore["phase"] = "search_hint"
                action = _next_exploration_action(explore)
                explore["last_prompt"] = action
                state["stage"] = "exploring"
                _save_state(session, state)
                return _make_exploration_payload(
                    state,
                    "exploring",
                    f"好的，继续寻找{explore.get('goal_label') or explore.get('goal_type') or '目标'}。{action}",
                )
        if is_followup_stop(text):
            _clear_state(session)
            return {
                "action": "speak",
                "text": "好的，已经结束导航。",
                "nav": {"status": "stopped", "active": False},
            }
        if is_followup_repeat(text):
            route = state.get("route") if isinstance(state.get("route"), dict) else {}
            steps = route.get("steps") if isinstance(route.get("steps"), list) else []
            idx = int(state.get("step_index") or 0)
            if steps and 0 <= idx < len(steps):
                step = steps[idx] if isinstance(steps[idx], dict) else {}
                instruction = _strip_text(str(step.get("instruction") or ""))
                if instruction:
                    return _make_nav_payload(state, "navigating", f"第{idx + 1}步：{instruction}。")
            return _make_nav_payload(state, "navigating", "我正在继续导航。")
        if is_followup_replan(text):
            origin = _resolve_origin(session, lat, lon, None, key=nav_key)
            destination = state.get("destination") if isinstance(state.get("destination"), dict) else {}
            if not origin or not destination:
                return _ask_for_origin(session, state, "我需要先知道你现在的位置，请告诉我你在哪里。")
            return _start_route_navigation(session, state, origin, destination, key=nav_key)
        if is_followup_next(text):
            route = state.get("route") if isinstance(state.get("route"), dict) else {}
            steps = route.get("steps") if isinstance(route.get("steps"), list) else []
            if not steps:
                return _make_nav_payload(state, "navigating", "我还没有可播报的下一步。")
            idx = int(state.get("step_index") or 0)
            if idx < len(steps) - 1:
                idx += 1
                state["step_index"] = idx
                _save_state(session, state)
            step = steps[min(idx, len(steps) - 1)] if isinstance(steps[min(idx, len(steps) - 1)], dict) else {}
            instruction = _strip_text(str(step.get("instruction") or ""))
            if not instruction:
                return _make_nav_payload(state, "navigating", "我已经播报到下一步了。")
            return _make_nav_payload(state, "navigating", f"第{idx + 1}步：{instruction}。")

    if not contains_wake_word(text):
        if state.get("stage") == "awaiting_destination" and _looks_like_place_text(text):
            response = _resume_from_waiting(session, state, text, lat, lon, key=nav_key)
            if response is not None:
                return response
        return None

    query = remove_wake_word(text)
    if not query:
        return _ask_for_destination(session, state, "请告诉我你要去哪里，或者说最近医院、最近地铁、最近超市。")

    indoor_goal = _extract_indoor_goal(query)
    if indoor_goal and _is_indoor_exploration_request(query):
        return _start_indoor_exploration(session, state, indoor_goal)

    nearby_keyword = extract_nearby_keyword(query)
    if nearby_keyword:
        origin = _resolve_origin(session, lat, lon, None, key=nav_key)
        if not origin:
            state["mode"] = "nearby"
            state["destination_query"] = nearby_keyword
            return _ask_for_origin(session, state, "我现在拿不到你的位置，请直接告诉我你现在在哪里。")
        return _start_nearby_navigation(session, state, origin, nearby_keyword, key=nav_key)

    if not any(prefix in query for prefix in NAV_VERBS) and any(word in query for word in QUESTION_WORDS):
        return None

    destination = extract_destination(query)
    if not destination:
        return _ask_for_destination(session, state, "请直接说出终点。")

    if not _looks_like_place_text(destination):
        return None

    origin = _resolve_origin(session, lat, lon, None, key=nav_key)
    if not origin:
        state["mode"] = "route"
        state["destination_query"] = destination
        return _ask_for_origin(session, state, "我现在拿不到你的位置，请直接告诉我你现在在哪里。")

    city_hint = origin.get("city") if isinstance(origin, dict) else ""
    destination_obj = _resolve_destination(destination, city_hint or None, key=nav_key)
    if not destination_obj:
        state["destination_query"] = destination
        return _ask_for_destination(session, state, "我没有听清终点，请再说一次你要去哪里。")

    return _start_route_navigation(session, state, origin, destination_obj, key=nav_key)


def tick_navigation(session: dict[str, Any], lat: Any = "", lon: Any = "", lang: str = "zh-CN", key: str | None = None) -> dict[str, Any] | None:
    ensure_navigation_ready(key=key)
    state = _get_state(session)
    if not state.get("active"):
        return None
    if state.get("mode") == "explore":
        return None
    route = state.get("route") if isinstance(state.get("route"), dict) else {}
    destination = state.get("destination") if isinstance(state.get("destination"), dict) else {}
    steps = route.get("steps") if isinstance(route.get("steps"), list) else []
    if not route or not destination or not steps:
        return None
    geo = _geo_pair(lat, lon)
    if geo is None:
        return None
    cur_lat, cur_lon = geo
    dest_lat = _to_float(destination.get("lat"))
    dest_lon = _to_float(destination.get("lon"))
    if dest_lat is None or dest_lon is None:
        return None
    distance_to_dest = _distance_m(cur_lat, cur_lon, dest_lat, dest_lon)
    last_distance = _to_float(state.get("last_distance_to_dest"))
    state["last_distance_to_dest"] = distance_to_dest
    _save_state(session, state)

    if distance_to_dest <= 60:
        _clear_state(session)
        return {"action": "speak", "text": "你已经到达终点。", "nav": {"status": "arrived", "active": False}}

    total_distance = _to_float(route.get("distance_m")) or 1.0
    ratio = 1.0 - min(distance_to_dest, total_distance) / max(total_distance, 1.0)
    step_count = len(steps)
    current_index = int(state.get("step_index") or 0)
    suggested_index = max(0, min(step_count - 1, int(round(ratio * max(step_count - 1, 1)))))

    if last_distance is not None and distance_to_dest > last_distance + 80:
        origin = _resolve_origin(session, cur_lat, cur_lon, None, key=key or _nav_key())
        if origin is None:
            origin = {"lat": cur_lat, "lon": cur_lon, "name": "当前位置", "city": "", "source": "geo"}
        try:
            replan = _start_route_navigation(session, state, origin, destination, key=key or _nav_key())
            replan["text"] = "你可能偏离了路线，我正在重新规划。" + str(replan.get("text") or "")
            replan.setdefault("nav", {})["status"] = "replanned"
            return replan
        except Exception:
            route = state.get("route") if isinstance(state.get("route"), dict) else {}
            steps = route.get("steps") if isinstance(route.get("steps"), list) else []
            step = steps[current_index] if steps and 0 <= current_index < len(steps) and isinstance(steps[current_index], dict) else {}
            instruction = _strip_text(str(step.get("instruction") or ""))
            if instruction:
                return _make_nav_payload(state, "navigating", f"路线更新暂时失败，我先继续按当前路线提醒你。第{current_index + 1}步：{instruction}。")
            return _make_nav_payload(state, "navigating", "路线更新暂时失败，我会继续按当前路线提醒你前进。")

    if suggested_index > current_index:
        state["step_index"] = suggested_index
        state["last_guidance_at"] = time.time()
        _save_state(session, state)
        step = steps[suggested_index] if isinstance(steps[suggested_index], dict) else {}
        instruction = _strip_text(str(step.get("instruction") or ""))
        if not instruction:
            return None
        text = f"继续导航，第{suggested_index + 1}步：{instruction}。距离终点约{_fmt_distance(distance_to_dest)}。"
        return {
            "action": "speak",
            "text": text,
            "nav": _nav_payload_meta(state, "navigating"),
        }

    current_step = steps[current_index] if steps and isinstance(steps[current_index], dict) else {}
    current_instruction = _strip_text(str(current_step.get("instruction") or ""))
    last_guidance_at = _to_float(state.get("last_guidance_at")) or 0.0
    now = time.time()
    if current_instruction and now - last_guidance_at >= 8.0:
        state["last_guidance_at"] = now
        _save_state(session, state)
        return _make_nav_payload(state, "navigating", f"继续按当前路线前进。第{current_index + 1}步：{current_instruction}。距离终点约{_fmt_distance(distance_to_dest)}。")

    return None
