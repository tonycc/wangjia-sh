# BINDING-CONTEXT-001-C：资产绑定必填干净切换任务级plans

- 任务编号：BINDING-CONTEXT-001-C
- 任务名称：删除 None/bnd1/旧 asset_bindings/layout-manifest token 兼容，强制单个 binding_preparation_token
- 状态：进行中（本仓完成、跨仓待验收：binding_preparation_token 必填、删除 bnd1/None 重解析/旧逐 slot asset_bindings、测试统一先 prepare 已落地；api-client 稳定发布与跨仓小程序验收仍待 STYLE-COVER-001-P3 / 外部完成）
- 总计划：[两项改造总plans](./2026-08-23-style-binding-cover-remediation-rollout-plan.md)
- 对应规格：[绑定解析上下文与渲染 token 身份贯通设计](../specs/2026-08-23-style-binding-context-propagation-design.md)
- 前置任务：BINDING-CONTEXT-001-B（本仓完成、跨仓待验收）
- 协调任务：与 STYLE-COVER-001-P3 共用 R2 发布列车；现行对接基线已至 **0.8.0**

## 1. 任务目标

在新小程序稳定使用 prepare/bnd2 后完成 R2 绑定契约候选代码：`CreateRenderJobRequest.binding_preparation_token` 改为必填，删除服务端 None 重解析、bnd1 验证、旧的逐 slot `asset_bindings` 字段、layout/PreviewManifest token 字段和多签发入口，让 prepare 持久化快照 + 单个 binding-set token 成为唯一渲染提交方式。稳定 api-client 0.7.0 发布和应用部署由 STYLE-COVER-001-P3 统一执行。

## 2. 开始门禁

以下条件必须全部满足：

- 生产 `asset_bindings=None` 连续一个观察周期为 0，或全部调用方有明确升级记录。
- bnd1/render scope invalid 请求已降为 0。
- 小程序线上有效版本均固定使用 api-client 0.6.0 prepare 流程。
- 服务端直接调用和 Mock adapter 测试已具备“先 prepare、后 create”的 helper。
- R2 与 STYLE-COVER-001-P3 的 OpenAPI 变更和 api-client 0.7.0 发布窗口已冻结。

## 3. 影响文件或模块

| 模块 | 预计文件 | 改动 |
| --- | --- | --- |
| request schema | `rendering/schemas.py` | `binding_preparation_token` 必填，删除旧逐 slot `asset_bindings` |
| rendering/freezing | service + `scenes/freezing.py` | 删除 None/server_compat 分支和相关状态 |
| token | `binding_token.py`、layout/compiler signer | 删除 bnd1 与非 prepare 签发代码 |
| layout/manifest schema | floorplans/scene compiler schemas | 删除 `binding_token` 响应字段和 response subtype |
| tests | rendering/freezing/floorplans/compiler/API | 测试统一先 prepare，不硬编码 slot |
| 契约/客户端 | OpenAPI/api-client/miniapp docs | 与 #8 P3 累计 0.7.0 |

## 4. 实施步骤

- [ ] 保存并审核 R1 退出指标、客户端版本和直接调用方清单，作为切换证据附在本计划。（生产指标，待外部）
- [x] 将 `binding_preparation_token` 改为必填；缺字段由 Pydantic 返回 422，旧逐 slot `asset_bindings` 字段删除。（代码级完成，R2 分支）
- [x] 删除 `asset_binding_refs=None`、`resolution_source=server_compat` 和冻结增量重解析代码。（代码级完成，R2 分支）
- [x] 删除 bnd1 签发/验证分派及兼容测试，只保留 bnd2 render scope。（代码级完成，R2 分支）
- [x] 删除 `LayoutAssetBinding.binding_token`、PreviewManifest 响应 token subtype及对应动态签发逻辑。（代码级完成，R2 分支）
- [x] 保留 layout/manifest 内容 binding 和预览 LOD，但文档明确提交 token 只来自 prepare。（代码级完成，R2 分支）
- [x] 重写单步 Mock adapter/service 测试：先调用共享 preparation service 获取动态 slot，再创建 RenderJob；禁止为了测试恢复 optional DTO。（代码级完成，R2 分支；eval_lib 同步适配）
- [x] 清理 metrics 中仅用于兼容窗口的 None/bnd1 统计，保留 stale/scope/result/artifact 原因指标。（代码级完成，R2 分支）
- [x] 与 #8 P3 汇总 R2 OpenAPI 候选，将集成分支 package version 从 0.6.0 升 0.7.0，重新生成客户端并准备小程序升级分支；不在本任务单独发布稳定包。（R2 分支已生成 0.7.0；稳定包发布与跨仓升级待 P3）
- [ ] 执行全量后端、契约和跨仓回归，更新计划与规格状态。（后端全量 2582 passed/ruff/drift/version gate 已通过；跨仓小程序验收待外部）

## 5. 验证方式

```sh
cd apps/api && uv run pytest tests/domains/rendering tests/domains/scenes tests/domains/scene_compiler tests/domains/floorplans tests/api
cd apps/api && uv run ruff check .
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/api-client run check:version-bump
npm run check:openapi-drift
rg -n "bnd1|server_compat|asset_bindings.*None|binding_token" apps/../development/api-integration/app packages/api-client/openapi.json docs/development/api-integration/miniapp-integration.md
git diff --check
```

`rg` 结果只允许出现在 migration/history、拒绝旧版本的错误说明或审计文档；运行时签发和当前 DTO 不得残留旧路径。

必须覆盖：

- 缺字段、空列表有 slot、缺失、多余、重复、跨房间和全 unresolved。
- style/context/result/artifact 各类漂移。
- 配额/outbox 在绑定失败时零副作用。
- 多房间动态 slot 的真实两步 service 测试。

## 6. 发布与回滚

- C 只完成 R2 绑定候选；#8 P3 是 R2 稳定包和应用切换的唯一发布任务。任一候选未通过，不发布 0.7.0。
- 后端、api-client 和小程序必须协调上线。仅回滚后端会让新客户端请求与旧 schema 不一致。
- 若 R2 上线后发现遗漏旧客户端，只能回滚整组 R2 应用与客户端；数据库 #8 contract 是否可回滚按 P3 备份策略执行。不能临时恢复接受 bnd1。

## 7. 完成条件

- [x] 本仓：所有 render create 请求都携带 prepare 签发的 `binding_preparation_token`（对应持久化快照）。
- [x] 本仓：运行时代码不存在 None 重解析、旧逐 slot `asset_bindings` 提交和 layout/manifest token 签发。
- [x] 本仓：OpenAPI / api-client 已反映干净切换；现行对接基线 **0.8.0**（历史 R2 列车曾为 0.7.0）。
- [ ] 跨仓：小程序固定精确 api-client 版本并完成 prepare→create 流程验收。
- [ ] 总计划与本计划在跨仓验收通过后才标「已完成」。

未勾选的跨仓项未完成前，本任务保持「进行中（本仓完成、跨仓待验收）」。
