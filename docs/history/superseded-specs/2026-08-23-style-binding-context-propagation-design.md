# 绑定解析上下文与渲染 token 身份贯通设计方案（#5）

> 已由[户型编辑器重构方案](../../design/specs/2026-10-05-floorplan-editor-rebuild-design.md)取代。M3 已移除本文旧布局/改墙/绑定实现；仅保留历史设计记录。

状态：已定案，A 已完成，B/C 代码级进行中（R1/R2 发布与跨仓验收待外部环境）

总plans：[两项改造总plans](../../design/plans/2026-08-23-style-binding-cover-remediation-rollout-plan.md)

## 1. 背景

场景中的家具槽位（slot）需要从当前租户已发布、派生完成的设计资产中选择一个模型。选择结果同时受以下输入影响：

- slot 的名称、role、尺寸和房间类型；
- 风格模板、StyleKit 配置及其内容版本；
- 租户动态语义类别映射 `category_map`；
- 租户动态名称提示 `name_hints`；
- 资产的语义类别、尺寸、风格绑定及当前可用派生产物；
- 版本化的绑定解析规则。

当前代码虽然共用了 `resolve_slot_binding`，但不同入口没有传入同一组输入：

1. 编译主路径会加载动态 `category_map`、`name_hints`，并传入 `style_template_id`。
2. 冻结的 `asset_bindings=None` 兼容路径只传 `style_kit`，会回退到静态类别映射和名称提示，也没有风格排序上下文。
3. layout 路径在用户未选择风格时解析资产，却签发了可被渲染提交接口接受的 `binding_token`。
4. `binding_token` 当前只覆盖结构、slot 与资产产物身份，不覆盖签发时的风格和动态解析上下文。

结果是相同 slot 可能在布局、预览、冻结和渲染提交之间得到不同资产，或者把无风格布局 token 用于任意风格任务。该问题会直接改变最终 AI 渲染使用的家具几何、控制图和外观参考。

## 2. 设计目标

1. 所有会决定最终渲染资产的入口必须使用同一个版本化解析上下文。
2. layout 的无风格绑定只用于布局展示，不能充当渲染授权凭证。
3. 渲染 token 必须同时钉定解析上下文、解析结果和派生产物内容身份。
4. token 校验发现上下文、解析结果或产物漂移时必须拒绝提交，禁止静默重绑。
5. 客户端不构造 token、不接触内部 `ai_control` 或 `appearance_ref` hash，只原样回传服务端签发结果。
6. token 不进入 `asset_bindings_hash`、`compile_bindings_hash` 或 `manifest_content_hash`，避免把房间、快照和 HMAC 密钥上下文混入内容身份。
7. 解决服务端测试预先不知道 solver 动态 `slot_id` 的问题，不以放宽公共 API 契约作为测试便利手段。

## 3. 非目标

- 不改变现有类别、尺寸和质量门禁。
- 不把风格绑定改成 hard filter；仍保持“当前风格专属资产 > 通用资产 > 其它风格资产”的排序语义。
- 不允许客户端上传 `category_map`、`name_hints`、StyleKit 或任何 resolver hash 作为服务端真值。
- 不把完整 ready asset catalog 纳入上下文 hash；目录变化只有在重新解析结果变化时才令 token 失效，避免无关资产变更造成全量 token 抖动。
- 不为旧 `bnd1` token 保留长期兼容验证。

## 4. 核心不变量

### 4.1 单一解析上下文

编译、渲染绑定准备、冻结兼容重解析和 token 校验必须通过同一工厂构造 `BindingResolverContextV2`，禁止各入口自行加载一部分参数。

逻辑结构如下：

```text
BindingResolverContextV2
├── tenant_id
├── binding_recipe_version = binding-recipe-v2
├── style_template_id
├── style_kit_config
├── style_kit_revision
├── style_kit_content_hash
├── category_map
├── name_hints
└── resolver_context_hash
```

其中：

- `style_kit_config` 是解析运行时输入，不直接重复写入 token。
- `style_kit_content_hash` 必须先与规范化 `style_kit_config` 复核；不一致时 fail-closed。
- `category_map` 的 key 按字典序规范化，但每个候选数组保持业务优先级顺序。
- `name_hints` 按 resolver 实际消费顺序规范化；数据库装载必须使用稳定排序 `sort_order, created_at, id`，禁止依赖同值行的数据库自然顺序。
- `resolver_context_hash` 是上述身份字段规范化 JSON 的 SHA-256，不包含签名 URL、token 或 ready asset 全目录。

规范化摘要示例：

```json
{
  "schema_version": "binding-resolver-context-v2",
  "tenant_id": "tenant-id",
  "binding_recipe_version": "binding-recipe-v2",
  "style_template_id": "style-template-id",
  "style_kit_revision": 3,
  "style_kit_content_hash": "sha256",
  "category_map": [
    {"source": "coffee_table", "candidates": ["coffee_table", "table"]}
  ],
  "name_hints": [
    {"needle": "床头柜", "category": "nightstand"}
  ]
}
```

无风格场景使用显式 `null`，不能省略字段后形成另一套摘要口径。

### 4.2 解析结果身份

每个 slot 解析后计算 `binding_result_hash`：

- 输入使用 `binding_fingerprint_payload(binding)`；
- 排除 `binding_token` 和签名 URL；
- 保留 resolved/unresolved、reason、资产身份、content version、派生 job、LOD 内容 hash、尺寸和匹配规则版本；
- 使用规范化 JSON + SHA-256。

提交渲染时服务端在当前 `BindingResolverContextV2` 下重新解析，并比较 `binding_result_hash`：

- 新资产加入但没有改变该 slot 的选择结果：token 保持有效；
- 类别、名称提示、风格绑定、资产状态或候选排序变化并导致结果变化：返回 stale，要求刷新；
- unresolved 变成 resolved，或 resolved 变成 unresolved：返回 stale，禁止静默改变用户所见结果。

### 4.3 产物身份

resolved token 继续覆盖：

- `design_asset_id`；
- `design_asset_version_id`；
- `derivation_job_id`；
- `profile_hash`；
- `ai_control`、`appearance_ref` 等完整目的/variant 集的 `content_hash`，缺失项以 `null` 进入摘要。

校验必须从 token 钉定的 derivation job 装载快照，不能按展示 URL、content version 或“当前最新 job”反查。

## 5. token V2 契约：持久化 prepare 快照 + 单个 binding-set token

### 5.1 设计取舍

渲染绑定提交存在不可兼得的两种语义：

- 若要求检测「当前 resolver 是否会改选另一资产」，提交时就必须重解析或比较完整候选目录版本。
- 若要求「不重解析、严格渲染用户 prepare 时看到的结果」，就必须把 prepare 结果视为短期不可变快照；后续新增更优资产、unresolved 变得可解析，都不应改变该次提交。

本设计选择第二种（所见即所得优先）。因此**不再把 per-slot `binding_result_hash` 放进 PreviewManifest 并让客户端回传真值**，而是引入服务端持久化的 `RenderBindingPreparationSnapshot`，配合单个 binding-set token 原子提交完整 slot 集。

### 5.2 版本

- `BINDING_TOKEN_VERSION`：`bnd1` → `bnd2`。
- `BINDING_RECIPE_VERSION`：`binding-recipe-v1` → `binding-recipe-v2`。
- token 格式为不透明字符串：`bnd2.<preparation_id>.<hmac-sha256-hex[:32]>`。
- `bnd1` 在渲染提交时统一返回 `422 asset_binding_stale`，客户端刷新并重新 prepare。
- 现有 bnd2 仅为阶段 A 引入、尚未正式上线的 per-slot primitive；本设计直接重定义 bnd2。若某环境已实际消费过旧 bnd2，则新机制升级为 `bnd3`。

### 5.3 持久化快照 `RenderBindingPreparationSnapshot`

由 prepare 接口创建一份短期服务端快照，字段至少包含：

- `tenant_id` / `user_id`、`structure_snapshot_id`、`structure_hash`
- `layout_revision`、solver version、选中房间集
- `style_template_id`、`style_kit_content_hash`、`resolver_context_hash`
- 完整 slot 集：每 slot 的 resolved/unresolved、reason
- 每 slot 的资产 `design_asset_version_id`、`derivation_job_id`、`profile_hash`
- 每 slot canonical binding 与其内部 `binding_result_hash`
- 完整 artifact purpose/variant 的内容 hash
- 整包 `binding_set_hash`、`created_at`、`expires_at`
- 可选 `consumed_render_job_id`

持久化内容只保存 `storage://` 句柄与内部 hash，**不保存签名 URL**。快照在 `expires_at` 后失效；被消费后标记 `consumed_render_job_id`，相同幂等键返回原任务。

### 5.4 token HMAC 文档

`binding_set_token` 的 HMAC 至少覆盖：

```text
token_version = bnd2
scope = render
tenant_id
user_id
preparation_id
structure_snapshot_id
layout_revision
style_template_id
resolver_context_hash
binding_set_hash
expires_at
```

token 必须由服务端当前 subject 的租户上下文签发和校验。客户端只保存并回传这一个 `binding_preparation_token`；服务端不信任客户端提交的任何逐 slot hash 或资产版本。

### 5.5 token 与内容 hash 的边界

- `binding_preparation_token`：上下文签名凭证，始终排除在所有 canonical 内容 hash 之外。
- `resolver_context_hash`：编译输入身份，应进入 `compile_input_hash`；变更该口径时同步递增 `COMPILER_VERSION`。
- `binding_result_hash`：仅作为服务端快照内部身份持久化，不由客户端回传、不在冻结侧从客户端 DTO 复算。
- `binding_set_hash`：整包 slot 集身份，保证单次提交原子一致，避免缺失、重复和跨 prepare 混搭。

## 6. 客户端与服务端流程

### 6.1 layout 只负责无风格展示

`GET/PUT /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout` 可以继续返回无风格 `asset_bindings` 供 2D/轻量 3D 展示，但：

- 删除 `LayoutAssetBinding.binding_token`；
- 文档明确 layout 结果不是最终渲染绑定；
- layout 绑定不能提交到渲染 API；
- layout 若继续展示资产，也必须加载动态 `category_map/name_hints`，避免租户自定义类别在布局页退化到静态规则。

### 6.2 新增风格感知的渲染绑定准备接口

新增：

```http
POST /../development/api-integration/v1/structure-snapshots/{snapshot_id}/render-bindings/prepare
Authorization: Bearer <consumer session token>
Content-Type: application/json
```

请求：

```json
{
  "style_template_id": "style-template-id",
  "structure_room_ids": ["room-1", "room-2"]
}
```

服务端负责：

1. 校验结构快照、房间范围和 style template。
2. 运行 layout solver，得到服务端动态生成的完整 slot 集。
3. 构造一次 `BindingResolverContextV2`，加载一次 ready assets，并对全部选中房间解析。
4. 创建并持久化一份 `RenderBindingPreparationSnapshot`（含完整 slot 集、每 slot 内部 `binding_result_hash`、整包 `binding_set_hash`、过期时间）。
5. 返回 `binding_preparation_token`、`expires_at`，以及用于展示的客户端安全 slot 预览（签名 URL）。

该接口创建短期持久化快照，但不创建 RenderJob、不扣额度、不写 outbox。提交渲染时只回传 `binding_preparation_token`，禁止把预览 URL、内部 artifact hash 或任何逐 slot hash 当作请求真值。小程序如需展示风格感知的最终 3D 绑定，应以 prepare 响应为准，而不是继续使用无风格 layout 绑定。

### 6.3 创建渲染任务

目标契约中 `CreateRenderJobRequest` 改为提交单个 `binding_preparation_token`（必填），不再逐 slot 回传 `asset_bindings`：

- 缺失 token 由 Pydantic 返回 422；
- 空 token、scope 不符、过期、已消费、结构/房间/layout/solver/style 不一致、上下文漂移、产物漂移均返回 422；
- 服务端不重跑资产 resolver，只对持久化快照做校验。

冻结流程按以下顺序校验：

1. 校验 token、租户、用户、过期时间与快照 `binding_set_hash`。
2. 比较 structure、房间范围、layout revision、solver version。
3. 重建一次当前 `BindingResolverContextV2`，只比较 `resolver_context_hash`，不逐 slot 重解析。
4. resolved slot 按快照钉定的 asset/version/job 装载 artifact，比较完整 hash。
5. 校验资产仍 active、object/content hash 未漂移。
6. unresolved slot 保持 unresolved，不因后来出现候选而静默替换。
7. 使用快照中的完整 slot binding 冻结 SceneSpecSnapshot。
8. 成功后在同一事务中标记 preparation 已消费、扣额度并写 outbox；相同幂等键返回原任务。

### 6.4 PreviewManifest 边界

渲染 token 只由 `RenderBindingPreparationService` 签发，PreviewManifest 不再承担签发职责：

- canonical manifest 和 API response 都只表达内容绑定，不携带 `binding_token`；
- 删除响应专用 `DesignAssetBindingResponse.binding_token`，避免从持久化旧 manifest 临时签发一份与当前风格上下文不明的凭证；
- 预览页若要提交或重新提交渲染，必须在当前结构、房间和风格下重新调用 prepare；
- style-less free preview 永远不能产生 render scope token。

这取代 M4-6 中“layout/manifest 都可签发渲染 token”的旧约定，使 token 只有一个签发入口和一套身份来源。

### 6.5 服务端单测与内部调用

Mock adapter 测试不需要预先猜测 solver 生成的 `slot_id`。测试和内部编排必须按真实两步流程：

1. 调用 `RenderBindingPreparationService.prepare(...)` 创建持久化快照并获取 `binding_preparation_token`。
2. 将该 token 传给 `RenderJobService.create_render_job(...)`。

可以提供纯服务层 helper 复用准备结果，但不能给公共 DTO 保留“测试专用的可空列表”或逐 slot hash 入参。

## 7. 冻结兼容路径

在小程序完成升级前，后端可以短期保留 `asset_bindings=None`：

- 该路径必须使用完整 `BindingResolverContextV2`，不得只补 `style_template_id`；
- 结果标记 `resolution_source=server_compat`，日志和指标区分真实 token 流程；
- 它不提供所见即所得承诺；
- 仅用于旧客户端过渡，不能成为新文档示例或新测试默认路径。

退出条件：生产指标连续一个发布周期没有合法的 `asset_bindings=None` 请求后，将 `binding_preparation_token` 改为必填、删除旧 `asset_bindings` 字段并删除兼容分支。

## 8. API 与契约影响

该方案是明确的破坏性 API 变更，影响：

- FastAPI/Pydantic request、response schema；
- layout 响应删除 `binding_token`；
- PreviewManifest 响应删除临时签发的 `binding_token`；
- 新增 render bindings prepare endpoint（持久化 preparation snapshot）；
- CreateRenderJobRequest 最终将逐 slot `asset_bindings` 替换为必填的单个 `binding_preparation_token`；
- OpenAPI 导出与 `packages/api-client` 生成类型；
- `docs/development/api-integration/miniapp-integration.md`；
- 独立小程序仓库 `wangjia-sh-app`。

当前 `@tonycc/api-client` 基线为 `0.5.0`。发布分为两次：

- R1 使用 `0.6.0`，新增 prepare/bnd2 并迁移小程序，但保留 `asset_bindings=None` 和旧响应字段兼容窗口。
- 生产指标证明旧客户端退出后，R2 与 #8 contract cleanup 共用 `0.7.0`，再把绑定改为必填并删除旧字段。

不得在同一次部署中同时上线兼容扩展和删除兼容路径；否则旧小程序没有可用迁移窗口。

## 9. 实施分段

### 阶段 A：后端完整上下文与 bnd2

任务级plans：[BINDING-CONTEXT-001-A](../../design/plans/2026-08-23-task-BINDING-CONTEXT-001-A-resolver-context-foundation-implementation-plan.md)

状态：已完成

- 新增 `BindingResolverContextV2` 工厂、canonical hash 与单元测试。
- 编译与冻结兼容路径改用该上下文，新增 `binding_result_hash`。
- 实现 bnd2 文档、签名和校验 primitive，但本阶段不切换公共签发入口。
- `compile_input_hash` 纳入 resolver context，并递增 compiler version。

### 阶段 B：新增准备接口与客户端迁移

任务级plans：[BINDING-CONTEXT-001-B](../../design/plans/2026-08-23-task-BINDING-CONTEXT-001-B-prepare-api-client-migration-implementation-plan.md)

状态：进行中（代码级完成，R1 发布与跨仓小程序迁移待外部环境）

- 新增 prepare endpoint 和完整覆盖校验。
- prepare 成为唯一合法 render token 签发入口，显式拒绝 bnd1/preview scope。
- R1 暂保留旧响应字段和 `asset_bindings=None`，但新客户端不得使用。
- OpenAPI 导出、api-client 0.6.0 和小程序升级。
- 小程序在用户选择风格、确认房间后调用 prepare，再提交渲染。
- 更新小程序集成文档，不再展示省略 `asset_bindings` 的请求示例。

### 阶段 C：干净切换

任务级plans：[BINDING-CONTEXT-001-C](../../design/plans/2026-08-23-task-BINDING-CONTEXT-001-C-required-binding-cutover-implementation-plan.md)

状态：进行中（代码级完成，R1 退出门禁与 R2 发布待外部环境）

- 根据兼容路径指标确认旧客户端已退出。
- `asset_bindings` 改为必填。
- 删除 layout/PreviewManifest token 字段、bnd1 和服务端 `None` 重解析分支。
- 与 #8 阶段 3 汇总 R2 OpenAPI，发布 api-client 0.7.0。
- 删除只覆盖旧流程的测试夹具和兼容说明。

## 10. 错误语义

| 错误码 | HTTP | 场景 | 客户端动作 |
| --- | --- | --- | --- |
| `asset_binding_incomplete` | 422 | 缺失、多余、重复 slot | 重新调用 prepare |
| `asset_binding_scope_invalid` | 422 | layout/bnd1 token 用于渲染 | 升级客户端并重新 prepare |
| `asset_binding_stale` | 422 | 风格、类别、名称提示、解析结果或产物漂移 | 刷新预览并重新 prepare |
| `binding_prepare_context_changed` | 409 | prepare 执行期间布局或风格配置并发变化 | 自动重试一次，仍失败则提示刷新 |

错误响应不得返回内部 artifact 路径或 hash，只返回 slot、稳定错误码和可执行提示。

## 11. 测试与验收

### 11.1 resolver 单元测试

- 相同 context 和输入在编译、prepare、冻结兼容路径得到相同 `design_asset_id`。
- 自定义 `category_map`、`name_hints` 在三条路径一致生效。
- 风格专属资产优先于通用资产，通用资产优先于其它风格资产。
- canonical 排序稳定，数据库同 sort order 行由 `id` 消歧。

### 11.2 token 测试

- style A 签发的 token 在 style B 请求中被拒绝。
- StyleKit hash、类别映射或名称提示变化后旧 token 被拒绝。
- unresolved 变 resolved、resolved 变 unresolved或选择到另一资产时旧 token 被拒绝。
- 同一次解析仍选中原资产且无上下文变化时，新加入无关资产不会导致 token 失效。
- 同 version 重派生、artifact hash 漂移、资产停用继续 fail-closed。
- `bnd1` 和非 render scope token 被拒绝。

### 11.3 API 与业务测试

- prepare 返回 selected rooms 的完整 slot 并包含 unresolved 项。
- render create 对缺失、多余、重复和空列表语义分别验证。
- Mock solver 测试先 prepare 后 create，不硬编码未知 slot。
- 配额与 outbox 仅在全部绑定校验通过后发生。
- 更新并通过 OpenAPI drift、api-client typecheck 和小程序跨仓契约测试。

建议验证命令：

```sh
cd apps/api && uv run pytest tests/domains/scenes tests/domains/scene_compiler tests/domains/rendering tests/api
cd apps/api && uv run ruff check .
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm run check:openapi-drift
```

## 12. 风险与回滚

- `bnd2` 上线会使已打开页面中的旧 token 失效，这是预期的 fail-closed 行为；客户端应捕获 stale 并自动重新 prepare。
- 动态配置频繁修改会增加 stale 比例，应监控 `asset_binding_stale` 并按原因拆分指标。
- 阶段 A/B 可通过保留 `asset_bindings=None` 回滚客户端；一旦阶段 C 将字段改为必填，回滚必须连同 API client 和小程序版本一起协调，不能只回滚后端。
- 不允许回滚到接受 style-less layout token 的行为。
