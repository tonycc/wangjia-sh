# SHADOW-001 步骤 5：管理端开关与 API 契约实施计划

- 日期：2026-07-22
- 任务编号：SHADOW-001-S05
- 任务名称：tenant shadow 开关、OpenAPI 与生成 client
- 状态：已完成
- 所属任务：[SHADOW-001 新旧链双轨影子评测实施计划](2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md)

## 目标与边界

把 `shadow_dual_pipeline_enabled` 暴露为现有管理端 `feature-flags` 的 tenant 级开关。默认关闭；只允许具备 `admin:config:write` 和 render/ops 模块权限的主体修改；更新后必须清除该 tenant 的运行时配置缓存。PBR 能力开关继续作为前置能力，不在本步骤改变其既有运维控制边界。

本步骤不创建/封存评测 run、不触发 PBR 队列、不调整并发或背压参数，也不修改正式渲染链。

## 涉及文件或模块

- `apps/api/app/domains/admin/schemas.py`、`router.py`：feature-flags request/response 与 tenant 配置写入。
- `apps/api/tests/api/test_admin_config_routes.py`、`tests/core/test_runtime_config.py`：默认值、权限/租户隔离及缓存刷新验证。
- `apps/api/scripts/export_openapi.py`、`packages/api-client/`：仅通过导出和生成更新 API 契约类型。
- `apps/admin-web/src/api/client.ts`、`src/views/config/index.vue`：管理端开关与高风险提示。

## 开发步骤

- [x] 1. 审核 feature-flags API、权限守卫、tenant runtime config 与管理端配置页现状。
- [x] 2. 在后端 schema/router 中增加 shadow flag 的读写、默认关闭和缓存失效路径。
- [x] 3. 更新管理端配置页：明确“仅影子评测、默认关闭、需先启用 PBR、不会切换用户结果”的风险提示。
- [x] 4. 导出 OpenAPI、生成 `packages/api-client` 类型；禁止手工修改生成产物，并同步管理端 client。
- [x] 5. 补齐 API、权限/租户隔离、缓存刷新与管理端 typecheck 验证。
- [x] 6. 运行受影响 pytest、OpenAPI 漂移检查、API client/admin typecheck、ruff 与 `git diff --check`；通过后同步计划状态。

## 验证方式

- GET 默认返回 `shadow_dual_pipeline_enabled=false`；PATCH 只修改当前 tenant，并在 `customized_fields` 中留痕。
- 无配置写权限或无 render/ops 模块权限的请求被拒绝；另一 tenant 的有效配置不变。
- PATCH 后无需等待 TTL，`get_effective_config` 立即读取新值；reset 后回退到环境默认值。
- OpenAPI、生成 client 与管理端 TypeScript 均可通过检查；界面文案明确该开关不切换 selected 资产或用户可见流量。

## 实现与验证记录

- 管理 API 的 GET/PATCH `feature-flags` 增加 `shadow_dual_pipeline_enabled`；未配置时直接返回环境默认值 `false`，PATCH 仅写当前 subject 的 tenant，并复用既有 `admin:config:write`、render/ops 权限守卫与 `invalidate_cache(tenant_id)`。
- 管理端“运营开关”页新增双轨影子评测开关和不可关闭的风险说明，明确它依赖 PBR 能力、只产生 candidate/审计证据，不会改变 selected 资产或用户可见结果。
- 执行 `cd apps/api && uv run python scripts/export_openapi.py` 与 `npm --workspace packages/api-client run generate`，由生成流程更新 `packages/api-client/openapi.json` 与 `src/generated/schema.d.ts`；管理端 inline admin client 同步新字段。
- 2026-07-22：`pytest tests/api/test_admin_config_routes.py tests/core/test_runtime_config.py -q`，`19 passed`；覆盖默认关闭、PATCH 后即时缓存失效、另一 tenant 回退默认值、缺少 `admin:config:write` 被拒。
- 2026-07-22：后端 ruff、API client typecheck、`check:openapi-drift`、`typecheck:admin`、`validate:ui`、`git diff --check` 均通过。

## 上下游影响

- 上游依赖步骤 3 对 `shadow_dual_pipeline_enabled` 的双重检查。
- 下游步骤 6 验证开关关闭的运行中 case 行为；步骤 7 的真实影子批次由该 tenant 开关授权。
