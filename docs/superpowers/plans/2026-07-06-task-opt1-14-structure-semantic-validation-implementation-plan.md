# 任务级实施计划：OPT1-14 结构语义有效性校验

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——全量 802 tests passed + ruff 干净；**M1a 十项全收口**
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：方案 S9（四轮新增）——OPT1-2 只校验原始 JSON rooms 非空，`SpatialModelBuilder` 构建后模型仍可语义为空/退化，管线静默走纯文生图；M1a 最后一项

## 现状事实（已核对代码）

- **builder 静默跳过确认**（control_maps.py `_build_from_structure_infos`）：`if polygon:` 跳过解析不出轮廓的房间——原始 rooms 非空但构建后 `SpatialModel.rooms` 可为空；且 `_curve_loop_points` 可产出 2 点"多边形"（单曲线），退化几何能进模型。
- **NaN/inf 能穿透**：`_optional_float` 只查 `isinstance(value, int|float)`——NaN/inf 是合法 float，"坐标有限"检查是真实缺口（NaN 会毒化 CanvasTransform 的 min/max 与相机计算）。
- **静默纯文生图的两条路径**（pipeline）：`_prepare_spatial_model` 返回 None（无结构快照）→ 全部场景无控制图；`render_room_wireframe` 对找不到的目标房间返回 None（OPT1-2 兜底）→ 该场景无控制图。两者都把 `has_control_image=False` 传给 prompt 后照常调模型。
- **`select_target_room` 顺位**：room_id → room_type → name → **单房间兜底** → None。mock 结构恰单房间，worker 管线测试的场景（living_room/master_bedroom, room_id=None）经单房间兜底能命中——**这批测试不受本任务影响**。
- **已知测试适配面**：`tests/domains/test_render_attempt.py` 的 `_make_job_with_scene` 不建结构快照（spatial_model=None 走纯文生图路径）——OPT1-14 收紧后这 9 个用例需补最小有效结构（机械改动，一处 helper）。全仓无其他"跑管线的无结构 job"测试（expire 类直造 job 不跑管线）。
- **挂点边界**：pipeline `_structure_snapshot_source`（DB 行→builder source 的映射）在 pipeline 内私有；**service 不能 import pipeline**（pipeline 已 import service，会成环）。
- **failure_reason 惯例**：质检失败已写 `f"{issue.code}: {issue.message}"`（`_apply_job_quality_failure`）——结构化 code 前缀有既有惯例；scene 无 failure_code 列（OPT3-2 才落库）。
- `create_render_job` 单事务（OPT1-7）：gate 在 commit 前抛错 → 无 job 无扣费无 outbox；`_resolve_snapshots` 兜底建快照自带 commit——gate 拒绝后快照留存是**合理的**（原始数据有效性与语义有效性分层，快照可复用、复查）。

## 设计定案

### A. 校验规则与模块（新增 `domains/rendering/structure_validation.py`）

涉及清单原写 control_maps.py 内做校验——**定稿独立小模块**（偏离记录）：control_maps 已 856 行且被 floorplans 域引用，校验被 service 与 pipeline 两处消费，独立模块免循环依赖（先例：OPT1-3 的 room_openings.py）。builder 保持宽容解析不动。

- `validate_room(room) -> str | None`（返回问题码或 None）：
  1. 多边形 ≥3 点且非共线——shoelace 面积 > ε；
  2. 面积阈值——shoelace 面积 ≥ 0.5 m²（5e5 mm²；米制数据误入会连带被此项拦下：4m 房误当 4mm 算面积必不达标）；
  3. 坐标有限且尺度合理——所有坐标 `math.isfinite` 且 |坐标| ≤ 1e7 mm（10km 荒谬界）。
- `validate_spatial_model(model) -> StructureValidation`（dataclass：valid_room_ids、issues 按房间、is_usable = 至少一有效房间）。
- `structure_snapshot_source(structure) -> dict`：从 pipeline 迁出的映射 helper（pipeline 改调此处，service 同用，无环）。
- 问题码常量：`STRUCTURE_EMPTY`（无有效房间）/ `STRUCTURE_ROOM_MISSING`（目标房间不存在）/ `STRUCTURE_ROOM_INVALID`（目标房间几何无效）——OPT3-2 落 failure_code 列时直接迁移。

### B. job 创建硬闸（挂点定稿：rendering/service，非 floorplans）

涉及清单给了"floorplans **或** rendering"二选一——选 job 创建：配额扣减前的唯一咽喉（S9 的钱路），且能拦住"复用快照原始 rooms 非空但语义为空"的洞（OPT1-2 复用检查只看原始层）；快照创建维持 OPT1-2 原始层校验不加码（血 radius 控制：彩平图等路径不受影响）。

- `create_render_job` 在 `_resolve_snapshots` 后、扣配额前：build SpatialModel → `validate_spatial_model`；`is_usable=False` → 抛新异常 `StructureSemanticInvalidError`（含 issues）→ 单事务全量回滚（无 job 无扣费无 outbox）。
- 路由映射：create 端点新增 except → **422**"户型结构数据不完整，暂无法生成效果图"（与 OPT1-2 快照接口 422 口径一致）。
- **结构完整度记录**（"结果记为结构完整度"的落地形态，偏离记录）：`log_event("render.job.structure_completeness", plan/snapshot id, total_rooms, valid_rooms, issue codes)`——不加 DB 列（观测数据，OPT3-2 失败归因体系再考虑固化）。
- 场景枚举不变：部分房间无效时 job 照常创建全部场景，无效房间的场景在管线**显式失败**（宁显式失败可重试可见，不静默缺项——用户视角"这间失败了"优于"这间消失了"）。

### C. pipeline 场景级显式失败（消灭静默纯文生图）

- 场景循环内、抢占成功后：`spatial_model` 为 None 或无房间 → `_finalize_scene_failed(scene, token, f"{STRUCTURE_EMPTY}: 结构数据无有效房间")`，**不调模型、不写 attempt**（attempt = 真实 HTTP 调用留痕，此处无调用）；`select_target_room` 返回 None → `STRUCTURE_ROOM_MISSING`；目标房间 `validate_room` 不过 → `STRUCTURE_ROOM_INVALID`。失败经既有 fencing 路径落库，job 汇总自然计入 failed。
- 防御性收口：gate 通过后 `render_room_wireframe` 仍返回 None（理论不可达——gate 已确认房间存在）→ 同样显式失败，**删除 `has_control_image=False` 的活路径**（prompt 参数保留，纯函数不动）。
- 失败场景走 `retry_failed_scene` 可重试（结构不变则再失败——符合预期，修复靠重新拉快照/换户型；OPT3-2 归因后此类划 user/data 侧不冲正）。

### D. 范围定级

- 快照创建阶段不加语义校验（见 B 挂点理由）；彩平图（floorplans router 自建 SpatialModel）不动——它有自己的 StructureResolutionError 422 路径，语义校验对预览的价值随 OPT1-10 语义图再议。
- 不加 scene.failure_code 列（OPT3-2）；不做"结构完整度"DB 固化（同上）。
- 阈值常量（0.5 m²、1e7 mm、ε）定在 structure_validation.py 模块级，不进 settings——无运营调参需求，进 settings 反而引入错配面。

## 涉及文件

- 新增 `domains/rendering/structure_validation.py`（规则 + 常量 + source 映射 helper）
- `domains/rendering/service.py`（gate + 新异常 + 完整度 log）、`domains/rendering/router.py`（422 映射）
- `domains/rendering/pipeline.py`（场景级显式失败、`_structure_snapshot_source` 迁出改调）
- 测试：新增 `tests/domains/test_structure_validation.py`；`tests/domains/test_render_job_creation.py`（gate 用例）、`tests/workers/test_render_pipeline.py`（场景失败用例）、`tests/api/test_render_job_routes.py`（422）、`tests/domains/test_render_attempt.py`（helper 补最小结构）

## 开发步骤

- [x] 1. structure_validation.py + 单测矩阵（11 个）：空模型、2 点、共线、面积 < 0.5m²、NaN/inf 坐标、|坐标| 超界、合法方形房通过、混合房间、source 映射；pipeline 现测不回归。
- [x] 2. create_render_job gate + 422 映射；用例：语义空结构（原始 rooms 非空但轮廓全解析失败）→ 无 job 无 ledger 无 outbox（service + 路由双测）+ 路由 422；合法结构不受影响。
- [x] 3. pipeline 场景级失败三码 + wireframe None 防御收口；用例：无结构 job → 场景 FAILED(structure_empty) 且 renderer 未被调、无 attempt 行；多房间模型 + 无法匹配的场景 → structure_room_missing；退化目标房间 → structure_room_invalid。
- [x] 4. test_render_attempt helper 补最小有效结构（4m 方形房 roomContour + structure_room_id 对齐），8 用例语义不变。
- [x] 5. 全量 802 passed + ruff 干净。
- 实现记录：(a) 422 用 `HTTP_422_UNPROCESSABLE_ENTITY` 与 OPT1-2 快照接口/floorplans 兄弟路由一致(codebase 存量弃用告警,非本次引入)。(b) pipeline 场景失败测试用 `_prepare_spatial_model` override 注入 SpatialModel,避开构造多房间 roomContour 的繁琐。(c) `has_control_image` 恒 True——结构闸通过后 control_png 必非 None,无控制图裸跑活路径已删。

## 验证方式

```sh
cd apps/api && uv run pytest tests/domains/test_structure_validation.py tests/domains/test_render_job_creation.py tests/workers/test_render_pipeline.py tests/domains/test_render_attempt.py tests/api/test_render_job_routes.py -q
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 1（产品与计费）：gate 在扣配额前 → 语义坏结构不再烧用户额度；部分无效走场景显式失败 + PARTIAL_READY，配额语义不变（整户已扣，冲正规则由 OPT1-7 守卫矩阵管辖——structure 失败的 job 若整户零交付且终局，人工冲正路径可用）。✓
- 维度 2（数据模型）：无 schema 变更；问题码为字符串常量，前缀写入 failure_reason 沿既有质检惯例，OPT3-2 落列时平迁。✓
- 维度 3（状态机与并发）：场景失败复用抢占 + fencing 既有路径，无新转移边；结构失败不写 attempt（无 HTTP 调用），与 OPT1-13"每次真实调用一行"语义一致。✓
- 维度 5（API 与前端）：create 新增 422 分支（此前该场景是"成功创建 → 产出与户型无关的纯文生图"——正确性无从谈起）；快照接口行为不变。✓
- 维度 6（评测与数据）：完整度 log 为评测夹具筛选提供信号（OPT1-9 分层抽样可据 valid/total 排除坏结构）。✓
- 维度 7（阶段依赖）：failure_code 列、归因自动化、完整度固化留 OPT3-2；语义图对彩平图的校验需求留 OPT1-10。✓
- 维度 9（一致性）：S9 四项规则逐条落地（非空/目标存在/≥3 非共线 + 面积/有限 + 尺度）；两处偏离已记录（独立模块而非 control_maps 内、完整度以 log 而非字段）；挂点二选一的选择理由已记录。✓
- 维度 4/8：不涉外部调用协议与安全留存。N/A
