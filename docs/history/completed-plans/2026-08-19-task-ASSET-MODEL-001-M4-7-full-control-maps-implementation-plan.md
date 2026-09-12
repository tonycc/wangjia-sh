# M4-7：全量控制图（阶段 B2）—— 任务级plans

- 任务编号：ASSET-MODEL-001 M4-7（隶属 M4，接续 M4-6）
- 任务名称：把 `depth` / `normal` / `silhouette` 从栅格化器产出并在实测通过后并入 `model_input`
- 关联主计划：[M4 AI 控制接入plans §7 M4-7](./2026-08-17-task-ASSET-MODEL-001-M4-ai-control-integration-implementation-plan.md)
- 关联规格：[设计模型自动派生优化设计 §4 / §10](../specs/2026-08-14-design-model-derivation-optimization-design.md)
- 上游已完成：M4-1～M4-6（绑定冻结、GLB 栅格、control-renderer-v6、appearance_ref、provenance、binding_token）
- 状态：已完成（2026-08-19 微信实测通过，新任务默认冻 control-renderer-v7）

---

## 0. 本任务定案（落地前锁死，不再开放讨论）

主计划把 D3 槽位重分配与 A2 bbox 细节留给 B2。本文件给出可执行定案：

### 0.1 版本与在线闸

- 新增冻结版本 `control-renderer-v7`。v7 = v6（真几何 semantic + appearance_ref）**再加上**
  depth / normal / silhouette 作为 `model_input`。
- 运行时继续同时支持 v5 / v6 / v7；旧任务只认自己冻结的版本，不得随开关升级。
- 新任务开发期间默认仍冻 v6。新增 `Settings.control_renderer_v7_enabled`。
  仅当该开关为 true **且** `control_renderer_v6_enabled` 为 true 时，才冻 v7。
  v6 关掉时即使 v7 打开也冻 v5（与现网回退口径一致）。
- 2026-08-19 微信实测通过后，`control_renderer_v7_enabled` 默认改为 `True`（步骤 8）。
  回退 v6 设 `AI_INTERIOR_CONTROL_RENDERER_V7_ENABLED=false`。

### 0.2 9 图槽位重分配（D3）

供应商 `ali_multimodal.max_control_images=9`，超额 fail-closed（已有）。

| 图序 | role | v6（现状，7/9） | v7（满 9） |
| --- | --- | --- | --- |
| 1 | whitebox | model_input | model_input |
| 2 | semantic | model_input（真几何） | 同左 |
| 3 | style_ref | model_input（可缺） | 同左 |
| 4 | depth | 不产 | model_input |
| 5 | normal | 不产 | model_input |
| 6 | silhouette | 不产 | model_input |
| 7– | appearance_ref 主推 | top-K=**3** | top-K=**2** |
| 末 | appearance_ref sheet | 1 张（若有次要件） | 同左 |

算术：基础 3 + 几何 3 + 主推 2 + sheet 1 = **9**。无 style_ref 或无 sheet 时自然留空槽，
不得补无关图凑满。

`APPEARANCE_REF_TOP_K` 改为按冻结版本取值：v6=3，v7=2。冻结 `appearance_delivery_plan`
必须用同一 K，禁止运行时再截断。

instance 图继续 `quality_only`，不占 9 槽。

### 0.3 三张几何控制图编码（recipe；现行 `geometry-control-recipe-v2`）

一次共享 z-buffer 栅格（房间外壳 + 家具 `ai_control`，无网格的家具回退 footprint），再派生三张
PNG，禁止对同一网格跑三遍三角循环。

| role | 像素语义 | 编码 |
| --- | --- | --- |
| depth | 全场景可见表面（外壳+家具） | 8bit 灰度 PNG；反深度 `w=1/z` 线性拉伸到 0–255，近白远黑；无命中像素=0 |
| normal | 全场景可见表面相机空间法线 | RGB PNG；`n' = (n_cam + 1)/2 * 255`；无命中=(128,128,255)（朝向相机） |
| silhouette | 仅家具相对建筑的可见轮廓 | 1bit 观感的 RGB PNG：家具占位 mask 的 4-邻接形态学边缘为白，其余黑 |

常量：`GEOMETRY_CONTROL_RECIPE_VERSION = "geometry-control-recipe-v2"`，写入三张
`ControlMapAsset.parameters`，进入 `bundle_hash`。map_id 固定为 `depth` / `normal` /
`silhouette`（与 whitebox/semantic 同口径，每 role 一张）。

无任何家具网格时仍产出三张图（只有房间外壳的 depth/normal，silhouette 全黑），不得缺 role。

### 0.4 A2 bbox 引导（B2 细节）

- **做**：主推 appearance_ref 的 `ControlMapAsset.parameters` 写入该 slot 的屏幕轴对齐 bbox
  （像素，来源复用 `instance_map` 已有 per-instance bbox；无可见像素则省略 bbox 键）。
  Prompt 对主推件补一句「该家具约在画面区域 (x1,y1)-(x2,y2)」。
- **不做**：不把 `bbox_list` 接到主渲染 generate（那是 repair 定点重绘语义，阶段 0 spike
  已证明会带动整图重绘）。若实测外观对不上位置，另开任务再评估，不在 M4-7 改供应商主调用。

### 0.5 范围边界

- 不改 3:4 画幅、不改小程序裁切。
- 不把 instance 图改成 model_input。
- 不内嵌真实 Blender / 供应商调用；微信实测由用户在开发者工具发起。
- `control-bundle-v3` **不升 schema**：新图仍走现有 `ControlMapAsset`。配方变化用
  `control-renderer-v7` + recipe 版本表达；SceneSpec 升为 **v4**（`scene-canonical-v4`），
  `FrozenInputContractV2.geometry_control_recipe_version` 在 v7 路径必填。
- OpenAPI：仅当 `FrozenInputContractV2.control_renderer_version` 字面量暴露到导出契约时，
  才导出并生成 api-client；禁止手改 `packages/api-client/src/generated/*`。

成功标志：
- v7 bundle 含 depth/normal/silhouette，role 在 `ali_multimodal.roles` 内，preflight 放行。
- 同输入三张几何图字节稳定（进 bundle_hash）。
- v6 任务图序与 K=3 不变；v7 为 K=2 + 三张几何图。
- 超额 >9 fail-closed。
- 默认开关关闭时新任务仍冻 v6。

---

## 1. 当前实现现状（以代码为准）

- `CONTROL_MAP_ROLES` 已含 `depth`，**不含** `normal` / `silhouette`。
- `ali_multimodal.roles` = `{whitebox, semantic, style_ref, appearance_ref}`，发 depth 会被
  preflight `CAPABILITY_CONTROL_ROLE_UNSUPPORTED` 拦下。
- `ROLE_DEPTH` 已在 `control_bundle.py` 声明，**生产路径从不装配 depth 图**。
- `glb_rasterizer.rasterize_mesh_solid` 只往 `RasterCanvas` 填语义色，z-buffer 是
  `list[float]`（`w=1/z`），三角循环结束后 z 被丢弃，没有法线/占位副缓冲。
- `_raster_triangle` / `_fill_triangle`（`semantic_map.py`）只写 color + z。
- v6 图序由 `prompt.planned_control_figures` 生成：whitebox → semantic → style_ref →
  appearance 主推 → sheet。无几何图槽。
- `uses_ai_control_renderer` 只认 v6；`freeze_control_renderer_version` 只在 v6 开关间切换。
- `FrozenInputContractV2.control_renderer_version` Literal 只有 v5/v6。
- `APPEARANCE_REF_TOP_K = 3` 写死；`builder_v2` 在 `online_v6` 时用该 K 冻结投递计划。
- `ali_multimodal._control_map_role_label` 有 depth 文案，无 normal / silhouette /
  appearance_ref。
- instance bbox 已在 `render_instance_map` 产出，可供 A2 读，不必新算投影。

---

## 2. 涉及文件

| 模块 | 文件 | 改动 |
| --- | --- | --- |
| 词表/协议 | `apps/../development/api-integration/app/integrations/ai_render/capabilities.py` | `CONTROL_MAP_ROLES` + `ali_multimodal.roles` 增 `normal`、`silhouette`；`depth` 加入协议 roles |
| 供应商文案 | `apps/../development/api-integration/app/integrations/ai_render/ali_multimodal.py` | `_control_map_role_label` 补 normal / silhouette / appearance_ref |
| 栅格 | `apps/../development/api-integration/app/domains/rendering/glb_rasterizer.py` | 共享 z-buffer 一次填充，派生 depth/normal/silhouette PNG |
| 三角填充 | `apps/../development/api-integration/app/domains/rendering/semantic_map.py` | `_fill_triangle` 可选写入法线/占位副缓冲；或新增 aux 填充函数，禁止复制一套投影 |
| bundle | `apps/../development/api-integration/app/domains/rendering/control_bundle.py` | `ROLE_NORMAL` / `ROLE_SILHOUETTE`；v7 常量与 freeze；K 按版本；装配三张几何图 |
| 配置 | `apps/../development/api-integration/app/core/config.py`、`.env.example` | `control_renderer_v7_enabled: bool = True`（验收后） |
| 冻结契约 | `apps/../development/api-integration/app/domains/scenes/schemas_v2.py` | `control_renderer_version` Literal 增 v7 |
| 冻结构建 | `apps/../development/api-integration/app/domains/scenes/builder_v2.py` | v7 用 K=2；`uses_ai_control_renderer` 含 v7 |
| prompt | `apps/../development/api-integration/app/domains/rendering/prompt.py` | v7 图序插入 depth/normal/silhouette；主推 bbox 文案 |
| 预检 | `apps/../development/api-integration/app/domains/rendering/preflight.py` | v7 期望 role 序列含三张几何图 |
| 渲染接入 | `apps/../development/api-integration/app/domains/rendering/pipeline.py` | v7 调用几何栅格并传入 `build_control_bundle` |
| A2 | `control_bundle.py` + `instance_map` 已有 bbox | 主推 appearance parameters 写 bbox |
| 测试 | 见 §4 步骤 7 | 词表、编码确定性、槽位、版本闸、prompt 图序、v6 回归 |
| 契约（若导出） | `packages/api-client` | 仅脚本生成 |

---

## 3. 开发步骤

### 步骤 1：词表 + 协议 roles + 版本闸骨架

- [x] 词表、协议 roles、v7 常量与 freeze 选择器落地，capabilities 单测通过

- `CONTROL_MAP_ROLES` 增 `"normal"`、`"silhouette"`（`depth` 已在）。
- `ali_multimodal.roles` 增 `"depth"`、`"normal"`、`"silhouette"`。
- `ROLE_NORMAL = "normal"`，`ROLE_SILHOUETTE = "silhouette"`。
- `CONTROL_RENDERER_VERSION_V7 = "control-renderer-v7"` 加入
  `SUPPORTED_CONTROL_RENDERER_VERSIONS`。
- `uses_ai_control_renderer(v)` → `v in {v6, v7}`。
- 新增 `uses_geometry_control_maps(v) -> v == v7`。
- `freeze_control_renderer_version()`：

```python
if not get_settings().control_renderer_v6_enabled:
    return CONTROL_RENDERER_VERSION_V5
if get_settings().control_renderer_v7_enabled:
    return CONTROL_RENDERER_VERSION_V7
return CONTROL_RENDERER_VERSION_V6
```

- `Settings.control_renderer_v7_enabled: bool = False`；`.env.example` 注明打开方式与
  「须同时保持 v6 打开」。
- `FrozenInputContractV2.control_renderer_version` Literal 加入 v7。
- `appearance_ref_top_k(version) -> 2 if v7 else 3`，替换写死的 `APPEARANCE_REF_TOP_K`
  在 builder / 测试中的直接引用。

验证：先改 `tests/integrations/test_ai_render_capabilities.py`（roles 集合、词表超集），
再改实现；`uv run pytest tests/integrations/test_ai_render_capabilities.py -q`。

### 步骤 2：共享 z-buffer 派生三张几何图（TDD）

- [x] 失败单测先红，再实现一次三角循环派生三张 PNG，确定性单测通过

测试文件：`apps/../development/api-integration/tests/domains/rendering/test_glb_rasterizer.py`（已有 mesh 夹具）。

先写失败用例再实现：

1. 同一 mesh + 同一相机调用两次，`depth`/`normal`/`silhouette` PNG 字节各自相等。
2. 近处三角形对应 depth 像素值 **大于** 远处（近白）。
3. 朝向相机的平面 normal 接近 `(128,128,255)`。
4. 无家具时 silhouette 全黑；有家具时边缘为白、内部/背景为黑（允许 1px 形态学宽度）。
5. 非法/空 mesh 不得抛到协议层以外的异常；与现有 `GlbRasterizeError` 口径一致。

实现要点：

- 新增 `GeometryControlMaps`（三份 `png_bytes` + width/height + recipe 版本）。
- 新增 `rasterize_geometry_control_maps(...)`：先画房间外壳（复用 `render_room_solid` 同源
  的外壳三角，只更新 z/法线、可不写语义色），再逐家具 `transform_vertices` + 三角填充。
- 副缓冲与 canvas 同尺寸：`normals: list[tuple[float,float,float]]` 或 numpy `(H,W,3)`，
  `furniture_mask: bytearray`。
- 法线：世界空间三角法线变到相机空间（用现有 `camera_basis`），单位化；退化三角跳过。
- silhouette：对 `furniture_mask` 做 4-邻接 XOR 边缘。
- 深度拉伸：本帧命中像素的 `w` 的 min/max；全空则黑图。min==max 时整幅中灰 128。
- 性能：每个可见三角只走一次 `_fill_triangle`（或 aux 变体）。

### 步骤 3：bundle 装配 + 槽位防护

- [x] v7 装配三张几何图且 ≤9；v5/v6 忽略 geometry_maps

- `build_control_bundle` 增加可选 `geometry_maps: GeometryControlMaps | None`。
- 仅当 `uses_geometry_control_maps(control_renderer_version)` 时装配三张
  `delivery=model_input` 资产，插在 style_ref 之后、appearance_ref 之前（与 §0.2 图序一致）。
- parameters 至少含 `("recipe_version", GEOMETRY_CONTROL_RECIPE_VERSION)`。
- 现有 `_MAX_CONTROL_IMAGES = 9` 检查保持；补一条单测：v7 + style_ref + 2 主推 + sheet +
  三几何 = 9 通过；人为再加一张则 `ControlMapBuildError`。
- v5/v6 传入 `geometry_maps` 必须忽略，不得发出去。

### 步骤 4：pipeline / prompt / preflight 接 v7 图序

- [x] 冻结图序、实发 map_id、preflight role 序列与 v7 对齐

- pipeline 在 v7 且已有 layout/相机时调用步骤 2，把结果传入 `build_control_bundle`。
- `planned_control_figures` 增加 `include_geometry_maps: bool`：true 时在 style_ref 后插入
  图「深度控制图 / 法线控制图 / 轮廓控制图」。
- `planned_control_figures_from_spec` / `planned_model_input_map_ids_from_spec` 按
  `control_renderer_version == v7` 插入 `depth`/`normal`/`silhouette` map_id。
- prompt 模板 hash/version 若图序文案变化则递增（与现有 prompt 版本纪律一致）。
- preflight：v7 的 model_input role 序列允许
  `[whitebox, semantic, (style_ref?), depth, normal, silhouette, appearance_ref...]`。
- `ali_multimodal._control_map_role_label` 补齐，避免消息里出现裸 role 英文。

### 步骤 5：冻结链 K=2 + 契约 Literal

- [x] v7 冻 K=2；v6 回归 K=3 且不含几何图

- `builder_v2`：`online = uses_ai_control_renderer(...)`；主推条数用
  `appearance_ref_top_k(version)`。
- 单测：冻 v7 时 `appearance_delivery_plan` 主推 ≤2，且 prompt 图号含 depth。
- 单测：冻 v6 时仍为 K=3、不含 depth map_id（回归 M4-5）。
- `test_scene_spec_v2.py` / `test_scene_spec_freezing.py` 的 Literal / freeze 用例同步 v7。

### 步骤 6：A2 bbox 写入主推 appearance（不改 generate）

- [x] 主推 parameters/prompt 带屏幕 bbox；主渲染请求无 bbox_list

- 在已调用 `render_instance_map` 的路径读取对应 slot 的 `bbox`（若此次 bundle 未画
  instance 图，允许为 appearance 主推单独取 instance 统计，但相机/尺寸必须与控制图同源）。
- 写入 parameters：`bbox_x1`/`bbox_y1`/`bbox_x2`/`bbox_y2`（整数像素，含端点，夹紧到画幅）。
- prompt 主推 caption 追加区域；无 bbox 时不加区域句，不得写 `0,0` 占位。
- 断言：生产 `AliMultimodal` 主渲染请求 **没有** `parameters.bbox_list`（repair 路径除外）。

### 步骤 7：验证命令

- [x] 下列 pytest + ruff 通过；若契约变化则 OpenAPI 导出/生成/漂移检查通过

在 `apps/api`：

```sh
uv run pytest -q --tb=short \
  tests/integrations/test_ai_render_capabilities.py \
  tests/domains/rendering/test_glb_rasterizer.py \
  tests/domains/rendering/test_control_bundle.py \
  tests/domains/rendering/test_appearance_ref.py \
  tests/domains/rendering/test_preflight.py \
  tests/domains/test_render_prompt.py \
  tests/domains/scenes/test_scene_spec_freezing.py \
  tests/domains/scenes/test_scene_spec_v2.py \
  tests/domains/rendering/test_pipeline_frozen_input.py \
  tests/domains/rendering/test_service_freeze_config.py \
  tests/workers/test_render_pipeline.py

uv run ruff check .
```

若 FrozenInputContract 进入 OpenAPI：

```sh
uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm run check:openapi-drift
```

默认冻版本断言：`control_renderer_v7_enabled` 默认 false 时
`freeze_control_renderer_version() == control-renderer-v6`（在 v6 开关仍为 true 的前提下）。

### 步骤 8：微信实测后开闸（本任务收口，需用户确认）

- [x] 用户实测通过后才把 v7 默认打开，并更新本计划与主计划状态

- 本地打开 `AI_INTERIOR_CONTROL_RENDERER_V7_ENABLED=true` 并**重启 API/worker**，新建任务。
- 核对该任务 `input_contract.control_renderer_version == control-renderer-v7`，
  `control_maps_sent` 含 depth/normal/silhouette 的 content_hash。
- 用户在微信开发者工具看效果：几何约束是否被模型消费、外观是否仍可辨认。
- **通过后**：将 `control_renderer_v7_enabled` 默认改为 `True`（与 M4-5 开 v6 闸同口径），
  更新本计划状态为已完成、主计划 M4-7 为已完成。
- **不通过**：保持默认 false，v6 继续作为在线配方；在本计划「实施记录」写明失败现象，
  不得把几何图偷偷改成 quality_only 却声称 B2 完成。

### 实施记录（2026-08-19）

- 任务 `0f6bf626-bb4a-4f4c-88ba-f15cbbffe650`（主卧，SUCCEEDED）：
  `input_contract.control_renderer_version == control-renderer-v7`；
  `control_maps_sent` 含 depth / normal / silhouette（均为 `model_input`，64 位 content_hash）。
- 用户确认微信效果图可接受，已将默认闸改为 True。

---

## 4. 可能影响的上下游

- **上游**：M4-2 栅格化器、M4-3/M4-5 renderer 版本闸、M4-4 appearance 槽位与 prompt 图序。
- **下游**：质量闸 Q0（model_input 数量/role）、A2 repair（bbox_list 语义保持独立）、
  小程序（无需改请求体；若 OpenAPI Literal 变化则 api-client 版本）。
- **运维**：新环境变量；未重启 worker 则开关不生效（与 v6 闸相同）。
- **性能**：v7 每个 job 增加一次全场景 aux 栅格（与 semantic 同量级三角）；若超时，只允许
  降低输出控制图分辨率或三角预算，不允许改成只画包围盒冒充 depth。

---

## 5. 文档更新点

- 本文件步骤状态：开始前全部 `- [ ]`；每完成一步勾选；未验证不得勾选。
- 主计划 §7 M4-7：`任务级plans:` 链接本文件；开始时 `状态: 进行中`；收口后 `已完成`。
- 不把 9:16 画幅或 fidelity CSV 写入本任务完成条件。
