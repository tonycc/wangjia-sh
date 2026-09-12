# M4-4：appearance_ref 投递（阶段 B1，D3 混合策略）—— 任务级plans

- 任务编号：ASSET-MODEL-001 M4-4（隶属 M4，接续 M4-3）
- 任务名称：把家具级 `appearance_ref` 按 D3 混合策略接入 AI 渲染 bundle——主推家具逐张直投 + 次要家具 contact sheet，prompt 显式点名
- 关联主计划：[M4 AI 控制接入plans §7 M4-4](./2026-08-17-task-ASSET-MODEL-001-M4-ai-control-integration-implementation-plan.md)
- 上游已完成：M4-1（绑定穿透+冻结钉定）、M4-2（GLB 栅格化器）、M4-3（control-renderer-v6 + source_to_canonical 钉定）
- 决策（2026-08-17 用户定案）：
  ① **新增 `appearance_ref` role**（真实语义，扩 CONTROL_MAP_ROLES + ali_multimodal.roles）；
  ② **top-K 按画面占比**（复用 `furniture_screen_spots` 投影像素面积）；
  ③ **K=3 主推逐张 + 1 张 contact sheet**（基础3 + 主推3 + sheet1 = 7/9，留 2 槽余量）；
  ④ **contact sheet 固定网格拼版 + recipe 版本化**（确定性，进 bundle_hash 口径）；
  ⑤ **prompt 显式点名**（A1 顺序语义 + 文字声明图序与家具对应）。
- 状态：已完成（2026-08-17，验证通过，见 §8 实施记录）

---

## 1. 任务目标与范围

把派生产物 `appearance_ref`（家具级外观参考图，webp，1–4 变体，固定相机中性背景）真正接入
AI 渲染主链，实现「商品保真」的外观约束。这是 M4 的第二个产物接线（第一个是 M4-2 的 ai_control）。

按 D3 混合策略：
- **主推家具**（画面占比 top-K=3）：逐张直投其 `appearance_ref` 为独立 `model_input` 图。
- **次要家具**：拼一张 contact sheet（固定网格 + recipe 版本化）作为 1 张 `model_input` 图。
- **prompt**：显式声明图序与家具对应（A1 顺序语义 + 文字点名）。

**范围边界**：
- 只做 B1 阶段的 appearance_ref 投递；不改 ai_control 栅格化（M4-2 已完成）。
- 不引入 A2 bbox 引导（留 B2/M4-7）。
- 不做 depth/normal/silhouette 扩图（M4-7/B2，届时 9 图槽位重新分配）。
- 9 图预算：基础 3（whitebox/semantic/style_ref）+ 主推 3 + sheet 1 = 7/9，留 2 槽余量。

成功标志：
- bundle 含 `appearance_ref` role 的 model_input 图（主推逐张 + contact sheet），content_hash 可对账。
- contact sheet 确定性拼版（同输入必同输出），recipe 版本入 bundle_hash。
- prompt 显式声明图序与家具对应；provenance 可区分主推/sheet。
- 槽位 ≤9（fail-closed 超额防护）。

---

## 2. 当前实现现状（以代码为准）

- **bundle 结构**（`control_bundle.py`）：`ControlBundle.control_maps: tuple[ControlMapAsset]`，
  `ControlMapAsset(role, delivery, png_bytes, width, height, content_hash, parameters)`；
  `_derive_bundle_hash` 把 (order, role, delivery, content_hash, w, h, parameters) 全部入 hash。
- **role 词表**（`capabilities.py:18`）：`CONTROL_MAP_ROLES = {whitebox, semantic, instance, depth,
  style_ref, lineart}`，**不含 `appearance_ref`**；`ali_multimodal.roles = {whitebox, semantic,
  style_ref}`，preflight 按 `asset.role in caps.roles` fail-closed。
- **9 图预算**：`ali_multimodal.max_control_images=9`，`supports_multi_image=True`。
  当前 model_input = whitebox + semantic + style_ref = 3 张。
- **style_ref 投递范式**（`control_bundle.py:_make_style_reference_asset`）：从冻结快照读字节 →
  校验 content_hash/尺寸 → EXIF 转正 + `ImageOps.fit` 归一到输出尺寸 → 转 PNG → 入 bundle。
  appearance_ref 可复用同一「读字节→校验→归一→PNG」范式。
- **画面占比数据源**（M4-1 已落地）：`builder_v2.py` 冻结时算 `furniture_screen_spots`
  （`perspective.furniture_screen_spots`，按冻结相机投影的屏幕占位），用于 prompt 点名。
  需在冻结/渲染链取到每件家具的投影面积做 top-K 排序。
- **冻结快照**（M4-3 已完成）：`furniture_artifacts[slot_id]` 已钉定 `appearance_ref` 的
  content_hash/object_path/mime_type（`ArtifactRefSnapshotV1`）。渲染按 object_path 读字节。
- **prompt**（`prompt.py:RenderPromptBuilder.build`）：`has_style_reference` 时声明「图1白模、
  图2语义、图3风格参考」。需扩展为声明后续 appearance_ref 图序与家具对应。

---

## 3. 涉及文件

| 模块 | 文件 | 改动 |
| --- | --- | --- |
| role 词表 | `app/integrations/ai_render/capabilities.py` | `CONTROL_MAP_ROLES` + `ali_multimodal.roles` 增 `appearance_ref` |
| bundle 组装 | `app/domains/rendering/control_bundle.py` | 增 `AppearanceRefInput` / contact sheet 拼版（recipe 版本化）/ appearance_ref asset 装配；`build_control_bundle` 接入 |
| recipe 常量 | `control_bundle.py` | `APPEARANCE_REF_RECIPE_VERSION`（类比 `STYLE_REFERENCE_RECIPE_VERSION`） |
| top-K 选择 | `app/domains/rendering/pipeline.py` 或新模块 | 按 `furniture_screen_spots` 画面占比选 top-3 主推，其余进 sheet |
| prompt | `app/domains/rendering/prompt.py` | 增 appearance_ref 图序与家具对应声明（主推点名 + sheet 说明） |
| 渲染接入 | `app/domains/rendering/pipeline.py` | 读冻结 appearance_ref 字节、选 top-K、拼 sheet、喂 build_control_bundle |
| 测试 | rendering/scenes 相关 | role 放行、top-K 选择、sheet 确定性、prompt 声明、槽位防护 |

---

## 4. 开发步骤

### 步骤 1：appearance_ref role 入词表 + capabilities
- `capabilities.py`：`CONTROL_MAP_ROLES` 增 `"appearance_ref"`；`ali_multimodal.roles` 增
  `"appearance_ref"`（注释：B1 家具级外观约束，G5 供应商无原生语义，靠 A1 顺序+prompt 点名）。
- `control_bundle.py`：增 `ROLE_APPEARANCE_REF = "appearance_ref"`。

### 步骤 2：AppearanceRef 输入结构 + 读取范式
- 新增 `AppearanceRefInput`（类比 `StyleReferenceInput`）：`png_bytes/content_hash/width/height/
  object_path/slot_id/furniture_name`（带家具身份供 prompt 点名）。
- pipeline 从冻结 `furniture_artifacts[slot_id]` 读 `appearance_ref` 字节（沿用 M4-2/M4-3 的
  content_hash 钉定 + storage.open_object），归一（EXIF 转正 + fit + PNG）复用 style_ref 范式。

### 步骤 3：top-K 主推选择（画面占比）
- 用冻结 spec 的 `furniture_screen_spots`（或冻结时持久化的投影面积）计算每件家具画面占比，
  取 top-3 为主推（直投），其余进 contact sheet。
- 无 spots 数据时回退：按家具尺寸（width×depth×height）近似占比，保证确定性。

### 步骤 4：contact sheet 固定网格拼版 + recipe 版本化
- 新模块（或 control_bundle 内）实现确定性拼版：固定网格（如 2×2/按数量自适应行列），单元格
  按 slot_id 字典序排序；每格放该家具 appearance_ref 归一缩略图 + 可选文字标签。
- `APPEARANCE_REF_RECIPE_VERSION = "appearance-ref-recipe-v1"`；recipe 版本 + 拼版参数
  （行列/单元格尺寸/排序）入 `ControlMapAsset.parameters`，进而入 bundle_hash。
- webp→PNG 转换纳入同一 recipe（确定性）。

### 步骤 5：build_control_bundle 接入 + 槽位防护
- `build_control_bundle` 增 `appearance_refs: tuple[AppearanceRefInput] | None` 与
  `appearance_sheet: ... | None` 参数；主推逐张 `_make_asset(ROLE_APPEARANCE_REF, ...,
  delivery=model_input)`，sheet 作为一张 model_input。
- 槽位防护：model_input 总数（whitebox+semantic+style_ref+主推+sheet）> 9 时 fail-closed
  `ControlMapBuildError`，不超额裸发。

### 步骤 6：prompt 显式点名
- `prompt.py`：有 appearance_ref 时声明图序——「图4是{家具名}的外观参考图、图5是…；图7是
  其余家具外观拼图（contact sheet）」，并钳制「按对应外观渲染该家具颜色/材质/造型」。
- 与现有「图1白模/图2语义/图3风格」声明衔接（图序连续）。

### 步骤 7：测试 + 全量验证
- role 放行：appearance_ref 不被 preflight 拦。
- top-K 选择确定性（同输入同选择）。
- contact sheet 确定性（同输入同字节）+ recipe 版本入 hash。
- prompt 声明含家具对应。
- 槽位 >9 时 fail-closed。
- 全量 pytest + ruff。

---

## 5. 验证方式

```bash
cd apps/api && uv run pytest tests/domains/rendering -q
cd apps/api && uv run pytest            # 全量
cd apps/api && uv run ruff check .
```

- 关键断言：bundle 含 appearance_ref model_input（主推 + sheet）；contact sheet 确定性；
  prompt 含图序与家具对应；槽位 ≤9；provenance content_hash 可对账。

---

## 6. 影响面与上下游

- **上游依赖**：M4-3 已完成（appearance_ref 已随 furniture_artifacts 钉定 content_hash/object_path）。
- **下游影响**：M4-5 provenance（区分主推/sheet 来源 + content_hash 留痕）、M4-7/B2（9 图槽位
  重新分配时回收 appearance_ref 槽位）。
- **契约影响**：扩 `CONTROL_MAP_ROLES` + `ali_multimodal.roles`（**B1 阶段首次协议能力扩展**，
  因 appearance_ref 无现有 role 可复用）；新增 `APPEARANCE_REF_RECIPE_VERSION`。
  不改 API request/response、不改数据库。**后续修正**：本计划原声明不改
  `CONTROL_BUNDLE_SCHEMA_VERSION`，但复审后为解决同 role 多 appearance_ref 的存储覆盖与
  Q0 折叠，`ControlMapAsset` 引入唯一 `map_id`（身份契约根本变化），版本已升
  **control-bundle-v3**，`FrozenInputContractV2` 同步。
- **bundle_hash 影响**：新增 appearance_ref 图 + recipe 参数入 hash → bundle_hash 变化（正常，
  新投递内容）。
- **供应商**：ali_multimodal 多图 messages 顺序承载 appearance_ref（A1）；效果待 M4-5 微信实测。

---

## 7. 风险

| 风险 | 说明 | 缓解 |
| --- | --- | --- |
| 供应商不识别 appearance_ref 语义 | G5：无家具级外观协议角色，模型可能忽略 | A1 顺序语义 + prompt 显式点名；M4-5 微信实测收口，不达标不上线 |
| contact sheet 单件保真弱 | 拼图覆盖广但单件细节损失 | 主推逐张直投保关键件；sheet 只承载次要家具；实测评估 |
| 拼版不确定性 | 网格/排序/字体渲染差异 → hash 漂移 | 固定网格 + slot_id 字典序 + 无字体（纯图）+ recipe 版本化；同输入同字节单测 |
| 槽位超额 | 主推+sheet 与基础图叠加超 9 | fail-closed 防护 + 预留 2 槽；B2 扩图时重新分配 |
| top-K 数据源缺失 | 冻结 spec 无 spots 时无法算画面占比 | 回退尺寸近似占比（确定性）；优先用冻结 spots |

---

## 8. 实施记录（2026-08-17，M4-4 已完成）

**实现要点**

- **role 词表**：`capabilities.py` `CONTROL_MAP_ROLES` + `ali_multimodal.roles` 增 `appearance_ref`
  （注释 G5：供应商无家具级外观协议语义，靠 A1 顺序+prompt 点名）；`control_bundle.py` 增
  `ROLE_APPEARANCE_REF`。**这是 B1 阶段首次协议能力扩展**（appearance_ref 无现有 role 可复用）。
- **数据结构 + recipe**：`control_bundle.py` 增 `AppearanceRefInput`（含 slot_id/furniture_name 供
  prompt 点名）、`APPEARANCE_REF_RECIPE_VERSION="appearance-ref-recipe-v1"`、
  `APPEARANCE_REF_TOP_K=3`、`_MAX_CONTROL_IMAGES=9`。
- **主推逐张直投**：`_make_appearance_ref_asset`——content_hash 校验 + EXIF 转正 + contain 居中
  白底 + PNG（**不模糊背景**，保留颜色/材质/造型细节，区别于 style_ref）；parameters 带
  slot_id/furniture_name/recipe/delivery_kind=primary。
- **contact sheet 固定网格拼版**：`build_appearance_contact_sheet`——slot_id 字典序排序 +
  固定网格（cols=ceil(√n)）+ contain 居中白底 + 无字体渲染（纯图）；确定性（同输入同字节，
  单测断言顺序无关）。webp→PNG 转换纳入 recipe。sheet asset 的 parameters 带 recipe +
  delivery_kind=contact_sheet + slot_ids + source_content_hashes。
- **build_control_bundle 接入**：新增 `appearance_primary`/`appearance_sheet_refs` 参数；图序固定
  在 whitebox/semantic/style_ref 之后（prompt 按图序点名）；**槽位防护 fail-closed**——model_input
  总数 > 9 抛 ControlMapBuildError。
- **top-K 选择（pipeline `_load_appearance_refs`）**：从冻结 `furniture_artifacts` 读
  appearance_ref 字节（content_hash 钉定 + storage.open_object），按**底面积（width×depth）降序**
  选 top-3 主推、其余进 sheet；并列按 slot_id 字典序保证确定性。单件失败仅记日志跳过。
  两处 build 调用点（主渲染 + 全局重生成）均接入。
- **prompt 显式点名**（`prompt.py`）：新增 `_appearance_ref_sentence` + `appearance_primary_names`/
  `appearance_sheet_count` 参数；声明「图N是{家具名}的外观参考图…图M是其余K件家具的外观拼图」，
  并钳制「按对应外观渲染颜色/材质/造型」。图序与 bundle 组装一致。
- **冻结时写 prompt**（`builder_v2.py`）：按与渲染一致的底面积 top-K 规则，从 `slot_bindings`
  选有 appearance_ref 的家具，算主推名单 + sheet 数量写进 frozen_prompt（冻结即定图序）。

**与计划的偏差（已固化）**

1. 步骤 3 原计划「优先用冻结 spec 的 furniture_screen_spots 画面占比」，实际用**底面积近似**。
   原因：`FurnitureSpot` 只有 `name/norm_x/norm_y/depth_m`，**无 slot_id**，同名家具无法可靠映射
   到 slot；且 spots 在渲染时不持久化到 spec。底面积（width×depth）稳定可得、确定性、与「大件
   占画面大」正相关，是画面占比的合理近似。spots 精确占比留作后续增强（需先补 slot_id 映射）。

**验证结果**

- 新增 `tests/domains/rendering/test_appearance_ref.py`（10 项）：role 入词表/capabilities、主推
  归一+hash 校验、hash 不匹配拒绝、contact sheet 确定性（顺序无关）+空输入 None、prompt 图序
  声明（含/不含 style_ref）、bundle 主推+sheet 装配、槽位超预算 fail-closed、prompt builder 集成。
- `test_glb_rasterizer.py::test_load_appearance_refs_topk_by_base_area`：top-K 底面积排序 +
  sheet 拆分 + 确定性 + 家具名携带。
- `pytest tests/domains/rendering`：702 passed；`tests/domains/scenes`：77 passed。
- `ruff check .`：All checks passed；ReadLints 无错误。

**影响确认**

- 扩 `CONTROL_MAP_ROLES` + `ali_multimodal.roles`（B1 首次协议扩展）；新增 recipe 版本常量。
- 未改 API request/response、数据库表结构。**后续修正**：`CONTROL_BUNDLE_SCHEMA_VERSION`
  已升 control-bundle-v3（`ControlMapAsset.map_id` 身份契约变化，见 §契约影响）。
- bundle_hash 因新增 appearance_ref 图 + recipe 参数变化（正常，新投递内容）。
- 槽位预算：基础 3 + 主推 3 + sheet 1 = 7/9，留 2 槽余量（B2 扩 depth/normal 时重新分配）。

**下一步**：M4-5 provenance + 评测 + 微信实测（区分真几何/footprint 与主推/sheet 来源，
content_hash 留痕；输出侧一致率评测；微信开发者工具端到端实测 B1 效果）。

---

## 9. 冻结显式投递计划重构（2026-08-18，P1-6 修复）

原方案在「冻结时写 prompt 图序声明」与「运行时 `_load_appearance_refs` 重算 top-K」两处各
实现一套排序逻辑，存在双实现漂移风险（P1-6）；且运行时 `except Exception: continue` 会跳过
失败图并压缩图序，导致 prompt 声明与实发图错位。本轮改为**冻结显式投递计划 + 读取失败
fail-closed**：

- **新增 `AppearanceDeliveryItemV1`**（`schemas_v2.py`）：`map_id`/`delivery_kind`
  （`primary`/`contact_sheet`）/`slot_ids`/`furniture_names`。`DesignLayerV2` 新增
  `appearance_delivery_plan: list[AppearanceDeliveryItemV1]`，列表顺序即供应商投递顺序
  （接在 whitebox/semantic/style_ref 之后），纳入 SceneSpec content_hash。
- **冻结时一次 top-K**（`builder_v2.py`）：按底面积 top-K 一次落定 plan（primary 逐项 +
  其余进一张 contact sheet），同一份 plan 既写 `appearance_delivery_plan`，又派生
  `appearance_primary_names`/`appearance_sheet_count` 供 prompt 图号——prompt 与运行时
  不再各自排序。map_id 用 `control_bundle.appearance_primary_map_id` /
  `appearance_sheet_map_id`（builder 与渲染共用同一推导，sheet map_id 与 slot 顺序无关）。
- **运行时严格按计划物化**（`pipeline._load_appearance_refs_from_storage` 重写）：删除
  `except Exception: continue`，改为按 plan 顺序逐项物化——不重排序、不重跑 top-K、不跳
  失败项；contact sheet 任一源图缺失/hash 不符 → 整张 sheet 失败（禁缩水拼图）。对象 404 /
  hash 不符 / 解码失败 → `ControlMapBuildError`（付费模型调用前终止，fail-closed）；
  存储 5xx/超时（`StorageBackendError`）不捕获，上抛交 worker 重试（瞬时/确定失败分离）。
- **统一冻结产物读取器**（`pipeline.read_frozen_artifact`，M4-5/P2-7）：流式读 +
  SHA-256 + `byte_size` 上限校验，异常分 `StorageObjectNotFoundError`（404，确定）/
  `StorageBackendError`（5xx/超时，瞬时）/`FrozenArtifactHashMismatchError`（内容问题，
  确定）。`ArtifactRefSnapshotV1`/`SlotArtifactRef` 新增 `byte_size`，freezing 从
  `DesignAssetArtifact.byte_size` 填充。
- **ai_control 装载**（`pipeline._load_furniture_meshes_from_storage`）：走同一读取器；
  hash 不符 / 404 / GLB 解析失败一律 fail-closed（禁止静默回退 footprint）；`StorageBackendError` 上抛重试。
- **Q0 回放同口径**：`_load_appearance_refs_from_storage` / `read_frozen_artifact` 均为
  模块级（storage 参数化），生产渲染与 Q0 回放共用同一 plan 与读取逻辑。

**测试**（`test_appearance_ref.py` +7，`test_scene_spec_v2.py` +2）：

- plan 顺序物化（不受存储/字典顺序影响）、plan 为空返回空、中间 primary 缺失 fail-closed、
  hash 不符 fail-closed、contact sheet 缺源图整张失败、`StorageBackendError` 上抛重试、
  ai_control hash 不符回退 footprint、builder 冻结显式 plan（顺序/map_id/prompt 同源）、
  无 appearance_ref 时 plan 为空。
- 删除 `test_glb_rasterizer.py::test_load_appearance_refs_topk_by_base_area`（运行时 top-K
  重算逻辑已移除，由 plan 物化测试取代）。
- 全量 `pytest`：**2396 passed**；`ruff check .`：All checks passed。

**Schema 说明**：SceneSpec v3（`schema_version=3`）尚未发布持久化快照，直接把
`appearance_delivery_plan` 纳入 v3；`byte_size` 为可选字段，旧构造不传时默认 `None`（读取器
跳过大小校验，仍核 hash），向后兼容。未 bump 外层 SceneSpec 版本。
