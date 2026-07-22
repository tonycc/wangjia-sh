# ROLLOUT-001 运营平台正式渲染链路开关实施计划

- 日期：2026-07-22
- 任务编号：ROLLOUT-001
- 任务名称：运营平台正式渲染链路开关
- 状态：进行中（步骤 6：微信开发者工具真实流程验收）
- 计划确认状态：已确认（2026-07-22）
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 前置调整：用户已确认不采用统计型 Shadow 准入，改为在正式上线前由运营平台为默认租户选择正式渲染链路。

## 1. 目标

让运营平台以一个租户级开关选择**新建**渲染任务的正式结果链路：`ai`（默认）或 `pbr`。不做用户、任务 ID、空间类型或百分比分桶；同一个任务只走一种主链，不向小程序展示双结果。

`pbr` 路由成功时将通过质量闸的 `pbr_base` 设为 selected；PBR 在可恢复失败时仅回退一次旧 AI 主链，保持一次配额扣减和一次用户通知。切换开关只影响之后创建的任务，既有任务的路由必须持久化冻结。

## 2. 范围与不变量

- 管理端仅增加一个“正式渲染链路”选择控件：`AI 主链` / `PBR 基础图`；默认 `AI 主链`。
- `pbr_base_pipeline_enabled` 保留为环境级部署安全门；运营选择 `PBR 基础图` 时，运行环境必须已启用该能力，否则拒绝保存配置。
- 复用现有 `RenderJob.render_strategy` 持久化 `ai | pbr`，创建后不可由运营开关覆盖；该列已由 RENDER-002 migration 落库，因此本任务不新增 schema migration，但需补 model 语义、schema 与 OpenAPI/client 同步。
- PBR 路由不得同时发起旧 AI；仅当 PBR 以可恢复错误终止时才调用一次旧 AI 回退。PBR 成功结果必须成为 selected，不能只停留在 candidate。
- PBR 回退、质量失败、对象存储失败和 worker 中断不得重复扣额、重复通知、改变已成功任务或泄漏双结果。
- Shadow run/case、盲评、分桶、AI 增强、旧链退役和多租户策略均不在本任务范围。

## 3. 涉及模块

- `apps/api/app/core/config.py`、`runtime_config.py`：租户级正式链路配置与安全校验；
- `apps/api/app/db/models.py`、`migrations/versions/`：冻结的 `RenderJob.render_pipeline` 与完成通知的原子领取标记；
- `apps/api/app/domains/rendering/`、`workers/tasks.py`：按冻结路由执行 PBR、selected 提升及一次性 AI 回退；
- `apps/api/app/domains/admin/`、`apps/admin-web/src/views/config/`：管理端配置 API、权限和交互提示；
- `apps/api/tests/`、`packages/api-client/`、小程序类型检查：回归、契约和生成产物。

## 4. 实施步骤

- [x] 1. 冻结 `render_pipeline=ai|pbr` 契约、PBR 失败回退分类、配额/通知不变量和默认值；补配置与状态机失败测试。验证：`pytest tests/core/test_config.py tests/core/test_runtime_config.py tests/domains/rendering/test_routing.py` 39 passed；受影响 Ruff 通过。
- [x] 2. 复用既有 `RenderJob.render_strategy` 作为冻结路由字段，接入创建任务与 API schema；确认 RENDER-002 的 `260721_render_002` migration 已覆盖该列，无需新增 migration；完成 OpenAPI/client 同步。验证：83 项受影响 pytest 通过；Ruff、OpenAPI 导出/client 生成、client typecheck、drift 与 `git diff --check` 通过。
- [x] 3. 实现正式 PBR 路由：通过质量闸后原子提升 PBR asset 为 selected；仅在可恢复 PBR 失败时走一次旧 AI 回退。验证：PBR primary 成功、可恢复 timeout 回退、fencing 失败不回退，以及 worker 的 PBR 成功不构造 AI / 回退仅执行一次 AI，共 135 项相关 pytest 通过；受影响 Ruff 通过。
- [x] 4. 实现运营平台单开关及运行环境能力校验；切换只影响新任务，既有任务路由不变。实现：开关归入“渲染参数”配置组，`pbr_base_pipeline_enabled` 固定为环境安全门，历史租户 JSON 中的同名字段不再覆盖运行时；未启用能力时拒绝保存 PBR。验证：128 项相关 pytest、受影响 Ruff、OpenAPI 导出/API client 生成与 typecheck、OpenAPI drift、管理端 typecheck 均通过。
- [x] 5. 完成重复消息、PBR/质量/存储/worker 失败、回退、配额、通知、selected 资产和开关切换测试；为满足重复消息下“只通知一次”的既定不变量，新增可空的 `render_done_notified_at` 与迁移，以原子领取替代仅靠 Redis 锁的顺序重投防护。该字段不改变历史任务或渲染结果，升级后仍为 `NULL`。验证：PBR 成功 selected、质量闸/存储/渲染器失败回退、fencing 不回退、worker PBR 成功/回退分支、创建时单次配额扣减、开关安全门、重复 worker 仅通知一次，104 项定向 pytest 通过；完整后端 pytest 1517 项收口通过，其中 9 项依赖 `.gitignore` 排除的本地二进制 renderer fixture 资产而明确跳过；Ruff、OpenAPI/API client、管理端/小程序 typecheck、管理端 lint、`git diff --check` 均通过。本地数据库已从 `260723_shadow_001_reconcile` 升级到 `260724_rollout_001`。另修复 Alembic 在进程内执行时错误禁用既有应用 logger 的测试顺序问题。
- [ ] 6. 在测试环境以默认租户分别执行 `ai` 与 `pbr` 各一个客厅和卧室真实流程；验证 PBR selected、AI 回退和切回 AI；同步计划状态。该步骤需在已登录的微信开发者工具和具备 PBR/Blender/对象存储能力的测试环境中完成，工程侧已具备执行条件。

## 5. 验收标准

- 默认配置为 `ai`，新任务与当前正式链行为一致。
- 切为 `pbr` 后，新任务按冻结路由产出质量通过的 PBR selected 资产；旧任务不受影响。
- PBR 可恢复失败只触发一次 AI 回退；整个任务只扣一次额度、只发送一次通知、只返回一个 selected 结果。
- 运营切回 `ai` 后，后续任务立即恢复旧 AI 主链；无需数据回滚。
- 全量受影响测试、ruff、Alembic、OpenAPI/client、管理端/小程序检查和 `git diff --check` 通过。

## 6. 上下游影响

- 替代 SHADOW-001 原本作为 ROLLOUT-001 前置的统计型准入，但不改变 PBR 默认关闭和可回退原则。
- ENHANCE-001 仍须在 PBR 正式路由稳定后另行评估；RETIRE-001 继续冻结。
