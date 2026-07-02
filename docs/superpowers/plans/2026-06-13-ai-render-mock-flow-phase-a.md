# AI 渲染管线 Phase A（通义万相文生图）实现计划

> 历史记录：本文中的旧生产路径仅表示当时实施状态；当前生产入口以 `infra/production/` 和生产 runbook 为准。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

状态: 已完成

**Goal:** 让渲染管线用 mock 户型 + 真实通义万相文生图，逐房间产出几何/风格相关的室内效果图并端到端跑通。

**Architecture:** 把 prompt 构建逻辑抽到独立可测的 `RenderPromptBuilder`；新增薄的 `WanxiangImageRenderAdapter`（DashScope 异步：提交→轮询→下载）；用显式 `ai_render_provider` 开关选适配器；pipeline 改为调用 PromptBuilder 并跳过控制图生成。适配器边界 `AiRenderAdapter` Protocol 不变。

**Tech Stack:** Python 3.12、FastAPI、SQLAlchemy、Celery、httpx、pydantic-settings、pytest（httpx.MockTransport + 内存 sqlite）。

**Spec:** `docs/superpowers/specs/2026-06-13-ai-render-mock-flow-design.md`

**所有命令在 `apps/api/` 目录下执行（`testpaths=["tests"]`，用 `uv run pytest`）。**

---

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 修改 | `app/integrations/ai_render/base.py` | `AiRenderRequest` 增加 `prompt`/`negative_prompt` 字段 |
| 新建 | `app/domains/rendering/prompt.py` | `RenderPromptBuilder`：几何+风格 → 中文 prompt/negative |
| 新建 | `tests/domains/test_render_prompt.py` | PromptBuilder 单测 |
| 新建 | `app/integrations/ai_render/wanxiang_images.py` | `WanxiangImageRenderAdapter`（DashScope 异步文生图） |
| 新建 | `tests/integrations/test_wanxiang_image_render.py` | 适配器单测 + 供应商选择测试 |
| 修改 | `app/core/config.py` | 新增 `ai_render_provider` + `wanxiang_*` 设置 |
| 修改 | `app/workers/tasks.py` | `build_ai_renderer` 增加 wanxiang 分支 |
| 修改 | `app/domains/rendering/pipeline.py` | 用 PromptBuilder；跳过控制图生成 |
| 修改 | `tests/workers/test_render_pipeline.py` | 改写控制图测试为「跳过控制图 + 传 prompt」 |
| 修改 | `infra/docker/.env.production.example` | 文档化 wanxiang 环境变量 |
| 修改 | `infra/docker/docker-compose.prod.yml` | api + celery-worker 注入 wanxiang 环境变量 |

**设计说明（相对 spec 的两点细化）：**
- 出图尺寸由**适配器**持有（`wanxiang_image_size`），不放进 `AiRenderRequest`——因为 pipeline 不持有 settings，让适配器拥有 size 更干净。`AiRenderRequest` 只加 `prompt`/`negative_prompt`。
- `RenderPromptBuilder` 自带房间选择逻辑，**不修改** `control_maps.py`，以隔离改动、避免回归 `test_control_maps.py`。

---

## Task 1: 扩展 AiRenderRequest

**Files:**
- Modify: `app/integrations/ai_render/base.py`
- Test: `tests/integrations/test_ai_render_request.py`

- [x] **Step 1: 写失败测试**

创建 `tests/integrations/test_ai_render_request.py`：

```python
from app.integrations.ai_render.base import AiRenderRequest


def test_ai_render_request_defaults_prompt_fields_to_empty() -> None:
    request = AiRenderRequest(
        job_id="job-1", scene_id="scene-1", room_type="主卧", style_code="modern_minimal"
    )
    assert request.prompt == ""
    assert request.negative_prompt == ""


def test_ai_render_request_accepts_prompt_fields() -> None:
    request = AiRenderRequest(
        job_id="job-1",
        scene_id="scene-1",
        room_type="主卧",
        style_code="modern_minimal",
        prompt="为主卧生成效果图。",
        negative_prompt="文字、水印",
    )
    assert request.prompt == "为主卧生成效果图。"
    assert request.negative_prompt == "文字、水印"
```

- [x] **Step 2: 跑测试确认失败**

Run: `cd apps/api && uv run pytest tests/integrations/test_ai_render_request.py -v`
Expected: FAIL（`AiRenderRequest` 无 `prompt` 字段 → TypeError/ValidationError 或断言失败）

- [x] **Step 3: 加字段**

在 `app/integrations/ai_render/base.py` 的 `AiRenderRequest` 中，于 `style_code` 之后、`control_maps` 之前插入两行：

```python
class AiRenderRequest(BaseModel):
    job_id: str
    scene_id: str
    room_type: str
    style_code: str
    prompt: str = ""
    negative_prompt: str = ""
    control_maps: list[AiRenderControlMap] = Field(default_factory=list)
    layout_constraints: list[str] = Field(default_factory=list)
```

- [x] **Step 4: 跑测试确认通过**

Run: `cd apps/api && uv run pytest tests/integrations/test_ai_render_request.py -v`
Expected: PASS（2 passed）

- [x] **Step 5: 提交**

```bash
git add apps/api/app/integrations/ai_render/base.py apps/api/tests/integrations/test_ai_render_request.py
git commit -m "feat(render): add prompt/negative_prompt to AiRenderRequest"
```

---

## Task 2: RenderPromptBuilder

**Files:**
- Create: `app/domains/rendering/prompt.py`
- Test: `tests/domains/test_render_prompt.py`

- [x] **Step 1: 写失败测试**

创建 `tests/domains/test_render_prompt.py`：

```python
from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.prompt import RenderPromptBuilder

STYLE_CONFIG = {
    "style_keywords": ["现代", "简约", "通透"],
    "material_keywords": ["微水泥", "浅色木饰面"],
    "lighting": "明亮自然光",
    "negative_prompt": "杂乱陈设",
}


def _model() -> SpatialModel:
    return SpatialModel(
        rooms=[
            RoomGeometry(
                id="r1",
                name="主卧",
                room_type="master_bedroom",
                area=13.0,
                polygon=[
                    Point2D(0, 0),
                    Point2D(4200, 0),
                    Point2D(4200, 3100),
                    Point2D(0, 3100),
                ],
            )
        ],
        walls=[],
        openings=[
            OpeningGeometry(id="d1", kind="door", points=[Point2D(0, 0), Point2D(900, 0)], host_ids=[]),
            OpeningGeometry(id="w1", kind="window", points=[Point2D(0, 0), Point2D(1500, 0)], host_ids=[]),
        ],
        structural_elements=[],
    )


def test_prompt_includes_geometry_style_and_negative() -> None:
    result = RenderPromptBuilder().build(
        model=_model(),
        room_type="master_bedroom",
        style_name="现代简约",
        style_prompt_config=STYLE_CONFIG,
    )
    assert "效果图" in result.prompt
    assert "现代简约" in result.prompt
    assert "现代" in result.prompt and "简约" in result.prompt
    assert "微水泥" in result.prompt
    assert "明亮自然光" in result.prompt
    assert "4.2" in result.prompt and "3.1" in result.prompt
    assert "13" in result.prompt
    assert "门" in result.prompt and "窗" in result.prompt
    assert "杂乱陈设" in result.negative_prompt
    assert "水印" in result.negative_prompt


def test_prompt_degrades_gracefully_without_geometry_or_style() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="空间 1",
        style_name="温暖原木",
        style_prompt_config=None,
    )
    assert "效果图" in result.prompt
    assert "空间 1" in result.prompt
    assert "温暖原木" in result.prompt
    assert result.negative_prompt  # 仍有通用负向词
```

- [x] **Step 2: 跑测试确认失败**

Run: `cd apps/api && uv run pytest tests/domains/test_render_prompt.py -v`
Expected: FAIL（`app.domains.rendering.prompt` 模块不存在 → ImportError）

- [x] **Step 3: 实现 RenderPromptBuilder**

创建 `app/domains/rendering/prompt.py`：

```python
from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel


@dataclass(frozen=True)
class RenderPrompt:
    prompt: str
    negative_prompt: str


_BASE_NEGATIVES = ["文字", "水印", "人物", "变形", "低质量", "畸变透视"]


class RenderPromptBuilder:
    def build(
        self,
        model: SpatialModel | None,
        room_type: str,
        style_name: str,
        style_prompt_config: dict[str, Any] | None,
    ) -> RenderPrompt:
        config = style_prompt_config or {}
        sentences = [f"为{room_type}生成一张写实室内设计效果图。"]

        style_keywords = "、".join(self._str_list(config.get("style_keywords")))
        style_line = f"风格：{style_name}"
        if style_keywords:
            style_line += f"，关键词：{style_keywords}"
        sentences.append(style_line + "。")

        materials = "、".join(self._str_list(config.get("material_keywords")))
        if materials:
            sentences.append(f"主要材质：{materials}。")
        lighting = config.get("lighting")
        if isinstance(lighting, str) and lighting:
            sentences.append(f"灯光：{lighting}。")

        geometry = self._geometry_sentence(model, room_type)
        if geometry:
            sentences.append(geometry)

        sentences.append(
            "要求：保留合理的房间比例与门窗位置，自然采光，材质统一，"
            "居住感真实，构图整洁，eye-level 透视视角。"
        )

        negatives = list(_BASE_NEGATIVES)
        style_negative = config.get("negative_prompt")
        if isinstance(style_negative, str) and style_negative:
            negatives.append(style_negative)

        return RenderPrompt(prompt="".join(sentences), negative_prompt="、".join(negatives))

    def _geometry_sentence(self, model: SpatialModel | None, room_type: str) -> str:
        if model is None:
            return ""
        room = self._select_room(model.rooms, room_type)
        parts: list[str] = []
        if room is not None:
            footprint = self._footprint(room.polygon)
            if footprint is not None:
                parts.append(f"约{footprint[0]:.1f}m×{footprint[1]:.1f}m")
            if room.area is not None:
                parts.append(f"面积约{room.area:.0f}㎡")
        counts = Counter(opening.kind for opening in model.openings)
        door = counts.get("door", 0)
        window = counts.get("window", 0)
        if door or window:
            parts.append(f"含{door}处门、{window}处窗")
        if not parts:
            return ""
        return "空间信息：" + "，".join(parts) + "。"

    def _select_room(
        self, rooms: list[RoomGeometry], room_type: str
    ) -> RoomGeometry | None:
        if not rooms:
            return None
        target = self._normalize(room_type)
        for room in rooms:
            if self._normalize(room.room_type) == target:
                return room
        return rooms[0]

    def _footprint(self, polygon: list[Point2D]) -> tuple[float, float] | None:
        if not polygon:
            return None
        width = max(point.x for point in polygon) - min(point.x for point in polygon)
        depth = max(point.y for point in polygon) - min(point.y for point in polygon)
        if width <= 0 or depth <= 0:
            return None
        return width / 1000, depth / 1000

    def _str_list(self, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, str) and item]

    def _normalize(self, value: str) -> str:
        return value.replace("_", "").replace(" ", "").casefold()
```

- [x] **Step 4: 跑测试确认通过**

Run: `cd apps/api && uv run pytest tests/domains/test_render_prompt.py -v`
Expected: PASS（2 passed）

- [x] **Step 5: 提交**

```bash
git add apps/api/app/domains/rendering/prompt.py apps/api/tests/domains/test_render_prompt.py
git commit -m "feat(render): add RenderPromptBuilder for geometry+style prompts"
```

---

## Task 3: WanxiangImageRenderAdapter

**Files:**
- Create: `app/integrations/ai_render/wanxiang_images.py`
- Test: `tests/integrations/test_wanxiang_image_render.py`

- [x] **Step 1: 写失败测试**

创建 `tests/integrations/test_wanxiang_image_render.py`：

```python
import json

import httpx
import pytest

from app.integrations.ai_render.base import AiRenderError, AiRenderRequest
from app.integrations.ai_render.wanxiang_images import WanxiangImageRenderAdapter


def test_wanxiang_adapter_submits_polls_and_downloads() -> None:
    captured: list[httpx.Request] = []
    poll_state = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        path = request.url.path
        if path.endswith("/text2image/image-synthesis"):
            return httpx.Response(
                200,
                json={
                    "output": {"task_id": "wx-task-001", "task_status": "PENDING"},
                    "request_id": "req-001",
                },
            )
        if "/tasks/" in path:
            poll_state["count"] += 1
            if poll_state["count"] == 1:
                return httpx.Response(
                    200, json={"output": {"task_id": "wx-task-001", "task_status": "RUNNING"}}
                )
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_id": "wx-task-001",
                        "task_status": "SUCCEEDED",
                        "results": [{"url": "https://assets.test/wanxiang/out.png"}],
                    }
                },
            )
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"wanxiang-image-bytes")

    sleeps: list[float] = []
    adapter = WanxiangImageRenderAdapter(
        api_key="test-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="wanx-test-model",
        size="1280*960",
        poll_interval_seconds=0.01,
        timeout_seconds=1.0,
        sleep=sleeps.append,
    )

    result = adapter.render_scene(
        AiRenderRequest(
            job_id="job-1",
            scene_id="scene-1",
            room_type="主卧",
            style_code="modern_minimal",
            prompt="为主卧生成一张写实室内设计效果图。",
            negative_prompt="文字、水印",
        )
    )

    assert result.image_bytes == b"wanxiang-image-bytes"
    assert result.mime_type == "image/png"
    assert result.width == 1280
    assert result.height == 960
    assert result.provider_request_id == "wx-task-001"

    submit = captured[0]
    assert submit.method == "POST"
    assert submit.url.path.endswith("/api/v1/services/aigc/text2image/image-synthesis")
    assert submit.headers["authorization"] == "Bearer test-key"
    assert submit.headers["x-dashscope-async"] == "enable"
    body = json.loads(submit.content)
    assert body["model"] == "wanx-test-model"
    assert body["input"]["prompt"] == "为主卧生成一张写实室内设计效果图。"
    assert body["input"]["negative_prompt"] == "文字、水印"
    assert body["parameters"]["size"] == "1280*960"

    assert captured[1].method == "GET"
    assert "/tasks/wx-task-001" in captured[1].url.path
    assert str(captured[-1].url) == "https://assets.test/wanxiang/out.png"
    assert sleeps == [0.01]


def test_wanxiang_adapter_raises_on_failed_task() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/image-synthesis"):
            return httpx.Response(
                200, json={"output": {"task_id": "wx-task-002", "task_status": "PENDING"}}
            )
        return httpx.Response(
            200,
            json={
                "output": {
                    "task_id": "wx-task-002",
                    "task_status": "FAILED",
                    "message": "content policy",
                }
            },
        )

    adapter = WanxiangImageRenderAdapter(
        api_key="k",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="m",
        poll_interval_seconds=0.01,
        timeout_seconds=1.0,
        sleep=lambda _seconds: None,
    )

    with pytest.raises(AiRenderError):
        adapter.render_scene(
            AiRenderRequest(job_id="j", scene_id="s", room_type="主卧", style_code="c", prompt="p")
        )
```

- [x] **Step 2: 跑测试确认失败**

Run: `cd apps/api && uv run pytest tests/integrations/test_wanxiang_image_render.py -v`
Expected: FAIL（`wanxiang_images` 模块不存在 → ImportError）

- [x] **Step 3: 实现适配器**

创建 `app/integrations/ai_render/wanxiang_images.py`：

```python
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult

SUBMIT_PATH = "/api/v1/services/aigc/text2image/image-synthesis"
TASK_PATH_PREFIX = "/api/v1/tasks/"


class WanxiangImageRenderAdapter:
    def __init__(
        self,
        api_key: str,
        client: httpx.Client | None = None,
        endpoint: str = "https://dashscope.aliyuncs.com",
        model: str = "",
        size: str = "1280*960",
        poll_interval_seconds: float = 3.0,
        timeout_seconds: float = 120.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.endpoint = endpoint.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout_seconds)
        self.model = model
        self.size = size
        self.poll_interval_seconds = poll_interval_seconds
        self.timeout_seconds = timeout_seconds
        self._sleep = sleep

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        task_id = self._submit_task(request)
        image_url = self._poll_task(task_id)
        image_bytes, mime_type = self._download(image_url)
        width, height = self._parse_size()
        return AiRenderResult(
            image_url=f"wanxiang://images/{task_id}",
            image_bytes=image_bytes,
            mime_type=mime_type,
            width=width,
            height=height,
            provider_request_id=task_id,
        )

    def _submit_task(self, request: AiRenderRequest) -> str:
        prompt = request.prompt or self._fallback_prompt(request)
        response = self.client.post(
            f"{self.endpoint}{SUBMIT_PATH}",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "X-DashScope-Async": "enable",
            },
            json={
                "model": self.model,
                "input": {"prompt": prompt, "negative_prompt": request.negative_prompt},
                "parameters": {"size": self.size, "n": 1},
            },
        )
        if response.status_code >= 400:
            raise AiRenderError(
                f"Wanxiang task submit failed with status {response.status_code}: "
                f"{self._error_message(response)}"
            )
        output = response.json().get("output") or {}
        task_id = output.get("task_id")
        if not task_id:
            raise AiRenderError("Wanxiang task submit response missing task_id")
        return str(task_id)

    def _poll_task(self, task_id: str) -> str:
        attempts = max(1, int(self.timeout_seconds / self.poll_interval_seconds))
        for attempt in range(attempts):
            response = self.client.get(
                f"{self.endpoint}{TASK_PATH_PREFIX}{task_id}",
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            if response.status_code >= 400:
                raise AiRenderError(
                    f"Wanxiang task query failed with status {response.status_code}: "
                    f"{self._error_message(response)}"
                )
            output = response.json().get("output") or {}
            status = output.get("task_status")
            if status == "SUCCEEDED":
                image_url = self._extract_image_url(output)
                if image_url is None:
                    raise AiRenderError("Wanxiang task succeeded but response missing image URL")
                return image_url
            if status == "FAILED":
                raise AiRenderError(f"Wanxiang task failed: {output.get('message') or task_id}")
            if attempt < attempts - 1:
                self._sleep(self.poll_interval_seconds)
        raise AiRenderError(
            f"Wanxiang task did not complete within {self.timeout_seconds}s"
        )

    def _download(self, image_url: str) -> tuple[bytes, str]:
        response = self.client.get(image_url)
        if response.status_code >= 400:
            raise AiRenderError(
                f"Wanxiang image download failed with status {response.status_code}"
            )
        if not response.content:
            raise AiRenderError("Wanxiang image download returned empty content")
        return response.content, response.headers.get("content-type") or "image/png"

    def _extract_image_url(self, output: dict[str, Any]) -> str | None:
        results = output.get("results")
        if not isinstance(results, list) or not results:
            return None
        first = results[0]
        if not isinstance(first, dict):
            return None
        url = first.get("url")
        return url if isinstance(url, str) and url else None

    def _parse_size(self) -> tuple[int, int]:
        if "*" not in self.size:
            return 1024, 1024
        width, height = self.size.split("*", maxsplit=1)
        try:
            return int(width), int(height)
        except ValueError:
            return 1024, 1024

    def _fallback_prompt(self, request: AiRenderRequest) -> str:
        return f"为{request.room_type}生成一张写实室内设计效果图，风格：{request.style_code}。"

    def _error_message(self, response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text
        message = payload.get("message")
        return message if isinstance(message, str) else str(payload)
```

- [x] **Step 4: 跑测试确认通过**

Run: `cd apps/api && uv run pytest tests/integrations/test_wanxiang_image_render.py -v`
Expected: PASS（2 passed）

- [x] **Step 5: 提交**

```bash
git add apps/api/app/integrations/ai_render/wanxiang_images.py apps/api/tests/integrations/test_wanxiang_image_render.py
git commit -m "feat(render): add WanxiangImageRenderAdapter (DashScope async text2image)"
```

---

## Task 4: 配置 + 供应商选择

**Files:**
- Modify: `app/core/config.py`
- Modify: `app/workers/tasks.py`
- Test: `tests/integrations/test_wanxiang_image_render.py`（追加）

- [x] **Step 1: 写失败测试**

在 `tests/integrations/test_wanxiang_image_render.py` 末尾追加：

```python
def test_build_ai_renderer_selects_wanxiang_when_provider_is_wanxiang() -> None:
    from app.core.config import Settings
    from app.workers.tasks import build_ai_renderer

    renderer = build_ai_renderer(
        Settings(
            ai_render_provider="wanxiang",
            wanxiang_api_key="test-wanxiang-key",
            wanxiang_model="wanx-test-model",
        )
    )
    assert isinstance(renderer, WanxiangImageRenderAdapter)


def test_build_ai_renderer_defaults_to_openai_provider() -> None:
    from app.core.config import Settings
    from app.integrations.ai_render.openai_images import OpenAIImagesRenderAdapter
    from app.workers.tasks import build_ai_renderer

    renderer = build_ai_renderer(
        Settings(openai_api_key="test-openai-key", openai_base_url="https://api.openai.com/v1")
    )
    assert isinstance(renderer, OpenAIImagesRenderAdapter)
```

- [x] **Step 2: 跑测试确认失败**

Run: `cd apps/api && uv run pytest tests/integrations/test_wanxiang_image_render.py -k build_ai_renderer -v`
Expected: FAIL（`Settings` 无 `ai_render_provider` → ValidationError）

- [x] **Step 3: 加配置**

在 `app/core/config.py` 的 `openai_request_timeout_seconds` 行之后插入：

```python
    openai_request_timeout_seconds: float = 120.0
    ai_render_provider: Literal["openai", "wanxiang"] = "openai"
    wanxiang_api_key: str | None = None
    wanxiang_endpoint: str = "https://dashscope.aliyuncs.com"
    wanxiang_model: str = ""
    wanxiang_image_size: str = "1280*960"
    wanxiang_poll_interval_seconds: float = 3.0
    wanxiang_request_timeout_seconds: float = 120.0
```

- [x] **Step 4: 改 build_ai_renderer**

在 `app/workers/tasks.py` 顶部 import 区追加：

```python
from app.integrations.ai_render.wanxiang_images import WanxiangImageRenderAdapter
```

把 `build_ai_renderer` 函数体改为（在开头加入 wanxiang 分支，保留原 openai/token_plan 逻辑）：

```python
def build_ai_renderer(settings) -> AiRenderAdapter:
    if settings.ai_render_provider == "wanxiang":
        if not settings.wanxiang_api_key:
            raise RuntimeError("AI_INTERIOR_WANXIANG_API_KEY is required for wanxiang renderer")
        return WanxiangImageRenderAdapter(
            api_key=settings.wanxiang_api_key,
            endpoint=settings.wanxiang_endpoint,
            model=settings.wanxiang_model,
            size=settings.wanxiang_image_size,
            poll_interval_seconds=settings.wanxiang_poll_interval_seconds,
            timeout_seconds=settings.wanxiang_request_timeout_seconds,
        )
    if not settings.openai_api_key:
        raise RuntimeError("AI_INTERIOR_OPENAI_API_KEY is required for openai renderer")
    if is_token_plan_base_url(settings.openai_base_url):
        return TokenPlanImagesRenderAdapter(
            api_key=settings.openai_api_key,
            endpoint_url=TokenPlanImagesRenderAdapter.endpoint_from_compatible_base_url(
                settings.openai_base_url
            ),
            model=settings.openai_image_model,
            size=settings.openai_image_size,
            timeout_seconds=settings.openai_request_timeout_seconds,
        )
    return OpenAIImagesRenderAdapter(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.openai_image_model,
        size=settings.openai_image_size,
        quality=settings.openai_image_quality,
        output_format=settings.openai_image_output_format,
        timeout_seconds=settings.openai_request_timeout_seconds,
    )
```

- [x] **Step 5: 跑测试确认通过**

Run: `cd apps/api && uv run pytest tests/integrations/test_wanxiang_image_render.py tests/integrations/test_token_plan_image_render.py -v`
Expected: PASS（全部通过，包含原 token_plan/openai 选择测试不回归）

- [x] **Step 6: 提交**

```bash
git add apps/api/app/core/config.py apps/api/app/workers/tasks.py apps/api/tests/integrations/test_wanxiang_image_render.py
git commit -m "feat(render): add ai_render_provider switch with wanxiang config"
```

---

## Task 5: pipeline 用 PromptBuilder 并跳过控制图

**Files:**
- Modify: `app/domains/rendering/pipeline.py`
- Test: `tests/workers/test_render_pipeline.py`（改写 1 个测试）

- [x] **Step 1: 改写失败测试**

在 `tests/workers/test_render_pipeline.py` 中，把 `test_render_pipeline_passes_stored_control_maps_to_renderer`（约 365-439 行）整段**替换**为：

```python
def test_render_pipeline_builds_prompt_and_skips_control_maps(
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
                image_url=f"openai://images/{request.scene_id}",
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
                path=path,
                url=f"http://assets.test/{path}",
                content_type=content_type,
                size_bytes=len(data),
            )

        def signed_url(self, path: str, expires_seconds: int) -> str:
            return f"http://assets.test/{path}?expires={expires_seconds}"

    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=CapturingRenderer(),
        storage=RecordingStorage(),
    )

    pipeline.run(job_id)

    assert not any("/control-maps/" in path for path, _, _ in stored_objects)
    assert len(captured_requests) == 2
    for request in captured_requests:
        assert request.control_maps == []
        assert "效果图" in request.prompt
        assert "现代简约" in request.prompt
        assert request.negative_prompt
```

- [x] **Step 2: 跑测试确认失败**

Run: `cd apps/api && uv run pytest tests/workers/test_render_pipeline.py::test_render_pipeline_builds_prompt_and_skips_control_maps -v`
Expected: FAIL（当前 pipeline 仍生成 control-maps 且 `request.prompt` 为空）

- [x] **Step 3: 改 pipeline imports**

在 `app/domains/rendering/pipeline.py` 顶部，把控制图相关 import 收窄，并加入 PromptBuilder。

把：

```python
from app.domains.rendering.control_maps import (
    ControlMapRenderer,
    LayoutConstraintBuilder,
    SpatialModel,
    SpatialModelBuilder,
    store_control_maps,
)
```

改为：

```python
from app.domains.rendering.control_maps import SpatialModel, SpatialModelBuilder
from app.domains.rendering.prompt import RenderPromptBuilder
```

并把：

```python
from app.integrations.ai_render.base import (
    AiRenderAdapter,
    AiRenderControlMap,
    AiRenderError,
    AiRenderRequest,
    AiRenderResult,
)
```

改为（移除未再使用的 `AiRenderControlMap`）：

```python
from app.integrations.ai_render.base import (
    AiRenderAdapter,
    AiRenderError,
    AiRenderRequest,
    AiRenderResult,
)
```

- [x] **Step 4: 改 `_render_scenes`**

把 `_render_scenes` 方法开头的三行：

```python
    def _render_scenes(self, job: db_models.RenderJob) -> None:
        spatial_model = self._prepare_spatial_model(job)
        control_maps = self._prepare_control_maps(job, spatial_model)
        constraint_builder = LayoutConstraintBuilder()
        for scene in sorted(job.scenes, key=lambda render_scene: render_scene.room_type):
```

改为：

```python
    def _render_scenes(self, job: db_models.RenderJob) -> None:
        spatial_model = self._prepare_spatial_model(job)
        prompt_builder = RenderPromptBuilder()
        for scene in sorted(job.scenes, key=lambda render_scene: render_scene.room_type):
```

并把该循环内构造 `AiRenderRequest` 的调用：

```python
                result = self.renderer.render_scene(
                    AiRenderRequest(
                        job_id=job.id,
                        scene_id=scene.id,
                        room_type=scene.room_type,
                        style_code=job.style_template.code,
                        control_maps=control_maps,
                        layout_constraints=(
                            constraint_builder.build(spatial_model, scene.room_type)
                            if spatial_model is not None
                            else []
                        ),
                    )
                )
```

替换为：

```python
                render_prompt = prompt_builder.build(
                    model=spatial_model,
                    room_type=scene.room_type,
                    style_name=job.style_template.name,
                    style_prompt_config=job.style_template.prompt_config,
                )
                result = self.renderer.render_scene(
                    AiRenderRequest(
                        job_id=job.id,
                        scene_id=scene.id,
                        room_type=scene.room_type,
                        style_code=job.style_template.code,
                        prompt=render_prompt.prompt,
                        negative_prompt=render_prompt.negative_prompt,
                    )
                )
```

- [x] **Step 5: 删除 `_prepare_control_maps` 方法**

删除 `app/domains/rendering/pipeline.py` 中整个 `_prepare_control_maps` 方法（`def _prepare_control_maps(self, job, model) -> list[AiRenderControlMap]: ...` 到其 return 结束）。保留 `_prepare_spatial_model` 与 `_structure_snapshot_source`。

- [x] **Step 6: 跑改写后的测试确认通过**

Run: `cd apps/api && uv run pytest tests/workers/test_render_pipeline.py -v`
Expected: PASS（该文件全部通过）

- [x] **Step 7: 提交**

```bash
git add apps/api/app/domains/rendering/pipeline.py apps/api/tests/workers/test_render_pipeline.py
git commit -m "feat(render): pipeline uses PromptBuilder and skips control-map generation"
```

---

## Task 6: 生产环境变量

**Files:**
- Modify: `infra/docker/.env.production.example`
- Modify: `infra/docker/docker-compose.prod.yml`

- [x] **Step 1: 文档化 .env.production.example**

把 `infra/docker/.env.production.example` 的 AI Rendering 段（`# OPENAI_API_KEY=` 等注释）替换为：

```bash
# ── AI Rendering ─────────────────────────────────────────
# AI_RENDER_PROVIDER=wanxiang          # openai | wanxiang
# WANXIANG_API_KEY=                    # 阿里云 DashScope/百炼 API Key
# WANXIANG_ENDPOINT=https://dashscope.aliyuncs.com
# WANXIANG_MODEL=                      # 以 DashScope 控制台实际可用文生图模型为准
# WANXIANG_IMAGE_SIZE=1280*960
# OPENAI_API_KEY=
# OPENAI_BASE_URL=https://api.openai.com/v1
```

- [x] **Step 2: 注入 docker-compose（api + celery-worker）**

在 `infra/docker/docker-compose.prod.yml` 的 **api** 服务 environment 块中，`AI_INTERIOR_KUJIALE_MODE` 行之后插入：

```yaml
      AI_INTERIOR_AI_RENDER_PROVIDER: ${AI_RENDER_PROVIDER:-openai}
      AI_INTERIOR_WANXIANG_API_KEY: ${WANXIANG_API_KEY:-}
      AI_INTERIOR_WANXIANG_ENDPOINT: ${WANXIANG_ENDPOINT:-https://dashscope.aliyuncs.com}
      AI_INTERIOR_WANXIANG_MODEL: ${WANXIANG_MODEL:-}
      AI_INTERIOR_WANXIANG_IMAGE_SIZE: "${WANXIANG_IMAGE_SIZE:-1280*960}"
```

在 **celery-worker** 服务 environment 块中，`AI_INTERIOR_KUJIALE_MODE` 行之后插入同样的 5 行（worker 才是真正跑渲染的进程，必须有这些变量）。

- [x] **Step 3: 校验 compose YAML 合法**

Run: `cd apps/api && uv run python -c "import yaml; yaml.safe_load(open('../../infra/docker/docker-compose.prod.yml')); print('compose YAML ok')"`
Expected: 输出 `compose YAML ok`（无 YAML 解析异常）

- [x] **Step 4: 提交**

```bash
git add infra/docker/.env.production.example infra/docker/docker-compose.prod.yml
git commit -m "chore(deploy): wire wanxiang renderer env vars into compose and env example"
```

---

## Task 7: 全量验证 + 真实端到端

**Files:** 无（验证任务）

- [x] **Step 1: 全量单测 + lint**

Run: `cd apps/api && uv run pytest -q && uv run ruff check .`
Expected: 全部测试 PASS；ruff 无报错（若 ruff 报未用 import，按提示清理后重跑）

- [x] **Step 2: 提交（如有 lint 修复）**

```bash
git add -A && git commit -m "chore(render): lint cleanup for phase A" || echo "nothing to commit"
```

- [x] **Step 3: 真实端到端验收（手动，需真实 DashScope key）**

> 此步需要用户提供的真实凭证与运行中的服务（Postgres/Redis/MinIO），不在自动化范围内。本地或测试服务器执行：

1. 在 `apps/api/.env`（或环境变量）设置：
   - `AI_INTERIOR_AI_RENDER_PROVIDER=wanxiang`
   - `AI_INTERIOR_WANXIANG_API_KEY=<真实 key>`
   - `AI_INTERIOR_WANXIANG_MODEL=<DashScope 控制台确认的文生图模型 id>`
   - 确保对象存储（MinIO）与 `AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL` 已配置。
2. 启动 api + celery-worker + 依赖服务。
3. 通过小程序或 `POST /api/v1/render-jobs`（mock plan，如 `kjl-sz-sunshine-a2`）创建一个渲染任务。
4. 观察 worker 日志：每个场景应打印包含房间尺寸/门窗与风格关键词的 prompt（`worker.render_job.*` 事件）。
5. 验收标准（对照 spec §2）：
   - [x] 每个房间得到一张真实万相出图（非占位）。
   - [x] `RenderAsset.image_url` 为可公开访问的 `https://.../assets/...`。
   - [x] 管理后台 `render-jobs/detail` 展示每房间图。
   - [x] 小程序 `render-result` 展示每房间图。
   - [x] 任务状态正确流转、配额正确扣减。

---

## 完成标准

- Task 1-6 全部测试通过，提交完整。
- Task 7 全量测试 + lint 通过；真实端到端 5 项验收勾选完成。
- 未触碰 `control_maps.py`（`tests/domains/test_control_maps.py` 保持绿色）。
- Phase B（3D + 深度图 ControlNet）留待后续单独 spec/plan。
