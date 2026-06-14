# 设计：户型彩平图美化预览（确定性骨架 + AI 美化 + 叠加标注）

- 日期：2026-06-14
- 状态：已与用户对齐，待写实现计划
- 背景：户型确认页希望呈现"彩平图"观感（带家具/材质的彩色俯视平面图），但户型几何必须准确（用户自己家），AI 会把文字/尺寸画错。

## 1. 目标

在**保留现有可交互矢量布局**的前提下，给户型确认页加一个"美化预览"——一张 AI 生成的彩色带家具俯视平面图，**叠加确定性的精确标注**（房间名+面积+尺寸+指北针），既好看又准确。

## 2. 已定决策（brainstorm）

- **并存**：现有可交互矢量布局（编辑/命名 → room_type）原样保留；AI 彩平图作为额外的"美化预览"。
- **准确性机制**：AI 只画墙体/家具/材质（prompt 禁止文字）；**后端在与图同一像素空间算好叠加元数据**（房间名+面积+质心坐标、尺寸线段、指北针），小程序在 AI 图上矢量叠加 → 文字/标注永远准。
- **spike 先行**：AI"俯视线稿 → 无文字彩平图"质量未验证，先验证再建。
- **复用**：`control_maps.py` 的俯视渲染（wall-lines/`CanvasTransform` 几何→像素）+ wan2.7-image 适配器（参考图）+ 存储。

## 3. 关键洞察：对齐

小程序要在 AI 图上叠加准确标注 → AI 图必须与户型坐标**可预测对齐**。做法：后端用**固定画布 + 已知 `CanvasTransform`** 渲染俯视线稿（floor plan 按 bbox fit 进画布）；AI 图被线稿约束保持同一布局；后端在**同一 `CanvasTransform` 像素空间**算 overlay 元数据一起返回。小程序按图的显示尺寸等比缩放 overlay 坐标即可。

## 4. 数据流

```
小程序「生成美化平面图」按钮 → POST 后端 (plan_id 或 structure_snapshot_id)
后端:
  SpatialModel(已有 SpatialModelBuilder)
   → 俯视线稿 PNG(固定画布如 1280×1280, 复用 control_maps CanvasTransform + 画线)
   → wan2.7-image(control_image=线稿, prompt="彩色俯视平面图,带家具与材质,保持参考线稿的
       墙体与房间布局,不要任何文字/标注/尺寸/水印") → 无文字彩平图 PNG → 存 MinIO
   → 同一 CanvasTransform 像素空间算 overlay（v1）:
       rooms: [{name, area_text, cx, cy}](房间名+面积, 质心定位)
       compass: {cx, cy}
   → 返回 { image_url, canvas: {width,height}, overlay: {rooms, compass} }
小程序:
  显示 image(aspectFit) + 按 canvas 尺寸等比换算 overlay 坐标, 矢量叠加房间名/面积/尺寸/指北针
```

## 5. 组件

| 组件 | 位置 | 职责 |
|------|------|------|
| 俯视线稿渲染 | 复用/收拢 `control_maps`（俯视 wall-lines + 房间轮廓, 固定画布） | 精确俯视线稿作 AI 参考 |
| overlay 元数据计算（新） | `app/domains/floorplans/` 或 `rendering/` | 在 `CanvasTransform` 像素空间算房间质心+面积+尺寸+指北针 |
| wan 适配器 | 复用 `wanxiang_images.py`（参考图 + 无文字 prompt） | 出无文字彩平图 |
| 生成端点（新） | `floorplans/router.py` 加 `POST .../colored-preview` | plan/structure → `{image_url, canvas, overlay}` |
| 小程序"美化预览" | `floorplan-confirm` | 按钮触发 + 转圈 + 显示图 + 叠加标注（矢量布局保留） |

## 6. 分阶段

- **Stage 0 — spike（硬门槛）**：手造/脚本生成一张整套房俯视线稿，喂 wan2.7-image（无文字彩平图 prompt），人眼判断：(a) 忠实于线稿墙体/房间布局，(b) 好看像彩平图，(c) 确实无文字。通过 → 建管线；不通过 → 回报，重评（可能 ControlNet/换法）。
- **Stage 1** — 后端：俯视线稿渲染（固定画布）+ overlay 元数据计算 + wan 适配（无文字）。
- **Stage 2** — 生成端点（同步 v1，~30-60s + 转圈；过慢/超时再改异步）。
- **Stage 3** — 小程序：美化预览按钮 + 显示 + 叠加标注。

## 7. 范围

### 在内
- spike；俯视线稿（固定画布）；overlay 元数据；wan 无文字彩平图；生成端点；小程序叠加展示。

### 不在内
- 替换现有可交互布局（保留）。
- **外墙分段尺寸标注**（示例里的 1590/2563/…）—— 计算/排布复杂，v2 再做；v1 overlay 只有房间名+面积+指北针。
- 家具级精确摆放（AI 自由发挥, 受线稿约束）。
- 多方案/多风格彩平图（v1 单张）。
- 异步任务化（v1 同步, 视性能再说）。
- 真实酷家乐数据（仍 mock）。

## 8. 验收

- Spike：无文字彩平图忠实 + 好看。
- 端点：mock 户型 → 返回图 + overlay；小程序叠加后房间名/面积/尺寸**与户型一致**（人工比对）。
- 矢量布局交互（命名/点选）不受影响。
- 单测 + 端点集成 + 真实 E2E。

## 9. 风险

- Spike 决定可行性（俯视彩平图质量）。
- 对齐依赖 AI 不大幅改动线稿布局——靠参考图约束 + 固定画布；若 AI 漂移过大，overlay 会对不准（spike 时一并观察）。
- 同步端点 30-60s：移动端超时风险，必要时转异步。
