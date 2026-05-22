# 任务 O8 真实 AI 渲染 PoC Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:test-driven-development and superpowers:verification-before-completion. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 接入一个可配置的真实 AI 图像生成供应商 adapter，让 worker 可在 `AI_INTERIOR_AI_RENDERER_MODE=openai` 时调用真实图像生成 API，并把返回图片落到对象存储；在 O7 完成后，补充把轻量控制图传入渲染请求的本地闭环。

**Architecture:** 保留现有 `AiRenderAdapter` 协议和 mock adapter，新增 OpenAI Images adapter。OpenAI adapter 无控制图时使用 `httpx` 直接调用 `/v1/images/generations`，解析 base64 图片为 bytes；当请求携带 O7 控制图 URL 时，改用 `/v1/images/edits` 的 JSON 图片引用形态，为后续 image-to-image / control input live smoke 预留入口。`RenderPipeline` 在存在 structure snapshot 与 storage 时生成并存储 `room-mask`、`wall-lines`、`opening-overlay`，并把控制图元数据传给 adapter；pipeline 仍兼容无 storage 或 mock adapter 的 URL 字符串路径。本任务不改 OpenAPI、不改前端。

**Tech Stack:** FastAPI、Pydantic v2、httpx、pytest、Ruff、OpenAI Image API、对象存储抽象。

**状态:** 已完成

---

## 1. 文件范围

- 修改: `.env.example`
- 修改: `apps/api/app/core/config.py`
- 修改: `apps/api/app/integrations/ai_render/base.py`
- 新增: `apps/api/app/integrations/ai_render/openai_images.py`
- 修改: `apps/api/app/domains/rendering/pipeline.py`
- 新增: `apps/api/app/domains/rendering/control_maps.py`
- 修改: `apps/api/app/workers/tasks.py`
- 新增: `apps/api/tests/integrations/test_openai_image_render.py`
- 修改: `apps/api/tests/workers/test_mock_render_pipeline.py`
- 新增: `apps/api/tests/domains/test_control_maps.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260518-task-O8-真实AI渲染PoC-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写 OpenAI adapter 红测**

  新增 `apps/api/tests/integrations/test_openai_image_render.py`，用 `httpx.MockTransport` 断言:

  - adapter 向 `/images/generations` 发送 `Authorization: Bearer <key>`。
  - 请求体包含 `model`、`prompt`、`size`、`quality`、`output_format`。
  - 响应中的 `data[0].b64_json` 被解码为 `image_bytes`。
  - 非 2xx 响应和缺少图片数据时抛出 `AiRenderError`。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/integrations/test_openai_image_render.py -v
  ```

  预期: 先失败，因为 OpenAI adapter 尚不存在。

  结果: 已完成。红测确认失败，`app.integrations.ai_render.openai_images` 尚不存在。

- [x] **步骤 2: 写 pipeline bytes 存储红测**

  修改 `apps/api/tests/workers/test_mock_render_pipeline.py`，新增测试:

  - 自定义 renderer 返回 `AiRenderResult(image_bytes=b"...", mime_type="image/png")`。
  - 自定义 storage 记录 `put_bytes()` 的 path、content type 和 data。
  - pipeline 保存真实 bytes，而不是把 `image_url` 字符串编码成文件内容。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/workers/test_mock_render_pipeline.py::test_render_pipeline_stores_renderer_image_bytes_when_available -v
  ```

  预期: 先失败，因为 pipeline 当前只保存 `result.image_url.encode("utf-8")`。

  结果: 已完成。红测确认失败，pipeline 仍以 `image/jpeg` 存储，尚未使用 adapter 返回的 `image_bytes` 和 `mime_type`。

- [x] **步骤 3: 实现 adapter、配置和 worker 装配**

  - `AiRenderResult` 增加 `image_bytes: bytes | None = None` 和 `mime_type: str = "image/jpeg"`。
  - `OpenAIImagesRenderAdapter` 使用 `httpx.Client` 调用 `POST /images/generations`。
  - `Settings` 增加 `openai_api_key`、`openai_base_url`、`openai_image_model`、`openai_image_size`、`openai_image_quality`、`openai_image_output_format`、`openai_request_timeout_seconds`。
  - `.env.example` 增加上述配置示例，不提交真实密钥。
  - `worker_tasks.build_ai_renderer()` 根据 `ai_renderer_mode` 返回 mock 或 OpenAI adapter。
  - `RenderPipeline` 保存 `image_bytes` 时使用 adapter 的 `mime_type` 和对应文件扩展名。

  结果: 已完成。已新增 OpenAI Images adapter、OpenAI 配置项、`.env.example` 示例、worker renderer 装配，以及 pipeline 图片 bytes 存储逻辑。

- [x] **步骤 4: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py -v
  uv run ruff check app/core/config.py app/integrations/ai_render app/domains/rendering/pipeline.py app/workers/tasks.py tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py
  cd ../..
  git diff --check
  ```

  如果本地提供 `AI_INTERIOR_OPENAI_API_KEY`，再手动执行一次单房间 live smoke；未提供密钥时不得声称已完成真实联网验证。

  验证结果（2026-05-18）:

  - `uv run pytest tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py -v`: 通过，`13 passed`。
  - `uv run ruff check app/core/config.py app/integrations/ai_render app/domains/rendering/pipeline.py app/workers/tasks.py tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py`: 通过。
  - `git diff --check`: 通过。
  - live smoke 未执行: 2026-05-18 当时环境未提供当前后端可读取的 `AI_INTERIOR_OPENAI_API_KEY`。

- [x] **步骤 5: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260518-task-O8-真实AI渲染PoC-implementation-plan.md`

  将 O8 标记为 `已完成` 或记录因缺少真实密钥导致的 live smoke 阻塞，并将 O9 标记为下一项。

  更新结果（2026-05-18）:

  - 历史记录: 主实施计划曾记录 O8 阻塞状态。
  - 历史记录: 后 MVP 系统优化总计划曾记录 O8 阻塞状态和自动化验证结果。
  - 历史阻塞原因是缺少 `AI_INTERIOR_OPENAI_API_KEY`，无法执行真实联网 smoke；该问题已在 2026-05-19 用户完成配置后解除。

## 3. 追加范围：接入 O7 控制图

- [x] **步骤 6: 写 pipeline 控制图请求红测**

  修改 `apps/api/tests/workers/test_mock_render_pipeline.py`，新增测试:

  - 使用带 storage 的 `RenderPipeline` 执行 mock mesh job。
  - 自定义 renderer 捕获 `AiRenderRequest`。
  - 断言每个渲染请求携带 `room-mask`、`wall-lines`、`opening-overlay` 控制图 URL。
  - 断言控制图写入 `render-jobs/{job_id}/control-maps/*.png` 稳定路径。

  预期: 先失败，因为 `AiRenderRequest` 尚未携带控制图，pipeline 尚未生成 O7 控制图。

  结果: 已完成。红测确认失败，storage 尚未写入控制图，`AiRenderRequest` 尚无控制图字段。

- [x] **步骤 7: 写 OpenAI edits 请求红测**

  修改 `apps/api/tests/integrations/test_openai_image_render.py`，新增测试:

  - 当 `AiRenderRequest.control_maps` 非空时，OpenAI adapter 调用 `/images/edits`。
  - 请求体包含 `images` 图片引用、`prompt`、`model`、`size`、`quality`、`output_format`。
  - 响应中的 `data[0].b64_json` 仍被解码为 `image_bytes`。

  预期: 先失败，因为 OpenAI adapter 当前始终调用 `/images/generations`。

  结果: 已完成。红测确认失败，OpenAI adapter 仍调用 `/images/generations`。

- [x] **步骤 8: 实现控制图请求链路**

  - `AiRenderRequest` 增加控制图元数据字段。
  - `RenderPipeline` 从 `StructureSnapshot` 组装 mock mesh 输入，调用 O7 `SpatialModelBuilder`、`ControlMapRenderer`、`store_control_maps`。
  - pipeline 将控制图元数据传入每个 scene 的 `AiRenderRequest`。
  - OpenAI adapter 在有控制图时使用 `/images/edits`，无控制图时保持 `/images/generations`。
  - worker 构建 OpenAI adapter 时必须传入 `AI_INTERIOR_OPENAI_BASE_URL`，以支持 OpenAI 兼容供应商。
  - adapter 对 API key 首尾空白和常见中英文引号做安全清理，避免配置复制时破坏 `Authorization` header。

  结果: 已完成。pipeline 会在有 storage 和 structure snapshot 时生成并存储 O7 控制图，渲染请求会携带控制图元数据；OpenAI adapter 在请求携带控制图时改用 `/images/edits`；worker 已传入自定义 base URL，adapter 已清理 key 首尾引号。

- [x] **步骤 9: 运行追加范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py -v
  uv run ruff check app/core/config.py app/integrations/ai_render app/domains/rendering/pipeline.py app/domains/rendering/control_maps.py app/workers/tasks.py tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py
  cd ../..
  git diff --check
  ```

  说明: 2026-05-19 已确认 `apps/api/.env` 配置了 `AI_INTERIOR_OPENAI_API_KEY`，但真实联网 smoke 仍因供应商图片接口不兼容而阻塞。

  验证结果（2026-05-19）:

  - `uv run pytest tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py -v`: 通过，`23 passed`。
  - `uv run pytest tests/integrations/test_openai_image_render.py::test_openai_images_adapter_strips_wrapping_quotes_from_api_key tests/integrations/test_openai_image_render.py::test_openai_images_adapter_uses_configured_base_url tests/integrations/test_openai_image_render.py::test_worker_openai_renderer_uses_configured_base_url -v`: 通过，`3 passed`。
  - `uv run ruff check app/core/config.py app/integrations/ai_render app/domains/rendering/pipeline.py app/domains/rendering/control_maps.py app/workers/tasks.py tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py`: 通过。
  - `git diff --check`: 通过。

  配置检查（2026-05-19）:

  - 当前后端读取 `AI_INTERIOR_OPENAI_API_KEY`。
  - `apps/api/.env` 已配置 `AI_INTERIOR_OPENAI_API_KEY`，且未打印真实密钥。
  - `apps/api/.env` 当前配置 `AI_INTERIOR_OPENAI_BASE_URL=https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`、`AI_INTERIOR_OPENAI_IMAGE_MODEL=qwen-image-2.0-pro`。
  - `.env.example` 中的 `AI_INTERIOR_OPENAI_API_KEY` 是占位值。
  - OpenAI-compatible `/images/generations` smoke 已到达该供应商，但返回 `400 InvalidParameter: url error`，说明当前 base URL 不支持图片生成路径。
  - 使用同一 key 直连 DashScope 原生图片接口返回 `401 InvalidApiKey`，说明当前 key 不是 DashScope 原生图片接口可用 key。

- [x] **步骤 10: 更新计划状态**

  - 主实施计划与后 MVP 优化计划记录 O8 已补齐控制图请求链路。
  - 2026-05-19 控制图链路完成时，O8 曾因 Token Plan compatible endpoint 不支持 `/images/generations` 而保留 live smoke 阻塞项；该问题已通过步骤 11-15 接入 Token Plan 原生图片接口解除。

  结果: 已完成。主实施计划和后 MVP 优化计划已记录控制图请求链路完成；后续已通过 Token Plan 原生图片接口完成 live smoke。

## 4. 追加范围：Token Plan 原生图片接口

- [x] **步骤 11: 写 Token Plan adapter 红测**

  新增或修改集成测试，断言:

  - Token Plan adapter 调用 `https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation`。
  - 请求体包含 `model`、`input.messages[].content[].text`、`parameters.size`。
  - 响应中的 `output.choices[0].message.content[].image` 会被提取并下载为 `image_bytes`。
  - `usage.width` / `usage.height` 会写入 `AiRenderResult`。

  预期: 先失败，因为 Token Plan adapter 尚不存在。

  结果: 已完成。红测确认失败，`app.integrations.ai_render.token_plan_images` 尚不存在。

- [x] **步骤 12: 写 worker 选择逻辑红测**

  修改 worker 测试或集成测试，断言:

  - 当 `AI_INTERIOR_AI_RENDERER_MODE=openai` 且 `AI_INTERIOR_OPENAI_BASE_URL` 是 Token Plan compatible endpoint 时，`build_ai_renderer()` 返回 Token Plan 图片 adapter。
  - 非 Token Plan endpoint 仍返回 OpenAI Images adapter。

  预期: 先失败，因为 worker 当前只会返回 OpenAI Images adapter。

  结果: 已完成。红测确认失败，worker 尚未识别 Token Plan compatible base URL。

- [x] **步骤 13: 实现 Token Plan 图片 adapter**

  - 新增 `TokenPlanImagesRenderAdapter`。
  - 复用现有 `AiRenderRequest` / `AiRenderResult`。
  - 支持 key 首尾空白与常见引号清理。
  - 把 `1024x1024` 转为 Token Plan 需要的 `1024*1024`。
  - 真实响应先下载图片 bytes，再交给 pipeline 存储。
  - worker 根据 base URL 自动选择 Token Plan adapter。

  结果: 已完成。`TokenPlanImagesRenderAdapter` 已接入 Token Plan 原生多模态生成接口，worker 会在 `openai_base_url` 指向 `token-plan.../compatible-mode/v1` 时自动选择该 adapter。

- [x] **步骤 14: 运行真实联网 live smoke**

  执行最小单房间真实请求，不打印 key，不提交生成图片:

  ```sh
  cd apps/api
  uv run python -c '<live smoke script>'
  ```

  成功口径:

  - 服务返回 2xx。
  - 响应包含 provider request id。
  - 返回图片 bytes 非空。
  - width / height 为 1024 / 1024。

  结果: 已完成。真实 smoke 走正式 `build_ai_renderer()` 路径，返回 `TokenPlanImagesRenderAdapter`、provider request id、`image/png`、`1024x1024`、图片 bytes `1331691`。

- [x] **步骤 15: 运行完整验证并更新状态**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py -v
  uv run ruff check app/core/config.py app/integrations/ai_render app/domains/rendering/pipeline.py app/domains/rendering/control_maps.py app/workers/tasks.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py
  cd ../..
  git diff --check
  ```

  验证通过且 live smoke 成功后，将 O8 更新为 `已完成`。

  验证结果（2026-05-19）:

  - `uv run pytest tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py -v`: 通过，`29 passed`。
  - `uv run ruff check app/core/config.py app/integrations/ai_render app/domains/rendering/pipeline.py app/domains/rendering/control_maps.py app/workers/tasks.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py`: 通过。
  - `git diff --check`: 通过。

## 5. 最终交付说明

- 已支持标准 OpenAI Images adapter。
- 已支持 Token Plan 图片生成 adapter，并自动从 Token Plan compatible base URL 派生原生图片生成接口。
- 已把 O7 控制图元数据接入渲染请求链路。
- 已完成真实联网 live smoke，确认当前 `apps/api/.env` 的 Token Plan key 可生成并下载图片 bytes。
- 说明: Token Plan 原生文生图 smoke 已通过；控制图 image-to-image 的真实视觉质量仍建议作为后续专项评估，不阻塞 O8 PoC 完成。
