# 户型彩平图 后端（Stage 1-2）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 一个后端端点：输入 plan_id → 生成无文字彩平图（AI）+ 对齐的 overlay 标注元数据 → 返回 `{image_url, canvas, overlay}`，供小程序叠加展示。

**Architecture:** 复用 `control_maps.CanvasTransform`（几何 mm→像素，固定画布）同时驱动**俯视线稿渲染**和**overlay 质心计算**（同一 transform 保证图与标注对齐）；线稿喂已合并的 `WanxiangImageRenderAdapter`（参考图 + 无文字 prompt）出彩平图；存 MinIO；返回图 URL + canvas 尺寸 + 房间标注。

**Tech Stack:** FastAPI、`control_maps`（CanvasTransform/RasterCanvas）、`SpatialModelBuilder`、`WanxiangImageRenderAdapter`、对象存储。spike 已验证 AI 路子（`2026-06-14-floorplan-colored-preview-stage0-spike.md`）。

**Spec:** `docs/superpowers/specs/2026-06-14-floorplan-colored-preview-design.md`

**命令在 `apps/api/` 下：`uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest <path> -v`。ruff line-length=100。**

---

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 新建 | `app/domains/floorplans/colored_preview.py` | 俯视线稿渲染 + overlay 元数据（纯函数，复用 CanvasTransform） |
| 新建 | `app/domains/floorplans/colored_preview_service.py` | 串起：plan→SpatialModel→线稿→wan→存储→overlay→响应 |
| 修改 | `app/domains/floorplans/schemas.py` | 加 ColoredPreview 响应 schema |
| 修改 | `app/domains/floorplans/router.py` | 加 `POST /{plan_id}/colored-preview` 端点 |
| 测试 | 对应 test 文件 | |

---

## Task 1: 线稿渲染 + overlay 元数据

**Files:** Create `app/domains/floorplans/colored_preview.py`; Test `tests/domains/test_colored_preview.py`

- [ ] **Step 1: 写失败测试** — 创建 `apps/api/tests/domains/test_colored_preview.py`：

```python
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.floorplans.colored_preview import compute_overlay, render_floorplan_lineart


def _two_room_model() -> SpatialModel:
    a = RoomGeometry(
        id="A", name="客厅", room_type="living_room", area=20.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 3000), Point2D(0, 3000)],
    )
    b = RoomGeometry(
        id="B", name="主卧", room_type="master_bedroom", area=12.0,
        polygon=[Point2D(4000, 0), Point2D(7000, 0), Point2D(7000, 3000), Point2D(4000, 3000)],
    )
    return SpatialModel(rooms=[a, b], walls=[], openings=[], structural_elements=[])


def test_render_floorplan_lineart_returns_png_and_transform() -> None:
    png, transform = render_floorplan_lineart(_two_room_model(), size=512)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert transform.width == 512 and transform.height == 512


def test_compute_overlay_room_centroids_in_pixel_space() -> None:
    model = _two_room_model()
    _, transform = render_floorplan_lineart(model, size=512)
    overlay = compute_overlay(model, transform)
    rooms = {r["name"]: r for r in overlay["rooms"]}
    assert set(rooms) == {"客厅", "主卧"}
    # both centroids are inside the canvas
    for r in overlay["rooms"]:
        assert 0 <= r["cx"] <= 512 and 0 <= r["cy"] <= 512
        assert "㎡" in r["area_text"]
    # 客厅(left) centroid is left of 主卧(right) centroid
    assert rooms["客厅"]["cx"] < rooms["主卧"]["cx"]
    assert "compass" in overlay
```

- [ ] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_colored_preview.py -v`（模块不存在）

- [ ] **Step 3: 实现** — 创建 `apps/api/app/domains/floorplans/colored_preview.py`：

```python
from typing import Any

from app.domains.rendering.control_maps import (
    CanvasTransform,
    Point2D,
    RasterCanvas,
    RoomGeometry,
    SpatialModel,
)


def render_floorplan_lineart(
    model: SpatialModel, size: int = 1280
) -> tuple[bytes, CanvasTransform]:
    """Clean top-down line drawing of the whole floor plan (room outlines + walls)
    on a fixed square canvas. Returns the PNG and the CanvasTransform so overlay
    metadata can be computed in the same pixel space (guaranteeing alignment)."""
    transform = CanvasTransform(model, size, size)
    canvas = RasterCanvas(size, size, (255, 255, 255))
    for room in model.rooms:
        pixels = [transform.to_pixel(p) for p in room.polygon]
        canvas.draw_polyline(pixels, (0, 0, 0), thickness=4, closed=True)
    for wall in model.walls:
        canvas.draw_polyline(
            [transform.to_pixel(p) for p in wall.points], (0, 0, 0), thickness=4
        )
    return canvas.to_png(), transform


def _centroid(polygon: list[Point2D]) -> Point2D:
    n = len(polygon)
    return Point2D(
        sum(p.x for p in polygon) / n,
        sum(p.y for p in polygon) / n,
    )


def _area_text(room: RoomGeometry) -> str:
    if room.area is None:
        return ""
    return f"{room.area:.1f}㎡"


def compute_overlay(model: SpatialModel, transform: CanvasTransform) -> dict[str, Any]:
    """Per-room label positions (name + area at the room centroid) + compass,
    all in the lineart's pixel space."""
    rooms: list[dict[str, Any]] = []
    for room in model.rooms:
        if len(room.polygon) < 3:
            continue
        cx, cy = transform.to_pixel(_centroid(room.polygon))
        rooms.append(
            {
                "id": room.id,
                "name": room.name or room.room_type,
                "area_text": _area_text(room),
                "cx": cx,
                "cy": cy,
            }
        )
    compass = {"cx": int(transform.width * 0.08), "cy": int(transform.height * 0.92)}
    return {"rooms": rooms, "compass": compass}
```

- [ ] **Step 4: 跑测试确认通过** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_colored_preview.py -v`

- [ ] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/floorplans/colored_preview.py tests/domains/test_colored_preview.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/floorplans/colored_preview.py apps/api/tests/domains/test_colored_preview.py
git commit -m "feat(floorplan): top-down lineart + aligned overlay metadata"
```

---

## Task 2: 生成服务

**Files:** Create `app/domains/floorplans/colored_preview_service.py`; Test `tests/domains/test_colored_preview_service.py`

- [ ] **Step 1: 写失败测试** — 创建 `apps/api/tests/domains/test_colored_preview_service.py`：

```python
from app.core.storage import StorageObject
from app.domains.floorplans.colored_preview_service import ColoredPreviewService
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.integrations.ai_render.base import AiRenderRequest, AiRenderResult


class _Adapter:
    def __init__(self) -> None:
        self.requests: list[AiRenderRequest] = []

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        self.requests.append(request)
        return AiRenderResult(
            image_url="wanxiang://x", image_bytes=b"colored-png", mime_type="image/png",
            width=1280, height=1280, provider_request_id="r",
        )


class _Storage:
    def put_bytes(self, path: str, content_type: str, data: bytes) -> StorageObject:
        return StorageObject(
            path=path, url=f"http://assets.test/{path}",
            content_type=content_type, size_bytes=len(data),
        )

    def put_json(self, path: str, data: object) -> StorageObject:
        raise AssertionError("unused")

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"http://assets.test/{path}"


def _model() -> SpatialModel:
    room = RoomGeometry(
        id="843", name="客厅", room_type="living_room", area=20.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 3000), Point2D(0, 3000)],
    )
    return SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[])


def test_generate_returns_image_url_canvas_and_overlay() -> None:
    adapter = _Adapter()
    service = ColoredPreviewService(
        spatial_model_provider=lambda plan_id: _model(),
        renderer=adapter,
        storage=_Storage(),
        canvas_size=512,
    )
    result = service.generate("plan-1")

    assert result["image_url"] == "http://assets.test/floorplans/plan-1/colored-preview.png"
    assert result["canvas"] == {"width": 512, "height": 512}
    assert [r["name"] for r in result["overlay"]["rooms"]] == ["客厅"]
    # the adapter was given the lineart as a no-text control image
    req = adapter.requests[0]
    assert req.control_image_bytes is not None
    assert "不要" in req.prompt and "文字" in req.prompt  # no-text instruction
```

- [ ] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_colored_preview_service.py -v`

- [ ] **Step 3: 实现** — 创建 `apps/api/app/domains/floorplans/colored_preview_service.py`：

```python
from collections.abc import Callable
from typing import Any

from app.core.storage import Storage
from app.domains.floorplans.colored_preview import compute_overlay, render_floorplan_lineart
from app.domains.rendering.control_maps import SpatialModel
from app.integrations.ai_render.base import AiRenderAdapter, AiRenderRequest

COLORED_PREVIEW_PROMPT = (
    "一张彩色俯视室内平面图（彩平图），按参考线稿的房间分隔与墙体布局，"
    "为每个房间铺木地板或瓷砖材质，并摆放合适的家具："
    "客厅放沙发茶几电视柜，卧室放床和衣柜，厨房放橱柜灶台，卫生间放洁具，"
    "现代简约风格，俯视正交视角，整洁清晰。"
    "严格保持参考图中的墙体与房间分隔位置。"
    "不要任何文字、标注、尺寸、数字、水印、图例。"
)


class ColoredPreviewService:
    def __init__(
        self,
        spatial_model_provider: Callable[[str], SpatialModel],
        renderer: AiRenderAdapter,
        storage: Storage,
        canvas_size: int = 1280,
    ) -> None:
        self.spatial_model_provider = spatial_model_provider
        self.renderer = renderer
        self.storage = storage
        self.canvas_size = canvas_size

    def generate(self, plan_id: str) -> dict[str, Any]:
        model = self.spatial_model_provider(plan_id)
        lineart, transform = render_floorplan_lineart(model, self.canvas_size)
        result = self.renderer.render_scene(
            AiRenderRequest(
                job_id=f"colored-{plan_id}",
                scene_id=plan_id,
                room_type="floorplan",
                style_code="modern_minimal",
                prompt=COLORED_PREVIEW_PROMPT,
                control_image_bytes=lineart,
            )
        )
        stored = self.storage.put_bytes(
            f"floorplans/{plan_id}/colored-preview.png",
            result.mime_type,
            result.image_bytes or b"",
        )
        return {
            "image_url": stored.url,
            "canvas": {"width": transform.width, "height": transform.height},
            "overlay": compute_overlay(model, transform),
        }
```

- [ ] **Step 4: 跑测试确认通过** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_colored_preview_service.py -v`

- [ ] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/floorplans/colored_preview_service.py tests/domains/test_colored_preview_service.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/floorplans/colored_preview_service.py apps/api/tests/domains/test_colored_preview_service.py
git commit -m "feat(floorplan): colored-preview service (lineart→wan→store→overlay)"
```

---

## Task 3: 端点 + schema + 接线

**Files:** Modify `app/domains/floorplans/schemas.py`、`app/domains/floorplans/router.py`；Test `tests/api/test_floorplan_routes.py`（或新建）

- [ ] **Step 1: 写失败测试** — 在 `apps/api/tests/api/`（若无 floorplan 路由测试则新建 `test_colored_preview_route.py`）：

```python
from fastapi.testclient import TestClient

from app.main import app


def test_colored_preview_route_returns_payload(monkeypatch) -> None:
    from app.domains.floorplans import router as fp_router

    def _fake_generate(self, plan_id):  # noqa: ANN001
        return {
            "image_url": "http://assets.test/floorplans/p1/colored-preview.png",
            "canvas": {"width": 1280, "height": 1280},
            "overlay": {"rooms": [{"id": "843", "name": "客厅", "area_text": "20.0㎡",
                                   "cx": 100, "cy": 200}], "compass": {"cx": 10, "cy": 20}},
        }

    monkeypatch.setattr(fp_router.ColoredPreviewService, "generate", _fake_generate)
    client = TestClient(app)
    resp = client.post("/api/v1/floorplans/p1/colored-preview")
    assert resp.status_code == 200
    body = resp.json()
    assert body["image_url"].endswith("colored-preview.png")
    assert body["canvas"]["width"] == 1280
    assert body["overlay"]["rooms"][0]["name"] == "客厅"
```

- [ ] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/api/test_colored_preview_route.py -v`（路由不存在 → 404）

- [ ] **Step 3a: 加 schema** — 在 `apps/api/app/domains/floorplans/schemas.py` 末尾追加：

```python
class ColoredPreviewRoomLabel(BaseModel):
    id: str
    name: str
    area_text: str
    cx: int
    cy: int


class ColoredPreviewCompass(BaseModel):
    cx: int
    cy: int


class ColoredPreviewOverlay(BaseModel):
    rooms: list[ColoredPreviewRoomLabel]
    compass: ColoredPreviewCompass


class ColoredPreviewCanvas(BaseModel):
    width: int
    height: int


class ColoredPreviewResponse(BaseModel):
    image_url: str
    canvas: ColoredPreviewCanvas
    overlay: ColoredPreviewOverlay
```

（若 `schemas.py` 顶部未 import `BaseModel`，加 `from pydantic import BaseModel`。）

- [ ] **Step 3b: 加端点** — 在 `apps/api/app/domains/floorplans/router.py`：

顶部 import 区加：
```python
from app.core.storage import build_storage
from app.domains.floorplans.colored_preview_service import ColoredPreviewService
from app.domains.floorplans.schemas import ColoredPreviewResponse
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.integrations.ai_render.base import AiRenderAdapter
from app.workers.tasks import build_ai_renderer
```

在文件末尾追加端点（用 plan_id 经 kujiale 适配器拿结构 → SpatialModel）：
```python
@router.post(
    "/api/v1/floorplans/{plan_id}/colored-preview",
    response_model=ColoredPreviewResponse,
)
def generate_colored_preview(
    plan_id: str,
    adapter: Annotated[KujialeAdapter, Depends(get_kujiale_adapter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ColoredPreviewResponse:
    def spatial_model_provider(pid: str):
        # 与 FloorPlanService.create_snapshots 同一映射（service.py:79-82），直接取属性，无 casing 风险
        mesh = adapter.get_structure_mesh(pid)
        source = {
            "roomInfoList": mesh.roomInfoList,
            "wallProfile": mesh.wallProfile,
            "holeInfoList": mesh.holeInfoList,
            "elementMeshInfoList": mesh.elementMeshInfoList,
        }
        return SpatialModelBuilder().build(source)

    renderer: AiRenderAdapter = build_ai_renderer(settings)
    service = ColoredPreviewService(
        spatial_model_provider=spatial_model_provider,
        renderer=renderer,
        storage=build_storage(settings),
    )
    return ColoredPreviewResponse(**service.generate(plan_id))
```

- [ ] **Step 4: 跑测试确认通过** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/api/test_colored_preview_route.py -v`

- [ ] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/floorplans/schemas.py app/domains/floorplans/router.py tests/api/test_colored_preview_route.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/floorplans/schemas.py apps/api/app/domains/floorplans/router.py apps/api/tests/api/test_colored_preview_route.py
git commit -m "feat(floorplan): add colored-preview endpoint"
```

---

## Task 4: 全量验证 + 真实 E2E

- [ ] **Step 1: 全量 + ruff** — `cd apps/api && uv run pytest -q && uv run ruff check app/domains/floorplans`（Postgres 需在跑 → 起 `docker compose -f infra/docker/docker-compose.local.yml up -d postgres`）。Expected: 全过、ruff 干净。
- [ ] **Step 2: 真实 E2E（手动）** — 起本地服务 + 真实 wan key，`curl -X POST http://127.0.0.1:8001/api/v1/floorplans/kjl-sz-sunshine-a2/colored-preview` → 看返回的 `image_url`（打开是无文字彩平图）+ `overlay` 坐标合理。

## 门槛之后
后端端点跑通后，写 **Stage 3（小程序）计划**：`floorplan-confirm` 加"美化预览"按钮 → 调端点 → 显示图 + 按 overlay 叠加 房间名/面积/指北针（矢量布局保留）。

## Self-Review 记录
- **Spec 覆盖**：线稿(§5)+overlay(§4 v1: 房间名/面积/指北针)+服务+端点(§5)。小程序(Stage 3)延后。
- **类型一致**：`render_floorplan_lineart→(bytes,CanvasTransform)`、`compute_overlay(model,transform)→dict`、`ColoredPreviewService.generate(plan_id)→dict` 在各 Task 一致；端点 `**service.generate()` 喂 `ColoredPreviewResponse`。
- **对齐**：线稿与 overlay 共用同一 `CanvasTransform`，像素空间一致 → 小程序按 canvas 等比叠加即可对齐。
- **复用**：CanvasTransform/RasterCanvas、SpatialModelBuilder、WanxiangImageRenderAdapter、build_storage、build_ai_renderer。
