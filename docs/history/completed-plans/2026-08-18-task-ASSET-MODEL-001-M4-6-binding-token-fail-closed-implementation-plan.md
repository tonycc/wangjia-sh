# M4-6：资产绑定不可变 token（binding_token）fail-closed 改造 —— 任务级plans

- 任务编号：ASSET-MODEL-001-M4-6
- 任务名称：预览→渲染提交链路的「不透明 binding token + 判别联合 DTO + 冻结完整绑定快照」
- 状态：已完成（2026-08-18；复审修正见文首最终修正）
- 关联：M4-1（所见绑定钉定）、M4-4 §9（冻结显式投递计划）、M4-5 §8.1（冻结产物完整性加固）
- **最终修正（2026-08-18 复审）**：
  1. API 响应必须使用独立 `PreviewManifestResponse`，将 `furniture_bindings` 声明为
     `list[DesignAssetBindingResponse]`（token 必填且非空）。不得把响应绑定放进
     `PreviewManifestV1`（Pydantic 按父类型序列化会裁掉 `binding_token`，OpenAPI /
     api-client 也看不到该字段）。持久化 canonical 仍用 v1、token 不进任何内容 hash。
  2. 多房间冻结：先按全部待渲房间的 slot **并集**校验绑定完整覆盖，再为每个场景传入
     当前房间子集；禁止用单房间 slot 集合把其他待渲房间判为多余。
  3. `resolve_asset_binding_snapshot` 按 `purpose/variant/id` 稳定排序，避免 SceneSpec
     hash 随数据库返回顺序漂移。

## 0. 背景与问题（复审 P1-6 / P1-7）

渲染请求 `SlotAssetBinding` 强制要 `design_asset_version_id`，但：

1. **客户端拿不到 version_id**：layout 响应与 PreviewManifest 只下发 `content_version`
   （≠ `design_asset_version_id`），小程序无法原样回传 version_id。
2. **version_id 检测不到产物漂移**：`resolve_active_artifacts` 在同一
   `active_version_id` 下按 derivation job `finished_at` 取最新 job 的 artifact；同一版本
   重新派生时 `active_version_id` 不变，artifact 却变了 → version_id 无法 fail-closed。
3. **unresolved 无法表达**：layout 允许 `status=unresolved`（资产 ID 为空），但请求 DTO
   只能表达 resolved；`asset_binding_refs or None` 把「全 unresolved 的空列表」折叠成
   「未提交」，语义丢失。
4. **错误码未映射**：`asset_binding_incomplete` 等未加入客户端错误码集，返回 500。
5. **下线资产仍可用**：显式引用分支只校验 tenant/deleted_at/active_version_id，retired/
   blocked 资产只要保留 active_version_id 就继续被冻结渲染（本轮已先修 asset.status，
   见「已完成前置」）。

## 1. 目标方案（用户定案）

**服务端签发不透明 binding_token**，客户端只原样回传，不参与构造：

- token 覆盖规范化文档的 HMAC：`tenant_id / structure_snapshot_id / room_id / slot_id /
  status / asset_id / design_asset_version_id / derivation_job_id / profile_hash /
  binding_recipe_version / 按 purpose+variant 排序的完整 artifact content_hash（缺失为 null）`。
- 纳入产物：`plan_2d/default`、`preview_lod1/default`、`preview_lod2/default`、
  `canonical/default`、`ai_control/default`、`appearance_ref/front`。缺失产物以 `null`
  进摘要（预览时无 ai_control、后来派生成功 → 旧 token 失效）。
- 不向客户端暴露内部派生产物原始 hash；`content_version` 仅展示，不参与身份判断。
- unresolved slot 也下发 token（覆盖 slot + structure/layout 版本 + unresolved reason +
  resolver 规则版本），提交时必须完整回传，服务端不得重新绑定。

**判别联合 DTO**：

- `ResolvedSlotBinding{status:"resolved", slot_id, asset_id, binding_token}`
- `UnresolvedSlotBinding{status:"unresolved", slot_id, asset_id:null, reason_code, binding_token}`
- `SlotAssetBinding = Annotated[Resolved|Unresolved, Field(discriminator="status")]`
- 删除 `design_asset_version_id` 字段。

**显式三态（干净切换，无兼容期）**：

- `asset_bindings` 改为**必填列表**（不再有 `None`）。
- `[]` 仅当渲染范围内确实没有家具 slot 时合法。
- 非空列表必须逐 slot 完整覆盖（含 resolved + unresolved）。
- layout 与 PreviewManifest 始终为每个 slot 下发一条 binding（全 unresolved 也返回 N 条）。
- 冻结用 `if asset_binding_refs is not None:` + `missing/unexpected` 双向校验。

**冻结语义**：

- `resolved`：验证 token + `asset.status==active` + 完整 artifact binding digest，成功后把
  同一次解析的 `object_path + content_hash + byte_size` 冻结进 SceneSpec。
- `unresolved`：验证 token + slot/layout 上下文，冻结为 `asset_id=None /
  resolution_status=unresolved / artifacts=[]`，禁止重新解析，渲染走 footprint。
- 新资产预览后变可用，也不能静默替换旧 unresolved（需刷新预览）。

**SceneSpec**：每 slot 保存完整 `FrozenAssetBindingV1`（version/job/profile/artifacts），
取代裸 artifact 列表。当前 v3 未发布，直接并入 SceneSpec v3；`control-bundle-v3` 不再升级。
PreviewManifest 公共结构升 v2；`@tonycc/api-client` 按 0.x 破坏性变更升 `0.5.0`。

**错误码**：`asset_binding_incomplete / asset_binding_invalid / asset_binding_stale`
全部映射 HTTP 422。

## 2. 涉及文件

| 模块 | 文件 | 改动 |
| --- | --- | --- |
| 统一快照 | `app/domains/design_assets/active_artifacts.py` | 新增 `AssetBindingSnapshot` + `resolve_asset_binding_snapshot()`（已完成） |
| token | `app/domains/design_assets/binding_token.py` | 新增签发/校验（已完成） |
| layout 下发 | `app/domains/floorplans/service.py` + `schemas.py` | `LayoutAssetBinding` 加 `binding_token`，签发 |
| manifest | `scene_compiler/schemas.py` + `service.py` + `canonical.py` | 响应用 `PreviewManifestResponse`（`list[DesignAssetBindingResponse]`，token 必填非空）；canonical `PreviewManifestV1` 无 token；`binding_fingerprint_payload` 排除 token |
| 渲染 DTO | `rendering/schemas.py` | `SlotAssetBinding` 改判别联合，删 version_id；`asset_bindings` 三态（None/[]/非空） |
| service 三态 | `rendering/service.py` | 显式 `is not None`，传完整 binding 对象 |
| 冻结 | `scenes/freezing.py` | 先按待渲房间 slot 并集校验，再传入当前房间子集；token + status + digest；unresolved 禁重解析 |
| SceneSpec | `scenes/schemas_v2.py` + `builder_v2.py` | `FrozenAssetBindingV1`（version/job/profile/artifacts） |
| 错误码 | API 端点 / exception handler | 三码映射 422 |
| 客户端契约 | `packages/api-client` | 重新生成，升 0.5.0 |

## 3. 开发步骤

1. [x] 统一快照 `resolve_asset_binding_snapshot()`（version+job+profile+全 artifact 集）。
2. [x] `binding_token` HMAC 签发/校验模块（含 unresolved、缺失产物 null）。
3. [x] layout 签发 token：`LayoutAssetBinding` 加 `binding_token`（每 slot 一条，含 unresolved）。
4. [x] manifest 下发 token：响应用独立 `PreviewManifestResponse`
   （`furniture_bindings: list[DesignAssetBindingResponse]`，token 必填非空）。
   **最终决策（偏离原计划）**：改为**响应边界动态签发**（`_to_response`），token 不写入
   持久化 canonical manifest、不进入 `asset_bindings_hash`/`compile_bindings_hash`/
   `manifest_content_hash`（统一 `binding_fingerprint_payload` 投影排除）。因此持久化
   manifest schema **保持 v1 不升 v2**——token 是上下文签名凭证而非内容身份，纳入 hash
   会导致同绑定跨 room/revision/密钥产生不同缓存键、密钥轮换击穿缓存。
   不得把 `DesignAssetBindingResponse` 放进 `PreviewManifestV1` 再序列化（父类型会裁掉 token）。
5. [x] 渲染 DTO 判别联合 + 删 version_id。
   **最终决策（偏离原计划）**：`asset_bindings` 改为 `list[SlotAssetBinding] | None`
   三态（非「必填」）：`None`=未提交走服务端补解析兼容路径（单步服务端流程/旧测试可用）；
   非 None 必须逐 slot 完整覆盖（含 resolved/unresolved），空列表仅当无家具 slot。
   消除「全 unresolved 空列表」与「未提交」的 `or None` 折叠歧义。
6. [x] service 显式三态，传完整 binding 对象给 freezing。
7. [x] freezing：token 校验（重算 + 常量时间比较）、status==active、resolved 落快照、
   unresolved 禁重解析；先按待渲房间 slot **并集**校验 missing/unexpected，再向每个
   场景传入当前房间子集（避免多房间合法绑定被判多余）。
8. [x] SceneSpec 溯源：`ArtifactRefSnapshotV1` 增 `derivation_job_id`/
   `derivation_profile_hash`（builder_v2 透传，resolved 路径填充）。
   **最终决策（偏离原计划）**：以增量字段覆盖溯源需求，未重构为独立 `FrozenAssetBindingV1`；
   既有 `design_asset_version_id` + 全 artifact content_hash 钉定已保证可复现。
9. [x] 错误码映射 422（`asset_binding_incomplete` 加入 `CLIENT_SCENE_SPEC_FREEZE_CODES`）。
10. [x] OpenAPI 导出 + API client 重新生成 + 升 0.5.0 + `check:version-bump`。
    **附加**：`check-version-bump.mjs` 门禁改造——0.x 破坏性变更接受 minor 递增
    （>=1.0.0 才要 major），抽取 `version-policy.mjs` 纯函数 + node:test 单测。
11. [x] 测试 + 全量验证（后端 2401 passed、ruff、OpenAPI 漂移、client typecheck、
    version-bump 门禁均通过）。
12. [x] 复审修正：`PreviewManifestResponse` + OpenAPI 测试；多房间并集校验；
    `resolve_asset_binding_snapshot` 稳定排序；A2 `negative_prompt` 发给供应商。

## 4. 验证方式

- token：同输入同 token（确定性）、任一字段漂移即失效、缺失产物派生成功令旧 token 失效、
  常量时间比较。
- 判别联合：resolved/unresolved 各自校验、缺 binding_token 拒绝、判别错误 422。
- 三态：`[]` 合法（无 slot）/非法（有 slot）、非空缺 slot → incomplete 422、多余 slot → 422。
- 冻结：resolved token 不符 → stale 422；unresolved 不被重解析；下线资产（非 active）→ invalid。
- OpenAPI 漂移检查、API client typecheck、`check:version-bump`、全量 pytest、ruff。

## 5. 影响面与上下游

- **API 契约破坏变更**：`CreateRenderJobRequest.asset_bindings` 结构变化（删 version_id、
  改判别联合、三态 None/[]/非空）；`LayoutAssetBinding`/manifest `DesignAssetBinding`
  响应用 `PreviewManifestResponse`（token 必填非空，不持久化；canonical 仍 v1）。
  小程序契约包固定精确版本，升 0.5.0 时需同步改造布局/提交链路回传 token。
- **SceneSpec v3**：`ArtifactRefSnapshotV1` 增 `derivation_job_id`/`derivation_profile_hash`
  溯源字段；未发布，并入 v3，不 bump 外层版本。
- **数据库**：无新表/新列（token 无状态；快照落 SceneSpec JSON）。

## 6. 已完成前置（本轮早些时候）

- 显式绑定校验 `asset.status == active`（retired/blocked 拒绝）—— freezing.py。
- Q0 `_control_maps_reconcile` 按 map_id 对账（不折叠同 role 多图）。
- A2 重生成 `_sign_control_maps` 迁移 map_id + 保留 frozen_prompt。
- `_load_appearance_refs` plan 非空 fail-closed；Q0 回放 transient 上抛。
- 本地明文 URL 优先公网代理（storage_s3）。
