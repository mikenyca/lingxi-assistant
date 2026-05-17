# 目录结构规范

本仓库采用“高内聚、低耦合、按职责归档”的目录划分方式。

## 一级目录规范

- `lingxi_backend/`：所有后端 Python 业务代码
- `docs/`：说明文档、目录规范、接口说明
- `models/`：运行时模型文件
- `scripts/`：启动或维护脚本
- `tests/`：单元测试与集成测试
- 根目录：仅保留启动入口、依赖清单、必要运行数据文件

## `lingxi_backend/` 内部规范

- `app.py`：应用装配、生命周期、路由注册
- `auth.py`：认证、资料、隐私域接口与逻辑
- `ai.py`：耳眼脑、联网检索、TTS、导航联动接口
- `navigation.py`：导航领域逻辑
- `task_service.py`：室内探索目标解析与 Goal 构建
- `perception_service.py`：室内 Observation 结构化与探索感知编排
- `world_state_service.py`：室内短时世界状态与动作反馈写回
- `execution_gateway.py`：动作计划下发与执行回执标准化
- `policy.py`：探索安全与策略规则
- `openclaw_runtime.py`：OpenClaw 风格高层决策器与模型适配
- `exploration.py`：探索运行时与显式状态机
- `vision.py`：本地视觉领域逻辑
- `shared.py`：跨模块共享工具与运行配置
- `static/`：由后端直接返回的静态页面资源

## 新增文件归属规则

- 新增 API 路由：优先放入已有业务域文件；只有当单文件职责明显过大时再拆新模块
- 新增共享工具：放入 `shared.py`，若形成独立稳定子域，可再拆分新共享模块
- 室内探索相关新增逻辑：优先归入 `task_service.py`、`perception_service.py`、`world_state_service.py`、`execution_gateway.py`、`policy.py`、`openclaw_runtime.py`、`exploration.py`
- 新增静态页面或前端资源：放入 `lingxi_backend/static/`
- 新增项目文档：放入 `docs/`
- 新增测试：放入 `tests/`，命名格式为 `test_*.py`
- 新增模型文件：放入 `models/`
- 新增启动脚本：放入 `scripts/`

## 禁止事项

- 不要把新业务代码直接堆到根目录
- 不要为同一能力同时保留“单体版本”和“模块化版本”两套实现
- 不要在根目录重复存放模型、页面、演示脚本等资源副本
- 不要新增职责不清晰的临时目录

## 重构后的维护原则

- 根目录保持简洁，只承担项目入口与顶层说明职责
- 业务代码改动优先在 `lingxi_backend/` 内完成
- 文档与代码结构保持同步，目录调整后必须同步更新 `README.md` 与相关说明文档
