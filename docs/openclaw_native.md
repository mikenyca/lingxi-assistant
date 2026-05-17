# 原生 OpenClaw 接入与联调

本文档说明如何在本项目中启动、配置并联调原生 OpenClaw。

## 接入形态

- `lingxi_backend/openclaw_runtime.py` 当前采用原生 OpenClaw 优先策略：
  - 优先通过 `openclaw-sdk` 连接 OpenClaw Gateway/Agent
  - 原生不可用时，退回应用内 embedded loop
- 即使走原生 OpenClaw，应用边界仍然保留：
  - `policy.py` 复核 proposal
  - `execution_gateway.py` 统一下发动作
  - `exploration.py` 不接受越权终态和未批准动作

## 需要准备的内容

- Python 3.10+
- 本项目依赖：`pip install -r requirements.txt`
- 原生 OpenClaw 运行环境：
  - 已安装 `openclaw-sdk`
  - 有可连接的 OpenClaw Gateway/Agent

## 环境变量

建议复制根目录 `.env.example` 为 `.env`，再按需填写。

重点变量：

- 应用本身：
  - `LINGXI_DATA_KEY`
  - `LINGXI_JWT_SECRET`
  - `LINGXI_DB_PATH`
  - `AMAP_WEB_API_KEY`
  - `DEEPSEEK_API_KEY`
- 原生 OpenClaw：
  - `OPENCLAW_AGENT_ID`
  - `OPENCLAW_SESSION_PREFIX`
  - `OPENCLAW_GATEWAY_WS_URL`
  - `OPENCLAW_OPENAI_BASE_URL`
  - `OPENCLAW_MODEL`

说明：

- `OPENCLAW_AGENT_ID` 默认值为 `indoor-exploration`
- `OPENCLAW_SESSION_PREFIX` 默认值为 `lingxi-explore`
- `OPENCLAW_GATEWAY_WS_URL` 默认值建议为 `ws://127.0.0.1:18789/gateway`

## 应用启动

项目启动入口仍然是根目录 `main.py`。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python main.py
```

`main.py` 现在会自动读取根目录 `.env`，并继续兼容 `.lingxi_secrets.json`。

## OpenClaw Agent 模板

项目提供了一个受控原生 Agent 模板：

- `docs/openclaw_agent.template.yaml`

用途：

- 固定 Agent ID 为 `indoor-exploration`
- 默认使用 `OPENCLAW_MODEL`
- 将工具权限保持在最小范围
- 明确要求 Agent 只返回结构化 JSON proposal，不直接越权执行

如果你使用的 OpenClaw 发行版字段与模板略有不同，可以保留这些语义约束，再按官方版本调整字段名。

## 本地 Gateway 联调

项目提供了本地联调脚本：

- `scripts/start_openclaw_gateway.ps1`

用途：

- 自动读取根目录 `.env`
- 补默认的 `OPENCLAW_AGENT_ID / OPENCLAW_SESSION_PREFIX / OPENCLAW_GATEWAY_WS_URL`
- 优先尝试执行：
  - `uv run openclaw start`
- 如果当前环境没有 `uv`，则尝试：
  - `openclaw start`

用法：

```powershell
.\scripts\start_openclaw_gateway.ps1
```

## 联调检查点

启动 OpenClaw Gateway 后，再启动灵犀应用，检查以下字段：

- `nav.agent_runtime.backend`
  - `native_openclaw_sdk` 表示已经走原生 OpenClaw
  - `embedded_openclaw_loop` 表示当前退回了应用内 loop
- `nav.agent_runtime.native_agent_id`
- `nav.agent_runtime.session_name`
- `nav.agent_runtime.runtime_state`

## 常见问题

### 1. 为什么没有走原生 OpenClaw？

常见原因：

- 未安装 `openclaw-sdk`
- Gateway 未启动
- `OPENCLAW_GATEWAY_WS_URL` 不可达
- 原生 Agent 返回内容不是可解析 JSON

这时运行时会自动退回 `embedded_openclaw_loop`。

### 2. 为什么原生 OpenClaw 也不能直接执行动作？

因为本项目要求原生 OpenClaw 只负责高层 proposal：

- 应用负责最终动作落地
- `policy.py` 负责安全与终态复核
- `execution_gateway.py` 负责动作协议和执行反馈

