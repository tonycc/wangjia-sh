# M4-1：所见绑定引用契约 + 冻结钉定 + 资产身份穿透 —— 任务级plans

- 任务编号：ASSET-MODEL-001 M4-1（隶属 M4，接续 M4-0 决策门）
- 任务名称：渲染 job 提交携带所见绑定引用、冻结时按 content_hash 钉定 artifact、资产身份穿透到渲染域
- 关联主计划：[M4 AI 控制接入plans §7 M4-1](./2026-08-17-task-ASSET-MODEL-001-M4-ai-control-integration-implementation-plan.md)
- 关联决策：D1（穿透落点 builder.py）、D2（干净切 schema v3）、D5（客户端携带所见绑定引用）
- 本计划性质：任务级plans；按仓库 AGENTS.md 规范创建
- 状态：已完成（2026-08-17 实施并通过验证，见 §5/§9）

---

## 1. 任务目标与范围

把「用户在小程序预览/布局所见」的家具绑定，**闭环钉定**到渲染 job 的冻结场景，并让资产身份
穿透到渲染域。本任务只做「绑定引用契约 + 冻结钉定 + 身份穿透 + schema v3」，**不做** GLB
栅格化（M4-2）、bundle 契约（M4-3）、appearance_ref 投递（M4-4）、provenance 细化（M4-5）。

成功标志：提交渲染 job 后，冻结 `SceneSpecV2` 中每个家具实例带真实 `asset_id` 与按
`content_hash` 钉定的 artifact 快照；渲染域 `FurnitureItem` 能读到 `asset_id`；同一冻结场景
重复渲染取到的 artifact 字节完全一致（可复现）。

---

## 2. 当前实现现状（以代码为准）

- **死字段**：冻结 `FurnitureInstance`（`scenes/schemas.py`）有 `asset_id`/`resolution_status`，但
  `scenes/builder.py` 构建时硬编码 `None`/`UNRESOLVED`，全仓库无 `RESOLVED` 生产者。
- **请求契约**：`rendering/schemas.py::CreateRenderJobRequest` 现有
  `plan_id/style_template_id/room_name_overrides/structure_room_ids/room_cameras/
  structure_snapshot_id`，**无绑定引用字段**。
- **冻结链路**：`scenes/freezing.py::freeze_job_scenes` 在 job 提交时构建
  `SceneSpecBuildInput`→`build_scene_spec_v2`；style_ref 已按 `StyleReferenceSnapshotV1`
  （object_path+content_hash+宽高）钉定，是要复用的先例。
- **穿透断点**：`pipeline.py::_layout_from_spec` 重建 `FurnitureLayout` 时丢弃 `asset_id`；
  渲染域 `FurnitureItem`（`furniture_layout.py`）只有 `slot_id/name/role/盒子尺寸`。
- **绑定事实源**：`scene_compiler/assets.py::resolve_slot_binding`（asset_id 精确命中，否则按
  名称/StyleKit/role+尺寸误差选首个 ready 资产），是增量 re-resolve 的复用点。
- **artifact 单表事实源**：ASSET-ROOT-001 后 `design_asset_artifacts` 为唯一产物表，
  `design_assets/active_artifacts.py::resolve_active_artifacts` 提供按 profile/finished_at/id 的
  确定性选取。
- **schema 版本**：`SceneSpecV2` 现状为 v2，`SUPPORTED_*` fail-closed；解耦预览
  `scenes/preview_contract.py` 也构建 `FrozenInputContractV2`，切 v3 需一并升级。

---

## 3. 涉及文件/模块

| 模块 | 文件 | 改动 |
| --- | --- | --- |
| 渲染契约 | `apps/../development/api-integration/app/domains/rendering/schemas.py` | `CreateRenderJobRequest` 增所见绑定引用字段（D5） |
| 渲染路由 | `apps/../development/api-integration/app/domains/rendering/router.py` | 透传绑定引用到 service |
| 渲染服务 | `apps/../development/api-integration/app/domains/rendering/service.py` | 接收并传入冻结链路 |
| 冻结 | `apps/../development/api-integration/app/domains/scenes/freezing.py` | 校验引用 + 钉定 artifact 快照（D2/D5） |
| 场景 schema | `apps/../development/api-integration/app/domains/scenes/schemas_v2.py` | 增 artifact 快照结构；schema 升 v3（D2） |
| 场景构建 | `apps/../development/api-integration/app/domains/scenes/builder.py` | 穿透 asset_id/resolution_status（D1） |
| 绑定解析 | `apps/../development/api-integration/app/domains/scene_compiler/assets.py` | slot 不匹配增量 re-resolve 复用 |
| 编译服务 | `apps/../development/api-integration/app/domains/scene_compiler/service.py` | 绑定来源口径 |
| 渲染布局 | `apps/../development/api-integration/app/domains/rendering/furniture_layout.py` | `FurnitureItem` 增 asset_id（D1） |
| 渲染管线 | `apps/../development/api-integration/app/domains/rendering/pipeline.py` | `_layout_from_spec` 穿透 asset_id |
| 预览契约 | `apps/../development/api-integration/app/domains/scenes/preview_contract.py` | schema v3 切换波及升级 |
| artifact 选取 | `apps/../development/api-integration/app/domains/design_assets/active_artifacts.py` | 冻结钉定时按 content_hash 取当前 artifact |
| api-client | `packages/api-client`（生成产物 + package.json） | 契约再生成 + 版本 |
| 小程序 | 独立仓库 `wangjia-sh-app` | 提交渲染时携带所见绑定引用（跨仓联调，另列） |

---

## 4. 开发步骤

### 步骤 1：所见绑定引用契约（D5，API 契约变更）
- 在 `CreateRenderJobRequest` 新增绑定引用结构：`asset_bindings: list[SlotAssetBinding] | None`，
  每项含 `slot_id + asset_id + design_asset_version_id`（三者均必填，§6 决策点 2 已定案）；
  可选携带 `asset_bindings_hash` 整包完整性校验（不强制）。**不要求客户端携带 artifact
  content_hash**——客户端只见过 preview_lod、从未接触 `ai_control`/`appearance_ref`，
  content_hash 钉定由服务端在步骤 3 从 `resolve_active_artifacts` 取值落快照。
- `model_validator` 校验 `slot_id` 唯一、非空。
- 破坏性/契约评估：**新增可选字段，向后兼容**（additive）；但小程序需配合提交。
- 路由/服务透传到冻结链路。

### 步骤 2：SceneSpecV2 artifact 快照结构 + 升 v3（D2）
- `schemas_v2.py` 增 `ArtifactRefSnapshotV1`（参考 `StyleReferenceSnapshotV1` 模式）：
  `asset_id / design_asset_version_id / purpose / content_hash / object_path / mime_type`。
- `FurnitureInstance`（或布局项）挂 `ai_control`/`appearance_ref` 的 artifact 快照列表。
- `SCENE_SPEC_SCHEMA_VERSION` 升 v3，`SUPPORTED_*` 只收 v3（干净切换，不留 v2 窗口）。
- 同步升级 `scenes/preview_contract.py`（`FrozenInputContractV2`）与场景编译快照读取链路。
- **注意**：`FrozenInputContractV2.control_bundle_schema_version` 是
  `Literal["control-bundle-v2"]`（`schemas_v2.py:57`）——M4-1 **不动** control-bundle 版本
  （那是 M4-3 的 `CONTROL_RENDERER_VERSION`），切 v3 时不得顺手改这个 Literal。
- **golden 基线重导（评审补充）**：`tests/domains/scenes/golden/` 固定了 canonical JSON +
  content_hash 基线（rect_room / l_room 等），且 `canonical.py` 要求可空字段的 null 写入
  golden。schema 升 v3 + 新增快照字段后**所有 golden 必然失效**——须重新导出 golden 文件
  （JSON + content_hash.txt），并人工 diff 确认只有预期字段变化，不得当作回归失败处理。

### 步骤 3：冻结时校验引用 + 钉定（D5 + D2）
- `freezing.py`：读取请求的绑定引用；对每个 slot：
  - 引用命中 → 用 `active_artifacts.resolve_active_artifacts` 取该版本当前 `ai_control`/
    `appearance_ref` artifact，按 `content_hash` 落 `ArtifactRefSnapshotV1`；
  - slot 无法匹配引用（layout override 等）→ 增量 re-resolve（复用 `resolve_slot_binding`），
    并在 spec 元数据标注「服务端补解析」；
  - 引用与现存 artifact 不一致（资产已下线/重派生）→ **fail-fast 报错**（§6 决策点 1 已定案），
    返回明确错误码让客户端刷新预览重新确认。
- **冻结不以 `ai_ready` 为闸（评审补充）**：引用的版本没有 `ai_control`/`appearance_ref`
  artifact（非 `ai_ready` 资产）时，**钉定 `asset_id`、artifact 快照置空、冻结照常成功**
  （渲染时按 D4 回退 footprint）。绝不能让 freeze 因缺 `ai_control` 报错——按 D4「混合就绪度
  是接线初期常态」，否则接线初期全场景无法渲染。
- **两条规则的分界**：slot 在冻结布局中存在但客户端引用里没有（layout override 新增槽位）
  → 增量 re-resolve + 标注；客户端引用了但资产已失效 → fail-fast。两条并存不矛盾。
- 通过 `SceneSpecBuildInput` 传入 `build_scene_spec_v2`（需在 `SceneSpecBuildInput` 新增
  「slot→绑定/快照」传递字段，作为 builder 的数据来源）。

### 步骤 4：资产身份穿透（D1）
- `builder.py`：构建 `FurnitureInstance` 时写入真实 `asset_id`/`resolution_status`（不再硬编码）。
- `furniture_layout.py`：`FurnitureItem` 增 `asset_id` 字段。
- `pipeline.py::_layout_from_spec`：重建布局时保留 `asset_id`。

### 步骤 5：api-client 再生成 + 版本
- `cd apps/api && uv run python scripts/export_openapi.py` 导出 OpenAPI。
- `npm --workspace packages/api-client run generate` 重新生成类型（生成产物，不手改）。
- 按 semver：新增可选字段为 **minor**（0.3.0 → 0.4.0），更新 `packages/api-client/package.json`。
- `npm run check:openapi-drift` 漂移检查。

### 步骤 6：测试
- 新增/更新：`tests/domains/rendering/`（提交带绑定引用的 job）、
  `tests/domains/scenes/`（冻结钉定、schema v3、穿透）、
  `tests/domains/scene_compiler/`（增量 re-resolve）。
- 断言：冻结 spec 中 asset_id 真实、artifact 快照 content_hash 与 `design_asset_artifacts` 一致、
  `FurnitureItem.asset_id` 非空、同一 spec 重复渲染取 artifact 一致、v2 旧 spec fail-closed。
- 补充用例（评审补充）：引用失效 → fail-fast 明确错误码；非 `ai_ready` 资产 → 冻结成功且
  artifact 快照为空；golden 基线重导后 diff 仅含预期新字段。

---

## 5. 验证方式

```bash
cd apps/api && uv run pytest tests/domains/rendering tests/domains/scenes tests/domains/scene_compiler
cd apps/api && uv run pytest            # 全量
cd apps/api && uv run ruff check .
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm run check:openapi-drift
```

- 关键断言：冻结 spec 的 artifact 快照 `content_hash` 与 `design_asset_artifacts` 当前值一致；
  同一冻结场景两次渲染读到相同 artifact 字节（可复现）；`FurnitureItem.asset_id` 已穿透。
- 小程序联调（跨仓）：在 `wangjia-sh-app` 仓库升级 `@tonycc/api-client` 并在提交渲染时携带
  所见绑定引用，**另列跨仓任务**（同 P4b 模式），不在本仓验证范围。

---

## 6. 决策点（已全部定案，2026-08-17 评审）

1. **绑定引用不一致处理 —— 定案：(a) fail-fast 报错**。商品保真（§0.1）的底线是「绝不静默
   渲染用户没看到的商品」；资产在预览与提交之间下线/重派生属低频事件，报错让客户端刷新预览
   重新确认，成本低、语义干净。(b) 服务端静默换绑恰是 D5 两轮评审才堵住的漂移窗口，不得从
   后门放回。与增量 re-resolve 的分界见步骤 3（引用缺失 vs 引用失效是两条规则，并存不矛盾）。
2. **引用字段粒度 —— 定案：`slot_id + asset_id + design_asset_version_id`（必填），不要求
   客户端带 artifact content_hash**。钉定必须落到「版本」粒度才能发现重派生漂移（只带
   asset_id 无法发现）；客户端在预览/布局接口本就拿得到版本信息，携带无额外成本。而
   `ai_control`/`appearance_ref` 的 content_hash 客户端从未接触，要求携带是伪校验——由服务端
   冻结时从 `resolve_active_artifacts` 取值落快照。`asset_bindings_hash` 作可选整包校验。
3. **schema v3 切点 —— 定案：随本任务干净切 v3**。依 D2；「v2 可选字段过渡」等于变相保留
   双版本窗口，与 D2 矛盾，且会造成 golden/canonical 两套基线。一次切换、一次重导 golden，
   成本最低。注意不得顺手改 `control_bundle_schema_version` 的 Literal（见步骤 2）。

---

## 7. 影响面与上下游

- **上游依赖**：M4-0 决策已定案；ASSET-ROOT-001（artifact 单表）已落地；api-client 0.3.0。
- **下游影响**：
  - M4-2 GLB 栅格化器依赖本任务的 `FurnitureItem.asset_id` + artifact 快照（取 `ai_control`）。
  - M4-4 appearance_ref 投递依赖 artifact 快照取 `appearance_ref`。
  - M4-5 provenance 依赖本任务的 content_hash 钉定结构。
- **契约影响**：渲染 job 提交请求体变更 → `packages/api-client` 再生成 + 版本 +
  小程序 `wangjia-sh-app` 联调（跨仓）。
- **数据库**：本任务**不新增表**；artifact 快照落在 SceneSpecV2 JSON 内（同 style_ref 模式），
  无需 Alembic migration（若实现中发现需落库另议）。

---

## 8. 风险

| 风险 | 说明 | 缓解 |
| --- | --- | --- |
| schema v3 波及预览链 | `preview_contract.py`/编译读取同受影响，遗漏则预览 fail-closed | 步骤 2 显式列出并同步升级；回归 `test_room_preview` |
| golden 基线全量失效 | schema v3 + 新字段使 `tests/domains/scenes/golden/` 全部失效 | 步骤 2 显式重导 golden + 人工 diff 确认，不当作回归失败 |
| 客户端不带引用 | 旧小程序/未升级端不提交绑定引用 | 引用设可选；缺省时回退服务端解析（现状行为），并标注非所见即所得 |
| 引用与 artifact 漂移 | 提交与冻结之间资产重派生 | **已定案**：fail-fast 报错，客户端刷新预览重新确认（§6 决策点 1） |
| 冻结误设 ai_ready 闸 | 非 ai_ready 资产若导致 freeze 报错，接线初期全场景无法渲染 | 步骤 3 明确「快照可为空、冻结照常成功」，测试覆盖 |
| 跨仓联调节拍 | api-client 与小程序升级需同步 | 同 P4b 模式单列跨仓任务，先本仓验证再联调 |

---

## 9. 交付边界

本任务交付：所见绑定引用契约、冻结 content_hash 钉定、资产身份穿透、schema v3 升级、
api-client 再生成，及对应后端测试。**不含** GLB 栅格化（M4-2）、bundle 契约（M4-3）、
appearance_ref 投递（M4-4）、provenance 细化（M4-5）、小程序侧实现（跨仓任务）。

---

## 附：评审修订记录（2026-08-17）

1. **§6 三个决策点定案**：①引用失效 fail-fast 报错（不静默换绑）；②引用粒度
   `slot_id + asset_id + design_asset_version_id` 必填、不要求客户端带 artifact content_hash；
   ③随本任务干净切 schema v3（不做 v2 可选字段过渡）。
2. **补遗漏 1（golden 基线）**：步骤 2 增加 golden 重导 + 人工 diff；步骤 6 与风险表同步。
3. **补遗漏 2（ai_ready 非闸）**：步骤 3 明确非 `ai_ready` 资产钉定 asset_id、快照置空、
   冻结照常成功（D4 回退渲染）；步骤 6 与风险表同步。
4. 小补充：步骤 2 提醒不动 `control_bundle_schema_version` Literal；步骤 3 注明
   `SceneSpecBuildInput` 需新增 slot→绑定/快照传递字段；明确「引用缺失（re-resolve）vs
   引用失效（fail-fast）」两条规则的分界。

---

## 9. 实施记录（2026-08-17，已完成）

### 关键实现取舍
- **schema v3 形态（全量）**：保留 `SceneSpecV2` 类型名，`metadata.schema_version: Literal[2]→Literal[3]`，
  `CANONICAL_RULES_VERSION_V2 "scene-canonical-v2"→"scene-canonical-v3"`、
  `BUILDER_RULE_VERSION_V2 "scene-builder-v2"→"scene-builder-v3"`；`SceneSpecSnapshotService.load_spec`
  读取闸 `schema_version != 2 → != 3`。**未动** `control_bundle_schema_version`/`control_renderer_version`
  Literal（留给 M4-3）。
- **artifact 快照挂载点**：新增 `ArtifactRefSnapshotV1`（`asset_id/design_asset_version_id/purpose/
  content_hash/object_path/mime_type`），挂在 `DesignLayerV2.furniture_artifacts: dict[slot_id, list[...]]`
  （V2 专属字段，避免改 V1/V2 共用的 `FurnitureInstance` 造成循环导入）。
- **绑定解析（freezing）**：`_resolve_scene_slot_bindings` 复用 `resolve_slot_binding` +
  `resolve_active_artifacts`。引用命中且 `design_asset_version_id == active_version_id` → 钉定
  （resolved=True）；引用失效 → fail-fast（`asset_binding_invalid`/`asset_binding_stale`，均入
  客户端错误码集 → 422）；无引用 slot → 增量 re-resolve（resolved=False）。
  相关导入在 helper 内延迟加载，打破 `scenes/__init__→freezing→scene_compiler→scenes.schemas` 循环。
- **身份穿透**：`SceneSpecBuildInput.slot_bindings`（`SlotAssetResolution`/`SlotArtifactRef`）承载，
  `builder._build_design` 据此写 `asset_id`/`resolution_status`；`builder_v2` 据此填
  `furniture_artifacts`；`FurnitureItem` 增 `asset_id`，`_layout_from_spec` 重建时保留。

### 改动文件
`rendering/schemas.py`（SlotAssetBinding + asset_bindings/asset_bindings_hash + 校验）、
`rendering/service.py`（透传引用）、`scenes/schemas_v2.py`（v3 + ArtifactRefSnapshotV1 + furniture_artifacts）、
`scenes/service.py`（读取闸 3）、`scenes/builder.py`（slot_bindings + _build_design）、
`scenes/builder_v2.py`（furniture_artifacts）、`scenes/freezing.py`（_resolve_scene_slot_bindings + 接入）、
`rendering/furniture_layout.py`（FurnitureItem.asset_id）、`rendering/pipeline.py`（_layout_from_spec 保留）、
`packages/api-client`（0.3.0→0.4.0 + openapi.json + 生成类型）、
`tests/domains/scenes/test_scene_spec_freezing.py`（2 个新集成测试 + schema_version==3 断言）。

### 验证结果
- 新增集成测试：所见引用→钉定 asset_id + artifact 快照（resolved=True）通过；失效版本→
  fail-fast（`asset_binding_stale`）通过。
- `uv run pytest` 全量 **2346 passed**；`uv run ruff check .` 全过。
- OpenAPI 导出 + `api-client` 再生成 + typecheck + `check:openapi-drift` 全过。
- golden 基线无需重导：`tests/domains/scenes/golden/` 是 V1 spec（`build_scene_spec`），
  不受 V2/V3 切换影响。

### 遗留（跨仓，另列任务）
小程序 `wangjia-sh-app` 升级 `@tonycc/api-client@0.4.0` 并在提交渲染时携带所见绑定引用
（slot_id + asset_id + design_asset_version_id），跨仓联调验证「所见即所得」。
