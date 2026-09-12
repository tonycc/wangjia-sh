# BINDING-CONTEXT-001-B：prepare API 与客户端迁移任务级plans

- 任务编号：BINDING-CONTEXT-001-B
- 任务名称：风格感知 render bindings prepare（持久化 preparation snapshot + 单个 binding-set token）与小程序迁移
- 状态：进行中（本仓完成、跨仓待验收：后端 prepare/bnd2 与契约干净切换已落地，对接基线 `@tonycc/api-client` **0.8.0**；小程序改造与开发者工具/多房间验收未完成）
- 总计划：[两项改造总plans](./2026-08-23-style-binding-cover-remediation-rollout-plan.md)
- 对应规格：[绑定解析上下文与渲染 token 身份贯通设计](../specs/2026-08-23-style-binding-context-propagation-design.md)
- 前置任务：BINDING-CONTEXT-001-A 已完成
- 后续任务：BINDING-CONTEXT-001-C（本仓干净切换已落地；任务整体仍为「进行中（本仓完成、跨仓待验收）」，见 C 计划）

## 1. 任务目标

新增风格感知的 render bindings prepare API。服务端在知道 style 和动态 solver slot 后，创建并持久化一份 `RenderBindingPreparationSnapshot`（含完整 slot 集、每 slot 内部 `binding_result_hash`、整包 `binding_set_hash`、过期时间），并签发单个 render-scope `bnd2` binding-set token（`bnd2.<preparation_id>.<hmac>`）。CreateRenderJob **仅**接受该 token 对应的持久化快照，不逐 slot 重解析、不接受旧 `asset_bindings` / bnd1 / `None` 兼容路径。

设计依据：所见即所得优先，prepare 结果视为短期不可变快照；不采用「per-slot hash 客户端回传作为真值」方案（详见规格 §5.1）。

### 1.1 历史说明（R1 兼容窗，已关闭）

原 R1 计划曾约定：短暂保留 `asset_bindings=None`、layout/PreviewManifest deprecated token 字段，api-client 候选版本为 **0.6.0**，再由 C/P3 升至 0.7.0。该兼容窗与 0.6.0 发布列车**已结束**。现行事实：

| 里程碑 | 契约版本 | 绑定提交 |
| --- | --- | --- |
| R1 候选（历史） | 0.6.0 | prepare 可选 + None 兼容 |
| R2 / C 干净切换（历史） | 0.7.0 | `binding_preparation_token` **必填**；删除逐 slot `asset_bindings` / bnd1 |
| 当前 main 对接基线 | **0.8.0** | 同上干净切换 + 户型搜索分页响应等后续破坏性项 |

新文档、新客户端和新测试不得再引用 `asset_bindings=None` 或 bnd1 提交路径。

## 2. API 设计落点

```http
POST /../development/api-integration/v1/structure-snapshots/{snapshot_id}/render-bindings/prepare
```

请求至少包含：

- `style_template_id`；
- `structure_room_ids`（null=全部，非空=选中房间）。

响应至少包含：

- `binding_preparation_token`（单个 binding-set token）与 `expires_at`；
- structure snapshot、layout revision、style template；
- selected rooms 的完整 slot 集（展示用，含 `default_orientation_deg` 等公开字段）；
- resolved/unresolved 判别联合（展示用）；
- 可选、客户端安全的最终预览 LOD，不包含内部 artifact hash/path。

提交渲染只回传 `binding_preparation_token`，不回传逐 slot 绑定或 hash。

## 3. 影响文件或模块

| 模块 | 预计文件 | 改动 |
| --- | --- | --- |
| prepare domain | `rendering/binding_preparation.py` + preparation snapshot model/migration | solver、context、catalog、resolve、快照持久化、binding-set token 签发 |
| API/schema | floorplans/rendering router + schemas | prepare request/response 和错误模型 |
| token 验证 | rendering service、scenes/freezing | bnd2 scope/context/快照/artifact 校验（不重解析） |
| 可观测 | metrics/logs | prepare、stale reason 指标（bnd1/None 已移除） |
| api-client | OpenAPI/generated/package | 现行 **0.8.0**（历史列车曾为 0.6→0.7） |
| 小程序 | `wangjia-sh-app`（跨仓） | prepare → 展示 → create；固定精确 api-client 版本 |
| 文档 | `docs/development/api-integration/miniapp-integration.md` | 已对齐 0.8.0 干净切换流程 |

## 4. 实施步骤

### 4.1 prepare service

- [x] 从结构快照加载当前 layout revision，按 selected rooms 运行 solver，得到完整动态 slot；禁止要求客户端预先提供 slot。
- [x] 一次构造 `BindingResolverContextV2`、一次加载 ready assets，对所有 slot 确定性解析。
- [x] 持久化 `RenderBindingPreparationSnapshot`（完整 slot 集、每 slot 内部 `binding_result_hash`、resolved 钉定 derivation job 的 artifact snapshot、整包 `binding_set_hash`、过期时间），只存 `storage://` 句柄与内部 hash。
- [x] 签发单个 render-scope `bnd2` binding-set token（`bnd2.<preparation_id>.<hmac>`）；unresolved 也随快照持久化，后续变 resolved 不影响本次提交。
- [x] 执行前后复核 structure/layout/style context；并发变化返回 409 `binding_prepare_context_changed`，不返回混合版本结果。

### 4.2 API 与安全出参

- [x] 新增严格 Pydantic request/response，禁止客户端提交 resolver context/hash 作为真值。
- [x] 预览 LOD 只返回签名 URL 和公开内容信息；`ai_control/appearance_ref` hash/path 永不下发。
- [x] 多房间响应保持 slot 唯一和稳定排序，完整包含 unresolved。
- [x] 增加认证、租户隔离、snapshot/room/style 不存在和跨租户拒绝测试。

### 4.3 CreateRenderJob bnd2 校验（不重解析）

- [x] 显式 `binding_preparation_token` 分支先校验 token、租户、用户、过期时间与快照 `binding_set_hash`。
- [x] 比较 structure、房间范围、layout revision、solver version；重建当前 context 只比较 `resolver_context_hash`，不逐 slot 重解析。
- [x] resolved slot 按快照钉定的 asset/version/job 装载 artifact 并比较完整 hash；校验资产仍 active；全部通过后才冻结、扣额度和写 outbox，并在同事务标记 preparation 已消费。
- [x] bnd1、layout/manifest preview scope token 返回 `asset_binding_scope_invalid` 或 stale，禁止静默转入兼容路径。
- [x] ~~`asset_bindings=None` 暂保留~~ → **已由 C 阶段删除**；提交侧无 None/旧逐 slot 绑定兼容。

### 4.4 旧响应兼容（历史 R1 → 已由 C 关闭）

- [x] ~~R1 暂不删除 layout/PreviewManifest 的 token 字段~~ → **C 已删除** render/preview 旧 token 签发与提交字段；OpenAPI 不再暴露可提交的旧绑定。
- [x] 新代码不再从 layout/manifest 签发 render scope token。
- [x] 当前文档和新测试只从 prepare 获取提交 token。

### 4.5 OpenAPI、api-client 与小程序

- [x] R1/R2 契约列车已合入；现行包版本 **0.8.0**（含 prepare 必填干净切换及后续户型搜索等破坏性项）。参见 [api-client README](../../../packages/api-client/README.md)。
- [x] 更新 `docs/development/api-integration/miniapp-integration.md`：prepare → create（`binding_preparation_token` 必填）；升级清单对齐 **0.8.0**；layout 内容绑定仅作展示。
- [ ] 用 **0.8.0** 精确版本改造小程序仓：展示 prepare 返回的风格感知资产；stale/409 时自动重新 prepare 一次并提示用户。（跨仓，待外部）
- [ ] 完成本地类型检查、开发者工具、多房间、全 unresolved、布局变更和 style 切换验收。（跨仓，待外部）
- [x] ~~记录 `asset_bindings=None/bnd1` 指标为 C 退出证据~~ → **C 已完成干净切换**；本仓不再保留该兼容路径，无需再为 B 阶段收集退出指标。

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

跨仓验收（外部）应记录：

- 小程序使用的精确 api-client 版本（应对齐 **0.8.0**）。
- prepare 与 render create 的请求 trace。
- style A token 提交 style B、layout revision 变化、artifact 重派生分别被拒绝。
- 成功任务冻结的 asset/job/artifact 与 prepare 所见一致。

## 6. 发布、兼容与回滚

- **现行**：后端与本仓契约已按干净切换运行；对接文档与包版本基线为 **0.8.0**。
- **历史**：R1 曾计划 P2 统一发布 0.6.0 并观察 `None`/bnd1；该窗口与 C 阶段删除兼容路径均已过去，计划正文不再把「仍保留兼容」写成当前状态。
- 新 prepare 故障时让客户端停止创建任务并提示重新 prepare，不得回退接受 style-less / 无 token 提交。
- bnd2 HMAC 密钥仍使用生产强制配置的服务端 secret；日志不得输出 token 文档中的内部 hash。

## 7. 完成条件

- [x] prepare 是唯一合法 render token 签发入口（持久化快照 + 单个 binding-set token）。
- [x] 显式 bnd2 路径完成 token/快照/context/artifact fail-closed 校验，不逐 slot 重解析。
- [x] 本仓 api-client / OpenAPI / miniapp-integration 已反映干净切换；当前基线 **0.8.0**。
- [x] C 阶段本仓干净切换已落地（无 `asset_bindings=None`、无旧逐 slot 提交、无 bnd1 渲染路径）。
- [ ] 跨仓小程序固定 0.8.0 并完成 prepare→create、多房间、stale/409 重 prepare 等流程验收。

未勾选的跨仓项未完成前，本任务保持「进行中（本仓完成、跨仓待验收）」，不得标为已完成。
