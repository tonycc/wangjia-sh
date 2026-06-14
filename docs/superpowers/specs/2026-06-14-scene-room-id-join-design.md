# 设计：scene ↔ 几何房间 的 room-id 关联

- 日期：2026-06-14
- 状态：已与用户对齐，待写实现计划
- 背景：Phase B 收尾。E2E 暴露控制图空白——根因是 scene 和几何房间靠 `room_type` 字符串关联，用户改名后对不上。

## 1. 问题

`RenderScene` 只存 `room_type`（字符串，可被用户改名）。几何房间（`SpatialModel.RoomGeometry`）来自同一份 `structure_snapshot.rooms`，但其 `room_type`/`name` 仍是原始值。改名后字符串对不上：

- `perspective._select_room` 精确匹配失败 → 之前返回 `None` → 空白线框。
- 临时修复改成无条件回退 `rooms[0]`，但**多房间时会悄悄画错房间**——对"几何忠实"产品是确信地错，比画不出更糟。

根因：**scene 与几何房间之间缺一个稳定关联键**。但关联键今天就存在——结构房间有 `roomId`，`service.py` 的 scene 创建和 `SpatialModelBuilder` 都从同一份 `structure_snapshot.rooms` 读它（已验证 mock 房间两边都得 `id='843'`），只是 `RenderScene` 没把它存下来。

## 2. 方案：持久化 structure_room_id，按 id 选几何房间

1. `RenderScene` 加可空列 `structure_room_id`（兼容旧行/幂等）。
2. scene 创建时把结构房间 id 一并存上。
3. 选几何房间用统一函数，优先级：**id 命中 → room_type/name 字符串命中 → 恰好 1 个房间 → 否则 None（不画，不再悄悄选错）**。
4. 统一 `service` 与 `SpatialModelBuilder` 的 id 推导（两者都 `roomId → id → f"room-{index}"`；当前 service 用 `room-{index+1}`，对齐成 `room-{index}`）。
5. 去掉 `perspective._select_room` 和 `prompt._select_room` 的重复——抽一个共享 `select_target_room(rooms, room_id, room_type)` 放在 `control_maps.py`（`RoomGeometry` 所在），两处复用。

## 3. 范围

### 在内
- `RenderScene.structure_room_id` 列 + Alembic migration。
- `service._resolve_initial_scene_room_types` 返回 `(structure_room_id, room_type)` 对；scene 创建存 id；对齐 id 推导。
- `control_maps.select_target_room(rooms, room_id, room_type)` 共享选择函数。
- `perspective.build_room_edges`/`render_room_wireframe` 接受 `room_id`，按 id 选房间。
- `prompt.RenderPromptBuilder.build` 接受 `room_id`（几何查找用 id，文字标签仍用 room_type）。
- `pipeline._render_scenes` 把 `scene.structure_room_id` 传给上面两者。
- 测试：合成**双房间**数据，断言 scene A 拿 A 的几何、scene B 拿 B 的；选择函数各分支单测。

### 不在内
- 酷家乐真实多房间数据的边缘验证（两路解析的 id 在真实数据上是否总一致、有房间无对应 scene 等）——核心 join 稳，留待酷家乐集成时用真实数据校验。
- API schema 暴露 structure_room_id（保持内部字段）。

## 4. 选择函数语义

`select_target_room(rooms, room_id, room_type) -> RoomGeometry | None`：
1. `rooms` 为空 → `None`。
2. `room_id` 非空且某 `room.id == room_id` → 该房间。
3. `room_type` 规范化后匹配某 `room.room_type` 或 `room.name` → 该房间。
4. 恰好 1 个房间 → `rooms[0]`（覆盖单房间 mock 改名场景）。
5. 否则（多房间且无匹配）→ `None`（线框空白，诚实降级，绝不画错房间）。

## 5. 验收

- 双房间合成数据：两个 scene（各自 `structure_room_id`）渲染出**各自房间**的线框（断言几何不同）。
- 单房间 mock + 改名 scene：仍渲染该房间（不空白）。
- 多房间 + 无匹配：返回 None（空白），不画错房间。
- 全量测试 + ruff 通过。
- 真实 E2E（单房间）：控制图非空、效果图忠实。

## 6. 风险

- migration 需在已有 render_scenes 表上加列（可空，安全）。
- 改 `_resolve_initial_scene_room_types` 返回类型（内部方法，调用点单一）。
- 共享选择函数替换两处 `_select_room`——行为对齐（都加 id 维度 + 单房间回退），现有测试可能需小调。
