# AI-RENDER-500 C1：恢复契约、配置与决策矩阵实施计划

状态: 已完成（2026-07-26）

父任务：[AI-RENDER-500 阶段 C 实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

详细设计：[阶段 C：针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md)

## 1. 目标

冻结阶段 C 的纯契约与配置基础：`RecoveryPolicyV1`、质量准入快照、修复区域/决策/比较报告 schema、稳定错误码及 issue-to-action 纯函数。此任务不创建数据库表、不调用供应商、不改动渲染 pipeline 的 selected 行为。

## 2. 涉及模块

- `apps/api/app/core/config.py`
- `apps/api/app/core/runtime_config.py`
- `apps/api/app/domains/admin/schemas.py`
- `apps/api/app/domains/admin/router.py`
- `apps/api/app/domains/rendering/config_freeze.py`
- `apps/api/app/domains/rendering/error_codes.py`
- `apps/api/app/domains/rendering/recovery_contracts.py`（新增）
- `apps/api/app/domains/rendering/recovery_planner.py`（新增）
- `apps/api/tests/domains/rendering/test_recovery_contracts.py`（新增）
- `apps/api/tests/domains/rendering/test_recovery_planner.py`（新增）
- `apps/api/tests/domains/rendering/test_service_freeze_config.py`
- `apps/api/tests/api/test_admin_config_routes.py`

## 3. 开发步骤

- [x] 增加恢复模式、预算、质量准入和模型配置的环境/管理端字段，默认 `off` 与 `EXTEND`。
- [x] 将恢复策略和准入证据写入 renderer config snapshot，并保持旧任务快照可读取。
- [x] 实现 Pydantic 契约、canonical JSON/hash 和 schema 校验。
- [x] 实现 issue 分类、动作优先级、Q3 UNKNOWN、预算与能力缺失处理的纯规划器。
- [x] 为 `execute` 实现 fail-closed 预检：Q3 GO/证据 hash、价格、bbox 能力、mask/seed 禁止、旧 refiner 互斥。
- [x] 增加稳定错误码、单元/API/冻结快照测试。
- [x] 导出 OpenAPI、生成 API client，并同步父计划状态。

## 4. 验证

```sh
cd apps/api
uv run pytest tests/domains/rendering -k "recovery or config_freeze or error_code"
uv run pytest tests/api/test_admin_config_routes.py
uv run pytest
uv run ruff check app tests
uv run python scripts/export_openapi.py
cd ../..
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm run check:openapi-drift
```

## 5. 完成条件

- [x] 所有 C1 checklist 均已实现并通过对应验证。
- [x] 同输入、同策略下 decision hash 稳定，`plan_only` 与 `execute` 不合并。
- [x] `EXTEND`、价格缺失、准入 hash 漂移、无 bbox 能力、mask/seed 或旧 refiner 共存时，`execute` 均 fail-closed。
- [x] 默认 `off` 的既有建单与渲染行为不变。
- [x] 父计划、MVP 主计划、规格索引和本任务状态已同步。

## 6. 验证记录

- 定向：`42 passed`（恢复契约、规划器、冻结快照、既有冻结服务和管理端配置 API）。
- 后端全量：`1897 passed`，仅现有弃用/测试密钥告警。
- 静态检查：`uv run ruff check .` 通过。
- 契约：OpenAPI 导出、`packages/api-client` 生成与 typecheck、`npm run check:openapi-drift` 均通过。
- 管理端：`npm run typecheck:admin` 通过。
