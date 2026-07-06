# 任务级实施计划：OPT1-12 相机内部保证点

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——全量 814 tests passed + ruff 干净
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：方案 §2 问题 #10 单机位部分前移（2026-07-05 二轮）；M1b 第一项——评测去混杂要求先修相机、冻结配置，再出正式 L1 基线
- 非目标：双机位择优（阶段二 OPT2-7）、近裁剪面/z-buffer/语义平涂（OPT1-10）、FOV 与构图调参（正式基线评测后再动）

## 现状事实（已核对代码）

- **eye 取 bbox 角落 12% 内缩、target 取 bbox 质心**（perspective.py `camera_for_room`）：L 形房间的凹口若恰在该角位，eye 落在多边形**外**（隔墙后看房——wireframe 全错）；凹多边形的 bbox 质心也可在外（U 形）。两点都需内部保证。
- **调用面极窄**：`camera_for_room` 仅 `render_room_wireframe` 一处调用 + 一个测试（断言 eye 在 bbox 内——多边形内 ⊂ bbox 内，改后自然继续过）。签名可原样保持。
- **共享几何模块现状**（room_openings.py，OPT1-3 建立）：`_distance_to_boundary`/`_point_to_segment_distance` 已有但**私有**；全仓无 float 坐标的多边形内含测试（RasterCanvas._point_in_polygon 是像素空间私有）。perspective 曾有的 `_point_near_polygon` 已在 OPT1-3 去重删除——不走回头路重复实现。
- **上游保证**（OPT1-14 已落地）：进入渲染的目标房间必过语义校验（≥3 非共线点、面积 ≥0.5m²、坐标有限）——内点采样对"真实房间"必有解，回退链是防御而非常态。
- 坐标语义：多边形 mm(Point2D)，相机 meters（现行 /1000 转换）；`project_point` 已有 forward∥up 的基底回退（双保险仍需 eye/target 不重合保护）。

## 设计定案

### A. 共享几何扩展（room_openings.py，偏离记录）

涉及清单只写 perspective.py——通用 2D 几何按 OPT1-3 去重原则放共享模块：

- `_distance_to_boundary` 转公开 `distance_to_boundary(point, polygon) -> float`（模块内 3 处引用同步改名）。
- 新增 `point_in_polygon(point, polygon) -> bool`：射线法，环绕方向（CW/CCW）无关；**边界上的点按"在内"处理**（鲁棒优先——相机取位差半毫米不该翻转结果）。

### B. 内点采样（perspective.py 私有）

- `_deepest_interior_point(polygon)`：bbox 上 **32×32 固定网格**采样 → `point_in_polygon` 过滤 → 取 `distance_to_boundary` 最大者（简化版"不可达极点"）。
- 回退链（阶段计划原文"质心 + 内含校验回退"）：网格无内点（过了 OPT1-14 校验理论不发生）→ 顶点均值若在内取之 → 首顶点（防御性保底，永有返回值）。
- **确定性**：固定网格 + 扫描序破平——同房间恒同相机。这是 M1b"冻结相机配置出正式基线"的可复现性前提，网格分辨率 32 即冻结参数之一（随代码版本，不进 settings）。

### C. camera_for_room 新取位（签名不变）

- **target** = 最深内点（XZ），y 沿用 `eye_height * 0.8`。
- **eye** = 达标内点中**离 target 最远**者：候选 = 网格内点且 `distance_to_boundary ≥ clearance`；`clearance = min(300mm, 最深深度 × 0.8)`——大房间保证 30cm 离墙，小房间自动降档不至空集。远角看向中心，保留现行构图意图（角落→质心），且 L 形自然落在最大翼的远角、不再出界。
- **退化保护**：eye 与 target 的 XZ 距离 < 一格步长时取次远候选；仍无 → eye = target 偏移半格（配合 project_point 的基底回退，双保险防 forward 竖直/零向量）。
- `render_room_wireframe` 零改动。

### D. 范围定级

- FOV 72°、eye_height 1.5、target 高度系数 0.8 全部**维持现值**——本任务只解决"在房间内"，构图参数动了会污染 L1 基线的单变量归因（OPT1-9 之后凭评测数据再调）。
- 双机位择优、贴墙近裁剪的画面正确性留 OPT2-7 / OPT1-10（后者的金标准夹具以本任务为前提）。

## 涉及文件

- `domains/rendering/room_openings.py`（distance_to_boundary 公开 + point_in_polygon）
- `domains/rendering/perspective.py`（内点采样 + camera_for_room 重写）
- 测试：`tests/domains/test_room_openings.py`（几何新函数）、`tests/domains/test_perspective.py`（L 形/凹形/确定性/回归）

## 开发步骤

- [x] 1. room_openings：point_in_polygon（CW/CCW、边界点、凹多边形、退化用例）+ distance_to_boundary 公开；现有归属测试不回归。
- [x] 2. perspective：`_interior_grid_points` + `camera_for_room` 重写；用例——L 形（凹口盖住老 12% 角位，(720,720) 确在墙外）eye 严格在多边形内且 clearance ≥ 300；U 形（bbox 质心在外）target 在内；方形回归（eye 在内、eye≠target > 0.5m、现 bbox 断言测试继续过）；小房间（0.64m²）降档仍在内；同房间两次调用 eye/target 完全一致（确定性）。
- [x] 3. 端到端回归：L 形房间 `render_room_wireframe` 出 PNG 含线条；全量管线测试不回归。
- [x] 4. 全量 814 passed + ruff 干净。
- 实现记录：`_interior_grid_points` 一次采样返回 (点, 到边界距离) 列表 + 网格步长,target/eye 复用同一采样(target=最深、eye=达标内点中离 target 最远);"离 target 最远的达标内点"取代计划的"次远候选"退化处理——多候选时天然 eye≠target,单候选(极小房)才偏移半格,更简洁。clearance 空集回退未触发(0.64m² 房仍有达标内点)。

## 验证方式

```sh
cd apps/api && uv run pytest tests/domains/test_perspective.py tests/domains/test_room_openings.py tests/workers/test_render_pipeline.py -q
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 6（评测与数据）：相机确定性（固定网格 + 破平规则）是正式 L1 基线可复现的前提；构图参数全部冻结不动，本任务后 M1b 的"冻结相机/模型/prompt/尺寸"仅剩流程动作。✓
- 维度 7（阶段依赖）：OPT1-10 金标准夹具（L 形、相机贴墙、跨近裁剪）以"相机必在房间内"为前提——本任务是其执行序前置；双机位（OPT2-7）复用同一内点采样取第二机位。✓
- 维度 9（一致性）：与阶段计划条目逐句对齐（网格采样最深内点 ✓、质心 + 内含校验回退 ✓、eye/target 均在内 + 最小间距 ✓、L 形单测 ✓、双机位除外 ✓）；共享几何放 room_openings 的偏离已记录（OPT1-3 去重原则，不在 perspective 重复实现边界距离）。✓
- 维度 1/2/3/4/5/8：不涉计费、无 schema、无并发语义变化（纯函数）、不涉外部调用与 API 契约、无安全留存面。N/A
