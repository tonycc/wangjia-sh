# BINDING-CONTEXT-001-B：prepare API 与客户端迁移任务级实施计划

- 任务编号：BINDING-CONTEXT-001-B
- 任务名称：风格感知 render bindings prepare（持久化 preparation snapshot + 单个 binding-set token）与小程序迁移
- 状态：进行中（后端 prepare 快照 + binding-set token 代码级完成；R1 api-client 0.6.0 与小程序迁移待 STYLE-COVER-001-P2 统一执行）
- 总计划：[两项改造总实施计划](./2026-08-23-style-binding-cover-remediation-rollout-plan.md)
- 对应规格：[绑定解析上下文与渲染 token 身份贯通设计](../specs/2026-08-23-style-binding-context-propagation-design.md)
- 前置任务：BINDING-CONTEXT-001-A 已完成
- 后续任务：BINDING-CONTEXT-001-C（须完成客户端退出门禁）

## 1. 任务目标

新增风格感知的 render bindings prepare API。服务端在知道 style 和动态 solver slot 后，创建并持久化一份 `RenderBindingPreparationSnapshot`（含完整 slot 集、每 slot 内部 `binding_result_hash`、整包 `binding_set_hash`、过期时间），并签发单个 render-scope `bnd2` binding-set token（`bnd2.<preparation_id>.<hmac>`）。CreateRenderJob 显式绑定路径只校验该 token 对应的持久化快照，不逐 slot 重解析。同时完成 R1 api-client 0.6.0 和小程序迁移候选代码，最终稳定包发布、后端部署和客户端启用由 STYLE-COVER-001-P2 统一执行。

设计依据：所见即所得优先，prepare 结果视为短期不可变快照；不采用「per-slot hash 客户端回传作为真值」方案（详见规格 §5.1）。

R1 仍兼容旧客户端省略 `asset_bindings`，但新文档、新客户端和新测试不得继续使用兼容路径。layout/PreviewManifest 的旧 token 字段在 R1 只做 deprecated wire compatibility，不再是合法 render token；最终删除属于 C 阶段。

## 2. API 设计落点

新增：

```http
POST /api/v1/structure-snapshots/{snapshot_id}/render-bindings/prepare
```

请求至少包含：

- `style_template_id`；
- `structure_room_ids`（null=全部，非空=选中房间）。

响应至少包含：

- `binding_preparation_token`（单个 binding-set token）与 `expires_at`；
- structure snapshot、layout revision、style template；
- selected rooms 的完整 slot 集（展示用）；
- resolved/unresolved 判别联合（展示用）；
- 可选、客户端安全的最终预览 LOD，不包含内部 artifact hash/path。

提交渲染只回传 `binding_preparation_token`，不回传逐 slot 绑定或 hash。

## 3. 影响文件或模块

| 模块 | 预计文件 | 改动 |
| --- | --- | --- |
| prepare domain | 新 `rendering/binding_preparation.py` 或等价 service + preparation snapshot model/migration | solver、context、catalog、resolve、快照持久化、binding-set token 签发 |
| API/schema | floorplans/rendering router + schemas | prepare request/response 和错误模型 |
| token 验证 | rendering service、scenes/freezing | bnd2 scope/context/快照/artifact 校验（不重解析） |
| legacy 边界 | floorplans/scene compiler response | 旧 token 标记 deprecated，不再接受为 render token |
| 可观测 | metrics/logs | prepare、bnd1、None compat、stale reason 指标 |
| api-client | OpenAPI/generated/package | R1 累计到 0.6.0 |
| 小程序 | `wangjia-sh-app` | prepare → 展示 → create render 流程 |
| 文档 | miniapp integration、错误码、当前计划 | 新请求示例和刷新策略 |

## 4. 实施步骤

### 4.1 prepare service

- [x] 从结构快照加载当前 layout revision，按 selected rooms 运行 solver，得到完整动态 slot；禁止要求客户端预先提供 slot。（代码级完成）
- [x] 一次构造 `BindingResolverContextV2`、一次加载 ready assets，对所有 slot 确定性解析。（代码级完成）
- [x] 持久化 `RenderBindingPreparationSnapshot`（完整 slot 集、每 slot 内部 `binding_result_hash`、resolved 钉定 derivation job 的 artifact snapshot、整包 `binding_set_hash`、过期时间），只存 `storage://` 句柄与内部 hash。（代码级完成）
- [x] 签发单个 render-scope `bnd2` binding-set token（`bnd2.<preparation_id>.<hmac>`）；unresolved 也随快照持久化，后续变 resolved 不影响本次提交。（代码级完成）
- [x] 执行前后复核 structure/layout/style context；并发变化返回 409 `binding_prepare_context_changed`，不返回混合版本结果。（代码级完成，P2-2）

### 4.2 API 与安全出参

- [x] 新增严格 Pydantic request/response，禁止客户端提交 resolver context/hash 作为真值。（代码级完成）
- [x] 预览 LOD 只返回签名 URL 和公开内容信息；`ai_control/appearance_ref` hash/path 永不下发。（代码级完成，P1-2 preview URL 用 design_model_storage）
- [x] 多房间响应保持 slot 唯一和稳定排序，完整包含 unresolved。（代码级完成）
- [x] 增加认证、租户隔离、snapshot/room/style 不存在和跨租户拒绝测试。（代码级完成）

### 4.3 CreateRenderJob bnd2 校验（不重解析）

- [x] 显式 `binding_preparation_token` 分支先校验 token、租户、用户、过期时间与快照 `binding_set_hash`。（代码级完成，P1-3 重算 binding_set_hash 常量时间比较）
- [x] 比较 structure、房间范围、layout revision、solver version；重建当前 context 只比较 `resolver_context_hash`，不逐 slot 重解析。（代码级完成，P2-1 solver 身份绑定版本常量）
- [x] resolved slot 按快照钉定的 asset/version/job 装载 artifact 并比较完整 hash；校验资产仍 active；全部通过后才冻结、扣额度和写 outbox，并在同事务标记 preparation 已消费。（代码级完成，P1-2/P1-5 fail-closed + P1-3 CAS 原子消费）
- [x] bnd1、layout/manifest preview scope token 返回 `asset_binding_scope_invalid` 或 stale，禁止静默转入 None compat。（代码级完成）
- [x] `asset_bindings=None` 暂保留并使用 A 阶段完整 context，增加调用计数和 client version 维度。（R1 分支保留兼容）

### 4.4 旧响应兼容

- [x] R1 暂不删除 layout/PreviewManifest 的 token 字段，OpenAPI标记 deprecated，并明确其不是 render token。（R1 分支保留）
- [x] 新代码不再从 layout/manifest 签发 render scope token；若为 wire compatibility 返回 token，必须使用不可提交的 preview scope。（R1 分支保留）
- [x] 当前文档和新测试只从 prepare 获取提交 token，防止兼容字段继续扩散。（代码级完成）

### 4.5 OpenAPI、api-client 与小程序

- [x] 与 #8 P1 汇总 R1 OpenAPI 候选，集成分支 package version 统一升 0.6.0，不提前单独合入 main或发布稳定包。（R1 分支已生成 0.6.0）
- [ ] 更新 `docs/api/miniapp-integration.md`：选择 style/rooms 后调用 prepare，请求示例必须提交完整 bindings。（跨仓/文档，待外部）
- [ ] 用集成分支生成的本地 tarball/候选包改造小程序，展示 prepare 返回的风格感知资产；stale/409 时自动重新 prepare 一次并提示用户。（跨仓小程序，待外部）
- [ ] 完成本地类型检查、开发者工具、多房间、全 unresolved、布局变更和 style 切换候选验收；稳定包、体验版和生产验收归 P2。（跨仓小程序，待外部）
- [ ] 记录客户端版本和 `asset_bindings=None/bnd1` 指标，为 C 阶段提供退出证据。（生产指标，待外部）

## 5. 验证方式

```sh
cd apps/api && uv run pytest tests/domains/rendering tests/domains/scenes tests/domains/scene_compiler tests/api
cd apps/api && uv run ruff check .
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/api-client run check:version-bump
npm run check:openapi-drift
git diff --check
```

候选跨仓验收必须记录：

- 小程序使用的精确 api-client 版本。
- prepare 与 render create 的请求 trace。
- style A token 提交 style B、layout revision 变化、artifact 重派生分别被拒绝。
- 成功任务冻结的 asset/job/artifact 与 prepare 所见一致。

## 6. 发布、兼容与回滚

- B 阶段与 #8 P1 同属 R1 候选开发，不单独发布 api-client；P2 统一发布 0.6.0、部署并观察。
- R1 后端继续兼容旧 `None`；不能在 P2 部署后立刻执行 C。
- 新 prepare 故障时可以让新客户端暂时停止创建任务并提示重试，不得回退接受 style-less token。
- bnd2 HMAC 密钥仍使用生产强制配置的服务端 secret；日志不得输出 token 文档中的内部 hash。

## 7. 完成条件

- prepare 是唯一合法 render token 签发入口（持久化快照 + 单个 binding-set token）。
- 显式 bnd2 路径完成 token/快照/context/artifact fail-closed 校验，不逐 slot 重解析。
- api-client 0.6.0 与小程序候选代码通过本地/开发者工具流程验收，稳定发布交由 P2。
- `asset_bindings=None` 与旧 token 指标已上线并开始观察。
- C 阶段尚未开始，旧字段和兼容路径仍保留但不用于新流程。
