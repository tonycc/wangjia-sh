# RENDER-001 家具权威语义与变换重设计

- 日期：2026-07-20
- 状态：设计已确认；阶段 A 机械与双盲验证完成；Blender 通过并形成 RENDER-001 `GO`
- 范围：RENDER-001 四夹具、资产规范化、家具布局语义、编译清单和渲染器职责边界
- 不包含：正式 API、数据库和生产渲染主链改造；这些影响面需在本设计通过 spike 验证后另立任务
- 取代口径：停止沿用“中心点 + 尺寸 + `orientation_deg` + `default_orientation_deg` + 渲染时 AABB 修正”的家具放置方式

## 1. 结论

本轮不再分别修补“衣柜没显示”“床和床头柜位置不对”“沙发朝向不对”。三者属于同一个系统性问题：**家具的设计意图、资产原生坐标和最终世界变换没有唯一权威，渲染器被迫在运行时猜测并修改场景。**

新设计采用以下单向数据流：

```text
空间结构 + 家具组合意图
  → 先解析具备规范坐标的确定资产版本
  → 关系约束布局求解
  → 冻结实例世界矩阵与验收事实
  → compiler 只编译
  → renderer 只校验、加载、应用矩阵和渲染
```

核心原则只有一句：**所有“在哪里、面向哪里、和谁保持什么关系”的决定必须在渲染前完成；渲染器不得二次布局。**

## 2. 当前结果为什么必然不稳定

### 2.1 衣柜缺失

当前真实 LOD 在 Blender 中还会经历单位推断、Y-up 修正、尺寸拟合、落地、中心对齐、障碍裁切和缩小。如果最终仍与障碍相交，LOD 可以被 `penetration_reject`、`fit_reject` 或 `no_overlap` 静默放弃。结构 ID 闸可能仍由代理盒通过，但 PBR 中没有真实衣柜。

这说明“家具实例存在”与“真实资产成功进入最终画面”没有被同一个硬门槛约束。

### 2.2 床与床头柜关系错误

当前夹具把床和床头柜写成互不相关的绝对中心点。契约中没有“床头柜位于床的左/右侧”“与床头沿墙基线对齐”“二者朝向一致”等关系，所以任何尺寸、朝向或中心定义变化都会把床组拆散。

### 2.3 沙发朝向错误

布局的 `orientation_deg` 表示设计朝向，资产的 `default_orientation_deg` 表示原生模型校正；当前渲染器把二者相加后直接作为世界旋转。两个字段既没有共同的前向轴定义，也没有明确枢轴，导致“资产校正”和“设计面向”混为一谈。沙发夹具的 90° 设计朝向再叠加 90° 原生偏移，最终成为错误的 180°。

## 3. 不可妥协的系统不变量

1. 每个必需家具实例要么使用指定版本的真实 LOD 成功进入场景，要么整个 preflight 失败；不得静默隐藏、换代理或换资产。
2. 同一家具在 preview、PBR、depth、normal、semantic 和 instance pass 中使用同一几何、同一资产版本、同一世界矩阵。
3. 世界坐标固定为 X=东、Y=上、Z=北、米制；任何 LOD 到达 renderer 时都已具备明确单位和坐标规范。
4. 家具正面由向量定义，不再依赖含义模糊的角度相加。角度只作为派生展示值，不是权威输入。
5. 床与床头柜、沙发与茶几等组合通过关系约束生成，不再分别硬编码绝对位置。
6. renderer 不得根据 AABB 猜单位、猜朝上轴、猜正面、重新缩放、重新居中、避障移动或缩小家具。
7. 自动结构闸先证明家具存在、变换正确、关系正确和可见，再允许进入人工盲评。盲评不承担发现缺家具或方向错误的职责。

## 4. 资产规范：每个 LOD 必须先进入统一家具坐标系

### 4.1 Canonical Furniture Frame

规范家具局部坐标定义为：

- `+Y`：向上；
- `+Z`：家具正面；
- `+X`：从家具正面观察时的右侧；
- 原点：家具占地轮廓中心在地面的投影；
- 尺寸：`width` 沿 X、`height` 沿 Y、`depth` 沿 Z；
- 真实可渲染几何最低点位于 `Y=0`，允许脚垫等审核过的微小容差。

资产晋升为 `ready` 前必须离线产生并审核以下事实：

```json
{
  "canonical_frame_version": 1,
  "source_to_canonical_matrix": [16 个有限数值],
  "canonical_bounds_m": {
    "min": [-1.1, 0.0, -0.45],
    "max": [1.1, 0.85, 0.45]
  },
  "anchors_m": {
    "origin_floor": [0.0, 0.0, 0.0],
    "front_center_floor": [0.0, 0.0, 0.45],
    "back_center_floor": [0.0, 0.0, -0.45],
    "back_left_floor": [-1.1, 0.0, -0.45],
    "back_right_floor": [1.1, 0.0, -0.45]
  },
  "review_status": "passed"
}
```

优先方案是晋升脚本直接输出已经规范化的 preview/render GLB，使运行时 `source_to_canonical_matrix` 为单位矩阵。原始文件可以保留作追溯，但不得直接进入渲染器。

`default_orientation_deg` 不再参与新链路。它只保留为旧资产迁移输入，完成规范化后必须被显式的矩阵和锚点取代。

### 4.2 尺寸和缩放

- 布局使用已解析资产的 `canonical_bounds_m`，而不是按家具类别猜尺寸。
- 默认实例缩放固定为 1。
- 如业务确实允许缩放，只能使用布局阶段明确写入、带来源和允许区间的 `uniform_scale`；不得按 XYZ 分轴拉伸。
- 资产的物理尺寸不适合当前空间时，布局求解失败或改选另一个已审核尺寸版本；renderer 不负责“塞进去”。

## 5. 家具放置契约：冻结矩阵，不冻结猜测参数

每个实例在渲染包中至少冻结：

```json
{
  "instance_id": "room-bedroom:wardrobe:0",
  "required": true,
  "asset_id": "...",
  "asset_content_version": "...",
  "render_lod_hash": "...",
  "canonical_frame_version": 1,
  "world_matrix": [16 个有限数值],
  "forward_world": [0.0, 0.0, 1.0],
  "relation_ids": ["back_to:wall-1", "front_clearance:600"],
  "expected_visible_camera_ids": ["camera-main"]
}
```

`world_matrix` 是唯一渲染变换权威，使用固定的列主序 4×4、右手坐标和米制。其来源为：

```text
M_world = M_anchor_world × R(canonical +Z → forward_world) × S_uniform
```

资产文件已经处于 canonical frame，因此 renderer 不再追加任何 `default_orientation`、中心修正或单位缩放。

SceneSpec/布局层可以保留便于编辑的锚点、前向向量和关系图，但 compiler 输出时必须把它们解析为完整 `world_matrix`，并把矩阵及其来源一并冻结到 manifest。preview GLB 节点和 render package 必须引用同一矩阵。

## 6. 关系约束模型

### 6.1 约束优先级

硬约束失败即拒绝场景：

- 实例资产已解析且 canonical 审核通过；
- 占地轮廓完整位于房间多边形内；
- 不穿墙、不与其他家具实体相交、不侵入门通道；
- 必需家具不得缺失；
- `back_to`、`beside`、`faces`、`aligned_with` 等关系满足规定容差；
- 家具前方功能净空满足对应规则；
- 基准夹具要求的家具在指定机位达到最低可见像素。

软约束只用于多个合法解之间排序，例如构图平衡、自然采光、动线长度和视觉中心；软约束不得推翻硬约束。

### 6.2 卧室组合

床是卧室组合的父实例：

- `headboard_back_center` 锚定到一面无门、优先无窗的候选墙；
- 床的 `forward_world` 必须与该墙的房间内法向一致；
- 床尾保留主要通行净空，两侧按普通/紧凑房规则保留最小净空；
- 若没有合法墙，夹具/布局失败，不把床移到任意中心点。

床头柜是床的子实例：

- 使用 `beside(parent=bed, side=left|right)`，不独立提供绝对中心点；
- 与床同向；
- 后沿与床头后沿对齐，容差不超过 20 mm；
- 与床侧边保持 50–150 mm 间距；
- 当空间只能容纳一只时，由规则明确选择可通行的一侧，而不是碰撞后缩小或漂移。

衣柜是必需的独立靠墙实例：

- 使用 `back_to(wall)`，正面必须朝房间内；
- 柜体和踢脚均位于房间内，不遮挡门窗；
- 柜门前保留至少 600 mm 使用净空；
- 在卧室基准机位中必须可见；若主机位无法同时表达床组和衣柜，应调整机位或增加家具验收机位，不能把衣柜隐藏后继续评分。

### 6.3 客厅组合

沙发是客厅组合的父实例：

- 优先 `back_to(wall)`，但是否靠墙由房型规则决定；
- `faces(target)` 指向电视墙或明确的客厅视觉焦点；没有电视柜的夹具，以茶几中心/会客区中心作为焦点；
- `dot(forward_world, normalize(target - sofa_origin)) ≥ 0.98`；
- 沙发正面不得朝向其背靠墙。

茶几是沙发的子实例：

- 位于沙发前向轴正前方；
- 横向中心偏差不超过 150 mm；
- 沙发前沿到茶几后沿保持 350–600 mm；
- 茶几长轴默认与沙发长轴平行。

这样沙发朝向由“面对谁”推导，不再由一个脱离语境的 90° 常量决定。

## 7. 四夹具重建方式

现有四夹具保留房间轮廓、门窗、材质和机位覆盖目标，但家具数据全部作废并重建：

| 夹具 | 新家具意图 | 必须机械验证 |
|---|---|---|
| `living-rect-openings` | 沙发背靠合法墙，面对会客焦点；茶几由沙发关系派生 | 沙发前向点积、茶几轴线/距离、两件真实 LOD 可见 |
| `living-l-shape` | 在主翼建立会客组，不跨入凹口或门通道 | 组合位于同一功能区、沙发朝向、凹多边形 containment |
| `bedroom-rect-pbr` | 床头靠无门候选墙；床头柜贴床一侧；衣柜靠另一合法墙 | 床头墙关系、床柜对齐、衣柜存在/朝内/使用净空/可见 |
| `bedroom-compact-multi-opening` | 先保留两门一窗通道，再求解紧凑床组和窄衣柜 | 门通道零侵入、单床头柜侧选择稳定、衣柜真实 LOD 可见 |

夹具的 golden 不再只是独立坐标列表，而是“关系图 + 解析资产版本 + 冻结世界矩阵 + 预期可见集合”。同一输入必须产生逐字节相同的矩阵和关系校验报告。

## 8. compiler 与 renderer 的职责边界

### 8.1 上游/布局求解器负责

- 在布局前解析确定的资产版本；
- 使用真实 canonical 尺寸求解家具关系；
- 生成并验证世界矩阵；
- 冻结必需性、关系、净空和预期可见事实；
- 无合法解时返回结构化失败，不生成“尽量看起来像”的场景。

### 8.2 compiler 负责

- 验证资产版本、LOD hash、canonical frame 和关系求解结果齐全；
- 将同一个 `world_matrix` 写入 preview GLB 节点和 manifest；
- 不根据类别重新选尺寸，不叠加资产默认朝向；
- 对 required 资产 unresolved 直接产生 error，而不是 warning。

### 8.3 renderer 只负责

1. 校验包、版本和 hash；
2. 加载已经 canonical 的 LOD；
3. 原样应用冻结 `world_matrix`；
4. 使用同一对象渲染 PBR 与全部 G-buffer；
5. 任一 required LOD 加载失败或矩阵非法时整帧失败。

以下逻辑应从新链路删除：单位阈值猜测、24 基旋转搜索、`default_orientation + layout_yaw`、AABB fit、落地猜测、中心对齐、障碍裁切、运行时 shrink、失败后保留代理。

## 9. 验收闸

### 9.1 资产与矩阵闸

- 所有 required 实例的真实 LOD hash 与绑定一致；
- 运行时对象矩阵与 manifest 矩阵逐元素一致（允许浮点序列化容差）；
- 矩阵无非预期非均匀缩放、镜像或剪切；
- canonical `+Z` 变换后的向量与 `forward_world` 点积 ≥ 0.999；
- 地面锚点高度误差 ≤ 5 mm。

### 9.2 关系闸

- 床头与墙距离、床前向、床头柜后沿对齐和床侧间距全部通过；
- 衣柜背墙、正面朝内、柜门净空和门窗避让全部通过；
- 沙发面对目标的点积、茶几横向偏差和前后距离全部通过；
- 不允许用 AABB 仅覆盖旋转家具，关系/碰撞验证使用 canonical footprint 的世界多边形。

### 9.3 可见性与人工评审闸

- 每个 `expected_visible_camera_id` 下，required 实例在 instance buffer 中必须达到按夹具冻结的最小像素数；
- PBR 使用的几何身份必须与 instance pass 一致，代理不能替真实 LOD 通过；
- 任一家具缺失、错误朝向、关系错误或明显穿插时，自动闸先失败，不导出盲评包；
- 自动闸全绿后，人工只评价结构观感、材质、灯光、曝光和整体可交付性。

## 10. 分阶段实施边界

### 阶段 A：RENDER-001 内验证本设计

不修改正式 API/数据库/worker。只在 spike 私有资产晋升与 fixture package 中：

1. 为本轮床、床头柜、衣柜、沙发和茶几生成 canonical LOD 与审核元数据；
2. 把四夹具改成关系图，并在 package 构建阶段冻结世界矩阵；
3. 将 Blender/Three adapter 收敛为“加载 + 应用矩阵”；
4. 新增资产、矩阵、关系和可见性硬闸；
5. 重新执行四夹具 smoke/formal，再生成新的盲评包。

### 阶段 B：验证通过后再规划生产迁移

生产化将影响 SceneSpec、DesignAsset 元数据、SceneCompiler manifest、布局顺序、数据库 migration、OpenAPI/generated client、管理端和小程序 preview。该范围不是 RENDER-001 spike 的顺手修改；只有阶段 A 证明模型成立并经确认后，才能创建独立任务级实施计划。

## 11. 本次设计确认点

确认本设计即表示接受以下取舍：

- 旧四夹具家具坐标和现有盲评包全部作废；
- 不再兼容 `default_orientation_deg + orientation_deg` 的新链路解释；
- required 家具失败时宁可整帧失败，也不静默隐藏或回退代理；
- 资产先规范化、再布局，渲染器不再承担资产清洗和布局修复；
- RENDER-001 先在 spike 私有边界验证，验证通过后再决定生产契约迁移。

## 12. 阶段 A 实施结果

2026-07-20 已在 RENDER-001 spike 私有边界完成阶段 A：五类家具资产具备审核后的 source → canonical 校准，四夹具改为关系求解并冻结 source → world 矩阵，Blender/Three.js 新执行路径只消费冻结矩阵，evaluator 新增真实 LOD、矩阵、朝向、靠墙、前后、并排和最小可见像素硬闸。

双候选 smoke 共 8/8 通过；fresh 20 次完整重复性基准 168/168 计划运行成功、160/160 formal 通过，8 个候选×夹具组合全部 `repeatability_ok=true`。卧室衣柜、床、床头柜与客厅沙发、茶几均以真实 LOD 出现在 instance buffer 中并通过关系闸。完整输入 hash、可见像素、资源数据、验证命令和新盲评入口见 [家具权威阶段 A 机械复验与盲评入口](render-001-furniture-authority-blind-scoring.md)。

阶段 A 的机械结论本身不等于 PBR 人工门槛通过；后续两名评分员已完成双盲，Blender 总分 4.40、最低维度 3.25，人工门槛通过。最终选型见[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)与[渲染器选型决策报告](render-001-renderer-decision.md)：RENDER-001 `GO`，RENDER-002 解除阻塞。
