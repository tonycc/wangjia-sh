# 户型彩平图 Stage 3（小程序）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

状态: 已完成

**Goal:** `floorplan-confirm` 页面新增"彩平图"视图：调后端 `colored-preview` 端点拿无文字彩平图 + overlay 元数据，显示 AI 图并在其上按百分比叠加房间名/面积/指北针；保留原 2D 矢量交互（并存）。

**Architecture:** 在现有 `mode-switch`（2D/3D）加第 3 个模式 `colored`。首次切到该模式时懒加载调端点、缓存结果。overlay 用**百分比定位**（`leftPct=cx/canvas.width*100`）叠在方形 `<image>` 上——因 canvas 是正方形、图等比填充，百分比天然对齐，无需知道渲染像素尺寸。

**Tech Stack:** WeChat 小程序（TypeScript）。**无单测框架** → 验证用 `npm run typecheck`（tsc --noEmit）+ `npm run lint`（eslint）+ `npm run validate:ui` + `npm run validate:project` + DevTools 人工。

**Spec:** `docs/superpowers/specs/2026-06-14-floorplan-colored-preview-design.md`（方案三 augment：矢量交互 + AI 无文字图 + 确定性叠加标注）

**后端依赖（已在 main 分支前置完成）:** `POST /api/v1/floorplans/{plan_id}/colored-preview` → `{image_url, canvas:{width,height}, overlay:{rooms:[{id,name,area_text,cx,cy}], compass:{cx,cy}}}`

**命令均在 `apps/wechat-miniapp/` 下执行。**

---

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 修改 | `miniprogram/services/api.ts` | 加 `ColoredPreviewResponse` 类型 + `generateColoredPreview(planId)` |
| 修改 | `miniprogram/pages/floorplan-confirm/index.ts` | ViewMode 扩 `colored`；data 字段；切模式懒加载；`loadColoredPreview`；重载失效缓存 |
| 修改 | `miniprogram/pages/floorplan-confirm/index.wxml` | 第 3 个 mode-option + `colored-stage`（图 + 叠加标注） |
| 修改 | `miniprogram/pages/floorplan-confirm/index.wxss` | colored-stage / 标注卡片 / 指北针样式 |
| 修改 | `scripts/validate-ui-contract.mjs` | floorplan-confirm 必含片段加 `"彩平图"` |

---

## Task 1: API 客户端方法

**Files:** Modify `miniprogram/services/api.ts`

- [x] **Step 1: 加类型 + 函数** — 在 `createFloorplanSnapshot`（约 262 行）之后追加：

```ts
export interface ColoredPreviewRoomLabel {
  id: string;
  name: string;
  area_text: string;
  cx: number;
  cy: number;
}

export interface ColoredPreviewResponse {
  image_url: string;
  canvas: { width: number; height: number };
  overlay: {
    rooms: ColoredPreviewRoomLabel[];
    compass: { cx: number; cy: number };
  };
}

export function generateColoredPreview(planId: string): Promise<ColoredPreviewResponse> {
  return request<ColoredPreviewResponse>({
    method: "POST",
    path: `/api/v1/floorplans/${encodeURIComponent(planId)}/colored-preview`,
  });
}
```

- [x] **Step 2: 类型检查** — Run: `cd /Users/max/projects/wangjia-sh/apps/wechat-miniapp && npm run typecheck`
  Expected: 通过（无报错）。

- [x] **Step 3: 提交**
```bash
cd /Users/max/projects/wangjia-sh
git add apps/wechat-miniapp/miniprogram/services/api.ts
git commit -m "feat(miniapp): add generateColoredPreview API client"
```

---

## Task 2: 页面逻辑（index.ts）

**Files:** Modify `miniprogram/pages/floorplan-confirm/index.ts`

- [x] **Step 1: 扩展 ViewMode 类型**（约 11 行）

把：
```ts
type ViewMode = "2d" | "3d";
```
改成：
```ts
type ViewMode = "2d" | "3d" | "colored";
```

- [x] **Step 2: import 加 generateColoredPreview** — 在从 `"../../services/api"` 的 import 块里（含 `createFloorplanSnapshot,` 的那块）加一行 `generateColoredPreview,`。

- [x] **Step 3: 加 overlay 房间类型** — 在文件上方类型定义区（其它 `interface`/`type` 旁）追加：

```ts
interface ColoredOverlayRoom {
  id: string;
  name: string;
  areaText: string;
  leftPct: number;
  topPct: number;
}
```

- [x] **Step 4: data 加彩平图字段** — 在 `data: {` 块内（`viewMode: "2d" as ViewMode,` 旁）追加：

```ts
    coloredImageUrl: "",
    coloredOverlayRooms: [] as ColoredOverlayRoom[],
    coloredCompass: null as { leftPct: number; topPct: number } | null,
    coloredLoading: false,
    coloredError: "",
    coloredReady: false,
```

- [x] **Step 5: loadStructure 重载时失效彩平图缓存** — 在 `loadStructure` 开头那个 `this.setData({` 重置块里（与 `rooms: [],` 同级）追加：

```ts
      coloredImageUrl: "",
      coloredOverlayRooms: [],
      coloredCompass: null,
      coloredError: "",
      coloredReady: false,
```

- [x] **Step 6: handleSwitchMode 支持 colored + 懒加载** — 把现有 `handleSwitchMode` 整体替换为：

```ts
  handleSwitchMode(event: WechatMiniprogram.TouchEvent) {
    const viewMode = String(event.currentTarget.dataset.mode ?? "");

    if (viewMode !== "2d" && viewMode !== "3d" && viewMode !== "colored") {
      return;
    }

    this.setData({ viewMode });

    if (viewMode === "3d") {
      this.renderThreeStructure();
      return;
    }

    this.threeRuntime = null;

    if (viewMode === "colored" && !this.data.coloredReady && !this.data.coloredLoading) {
      const plan = this.data.plan;
      if (plan) {
        void this.loadColoredPreview(plan);
      }
    }
  },
```

- [x] **Step 7: 加 loadColoredPreview 方法** — 在 `loadStructure` 方法之后追加：

```ts
  async loadColoredPreview(plan: FloorPlanSearchResult) {
    this.setData({ coloredLoading: true, coloredError: "" });

    try {
      const preview = await generateColoredPreview(plan.plan_id);
      const width = preview.canvas.width || 1;
      const height = preview.canvas.height || 1;
      const rooms: ColoredOverlayRoom[] = preview.overlay.rooms.map((room) => ({
        id: room.id,
        name: room.name,
        areaText: room.area_text,
        leftPct: (room.cx / width) * 100,
        topPct: (room.cy / height) * 100,
      }));
      const compass = {
        leftPct: (preview.overlay.compass.cx / width) * 100,
        topPct: (preview.overlay.compass.cy / height) * 100,
      };

      this.setData({
        coloredImageUrl: preview.image_url,
        coloredOverlayRooms: rooms,
        coloredCompass: compass,
        coloredReady: true,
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

- [x] **Step 8: 类型检查 + lint** — Run:
```bash
cd /Users/max/projects/wangjia-sh/apps/wechat-miniapp && npm run typecheck && npm run lint
```
Expected: 均通过。（`getErrorMessage`/`FloorPlanSearchResult` 页面内已在用，无需再导入。）

- [x] **Step 9: 提交**
```bash
cd /Users/max/projects/wangjia-sh
git add apps/wechat-miniapp/miniprogram/pages/floorplan-confirm/index.ts
git commit -m "feat(miniapp): floorplan-confirm colored mode logic + lazy load"
```

---

## Task 3: 视图与样式（wxml/wxss）+ UI 契约

**Files:** Modify `index.wxml`、`index.wxss`、`scripts/validate-ui-contract.mjs`

- [x] **Step 1: mode-switch 加第 3 个选项** — 在 `index.wxml` 的 `mode-switch` 块里，3D 选项之后追加：

```html
      <view
        class="mode-option {{viewMode === 'colored' ? 'mode-option-active' : ''}}"
        data-mode="colored"
        bindtap="handleSwitchMode"
      >彩平图</view>
```

- [x] **Step 2: 加 colored-stage 视图** — 在 3D 的 `structure-stage` 块（`</view>` 结束）之后、`name-panel` 之前追加：

```html
    <view wx:if="{{viewMode === 'colored'}}" class="colored-stage">
      <view wx:if="{{coloredLoading}}" class="loading-panel soft-card">正在生成彩平图…</view>
      <view wx:elif="{{coloredError}}" class="colored-error">{{coloredError}}</view>
      <view wx:elif="{{coloredImageUrl}}" class="colored-frame">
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

- [x] **Step 3: 加样式** — 在 `index.wxss` 末尾追加：

```css
.colored-stage {
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
}

.colored-frame {
  position: relative;
  width: 100%;
  line-height: 0;
}

.colored-image {
  width: 100%;
  border-radius: 16rpx;
}

.colored-label {
  position: absolute;
  transform: translate(-50%, -50%);
  padding: 4rpx 12rpx;
  background: rgba(20, 28, 24, 0.62);
  border-radius: 10rpx;
  text-align: center;
  line-height: 1.25;
  pointer-events: none;
}

.colored-label-name {
  color: #ffffff;
  font-size: 22rpx;
  font-weight: 600;
}

.colored-label-area {
  color: rgba(255, 255, 255, 0.82);
  font-size: 18rpx;
}

.colored-compass {
  position: absolute;
  transform: translate(-50%, -50%);
  width: 44rpx;
  height: 44rpx;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.9);
  color: #1f2a24;
  font-size: 24rpx;
  font-weight: 700;
  line-height: 44rpx;
  text-align: center;
}

.colored-error {
  margin-top: 32rpx;
  color: #c0392b;
  font-size: 26rpx;
}
```

- [x] **Step 4: UI 契约加"彩平图"** — 在 `scripts/validate-ui-contract.mjs` 的 `"miniprogram/pages/floorplan-confirm/index.wxml"` 列表里（`"下一步",` 旁）加一行：`"彩平图",`

- [x] **Step 5: 全套校验** — Run:
```bash
cd /Users/max/projects/wangjia-sh/apps/wechat-miniapp && npm run typecheck && npm run lint && npm run validate:ui && npm run validate:project
```
Expected: 全部通过。（注意：新 wxml 不得含被禁片段 `screen-header`/`screen-title`——本计划样式类名 `colored-*` 无冲突。）

- [x] **Step 6: 提交**
```bash
cd /Users/max/projects/wangjia-sh
git add apps/wechat-miniapp/miniprogram/pages/floorplan-confirm/index.wxml apps/wechat-miniapp/miniprogram/pages/floorplan-confirm/index.wxss apps/wechat-miniapp/scripts/validate-ui-contract.mjs
git commit -m "feat(miniapp): floorplan-confirm colored view + overlay labels"
```

---

## Task 4: 整体验证 + 人工 DevTools 门槛

- [x] **Step 1: 全套自动校验**（同 Task 3 Step 5，确认四项全绿）：
```bash
cd /Users/max/projects/wangjia-sh/apps/wechat-miniapp && npm run typecheck && npm run lint && npm run validate:ui && npm run validate:project
```

- [x] **Step 2:【人工】DevTools 端到端** — 由人执行：
  1. 起本地后端 + MinIO（`scripts/start-local.sh`），确保 `config/env.ts` 的 `apiBaseUrl` 指向本地（`http://127.0.0.1:8001`）。
  2. WeChat DevTools 打开 `apps/wechat-miniapp`，勾选"不校验合法域名"（本地 MinIO 图片 URL 用）。
  3. 选户型 → 进确认页 → 点"彩平图"标签。
  4. 判断：
     - [x] 出现 loading 后显示一张**无文字彩色户型图**。
     - [x] 房间名 + 面积标注**叠在对应房间位置**（百分比对齐），指北针在角落。
     - [x] 切回 2D/3D 矢量交互**照常工作**（并存未破坏）。

- [x] **Step 3: 收尾** — 全绿且人工通过 → 进入 `finishing-a-development-branch`（合并/PR）。

## 门槛之后 / 已知后续
- **生产域名白名单**：上线时 MinIO/资产域名需加入小程序后台 request/downloadFile 合法域名（部署配置，非本计划）。
- **类型生成**：本计划手写 `ColoredPreviewResponse`；后续可 `packages/api-client` 重新跑 `openapi-typescript` 用生成类型替换（可选）。
- **wall 尺寸标注**：spec v2 再加（本期 overlay 仅房间名+面积+指北针）。

## Self-Review 记录
- **Spec 覆盖**：方案三 augment——保留矢量交互（2D/3D 模式不动）+ 新增 AI 无文字图（colored 模式）+ 确定性叠加（房间名/面积/指北针，后端同像素空间 → 前端百分比对齐）。✓
- **类型一致**：`generateColoredPreview→Promise<ColoredPreviewResponse>`；`ColoredOverlayRoom{id,name,areaText,leftPct,topPct}` 在 data/方法/wxml 一致；`coloredCompass{leftPct,topPct}|null`。✓
- **无占位符**：每文件给出完整代码/锚点；无单测框架已说明，门槛为 typecheck/lint/validate + DevTools 人工。✓
- **复用**：`request`/`getErrorMessage`/`getSelectedPlan`/`FloorPlanSearchResult`/`mode-switch`/`loading-panel soft-card` 既有原语。✓
- **契约安全**：validator 为 presence-only；新增"彩平图"入契约；避开禁用片段。✓
