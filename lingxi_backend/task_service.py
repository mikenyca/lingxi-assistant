from __future__ import annotations

import re
from typing import Any

INDOOR_GOAL_ALIASES = {
    "厕所": "厕所",
    "卫生间": "厕所",
    "洗手间": "厕所",
    "公厕": "厕所",
    "wc": "厕所",
    "WC": "厕所",
    "restroom": "厕所",
    "Restroom": "厕所",
    "服务台": "服务台",
    "咨询台": "服务台",
    "前台": "服务台",
    "导诊台": "服务台",
    "电梯": "电梯",
    "升降机": "电梯",
    "出口": "出口",
    "安全出口": "出口",
}
INDOOR_EXPLORE_GOALS = {"厕所", "服务台", "电梯", "出口"}
GOAL_CODE_MAP = {
    "厕所": "toilet",
    "服务台": "service_desk",
    "电梯": "elevator",
    "出口": "exit",
}
GOAL_ALTERNATIVES = {
    "厕所": ["服务台", "总导览图"],
    "服务台": ["总导览图"],
    "电梯": ["服务台", "总导览图"],
    "出口": ["服务台", "总导览图"],
}
GOAL_HINT_TOKENS = {
    "厕所": ("厕所", "卫生间", "洗手间", "公厕", "WC", "wc", "Restroom", "restroom"),
    "服务台": ("服务台", "咨询台", "前台", "导诊台"),
    "电梯": ("电梯", "升降机"),
    "出口": ("出口", "安全出口", "出入口"),
}


def clean_text(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text.strip(" ，,。！？!?；;：:\t\r\n")


def extract_goal(text: str) -> str | None:
    value = clean_text(text)
    if not value:
        return None
    for token in sorted(INDOOR_GOAL_ALIASES, key=len, reverse=True):
        if token in value:
            goal = INDOOR_GOAL_ALIASES[token]
            if goal in INDOOR_EXPLORE_GOALS:
                return goal
    return None


def is_exploration_request(text: str) -> bool:
    value = clean_text(text)
    goal = extract_goal(value)
    if "自主探索模式" in value or "探索模式" in value or "室内探索模式" in value:
        return True
    if not goal:
        return False
    return any(token in value for token in ("找", "去", "带我", "导航", "寻找", "前往", "我要", "我想"))


def build_goal(goal_type: str) -> dict[str, Any]:
    goal_label = clean_text(goal_type) or "目标"
    return {
        "type": GOAL_CODE_MAP.get(goal_label, "unknown"),
        "label": goal_label,
        "priority": "high",
        "acceptable_alternatives": GOAL_ALTERNATIVES.get(goal_label, []),
        "success_criteria": [
            "至少连续两轮看到一致线索，或出现高置信图标/导视",
            "存在可执行的下一步方向或近目标确认",
            "未触发高风险或误导约束",
        ],
    }


def exploration_query_for_goal(goal_type: str, query: str) -> str:
    clean_query = clean_text(query)
    clean_goal = clean_text(goal_type)
    if clean_query:
        return clean_query
    if clean_goal:
        return f"开启导航模块，带我去{clean_goal}"
    return ""
