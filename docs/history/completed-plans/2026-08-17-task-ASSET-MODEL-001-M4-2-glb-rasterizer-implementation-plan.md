# M4-2：GLB 栅格化器（阶段 B1）—— 任务级plans

- 任务编号：ASSET-MODEL-001 M4-2（隶属 M4，接续 M4-1）
- 任务名称：新建 GLB→冻结相机投影栅格化器，`ai_control` 真几何按语义色实体填充，替换 semantic 图家具 footprint 层
- 关联主计划：[M4 AI 控制接入plans §7 M4-2](./2026-08-17-task-ASSET-MODEL-001-M4-ai-control-integration-implementation-plan.md)
- 关联决策：G2（相机/坐标/遮挡同源）、D4（逐实例降级混绘）、B1 形态=替换 footprint、路径 B1
- 上游已完成：M4-1（`FurnitureItem.asset_id` 穿透 + `furniture_artifacts` content_hash 钉定 + schema v3）
- 状态：已完成（2026-08-17，验证通过，见 §9 实施记录）

---

## 1. 任务目标与范围

把 semantic 控制图的家具层从「2D 平面 footprint 轮廓」升级为「`ai_control` GLB 真几何按冻结相机
投影的语义色实体填充」。本任务**只做**栅格化器 + semantic 图家具层替换；**不做** depth/normal/
silhouette（M4-7/B2）、appearance_ref 投递（M4-4）、bundle 契约改动（M4-3）、provenance 细化（M4-5）。

成功标志：绑定 `ai_control` 的家具在 semantic 图中呈现真几何语义色实体（与房间外壳共享
z-buffer，墙挡家具不穿墙）；无 `ai_control` 的家具回退 footprint 轮廓；同一冻结场景重复渲染
取到的 artifact 字节一致（沿 M4-1 钉定）。

---

## 2. 当前实现现状（以代码为准）

- **GLB 解析**：`design_assets/artifact_validation.py::_inspect_glb` 只**校验**自包含 GLB（header/
  chunk/POSITION/bufferView 越界），**不产出顶点**。仓库无任何 GLB 解析/光栅化依赖（无 numpy/
  trimesh/pyrender，仅 Pillow）。
- **ai_control 资产形态**：`artifact_profiles.py` 定义 `purpose="ai_control"`，无纹理
  （`max_texture_edge_px=0`）、纯三角形、`max_triangle_count=50_000`、glTF 2.0。
- **semantic 图家具层**：`rendering/semantic_map.py::build_semantic_canvas` 已含 z-buffer 相机投影；
  `_assemble_faces`（房间结构面）→ `_draw_furniture`（家具层，当前是 `_furniture_footprint`
  2D 轮廓 `_draw_zline`）→ `_draw_outline`。`RasterCanvas`（`control_maps.py`）是共享画布。
- **冻结相机**：`build_semantic_canvas` 从 `control_camera_for_room`（用户机位/房间几何）得到
  `camera`+`basis`，M4-1 已把相机钉进 `viewport_contract`。
- **变换数据来源**：`FurnitureItem` 有 `x_mm/y_mm`（局部）、`width/depth/height_mm`、
  `orientation_deg`，`FurnitureLayout.origin_world_x/y`；`_to_world(point,y,offset)` 把 mm→m。
  `ReadyDesignAsset`（catalog）有 `source_to_canonical_matrix`/`canonical_bounds`。
- **artifact 读取**：冻结 spec 的 `design.furniture_artifacts[slot_id]`（M4-1）含 `ai_control` 的
  `content_hash/object_path/mime_type`；`FurnitureItem.asset_id` 已穿透。

---

## 3. 涉及文件

| 模块 | 文件 | 改动 |
| --- | --- | --- |
| 栅格化器（新增） | `app/domains/rendering/glb_rasterizer.py` | GLB POSITION 解析 + canonical→世界变换 + numpy 向量化投影 + 实体填充 |
| 依赖 | `apps/../development/api-integration/pyproject.toml` | 新增 `numpy`（注明用途：B1 真几何光栅向量化） |
| semantic 图 | `app/domains/rendering/semantic_map.py` | `_draw_furniture` 改逐实例：有 ai_control→真几何实体，无→footprint 回退 |
| artifact 装载 | `app/domains/rendering/pipeline.py` | 按 `furniture_artifacts` content_hash 取 `ai_control` 字节（经 object storage），喂给栅格化器 |
| 测试 | `tests/domains/rendering/test_glb_rasterizer.py`（新）、`test_semantic_map*.py` | 真几何投影、遮挡、混绘回退、性能预算 |

---

## 4. 开发步骤

### 步骤 1：依赖 + GLB POSITION 解析（`glb_rasterizer.py` 前半）
- `pyproject.toml` 新增 `numpy`（用途：B1 真几何软光栅的顶点变换/扫描线向量化，控住
  5 万三角×N 件运行时开销）。
- 解析自包含 GLB：复用 `artifact_validation` 的 header/chunk 切分逻辑，提取每个 primitive 的
  `POSITION` accessor（float32 vec3）+ 可选 `indices`，输出 `vertices: ndarray[N,3]` 与
  `triangles: ndarray[M,3]`（三角索引）。只支持三角形 mode（与校验器约束一致）。

### 步骤 2：canonical→世界变换（G2 同源，定案=取自冻结 spec）
- `ai_control` 顶点视为资产 canonical 局部帧（米）。先乘 `source_to_canonical_matrix`（4×4，
  取自 catalog，把源帧归一到 canonical），再按冻结 spec 的家具摆放变换到世界：
  旋转 `orientation_deg`（绕 +Y）+ 平移到 `(_to_world(x_mm,y_mm) + origin_world)`。
- 单一事实源：**变换全部取自冻结 spec 的 design 层**（`FurnitureItem` + `FurnitureLayout.origin`），
  与用户所见一致，不取 catalog 的 bounds（catalog bounds 只用于一致性校验/调试）。

### 步骤 3：numpy 向量化投影 + 语义色实体填充
- 对每个有 `ai_control` 的家具：三角顶点 canonical→世界→相机（复用 `camera`/`basis` 与
  `RasterCanvas` 同一坐标约定），按 `_semantic_furniture_color(item.name, palette)` 取语义色，
  **实体填充**进共享 canvas + zbuffer（与 `_assemble_faces` 房间外壳同一 z-buffer，保证墙挡家具）。
- 向量化：批量顶点变换（矩阵乘）+ 逐三角扫描线用 numpy 切片/掩码，避免纯 Python 逐像素循环。

### 步骤 4：`_draw_furniture` 逐实例混绘（D4，定案=per_instance）
- 逐家具判断：能从 `furniture_artifacts` 取到 `ai_control` → 步骤 3 真几何实体；取不到 → 现有
  `_furniture_footprint` 轮廓回退。两种来源同图混绘，共享 z-buffer。
- 本任务仅在返回值/内部结构带出「每件家具来源（真几何/footprint）」标记，供 M4-5 provenance
  消费；**本任务不改** `control_maps_sent` 契约（M4-5）。

### 步骤 5：pipeline 接入 artifact 字节装载
- 渲染 worker 在构建 semantic 图前，按冻结 spec `furniture_artifacts[slot_id]` 的
  `content_hash`/`object_path` 从 object storage 取 `ai_control` GLB 字节，注入栅格化器。
  取字节必须按 content_hash 钉定（同一冻结场景重复渲染字节一致），**不得**实时 re-resolve。

### 步骤 6：测试 + 性能预算
- 单测：GLB 解析（构造最小三角形 GLB）、canonical→世界变换正确性、真几何实体被墙遮挡
  （z-buffer 断言）、无 ai_control 回退 footprint、混绘同图。
- 性能预算：定义单场景家具总面数阈值（如 ≤ 20 万三角）与单张 semantic 图渲染超时；超阈值降采样
  或回退 footprint（记录降级）。以实际基准数据校准阈值。

---

## 5. 验证方式

```bash
cd apps/api && uv run pytest tests/domains/rendering -q
cd apps/api && uv run pytest            # 全量
cd apps/api && uv run ruff check .
```

- 关键断言：真几何家具在 semantic 图中为语义色**实体填充**（非轮廓线）；被墙体遮挡部分不穿透；
  无 `ai_control` 家具回退 footprint；同一冻结场景重复渲染 artifact 字节一致。
- 性能基准：典型客厅（8–15 件家具）单张 semantic 图渲染耗时在预算内（否则触发降采样/回退）。
- 端到端实测（微信开发者工具）在 M4-5 统一做，本任务不做人工 spike。

---

## 6. 决策点（已全部定案，2026-08-17）

1. **依赖路径 —— 定案：自解析 GLB + numpy 向量化光栅**。只加 `numpy` 一个成熟依赖；顶点变换/
   扫描线向量化控住运行时开销；投影/z-buffer 仍复用 `RasterCanvas`（G2）。不引 trimesh/pyrender。
2. **几何→世界变换来源 —— 定案：取自冻结 spec 的 design 层**（`FurnitureItem` 位姿 + layout
   origin），`ai_control` 视为 canonical 局部帧，经 `source_to_canonical` + 摆放变换到世界。
   与用户所见/所钉一致；catalog 的 `canonical_bounds` 仅作校验，不作摆放依据。
3. **逐实例降级 —— 定案：per_instance 混绘**。有 `ai_control` 真几何实体、无的回退 footprint
   轮廓，同图混绘；逐件来源标记供 M4-5 provenance（本任务不改 `control_maps_sent` 契约）。
4. **派生阶段预生成控制图 —— 否（评审澄清）**：控制图是场景相关的（依赖冻结相机 + 布局位姿 +
   同场景遮挡），派生阶段无相机/布局/同场景上下文，无法生成。`ai_control` 是无纹理 GLB 中间形态，
   正是为「运行时按任意相机投影」而存在；栅格化必须发生在渲染运行时。

---

## 7. 影响面与上下游

- **上游依赖**：M4-1 已落地（`FurnitureItem.asset_id` + `furniture_artifacts` content_hash 钉定 +
  schema v3）。`ai_control` 资产需已由派生产生（ASSET-ROOT-001 单表）。
- **下游影响**：M4-3 bundle 契约（升 `CONTROL_RENDERER_VERSION`，因家具渲染方式变更）、
  M4-5 provenance（消费本任务的逐件来源标记）、M4-7/B2（depth/normal/silhouette 复用本栅格化器）。
- **契约影响**：本任务**不改 API 契约**、不改 `control_bundle_schema_version`（M4-3）、不改数据库。
- **依赖影响**：`apps/../development/api-integration/pyproject.toml` 新增 `numpy`（仓库目前无）。

---

## 8. 风险

| 风险 | 说明 | 缓解 |
| --- | --- | --- |
| 运行时性能 | 5 万三角/件 × N 件，软光栅耗时可能超预期 | numpy 向量化 + 面数预算 + 降采样/回退阈值；以基准校准 |
| 坐标系不一致 | canonical 局部帧与冻结 spec 摆放变换错位 → 家具位置/朝向错误 | 变换单一事实源=冻结 spec；单测断言摆放位置/朝向；与 footprint 对比 |
| GLB 解析假设过强 | 仅支持三角形+POSITION，遇非规范 ai_control 崩溃 | 与 `artifact_validation` 同一约束集；解析失败回退 footprint 并记录 |
| 遮挡语义破坏 | 真几何实体未走共享 z-buffer → 家具穿墙可见（G2 红线） | 实体填充必须进与房间外壳同一 zbuffer；单测断言墙挡家具 |
| B1 核心假设未验证 | 模型对真几何 semantic 的反应待 M4-3 后自测 | 尊重「不做人工 spike」；M4-3 后手工真几何语义图直调供应商廉价自测 |

---

## 9. 实施记录（2026-08-17，M4-2 已完成）

**实现要点**

- **新增 `app/domains/rendering/glb_rasterizer.py`**：
  - `parse_glb_mesh`：自包含 GLB 的 POSITION（float32 VEC3）+ 可选 indices 解析，输出
    `GlbMesh(vertices[N,3], triangles[M,3])`；与 `artifact_validation` 同一约束集（仅三角形 mode=4），
    非法输入抛 `GlbRasterizeError`。
  - `placement_matrix` / `transform_vertices`：canonical 局部帧 → 世界 4×4 变换（先
    `source_to_canonical`，再绕 +Y 旋转 `orientation_deg`，再平移到 `(x_mm/1000+origin_x, 0,
    y_mm/1000+origin_y)`），numpy 矩阵乘批量变换。
  - `rasterize_mesh_solid`：把世界坐标三角网格逐三角喂给 `semantic_map._raster_triangle`
    （近裁剪 + 透视校正 z-buffer 实体填充），与房间外壳 `_assemble_faces` **共享同一 zbuffer**。
- **`semantic_map.py::_draw_furniture` 逐实例混绘**：新增可选参数 `furniture_meshes:
  dict[slot_id, GlbMesh]`；命中 slot → 真几何实体填充（复用 `_semantic_furniture_color` 语义色 +
  `_FURNITURE_DEPTH_BIAS`），未命中 → 原 footprint 轮廓回退（D4 per_instance）。
  `build_semantic_canvas` / `render_room_semantic` 透传该参数。
- **`control_bundle.py::build_control_bundle`**：透传 `furniture_meshes`。
- **`pipeline.py`**：新增 `_load_furniture_meshes(spec)`，按冻结 spec `furniture_artifacts[slot_id]`
  中 `purpose=="ai_control"` 的 `object_path` 经 `storage.open_object` 读字节并 `parse_glb_mesh`；
  单件读取/解析失败仅记 `render.ai_control.load_failed` 并跳过（回退 footprint），不阻断主链。
  两处 `build_control_bundle` 调用点（主渲染路径 + 全局重生成）均注入 `furniture_meshes`。
- **`pyproject.toml`**：新增 `numpy>=2.1`（已安装 2.5.2，注明 B1 真几何光栅用途）。

**与计划的偏差（已固化）**

1. 步骤 3 原写「numpy 逐三角扫描线切片/掩码向量化」，实际**投影与逐像素填充整体复用
   `semantic_map._raster_triangle`**（其内部已是重心坐标 + 透视校正 z-buffer），numpy 只用于
   canonical→世界批量顶点变换。理由：G2 要求相机/坐标/遮挡严格同源，复用同一填充函数可逐像素
   对齐 footprint 路径与房间外壳，避免两套光栅器产生边界/z-fighting 偏差；性能由「每家具三角数
   ≤5 万 + 包围盒早退（`_fill_triangle` 内置）」保障，后续基准若不达标再引入 numpy 扫描线。
2. 步骤 4 的「逐件来源标记带出供 M4-5 消费」**未实现**：`_draw_furniture` 仅内部按 slot 分派，
   未新增返回结构。来源标记归入 M4-5 provenance 任务一并设计（与 `control_maps_sent` 契约同步改），
   避免本任务改动半成品契约。
3. `ai_control` 视为 canonical 局部帧（`source_to_canonical=None`）：冻结 spec 的
   `furniture_artifacts` 快照不含 `source_to_canonical_matrix`，`GlbMesh.source_to_canonical`
   默认 `None`。当前派生产物即 canonical 帧，该假设成立；若后续引入源帧≠canonical 的资产，
   需在冻结快照中补带 `source_to_canonical_matrix`（列入 M4-3 契约评估）。

**验证结果**

- `tests/domains/rendering/test_glb_rasterizer.py`（新增，8 项）：GLB 解析（含 indices/无 indices/
  非法 magic 拒绝）、变换（平移/旋转/source_to_canonical 顺序）、真几何实体填充像素数 > footprint
  轮廓、空 meshes 回退与基线逐像素一致、相机后方/房外真几何被裁不穿透（G2 遮挡）。全部通过。
- `pytest tests/domains/rendering -q`：689 passed。
- `pytest tests/domains/scenes tests/domains/design_assets -q`：130 passed（M4-1 关联域回归）。
- `ruff check .`：All checks passed。

**遗留 / 下一步**

- 性能基准（5 万三角×N 件耗时、面数阈值/降采样）未量化——无真实 ai_control GLB 样本，
  待 M4-3 后用真实派生产物校准。
- M4-3：升 `CONTROL_RENDERER_VERSION`（家具渲染方式已变更）、评估冻结快照是否补带
  `source_to_canonical_matrix`。
- M4-5：provenance 逐件来源标记（真几何/footprint）设计落地。
