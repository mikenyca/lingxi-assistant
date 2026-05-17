from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime

from fastapi import HTTPException

QWEN_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
DOUBAO_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
DEEPSEEK_BASE_URL = "https://api.deepseek.com/chat/completions"
AMAP_WEB_BASE_URL = "https://restapi.amap.com/v3"
BASE_URL = QWEN_BASE_URL

MAX_SESSION_MESSAGES = 20
SESSION_TTL_SEC = 1800
MAX_SESSIONS = 300
_SESSIONS: dict[str, dict] = {}


def _get_clean_env(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip().strip('"').strip("'")
    return value if value else None


def get_env_source(name: str) -> str:
    return _get_clean_env(f"LINGXI_ENV_SOURCE__{name}") or ("process" if _get_clean_env(name) else "")


def mask_secret_fingerprint(value: str | None) -> str:
    clean = (value or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return clean[:2] + "***"
    return f"{clean[:4]}...{clean[-4:]}"


def _get_qwen_api_key() -> str | None:
    return _get_clean_env("QWEN_API_KEY") or _get_clean_env("OPENAI_API_KEY")


def _get_doubao_api_key() -> str | None:
    return _get_clean_env("DOUBAO_API_KEY") or _get_clean_env("ARK_API_KEY")


def _get_amap_api_key() -> str | None:
    return _get_clean_env("AMAP_WEB_API_KEY") or _get_clean_env("AMAP_API_KEY")


def _get_deepseek_api_key() -> str | None:
    return _get_clean_env("DEEPSEEK_API_KEY")


def _get_tavily_api_key() -> str | None:
    return _get_clean_env("TAVILY_API_KEY")


def _get_qwen_text_model() -> str:
    return _get_clean_env("QWEN_TEXT_MODEL") or "qwen-plus"


def _get_doubao_text_model() -> str:
    return _get_clean_env("DOUBAO_CHAT_MODEL") or "doubao-1-5-lite-32k-250115"


def _get_text_model_name() -> str:
    return _get_doubao_text_model() if _get_doubao_api_key() else _get_qwen_text_model()


def _get_deepseek_text_model() -> str:
    return _get_clean_env("DEEPSEEK_TEXT_MODEL") or "deepseek-chat"


def _get_deepseek_reasoner_model() -> str:
    return _get_clean_env("DEEPSEEK_REASONER_MODEL") or "deepseek-reasoner"


def _get_openclaw_model_name() -> str:
    return _get_clean_env("OPENCLAW_MODEL") or _get_deepseek_reasoner_model()


def _text_llm_available() -> bool:
    return bool(_get_doubao_api_key() or _get_qwen_api_key())


def _deepseek_available() -> bool:
    return bool(_get_deepseek_api_key())


def _app_dir() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _get_data_key() -> str | None:
    return _get_clean_env("LINGXI_DATA_KEY")


def _get_sms_provider() -> str:
    return (_get_clean_env("LINGXI_SMS_PROVIDER") or "mock").lower()


def _get_db_path() -> str:
    return _get_clean_env("LINGXI_DB_PATH") or os.path.join(_app_dir(), "lingxi.db")


def _get_jwt_secret() -> str | None:
    return _get_clean_env("LINGXI_JWT_SECRET") or _get_data_key()


def _require_data_key_bytes() -> bytes:
    secret = _get_data_key()
    if not secret:
        raise HTTPException(status_code=500, detail="未配置 LINGXI_DATA_KEY，无法使用账号体系。")
    return hashlib.sha256(secret.encode("utf-8")).digest()


def chat_completion_call(
    messages,
    api_key: str | None,
    base_url: str,
    model: str,
    temperature: float = 0.2,
    top_p: float = 0.8,
    max_tokens: int = 450,
    timeout: int = 20,
):
    if not api_key or not model:
        return ""
    payload = {
        "model": model,
        "messages": messages,
        "temperature": float(temperature),
        "top_p": float(top_p),
        "max_tokens": int(max_tokens),
    }
    req = urllib.request.Request(
        base_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=int(timeout), context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"]
    except Exception as exc:
        return str(exc)


def llm_call(messages, model="qwen-plus", temperature: float = 0.2, top_p: float = 0.8, max_tokens: int = 450, timeout: int = 20):
    return chat_completion_call(
        messages=messages,
        api_key=_get_qwen_api_key(),
        base_url=QWEN_BASE_URL,
        model=model or _get_qwen_text_model(),
        temperature=temperature,
        top_p=top_p,
        max_tokens=max_tokens,
        timeout=timeout,
    )


def doubao_call(messages, model="", temperature: float = 0.2, top_p: float = 0.8, max_tokens: int = 450, timeout: int = 20):
    return chat_completion_call(
        messages=messages,
        api_key=_get_doubao_api_key(),
        base_url=DOUBAO_BASE_URL,
        model=model or _get_doubao_text_model(),
        temperature=temperature,
        top_p=top_p,
        max_tokens=max_tokens,
        timeout=timeout,
    )


def deepseek_call(messages, model="", temperature: float = 0.2, top_p: float = 0.8, max_tokens: int = 450, timeout: int = 20):
    return chat_completion_call(
        messages=messages,
        api_key=_get_deepseek_api_key(),
        base_url=DEEPSEEK_BASE_URL,
        model=model or _get_deepseek_text_model(),
        temperature=temperature,
        top_p=top_p,
        max_tokens=max_tokens,
        timeout=timeout,
    )


async def text_llm_call_async(messages, temperature: float = 0.25, top_p: float = 0.8, max_tokens: int = 500, timeout: int = 20):
    if _get_doubao_api_key():
        return await asyncio.to_thread(doubao_call, messages, _get_doubao_text_model(), temperature, top_p, max_tokens, timeout)
    return await asyncio.to_thread(llm_call, messages, _get_qwen_text_model(), temperature, top_p, max_tokens, timeout)


async def deepseek_call_async(messages, model: str = "", temperature: float = 0.2, top_p: float = 0.8, max_tokens: int = 700, timeout: int = 25):
    return await asyncio.to_thread(deepseek_call, messages, model or _get_deepseek_text_model(), temperature, top_p, max_tokens, timeout)


def try_parse_json_object(text: str):
    if not text:
        return None
    content = (text or "").strip()
    try:
        obj = json.loads(content)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    if content.startswith("```"):
        content = content.strip("`").strip()
        if content.lower().startswith("json"):
            content = content[4:].strip()
    start = content.find("{")
    end = content.rfind("}")
    if start >= 0 and end > start:
        candidate = content[start : end + 1]
        try:
            obj = json.loads(candidate)
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None
    return None


def _cleanup_sessions(now: float):
    if len(_SESSIONS) <= MAX_SESSIONS:
        for sid, state in list(_SESSIONS.items()):
            if now - float(state.get("updated_at", 0.0)) > SESSION_TTL_SEC:
                _SESSIONS.pop(sid, None)
        return
    items = sorted(_SESSIONS.items(), key=lambda kv: float(kv[1].get("updated_at", 0.0)))
    for sid, _ in items[: max(1, len(items) - MAX_SESSIONS)]:
        _SESSIONS.pop(sid, None)


def _get_session(session_id: str) -> dict:
    sid = (session_id or "").strip() or "anon"
    if len(sid) > 80:
        sid = sid[:80]
    now = time.time()
    _cleanup_sessions(now)
    state = _SESSIONS.get(sid)
    if not isinstance(state, dict):
        state = {"messages": [], "updated_at": now}
        _SESSIONS[sid] = state
    state["updated_at"] = now
    if not isinstance(state.get("messages"), list):
        state["messages"] = []
    return state


def _append_turn(session: dict, role: str, content: str):
    if not content:
        return
    messages = session.get("messages")
    if not isinstance(messages, list):
        messages = []
        session["messages"] = messages
    messages.append({"role": role, "content": content})
    if len(messages) > MAX_SESSION_MESSAGES:
        session["messages"] = messages[-MAX_SESSION_MESSAGES:]
    session["updated_at"] = time.time()


def _append_turn_if_new(session: dict, role: str, content: str):
    if not content:
        return
    messages = session.get("messages")
    if isinstance(messages, list) and messages:
        last = messages[-1]
        if isinstance(last, dict):
            last_role = str(last.get("role") or "")
            last_content = str(last.get("content") or "")
            if last_role == role and last_content == content:
                session["updated_at"] = time.time()
                return
    _append_turn(session, role, content)


def _compact_text(text: str, max_len: int = 220) -> str:
    compact = re.sub(r"\s+", " ", (text or "")).strip()
    if max_len and len(compact) > int(max_len):
        return compact[: int(max_len)].rstrip() + "…"
    return compact


def _query_needs_freshness(query: str) -> bool:
    value = (query or "").strip().lower()
    if not value:
        return False
    keywords = ("最新", "最近", "现在", "当前", "今日", "今天", "刚刚", "实时", "目前", "news", "latest", "today", "current", "now", "recent")
    return any(keyword in value for keyword in keywords)


def _freshen_search_query(query: str) -> str:
    value = re.sub(r"\s+", " ", (query or "")).strip()
    if not value:
        return ""
    if _query_needs_freshness(value) and not re.search(r"\b20\d{2}\b|今年|本月|本周|today|latest", value, re.I):
        value = f"{value} {datetime.now().year}"
    return value


def _normalize_search_url(url: str) -> str:
    value = (url or "").strip()
    if not value:
        return ""
    try:
        parsed = urllib.parse.urlsplit(value)
        params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        filtered = [(k, v) for k, v in params if not k.lower().startswith(("utm_", "ocid", "form", "cvid"))]
        rebuilt = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path, urllib.parse.urlencode(filtered), ""))
        return rebuilt.rstrip("/")
    except Exception:
        return value


def _safe_iso_to_ts(value: str) -> int:
    raw = (value or "").strip()
    if not raw:
        return 0
    try:
        return int(datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0


def _source_sort_ts(item: dict) -> int:
    if not isinstance(item, dict):
        return 0
    try:
        return int(item.get("_ts") or 0)
    except Exception:
        return 0


def _dedupe_and_rank_sources(items: list[dict], limit: int = 8) -> list[dict]:
    seen: set[str] = set()
    output: list[dict] = []
    sorted_items = sorted(
        [item for item in items if isinstance(item, dict)],
        key=lambda item: (_source_sort_ts(item), len(str(item.get("snippet") or ""))),
        reverse=True,
    )
    for item in sorted_items:
        title = _compact_text(str(item.get("title") or "").strip(), 120)
        snippet = _compact_text(str(item.get("snippet") or "").strip(), 280)
        url = _normalize_search_url(str(item.get("url") or item.get("link") or "").strip())
        key = (title.lower() + "|" + url.lower()).strip("|")
        if not key or key in seen:
            continue
        seen.add(key)
        output.append(
            {
                "title": title,
                "snippet": snippet or str(item.get("time") or "").strip(),
                "url": url,
                "time": str(item.get("time") or "").strip(),
                "_ts": _source_sort_ts(item),
                "source": str(item.get("source") or "").strip(),
            }
        )
        if len(output) >= max(1, min(12, int(limit))):
            break
    for item in output:
        item.pop("_ts", None)
    return output


def _normalize_tavily_results(payload: dict, limit: int = 8) -> list[dict]:
    results = payload.get("results") if isinstance(payload, dict) else []
    if not isinstance(results, list):
        return []
    normalized = []
    for item in results[: max(1, min(12, int(limit) * 2))]:
        if not isinstance(item, dict):
            continue
        title = _compact_text(str(item.get("title") or "").strip(), 120)
        url = _normalize_search_url(str(item.get("url") or "").strip())
        snippet = _compact_text(str(item.get("content") or item.get("raw_content") or "").strip(), 320)
        published_at = str(item.get("published_date") or "").strip()
        try:
            score = float(item.get("score") or 0.0)
        except Exception:
            score = 0.0
        if title or snippet:
            normalized.append(
                {
                    "title": title,
                    "snippet": snippet,
                    "url": url,
                    "time": published_at,
                    "_ts": _safe_iso_to_ts(published_at),
                    "_score": score,
                    "source": "tavily",
                }
            )
    ranked = sorted(normalized, key=lambda item: (_source_sort_ts(item), float(item.get("_score") or 0.0)), reverse=True)
    return _dedupe_and_rank_sources(ranked, limit)


def tavily_search(query: str, limit: int = 8, force_news: bool | None = None) -> list[dict]:
    value = _freshen_search_query(query)
    if not value:
        return []
    api_key = _get_tavily_api_key()
    if not api_key:
        raise RuntimeError("missing_tavily_api_key")
    topic = "news" if (force_news is True or (force_news is None and _query_needs_freshness(value))) else "general"
    payload = {
        "api_key": api_key,
        "query": value,
        "topic": topic,
        "search_depth": "advanced",
        "max_results": max(5, min(10, int(limit))),
        "include_answer": False,
        "include_raw_content": False,
    }
    req = urllib.request.Request(
        "https://api.tavily.com/search",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "Lingxi/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=18) as resp:
        body = json.loads(resp.read().decode("utf-8", errors="replace"))
    return _normalize_tavily_results(body, limit)


def fetch_recent_web_sources(query: str, limit: int = 8) -> list[dict]:
    return tavily_search(query, limit=limit, force_news=None)


def fetch_latest_news_items(limit: int = 5) -> list[dict]:
    return tavily_search("最新新闻 中国 科技 社会", limit=max(5, limit), force_news=True)


def normalize_nav_mode(mode: str) -> str:
    value = (mode or "").strip().lower()
    if value in ("drive", "driving", "car", "驾车", "开车"):
        return "driving"
    if value in ("cycle", "cycling", "bike", "bicycle", "ride", "骑行", "单车", "自行车"):
        return "cycling"
    return "walking"


def _strip_html_text(text: str) -> str:
    value = html.unescape((text or "").strip())
    value = re.sub(r"<[^>]+>", "", value)
    return value.strip()


def _format_distance_cn(meters) -> str:
    try:
        value = float(meters)
    except Exception:
        return ""
    if value >= 1000:
        return f"{value / 1000:.1f}公里"
    return f"{int(round(value))}米"


def _format_duration_cn(seconds) -> str:
    try:
        value = int(float(seconds))
    except Exception:
        return ""
    if value < 60:
        return "1分钟内"
    minutes = int(round(value / 60))
    if minutes < 60:
        return f"{minutes}分钟"
    hours = minutes // 60
    rest = minutes % 60
    return f"{hours}小时{rest}分钟" if rest else f"{hours}小时"


def _amap_get(path: str, params: dict, timeout: int = 12) -> dict:
    key = _get_amap_api_key()
    if not key:
        raise RuntimeError("missing_amap_key")
    query = dict(params or {})
    query["key"] = key
    url = AMAP_WEB_BASE_URL.rstrip("/") + path + "?" + urllib.parse.urlencode(query, encoding="utf-8")
    req = urllib.request.Request(url, headers={"User-Agent": "Lingxi/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    if isinstance(data, dict) and str(data.get("status") or "1") not in ("1", "true", "True", "ok", "OK"):
        raise RuntimeError(str(data.get("info") or data.get("infocode") or "amap_error"))
    return data if isinstance(data, dict) else {}


def amap_geocode(address: str) -> dict:
    query = (address or "").strip()
    if not query:
        raise RuntimeError("missing_destination")
    data = _amap_get("/geocode/geo", {"address": query}, timeout=10)
    geocodes = data.get("geocodes", [])
    if not isinstance(geocodes, list) or not geocodes:
        raise RuntimeError("destination_not_found")
    first = geocodes[0] if isinstance(geocodes[0], dict) else {}
    location = str(first.get("location") or "").strip()
    if not location or "," not in location:
        raise RuntimeError("destination_not_found")
    lng, lat = [part.strip() for part in location.split(",", 1)]
    return {
        "name": str(first.get("formatted_address") or first.get("district") or query).strip() or query,
        "address": query,
        "lng": lng,
        "lat": lat,
        "location": location,
    }


def amap_plan_route(origin_lat: float, origin_lon: float, destination: str, mode: str = "walking") -> dict:
    nav_mode = normalize_nav_mode(mode)
    geo = amap_geocode(destination)
    path_map = {
        "walking": "/direction/walking",
        "cycling": "/direction/bicycling",
        "driving": "/direction/driving",
    }
    params = {
        "origin": f"{origin_lon:.6f},{origin_lat:.6f}",
        "destination": geo["location"],
        "extensions": "all",
    }
    if nav_mode == "driving":
        params["strategy"] = "0"
    data = _amap_get(path_map[nav_mode], params, timeout=15)
    route_root = data.get("route") if isinstance(data.get("route"), dict) else data.get("data")
    route_root = route_root if isinstance(route_root, dict) else {}
    paths = route_root.get("paths", [])
    if not isinstance(paths, list) or not paths:
        raise RuntimeError("route_not_found")
    first = paths[0] if isinstance(paths[0], dict) else {}
    steps = first.get("steps") if isinstance(first.get("steps"), list) else []
    instructions = []
    for step in steps[:5]:
        if not isinstance(step, dict):
            continue
        instruction = _strip_html_text(str(step.get("instruction") or step.get("action") or ""))
        road = _strip_html_text(str(step.get("road") or ""))
        if road and road not in instruction:
            instruction = f"{instruction}，沿{road}" if instruction else f"沿{road}"
        instruction = re.sub(r"\s+", "", instruction)
        if instruction:
            instructions.append(instruction[:48])
    distance_text = _format_distance_cn(first.get("distance") or route_root.get("distance") or "")
    duration_text = _format_duration_cn(first.get("duration") or route_root.get("duration") or "")
    mode_text = {"walking": "步行", "cycling": "骑行", "driving": "驾车"}[nav_mode]
    summary = f"已为你规划到{geo['name']}的{mode_text}路线"
    if distance_text or duration_text:
        summary += "，"
        summary += "，大约".join([part for part in [distance_text, duration_text] if part])
    if instructions:
        summary += "。建议先" + "；再".join(instructions[:3]) + "。"
    else:
        summary += "。"
    return {
        "mode": nav_mode,
        "mode_text": mode_text,
        "destination": geo["name"],
        "destination_query": destination,
        "destination_location": geo["location"],
        "distance": distance_text,
        "duration": duration_text,
        "steps": instructions,
        "route_points": [{"lat": origin_lat, "lon": origin_lon}, {"lat": dest_lat, "lon": dest_lon}] if (dest_lat is not None and dest_lon is not None) else [],
        "origin_point": {"lat": origin_lat, "lon": origin_lon},
        "destination_point": {"lat": dest_lat, "lon": dest_lon} if (dest_lat is not None and dest_lon is not None) else {},
        "summary": summary,
    }


def fetch_current_weather(lat: float, lon: float) -> str:
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        "&current=temperature_2m,weather_code,wind_speed_10m"
        "&timezone=auto"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Lingxi/1.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    current = data.get("current", {}) if isinstance(data.get("current"), dict) else {}
    temperature = current.get("temperature_2m", None)
    code = current.get("weather_code", None)
    wind = current.get("wind_speed_10m", None)
    code_map = {
        0: "晴",
        1: "大致晴",
        2: "多云",
        3: "阴",
        45: "有雾",
        48: "有雾",
        51: "小毛毛雨",
        53: "毛毛雨",
        55: "较强毛毛雨",
        61: "小雨",
        63: "中雨",
        65: "大雨",
        71: "小雪",
        73: "中雪",
        75: "大雪",
        80: "阵雨",
        81: "较强阵雨",
        82: "强阵雨",
        95: "雷暴",
    }
    desc = code_map.get(code, "天气")
    parts = []
    if isinstance(temperature, (int, float)):
        parts.append(f"{temperature:.0f}℃")
    parts.append(desc)
    if isinstance(wind, (int, float)):
        parts.append(f"风速{wind:.0f}公里/小时")
    return "，".join(parts)


def _strip_nonspoken_tokens(text: str) -> str:
    value = (text or "").strip()
    value = re.sub(r"\[[^\[\]]{1,8}\]", "", value)
    value = re.sub(r"【[^】]{1,8}】", "", value)
    value = re.sub(r"\((笑|哭|捂脸|鼓掌|叹气|沉默)\)", "", value)
    return value


def _normalize_cn_mixed_tokens(text: str) -> str:
    value = text or ""
    value = re.sub(r"\bWeb\s+API\b", "网络接口", value, flags=re.IGNORECASE)
    value = re.sub(r"\bGPS\s+API\b", "定位接口", value, flags=re.IGNORECASE)
    replacements = {
        "OK": "好的",
        "Okay": "好的",
        "okay": "好的",
        "Markdown": "格式标记",
        "markdown": "格式标记",
        "JSON": "结果",
        "json": "结果",
        "App": "应用",
        "app": "应用",
        "GPS": "定位",
        "gps": "定位",
        "WiFi": "无线网络",
        "WIFI": "无线网络",
        "wifi": "无线网络",
        "UI": "界面",
        "ui": "界面",
        "AI": "人工智能",
    }
    for source, target in replacements.items():
        value = value.replace(source, target)
    value = re.sub(r"(?<![A-Za-z])web(?![A-Za-z])", "网络", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])api(?![A-Za-z])", "接口", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])key(?![A-Za-z])", "密钥", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])route(?![A-Za-z])", "路线", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])navigation(?![A-Za-z])", "导航", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])visual(?![A-Za-z])", "视觉", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])traffic(?![A-Za-z])", "路况", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])news(?![A-Za-z])", "新闻", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])weather(?![A-Za-z])", "天气", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])time(?![A-Za-z])", "时间", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])Tavily(?![A-Za-z])", "联网检索服务", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])Web API Key(?![A-Za-z])", "地图接口密钥", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])API Key(?![A-Za-z])", "接口密钥", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])OpenAI(?![A-Za-z])", "大模型服务", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])QWEN(?![A-Za-z])", "大模型服务", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z])DOUBAO(?![A-Za-z])", "大模型服务", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<=[\u4e00-\u9fff])[A-Za-z]{2,}(?=[\u4e00-\u9fff])", "", value)
    value = re.sub(r"(?<![A-Za-z])[A-Za-z]{2,}(?:_[A-Za-z0-9]+)+(?![A-Za-z])", "相关配置项", value)
    return value


def _semantic_sentence_split(text: str) -> list[str]:
    value = (text or "").strip()
    if not value:
        return []
    value = re.sub(r"[。！？!?；;]+", "。", value)
    value = re.sub(r"[，,]{2,}", "，", value)
    chunks = [item.strip(" ，。") for item in re.split(r"[。]", value) if item.strip(" ，。")]
    output: list[str] = []
    for chunk in chunks:
        if len(chunk) > 30 and "，" in chunk:
            parts = [part.strip(" ，") for part in re.split(r"[，]", chunk) if part.strip(" ，")]
            if len(parts) > 1:
                output.extend(parts)
                continue
        output.append(chunk)
    return output


def _postprocess_ai_reply(text: str, session: dict | None = None) -> str:
    value = _strip_nonspoken_tokens(text)
    value = _normalize_cn_mixed_tokens(value)
    value = re.sub(r"[\r\n]+", "。", value)
    value = re.sub(r"(\.\.\.|……|…)+", "，稍等，", value)
    value = re.sub(r"[“”\"`]+", "", value)
    value = re.sub(r"\s{2,}", " ", value).strip()
    parts = _semantic_sentence_split(value)
    if not parts:
        return ""
    prev = ""
    if isinstance(session, dict):
        prev = str(session.get("last_assistant_reply") or "").strip()
    rebuilt: list[str] = []
    for index, part in enumerate(parts):
        current = part.strip(" ，。")
        if not current:
            continue
        if index > 0 and not re.match(r"^(然后|所以|此外|另外|同时|不过|但是|而且|如果|先|再)", current):
            if len(current) < 18 and re.match(r"^(建议|可以|需要|最好|记得|注意)", current):
                current = "另外，" + current
        rebuilt.append(current)
    reply = "。".join(rebuilt).strip("。")
    if prev and reply and reply == prev:
        reply = "另外，" + reply
    reply = re.sub(r"[，。]{2,}", "。", reply).strip("，。 ")
    if reply and not reply.endswith(("。", "！", "？")):
        reply += "。"
    if isinstance(session, dict):
        session["last_assistant_reply"] = reply
    return reply[:500]


def _tts_clean(text: str) -> str:
    value = _postprocess_ai_reply(text)
    value = re.sub(r"[。！？!?；;：:]+", "，", value)
    value = re.sub(r"[，,]{2,}", "，", value)
    value = re.sub(r"\s{2,}", " ", value).strip(" ，")
    return value[:500] if len(value) > 500 else value
