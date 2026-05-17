# 灵犀助手 4.0

当前仓库已按“启动入口 / 后端包 / 静态资源 / 文档 / 脚本 / 测试 / 模型资源”重新整理，实际运行入口仍为根目录 `main.py`，但业务实现已经统一收敛到 `lingxi_backend/`。

## 当前技术栈

- 后端：FastAPI
- 前端：原生单页 HTML
- 对话：豆包优先，兼容千问文本模型
- Agent 决策：原生 OpenClaw SDK/Gateway 优先 + 应用内受控执行边界
- 视觉：本地 YOLO 推理
- 导航：高德 Web API + 本地导航状态机
- 室内探索：显式状态机 + Policy/Safety Service + 结构化事件链
- 语音：浏览器采集 + edge-tts
- 认证：SQLite + 加密存储 + JWT

## 重构后的目录结构

```text
灵犀助手4.0/
├─ lingxi_backend/
│  ├─ __init__.py
│  ├─ app.py
│  ├─ ai.py
│  ├─ auth.py
│  ├─ execution_gateway.py
│  ├─ exploration.py
│  ├─ navigation.py
│  ├─ openclaw_runtime.py
│  ├─ perception_service.py
│  ├─ policy.py
│  ├─ shared.py
│  ├─ task_service.py
│  ├─ vision.py
│  ├─ world_state_service.py
│  └─ static/
│     └─ index.html
├─ docs/
│  ├─ auth.md
│  ├─ openclaw_native.md
│  ├─ navigation.md
│  └─ structure.md
├─ models/
│  ├─ v2_main_brain.pt
│  └─ sidewalk_nav_brain.pt
├─ scripts/
│  ├─ start_lingxi.ps1
│  └─ start_openclaw_gateway.ps1
├─ tests/
│  ├─ test_auth_and_dialogue.py
│  └─ test_startup_integration.py
├─ backups/
├─ main.py
├─ start_lingxi.bat
├─ requirements.txt
├─ .env.example
├─ lingxi.db
└─ .lingxi_secrets.json
```

## 目录职责

### `lingxi_backend/`

后端主包，所有 Python 业务代码统一放在这里：

- `app.py`：应用装配、生命周期、健康检查、页面入口
- `auth.py`：认证、资料、隐私导出与删除
- `ai.py`：耳眼脑、联网问答、TTS、导航联动接口
- `execution_gateway.py`：动作计划与执行回执协议标准化，统一 `action_id`、确认模式和回执语义
- `exploration.py`：室内探索运行时，维护 Goal / Observation / WorldState / Action / Outcome
- `openclaw_runtime.py`：OpenClaw 风格高层决策器，默认通过 DeepSeek 模型做探索决策
- `task_service.py`：室内目标解析与 Goal 构建
- `perception_service.py`：探索感知编排与 Observation 结构化
- `world_state_service.py`：短时世界状态和动作反馈维护
- `navigation.py`：出行导航状态机、路线规划、偏航重算，以及探索桥接入口
- `policy.py`：Policy/Safety Service，统一管理低置信、风险停下、失败回退与升级规则
- `vision.py`：本地视觉模型加载、障碍分析，并输出结构化室内 Observation
- `shared.py`：配置、会话、联网工具、通用文本处理
- `static/index.html`：当前前端单页

### `docs/`

项目说明文档：

- `auth.md`：认证与资料接口说明
- `openclaw_native.md`：原生 OpenClaw 启动、配置与联调说明
- `navigation.md`：导航模块说明
- `structure.md`：目录划分规范与新增文件归属规则

### `scripts/`

仅放启动与辅助脚本。当前：

- `start_lingxi.ps1`：Windows 一键启动脚本
- `start_openclaw_gateway.ps1`：本地 OpenClaw Gateway 联调脚本

### `tests/`

测试代码统一放在这里：

- `test_auth_and_dialogue.py`：认证、资料、对话与视觉接口测试
- `test_startup_integration.py`：主应用启动与导航初始化集成测试

### `models/`

仅存放运行时需要的视觉模型文件。

## 启动方式

### 方式一：一键启动

1. 安装 Python 3.10 或更高版本
2. 双击运行根目录 `start_lingxi.bat`
3. 按提示输入：
   - `QWEN_API_KEY`
   - `DEEPSEEK_API_KEY`
   - `AMAP_WEB_API_KEY`
   - `LINGXI_DATA_KEY`
   - `TAVILY_API_KEY`
4. 脚本会自动创建 `.venv`、安装依赖并启动服务
5. 浏览器访问 `http://localhost:8080`

### 方式二：手动启动

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env

python main.py
```

- 推荐优先复制 `.env.example` 为 `.env` 后再启动
- `main.py` 会自动读取根目录 `.env`

## 关键运行说明

- `main.py` 现在只负责启动 `lingxi_backend.app`，不再承载业务实现
- 导航模块由应用 lifespan 在启动阶段统一初始化，不需要单独启动
- 前端页面已移动到 `lingxi_backend/static/index.html`
- 视觉模型只从 `models/` 目录读取，根目录不再保留重复模型文件
- 当前前端已支持两类导航体验：
  - 出行导航：地图路线 + 摄像头避障提醒
  - 室内探索：结构化事件链 + 主动视角引导 + 线索/风险状态展示

## 室内探索能力

- 当前 MVP 已支持的目标：
  - `厕所`
  - `服务台`
  - `电梯`
  - `出口`
- 当前实现方式：
  - 用户通过语音或快捷按钮发起探索目标
  - 后端将目标收敛成结构化 `Goal`
  - 探索运行时维护 `WorldState`、`Hypothesis`、`Action` 和 `Outcome`
  - `Policy/Safety Service` 统一处理风险停下、低置信禁导、失败回退与升级
  - 视觉层输出结构化 `Observation`，包含 `scene_type`、`candidates`、`ocr_text`、`risk`、`image_quality`
  - 前端按事件链循环调用：
    - `submit_goal`
    - `report_observation`
    - `request_action`
    - `report_action_result`
  - 导航卡片实时展示当前状态机阶段、风险、线索数量和动作建议
- 当前前端快捷入口：
  - `找厕所`：直接发起室内探索 MVP 流程
  - 其它目标建议直接语音说出，例如“带我去服务台”

## 室内探索架构

- 前端角色：
  - 负责连续抓拍、语音交互、动作播报和执行结果回传
- 后端角色：
  - `ai.py` 负责 HTTP 接口编排
  - `exploration.py` 负责探索状态机与世界状态推进
  - `openclaw_runtime.py` 负责原生 OpenClaw 接入与受控执行边界，优先通过 `openclaw-sdk` 连接 OpenClaw agent，失败时才退回应用内 loop
  - `execution_gateway.py` 负责动作计划标准化与执行回执归一化
  - `policy.py` 负责安全和策略判定
  - `vision.py` 负责感知结构化
  - `announce_only` 动作会优先使用设备方向与运动传感器生成真实执行回执
  - 原生 `OpenClaw` 现在优先通过 SDK/Gateway 执行；应用只向它暴露受控上下文和动作 proposal 边界
  - `exploration.py` 只接受经过 `policy.py` 复核后的 OpenClaw proposal，避免模型直接完成终态或绕过安全边界
  - `nav.agent_runtime` 会回传协议版本、工具规格、tool trace、runtime state、step history、observation budget 和最终决策来源，便于前端和调试侧观察 agent loop
  - 当模型不可用时，启发式兜底也会直接消费 `recovery_suggestion` 与方向切换提示
- 当前探索主状态：
  - `goal_parsed`
  - `search_hint`
  - `inspect_candidate`
  - `near_target_confirm`
  - `move_and_verify`
  - `blocked_or_risk`
  - `replan`
  - `complete`
  - `escalate`

## 原生 OpenClaw 联调

- 配置入口：
  - 复制 `.env.example` 为 `.env`
  - 填写 `OPENCLAW_AGENT_ID`、`OPENCLAW_SESSION_PREFIX`、`OPENCLAW_GATEWAY_WS_URL`
- Agent 模板：
  - `docs/openclaw_agent.template.yaml`
- 联调说明：
  - `docs/openclaw_native.md`
- 本地 Gateway 启动：

```powershell
.\scripts\start_openclaw_gateway.ps1
```

- 应用侧联调观察字段：
  - `nav.agent_runtime.backend`
  - `nav.agent_runtime.native_agent_id`
  - `nav.agent_runtime.session_name`
  - `nav.agent_runtime.runtime_state`

## 前端探索链路

```text
submit_goal
-> report_observation
-> request_action
-> 前端播报/执行动作
-> report_action_result
-> 下一轮 report_observation
```

- `submit_goal`：创建探索任务并返回首轮动作
- `report_observation`：上传关键帧或结构化 observation，推进状态机
- `request_action`：向后端请求当前阶段最优动作
- `report_action_result`：回传“动作已播报 / 已执行 / 用户确认 / 超时失败”等结果，触发再规划或继续
- 兼容说明：
  - 旧接口 `POST /api/navigation/explore` 仍保留，便于兼容旧前端或测试，但前端主链路已优先切到结构化事件接口
  - 更正式的结构说明见 `docs/exploration_api.md`

## 常见交互

- 出行导航
  - `开启导航模块，带我去人民广场`
  - `开启导航模块，找最近地铁站`
- 室内探索
  - `开启导航模块，带我去厕所`
  - `开启导航模块，带我去服务台`
  - `开启导航模块，带我去电梯`
  - `开启导航模块，带我去出口`
- 跟进控制
  - `继续探索`
  - `重新规划`
  - `重复`
  - `结束导航`

## 常用接口

- `GET /`：首页
- `GET /api/health`：健康检查
- `POST /api/auth/*`：认证相关接口
- `GET/POST /api/profile`：资料读取与更新
- `POST /api/eye`：本地视觉分析
- `POST /api/brain`：主对话与导航联动
- `POST /api/navigation/tick`：导航定位更新
- `POST /api/navigation/explore`：兼容版室内探索接口
- `POST /api/navigation/submit_goal`：提交室内探索目标
- `POST /api/navigation/report_observation`：上报结构化 observation 或图像
- `POST /api/navigation/request_action`：请求当前探索动作
- `POST /api/navigation/report_action_result`：回传动作结果
- `GET /api/mouth/tts`：TTS 播报
- `GET /static/app.css`：前端企业级样式资源

## 测试

```powershell
python -m unittest discover -s tests -p "test_*.py"
```

## 维护约定

新增文件请优先遵循 `docs/structure.md` 中的归属规范；如果某个功能已经能归入现有模块，请不要在根目录新增同类文件。
