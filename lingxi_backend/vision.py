import asyncio
import io
from pathlib import Path
from threading import Lock

import numpy as np
from PIL import Image
try:
    from ultralytics import YOLO
except Exception:
    YOLO = None

_models = {}
_MODEL_LOCK = Lock()
_APP_DIR = Path(__file__).resolve().parent.parent
_DETECT_MODEL_PATH = _APP_DIR / "models" / "v2_main_brain.pt"
_CLASSIFY_MODEL_PATH = _APP_DIR / "models" / "sidewalk_nav_brain.pt"
_SUPPORTED_TASKS = {"general", "scene", "traffic", "explore"}
_CLASS_NAME_MAP = {
    "person": "人",
    "people": "人",
    "pedestrian": "人",
    "man": "人",
    "woman": "人",
    "child": "儿童",
    "bicycle": "自行车",
    "bike": "自行车",
    "motorbike": "电动车",
    "motorcycle": "摩托车",
    "car": "汽车",
    "bus": "公交车",
    "truck": "卡车",
    "train": "火车",
    "traffic light": "红绿灯",
    "stop sign": "停止标志",
    "bench": "长椅",
    "chair": "椅子",
    "table": "桌子",
    "stairs": "台阶",
    "step": "台阶",
    "curb": "路沿",
    "pole": "立柱",
    "tree": "树木",
    "potted plant": "花盆",
    "plant": "植物",
    "dog": "狗",
    "cat": "猫",
    "bottle": "瓶子",
    "box": "箱子",
    "suitcase": "行李箱",
    "backpack": "背包",
    "umbrella": "雨伞",
    "door": "门",
}


def _to_cn_label(name: str) -> str:
    raw = str(name or "").strip()
    if not raw:
        return "障碍物"
    lowered = raw.lower()
    if lowered in _CLASS_NAME_MAP:
        return _CLASS_NAME_MAP[lowered]
    lowered = lowered.replace("_", " ").replace("-", " ").strip()
    if lowered in _CLASS_NAME_MAP:
        return _CLASS_NAME_MAP[lowered]
    if raw.startswith("class_"):
        return "障碍物"
    if any("a" <= ch.lower() <= "z" for ch in raw):
        return "障碍物"
    return raw

def normalize_vision_task(task: str) -> str:
    raw = (task or "").strip().lower()
    alias_map = {
        "face": "general",
        "closeup": "general",
        "object": "general",
        "objects": "general",
        "obstacle": "general",
        "obstacles": "general",
        "read": "scene",
        "ocr": "scene",
        "indoor": "explore",
        "wayfinding": "explore",
    }
    normalized = alias_map.get(raw, raw)
    return normalized if normalized in _SUPPORTED_TASKS else "general"

def get_model_status() -> dict:
    detect_exists = _DETECT_MODEL_PATH.exists()
    classify_exists = _CLASSIFY_MODEL_PATH.exists()
    return {
        "detect_model_path": str(_DETECT_MODEL_PATH),
        "classify_model_path": str(_CLASSIFY_MODEL_PATH),
        "detect_model_exists": detect_exists,
        "classify_model_exists": classify_exists,
        "detect_model_loaded": "detect" in _models,
        "classify_model_loaded": "classify" in _models,
        "ready": detect_exists and classify_exists,
        "supported_tasks": sorted(_SUPPORTED_TASKS),
    }

def load_model(model_name: str):
    if YOLO is None:
        raise RuntimeError("ultralytics is not installed")
    model_paths = {
        "detect": _DETECT_MODEL_PATH,
        "classify": _CLASSIFY_MODEL_PATH,
    }
    if model_name not in _models:
        with _MODEL_LOCK:
            if model_name not in _models:
                path = model_paths.get(model_name)
                if not path:
                    raise ValueError(f"Unknown model name: {model_name}")
                if not path.exists():
                    raise FileNotFoundError(f"Model file not found: {path}")
                _models[model_name] = YOLO(str(path))
                dummy = np.zeros((640, 640, 3), dtype=np.uint8)
                _models[model_name](dummy, verbose=False)
    return _models[model_name]

def preload_models():
    for model_name in ("detect", "classify"):
        load_model(model_name)
    return get_model_status()


async def preload_models_async():
    return await asyncio.to_thread(preload_models)


def _decode_image(img_bytes: bytes) -> tuple[np.ndarray, int, int]:
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    image_width, image_height = img.size
    return np.asarray(img), image_width, image_height


def detect_objects(image_array: np.ndarray, image_width: int, image_height: int, conf: float = 0.5, imgsz: int = 640):
    model = load_model("detect")
    results = model(image_array, conf=conf, imgsz=imgsz, verbose=False)
    detections = []
    if results and len(results) > 0 and results[0].boxes is not None:
        for box in results[0].boxes:
            cls_id = int(box.cls[0])
            class_name = model.names.get(cls_id, f"class_{cls_id}")
            conf_val = float(box.conf[0])
            xyxy = box.xyxy[0].tolist()
            x1, y1, x2, y2 = xyxy
            center_x = (x1 + x2) / 2
            detections.append({
                "class": _to_cn_label(class_name),
                "confidence": round(conf_val, 3),
                "bbox": [x1, y1, x2, y2],
                "center_x": center_x,
                "center_y": (y1 + y2) / 2,
                "width": max(0.0, x2 - x1),
                "height": max(0.0, y2 - y1),
                "image_width": image_width,
                "image_height": image_height,
            })
    return detections

def classify_direction(image_array: np.ndarray, conf: float = 0.5, imgsz: int = 384):
    model = load_model("classify")
    results = model(image_array, conf=conf, imgsz=imgsz, verbose=False)
    if results and len(results) > 0 and results[0].probs is not None:
        probs = results[0].probs
        top_idx = probs.top1
        class_name = model.names.get(top_idx, "unknown")
        confidence = float(probs.top1conf)
        return {"direction": class_name, "confidence": round(confidence, 3)}
    return {"direction": "unknown", "confidence": 0.0}

def _horizontal_position(center_x: float, image_width: float) -> str:
    if image_width <= 0:
        image_width = 1.0
    ratio = center_x / image_width
    if ratio < 0.34:
        return "偏左"
    if ratio > 0.66:
        return "偏右"
    return "正前方"

def _vertical_position(center_y: float, image_height: float) -> str:
    if image_height <= 0:
        image_height = 1.0
    ratio = center_y / image_height
    if ratio < 0.34:
        return "较远处"
    if ratio > 0.67:
        return "脚下附近"
    return "前方"

def _direction_text(direction_name: str) -> str:
    mapping = {
        "left_bias": "路面偏左",
        "right_bias": "路面偏右",
        "center": "路线基本居中",
        "straight": "道路基本笔直",
        "forward": "可继续直行",
    }
    return mapping.get((direction_name or "").strip(), "")

def _summarize_detections(detections: list[dict], max_items: int = 4) -> str:
    if not detections:
        return "画面中未识别到明显障碍物。"
    ranked = sorted(
        detections,
        key=lambda x: (float(x.get("confidence") or 0.0), float(x.get("width") or 0.0) * float(x.get("height") or 0.0)),
        reverse=True,
    )
    chunks = []
    for det in ranked[: max_items]:
        name = str(det.get("class") or "障碍物")
        pos = _horizontal_position(float(det.get("center_x") or 0.0), float(det.get("image_width") or 1.0))
        depth = _vertical_position(float(det.get("center_y") or 0.0), float(det.get("image_height") or 1.0))
        chunks.append(f"{depth}{pos}有{name}")
    return "，".join(chunks) + "。"

def _hazard_from_detections(detections: list[dict]) -> tuple[str, str]:
    if not detections:
        return "safe", ""
    ranked = sorted(
        detections,
        key=lambda x: (float(x.get("confidence") or 0.0), float(x.get("width") or 0.0) * float(x.get("height") or 0.0)),
        reverse=True,
    )
    main_obs = ranked[0]
    center_x = float(main_obs.get("center_x") or 0.0)
    center_y = float(main_obs.get("center_y") or 0.0)
    image_width = max(1.0, float(main_obs.get("image_width") or 1.0))
    image_height = max(1.0, float(main_obs.get("image_height") or 1.0))
    conf = float(main_obs.get("confidence") or 0.0)
    name = str(main_obs.get("class") or "障碍物")
    if conf < 0.45:
        return "safe", ""
    center_x_ratio = center_x / image_width
    center_y_ratio = center_y / image_height
    if 0.37 <= center_x_ratio <= 0.63 and center_y_ratio >= 0.42:
        return "danger", f"正前方有{name}，请停下或立刻绕开。"
    if center_x_ratio < 0.37:
        return "caution", f"前方偏左有{name}，请向右避让。"
    if center_x_ratio > 0.63:
        return "caution", f"前方偏右有{name}，请向左避让。"
    return "caution", f"前方有{name}，请注意绕行。"


def _guidance_from_direction(direction: dict) -> tuple[str, str]:
    if not isinstance(direction, dict):
        return "safe", ""
    confidence = float(direction.get("confidence") or 0.0)
    if confidence < 0.6:
        return "safe", ""
    name = str(direction.get("direction") or "").strip()
    if name == "left_bias":
        return "caution", "路线偏左，请稍向右调整。"
    if name == "right_bias":
        return "caution", "路线偏右，请稍向左调整。"
    if name in {"center", "straight", "forward"}:
        return "safe", "路线基本居中，可以继续直行。"
    return "safe", ""

def _retake_instruction(detections: list[dict], direction: dict, task: str) -> tuple[bool, str]:
    if task in {"traffic", "scene", "general", "explore"}:
        if detections:
            return False, ""
        direction_conf = float(direction.get("confidence") or 0.0)
        if direction_conf < 0.35:
            return True, "我暂时没看清前方环境，请把相机稍微放平，朝前方道路重新拍一张。"
    return False, ""


def _extract_goal_candidates(vision: str, detections: list[dict]) -> list[dict]:
    lowered = str(vision or "").lower()
    candidates: list[dict] = []
    for token, goal_type in (
        ("卫生间", "厕所"),
        ("洗手间", "厕所"),
        ("厕所", "厕所"),
        ("wc", "厕所"),
        ("服务台", "服务台"),
        ("咨询台", "服务台"),
        ("前台", "服务台"),
        ("导诊台", "服务台"),
        ("电梯", "电梯"),
        ("升降机", "电梯"),
        ("安全出口", "出口"),
        ("出口", "出口"),
    ):
        if token.lower() in lowered:
            direction = "left" if "左" in vision else ("right" if "右" in vision else ("up" if "上" in vision else "front"))
            candidates.append(
                {
                    "goal_type": goal_type,
                    "label": token,
                    "direction": direction,
                    "confidence": 0.92,
                }
            )
    names = {_to_cn_label(str(item.get("class") or "")) for item in detections if isinstance(item, dict)}
    if "台阶" in names:
        candidates.append({"goal_type": "risk", "label": "楼梯", "direction": "front", "confidence": 0.86})
    if "门" in names:
        candidates.append({"goal_type": "doorway", "label": "门", "direction": "front", "confidence": 0.58})
    return candidates[:6]


def _extract_risk_tags(detections: list[dict], hazard_level: str) -> list[str]:
    tags: list[str] = []
    names = [_to_cn_label(str(item.get("class") or "")) for item in detections if isinstance(item, dict)]
    if "台阶" in names:
        tags.append("stairs")
    if names.count("人") >= 4:
        tags.append("crowded")
    if hazard_level == "danger" and "immediate_hazard" not in tags:
        tags.append("immediate_hazard")
    return tags


def _extract_ocr_text(vision: str, goal_candidates: list[dict]) -> list[str]:
    tokens: list[str] = []
    for item in goal_candidates:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        if label:
            tokens.append(label)
    text = str(vision or "")
    for token in ("卫生间", "洗手间", "厕所", "WC", "服务台", "咨询台", "前台", "导诊台", "电梯", "出口", "安全出口"):
        if token.lower() in text.lower():
            tokens.append(token)
    deduped: list[str] = []
    for token in tokens:
        if token and token not in deduped:
            deduped.append(token)
    return deduped[:6]


def _structured_explore_candidates(goal_candidates: list[dict]) -> list[dict]:
    structured: list[dict] = []
    for item in goal_candidates:
        if not isinstance(item, dict):
            continue
        direction = str(item.get("direction") or "").strip().lower()
        if direction == "left":
            direction_code = "left_front"
            direction_label = "左前方"
        elif direction == "right":
            direction_code = "right_front"
            direction_label = "右前方"
        elif direction == "up":
            direction_code = "up_front"
            direction_label = "上方"
        else:
            direction_code = "front"
            direction_label = "前方"
        goal_type = str(item.get("goal_type") or item.get("type") or "").strip()
        semantic_type = {
            "厕所": "toilet",
            "服务台": "service_desk",
            "电梯": "elevator",
            "出口": "exit",
        }.get(goal_type, goal_type or "unknown")
        structured.append(
            {
                "type": semantic_type,
                "goal_type": goal_type,
                "label": str(item.get("label") or goal_type).strip(),
                "direction": direction_code,
                "direction_label": direction_label,
                "distance_level": "mid",
                "confidence": round(float(item.get("confidence") or 0.0), 3),
            }
        )
    return structured[:6]


def _explore_scene_type(goal_candidates: list[dict], detections: list[dict], risk_tags: list[str]) -> str:
    if any(tag in {"stairs", "immediate_hazard"} for tag in risk_tags):
        return "risk_avoidance"
    if goal_candidates:
        return "wayfinding_sign"
    names = {_to_cn_label(str(item.get("class") or "")) for item in detections if isinstance(item, dict)}
    if "门" in names:
        return "near_target_confirmation"
    return "general_search"

def analyze_frame(img_bytes: bytes, task: str = "general") -> dict:
    task = normalize_vision_task(task)
    image_array, image_width, image_height = _decode_image(img_bytes)
    detect_imgsz = 512 if task == "traffic" else 640
    detections = detect_objects(image_array, image_width, image_height, imgsz=detect_imgsz)
    should_classify = task != "traffic" or not detections
    direction = classify_direction(image_array) if should_classify else {"direction": "unknown", "confidence": 0.0}
    direction_text = ""
    if float(direction.get("confidence") or 0.0) >= 0.55:
        direction_text = _direction_text(str(direction.get("direction") or ""))
    vision = _summarize_detections(detections)
    if direction_text:
        vision = (vision.rstrip("。") + f"，{direction_text}。").replace("，。", "。")
    hazard_level, alert = _hazard_from_detections(detections)
    if task == "traffic" and not alert:
        hazard_level, alert = _guidance_from_direction(direction)
    need_retake, retake_instruction = _retake_instruction(detections, direction, task)
    goal_candidates = _extract_goal_candidates(vision, detections) if task == "explore" else []
    risk_tags = _extract_risk_tags(detections, hazard_level) if task in {"traffic", "explore"} else []
    scene_type = _explore_scene_type(goal_candidates, detections, risk_tags) if task == "explore" else ""
    ocr_text = _extract_ocr_text(vision, goal_candidates) if task == "explore" else []
    structured_candidates = _structured_explore_candidates(goal_candidates) if task == "explore" else []
    image_quality = "poor" if need_retake else ("fair" if retake_instruction else "good")
    return {
        "vision": vision,
        "need_retake": need_retake,
        "retake_instruction": retake_instruction,
        "hazard_level": hazard_level if task in {"traffic", "explore"} else "",
        "alert": alert if task in {"traffic", "explore"} else "",
        "detections": detections,
        "direction": direction,
        "goal_candidates": goal_candidates,
        "risk_tags": risk_tags,
        "scene_type": scene_type,
        "candidates": structured_candidates,
        "ocr_text": ocr_text,
        "image_quality": image_quality if task == "explore" else "",
    }

async def analyze_frame_async(img_bytes: bytes, task: str = "general") -> dict:
    return await asyncio.to_thread(analyze_frame, img_bytes, task)
