# 户型彩平图（修正版）：替换 layout-confirm 布局图 + 风格化

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [x]`).

状态: 已完成

**Goal:** 把 `layout-confirm`（"户型布局"）页当前那张**假的矢量家具布局图**替换成**真正 AI 生成的、跟随所选风格的无文字彩平图**（带房间名/面积/指北针叠加）；保留 换风格/空间/商品/渲染 工具栏。

**Architecture（修正自原 Stage 3）:** 用户澄清——彩平图是**替换** `layout-confirm` 的布局视图，**不是**在 `floorplan-confirm`（户型图）加一个标签页（那个错误改动已 revert）。彩平图为该页**唯一主视图**（去掉 2D/3D 切换与 webgl）。因 `layout-confirm` 在选完风格之后，彩平图须**风格化**：后端按 `style_template_id` 解析 `StyleTemplate`（复用渲染同款 `prompt_config`），把风格关键词/材质/灯光织入彩平图 prompt。

**Tech Stack:** FastAPI + 既有 `ColoredPreviewService`/`StyleTemplate`/`StyleTemplateService`；小程序 TS（gate=typecheck/lint/validate:ui/validate:project + DevTools 人工）。

**复用既成（已在本分支）:** `colored_preview.py`（线稿+overlay）、`ColoredPreviewService`、`generateColoredPreview` 客户端、wan 适配器。spike 已验证 AI 彩平图路子。

**命令:** 后端 `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest <p> -v`；小程序在 `apps/wechat-miniapp/` 下 `npm run typecheck|lint|validate:ui|validate:project`。

---

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 修改 | `app/domains/floorplans/colored_preview_service.py` | `generate(plan_id, style_name, style_prompt_config)`：风格化 prompt |
| 修改 | `app/domains/floorplans/schemas.py` | `ColoredPreviewRequest{style_template_id}` |
| 修改 | `app/domains/floorplans/router.py` | 端点收 body、用 db 解析 StyleTemplate → 传 name+config |
| 修改 | `miniprogram/services/api.ts` | `generateColoredPreview(planId, styleTemplateId)` 带 body |
| 修改 | `miniprogram/pages/layout-confirm/index.ts` | colored 状态 + `loadColoredPreview` + onShow 换风格重生成 |
| 修改 | `miniprogram/pages/layout-confirm/index.wxml` | 去 2D/3D，换上彩平图视图+叠加 |
| 修改 | `miniprogram/pages/layout-confirm/index.wxss` | 彩平图样式 |
| 修改 | `apps/wechat-miniapp/scripts/validate-ui-contract.mjs` | layout-confirm 契约去 webgl、加彩平图 |

---

## Task B1：服务风格化

**Files:** `colored_preview_service.py`；Test `tests/domains/test_colored_preview_service.py`

- [x] **Step 1: 改测试** — 把 `tests/domains/test_colored_preview_service.py` 里 `service.generate("plan-1")` 调用改为带风格参数，并断言 prompt 含风格：

```python
    result = service.generate(
        "plan-1",
        style_name="侘寂原木",
        style_prompt_config={"style_keywords": ["原木", "侘寂"], "material_keywords": ["木饰面"]},
    )
    ...
    req = adapter.requests[0]
    assert req.control_image_bytes is not None
    assert "不要" in req.prompt and "文字" in req.prompt
    assert "侘寂原木" in req.prompt
    assert "原木" in req.prompt and "木饰面" in req.prompt
```

- [x] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_colored_preview_service.py -v`（generate 签名不符）

- [x] **Step 3: 实现** — 在 `colored_preview_service.py`：删掉常量 `COLORED_PREVIEW_PROMPT`，加 prompt 构造函数并改签名：

```python
def build_colored_prompt(style_name: str, style_prompt_config: dict[str, Any] | None) -> str:
    config = style_prompt_config or {}
    style_keywords = "、".join(str(k) for k in (config.get("style_keywords") or []))
    materials = "、".join(str(m) for m in (config.get("material_keywords") or []))
    lighting = config.get("lighting")
    sentences = [
        "一张彩色俯视室内平面图（彩平图），按参考线稿的房间分隔与墙体布局，"
        "为每个房间铺地面材质并摆放合适的家具。",
        f"装修风格：{style_name}。",
    ]
    if style_keywords:
        sentences.append(f"风格关键词：{style_keywords}。")
    if materials:
        sentences.append(f"主要材质：{materials}。")
    if lighting:
        sentences.append(f"灯光：{lighting}。")
    sentences.append("客厅放沙发茶几电视柜，卧室放床和衣柜，厨房放橱柜灶台，卫生间放洁具。")
    sentences.append("俯视正交视角，整洁清晰。严格保持参考图中的墙体与房间分隔位置。")
    sentences.append("不要任何文字、标注、尺寸、数字、水印、图例。")
    return "".join(sentences)
```

改 `generate`：
```python
    def generate(
        self,
        plan_id: str,
        style_name: str,
        style_prompt_config: dict[str, Any] | None,
    ) -> dict[str, Any]:
        model = self.spatial_model_provider(plan_id)
        lineart, transform = render_floorplan_lineart(model, self.canvas_size)
        result = self.renderer.render_scene(
            AiRenderRequest(
                job_id=f"colored-{plan_id}",
                scene_id=plan_id,
                room_type="floorplan",
                style_code="colored_preview",
                prompt=build_colored_prompt(style_name, style_prompt_config),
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

- [x] **Step 4: 跑测试确认通过** — 同 Step 2 命令。
- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/floorplans/colored_preview_service.py tests/domains/test_colored_preview_service.py
cd /Users/max/projects/wangjia-sh && git add apps/api/app/domains/floorplans/colored_preview_service.py apps/api/tests/domains/test_colored_preview_service.py && git commit -m "feat(floorplan): style-aware colored-preview prompt"
```

---

## Task B2：端点解析风格

**Files:** `schemas.py`、`router.py`；Test `tests/api/test_colored_preview_route.py`

- [x] **Step 1: 改路由测试** — body 带 style + 仍 monkeypatch generate（签名变 3 参）：

```python
    def _fake_generate(self, plan_id, style_name, style_prompt_config):  # noqa: ANN001
        return {
            "image_url": "http://assets.test/floorplans/p1/colored-preview.png",
            "canvas": {"width": 1280, "height": 1280},
            "overlay": {"rooms": [{"id": "843", "name": "客厅", "area_text": "20.0㎡",
                                   "cx": 100, "cy": 200}], "compass": {"cx": 10, "cy": 20}},
        }

    monkeypatch.setattr(fp_router.ColoredPreviewService, "generate", _fake_generate)
    client = TestClient(app)
    resp = client.post("/api/v1/floorplans/p1/colored-preview", json={"style_template_id": "missing-id"})
    assert resp.status_code == 200
```
（保留原有 body 断言。）

- [x] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/api/test_colored_preview_route.py -v`

- [x] **Step 3a: schema** — 在 `schemas.py` 加（`ColoredPreviewResponse` 旁）：
```python
class ColoredPreviewRequest(BaseModel):
    style_template_id: str
```

- [x] **Step 3b: 端点** — `router.py`：import 区加
```python
from app.db.session import get_db_session
from app.domains.floorplans.schemas import ColoredPreviewRequest
from app.domains.styles.seed import seed_default_style_templates
from sqlalchemy.orm import Session
from app.db import models as db_models
```
（`ColoredPreviewResponse` 已在 import；`Session` 若已导入则免。）把端点改为：
```python
@router.post(
    "/api/v1/floorplans/{plan_id}/colored-preview",
    response_model=ColoredPreviewResponse,
)
def generate_colored_preview(
    plan_id: str,
    request: ColoredPreviewRequest,
    adapter: Annotated[KujialeAdapter, Depends(get_kujiale_adapter)],
    settings: Annotated[Settings, Depends(get_settings)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> ColoredPreviewResponse:
    from app.workers.tasks import build_ai_renderer

    seed_default_style_templates(db_session)
    style = db_session.get(db_models.StyleTemplate, request.style_template_id)
    style_name = style.name if style else "现代简约"
    style_prompt_config = style.prompt_config if style else {}

    def spatial_model_provider(pid: str):
        mesh = adapter.get_structure_mesh(pid)
        source = {
            "roomInfoList": mesh.roomInfoList,
            "wallProfile": mesh.wallProfile,
            "holeInfoList": mesh.holeInfoList,
            "elementMeshInfoList": mesh.elementMeshInfoList,
        }
        return SpatialModelBuilder().build(source)

    service = ColoredPreviewService(
        spatial_model_provider=spatial_model_provider,
        renderer=build_ai_renderer(settings),
        storage=build_storage(settings),
    )
    try:
        payload = service.generate(plan_id, style_name, style_prompt_config)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    return ColoredPreviewResponse(**payload)
```

- [x] **Step 4: 跑测试确认通过** — 同 Step 2。
- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/floorplans/schemas.py app/domains/floorplans/router.py tests/api/test_colored_preview_route.py
cd /Users/max/projects/wangjia-sh && git add apps/api/app/domains/floorplans/schemas.py apps/api/app/domains/floorplans/router.py apps/api/tests/api/test_colored_preview_route.py && git commit -m "feat(floorplan): colored-preview endpoint resolves style"
```

---

## Task M1：客户端带 style

**Files:** `miniprogram/services/api.ts`

- [x] **Step 1: 改 generateColoredPreview** —
```ts
export function generateColoredPreview(
  planId: string,
  styleTemplateId: string,
): Promise<ColoredPreviewResponse> {
  return request<ColoredPreviewResponse>({
    method: "POST",
    path: `/api/v1/floorplans/${encodeURIComponent(planId)}/colored-preview`,
    body: { style_template_id: styleTemplateId },
  });
}
```
- [x] **Step 2: typecheck** — `cd /Users/max/projects/wangjia-sh/apps/wechat-miniapp && npm run typecheck`（期望 0 错）
- [x] **Step 3: 提交** — `git add apps/wechat-miniapp/miniprogram/services/api.ts && git commit -m "feat(miniapp): colored-preview client takes style id"`

---

## Task M2：layout-confirm 逻辑

**Files:** `pages/layout-confirm/index.ts`

- [x] **Step 1: import** — 从 `../../services/api` 的 import 块加 `generateColoredPreview,`。

- [x] **Step 2: 加 overlay 类型 + data 字段** — 在文件类型区加：
```ts
type ColoredOverlayRoom = {
  id: string;
  name: string;
  areaText: string;
  leftPct: number;
  topPct: number;
};
```
在 `data: {` 内（`style: null as StyleTemplate | null,` 旁）加：
```ts
    coloredImageUrl: "",
    coloredOverlayRooms: [] as ColoredOverlayRoom[],
    coloredCompass: null as { leftPct: number; topPct: number } | null,
    coloredLoading: false,
    coloredError: "",
```

- [x] **Step 3: loadLayout 成功后触发彩平图** — 在 `loadLayout` 的成功 `setData`（设置 `rooms` 的那个）之后、`renderThreeLayout()` 调用处附近，加：
```ts
      const style = this.data.style;
      if (style) {
        void this.loadColoredPreview(plan, style);
      }
```
（`loadLayout(plan)` 调用时 `this.data.style` 已在 onLoad 设好。）

- [x] **Step 4: 加 loadColoredPreview 方法** — 在 `loadLayout` 之后加：
```ts
  async loadColoredPreview(plan: FloorPlanSearchResult, style: StyleTemplate) {
    this.setData({ coloredLoading: true, coloredError: "", coloredImageUrl: "" });
    try {
      const preview = await generateColoredPreview(plan.plan_id, style.id);
      const width = preview.canvas.width || 1;
      const height = preview.canvas.height || 1;
      const rooms: ColoredOverlayRoom[] = preview.overlay.rooms.map((room) => ({
        id: room.id,
        name: room.name,
        areaText: room.area_text,
        leftPct: (room.cx / width) * 100,
        topPct: (room.cy / height) * 100,
      }));
      this.setData({
        coloredImageUrl: preview.image_url,
        coloredOverlayRooms: rooms,
        coloredCompass: {
          leftPct: (preview.overlay.compass.cx / width) * 100,
          topPct: (preview.overlay.compass.cy / height) * 100,
        },
        coloredLoading: false,
      });
    } catch (error) {
      this.setData({
        coloredError: getErrorMessage(error, "彩平图生成失败"),
        coloredLoading: false,
      });
    }
  },
```

- [x] **Step 5: onShow 换风格后重生成** — 在 `onLoad` 之后加 `onShow`（layout-confirm 当前无 onShow）：
```ts
  onShow() {
    const plan = this.data.plan;
    if (!plan) {
      return;
    }
    const style = getSelectedStyleTemplate();
    if (style && style.id !== this.data.style?.id) {
      this.setData({ style, styleName: getStyleName(style) });
      void this.loadColoredPreview(plan, style);
    }
  },
```

- [x] **Step 6: typecheck + lint** — `cd /Users/max/projects/wangjia-sh/apps/wechat-miniapp && npm run typecheck && npm run lint`（期望 0 错；`getErrorMessage`/`getSelectedStyleTemplate`/`getStyleName`/`StyleTemplate` 页面内已用。注：2D/3D 的 `handleSwitchMode`/three 代码暂留为无害死代码，WXML 不再绑定。）
- [x] **Step 7: 提交** — `git add apps/wechat-miniapp/miniprogram/pages/layout-confirm/index.ts && git commit -m "feat(miniapp): layout-confirm loads style-aware colored plan"`

---

## Task M3：layout-confirm 视图 + 样式 + 契约

**Files:** `index.wxml`、`index.wxss`、`scripts/validate-ui-contract.mjs`

- [x] **Step 1: WXML 换视图** — 删除 `mode-switch` 整块、`layout-stage`（2D 矢量）整块、`layout-webgl-stage`（3D）整块；在 `layout-tip` 之后、`layout-toolbar` 之前插入：
```html
    <view wx:if="{{loading || coloredLoading}}" class="loading-panel soft-card">正在生成彩平图…</view>
    <view wx:elif="{{coloredError}}" class="colored-error">{{coloredError}}</view>
    <view wx:elif="{{coloredImageUrl}}" class="colored-stage">
      <view class="colored-frame">
        <image class="colored-image" src="{{coloredImageUrl}}" mode="widthFix" />
        <view
          wx:for="{{coloredOverlayRooms}}"
          wx:key="id"
          class="colored-label"
          style="left: {{item.leftPct}}%; top: {{item.topPct}}%"
        >
          <view class="colored-label-name">{{item.name}}</view>
          <view class="colored-label-area">{{item.areaText}}</view>
        </view>
        <view
          wx:if="{{coloredCompass}}"
          class="colored-compass"
          style="left: {{coloredCompass.leftPct}}%; top: {{coloredCompass.topPct}}%"
        >N</view>
      </view>
    </view>
```
（删掉原本独立的 `<view wx:if="{{loading}}" ...>正在生成户型布局</view>`——已并入上面的 loading 行。）

- [x] **Step 2: wxss** — 在 `index.wxss` 末尾追加（与 floorplan 版同款）：
```css
.colored-stage { width: 100%; display: flex; flex-direction: column; align-items: center; }
.colored-frame { position: relative; width: 100%; line-height: 0; }
.colored-image { width: 100%; border-radius: 16rpx; }
.colored-label { position: absolute; transform: translate(-50%, -50%); padding: 4rpx 12rpx;
  background: rgba(20, 28, 24, 0.62); border-radius: 10rpx; text-align: center; line-height: 1.25;
  pointer-events: none; }
.colored-label-name { color: #ffffff; font-size: 22rpx; font-weight: 600; }
.colored-label-area { color: rgba(255, 255, 255, 0.82); font-size: 18rpx; }
.colored-compass { position: absolute; transform: translate(-50%, -50%); width: 44rpx; height: 44rpx;
  border-radius: 50%; background: rgba(255, 255, 255, 0.9); color: #1f2a24; font-size: 24rpx;
  font-weight: 700; line-height: 44rpx; text-align: center; }
.colored-error { margin-top: 32rpx; color: #c0392b; font-size: 26rpx; }
```

- [x] **Step 3: 契约** — 在 `scripts/validate-ui-contract.mjs` 的 `layout-confirm/index.wxml` 列表里：删除 `"2D",`、`"3D",`、`'type="webgl"',`、`"layout-webgl",` 四项（已不在页面）；保留 `"AI 已根据户型与风格生成布局预览"`、`"布局"`、`"空间"`、`"商品"`；加一行 `"彩平图",`。

- [x] **Step 4: 全套校验** —
```bash
cd /Users/max/projects/wangjia-sh/apps/wechat-miniapp && npm run typecheck && npm run lint && npm run validate:ui && npm run validate:project
```
Expected: 全过。（彩平图无文字，靠叠加显示房间名；"布局"文案仍在 tip。）

- [x] **Step 5: 提交** —
```bash
cd /Users/max/projects/wangjia-sh && git add apps/wechat-miniapp/miniprogram/pages/layout-confirm/index.wxml apps/wechat-miniapp/miniprogram/pages/layout-confirm/index.wxss apps/wechat-miniapp/scripts/validate-ui-contract.mjs && git commit -m "feat(miniapp): layout-confirm shows colored plan, drops 2D/3D"
```

---

## Task V：验证

- [x] **Step 1: 后端全量** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest -q`（Postgres 在跑）。期望全过。
- [x] **Step 2: 小程序四校验** — 同 M3 Step 4，全绿。
- [x] **Step 3:【人工】DevTools** — 选户型 → 选风格 → 进"户型布局"页：看到无文字**彩平图**（含家具/材质、跟随所选风格）+ 房间名/面积叠加；点"换风格"换一个风格再回来，彩平图**重新生成**为新风格；"渲染"按钮照常进入渲染。
- [x] **Step 4: 收尾** — 全绿 + 人工通过 → finishing-a-development-branch。

## 门槛之后 / 已知后续
- 清理 layout-confirm 残留的 2D/3D/webgl 死代码（renderThreeLayout / toLayoutPreview 家具部分 / handleSwitchMode）——本计划留作无害死码，后续单独清。
- 生产资产域名白名单（MinIO/CDN）需加进小程序合法域名。

## Self-Review
- **覆盖用户澄清**：替换 layout-confirm 布局视图（非 floorplan-confirm 加标签，已 revert）；彩平图唯一视图+留工具栏；风格化（按 style_template_id 解析，换风格重生成）。✓
- **类型一致**：`generate(plan_id, style_name, style_prompt_config)` 在服务/端点/测试一致；`generateColoredPreview(planId, styleTemplateId)`；overlay 百分比同 floorplan 版。✓
- **复用**：colored_preview/overlay、StyleTemplate+seed、build_ai_renderer/build_storage、getSelectedStyleTemplate/getStyleName。✓
- **契约**：去 webgl/2D/3D、加彩平图；presence-only 校验安全。✓
