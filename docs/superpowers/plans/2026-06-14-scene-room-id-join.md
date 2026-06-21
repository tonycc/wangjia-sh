# scene↔房间 room-id 关联 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax.

状态: 已完成

**Goal:** 用稳定的 structure-room-id 把 `RenderScene` 关联到几何房间，取代不可靠的 `room_type` 字符串匹配 + 无条件 `rooms[0]` 回退（多房间会画错房间）。

**Architecture:** `RenderScene` 持久化 `structure_room_id`；统一选择函数 `select_target_room(rooms, room_id, room_type)`（id→type/name→单房间→None）；perspective/prompt 按 id 选几何房间；pipeline 把 `scene.structure_room_id` 传下去。

**Tech Stack:** SQLAlchemy + Alembic、纯 Python 几何、pytest（内存 sqlite 由模型建表，自动含新列）。

**Spec:** `docs/superpowers/specs/2026-06-14-scene-room-id-join-design.md`
**命令在 `apps/api/` 下：`uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest <path> -v`。ruff line-length=100。**

---

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 修改 | `app/db/models.py` | `RenderScene` 加 `structure_room_id` 列 |
| 新建 | `app/db/migrations/versions/260614_add_scene_structure_room_id.py` | 加列 migration |
| 修改 | `app/domains/rendering/control_maps.py` | 新增共享 `select_target_room` |
| 修改 | `app/domains/rendering/service.py` | scene 创建存 id + 对齐 id 推导 |
| 修改 | `app/domains/rendering/perspective.py` | `build_room_edges`/`render_room_wireframe` 接受 `room_id`，用共享选择 |
| 修改 | `app/domains/rendering/prompt.py` | `build` 接受 `room_id`，几何查找用共享选择 |
| 修改 | `app/domains/rendering/pipeline.py` | 传 `scene.structure_room_id` |
| 测试 | 对应 test 文件 | |

---

## Task 1: RenderScene.structure_room_id 列 + migration

**Files:** Modify `app/db/models.py`、`tests/domains/test_render_job_creation.py`；Create migration.

- [x] **Step 1: 写失败测试** — 在 `apps/api/tests/domains/test_render_job_creation.py` 末尾追加（确认 scene 能持久化该列）：

```python
def test_render_scene_persists_structure_room_id(db_session) -> None:
    from app.db import models as db_models

    user = db_models.User(id="u-srid", openid="openid-srid")
    db_session.add(user)
    db_session.flush()
    job = db_models.RenderJob(
        id="job-srid", user_id="u-srid", style_template_id=None,
        floor_plan_snapshot_id=None, structure_snapshot_id=None, status="QUEUED",
    )
    db_session.add(job)
    db_session.flush()
    scene = db_models.RenderScene(
        id="scene-srid", render_job_id="job-srid", room_type="客厅",
        structure_room_id="843", status="PENDING",
    )
    db_session.add(scene)
    db_session.commit()
    db_session.expire_all()
    assert db_session.get(db_models.RenderScene, "scene-srid").structure_room_id == "843"
```

> 注：该测试文件已有 `db_session` fixture（内存 sqlite，由 `Base.metadata.create_all` 建表，会自动含新列）。若 `RenderJob` 的必填字段与上面不符，按该文件已有的建 job 方式调整字段，关键是断言 `scene.structure_room_id`。

- [x] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_render_job_creation.py::test_render_scene_persists_structure_room_id -v`（`structure_room_id` 不是有效字段 → TypeError）

- [x] **Step 3: 加列** — 在 `app/db/models.py` 的 `RenderScene` 类，`room_type` 行之后插入：

```python
    room_type: Mapped[str] = mapped_column(String(64), nullable=False)
    structure_room_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
```

- [x] **Step 4: 建 migration** — 创建 `app/db/migrations/versions/260614_add_scene_structure_room_id.py`：

```python
"""add structure_room_id to render_scenes

Revision ID: 260614_scene_room_id
Revises: 260612_drop_legacy_admin
Create Date: 2026-06-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260614_scene_room_id"
down_revision: str | None = "260612_drop_legacy_admin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "render_scenes",
        sa.Column("structure_room_id", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("render_scenes", "structure_room_id")
```

- [x] **Step 5: 跑测试确认通过 + migration 链正确**

```bash
uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_render_job_creation.py -v
uv run --directory /Users/max/projects/wangjia-sh/apps/api alembic heads
```
Expected: 测试 PASS；`alembic heads` 显示单一 head `260614_scene_room_id`（无多头）。

- [x] **Step 6: ruff + 提交**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/db/models.py app/db/migrations/versions/260614_add_scene_structure_room_id.py tests/domains/test_render_job_creation.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/db/models.py apps/api/app/db/migrations/versions/260614_add_scene_structure_room_id.py apps/api/tests/domains/test_render_job_creation.py
git commit -m "feat(render): persist structure_room_id on render scenes"
```

---

## Task 2: 共享选择函数 select_target_room

**Files:** Modify `app/domains/rendering/control_maps.py`；Test `tests/domains/test_control_maps.py`

- [x] **Step 1: 写失败测试** — 在 `apps/api/tests/domains/test_control_maps.py` 末尾追加：

```python
def test_select_target_room_prefers_id_then_type_then_single() -> None:
    from app.domains.rendering.control_maps import (
        Point2D,
        RoomGeometry,
        select_target_room,
    )

    poly = [Point2D(0, 0), Point2D(1, 0), Point2D(1, 1)]
    a = RoomGeometry(id="A", name="客厅", room_type="living_room", area=None, polygon=poly)
    b = RoomGeometry(id="B", name="主卧", room_type="master_bedroom", area=None, polygon=poly)

    # id wins even when room_type would point elsewhere
    assert select_target_room([a, b], "B", "living_room") is b
    # falls back to room_type / name when no id match
    assert select_target_room([a, b], None, "主卧") is b
    assert select_target_room([a, b], "nope", "master_bedroom") is b
    # single room: returned even with no match
    assert select_target_room([a], "nope", "nope") is a
    # multiple rooms, no match: None (never silently pick the wrong room)
    assert select_target_room([a, b], "nope", "nope") is None
    # empty
    assert select_target_room([], "A", "x") is None
```

- [x] **Step 2: 跑测试确认失败** — `... pytest tests/domains/test_control_maps.py::test_select_target_room_prefers_id_then_type_then_single -v`

- [x] **Step 3: 实现** — 在 `app/domains/rendering/control_maps.py` 中，紧跟 `RoomGeometry` 的 dataclass 定义之后（在 `WallGeometry` 之前，或文件靠后处只要在 `RoomGeometry` 之后皆可）追加：

```python
def _normalize_room_label(value: str) -> str:
    return value.replace("_", "").replace(" ", "").casefold()


def select_target_room(
    rooms: list[RoomGeometry], room_id: str | None, room_type: str
) -> RoomGeometry | None:
    """Pick the geometry room for a scene: stable id first, then room_type/name,
    then the sole room, else None (never silently return the wrong room)."""
    if not rooms:
        return None
    if room_id:
        for room in rooms:
            if room.id == room_id:
                return room
    target = _normalize_room_label(room_type)
    if target:
        for room in rooms:
            if _normalize_room_label(room.room_type) == target:
                return room
        for room in rooms:
            if _normalize_room_label(room.name) == target:
                return room
    if len(rooms) == 1:
        return rooms[0]
    return None
```

> 放置位置要求：必须在 `RoomGeometry` 定义之后（引用了它）。放文件末尾亦可。

- [x] **Step 4: 跑测试确认通过** — `... pytest tests/domains/test_control_maps.py -v`

- [x] **Step 5: ruff + 提交**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/control_maps.py tests/domains/test_control_maps.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/control_maps.py apps/api/tests/domains/test_control_maps.py
git commit -m "feat(render): add shared select_target_room (id-first room selection)"
```

---

## Task 3: service 存 structure_room_id + 对齐 id 推导

**Files:** Modify `app/domains/rendering/service.py`；Test `tests/domains/test_render_job_creation.py`

- [x] **Step 1: 写失败测试** — 在 `tests/domains/test_render_job_creation.py` 末尾追加（用 mock 户型创建任务，断言 scene 存了非空 structure_room_id "843"）：

```python
def test_create_render_job_stores_structure_room_id_from_mock(db_session) -> None:
    from sqlalchemy import select as sa_select

    from app.db import models as db_models
    from app.domains.floorplans.service import FloorPlanService
    from app.domains.quotas.service import QuotaService
    from app.domains.rendering.schemas import CreateRenderJobRequest
    from app.domains.rendering.service import RenderJobService
    from app.integrations.kujiale.mock import MockKujialeAdapter

    class _Queue:
        def enqueue_render_job(self, job_id: str) -> None:
            pass

    user = db_models.User(id="u-srid2", openid="openid-srid2")
    db_session.add(user)
    db_session.commit()
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(db_session=db_session, adapter=MockKujialeAdapter()),
        quota_service=QuotaService(db_session=db_session, daily_limit=3),
        queue=_Queue(),
    )
    job = service.create_render_job(
        "u-srid2",
        CreateRenderJobRequest(plan_id="kjl-sz-sunshine-a2", style_template_id="style-modern-minimal"),
    )
    scenes = db_session.scalars(
        sa_select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    ).all()
    assert scenes
    assert all(s.structure_room_id == "843" for s in scenes)
```

- [x] **Step 2: 跑测试确认失败** — `... pytest tests/domains/test_render_job_creation.py::test_create_render_job_stores_structure_room_id_from_mock -v`（当前 scene 的 structure_room_id 为 None）

- [x] **Step 3: 改 service**：

(a) 在文件顶部常量区（`FALLBACK_RENDER_SCENE_ROOM_TYPE = "空间 1"` 附近）确认存在该常量（已存在，无需新增）。

(b) 把 `create_render_job` 中创建 scene 的循环：
```python
        room_name_overrides = self._resolve_room_name_overrides(request)
        for room_type in self._resolve_initial_scene_room_types(
            structure_snapshot,
            room_name_overrides,
        ):
            self.db_session.add(
                db_models.RenderScene(
                    id=str(uuid4()),
                    render_job_id=job.id,
                    room_type=room_type,
                    status=RenderSceneStatus.PENDING.value,
                )
            )
```
替换为：
```python
        room_name_overrides = self._resolve_room_name_overrides(request)
        for structure_room_id, room_type in self._resolve_initial_scene_rooms(
            structure_snapshot,
            room_name_overrides,
        ):
            self.db_session.add(
                db_models.RenderScene(
                    id=str(uuid4()),
                    render_job_id=job.id,
                    room_type=room_type,
                    structure_room_id=structure_room_id,
                    status=RenderSceneStatus.PENDING.value,
                )
            )
```

(c) 把方法 `_resolve_initial_scene_room_types` 整体替换为返回 (id, type) 对的 `_resolve_initial_scene_rooms`：
```python
    def _resolve_initial_scene_rooms(
        self,
        structure_snapshot: db_models.StructureSnapshot,
        room_name_overrides: Mapping[str, str],
    ) -> list[tuple[str | None, str]]:
        rooms: list[tuple[str | None, str]] = []
        for index, room in enumerate(structure_snapshot.rooms or []):
            room_type = self._room_type_from_structure_room(
                room,
                index,
                room_name_overrides,
            )
            if room_type is None:
                continue
            room_id = (
                self._room_id_from_structure_room(room, index)
                if isinstance(room, Mapping)
                else None
            )
            rooms.append((room_id, room_type))
        return rooms or [(None, FALLBACK_RENDER_SCENE_ROOM_TYPE)]
```

(d) 把 `_room_id_from_structure_room` 的回退由 `f"room-{index + 1}"` 改为 `f"room-{index}"`（对齐 SpatialModelBuilder）：
```python
    def _room_id_from_structure_room(
        self,
        room: Mapping,
        index: int,
    ) -> str:
        return (
            self._clean_room_value(room.get("roomId"))
            or self._clean_room_value(room.get("id"))
            or f"room-{index}"
        )
```

- [x] **Step 4: 跑测试确认通过** — `... pytest tests/domains/test_render_job_creation.py -v`（含原有创建测试不回归）

- [x] **Step 5: ruff + 提交**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/service.py tests/domains/test_render_job_creation.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/service.py apps/api/tests/domains/test_render_job_creation.py
git commit -m "feat(render): store structure_room_id on scenes at creation"
```

---

## Task 4: perspective 按 room_id 选房间

**Files:** Modify `app/domains/rendering/perspective.py`；Test `tests/domains/test_perspective.py`

- [x] **Step 1: 写失败测试** — 在 `tests/domains/test_perspective.py` 末尾追加（双房间，按 id 取各自房间 → 不同几何）：

```python
def test_build_room_edges_selects_room_by_id() -> None:
    small = RoomGeometry(
        id="A", name="x", room_type="x", area=None,
        polygon=[Point2D(0, 0), Point2D(2000, 0), Point2D(2000, 2000), Point2D(0, 2000)],
    )
    big = RoomGeometry(
        id="B", name="y", room_type="y", area=None,
        polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 4000), Point2D(0, 4000)],
    )
    model = SpatialModel(rooms=[small, big], walls=[], openings=[], structural_elements=[])
    edges_a = build_room_edges(model, "irrelevant", room_id="A")
    edges_b = build_room_edges(model, "irrelevant", room_id="B")
    max_x_a = max(max(e[0][0], e[1][0]) for e in edges_a)
    max_x_b = max(max(e[0][0], e[1][0]) for e in edges_b)
    assert round(max_x_a, 1) == 2.0   # room A is 2m wide
    assert round(max_x_b, 1) == 6.0   # room B is 6m wide
```

- [x] **Step 2: 跑测试确认失败** — `... pytest tests/domains/test_perspective.py::test_build_room_edges_selects_room_by_id -v`（`build_room_edges` 无 `room_id` 参数）

- [x] **Step 3: 改 perspective**：

(a) 顶部 import 加入 `select_target_room`（与现有 control_maps import 合并）：当前是 `from app.domains.rendering.control_maps import Point2D, RasterCanvas, RoomGeometry, SpatialModel`，改为加上 `select_target_room`：
```python
from app.domains.rendering.control_maps import (
    Point2D,
    RasterCanvas,
    RoomGeometry,
    SpatialModel,
    select_target_room,
)
```

(b) 删除本文件内的 `_normalize_room_type` 和 `_select_room` 两个函数（已被共享函数取代）。

(c) `build_room_edges` 改签名 + 用共享选择：
```python
def build_room_edges(
    model: SpatialModel, room_type: str, ceiling_height: float = 2.8,
    room_id: str | None = None,
) -> list[Edge]:
    """...保持原 docstring..."""
    room = select_target_room(model.rooms, room_id, room_type)
    if room is None or len(room.polygon) < 3:
        return []
```
（其余函数体不变。）

(d) `render_room_wireframe` 改签名 + 用共享选择 + 把 room_id 传给 build_room_edges：
```python
def render_room_wireframe(
    model: SpatialModel, room_type: str, width: int = 1280, height: int = 1280,
    ceiling_height: float = 2.8, room_id: str | None = None,
) -> bytes:
    """...保持原 docstring..."""
    room = select_target_room(model.rooms, room_id, room_type)
    canvas = RasterCanvas(width, height, (255, 255, 255))
    if room is None:
        return canvas.to_png()
    camera = camera_for_room(room, width, height, eye_height=1.5)
    for start, end in build_room_edges(model, room_type, ceiling_height, room_id=room_id):
        p_start = project_point(start, camera)
        p_end = project_point(end, camera)
        if p_start is not None and p_end is not None:
            canvas.draw_line(p_start, p_end, (0, 0, 0), thickness=3)
    return canvas.to_png()
```

- [x] **Step 4: 跑测试确认通过** — `... pytest tests/domains/test_perspective.py -v`（新测试 + 原有测试全过；原有 `test_build_room_edges_unknown_room_type_falls_back_to_first_room` 仍成立——单房间无 id 时 select_target_room 回退该房间）

- [x] **Step 5: ruff + 提交**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/perspective.py tests/domains/test_perspective.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/perspective.py apps/api/tests/domains/test_perspective.py
git commit -m "feat(render): select wireframe room by stable id via shared selector"
```

---

## Task 5: prompt 按 room_id 选几何房间

**Files:** Modify `app/domains/rendering/prompt.py`；Test `tests/domains/test_render_prompt.py`

- [x] **Step 1: 写失败测试** — 在 `tests/domains/test_render_prompt.py` 末尾追加（双房间，按 id 取 B 的尺寸）：

```python
def test_prompt_geometry_selects_room_by_id() -> None:
    from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel

    a = RoomGeometry(
        id="A", name="x", room_type="x", area=10.0,
        polygon=[Point2D(0, 0), Point2D(2000, 0), Point2D(2000, 2000), Point2D(0, 2000)],
    )
    b = RoomGeometry(
        id="B", name="y", room_type="y", area=24.0,
        polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 4000), Point2D(0, 4000)],
    )
    model = SpatialModel(rooms=[a, b], walls=[], openings=[], structural_elements=[])
    result = RenderPromptBuilder().build(
        model=model, room_type="irrelevant", style_name="现代简约",
        style_prompt_config=None, room_id="B",
    )
    assert "6.0m×4.0m" in result.prompt   # room B footprint
    assert "面积约24㎡" in result.prompt
```

- [x] **Step 2: 跑测试确认失败** — `... pytest tests/domains/test_render_prompt.py::test_prompt_geometry_selects_room_by_id -v`（`build` 无 `room_id`）

- [x] **Step 3: 改 prompt**：

(a) 顶部 import 加 `select_target_room`：当前 `from app.domains.rendering.control_maps import SpatialModel`，改为：
```python
from app.domains.rendering.control_maps import SpatialModel, select_target_room
```

(b) 删除本文件内的 `_select_room` 与 `_normalize` 两个方法（被共享函数取代）。

(c) `build` 加 `room_id` 参数（在 `has_control_image` 之后）：
```python
    def build(
        self,
        model: SpatialModel | None,
        room_type: str,
        style_name: str,
        style_prompt_config: dict[str, Any] | None,
        has_control_image: bool = False,
        room_id: str | None = None,
    ) -> RenderPrompt:
```

(d) `_geometry_sentence` 改为接受 room_id 并用共享选择。把 `_geometry_sentence(self, model, room_type)` 与其内部的 `room = self._select_room(model.rooms, room_type)` 改为：
```python
    def _geometry_sentence(
        self, model: SpatialModel | None, room_type: str, room_id: str | None
    ) -> str:
        if model is None:
            return ""
        room = select_target_room(model.rooms, room_id, room_type)
        ...
```
并把 `build` 中调用 `geometry = self._geometry_sentence(model, room_type)` 改为 `geometry = self._geometry_sentence(model, room_type, room_id)`。

- [x] **Step 4: 跑测试确认通过** — `... pytest tests/domains/test_render_prompt.py -v`（新测试 + 原有全过；原有按 name 匹配「主卧」的测试仍成立——select_target_room 含 name 匹配）

- [x] **Step 5: ruff + 提交**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/prompt.py tests/domains/test_render_prompt.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/prompt.py apps/api/tests/domains/test_render_prompt.py
git commit -m "feat(render): prompt geometry selects room by stable id"
```

---

## Task 6: pipeline 传 structure_room_id

**Files:** Modify `app/domains/rendering/pipeline.py`；Test `tests/workers/test_render_pipeline.py`

- [x] **Step 1: 写失败测试** — 在 `tests/workers/test_render_pipeline.py` 末尾追加（两个 scene 各带 structure_room_id，断言各自请求里的 prompt 含各自房间尺寸；用 CapturingRenderer 抓 request）：

```python
def test_render_pipeline_conditions_each_scene_on_its_own_room(
    db_session: Session,
    user: db_models.User,
) -> None:
    # build a job with two scenes bound to two different structure rooms,
    # and a structure snapshot whose SpatialModel has those two rooms.
    job_id = create_render_job(db_session, user, room_types=("X",))
    # replace scenes with two bound to room ids A/B
    for scene in db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).all():
        db_session.delete(scene)
    db_session.flush()
    db_session.add(db_models.RenderScene(
        id=str(uuid4()), render_job_id=job_id, room_type="客厅",
        structure_room_id="A", status=RenderSceneStatus.PENDING.value,
    ))
    db_session.add(db_models.RenderScene(
        id=str(uuid4()), render_job_id=job_id, room_type="主卧",
        structure_room_id="B", status=RenderSceneStatus.PENDING.value,
    ))
    db_session.commit()

    captured: list[AiRenderRequest] = []

    class CapturingRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            captured.append(request)
            return AiRenderResult(
                image_url="x://1", image_bytes=b"x", mime_type="image/png",
                width=8, height=8, provider_request_id="r",
            )

    # monkeypatch the spatial model so it has rooms A (2m) and B (6m)
    from app.domains.rendering import pipeline as pipeline_module
    from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel

    two = SpatialModel(
        rooms=[
            RoomGeometry(id="A", name="客厅", room_type="x", area=4.0,
                         polygon=[Point2D(0, 0), Point2D(2000, 0), Point2D(2000, 2000), Point2D(0, 2000)]),
            RoomGeometry(id="B", name="主卧", room_type="y", area=24.0,
                         polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 4000), Point2D(0, 4000)]),
        ],
        walls=[], openings=[], structural_elements=[],
    )
    pipeline = RenderPipeline(db_session=db_session, renderer=CapturingRenderer())
    pipeline._prepare_spatial_model = lambda job: two  # type: ignore[method-assign]
    pipeline.run(job_id)

    by_room = {r.room_type: r for r in captured}
    assert "2.0m×2.0m" in by_room["客厅"].prompt   # scene A → room A footprint
    assert "6.0m×4.0m" in by_room["主卧"].prompt   # scene B → room B footprint
```

> 注：`create_render_job` 测试辅助函数已存在于该文件；`select`/`uuid4`/`RenderSceneStatus`/`db_models` 等已在文件顶部导入。

- [x] **Step 2: 跑测试确认失败** — `... pytest tests/workers/test_render_pipeline.py::test_render_pipeline_conditions_each_scene_on_its_own_room -v`（pipeline 还没把 room_id 传下去 → 两个 scene 都按 room_type 走，回退/匹配不到各自房间）

- [x] **Step 3: 改 pipeline `_render_scenes`** — 把生成线框与构造 prompt 的两处调用加上 `room_id=scene.structure_room_id`：

把：
```python
                control_png = (
                    render_room_wireframe(spatial_model, scene.room_type)
                    if spatial_model is not None
                    else None
                )
```
改为：
```python
                control_png = (
                    render_room_wireframe(
                        spatial_model, scene.room_type, room_id=scene.structure_room_id
                    )
                    if spatial_model is not None
                    else None
                )
```

把：
```python
                render_prompt = prompt_builder.build(
                    model=spatial_model,
                    room_type=scene.room_type,
                    style_name=job.style_template.name,
                    style_prompt_config=job.style_template.prompt_config,
                    has_control_image=control_png is not None,
                )
```
改为（加 `room_id=`）：
```python
                render_prompt = prompt_builder.build(
                    model=spatial_model,
                    room_type=scene.room_type,
                    style_name=job.style_template.name,
                    style_prompt_config=job.style_template.prompt_config,
                    has_control_image=control_png is not None,
                    room_id=scene.structure_room_id,
                )
```

- [x] **Step 4: 跑测试确认通过** — `... pytest tests/workers/test_render_pipeline.py -v`（整文件通过）

- [x] **Step 5: ruff + 提交**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/pipeline.py tests/workers/test_render_pipeline.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/pipeline.py apps/api/tests/workers/test_render_pipeline.py
git commit -m "feat(render): pipeline binds each scene to its own room via structure_room_id"
```

---

## Task 7: 全量验证

**Files:** 无

- [x] **Step 1: 全量 + ruff**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run pytest -q && uv run ruff check app/domains/rendering app/db/models.py tests/domains tests/workers/test_render_pipeline.py
```
Expected: 全部 PASS；ruff 干净。

- [x] **Step 2: 真实 E2E（手动）** — 重启 worker，提交渲染，确认控制图非空、效果图忠实（单房间）。

## Self-Review 记录
- **Spec 覆盖**：列+migration(T1)、select_target_room(T2)、service 存 id+对齐(T3)、perspective(T4)、prompt(T5)、pipeline(T6)、验证(T7)。
- **类型一致**：`select_target_room(rooms, room_id, room_type)` 在 T2 定义，T4/T5 调用一致；`room_id` 参数贯穿 perspective/prompt/pipeline 一致；`_resolve_initial_scene_rooms` 返回 `(str|None, str)` 在 T3 定义并在 scene 创建消费。
- **无占位符**：各步给完整代码；migration down_revision = 当前 head `260612_drop_legacy_admin`。
- **回退语义**：select_target_room 多房间无匹配 → None（不画错），单房间 → 回退（覆盖 mock 改名）。
