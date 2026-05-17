# 室内探索 API 与数据结构草案

## 目标

- 将室内探索从“单接口图像问答”收敛为“结构化事件闭环”
- 让前端、感知、状态机、策略层使用稳定的数据契约交互
- 便于后续扩展到医院科室、校园楼栋、地铁出口等场景

## 服务分层

- `Task Service`
  - 负责目标归一化、Goal 构建、替代目标定义
- `Perception Service`
  - 负责关键帧分析、Observation 结构化、感知结果兼容格式转换
- `World State Service`
  - 负责短时世界状态维护、动作反馈写回、用户配合状态记录
- `Execution Gateway`
  - 负责 ActionPlan 下发、挂起动作跟踪、ActionResult 标准化
- `Policy/Safety Service`
  - 负责风险停下、低置信门限、完成条件、失败回退与升级
- `OpenClaw Agent Runtime`
  - 负责高层阶段决策、动作建议、失败后的再规划建议
- `Exploration Runtime`
  - 负责显式状态机推进，并将 OpenClaw 建议与策略/安全规则合并

## 核心状态

- `goal_parsed`
- `search_hint`
- `inspect_candidate`
- `near_target_confirm`
- `move_and_verify`
- `blocked_or_risk`
- `replan`
- `complete`
- `escalate`

## 事件链

```text
submit_goal
-> report_observation
-> OpenClaw 决策建议
-> request_action
-> Execution Gateway 生成 action_id / feedback 协议
-> 前端播报或执行动作
-> report_action_result
-> OpenClaw 决策建议
-> 下一轮 report_observation
```

## 数据结构

### Goal

```json
{
  "type": "toilet",
  "label": "厕所",
  "priority": "high",
  "acceptable_alternatives": ["服务台", "总导览图"],
  "success_criteria": [
    "至少连续两轮看到一致线索，或出现高置信图标/导视",
    "存在可执行的下一步方向或近目标确认",
    "未触发高风险或误导约束"
  ]
}
```

### Observation

```json
{
  "scene_type": "wayfinding_sign",
  "candidates": [
    {
      "type": "toilet",
      "goal_type": "厕所",
      "label": "卫生间",
      "direction": "left_front",
      "direction_label": "左前方",
      "distance_level": "mid",
      "confidence": 0.88
    }
  ],
  "ocr_text": ["卫生间"],
  "risk": [],
  "image_quality": "good",
  "summary": "左前方看到卫生间导视"
}
```

### WorldState

```json
{
  "current_state": "near_target_confirm",
  "searched_directions": ["上方", "左侧"],
  "risk_regions": [],
  "failure_count": 1,
  "user_cooperation": "confirmed",
  "fallback_target": "",
  "last_scene_type": "wayfinding_sign",
  "last_image_quality": "good",
  "last_action_status": "confirmed",
  "last_execution_source": "user_confirmation",
  "last_execution_note": "用户已确认目标位置。",
  "target_confirmed": true
}
```

### ActionPlan

```json
{
  "action_id": "act-3",
  "phase": "near_target_confirm",
  "action_type": "move",
  "command": "approach_target",
  "speech_text": "请朝左前方靠近，并把镜头对准标识再确认一次。",
  "params": {
    "direction": "left_front"
  },
  "source": "openclaw",
  "feedback": {
    "requires_confirmation": true,
    "frontend_mode": "confirm_target",
    "expected_statuses": ["confirmed", "timeout"],
    "timeout_ms": 15000
  }
}
```

### ActionResult

```json
{
  "action_id": "act-3",
  "phase": "near_target_confirm",
  "action_type": "move",
  "command": "approach_target",
  "execution_status": "confirmed",
  "source": "user_confirmation",
  "note": "用户已确认目标位置。",
  "sensor_mode": "",
  "device_feedback": {},
  "auto_detected": false,
  "user_confirmed": true,
  "target_confirmed": true,
  "success": true,
  "matched_pending_action": true
}
```

### Outcome

```json
{
  "status": "success",
  "reason": "user_confirmed_target",
  "should_replan": false,
  "should_escalate": false
}
```

### AgentRuntime

```json
{
  "enabled": true,
  "engine": "openclaw",
  "model": "deepseek-reasoner",
  "last_decision": {
    "phase": "near_target_confirm",
    "reason": "当前已有高置信目标线索，优先靠近确认。",
    "agent_confidence": 0.82
  }
}
```

### ShortTermMemory

```json
{
  "summary": "目标:厕所；阶段:inspect_candidate；候选方向:左前方；线索:左前方出现卫生间线索；最近动作:inspect_candidate；最近回执:executed(设备)；近期事件:observation:search_hint 左前方看到卫生间导视 | action:inspect_candidate inspect_candidate -> 请先观察左前方导视牌下方的门牌信息。",
  "recent_events": [
    {"type": "goal", "state": "search_hint", "detail": "启动室内探索，目标是厕所"},
    {"type": "observation", "state": "search_hint", "detail": "左前方看到卫生间导视"},
    {"type": "action", "state": "inspect_candidate", "detail": "inspect_candidate -> 请先观察左前方导视牌下方的门牌信息。"},
    {"type": "receipt", "state": "move_and_verify", "detail": "turn_left:executed"}
  ],
  "observation_trend": {
    "last_scene_type": "wayfinding_sign",
    "recent_summaries": ["左前方看到卫生间导视"],
    "recent_directions": ["左前方"],
    "recent_risks": [],
    "stable_candidate_direction": "左前方",
    "stable_candidate_count": 2,
    "recent_direction_confidences": [
      {"direction": "左前方", "confidence": 0.72},
      {"direction": "左前方", "confidence": 0.81},
      {"direction": "左前方", "confidence": 0.88}
    ],
    "dominant_direction": "左前方",
    "dominant_direction_confidences": [0.72, 0.81, 0.88],
    "confidence_trend": "rising",
    "direction_strategy_hint": "hold_direction",
    "direction_profiles": [
      {
        "direction": "左前方",
        "confidences": [0.72, 0.81, 0.88],
        "trend": "rising",
        "latest_confidence": 0.88,
        "is_dominant": true
      },
      {
        "direction": "右前方",
        "confidences": [0.84, 0.68],
        "trend": "falling",
        "latest_confidence": 0.68,
        "is_dominant": false
      }
    ],
    "direction_comparison_summary": "左前方:rising(0.72->0.81->0.88) | 右前方:falling(0.84->0.68)",
    "suggested_switch_direction": "",
    "runner_up_direction": "右前方",
    "runner_up_confidence": 0.68,
    "competition_gap": 0.2,
    "competition_strength": "clear_lead",
    "switch_threshold_hint": "keep_current_direction"
  },
  "action_history": {
    "recent_commands": ["turn_left", "inspect_candidate"],
    "last_action_id": "act-4",
    "last_action_command": "inspect_candidate",
    "last_action_source": "openclaw"
  },
  "receipt_history": {
    "recent_statuses": ["executed", "spoken"],
    "last_receipt_status": "executed",
    "last_receipt_source": "device_sensor",
    "auto_detected_count": 1,
    "matched_receipt_count": 1
  },
  "failure_pattern": {
    "fail_count": 1,
    "recent_failure_reasons": ["insufficient_evidence"],
    "recent_failure_types": ["low_confidence"],
    "failure_type_counts": {"low_confidence": 1},
    "dominant_failure_type": "low_confidence",
    "recovery_suggestion": "replan",
    "recovery_reason": "当前线索长期低置信，建议切换高价值线索或重新规划。",
    "recovery_priority": "medium",
    "replan_count": 1,
    "risk_count": 0,
    "escalate_count": 0
  }
}
```

### ExecutionGateway

```json
{
  "sequence": 3,
  "pending_action_id": "act-3",
  "last_plan": {
    "action_id": "act-3",
    "command": "approach_target"
  },
  "last_receipt": {
    "action_id": "act-3",
    "execution_status": "confirmed",
    "matched_pending_action": true
  }
}
```

## 接口

### `POST /api/navigation/submit_goal`

- 作用：
  - 创建探索任务并返回首轮动作
- 表单字段：
  - `goal_type`
  - `query`
  - `lang`
  - `session_id`
  - `auth_token`

### `POST /api/navigation/report_observation`

- 作用：
  - 上传关键帧或结构化 observation，推进状态机
- 表单字段：
  - `query`
  - `goal_type`
  - `observation_json`
  - `image`
  - `lang`
  - `session_id`
  - `auth_token`
- 说明：
  - `image` 与 `observation_json` 至少传一个
  - 如传入 `image`，后端通过 `Perception Service` 自动生成结构化 observation

### `POST /api/navigation/request_action`

- 作用：
  - 获取当前阶段的最优动作
- 表单字段：
  - `lang`
  - `session_id`
  - `auth_token`

### `POST /api/navigation/report_action_result`

- 作用：
  - 回传动作播报、执行、确认或失败结果
- 表单字段：
  - `result_json`
  - `lang`
  - `session_id`
  - `auth_token`

## `execution_status` 枚举

- `spoken`
  - 前端已播报动作，但尚未拿到用户执行确认
- `executed`
  - 用户或前端已完成动作
- `confirmed`
  - 用户已确认目标或动作完成
- `failed`
  - 动作执行失败
- `timeout`
  - 在当前轮次中未能确认动作完成

## Execution Gateway 说明

- 每个下发动作都会生成唯一 `action_id`
- 前端回执应尽量带回相同 `action_id`
- `matched_pending_action=true` 表示该回执与当前挂起动作一致
- `announce_only` 动作现在可声明真实设备回执模式：
  - `device_turn`
  - `device_pitch`
  - `device_steps`
- OpenClaw 在做下一轮决策时会同时看到：
  - `world_state`
  - `last_action`
  - `last_outcome`
  - `short_term_memory.summary`
  - `short_term_memory.recent_events`
  - `short_term_memory.observation_trend`
  - `short_term_memory.action_history`
  - `short_term_memory.receipt_history`
  - `short_term_memory.failure_pattern`
  - `execution_gateway.last_receipt`

## Agent 决策说明

- OpenClaw Agent Runtime 只负责高层动作建议，不直接替代：
  - 感知结构化
  - 风险停下
  - 状态机终态控制
- 当前实现已从“单次 JSON 决策”升级为“应用内受控多步 agent loop”：
  - 先通过内部工具协议读取上下文
  - 再请求应用下发动作 proposal
  - 真正执行仍由应用内 `Execution Gateway` 完成
  - 每轮会回传 `runtime_state`，记录本次 agent loop 的状态、步数预算、工具预算和 fallback 原因
- 当前默认接入方式为“原生 OpenClaw 优先”：
  - 优先通过 `openclaw-sdk` 连接 OpenClaw Gateway/Agent
  - 当原生实例不可用、未安装 SDK 或返回不可解析结果时，退回应用内受控 loop
- 当前默认模型：
  - `OPENCLAW_MODEL=deepseek-reasoner`
- 需要的环境变量：
  - `DEEPSEEK_API_KEY`
  - `OPENCLAW_MODEL` 可选，默认 `deepseek-reasoner`
- 典型职责：
  - 在线索不足时建议继续扫描还是重规划
  - 在线索较强时建议复核还是靠近确认
  - 在动作反馈后建议继续验证、切换方向或升级求助
- 为了减少只看最新一帧的短视决策，OpenClaw 会额外读取：
  - 多轮 observation 摘要
  - 目标方向的最近置信序列与变化趋势
  - 多方向对比摘要与建议切换方向
  - 主方向与次优方向的竞争强度、差值和切换阈值提示
  - 最近动作下发记录
  - 最近 execution receipt
  - 压缩后的短时记忆摘要
  - 结构化的 observation/action/receipt/failure 分层记忆
  - 失败类型分类、主要失败模式和恢复建议
- 应用内 OpenClaw 工具协议当前包含：
  - `read_goal`
  - `read_world_state`
  - `read_observation`
  - `read_short_term_memory`
  - `read_execution_context`
  - `read_hypotheses`
  - `use_default_decision`
  - `request_execution_action`
  - `request_replan`
  - `request_escalate`
- 工具协议实现已升级为显式运行时结构：
  - `ToolSpec` 负责声明工具名、输入 schema、执行器类型
  - `ToolExecutor` 负责在应用内受控执行工具并返回只读结果或 proposal
- OpenClaw runtime 当前额外暴露：
  - `backend`
  - `native_agent_id`
  - `session_name`
  - `protocol`
  - `tool_trace`
  - `runtime_state.status`
  - `runtime_state.step_budget`
  - `runtime_state.tool_budget`
  - `runtime_state.observation_budget`
  - `runtime_state.tools_used`
  - `runtime_state.fallback_reason`
  - `runtime_state.step_history`
  - `runtime_state.final_decision_source`
- 工具协议边界：
  - OpenClaw 只能读取上下文或请求动作 proposal
  - 不能直接修改 `world_state`
  - 不能直接推进终态
  - 不能绕过 `policy.py`
  - 不能直接操作前端设备或跳过 `Execution Gateway`
- `exploration.py` 在接收 OpenClaw proposal 后，会先经过 `policy.py` 复核：
  - `complete` 只有在默认链路本就允许完成时才可通过
  - `seek_human_help` 只能在 `escalate` 语义下通过
  - `stop_navigation` 只能在 `complete` 语义下通过
  - 不合规 proposal 会回退到默认兜底动作
- 当 `OpenClaw` 不可用或未覆盖默认动作时，启发式兜底也会直接消费：
  - `failure_pattern.recovery_suggestion`
  - `failure_pattern.recovery_reason`
  - `observation_trend.suggested_switch_direction`
  - `observation_trend.switch_threshold_hint`
  - `observation_trend.competition_strength`
  - `failure_pattern.recovery_priority`
- 启发式兜底的额外行为：
  - `switch_threshold_hint=switch_candidate_ready` 时，会优先切到建议方向
  - `switch_threshold_hint=keep_current_direction` 时，会优先保持当前方向继续验证
  - `recovery_priority=high` 时，恢复语音会更短、更直接

## 前端建议

- 转向动作：
  - 优先根据 `DeviceOrientation` 回传 `executed`
- 抬镜头动作：
  - 优先根据 `DeviceOrientation.beta` 回传 `executed`
- 向前靠近几步：
  - 优先根据 `DeviceMotion` 的步数估计回传 `executed`
- 设备无权限、无传感器或超时：
  - 回退为 `spoken`
- 候选复核、靠近目标、求助切换等动作：
  - 优先通过确认交互回传 `executed` 或 `confirmed`
- 目标已确认：
  - 使用 `target_confirmed=true`
- 用户未按提示完成确认类动作：
  - 使用 `execution_status=timeout`

## 兼容性

- 旧接口 `POST /api/navigation/explore` 仍保留
- 新前端主链路应优先使用结构化事件接口
