# 小程序设计资产 C 端交付plans

> 状态：已评审（v3，修订完成，可开工）  
> 日期：2026-08-16  
> 来源需求：`docs/design/specs/2026-08-16-miniapp-design-asset-delivery-requirements.md`  
> 关联：`docs/development/api-integration/miniapp-integration.md` §7、`2026-08-14-design-model-derivation-optimization-design.md` §9  
> 修订记录：v2 修复 2 处事实错误、补 3 处关键遗漏；v3 修复 v2 引入的 plan_2d 来源误判（加回派生同步）。详见 §9。

## 1. 目标

让小程序彻底删除本地家具模型 / 俯视图片映射表，全部改为消费服务端签名 URL。补齐 C 端契约的两个硬缺口：`plan_2d` 下发、`preview_lod1/lod2` 区分下发，以及 layout 接口的按件资产绑定。

## 2. 已确认方案（评审基线）

- **决策 1（LOD 字段语义）→ 方案 A**：manifest 绑定显式下发 `plan_2d` / `preview_lod2` / `preview_lod1`，与平台 `artifact_profiles` 的 purpose 命名一一对应。属契约破坏性变更，走兼容窗口。
- **决策 2（`plan_2d` 挂载）→ layout 与 preview-artifact 都下发，layout 优先（P0）**：2D 首屏不必先编译整房 GLB。
- **决策 3（过渡降级）→ unresolved 一律色块**：不保留本地 SVG 降级路径，确保本地资产表可真正删除。

## 3. 数据模型取舍（关键前置）

`plan_2d`、`preview_lod2` 目前是 `DesignAssetArtifact`（不可变派生产物），而 C 端场景编译只认 `DesignAssetLod`（`preview`/`render` 两个 purpose，由 `_sync_catalog_lods` 同步）。

**取舍结论：复用 `DesignAssetLod` 作为 C 端唯一读取源**，把 `preview_lod2` 也纳入同步，而非让 layout/编译器直连 `DesignAssetArtifact`。理由：

- `DesignAssetLod` 已有签名 URL 下发、`quality_status`、content_version 对齐、`deleted_at` 软删等 C 端所需语义；`DesignAssetArtifact` 面向派生内部审计，缺 license/quality_version 等下发字段。
- 场景编译 `catalog.py` 已按 LOD 读取，新增 purpose 是最小增量。
- 不改动 `DesignAssetArtifact` 表结构，无迁移风险。

**purpose 现状（已核实）**：

- `plan_2d` purpose **已存在**于 `constants.py`（`LOD_PURPOSE_PLAN_2D`），是派生产物 purpose 之一（`mobile_ready` 判定要求 `{plan_2d, preview_lod1, preview_lod2}`，派生校验管线内置 plan_2d 透明通道检查）。因此 `plan_2d` **经派生同步下发**，与 preview_lod1/lod2 一致。
- `preview_lod1` 现有映射为 `("preview_lod1", "preview")`，即 C 端 purpose `preview` ≡ `preview_lod1`。manifest 的显式 `preview_lod1` 字段**从 purpose=`"preview"` 的 LOD 行读取**，不新增 `preview_lod1` purpose，避免冗余。
- `preview_lod2` 需新增 purpose 并纳入同步。

**改动点**：`derivation_service._CATALOG_LOD_SOURCES` 增加映射——

```text
("preview_lod1", "preview")        # 已有；manifest preview_lod1 字段从此 purpose 读取
("canonical",     "render")        # 已有
("preview_lod2",  "preview_lod2")  # 新增 purpose + 同步
("plan_2d",       "plan_2d")       # 新增同步（purpose 已存在）
```

**手工上传与派生同步的关系**：

- `_sync_catalog_lods` 按 `(tenant, design_asset_id, purpose, content_version)` **upsert**：同 version 已有 LOD 行会被派生结果覆盖更新（与现有 preview/render 语义一致），无则插入。
- 因此管理端手工上传的 `plan_2d` 自然退化为「派生尚未产出时的兜底」；资产重派生 bump content_version 后，派生出的 plan_2d 会自动同步为新 version 的 LOD，手工上传的旧 version 行因 `_pick_lod` 按 `content_version` 匹配而不再命中——**不会静默丢失**，无需新增冲突逻辑，也不存在双行撞车（upsert 命中同一行）。

## 4. 契约变更清单（破坏性，需兼容窗口）

### 4.1 manifest `DesignAssetBinding`（scene_compiler/schemas.py）

新增字段（`extra="forbid"`，会进入 content hash）：

| 字段 | 类型 | 读取来源（catalog LOD purpose） | 说明 |
| --- | --- | --- | --- |
| `plan_2d` | `LodBinding \| None` | `plan_2d`（手工上传） | 俯视 2D（WebP/PNG） |
| `preview_lod2` | `LodBinding \| None` | `preview_lod2`（派生同步） | 轻量 3D（≈800KiB/10k 面） |
| `preview_lod1` | `LodBinding \| None` | `preview`（≡preview_lod1，派生同步） | 标准 3D（≈2MiB/30k 面） |

保留 `preview_lod`（≡lod1）与 `render_lod` 一段时间作为兼容字段，标注 deprecated，待小程序切换后移除。

> **语义差异警示**：需求文档 §4.4 方案 B 曾提议 `preview_lod` ≡ `preview_lod2`，本计划最终采用方案 A，**兼容期 `preview_lod` ≡ `preview_lod1`**（与线上现状一致）。小程序侧务必以本计划/OpenAPI 为准，勿按需求草稿的方案 B 误读。

### 4.2 layout 接口（floorplans/schemas.py）

`GET/PUT /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout` 响应新增 `asset_bindings[]`（按 `slot_id` 索引），元素含：

```text
slot_id, status, design_asset_id, content_version,
plan_2d: LodBinding, preview_lod2?: LodBinding
```

### 4.3 签名 URL 边界

`plan_2d` / `preview_lod2` 的 `uri` 与现有 LOD 一致，在出参边界由 `storage://` 翻译为限时签名 URL，不入库。

## 5. 任务拆分

### P0-1：catalog LOD 同步扩展（preview_lod2 + plan_2d）

状态：已完成（2026-08-16）

- 文件：`design_assets/derivation_service.py`、`design_assets/constants.py`
- 内容：
  - `constants.py` 新增 `LOD_PURPOSE_PREVIEW_LOD2 = "preview_lod2"` 并加入 `LOD_PURPOSES`（`plan_2d` purpose 已存在，无需新增）
  - `_CATALOG_LOD_SOURCES` 增加 `("preview_lod2", "preview_lod2")` 与 `("plan_2d", "plan_2d")`
  - upsert 语义自动处理手工上传兜底（见 §3），无需冲突逻辑
  - **激活闸修复（实施中发现）**：`operations._activation_issue` 原本遍历全量 `LOD_PURPOSES`，新增 purpose 会让存量资产激活被 `lod_missing` 挡住；已改为排除 `preview_lod2`（初期可选下发），`missing_purposes` 仍列全量供运营展示
- 验证：派生一个资产后，`design_asset_lods` 出现 `preview_lod2` 与 `plan_2d` 行；同 version 手工上传的 `plan_2d` 行被派生结果覆盖更新
- 影响：派生链路；已核实激活闸（`integrity.py` 只查 preview/render）不受新增 purpose 影响

### P0-2：manifest 绑定显式三产物（方案 A）+ COMPILER_VERSION 递增 + 存量闸门保护

状态：已完成（2026-08-16）

- 文件：`scene_compiler/schemas.py`、`scene_compiler/catalog.py`、`scene_compiler/assets.py`、`scene_compiler/service.py`
- 内容：
  - `catalog.py` 增挑 `plan_2d`/`preview_lod2`（作为**可选** LOD 一并载入 `ReadyDesignAsset`，缺失不剔除资产）
  - `DesignAssetBinding` 增 `plan_2d`/`preview_lod2`/`preview_lod1` 三字段；`preview_lod1` 从 purpose=`preview` 读
  - `assets.resolve_furniture_bindings` 填充三字段
  - `_to_response` 出参翻译新字段为签名 URL
  - **`COMPILER_VERSION` 递增 `scene-compiler-v7` → `scene-compiler-v8`**（关键：artifact 缓存键含 compiler_version，递增后旧产物按新结构重编译，新字段才能下发）
  - **存量兼容**：`load_ready_design_assets` 的 ready 闸**保持只要求 preview+render**；`plan_2d`/`preview_lod2` 缺失时字段为 `None`，**不降级 resolved 状态**，避免存量已激活资产瞬间全变 unresolved
- 验证：preview-artifact manifest 含三产物签名 URL；缺 plan_2d 的存量资产仍 resolved；`reused` 逻辑在新版本下重编译出含新字段的 manifest
- 影响：见 §6 缓存失效说明
- 实施记录：`COMPILER_VERSION` v7→v8；`ReadyDesignAsset` 增 `plan_2d`/`preview_lod2` 可选字段；`catalog.py` 增挑两 LOD（缺失不剔除资产）；`assets.py` 填充三产物（`preview_lod1`≡`preview_lod`）；`service._to_response` 翻译五类 LOD URI；新增 `test_catalog.py`（2 用例：三产物挑取 + 存量缺可选 LOD 仍 ready）；OpenAPI 导出含 `plan_2d`/`preview_lod1`/`preview_lod2`，typecheck 与漂移检查通过

### P0-3：OpenAPI + 契约包新版本

状态：已完成（2026-08-16）

- 内容：导出 OpenAPI、重生成 `@tonycc/api-client`、版本号 `0.1.0` → `0.2.0`、漂移检查
- **版本性质修正**：本次为**新增接口 + 新增可选字段**（`plan_2d`/`preview_lod1`/`preview_lod2` 均可选、无删除/改名/必填/枚举变更），按 README semver 规则属**向后兼容的 minor**，非破坏性 major。`preview_lod`/`render_lod` 兼容字段保留且语义不变，无需等小程序升级即可发布。
- 协调点：发布走 tag `contract-v0.2.0` → `contract-package-publish.yml`（受保护 Environment `contract-release`，需发布管理员审批）；小程序可自主择时升级到 0.2.0 以消费三产物字段，升级前继续用 `preview_lod`/`render_lod` 不受影响。
- 验证：`typecheck`、`check:contents`、`check:openapi-drift` 全通过；README 变更记录已加 0.2.0 条目

### P1-4：layout 接口按件资产绑定（复用编译匹配口径）

状态：已完成（2026-08-16）

- 文件：`floorplans/service.py`、`floorplans/schemas.py`、`scene_compiler/assets.py`
- 内容：
  - **匹配逻辑抽取**：把 `resolve_furniture_bindings` 的 slot→资产匹配核心抽为可复用函数，编译器与 layout 共用同一事实源
  - **无 style_kit 口径**：layout 时点用户可能未选风格，匹配以「slot_id + 房间类型 + ready 资产」为准，style_kit 相关过滤跳过；layout 绑定仅用于 2D 平面图与缩略图，**不代表最终编译结果**
  - **偏差容忍**：layout 绑定与最终 manifest 绑定允许不一致（layout 早于风格选择）；以 manifest 为 3D 渲染真源，layout 绑定仅供 2D 展示。文档需写明此口径
  - layout 响应带 `asset_bindings[]`（含 `plan_2d` + 可选 `preview_lod2`），签名 URL 出参翻译
- 验证：GET/PUT layout 返回每 slot 的 plan_2d 签名 URL；未选风格时也能给出绑定；无资产时 unresolved
- 影响：layout 接口契约（增量，非破坏）
- 实施记录：`resolve_furniture_bindings` 的匹配核心抽为 `resolve_slot_binding`（编译器与 layout 共用事实源，编译路径 83 用例无回归）；`StructureLayoutResponse` 增 `asset_bindings[]`（`LayoutAssetBinding` 含 `plan_2d`+可选 `preview_lod2`，签名 URL 出参翻译）；layout GET/PUT 路由从 `get_structure_snapshot_service`（无存储）切换至新增 `get_layout_service`（注入 `design_model_storage`），无存储时 `asset_bindings` 返回空不阻塞布局；新增 3 用例（resolved 含签名 plan_2d / 无存储跳过 / 无候选 unresolved）；OpenAPI 重导出含 `LayoutAssetBinding`，api-client 重生成、typecheck 与漂移检查通过；受影响范围 199 用例全过

### P1-5：文档与验收

状态：已完成（2026-08-16）

- 更新 `miniapp-integration.md`（layout 资产绑定 + manifest 三产物 + 兼容字段语义 + 降级约定）
- 更新需求文档 §11 开放问题结论（方案 A、plan_2d 双挂、色块降级）
- 验收清单对照 §10 逐条核验
- 实施记录：`miniapp-integration.md` §5.3 补 `asset_bindings[]` 字段表与无 style_kit/偏差容忍口径，§7.4 补三产物字段、色块降级约定与 `preview_lod`≡`preview_lod1` 语义，§10 补边界（layout 资产签名 URL、移除本地映射）；需求文档 §10 平台侧 4 项打勾（小程序侧留待）、§11 四个开放问题写入结论

## 6. 影响面与兼容策略

- **契约变更性质（已修正）**：manifest binding 新增字段均为**可选**，属向后兼容的 **minor** 变更（`0.1.0`→`0.2.0`），非破坏性。`preview_lod`/`render_lod` 兼容字段保留且语义不变；旧版小程序不受新字段影响，可自主择时升级。后续若移除兼容字段才构成破坏性 major 变更。
- **缓存失效机制（已修正）**：artifact 缓存键是 `(tenant_id, scene_spec_snapshot_id, artifact_kind, compiler_version)`，manifest 结构变化**不会**自动让旧行失效。因此 P0-2 必须**递增 `COMPILER_VERSION`（v7→v8）**，旧产物在新版本下按需重编译出含新字段的 manifest。SceneSpec 未变时快照仍复用（不重复扣编译成本），仅编译产物因版本号变化而重建。
- **存量资产保护（已补充）**：ready 闸维持 preview+render；`plan_2d`/`preview_lod2` 初期为可选下发，缺失时字段为 `None`、不降级 resolved。待存量资产补齐手工上传 plan_2d / 重派生 preview_lod2 后，再评估是否收紧闸门（单列任务，不在本期）。
- **数据库**：不改表结构（复用 `DesignAssetLod`），无需 Alembic migration。
- **C 端门禁**：响应无 `storage://`/对象键；签名 URL 限时；`content_hash` 供按件复用。

## 7. 验证方式

- `cd apps/api && uv run pytest tests/domains/design_assets/ tests/domains/scene_compiler/ tests/domains/floorplans/`
- `cd apps/api && uv run ruff check .`
- OpenAPI 导出 + `npm --workspace packages/api-client run generate && npm --workspace packages/api-client run typecheck && npm run check:openapi-drift`

## 8. 开放问题（随实施确认）

1. 多房间布局页是否需要「整户 plan_2d 批量」端点以避免 N 次拉取（P2 再定）。
2. 兼容字段 `preview_lod`/`render_lod` 的移除时点（待小程序切换后排期）。
3. 存量资产补齐 plan_2d/preview_lod2 后，readiness 闸是否收紧为「resolved ⇒ plan_2d + preview LOD」（需求 §3 目标态，单列任务评估）。

## 9. 修订记录（v1 → v2）

| # | 类型 | 问题 | 修订 |
| --- | --- | --- | --- |
| 1 | 事实错误 | 计划称需新增 `plan_2d` purpose；实际已存在 | P0-1 精简；v3 进一步确认 plan_2d 经派生同步下发 |
| 2 | 事实错误（最大缺陷） | 误以为 manifest 新字段进 content hash 会使旧 artifact 失效；实际缓存键含 compiler_version，旧 manifest 会一直 `reused` | P0-2 增加 `COMPILER_VERSION` v7→v8 递增；§6 修正缓存失效机制说明 |
| 3 | 关键遗漏 | 若立即按需求 §3 收紧 resolved 闸，存量资产（无 plan_2d）会瞬间全 unresolved、3D 家具消失 | P0-2 明确初期三产物可选下发、不降级；收紧闸门列为后续单独任务（§8.3） |
| 4 | 关键遗漏 | P1-4 低估了 layout 匹配复杂度（依赖 SceneSpecV2/style_kit/房间类型） | P1-4 补：匹配逻辑抽取复用、无 style_kit 口径、layout 与 manifest 绑定偏差容忍 |
| 5 | 关键遗漏 | `preview_lod1` 读取来源未写清，易误同步出冗余 purpose | §3/§4.1 写明 `preview_lod1` 字段从 purpose=`preview` 行读取，不新增 purpose |
| 6 | 较小 | 需求 §4.4 方案 B 的 `preview_lod`≡lod2 与本计划兼容期 `preview_lod`≡lod1 冲突 | §4.1 加语义差异警示，以本计划/OpenAPI 为准 |
| 7 | 较小 | 契约包版本策略缺失 | P0-3 明确 `0.1.0`→`0.2.0` 及小程序升级协调点 |
| 8 | v2 引入的事实错误 | §3 误称 plan_2d 唯一来源是手工上传、不派生同步；与 `mobile_ready` 判定、需求 §8、派生透明通道校验三处矛盾 | v3：`_CATALOG_LOD_SOURCES` 加回 `("plan_2d","plan_2d")`；删「撞车取第一条」表述，改为 upsert 同一行（手工上传自动退化为兜底，无撞车） |
