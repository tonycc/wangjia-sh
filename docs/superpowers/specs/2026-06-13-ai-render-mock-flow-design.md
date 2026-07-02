# 设计：让 AI 渲染流程用 mock 数据真正跑通（Phase A — 通义万相文生图）

> 历史记录：本文中的旧生产路径仅表示当时设计状态；当前生产入口以 `infra/production/` 和生产 runbook 为准。

- 日期：2026-06-13
- 状态：已评审通过，待写实现计划
- 作者：max（与 Claude 协作 brainstorm）

## 1. 背景与问题

产品形态是「户型图 → 效果图」：用户在小程序选户型 + 风格，得到**逐房间的透视实景效果图**（`apps/wechat-miniapp/miniprogram/pages/render-result/index.wxml`：每房间一张 hero 大图，tab 切换浏览）。

当前实现（`apps/api/app/domains/rendering/`）虽然工程骨架完整（异步队列、状态机、幂等、配额、质检、适配器抽象），但核心出图逻辑不成立：

1. **控制图被生成却几乎没用上**：`control_maps.py`（~800 行）把户型几何栅格化成 3 张俯视 PNG，但生产实际走的阿里云 Qwen 适配器（`token_plan_images.py`）完全不传控制图，只发纯文字 prompt；OpenAI 适配器（`openai_images.py`）以可疑格式传 `/images/edits`，对真实 API 大概率不工作。
2. **视角错配（根本性）**：现有控制图是**俯视 2D 户型图**，而 ControlNet/lineart 类条件控制要求条件图与输出图**同视角**。俯视线稿无法直接约束一张房间内部的透视效果图——这是「户型图→效果图」的真正难点。
3. **纯文字约束无法保证几何忠实**：纯文生图只能生成「大致这种风格的某类房间」，与用户实际所选户型无真实关系。
4. **全程 mock**：`rendering/router.py` 写死 `MockKujialeAdapter()`，`kujiale_mode == "real"` 在 `floorplans/router.py` 抛 501——真实酷家乐适配器尚不存在（本设计不处理，后续单独做）。

### 决策结论（brainstorm 得出）

- 验收目标 = **几何忠实**（图必须被户型几何约束）。
- 因「俯视→透视」无法用 lineart 直接跨越，采用 **A→B 分阶段**：
  - **Phase A（本 spec）**：先用真实国内云文生图把**端到端管线**跑通验证，几何以「文字+比例约束」体现（比例合理级，非像素级）。
  - **Phase B（后续单独 spec）**：3D 重建 + 透视深度图 + depth/MLSD ControlNet，达到真·几何忠实。
- Phase A 供应商 = **阿里云通义万相（DashScope/百炼）**，用户已有 API key。

## 2. 目标与验收标准

**目标**：从 mock 户型创建渲染任务后，每个房间产出一张真实的通义万相室内效果图，存入 MinIO，在管理后台 render-job 详情与小程序 render-result 正常展示；每张图的 prompt 真实反映该房间的几何（尺寸/面积/门窗）+ 所选风格。

**验收标准（Definition of Done）**：
1. 用真实 DashScope key，从 mock 户型跑一个渲染任务，每个房间得到一张**真实万相出图**（非占位、非 mock）。
2. 图片落入 MinIO，`RenderAsset.image_url` 为可公开访问的 `https://.../assets/...` URL。
3. 管理后台 `render-jobs/detail` 与小程序 `render-result` 能正常展示每个房间的图。
4. 每个场景的 prompt 在日志中可见，且包含该房间的尺寸/面积/门窗数量与风格关键词。
5. 任务状态机正确流转（QUEUED→RENDERING→SUCCEEDED/PARTIAL_READY/FAILED），配额正确扣减。
6. 单测与集成测试通过。

## 3. 范围

### 在范围内（Phase A）
- 新增 `RenderPromptBuilder`：几何 + 风格 → 中文 prompt + negative_prompt。
- 新增 `WanxiangImageRenderAdapter`：DashScope 异步文生图（提交→轮询→下载）。
- `AiRenderRequest` 扩展 `prompt`/`negative_prompt` 字段。
- 显式供应商开关 `ai_render_provider`（替代 sniff base_url）。
- 配置项 `wanxiang_*` + `AI_INTERIOR_` 环境变量。
- pipeline 改造：Phase A **跳过控制图生成**，改用 PromptBuilder。
- 测试（单测 + 集成 + 真实端到端验证）。

### 不在范围内
- 3D 重建 / 透视深度图 / ControlNet（Phase B，单独 spec）。
- 酷家乐真实数据对接。
- 像素级几何忠实。
- 管理后台 AI 配置 UI 的新增字段（可沿用现有 `ai-providers` 配置，UI 增强延后）。

## 4. 架构

核心思路：**把 prompt 构建逻辑从适配器中抽出**，集中到一个可测试的 PromptBuilder；适配器退化为「薄」的 API I/O 层。

```
pipeline.run
   │  build SpatialModel（便宜，仅用于几何抽取）
   ▼
RenderPromptBuilder.build(room_geometry, style.prompt_config, room_type)
   │  → (prompt, negative_prompt)
   ▼
WanxiangImageRenderAdapter.render_scene(AiRenderRequest{prompt, negative_prompt, size})
   │  DashScope: 提交 task → 轮询 tasks/{id} → 下载图片 URL → bytes
   ▼
QualityChecker → Storage.put_bytes(MinIO) → RenderAsset → scene SUCCEEDED
```

适配器边界 `AiRenderAdapter` Protocol（`ai_render/base.py`）保持不变，Phase B 的 ControlNet 适配器将实现同一接口，切换干净。

## 5. 组件详细设计

### 5.1 RenderPromptBuilder（新增 `rendering/prompt.py`）

**职责**：纯函数式地把房间几何 + 风格配置转成中文 prompt。无 I/O、无 DB，易单测。

**输入**：
- `room`: 来自 `SpatialModel` 的目标房间几何（复用 `LayoutConstraintBuilder._target_room` 的匹配逻辑选出与 `room_type` 最匹配的房间）。
- `room_type`: str（中文，如「主卧」「客厅」「空间 1」）。
- `style_prompt_config`: dict（`style_keywords` / `material_keywords` / `lighting` / `negative_prompt`）。
- `style_name`: str（如「现代简约」）。

**输出**：`(prompt: str, negative_prompt: str)`。

**几何抽取**：复用 `control_maps.py` 的 `SpatialModel` 与 `LayoutConstraintBuilder` 已有能力：
- 房间长宽（footprint，单位 m，注意源数据单位为 mm，除以 1000）。
- 面积（㎡）。
- 门 / 窗 / 其他开口数量（`Counter(opening.kind)`）。

**Prompt 模板（中文，示意）**：
```
为{room_type}生成一张写实室内设计效果图。
风格：{style_name}，关键词：{style_keywords}。
主要材质：{material_keywords}。灯光：{lighting}。
空间信息：约{width}m×{depth}m，面积约{area}㎡，含{door}处门、{window}处窗。
要求：保留合理的房间比例与门窗位置，自然采光，材质统一，居住感真实，构图整洁，eye-level 视角。
```
**Negative prompt（示意）**：`文字, 水印, 人物, 变形, 低质量, 畸变透视, {style.negative_prompt}`。

几何字段缺失时（如无 footprint）优雅降级：省略该句，不报错。

### 5.2 WanxiangImageRenderAdapter（新增 `ai_render/wanxiang_images.py`）

**职责**：仅负责 DashScope 异步文生图 API 的 I/O。

**API 契约**（DashScope 异步任务制，详见 §9 参考；字段以 DashScope 官方文档为准，实现时核对）：
- 提交：`POST {endpoint}/api/v1/services/aigc/text2image/image-synthesis`
  - Header：`Authorization: Bearer {key}`、`X-DashScope-Async: enable`、`Content-Type: application/json`
  - Body：
    ```json
    {
      "model": "{wanxiang_model}",
      "input": {"prompt": "...", "negative_prompt": "..."},
      "parameters": {"size": "1280*960", "n": 1}
    }
    ```
  - 响应含 `output.task_id`、`output.task_status`（PENDING/RUNNING/...）。
- 轮询：`GET {endpoint}/api/v1/tasks/{task_id}`（带同样 Authorization）
  - `task_status == "SUCCEEDED"` → `output.results[0].url`（图片 URL，24h 有效）。
  - `task_status == "FAILED"` → 抛 `AiRenderError`。
  - 轮询间隔 `wanxiang_poll_interval_seconds`（默认 3s），总超时 `wanxiang_request_timeout_seconds`（默认 120s）。
- 下载：`GET {results[0].url}` → bytes，作为 `AiRenderResult.image_bytes`。

**注意**：
- size 格式用 `*` 分隔（如 `1280*960`），与 OpenAI 的 `x` 不同。出图尺寸取 `request.size`，为空时回退到适配器构造时注入的 `wanxiang_image_size`（单一来源，避免歧义）。
- region 影响 endpoint（默认北京 `https://dashscope.aliyuncs.com`；新加坡 `https://dashscope-intl.aliyuncs.com`）——做成配置。
- 返回 `AiRenderResult{image_url="wanxiang://images/{task_id}", image_bytes, mime_type, width, height, provider_request_id=request_id}`，与现有 pipeline 存储逻辑一致（`pipeline._store_render_result` 用 image_bytes 落 MinIO）。

### 5.3 AiRenderRequest 扩展（`ai_render/base.py`）

新增字段，使适配器不再自行拼 prompt：
```python
class AiRenderRequest(BaseModel):
    job_id: str
    scene_id: str
    room_type: str
    style_code: str
    prompt: str = ""              # 新增：由 PromptBuilder 生成
    negative_prompt: str = ""     # 新增
    size: str = "1280*960"        # 新增：出图尺寸（可由 settings 注入）
    control_maps: list[AiRenderControlMap] = Field(default_factory=list)  # 保留，Phase A 不用
    layout_constraints: list[str] = Field(default_factory=list)           # 保留
```
现有 OpenAI / token_plan 适配器保持兼容：`prompt` 为空时回退到各自旧的 `_build_prompt`（向后兼容，避免破坏旧路径）。

### 5.4 供应商选择（`workers/tasks.py` `build_ai_renderer`）

把 sniff base_url 改为显式开关：
```python
def build_ai_renderer(settings) -> AiRenderAdapter:
    provider = settings.ai_render_provider
    if provider == "wanxiang":
        return WanxiangImageRenderAdapter(api_key=..., endpoint=..., model=..., ...)
    if provider == "openai":
        ...  # 现有逻辑（含 token_plan 分支）
    raise RuntimeError(f"unknown ai_render_provider: {provider}")
```

### 5.5 配置（`core/config.py`）

```python
ai_render_provider: Literal["openai", "wanxiang"] = "openai"
wanxiang_api_key: str | None = None
wanxiang_endpoint: str = "https://dashscope.aliyuncs.com"
wanxiang_model: str = ""          # 占位，以 DashScope 控制台实际可用模型为准
wanxiang_image_size: str = "1280*960"   # 横构图，室内更合适
wanxiang_poll_interval_seconds: float = 3.0
wanxiang_request_timeout_seconds: float = 120.0
```
对应 `AI_INTERIOR_` 前缀环境变量；`infra/docker/.env.production.example` 与 `docker-compose.prod.yml` 同步补充注释项（默认不启用，`ai_render_provider` 切到 `wanxiang` 时填）。

> **待定默认值**：`wanxiang_model` 不在 spec 中写死具体 model id（避免过时），实现时以 DashScope 控制台实际可用模型为准并填入 `.env`。

### 5.6 pipeline 改造（`rendering/pipeline.py`）

- `_render_scenes`：
  - 仍 `_prepare_spatial_model`（便宜，供 PromptBuilder 用）。
  - **不再调用 `_prepare_control_maps`**（Phase A 跳过控制图栅格化，消除纯 Python raster 的性能问题）。
  - 每场景：`prompt, negative = RenderPromptBuilder().build(spatial_model, scene.room_type, job.style_template.prompt_config, job.style_template.name)`，注入 `AiRenderRequest`。
- `control_maps.py` 代码**保留**（Phase B 将改造为 3D 投影深度图），Phase A 不调用其 `ControlMapRenderer`。

## 6. 数据流（Phase A 完整）

1. 小程序提交 → `create_render_job`（配额/幂等校验、建 Job + 逐房间 Scene、扣配额、入队）——**不变**。
2. Celery `process_render_job` → `RenderPipeline.run`。
3. 推进状态至 RENDERING。
4. 建 SpatialModel（从 StructureSnapshot）。
5. 逐 Scene：PromptBuilder → Wanxiang 适配器（提交→轮询→下载）→ 质检 → 存 MinIO → RenderAsset → SUCCEEDED。
6. 汇总 Job 状态 → （可选）微信订阅消息。
7. 小程序 render-result 轮询展示每房间图。

## 7. 现有问题的处理

| 问题 | Phase A 处理 |
|------|--------------|
| 控制图纯 Python 栅格化性能差 | 跳过生成（不调用），代码留给 Phase B |
| prompt 英文裸拼、埋没几何 | PromptBuilder 中文化，前置几何与风格 |
| OpenAI `/images/edits` 传参可疑 | 活跃路径改走 wanxiang，不触发；OpenAI 适配器保留不动 |
| 供应商靠 sniff base_url | 改显式 `ai_render_provider` |

## 8. 测试策略

- **单测 `RenderPromptBuilder`**：给定房间几何 + 风格 config → 断言 prompt 含尺寸/面积/门窗/风格关键词，negative 含风格负向词；几何缺失时优雅降级。
- **单测 `WanxiangImageRenderAdapter`**：mock httpx，覆盖 提交→PENDING→SUCCEEDED→下载 全流程；FAILED 抛 `AiRenderError`；超时抛错。
- **集成测试 pipeline**：用假适配器（返回固定 bytes）+ mock 户型，验证逐场景状态流转、存储、汇总。
- **真实端到端**（手动验收）：真实 DashScope key，从 mock 户型跑任务 → 后台/小程序看真图。

## 9. Phase B 预告（后续单独 spec，不在本次实现）

3D 重建 + 透视深度图 + depth/MLSD ControlNet：
- 把户型墙体拉伸成 3D（trimesh/pyrender 或 Blender headless）。
- 每房间放虚拟相机 → 渲染该机位 depth/normal/canny。
- 喂 depth ControlNet（腾讯混元 depth 或自建 SD+ControlNet）→ 忠于真实 3D 几何的透视实景。
- `control_maps.py` 升级成 3D 投影版。
- 与酷家乐真实数据顺接（酷家乐可提供 3D/机位/深度）。

## 10. 参考（已查证）

- 阿里云通义万相 文生图 API（DashScope 异步任务制）：<https://help.aliyun.com/zh/model-studio/text-to-image-v2-api-reference>
- 通义万相 图像生成与编辑 2.6 API：<https://help.aliyun.com/zh/model-studio/wan-image-generation-api-reference>
- 通义万相 涂鸦作画（sketch_weight，白底黑线，Phase B 参考）：<https://help.aliyun.com/zh/model-studio/wanx-sketch-to-image-api-reference>
- 腾讯混元生图 API 概览（Phase B 候选 depth/lineart ControlNet）：<https://cloud.tencent.com/document/product/1668/88077>
- 腾讯混元 DiT ControlNet 插件（lineart 用于建筑效果图）：<https://www.pingwest.com/a/297472>
