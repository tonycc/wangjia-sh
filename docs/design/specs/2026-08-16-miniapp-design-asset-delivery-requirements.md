# 小程序设计资产 C 端交付需求（规格草稿）

> 状态：部分过时（由小程序仓库 `wangjia-sh-app` 侧提出，供平台排期）  
> 日期：2026-08-16  
> 2026-08-20 产品决定：户型布局页 **2D 彩平不再消费派生 `plan_2d`**，改用仓库内固定品类 PNG 俯视图（`pkg-design/assets/furniture-icons/`）；缺图回退色块。3D 仍消费 `preview_lod1` / `preview_lod2`。平台 **新派生不再生成 `plan_2d`**；存量产物仍可在 layout/manifest 中只读下发，字段为 `null` 时属正常。  
> 相关：`docs/development/api-integration/miniapp-integration.md` §5 / §7、`docs/design/specs/2026-08-14-design-model-derivation-optimization-design.md` §9

## 1. 背景

当前小程序：

- **3D**：`render-space` 已部分接入 `preview-artifact` 的 `preview_lod`；`layout-confirm` 仍用本地 COS 关键词 → GLB。
- **2D**：布局彩平使用本地 SVG（`furniture-icons`）+ 硬编码 COS 俯视 PNG；layout 响应无图片字段。

平台目录/派生已具备 `plan_2d` / `preview_lod1` / `preview_lod2` 等 purpose，但 **C 端契约尚未完整下发 `plan_2d`，且 LOD 未在响应中区分 lod1/lod2**。在缺口补齐前，小程序无法删除本地家具资产。

## 2. 目标与非目标

### 目标

1. 布局平面图、布局 3D 鸟瞰、出图页 3D、缩略图截图全部只加载服务端签名 URL。
2. 小程序只按 `slot_id` + `content_hash` 缓存文件内容，**不持久化签名 URL**，不拼接 COS 键 / `storage://`。
3. 契约进入 `@tonycc/api-client` 精确版本；破坏性变更走兼容窗口。

### 非目标

- 不向小程序暴露 `canonical` 源文件、`ai_control`、`appearance_ref`、对象存储键、内部 `storage://`。
- 不要求小程序直连对象存储或管理端 API。
- 不在本需求中改 AI 出图控制链。

## 3. 每个家具实例的绑定信息

布局中每个摆放项必须能解析到一条绑定（建议与 `DesignAssetBinding` 对齐并扩展）：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `slot_id` | 是 | 与 `FurnitureItemView.slot_id` 一一对应 |
| `status` | 是 | `resolved` \| `unresolved` |
| `design_asset_id` | resolved 时 | 资产身份 |
| `content_version` | resolved 时 | 内容版本 |
| `semantic_category` | 建议 | 语义类；展示名可继续用 layout `name` |
| `width_mm` / `depth_mm` / `height_mm` | 建议 | 与 layout 足迹交叉校验 |
| `default_orientation_deg` | 建议 | canonical 正面；**取代小程序本地 MODEL_OFFSETS** |
| `reason_code` | unresolved 时 | 稳定错误码，供降级提示 |

约定：

- `resolved` ⇒ 至少具备可用的 **`plan_2d` + 一个 preview LOD**（见下节）；否则应标为 `unresolved`。
- `unresolved` ⇒ 小程序只画色块/轮廓，不加载远程文件，不出现空白家具。

## 4. 三类 C 端交付产物（purpose）

每个 **resolved** 资产，C 端需要下列可加载产物。字段形状对齐 `LodBinding`（或等价 Artifact 绑定）：

`uri`（限时 HTTPS）、`content_hash`（SHA-256）、`byte_size`、`format`（及可选 `mime` / `content_version` / `lod_id`）。

### 4.1 `plan_2d`（俯视 2D）— **当前最大缺口**

| 项 | 要求 |
| --- | --- |
| 格式 | WebP 优先，PNG 可 |
| 内容 | 透明背景俯视；主体不贴边 |
| 朝向 | 与 layout `orientation_deg` + `default_orientation_deg` 约定一致（正面需文档写死） |
| 体积 | 对齐现有 Artifact Profile（约 ≤ 200–300 KiB 量级） |
| 消费者 | `layout-confirm` 平面图、家具列表缩略图 |

无此项则无法删除本地 SVG / COS 俯视 PNG。

### 4.2 `preview_lod2`（轻量 3D）

| 项 | 要求 |
| --- | --- |
| 格式 | GLB |
| 用途 | 布局鸟瞰、出图页远景/铺场、缩略图截图 |
| 预算 | 目标 ~800 KiB，硬上限 ~1 MiB；约 10k 三角面（以平台 Profile 为准） |

### 4.3 `preview_lod1`（标准 3D）

| 项 | 要求 |
| --- | --- |
| 格式 | GLB |
| 用途 | 室内平视近景 / 选中对象升级 |
| 预算 | 目标 ~2 MiB，硬上限 ~3 MiB；约 30k 三角面 |

### 4.4 字段语义澄清（必须写入 OpenAPI）

现状 manifest 多为单一 `preview_lod`。需二选一并文档化：

- **方案 A（推荐）**：响应显式包含 `plan_2d`、`preview_lod2`、`preview_lod1`；或  
- **方案 B**：保留 `preview_lod` ≡ `preview_lod2`，另增 `preview_lod_detail` ≡ `preview_lod1`，并单独下发 `plan_2d`。

整场景 `glb_url` + `glb_content_hash` 可保留作可选加速，**不能替代**按件 `plan_2d` / LOD（编辑、按 hash 复用、单件降级都需要按件）。

## 5. API 下发入口

### 5.1 布局接口（2D 首屏，优先）

扩展：

- `GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout`
- `PUT /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout`（响应同样带回绑定）

在每个 `items[]` 上增加资产字段，或并行返回 `asset_bindings[]`（按 `slot_id` 索引），至少包含：

```text
slot_id, status, design_asset_id, content_version,
plan_2d: { uri, content_hash, byte_size, format },
preview_lod2?: { … }   // 可选预取
```

目的：平面图**不必**先编译整房 `preview-artifact`。

### 5.2 场景预览接口（3D）

继续：

- `POST /../development/api-integration/v1/structure-snapshots/{snapshot_id}/preview-artifact` body `{ room_id }`（免费预览）
- `PUT /../development/api-integration/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact`

`manifest.furniture_bindings[]` 补齐 §4 三类产物（至少 `plan_2d` + lod2；lod1 建议同下发）。

规则保持：

- 签名 URL 仅在出参边界生成，不入库。
- 布局/结构未变可 `reused=true`；变更自动重编译。
- 每次进入 3D 预览重新拉取最新 artifact。

## 6. 场景级字段（已有，需保持）

| 字段 | 用途 |
| --- | --- |
| `nodes[]` | 世界坐标 mm、朝向；可与 layout 交叉校验 |
| `target_room_id` | 确认编译房间 |
| `glb_url` / `glb_content_hash` / `glb_byte_size` | 可选整场景加载 |
| `issues[]` | 如 `furniture_unresolved`、`asset_not_ready` |
| 版本戳 | `compiler_version`、`asset_match_rules_version` 等 |

## 7. 交付与门禁

1. C 端**只**收到 HTTPS 签名 URL；禁止 `storage://`、对象键泄漏。  
2. URL 有时效；过期后客户端重拉清单；用 `content_hash` 判断是否需重新下载字节。  
3. 朝向约定统一文档化；小程序删除本地标定表。  
4. 单房首屏模型合计目标 ≤ 8 MiB（硬上限 10–12 MiB）；真机验收在小程序仓库。  
5. 变更进入 OpenAPI → 发布 `@tonycc/api-client` 新精确版本 → 小程序升级后再删本地资产。

## 8. 与现状差距

| 能力 | 目录/派生 | C 端已暴露 | 阻塞小程序删本地？ |
| --- | --- | --- | --- |
| `plan_2d` | 有 | **无** | **是** |
| `preview_lod`（近 lod2） | 有 | 部分（render-space） | 3D 全链路需补 layout / 缩略图 |
| `preview_lod1` | 有 | **未区分下发** | 近景升级未就绪 |
| layout 上的资产绑定 | — | **无** | **是**（2D） |

## 9. 建议实施顺序

1. **P0**：C 端暴露 `plan_2d`（layout 和/或 preview-artifact binding）+ OpenAPI / 契约包。  
2. **P0**：明确 lod1/lod2 字段语义并写入契约。  
3. **P1**：layout 响应带 `slot_id` 级绑定（含 `plan_2d`），支持彩平零本地图。  
4. **P1**：preview-artifact binding 稳定含 `plan_2d` + lod2（+ lod1）。  
5. **P2**：小程序升级契约：layout-confirm / render-space / 缩略图全切服务端；删除本地家具 SVG、COS 映射、`furnitureModelBaseUrl`、`model-orient`。

## 10. 验收标准（平台 + 小程序）

平台侧（本期已交付，验证见plans §7）：

- [x] 任意 resolved 槽位：layout 或 artifact 均可拿到可下载的 `plan_2d` 签名 URL + hash（资产已派生该产物时；存量未补齐的资产该字段为 `null`，见 §8 差距）。
- [x] 任意 resolved 槽位：artifact 可拿到至少 lod2 级 GLB 签名 URL + hash（`preview_lod2` 可选下发，缺失为 `null`）。
- [x] 响应中无 `storage://`；OpenAPI 与 `@tonycc/api-client`（0.2.0）类型一致（漂移检查通过）。
- [x] unresolved / 缺产物行为可测且稳定（layout 无候选 → `unresolved`；缺可选产物 → 字段 `null`，均不降级）。

小程序侧（2026-08-20 口径）：

- [x] 户型布局页 2D 用品类固定 PNG 俯视图，不绘制 `plan_2d`；3D 鸟瞰/出图页消费 preview LOD 签名 URL，缺 LOD 时体块兜底。

## 11. 开放问题（已随实施确认结论）

1. `plan_2d` 挂载入口 —— **结论：两者都下发**，layout 为 P0 优先（2D 首屏），preview-artifact 同步提供（§7.4 manifest `plan_2d` 字段）。
2. lod 字段方案 —— **结论：方案 A**，manifest 显式暴露 `preview_lod1`/`preview_lod2`/`plan_2d`；`preview_lod1`≡`preview_lod` 为兼容字段。
3. 过渡期降级 —— **结论：一律色块兜底**，不再允许小程序本地 SVG/模型降级，以彻底移除本地资产映射。
4. 多房间布局页「整户 plan_2d 批量」—— **本期不做**，layout 已按 slot 逐件下发；是否再提供批量端点列为后续优化（P2）。
