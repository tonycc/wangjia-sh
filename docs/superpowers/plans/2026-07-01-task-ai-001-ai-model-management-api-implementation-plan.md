# AI-001 Task 6 AI 模型管理 API 实施计划

**对应主计划任务:** `AI-001 / Task 6: 实现连接测试、实际生成测试与管理 API`

**状态:** 进行中

## 涉及文件

- `apps/api/app/domains/ai_models/router.py`
- `apps/api/app/domains/ai_models/service.py`
- `apps/api/app/main.py`
- `apps/api/app/domains/admin/router.py`
- `apps/api/app/domains/admin/schemas.py`
- `apps/api/tests/api/test_ai_model_routes.py`
- `apps/api/tests/api/test_admin_config_routes.py`

## 开发步骤

- [x] 为 AI 模型管理 API 补充失败测试，覆盖预设列表、CRUD、跨租户隔离、连接测试、实际生成测试、设默认和删除默认模型约束。
- [x] 运行 `tests/api/test_ai_model_routes.py`，确认新路由尚未注册时按计划红灯失败。
- [x] 在 `AiModelService` 中实现 `test_connection()` 与 `test_generation()`，补充模型列表地址解析、脱敏消息写回与验证状态更新。
- [x] 新增 `apps/api/app/domains/ai_models/router.py`，实现计划要求的管理端 AI 模型 endpoints，并完成领域异常到 HTTP 状态码映射。
- [x] 在 `app/main.py` 注册 `ai_models_router`，并从 `admin/router.py`、`admin/schemas.py` 移除旧 `/api/v1/admin/config/ai-providers*` 路由与 schema。
- [x] 运行 `tests/api/test_ai_model_routes.py tests/api/test_admin_config_routes.py` 验证新旧 API 切换结果，再按需要补充受影响的回归检查。

## 验证方式

- `cd apps/api && uv run pytest tests/api/test_ai_model_routes.py -v`
- `cd apps/api && uv run pytest tests/api/test_ai_model_routes.py tests/api/test_admin_config_routes.py -v`
- `cd apps/api && uv run ruff check app/domains/ai_models app/domains/admin tests/api/test_ai_model_routes.py tests/api/test_admin_config_routes.py`

## 上下游影响

- 后端新增 `/api/v1/admin/ai-models*` 管理 API，属于破坏性契约变更。
- 旧 `/api/v1/admin/config/ai-providers*` 路由将被移除，后续 `Task 8/9` 需要同步切换 OpenAPI、前端 client 与运营端页面。
- `Task 7` 的租户默认模型主链路依赖本任务提供的服务能力与新管理 API 闭环。
- 管理端与 OpenAPI 生成产物暂不在本任务直接修改，但需要保证删除旧路由后后续任务可以衔接导出。
