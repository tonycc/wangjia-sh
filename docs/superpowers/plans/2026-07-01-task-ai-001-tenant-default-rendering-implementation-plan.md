# AI-001 Task 7 租户默认模型渲染主链路实施计划

**对应主计划任务:** `AI-001 / Task 7: 将渲染主链路切换到租户默认模型`

**状态:** 进行中

## 涉及文件

- `apps/api/app/workers/tasks.py`
- `apps/api/app/domains/floorplans/router.py`
- `apps/api/app/domains/rendering/router.py`
- `apps/api/app/domains/rendering/service.py`
- `apps/api/tests/workers/test_render_pipeline.py`
- `apps/api/tests/api/test_colored_preview_route.py`
- `apps/api/tests/api/test_render_job_routes.py`

## 开发步骤

- [x] 为默认模型主链路补充失败测试，覆盖 worker 使用任务租户默认模型、旧 `ai_providers` 不再兜底、彩平图按登录租户取模型、缺省模型时 503、渲染任务创建前置检查。
- [x] 运行 `tests/workers/test_render_pipeline.py tests/api/test_colored_preview_route.py tests/api/test_render_job_routes.py -k "default_ai_model or tenant_default" -v`，确认现状仍从 `Settings` / `AdminConfig.ai_providers` 取 renderer。
- [x] 在 worker 中先读取 `RenderJob.tenant_id`，通过 `AiModelService.get_default_entity()` 与 `build_ai_renderer_from_model()` 构建 renderer，不再使用旧 provider 配置。
- [x] 在彩平图 route 中按当前 subject 租户读取默认模型；缺失默认模型时返回 `503` 与中文错误。
- [x] 在渲染任务创建入口中于扣减额度、落库和入队前检查默认模型，缺失时直接返回 `503`，避免创建必然失败的任务。
- [x] 运行 Task 7 目标测试与受影响回归，确认默认模型、租户隔离和 503 行为通过后，同步主计划与本计划状态。

## 验证方式

- `cd apps/api && uv run pytest tests/workers/test_render_pipeline.py tests/api/test_colored_preview_route.py tests/api/test_render_job_routes.py -k "default_ai_model or tenant_default" -v`
- `cd apps/api && uv run pytest tests/workers/test_render_pipeline.py tests/api/test_colored_preview_route.py tests/api/test_render_job_routes.py -v`
- `cd apps/api && uv run ruff check app/workers/tasks.py app/domains/floorplans/router.py app/domains/rendering/router.py app/domains/rendering/service.py tests/workers/test_render_pipeline.py tests/api/test_colored_preview_route.py tests/api/test_render_job_routes.py`

## 上下游影响

- `RenderJob` worker 将不再依赖 `Settings.ai_render_provider` 或 `AdminConfig.ai_providers`，统一走租户默认模型。
- 彩平图和渲染任务创建接口会增加“未配置默认 AI 模型”的 `503` 前置校验，影响 API 错误契约。
- 该任务直接承接 Task 6 的 `AiModelService` 与新 AI 模型管理 API；Task 8/9 需要将这一默认模型语义同步到前端文案与交互。
