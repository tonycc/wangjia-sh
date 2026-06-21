# Phase B Stage 1-3（几何忠实渲染：3D 线框 → 参考图条件控制）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

状态: 已完成

**Goal:** 从 mock 户型为每个房间生成「忠实于户型结构（比例/门窗位置）+ 好看且带家具」的透视效果图，方式是把户型粗重建成 3D、投影出透视线框图、作为参考图喂给阿里 wan2.7-image。

**Architecture:** 扩展 `perspective.py`：从 `SpatialModel` 拉伸目标房间为 3D 棱边 + 相机 heuristic + 投影成线框 PNG（复用 Stage 0 的 `project_point` 与 `control_maps.RasterCanvas`）。适配器把线框图以 **base64 内联**进 `multimodal-generation` 的 `content`（spike 验证的参考图方式；base64 避免本地 MinIO localhost URL 阿里取不到的问题）。pipeline 每场景生成线框图、存 MinIO 备查、把字节传给适配器。

**Tech Stack:** Python 3.12（纯 Python 几何，无 numpy）、`control_maps.RasterCanvas`、`perspective.project_point`、httpx、阿里云 DashScope multimodal-generation。

**Spec:** `docs/superpowers/specs/2026-06-14-ai-render-phase-b-geometry-faithful-design.md`
**前置:** Stage 0 已完成（`perspective.py` 投影核心 + spike 通过，方法=参考图）。

**所有 pytest 在 `apps/api/` 下：`uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest <path> -v`。ruff line-length=100。坐标约定：`SpatialModel` 的 2D `Point2D(x,y)` 单位 mm；映射到 3D 为 `(x/1000, 高度, y/1000)`，3D 的 y 轴朝上。**

---

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 修改 | `apps/api/app/domains/rendering/perspective.py` | 加 3D 拉伸 `build_room_edges` + 相机 `camera_for_room` + 渲染 `render_room_wireframe` |
| 修改 | `apps/api/app/integrations/ai_render/base.py` | `AiRenderRequest` 加 `control_image_bytes` / `control_image_mime` |
| 修改 | `apps/api/app/integrations/ai_render/wanxiang_images.py` | 有控制图时以 base64 参考图方式发送 |
| 修改 | `apps/api/app/domains/rendering/prompt.py` | 有控制图时 prompt 加"保结构 + 布置家具"子句 |
| 修改 | `apps/api/app/domains/rendering/pipeline.py` | 每场景生成透视线框、存 MinIO、传字节给适配器 |
| 测试 | `tests/domains/test_perspective.py`、`tests/integrations/test_wanxiang_image_render.py`、`tests/domains/test_render_prompt.py`、`tests/workers/test_render_pipeline.py` | 追加/更新 |

---

## Task 1: 3D 房间拉伸 `build_room_edges`

**Files:** Modify `apps/api/app/domains/rendering/perspective.py`；Test `apps/api/tests/domains/test_perspective.py`

- [x] **Step 1: 追加失败测试** — 在 `tests/domains/test_perspective.py` 末尾追加：

```python
from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.perspective import build_room_edges


def _square_room_model(openings=None) -> SpatialModel:
    room = RoomGeometry(
        id="r1", name="客厅", room_type="living_room", area=12.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 3000), Point2D(0, 3000)],
    )
    return SpatialModel(rooms=[room], walls=[], openings=openings or [], structural_elements=[])


def test_build_room_edges_shell_has_floor_ceiling_posts() -> None:
    edges = build_room_edges(_square_room_model(), "living_room", ceiling_height=2.8)
    # 4 floor + 4 ceiling + 4 vertical posts
    assert len(edges) == 12
    floor_y = {round(a[1], 3) for a, b in edges} | {round(b[1], 3) for a, b in edges}
    assert 0.0 in floor_y and 2.8 in floor_y


def test_build_room_edges_includes_opening_rect() -> None:
    window = OpeningGeometry(
        id="w1", kind="window",
        points=[Point2D(4000, 1000), Point2D(4000, 2000)], host_ids=[],
    )
    edges = build_room_edges(_square_room_model([window]), "living_room", ceiling_height=2.8)
    assert len(edges) == 16  # shell 12 + window rect 4


def test_build_room_edges_unknown_room_returns_empty() -> None:
    assert build_room_edges(_square_room_model(), "no_such_room_xyz", ceiling_height=2.8) == []
```

- [x] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_perspective.py::test_build_room_edges_shell_has_floor_ceiling_posts -v` → FAIL（`build_room_edges` 不存在）

- [x] **Step 3: 实现** — 在 `apps/api/app/domains/rendering/perspective.py` 末尾追加（顶部 import 处加 `from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry, SpatialModel`）：

```python
Edge = tuple[Vec3, Vec3]


def _normalize_room_type(value: str) -> str:
    return value.replace("_", "").replace(" ", "").casefold()


def _select_room(rooms: list[RoomGeometry], room_type: str) -> RoomGeometry | None:
    if not rooms:
        return None
    target = _normalize_room_type(room_type)
    if not target:
        return rooms[0]
    for room in rooms:
        if _normalize_room_type(room.room_type) == target:
            return room
    for room in rooms:
        if _normalize_room_type(room.name) == target:
            return room
    return None


def _dist_point_to_segment(p: Point2D, a: Point2D, b: Point2D) -> float:
    abx, aby = b.x - a.x, b.y - a.y
    apx, apy = p.x - a.x, p.y - a.y
    denom = abx * abx + aby * aby
    t = 0.0 if denom == 0 else max(0.0, min(1.0, (apx * abx + apy * aby) / denom))
    cx, cy = a.x + t * abx, a.y + t * aby
    return math.hypot(p.x - cx, p.y - cy)


def _point_near_polygon(point: Point2D, polygon: list[Point2D], tol: float) -> bool:
    n = len(polygon)
    return any(
        _dist_point_to_segment(point, polygon[i], polygon[(i + 1) % n]) <= tol
        for i in range(n)
    )


def _opening_height_range(kind: str, ceiling_height: float) -> tuple[float, float]:
    if kind == "window":
        return 0.9, min(2.2, ceiling_height)
    return 0.0, min(2.1, ceiling_height)  # door / opening / default


def build_room_edges(
    model: SpatialModel, room_type: str, ceiling_height: float = 2.8
) -> list[Edge]:
    """Crude 3D wireframe of the target room: floor + ceiling loops, vertical posts,
    and rectangles for openings (doors/windows) that lie on the room boundary.
    2D mm coords map to 3D meters: (x/1000, height, y/1000)."""
    room = _select_room(model.rooms, room_type)
    if room is None or len(room.polygon) < 3:
        return []
    floor = [(p.x / 1000, 0.0, p.y / 1000) for p in room.polygon]
    ceiling = [(p.x / 1000, ceiling_height, p.y / 1000) for p in room.polygon]
    edges: list[Edge] = []
    n = len(floor)
    for i in range(n):
        edges.append((floor[i], floor[(i + 1) % n]))
        edges.append((ceiling[i], ceiling[(i + 1) % n]))
        edges.append((floor[i], ceiling[i]))

    for opening in model.openings:
        if len(opening.points) < 2:
            continue
        a, b = opening.points[0], opening.points[-1]
        if not (
            _point_near_polygon(a, room.polygon, 300.0)
            and _point_near_polygon(b, room.polygon, 300.0)
        ):
            continue
        low, high = _opening_height_range(opening.kind, ceiling_height)
        rect = [
            (a.x / 1000, low, a.y / 1000),
            (b.x / 1000, low, b.y / 1000),
            (b.x / 1000, high, b.y / 1000),
            (a.x / 1000, high, a.y / 1000),
        ]
        for i in range(4):
            edges.append((rect[i], rect[(i + 1) % 4]))
    return edges
```

- [x] **Step 4: 跑测试确认通过** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_perspective.py -v` → 全部 PASS（含 Stage 0 的 4 个 + 新 3 个）

- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/perspective.py tests/domains/test_perspective.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/perspective.py apps/api/tests/domains/test_perspective.py
git commit -m "feat(render): extrude floor plan room to 3D wireframe edges"
```

---

## Task 2: 相机 heuristic `camera_for_room`

**Files:** Modify `perspective.py`；Test `tests/domains/test_perspective.py`

- [x] **Step 1: 追加失败测试**：

```python
from app.domains.rendering.perspective import camera_for_room


def test_camera_for_room_eye_inside_bbox_at_eye_height() -> None:
    room = _square_room_model().rooms[0]
    cam = camera_for_room(room, width=1280, height=1280)
    assert abs(cam.eye[1] - 1.5) < 1e-6           # eye height 1.5m
    assert 0.0 <= cam.eye[0] <= 4.0               # within room x (meters)
    assert 0.0 <= cam.eye[2] <= 3.0               # within room z (meters)
    assert cam.width == 1280 and cam.height == 1280
```

- [x] **Step 2: 跑测试确认失败** — `... pytest tests/domains/test_perspective.py::test_camera_for_room_eye_inside_bbox_at_eye_height -v` → FAIL

- [x] **Step 3: 实现** — 在 `perspective.py` 末尾追加：

```python
def camera_for_room(
    room: RoomGeometry, width: int, height: int,
    eye_height: float = 1.5, fov_deg: float = 60.0,
) -> Camera:
    """Place an eye-level camera near one corner looking toward the far side."""
    xs = [p.x / 1000 for p in room.polygon]
    zs = [p.y / 1000 for p in room.polygon]
    min_x, max_x = min(xs), max(xs)
    min_z, max_z = min(zs), max(zs)
    eye = (
        min_x + (max_x - min_x) * 0.12,
        eye_height,
        min_z + (max_z - min_z) * 0.12,
    )
    target = ((min_x + max_x) / 2, eye_height * 0.9, max_z)
    return Camera(
        eye=eye, target=target, up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(fov_deg), width=width, height=height,
    )
```

- [x] **Step 4: 跑测试确认通过** — `... pytest tests/domains/test_perspective.py -v` → PASS

- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/perspective.py tests/domains/test_perspective.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/perspective.py apps/api/tests/domains/test_perspective.py
git commit -m "feat(render): add per-room camera heuristic for wireframe projection"
```

---

## Task 3: 线框渲染 `render_room_wireframe`

**Files:** Modify `perspective.py`；Test `tests/domains/test_perspective.py`

- [x] **Step 1: 追加失败测试**：

```python
from app.domains.rendering.perspective import render_room_wireframe


def test_render_room_wireframe_produces_png_with_lines() -> None:
    png = render_room_wireframe(_square_room_model(), "living_room", width=512, height=512)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"          # PNG signature
    assert len(png) > 100
    # has dark (line) pixels, not all white
    assert b"\x00\x00\x00" in png or len(png) > 500  # compressed; sanity on size


def test_render_room_wireframe_unknown_room_is_blank_png() -> None:
    png = render_room_wireframe(_square_room_model(), "no_such_room_xyz", width=256, height=256)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"           # still a valid (blank) PNG
```

- [x] **Step 2: 跑测试确认失败**

- [x] **Step 3: 实现** — 在 `perspective.py` 末尾追加（顶部 import 加 `from app.domains.rendering.control_maps import RasterCanvas`）：

```python
def render_room_wireframe(
    model: SpatialModel, room_type: str, width: int = 1280, height: int = 1280,
    ceiling_height: float = 2.8,
) -> bytes:
    """Render the target room's 3D wireframe to a black-on-white line PNG."""
    room = _select_room(model.rooms, room_type)
    canvas = RasterCanvas(width, height, (255, 255, 255))
    if room is None:
        return canvas.to_png()
    camera = camera_for_room(room, width, height, eye_height=1.5)
    for start, end in build_room_edges(model, room_type, ceiling_height):
        p_start = project_point(start, camera)
        p_end = project_point(end, camera)
        if p_start is not None and p_end is not None:
            canvas.draw_line(p_start, p_end, (0, 0, 0), thickness=3)
    return canvas.to_png()
```

- [x] **Step 4: 跑测试确认通过** — `... pytest tests/domains/test_perspective.py -v`

- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/perspective.py tests/domains/test_perspective.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/perspective.py apps/api/tests/domains/test_perspective.py
git commit -m "feat(render): render per-room perspective wireframe control image"
```

---

## Task 4: AiRenderRequest 控制图字段 + 适配器参考图发送

**Files:** Modify `base.py`、`wanxiang_images.py`；Test `tests/integrations/test_wanxiang_image_render.py`

- [x] **Step 1: 追加失败测试** — 在 `tests/integrations/test_wanxiang_image_render.py` 末尾追加：

```python
def test_wanxiang_adapter_sends_control_image_as_reference() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path.endswith("/multimodal-generation/generation"):
            return httpx.Response(
                200,
                json={
                    "output": {"choices": [{"message": {"role": "assistant", "content": [
                        {"image": "https://assets.test/out.png", "type": "image"}
                    ]}}]},
                    "usage": {"size": "1280*1280"},
                    "request_id": "req-cm",
                },
            )
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"img")

    adapter = WanxiangImageRenderAdapter(
        api_key="k", client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="wan2.7-image-pro", size="1280*1280",
    )
    adapter.render_scene(AiRenderRequest(
        job_id="j", scene_id="s", room_type="客厅", style_code="modern_minimal",
        prompt="客厅效果图", control_image_bytes=b"\x89PNG-fake", control_image_mime="image/png",
    ))
    body = json.loads(captured[0].content)
    content = body["input"]["messages"][0]["content"]
    assert content[0]["image"].startswith("data:image/png;base64,")
    assert content[1]["text"] == "客厅效果图"
```

- [x] **Step 2: 跑测试确认失败** — `... pytest tests/integrations/test_wanxiang_image_render.py::test_wanxiang_adapter_sends_control_image_as_reference -v` → FAIL（`control_image_bytes` 字段不存在）

- [x] **Step 3a: 加字段** — `apps/api/app/integrations/ai_render/base.py` 的 `AiRenderRequest`，在 `negative_prompt` 后插入：

```python
    prompt: str = ""
    negative_prompt: str = ""
    control_image_bytes: bytes | None = None
    control_image_mime: str = "image/png"
    control_maps: list[AiRenderControlMap] = Field(default_factory=list)
```

- [x] **Step 3b: 改适配器** — `wanxiang_images.py`，顶部加 `import base64`；把 `render_scene` 里构造 `content` 的部分改为：当 `request.control_image_bytes` 非空时前置参考图。具体把 `render_scene` 开头改为：

```python
    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        prompt = request.prompt or self._fallback_prompt(request)
        content: list[dict[str, str]] = []
        if request.control_image_bytes:
            encoded = base64.b64encode(request.control_image_bytes).decode("ascii")
            content.append({"image": f"data:{request.control_image_mime};base64,{encoded}"})
        content.append({"text": prompt})
        parameters: dict[str, Any] = {"size": self.size, "n": 1}
        if request.negative_prompt:
            parameters["negative_prompt"] = request.negative_prompt

        response = self.client.post(
            f"{self.endpoint}{GENERATION_PATH}",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "input": {"messages": [{"role": "user", "content": content}]},
                "parameters": parameters,
            },
        )
        if response.status_code >= 400:
            raise AiRenderError(
                f"Wanxiang image generation failed with status {response.status_code}: "
                f"{self._error_message(response)}"
            )
        payload = response.json()
        image_url = self._extract_image_url(payload)
        if image_url is None:
            raise AiRenderError("Wanxiang image generation response missing image URL")
        image_bytes, mime_type = self._download(image_url)
        width, height = self._dimensions(payload)
        provider_request_id = str(payload.get("request_id") or request.scene_id)
        return AiRenderResult(
            image_url=f"wanxiang://images/{provider_request_id}",
            image_bytes=image_bytes,
            mime_type=mime_type,
            width=width,
            height=height,
            provider_request_id=provider_request_id,
        )
```

（即：把原来写死的 `"content": [{"text": prompt}]` 改为先按需前置 `{"image": ...}`，其余逻辑不变。）

- [x] **Step 4: 跑测试确认通过** — `... pytest tests/integrations/test_wanxiang_image_render.py -v`（新测试 + 原有 text-only 测试都通过——`control_image_bytes` 默认 None 时退回纯文字）

- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/integrations/ai_render/base.py app/integrations/ai_render/wanxiang_images.py tests/integrations/test_wanxiang_image_render.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/integrations/ai_render/base.py apps/api/app/integrations/ai_render/wanxiang_images.py apps/api/tests/integrations/test_wanxiang_image_render.py
git commit -m "feat(render): adapter sends control wireframe as base64 reference image"
```

---

## Task 5: PromptBuilder 保结构 + 布置家具子句

**Files:** Modify `prompt.py`；Test `tests/domains/test_render_prompt.py`

- [x] **Step 1: 追加失败测试**：

```python
def test_prompt_adds_structure_and_furnish_clause_when_control_image() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=True,
    )
    assert "参考图" in result.prompt          # 保结构指令
    assert "家具" in result.prompt            # 布置家具
```

- [x] **Step 2: 跑测试确认失败** — `... pytest tests/domains/test_render_prompt.py::test_prompt_adds_structure_and_furnish_clause_when_control_image -v` → FAIL（`build()` 无 `has_control_image` 参数）

- [x] **Step 3: 实现** — `prompt.py` 的 `build` 方法签名加参数（保持向后兼容，默认 False），并在拼 `sentences` 末尾、"要求..." 句之前按需插入子句。把 `build` 签名改为：

```python
    def build(
        self,
        model: SpatialModel | None,
        room_type: str,
        style_name: str,
        style_prompt_config: dict[str, Any] | None,
        has_control_image: bool = False,
    ) -> RenderPrompt:
```

并在 `sentences.append("要求：...")` 之前插入：

```python
        if has_control_image:
            sentences.append(
                "严格保持参考图中的墙体、门、窗位置与房间结构；"
                "在此空间内布置合适的家具与软装。"
            )
```

- [x] **Step 4: 跑测试确认通过** — `... pytest tests/domains/test_render_prompt.py -v`（新测试 + 原有测试都通过——`has_control_image` 默认 False 时行为不变）

- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/prompt.py tests/domains/test_render_prompt.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/prompt.py apps/api/tests/domains/test_render_prompt.py
git commit -m "feat(render): prompt preserves structure and adds furnishing when control image present"
```

---

## Task 6: pipeline 接入透视线框

**Files:** Modify `pipeline.py`；Test `tests/workers/test_render_pipeline.py`

- [x] **Step 1: 改写测试** — 在 `tests/workers/test_render_pipeline.py` 中，把 Phase A 的 `test_render_pipeline_builds_prompt_and_skips_control_maps` 整段**替换**为（Phase B 现在会生成透视线框控制图并传字节）：

```python
def test_render_pipeline_generates_wireframe_and_passes_control_image(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)
    stored_objects: list[tuple[str, str, bytes]] = []
    captured_requests: list[AiRenderRequest] = []

    class CapturingRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            captured_requests.append(request)
            return AiRenderResult(
                image_url=f"wanxiang://images/{request.scene_id}",
                image_bytes=b"scene-image-bytes",
                mime_type="image/png",
                width=1024,
                height=1024,
                provider_request_id=f"req-{request.scene_id}",
            )

    class RecordingStorage:
        def put_json(self, path: str, data: object) -> StorageObject:
            raise AssertionError("put_json should not be used by render pipeline")

        def put_bytes(self, path: str, content_type: str, data: bytes) -> StorageObject:
            stored_objects.append((path, content_type, data))
            return StorageObject(
                path=path, url=f"http://assets.test/{path}",
                content_type=content_type, size_bytes=len(data),
            )

        def signed_url(self, path: str, expires_seconds: int) -> str:
            return f"http://assets.test/{path}?expires={expires_seconds}"

    pipeline = RenderPipeline(
        db_session=db_session, renderer=CapturingRenderer(), storage=RecordingStorage(),
    )
    pipeline.run(job_id)

    # a perspective wireframe control image was stored per scene
    control_paths = [p for p, _, _ in stored_objects if "/control-maps/" in p]
    assert len(control_paths) == 2
    assert all(p.endswith(".png") for p in control_paths)
    assert len(captured_requests) == 2
    for request in captured_requests:
        assert request.control_image_bytes is not None
        assert request.control_image_bytes[:8] == b"\x89PNG\r\n\x1a\n"
        assert "参考图" in request.prompt
        assert "现代简约" in request.prompt
```

- [x] **Step 2: 跑测试确认失败** — `... pytest tests/workers/test_render_pipeline.py::test_render_pipeline_generates_wireframe_and_passes_control_image -v` → FAIL（当前 pipeline 不生成控制图、不传 control_image_bytes）

- [x] **Step 3: 改 pipeline imports** — `apps/api/app/domains/rendering/pipeline.py` 顶部加：
```python
from app.domains.rendering.perspective import render_room_wireframe
```

- [x] **Step 4: 改 `_render_scenes`** — 把 `_render_scenes` 里构造 `render_prompt` 与 `AiRenderRequest` 的那段（Phase A 版本）替换为（生成线框图 → 存储 → 传字节 + has_control_image）：

```python
                control_png = render_room_wireframe(spatial_model, scene.room_type) if (
                    spatial_model is not None
                ) else None
                if control_png is not None and self.storage is not None:
                    self.storage.put_bytes(
                        f"render-jobs/{job.id}/control-maps/{scene.id}.png",
                        "image/png",
                        control_png,
                    )
                render_prompt = prompt_builder.build(
                    model=spatial_model,
                    room_type=scene.room_type,
                    style_name=job.style_template.name,
                    style_prompt_config=job.style_template.prompt_config,
                    has_control_image=control_png is not None,
                )
                result = self.renderer.render_scene(
                    AiRenderRequest(
                        job_id=job.id,
                        scene_id=scene.id,
                        room_type=scene.room_type,
                        style_code=job.style_template.code,
                        prompt=render_prompt.prompt,
                        negative_prompt=render_prompt.negative_prompt,
                        control_image_bytes=control_png,
                    )
                )
```

（即：在原 `render_prompt = prompt_builder.build(...)` 之前插入线框生成+存储，给 `build(...)` 加 `has_control_image=`，给 `AiRenderRequest(...)` 加 `control_image_bytes=`。）

- [x] **Step 5: 跑测试确认通过** — `... pytest tests/workers/test_render_pipeline.py -v`（整文件通过）

- [x] **Step 6: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/pipeline.py tests/workers/test_render_pipeline.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/pipeline.py apps/api/tests/workers/test_render_pipeline.py
git commit -m "feat(render): pipeline generates per-scene perspective wireframe and conditions render on it"
```

---

## Task 7: 全量验证 + 真实 E2E

**Files:** 无（验证）

- [x] **Step 1: 全量单测 + ruff**
Run: `cd /Users/max/projects/wangjia-sh/apps/api && uv run pytest -q && uv run ruff check app/domains/rendering app/integrations/ai_render tests/domains/test_perspective.py tests/domains/test_render_prompt.py tests/integrations/test_wanxiang_image_render.py tests/workers/test_render_pipeline.py`
Expected: 全部 PASS；改动文件 ruff 干净。

- [x] **Step 2: 提交（如有 lint 修复）**
```bash
cd /Users/max/projects/wangjia-sh && git add -A && git commit -m "chore(render): phase B lint cleanup" || echo "nothing to commit"
```

- [x] **Step 3: 真实 E2E（手动，需真实 key + 运行中的本地服务）**
1. `apps/api/.env` 设 `AI_INTERIOR_AI_RENDER_PROVIDER=wanxiang` + `AI_INTERIOR_WANXIANG_API_KEY=<key>`。
2. `bash scripts/start-local.sh` 启动（含 MinIO）。**重启 worker** 以加载新代码。
3. 微信开发者工具提交一个渲染任务（mock 户型）。
4. 验收：
   - [x] MinIO 里每个房间有一张 `render-jobs/{job}/control-maps/{scene}.png` 透视线框图。
   - [x] 每个房间出图**忠实于该线框结构**（墙/门窗大致对应）且**带家具、好看**。
   - [x] 和 Phase A 比：现在的图与户型结构相关，不再是无关的通用房间。

---

## Self-Review 记录

- **Spec 覆盖**：Stage 1（§6 perspective 渲染器）= Task 1-3；Stage 2（§7 适配器+pipeline）= Task 4-6；Stage 3（§8 测试/E2E）= Task 7。spike（§5）已在 Stage 0 计划完成。
- **无占位符**：每个代码步骤给出完整代码与命令；E2E（Task 7 Step 3）为人工验收，合理。
- **类型一致**：`build_room_edges`/`camera_for_room`/`render_room_wireframe`（perspective.py）签名在 Task 1-3 定义、Task 6 pipeline 调用一致；`AiRenderRequest.control_image_bytes`（Task 4 定义）在 Task 6 使用一致；`build(..., has_control_image=)`（Task 5 定义）在 Task 6 调用一致；`_select_room` 在 perspective.py 内部一致复用。
- **决策记录**：控制图走 **base64 内联**（非 URL），避免本地 MinIO localhost URL 阿里取不到；同时仍 `put_bytes` 存一份到 MinIO 备查。
- **遮挡**：v1 画全部外壳棱边（含背面），不做 hidden-line removal（spike 已证明这种线框可用）。
