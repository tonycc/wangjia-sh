# 任务级实施计划：OPT1-3 门窗归属与 prompt 计数按目标房间过滤

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——全量 728 tests passed + ruff 干净；步骤 1~4 曾在 Bash 故障期间先行实现（涉及文件与当时未提交的 OPT1-1/1-2 不重叠），步骤 5 在 OPT1-2 入库后执行
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：优化方案 §2 问题 #3（prompt 门窗计数用全户型总数；与"只判可见开口"的评测口径矛盾）

## 现状事实（已核对代码）

- `prompt._geometry_sentence` 用 `Counter(opening.kind for opening in model.openings)` 统计**全户型**门窗（prompt.py:84-88）。
- `furniture_plan._room_has_opening` 是房间 bbox + 200mm margin 的端点包含判定（furniture_plan.py:61-76）——L 形凹口与相邻房间会误归属。
- `control_maps.LayoutConstraintBuilder._opening_constraint` 同样统计全户型开口（control_maps.py:534-544），且 `_target_room` 与 `select_target_room` 是重复的房间选择实现。
- 数据无"开口→房间"直连：`OpeningGeometry.host_ids` 关联的是**墙** id（墙也不带房间 id）。因此归属主判定只能是"开口线段贴合房间多边形边界（容差）"；开口在共墙上时天然双属（卧室门同时是走廊门，语义正确）。

## 设计定案

- 新增共享几何模块 `domains/rendering/room_openings.py`：
  - `openings_for_room(room, openings, *, tolerance_mm=300.0) -> list[OpeningGeometry]`；
  - 判定 = bbox 预筛（候选加速，外扩 tolerance）→ 精判：开口线段的首/中/尾三点到房间多边形边界的最大距离 ≤ tolerance（点到各边线段距离取最小）；
  - tolerance 缺省 300mm（常见墙厚 240 + 余量），常量集中定义；
  - host_ids 不做墙链路间接归属：贴边判定已天然覆盖"开口在房间的墙上"语义，链路实现只增复杂度（此决策记录在案，将来出现贴边歧义再引入仲裁）。
- `_geometry_sentence` 增加可选参数 `visible_opening_ids: set[str] | None = None`：None 时按"目标房间归属集"计数；OPT1-10 落地可见性计算后传入交集过滤，**本任务预留接口、不实现可见性**（四轮修订的接口边界，避免与 OPT1-10 双向依赖）。

## 涉及文件

- `app/domains/rendering/room_openings.py`（新增）
- `app/domains/rendering/prompt.py` — `_geometry_sentence` 只数目标房间（`select_target_room` + helper），预留 `visible_opening_ids`
- `app/domains/rendering/furniture_plan.py` — `_room_has_opening` 改走 helper，删本地 bbox 判定
- `app/domains/rendering/control_maps.py` — `LayoutConstraintBuilder._opening_constraint` 只数目标房间；`_target_room` 若可低成本统一到 `select_target_room` 则统一（需 room_id 透传时评估调用点，改动大则记 TODO 只换计数）
- `app/domains/rendering/perspective.py` — 核对 `build_room_edges` 的门窗筛选逻辑，统一走 helper（控制图与 prompt 同源，图文一致）
- 测试：`tests/domains/test_render_prompt.py`、`tests/domains/test_furniture_plan.py`、新增 `tests/domains/test_room_openings.py`、`tests/domains/test_perspective.py`（如 perspective 改动）

## 开发步骤

- [x] 1. 新建 `room_openings.py`：bbox 预筛 + 线段首/中/尾贴边精判；`tests/domains/test_room_openings.py` 覆盖——边界归属、半墙厚偏移（120mm）归属、L 形凹口假阳性拒绝、共墙门双属、容差边界（250 vs 400）、kind 过滤与退化输入。（已实现，验证待跑）
- [x] 2. `furniture_plan._room_has_opening` 删除，改用共享 `room_has_opening`；删 `_OPENING_BBOX_MARGIN_MM`；新增凹口邻室窗不误导书桌锚窗的用例。（已实现，验证待跑）
- [x] 3. `prompt._geometry_sentence`：目标房间归属集计数 + `visible_opening_ids` 可选过滤（`build()` 同步透传）；房间缺失不写空间信息句；计 0 的种类不写（不出现"0处门"）。新增两用例：邻室门窗不计入（含1处门、2处窗）、可见集过滤（含1处窗且无"处门"）。（已实现，验证待跑）
- [x] 4. `LayoutConstraintBuilder.build` 开口约束改目标房间归属集（`_opening_constraint` 签名不变，入参改 scoped）；`_target_room` 统一评估结论 = 暂不动（该 builder 当前在 pipeline **未被接线**，`AiRenderRequest.layout_constraints` 恒空——见"实现记录"）。（已实现，验证待跑）
- [x] 5. 核对 `perspective.build_room_edges` 门窗筛选：核实其**本就是**贴边判定（双端点距边界 ≤300mm）而非 bbox——控制图口径一直正确，prompt 才是掉队者；工作变为消重：删 `_dist_point_to_segment`/`_point_near_polygon`，统一走 `openings_for_room`（语义收紧一处：helper 额外校验中点，跨凹角的退化矩形不再绘制，属正确行为）。
- [x] 6. 全量验证（728 passed + ruff 干净）+ 更新阶段一计划任务状态。

## 实现记录（2026-07-06）

- **循环导入**：`room_openings` 依赖 `control_maps` 的几何数据类，而 `LayoutConstraintBuilder` 又需要 helper——在 `build()` 内局部导入解环，已注释说明；根治方案是把几何数据类抽独立模块，留待 OPT1-10 面片化改造时顺路处理。
- **LayoutConstraintBuilder 未接线**：pipeline 只用 SpatialModelBuilder/select_target_room/furniture_plan/prompt，`layout_constraints` 恒为空列表——本次仍修正其计数口径（测试在用，且阶段二可能接线），事实记录在案。
- **夹具几何推演**：`kujiale_structure_infos_sample.json` 三个开口均在宿主墙中心线上、距房间轮廓恰 120mm ≤ 300mm 容差，`test_layout_constraint_builder_summarizes_structure_infos_sample` 的 `1 door(s), 1 window(s), 1 opening(s)` 断言在新口径下保持成立；`test_render_prompt`/`test_furniture_plan` 现有用例的开口全部落在房间边界上，行为不变。

## 验证方式

```sh
cd apps/api && uv run pytest tests/domains/test_room_openings.py tests/domains/test_render_prompt.py tests/domains/test_furniture_plan.py tests/domains/test_perspective.py -v
cd apps/api && uv run pytest -q
cd apps/api && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 6（评测体系）：prompt 计数口径与评测"控制图内可见开口"对齐——本任务落"目标房间归属"，可见性过滤接口已预留、由 OPT1-10 注入，不产生第二套口径。✓
- 维度 7（阶段依赖）：与 OPT1-10 的耦合以 `visible_opening_ids` 参数为边界，本任务不实现可见性计算，无顺序倒挂。✓
- 维度 9（一致性）：设计与主方案 §2 #3 修复方向、阶段一 OPT1-3 条目文本一致；"host_ids 不做间接归属"的偏离已在本计划记录理由。✓
- 维度 1/2/3/4/5/8：本任务不涉计费、schema、并发、外部调用、API 契约、留存。N/A
