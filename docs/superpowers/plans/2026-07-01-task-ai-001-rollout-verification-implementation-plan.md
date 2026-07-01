# AI-001 Task 10 全链路回归与文档收口实施计划

**对应主计划任务:** `AI-001 / Task 10: 全链路回归、真实 smoke 与文档收口`

**状态:** 进行中（真实 smoke 待确认）

## 涉及文件

- `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- `docs/superpowers/plans/2026-06-30-task-ai-001-ai-model-registry-implementation-plan.md`
- `docs/superpowers/specs/README.md`

## 开发步骤

- [x] 执行后端全量验证：`pytest`、`ruff check .`、`alembic upgrade head`，并记录真实结果。
- [x] 执行前端与契约全量验证：管理端全量测试、typecheck、lint、UI 契约、OpenAPI drift、`packages/api-client` 与 `packages/shared-contracts` typecheck。
- [x] 执行旧字段/旧适配器残留搜索，确认运行时代码不再依赖 `ai_render_provider`、旧 provider API 或旧适配器符号。
- [ ] 评估真实 smoke 前置条件，区分可自动验证项与需要用户手动确认费用的步骤，并据实记录阻塞或完成情况。
- [x] 仅在验证结果允许的范围内更新 `specs/README.md`、主计划与 MVP 主计划中的状态、入口和验证记录，不提前标记未完成 smoke 为完成。

## 验证方式

- `cd apps/api && uv run pytest`
- `cd apps/api && uv run ruff check .`
- `cd apps/api && uv run alembic upgrade head`
- `npm --workspace apps/admin-web run test`
- `npm run typecheck:admin`
- `npm --workspace apps/admin-web run lint`
- `npm --workspace apps/admin-web run validate:ui`
- `npm run check:openapi-drift`
- `npm --workspace packages/api-client run typecheck`
- `npm --workspace packages/shared-contracts run typecheck`
- `rg -n "ai_render_provider|wanxiang_api_key|WanxiangImageRenderAdapter|TokenPlanImagesRenderAdapter|/config/ai-providers" apps packages --glob '!**/node_modules/**'`

## 上下游影响

- 这是收口任务，核心目标是验证 Task 1–9 的真实状态并同步到权威文档。
- 真实 smoke 涉及外部 AI 供应商费用与密钥，仅能在用户确认和环境可用时执行；若条件不满足，必须如实标记阻塞。
- 若全量验证暴露历史模块回归，需优先修复再更新文档，不得跳过失败项直接宣称计划完成。

## 执行结果

- 2026-07-01 后端全量验证通过：`cd apps/api && uv run pytest` 结果为 `676 passed, 1 warning`；期间修复了历史测试对默认模型前置校验、旧 `build_ai_renderer` 入口和伪造密文的残留依赖。
- 2026-07-01 后端静态校验通过：`cd apps/api && uv run ruff check .` 输出 `All checks passed!`；`cd apps/api && uv run alembic upgrade head` 成功，无 pending revision。
- 2026-07-01 前端与契约验证通过：`npm --workspace apps/admin-web run test` 为 `71 passed`，`npm run typecheck:admin`、`npm --workspace apps/admin-web run lint`、`npm --workspace apps/admin-web run validate:ui`、`npm run check:openapi-drift`、`npm --workspace packages/api-client run typecheck`、`npm --workspace packages/shared-contracts run typecheck` 全部通过。
- 2026-07-01 残留引用扫描通过：`rg -n "ai_render_provider|wanxiang_api_key|WanxiangImageRenderAdapter|TokenPlanImagesRenderAdapter|/config/ai-providers" apps packages --glob '!**/node_modules/**'` 返回 `No matches found`。
- 真实 smoke 尚未执行：需要用户在可用密钥环境中手动新增模型、执行基础连接测试、设为默认，并在确认费用后主动点击一次“实际生成测试”；在此之前，Task 10 保持进行中。
