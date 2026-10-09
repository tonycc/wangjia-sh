# #5 绑定上下文与 #8 全局封面治理总plans

> 部分内容已由[户型编辑器重构方案](../specs/2026-10-05-floorplan-editor-rebuild-design.md)取代：旧布局求解、改墙、prepare、在线场景编译与旧相机页面在 M3 删除；资产治理、历史冻结渲染及无关内容仍保留。原文作为历史记录，不再作为被取代功能的实施入口。

状态：进行中

权威设计：

- [绑定解析上下文与渲染 token 身份贯通设计（#5）](../../history/superseded-specs/2026-08-23-style-binding-context-propagation-design.md)
- [风格模板全局封面资产与平台治理设计（#8）](../specs/2026-08-23-style-cover-global-asset-design.md)

## 1. 计划目标

把两项大型改造拆成可独立验证的七个任务，按安全止血、兼容扩展、环境迁移、客户端退出和破坏性清理的顺序执行。每次只实施一个任务；前一任务未通过退出条件时，不开始依赖它的下一任务。

## 2. 任务清单与固定顺序

| 顺序 | 任务 | 状态 | 发布属性 |
| --- | --- | --- | --- |
| 1 | [STYLE-COVER-001-P0 权限止血](./2026-08-23-task-STYLE-COVER-001-P0-permission-containment-implementation-plan.md) | 已完成 | 可独立部署，不改公共 DTO |
| 2 | [BINDING-CONTEXT-001-A 解析上下文与 bnd2 基础](./2026-08-23-task-BINDING-CONTEXT-001-A-resolver-context-foundation-implementation-plan.md) | 已完成 | 后端内部兼容改造 |
| 3 | [STYLE-COVER-001-P1 全局封面基础能力](./2026-08-23-task-STYLE-COVER-001-P1-global-cover-foundation-implementation-plan.md) | 已完成 | R1 兼容扩展 |
| 4 | [BINDING-CONTEXT-001-B prepare API 与客户端候选](./2026-08-23-task-BINDING-CONTEXT-001-B-prepare-api-client-migration-implementation-plan.md) | 进行中（本仓完成、跨仓待验收） | 现行契约基线 0.8.0；小程序验收未完成 |
| 5 | [STYLE-COVER-001-P2 R1 发布、backfill 与客户端切换](./2026-08-23-task-STYLE-COVER-001-P2-backfill-client-cutover-implementation-plan.md) | 进行中（代码级完成，环境执行待外部） | R1 发布与环境任务 |
| 6 | [BINDING-CONTEXT-001-C 必填绑定切换候选](./2026-08-23-task-BINDING-CONTEXT-001-C-required-binding-cutover-implementation-plan.md) | 进行中（本仓完成、跨仓待验收） | 本仓已删 None/bnd1/旧 asset_bindings；跨仓验收待外部 |
| 7 | [STYLE-COVER-001-P3 R2 发布与旧封面清理](./2026-08-23-task-STYLE-COVER-001-P3-legacy-contract-cleanup-implementation-plan.md) | 进行中（代码级清理完成，R2 发布待外部） | R2 发布与 DB contract |

任务 3 与任务 4 在同一 R1 集成分支完成候选代码，任务 5 负责汇总、发布和环境执行。任务 6 在 R2 集成分支完成候选代码，任务 7 负责汇总发布、应用切换和数据库 contract。每项仍需分别完成代码、测试和状态记录。

## 3. 发布与 api-client 版本策略

> **当前事实（2026-08）**：本仓 `@tonycc/api-client` 对接基线为 **0.8.0**；渲染提交已为 prepare + 必填 `binding_preparation_token` 干净切换（无 `asset_bindings=None` / bnd1）。下文 R0–R2 为历史发布列车记录，勿再当作「尚未执行」的当前状态。

当前 `@tonycc/api-client` 基线为 `0.5.0`（计划起草时）。两项设计都存在必须跨部署观察的兼容窗口，不能把 expand、backfill、客户端迁移和 contract migration 放进同一次发布。

### R0：安全止血

- 只发布 STYLE-COVER-001-P0。
- 不修改 OpenAPI DTO，不升级 api-client。
- 允许全局风格写能力暂时只读，不能为了保持后台按钮可用而恢复 tenant 越权。

### R1：兼容扩展与客户端迁移

包含：

- BINDING-CONTEXT-001-A/B；
- STYLE-COVER-001-P1；
- STYLE-COVER-001-P2 的代码、脚本和客户端改造部分。

规则：

- 数据库只执行 expand migration，保留旧 cover 外键。
- 渲染请求仍兼容 `asset_bindings=None`，旧 layout/manifest 字段只标记 deprecated，不在本阶段删除。
- OpenAPI/API client 的累计变更统一使用 `0.6.0`，由 STYLE-COVER-001-P2 唯一发布。
- 为避免版本门禁把同一发布列车拆成多个 minor，R1 的生成契约必须在同一个集成分支/PR 中汇总后一次生成、一次 bump、一次发布；不得先把其中一项带 `0.6.0` 合入 main，再让下一项继续复用 `0.6.0`。

### R1 运行门禁

R1 部署后必须完成：

- MinIO 和腾讯云 COS 的封面 backfill、hash 对账与报告归档；
- 管理端完成平台/租户入口切换；
- 小程序固定升级并实际使用 render bindings prepare + `bnd2` binding-set token；
- 生产指标证明 `asset_bindings=None`、`bnd1`、旧 cover 路由和 legacy cover 双读已经退出；
- 至少跨越一个稳定发布观察周期。

### R2：破坏性清理

包含：

- BINDING-CONTEXT-001-C；
- STYLE-COVER-001-P3。

规则：

- `asset_bindings` 改为必填并删除旧 token 签发/兼容重解析。
- 执行 cover contract migration，删除旧 FK、旧路由和 `is_cover`。
- 两项破坏性 OpenAPI 变更在同一个 R2 集成分支汇总，由 STYLE-COVER-001-P3 将 `@tonycc/api-client` 从 `0.6.0` 升至 `0.7.0` 并唯一发布。
- R2 分为应用切换和数据库 contract 两个部署步骤：先让所有应用实例完全停止读取 legacy 列，再单独执行删列 migration；不得让自动迁移在新应用接管前先删列。
- 任一 R1 运行门禁未满足时，R2 整体不得开始。

## 4. 跨仓协调

小程序位于独立仓库 `tonycc/wangjia-sh-app`，R1/R2 必须分别执行：

1. 本仓从后端 schema 导出 OpenAPI并生成 api-client，禁止手改生成文件。
2. 发布唯一、不可覆盖的 api-client 版本。
3. 小程序固定精确版本升级，完成类型编译、开发者工具和体验版验收。
4. 本仓记录小程序已部署版本和验收证据，再推进对应退出门禁。

不能以“本仓测试通过”代替小程序跨仓切换完成。

## 5. 总体验收门禁

- P0 后 tenant subject 无法修改任何全局 StyleTemplate 或封面。
- 同一 slot 在相同 resolver context 下跨编译、prepare 和冻结选择一致。
- style/context/result/artifact 漂移全部 fail-closed，且客户端可通过重新 prepare 恢复。
- 全局封面对象无租户路径，C 端缓存身份稳定，租户参考图生命周期不影响封面。
- cover expand 与 contract 不在同一次 Alembic upgrade 中跨越外部 backfill。
- 全局封面不进入 AI style reference 或渲染 input hash。
- R2 后仓库、OpenAPI、api-client、admin-web、小程序和文档均不存在旧契约消费。

## 6. 状态维护规则

- 开始某任务时，将本文件表格和对应任务计划状态改为“进行中”。
- 每完成一个步骤立即勾选，不在验证前提前标记完成。
- 任务全部验证并完成文档同步后，才将其标记为“已完成”。
- 下一项任务在前一项完成后标记为“未开始（下一项）”。
- 环境 backfill、生产指标或跨仓发布未完成时，相关任务保持“进行中”，不能以代码合并代替完成。
