# 导航模块说明

## 当前位置

导航逻辑现在统一位于：

- `lingxi_backend/navigation.py`

它由主应用 `lingxi_backend/app.py` 在启动阶段初始化，并通过 `ai.py` 中的接口与对话流程联动。

## 相关接口

- `POST /api/brain`
- `POST /api/navigation/tick`
- `POST /api/navigation/submit_goal`
- `POST /api/navigation/report_observation`
- `POST /api/navigation/request_action`
- `POST /api/navigation/report_action_result`
- `GET /api/health`

## 运行方式

导航不再需要独立启动脚本或单独进程，直接运行根目录 `main.py` 或 `start_lingxi.bat` 即可。

## 验收方式

访问 `GET /api/health`，确认返回中包含：

- `navigation_initialized`
- `navigation_status`

当 `navigation_initialized` 为 `true` 时，说明导航模块已经随主应用完成加载。

## 模块拆分

- `navigation.py`
  - 负责出行导航状态机、路线规划、偏航重算
- `task_service.py`
  - 负责室内目标解析、Goal 构建
- `perception_service.py`
  - 负责室内 observation 结构化和探索感知编排
- `world_state_service.py`
  - 负责短时世界状态更新、动作反馈写回
- `execution_gateway.py`
  - 负责动作计划、挂起动作和执行回执的标准化
- `policy.py`
  - 负责风险停下、低置信门限、重规划与升级
- `openclaw_runtime.py`
  - 负责高层动作建议与阶段决策，默认通过 DeepSeek 模型驱动
- `exploration.py`
  - 负责室内探索状态机与 Action/Outcome 生成

## 室内探索链路

```text
submit_goal
-> report_observation
-> request_action
-> execution gateway 标准化 action_plan
-> report_action_result
-> 下一轮 report_observation
```

- `report_action_result` 现支持更真实的执行结果来源：
  - `spoken`
  - `executed`
  - `confirmed`
  - `failed`
  - `timeout`
- `OpenClaw` 现在会额外读取短时记忆摘要：
  - 连续多轮 observation
  - 目标方向置信变化趋势
  - 多方向对比摘要
  - 方向竞争强度与切换阈值提示
  - 最近动作下发
  - 最近 execution receipt
  - 结构化的 failure pattern、失败类型分类和失败恢复建议
- `OpenClaw` 现在优先走原生接入：
  - 优先通过 `openclaw-sdk` 连接本地或远端 OpenClaw Gateway/Agent
  - 原生 OpenClaw 不可用时，才退回应用内受控 agent loop
  - 无论原生还是回退模式，`exploration.py` 都会先经过 `policy.py` 复核，再接受 proposal
  - 工具协议已升级为显式 `ToolSpec / ToolExecutor`
  - 运行时会回传 `backend`、`native_agent_id`、`session_name`、`runtime_state`、`step_history`、观测预算、工具预算和 fallback 原因，方便调试和前端展示
  - 启动和联调说明见 `docs/openclaw_native.md`
- 即使 `OpenClaw` 不可用，启发式兜底也会读取 `recovery_suggestion` 来决定：
  - 重试当前动作
  - 切换方向
  - 重规划
  - 升级求助
- 无模型时还会结合：
  - `switch_threshold_hint` 判断是否真的切方向
  - `recovery_priority` 生成更短促的高优先级恢复提示
- `announce_only` 动作现在优先走真实设备回执：
  - 转向使用 `DeviceOrientation`
  - 抬镜头使用 `DeviceOrientation.beta`
  - 前进几步使用 `DeviceMotion` 步数近似
- 详细字段和数据结构草案见：
  - `docs/exploration_api.md`

## 常见导航交互

- `开启导航模块，带我去人民广场`
- `开启导航模块，找最近地铁站`
- `开启导航模块，带我去厕所`
- `带我去服务台`
- `下一步`
- `重复`
- `重新规划`
- `取消导航`

如果浏览器没有提供定位，导航模块会继续通过语音追问当前位置，不需要额外启动别的导航进程。
