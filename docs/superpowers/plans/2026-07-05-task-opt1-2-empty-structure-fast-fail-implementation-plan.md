# 任务级实施计划：OPT1-2 空结构快速失败 + 快照复用校验

- 日期：2026-07-05
- 状态：已完成（2026-07-05）
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：优化方案 §2 问题 #2（空结构静默降级发纯白控制图）、#9（快照复用不校验内容）

## 涉及文件

- `app/domains/floorplans/service.py` — `_resolve_structure` 抛错 + 新增 `StructureResolutionError`
- `app/domains/floorplans/router.py` — 快照/彩平图端点捕获新异常返回 422
- `app/domains/rendering/service.py` — `_find_reusable_snapshots` 增加空 rooms 校验
- `app/domains/rendering/perspective.py` — `render_room_wireframe` 目标房间缺失时返回 `None`
- 对应测试文件

## 开发步骤

- [x] 1. `floorplans/service.py`：新增 `StructureResolutionError`；`_resolve_structure` 三层全失败时 raise 而非返回空 mesh。
- [x] 2. `floorplans/router.py`：`create_floorplan_snapshot` 和 `generate_colored_preview` 捕获 `StructureResolutionError` → HTTP 422。
- [x] 3. `rendering/service.py`：`_find_reusable_snapshots` 检查 `structure_snapshot.rooms` 非空，空则返回 None（触发重新创建快照，进而走到 #1 的抛错路径）。
- [x] 4. `perspective.py`：`render_room_wireframe` 返回类型改为 `bytes | None`，room 为 None 时返回 None。管线已正确处理此 None 分支。
- [x] 5. 更新测试：修改 `test_create_snapshots_degrades_gracefully_when_mesh_unavailable` 期望抛错；修改 `test_render_room_wireframe_no_rooms_is_blank_png` 期望 None；新增 `_find_reusable_snapshots` 跳过空结构测试。
- [x] 6. 全量验证。

## 验证方式

```sh
cd apps/api && uv run pytest tests/domains/test_floorplan_service.py tests/domains/test_perspective.py tests/domains/test_render_job_creation.py tests/workers/test_render_pipeline.py -v
cd apps/api && uv run pytest -q
cd apps/api && uv run ruff check .
```
