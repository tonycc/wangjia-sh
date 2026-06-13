# 设计：Phase B — 几何忠实渲染（3D 线框透视图 → 阿里线稿条件控制）

- 日期：2026-06-14
- 状态：已评审通过，待写实现计划
- 前置：[Phase A 设计](2026-06-13-ai-render-mock-flow-design.md)（已完成并本地验证：wan2.7-image-pro 文生图端到端跑通）

## 1. 背景与问题

Phase A 让管线用真实万相文生图跑通了，但输出是"风格合理的房间"，**不忠于用户所选户型的几何**——因为纯文生图无法用户型结构约束输出。

核心难点（Phase A 已确认）：产品要的是**逐房间透视实景效果图**，而户型是**俯视 2D**。俯视线稿无法直接约束透视输出——必须先把户型重建成 3D，从相机视角生成一个**透视的结构控制信号**，再用它条件约束生成。

### 已定的关键决策（brainstorm 得出）

- **忠实度档位 = 结构正确（中档）**：房间比例、门窗数量与大致方位忠实于户型；材质/家具/灯光允许模型美化。不追求像素级精确。
- **后端 = 只用阿里、复用现有账号**。阿里图像 API **没有经典 depth/canny ControlNet**，其结构控制走**线稿生图**（`wanx` 图像编辑 `function=doodle` + `is_sketch=true`，或 `wan2.7-image` 把线稿当参考图）。线稿级控制 + 结构正确档位匹配。
- **方案 = spike 先行 + 纯 Python 投影**：因为走线稿（非 depth），3D→2D 只需纯 numpy 透视投影 + 现有画线原语，**不引入 Blender/OpenGL**。

## 2. 目标与验收标准

**目标**：每个房间产出透视实景效果图，结构忠实于 mock 户型（房间比例、门窗数量与大致方位、空间走向），材质/家具/灯光由模型美化。

**验收标准**：
1. Spike 验证通过：阿里线稿条件控制能从一张透视线框图生成**忠实于该线框结构 + 视觉好看**的室内图。
2. 从 mock 户型创建渲染任务后，每个房间生成一张**透视线框控制图**（存 MinIO）+ 一张**忠实效果图**。
3. 人工比对：效果图能看出该房间的比例、门窗大致位置与户型一致。
4. 全流程复用 Phase A 的存储/状态机/配额/PromptBuilder/适配器协议；无 GPU、无 Blender。
5. 单测 + 集成测试通过；真实 E2E 出图人工验收。

## 3. 范围

### 在范围内
- Stage 0 spike：验证阿里线稿条件控制可行性 + 锁定具体 API（doodle vs 参考图）。
- `rendering/perspective.py`：3D 拉伸 + 相机 + 透视投影 + 线框渲染。
- 适配器扩展：把控制图（线框）按 spike 赢家方式喂给阿里。
- pipeline：每场景生成透视线框控制图并传给适配器。
- 测试（单测 + 集成 + 真实 E2E）。

### 不在范围内
- depth ControlNet、自建 GPU、腾讯混元（除非 spike 失败回退）。
- 酷家乐真实数据对接。
- 家具级 3D 建模、完整 hidden-line removal（遮挡剔除）。
- 每房间多机位（v1 一房一视角）。
- 像素级几何精确。

## 4. 架构（分阶段，spike 是硬门槛）

```
Stage 0  spike（手造 1 张线框图）──► 阿里 doodle / wan2.7-image 参考图 ──► 人眼评判
   │  通过 → 锁定赢家方式；失败 → 停，回报，重评后端（不建管线）
   ▼
Stage 1  perspective.py：SpatialModel → 3D 拉伸 → 相机 → 透视投影 → 线框 PNG → MinIO
   ▼
Stage 2  pipeline 每场景生成线框图 → 经 AiRenderRequest.control_maps 传给适配器
         适配器按赢家方式（doodle / 参考图）把控制图 + prompt 发给阿里 → 忠实效果图
   ▼
Stage 3  端到端验证（mock 户型 → 逐房间忠实出图）
```

## 5. Stage 0：Spike（先验证）

**目的**：消掉 Phase B 最大风险——"阿里线稿能否生成忠实又好看的室内图"，文档定不了，必须实测。

**做法**：一次性脚本 `scripts/wanxiang_lineart_spike.py`：
1. 造一张简单的透视房间线框图（~30 行 numpy：硬编码一点透视的房间盒 8 角 + 1 个窗框矩形 + 1 个门框矩形，投影成 2D，用 `RasterCanvas` 画黑线白底）。够像 Stage 1 真实控制图即可。
2. 用真实 DashScope key，分别试两种方式（同一张线框图 + 同一段中文室内 prompt）：
   - **方式 1**：`wanx` 图像编辑模型，`function=doodle`、`is_sketch=true`、传线框图 URL。
   - **方式 2**：`wan2.7-image`，`content=[{"image": 线框图URL}, {"text": prompt}]`。
3. 保存两边输出，人眼评判：(a) 是否忠实于线框结构（墙/门窗位置），(b) 是否好看。

**门槛（决策点）**：
- 至少一种**够好** → 锁定它作为 Stage 2 适配器的实现方式，进 Stage 1。
- 两种都**不够好** → 停止 Phase B 当前路线，回报用户，重新评估后端（腾讯混元 depth/lineart 或自建 SD/Flux+ControlNet）。**不建 3D 管线。**

**附带产出**：确认 doodle 的确切 endpoint / model id（如 `wanx2.1-imageedit`）/ 参数（`function`、`is_sketch`、`base_image_url` 等）——以 DashScope 文档与实测为准。

## 6. Stage 1：透视线框控制图渲染器

**新模块** `app/domains/rendering/perspective.py`：

- **输入**：`SpatialModel`（由现有 `SpatialModelBuilder` 从 StructureSnapshot 构建）+ 目标 `room_type`。
- **3D 拉伸**：选出目标房间（复用 `RenderPromptBuilder._select_room` 的匹配逻辑，或抽成共享函数）→ 地面多边形 z=0；墙体为竖直四边形，墙高默认 2.8m（配置）；门窗为墙面上的矩形（从 openings 的位置/host 推断）。
- **相机**：眼高 ~1.5m；位置在房间一角，朝对角方向看；水平 FOV ~60°。从房间包围盒用 heuristic 计算 position / look-at / up。
- **投影**：构造 view + perspective 矩阵（纯 numpy），把 3D 棱边端点投影到 2D 像素坐标。棱边集合 = 墙角竖线 + 地/顶轮廓线 + 门窗矩形轮廓。
- **画线**：用现有 `control_maps.RasterCanvas` 画黑线白底线框图（线宽 2-3px）。可选：门/窗用不同灰度区分（若 spike 显示有帮助；否则纯黑线）。
- **输出**：每房间一张透视线框 PNG。
- **遮挡**：简化处理——绘制房间外壳可见棱边（朝相机的墙、地、顶、门窗），**不做完整 hidden-line removal**（线稿级够用）。

**约束**：纯 Python/numpy，无 Blender/OpenGL；复用 `control_maps` 的 `RasterCanvas` + `encode_rgb_png`。

## 7. Stage 2：适配器 + 管线接入

- **`AiRenderRequest.control_maps`**（已存在字段，Phase A 未用）：Phase B 往里放透视线框图（`AiRenderControlMap{name, url, content_type, size_bytes}`）。
- **`ai_render/wanxiang_images.py`**：当 `request.control_maps` 非空时，按 spike 赢家方式构造请求：
  - 若赢家是 **wan2.7-image 参考图**：在 `input.messages[0].content` 前置 `{"image": control_map.url}`，后接 `{"text": prompt}`，仍走 `multimodal-generation/generation`。
  - 若赢家是 **doodle 编辑**：改调图像编辑端点 + `function=doodle`、`is_sketch=true`、`base_image_url=control_map.url`（端点/参数以 spike 确认为准）。
  - `control_maps` 为空时退回 Phase A 的纯文生图（向后兼容）。
- **`rendering/pipeline.py`**：`_render_scenes` 每场景：建 SpatialModel（已有）→ 调 `perspective.py` 生成线框图 → 存 MinIO → 填入 `AiRenderRequest.control_maps` → PromptBuilder 出 prompt → 适配器出图。（重新启用"每场景生成控制图"，但生成的是透视线框图；旧的俯视 `ControlMapRenderer` 保持弃用。）

## 8. Stage 3：测试与验证

- **单测**：透视投影（已知几何 → 断言预期 2D 投影点）；相机 heuristic（房间盒 → 合理 position/lookat）；线框渲染 smoke（输出非空 PNG，含线条像素）。
- **单测 适配器**：mock httpx，断言控制图被正确放进请求（参考图方式：content 含 `{"image": url}`；或 doodle 方式：function/is_sketch/base_image_url）。
- **集成测试 pipeline**：假适配器 + mock 户型，断言每场景生成了线框控制图并经 control_maps 传递。
- **真实 E2E**（手动）：真实 key，mock 户型跑任务 → 逐房间出图 → 和户型图人工比对结构忠实度。

## 9. 组件 / 文件

| 动作 | 文件 | 职责 |
|------|------|------|
| 新建 | `scripts/wanxiang_lineart_spike.py` | Stage 0 spike（一次性验证 + 锁定 API） |
| 新建 | `app/domains/rendering/perspective.py` | 3D 拉伸 + 相机 + 透视投影 + 线框渲染 |
| 修改 | `app/integrations/ai_render/wanxiang_images.py` | 控制图非空时按赢家方式发送 |
| 修改 | `app/domains/rendering/pipeline.py` | 每场景生成透视线框图并经 control_maps 传递 |
| 复用 | `control_maps.py`（RasterCanvas/encode_rgb_png/SpatialModel） | 几何 + 画线 + PNG，不改 |
| 复用 | `rendering/prompt.py`、存储、状态机、配额 | 不改 |
| 测试 | `tests/domains/test_perspective.py`、`tests/integrations/test_wanxiang_image_render.py`（追加）、`tests/workers/test_render_pipeline.py`（更新） | |

## 10. 风险 / 待定

- **Spike 结果决定 Stage 2 适配器细节**（doodle 端点 vs wan2.7-image 参考图）——spike 后才最终敲定。
- 相机取景质量可能要调几轮 heuristic。
- 遮挡简化（无 hidden-line removal）——线稿级可接受，若 spike 显示线框太乱再考虑加简单背面剔除。
- "结构正确"靠 spike + E2E 人眼验收，非硬指标。
- Stage 0 失败则整条线路重评（回退腾讯混元 / 自建），届时需新的 spec。

## 11. 参考（已查证）

- 图像编辑-万相2.5至2.7：<https://help.aliyun.com/zh/model-studio/wan-image-edit>
- 通用图像编辑 wanx2.1（doodle / is_sketch 线稿生图）：<https://help.aliyun.com/zh/model-studio/wanx-image-edit>
- 万相图像生成与编辑 2.7 API（multimodal-generation、参考图）：<https://help.aliyun.com/zh/model-studio/wan-image-generation-and-editing-api-reference>
