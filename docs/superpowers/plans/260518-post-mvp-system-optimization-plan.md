# 后 MVP 系统优化总计划

> **给 agentic workers 的要求:** 必需子技能: 使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 在真实酷家乐和真实 AI 渲染接入前，补齐 MVP 暴露出的安全、并发、调度、隐私和产品可行性验证缺口。

**架构:** 保持 FastAPI 作为唯一 API 契约源，继续从后端 Pydantic schema 和路由响应模型导出 OpenAPI，再生成 `packages/api-client` 类型。优化任务按风险拆成小的纵向切片，先修公网暴露会出事故的问题，再验证真实渲染产品路径。

**Tech Stack:** FastAPI、Pydantic v2、SQLAlchemy、Alembic、Celery、Redis、Vue 3、微信原生小程序 TypeScript、OpenAPI 生成类型。

---

## 1. 当前基线

已完成:

- MVP 主计划 `任务 0` 到 `任务 17` 已完成。
- 微信端全功能计划已完成 W1 到 W7，W8 自动验证通过，开发者工具手动验收待确认。
- 后端已有用户、额度、户型、风格、渲染任务、线索、worker mock pipeline、存储抽象和可观测性基础。
- 管理端已完成 Element Plus 中后台信息架构。

当前高风险:

- 用户态接口仍依赖 `X-Mock-User-Id`，返回的 `session_token` 没有服务端校验。
- `/api/v1/admin/*` 路由没有管理端鉴权。
- 每日额度扣减没有并发安全约束。
- API 创建渲染任务仍使用 `NoopRenderJobQueue`，本地 demo 需要手工触发 pipeline。
- AI 渲染仍是确定性 mock URL，没有验证 mesh、控制图、真实 AI 精修和质检闭环。
- 手机号在数据库和 API 层仍是明文。

## 2. 完成口径

本优化总计划完成后，应达到:

- 非本地 mock 场景下，用户 API 不再接受伪造 `X-Mock-User-Id` 作为身份来源。
- 管理端 API 至少具备静态 token 级别的访问控制。
- 并发创建渲染任务不会突破每日额度。
- 创建任务后 worker 可以自动消费，不依赖 runbook 手工命令。
- 用户重复点击或网络重试不会重复扣额度、重复创建任务。
- 本地和生产存储 URL 语义一致，前端能访问渲染资产。
- 手机号完整落库并同步写入 hash，API 和前端默认只展示脱敏手机号。
- 至少完成一次基于 mock mesh 的控制图生成 PoC 和真实 AI 渲染 PoC。

## 3. 执行规则

- 每次只执行一个任务，不得合并多个优化任务。
- 开始任一任务前，必须创建独立任务级实施计划，并在本文档对应任务下补充 `任务级实施计划:` 链接。
- 本文档和各任务级实施计划是 O1-O13 的实时任务状态源；`../../project-progress.md` 仅做阶段性盘点，不要求每个优化任务同步更新。
- 涉及 API 契约变更时，必须同步检查后端 schema、路由响应模型、OpenAPI 导出、`packages/api-client` 生成结果、管理端调用代码、小程序调用代码和相关测试。
- 不得手工修改 `packages/api-client/src/generated/*`。
- 不得提交真实微信、酷家乐、AI 供应商、对象存储或数据库密钥。

## 4. 优化任务清单

### 任务 O1: 最小鉴权

状态: 已完成

任务级实施计划: [260518-task-O1-最小鉴权-implementation-plan.md](260518-task-O1-最小鉴权-implementation-plan.md)

目标: 用最小服务端 token 校验替换用户态接口的 header 自报身份，并为管理端路由增加静态 admin token 鉴权。

- [x] 后端新增 token 签发与校验边界。
- [x] 用户态受保护接口改用 `Authorization: Bearer <session_token>`。
- [x] 管理端接口要求 `Authorization: Bearer <admin_token>`。
- [x] 小程序请求层改用 `Authorization` 传递 session token。
- [x] 管理端请求层改用环境变量中的 admin token。
- [x] 导出 OpenAPI、生成 API client，并完成后端、小程序、管理端验证。

验证结果（2026-05-18）:

- `uv run pytest tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/api/test_lead_routes.py tests/api/test_style_template_routes.py tests/api/test_scene_retry_routes.py tests/api/test_openapi_contract.py -v`: 通过，`40 passed`。
- `uv run ruff check app/core app/domains/users app/domains/quotas app/domains/rendering app/domains/leads app/domains/styles tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/api/test_lead_routes.py tests/api/test_style_template_routes.py tests/api/test_scene_retry_routes.py`: 通过。
- `npm --prefix packages/api-client run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `npm --prefix apps/admin-web run typecheck`: 通过。
- `npm --prefix apps/admin-web run lint`: 通过。
- `git diff --check`: 通过。

### 任务 O2: 额度扣减并发安全

状态: 已完成

任务级实施计划: [260518-task-O2-额度扣减并发安全-implementation-plan.md](260518-task-O2-额度扣减并发安全-implementation-plan.md)

目标: 保证并发创建任务时每日免费额度不会被超扣，同时保留同一渲染任务的扣减幂等。

- [x] 增加 `daily_quota_ledger(user_id, quota_date, render_job_id)` 唯一约束。
- [x] 扣减额度时锁定当前用户行，串行化同一用户并发扣减。
- [x] 捕获同一 `render_job_id` 唯一冲突并转为幂等返回。
- [x] 新增 Alembic migration 并通过升级验证。
- [x] 完成额度服务、模型、渲染任务创建相关测试和 Ruff 验证。

验证结果（2026-05-18）:

- `uv run pytest tests/db/test_models.py tests/domains/test_quota_service.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py -v`: 通过，`27 passed`。
- `uv run ruff check app/db/models.py app/domains/quotas/service.py tests/db/test_models.py tests/domains/test_quota_service.py`: 通过。
- `AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o2-quota-upgrade.db uv run alembic upgrade head`: 通过。
- `git diff --check`: 通过。

### 任务 O3: API 创建任务自动入队

状态: 已完成

任务级实施计划: [260518-task-O3-API创建任务自动入队-implementation-plan.md](260518-task-O3-API创建任务自动入队-implementation-plan.md)

目标: 让 API 创建渲染任务后按配置使用 `CeleryRenderJobQueue` 自动入队，demo 不再依赖手工触发 pipeline。

- [x] 新增 `render_job_queue_backend` 配置项。
- [x] API 路由装配层按配置选择 `NoopRenderJobQueue` 或 `CeleryRenderJobQueue`。
- [x] 本地启动脚本和 `.env.example` 启用 Celery 入队。
- [x] 完成 API 路由、worker、领域服务相关回归测试和 Ruff 验证。

验证结果（2026-05-18）:

- `uv run pytest tests/api/test_render_job_routes.py tests/api/test_scene_retry_routes.py tests/workers/test_mock_render_pipeline.py tests/domains/test_render_job_creation.py -v`: 通过，`29 passed`。
- `uv run ruff check app/core/config.py app/domains/rendering/router.py tests/api/test_render_job_routes.py tests/api/test_scene_retry_routes.py tests/workers/test_mock_render_pipeline.py`: 通过。
- `git diff --check`: 通过。

### 任务 O4: 创建渲染任务客户端幂等

状态: 已完成

任务级实施计划: [260518-task-O4-创建渲染任务客户端幂等-implementation-plan.md](260518-task-O4-创建渲染任务客户端幂等-implementation-plan.md)

目标: `POST /api/v1/render-jobs` 支持 `Idempotency-Key`，小程序网络重试不重复创建任务或扣减额度。

- [x] `render_jobs` 增加同一用户同一幂等键唯一约束。
- [x] 领域服务同一 `idempotency_key` 返回已有任务，不重复扣减额度或入队。
- [x] API 创建接口读取 `Idempotency-Key` header。
- [x] 小程序创建/重新生成任务时生成并复用幂等键。
- [x] 导出 OpenAPI、生成 API client，并完成后端、小程序验证。

验证结果（2026-05-18）:

- `uv run pytest tests/db/test_models.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py -v`: 通过，`24 passed`。
- `uv run ruff check app/db/models.py app/domains/rendering/service.py app/domains/rendering/router.py tests/db/test_models.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py`: 通过。
- `AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o4-idempotency-upgrade.db uv run alembic upgrade head`: 通过。
- `npm --prefix packages/api-client run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 O5: 手机号隐私改造

状态: 已完成

任务级实施计划: [260518-task-O5-手机号隐私改造-implementation-plan.md](260518-task-O5-手机号隐私改造-implementation-plan.md)

目标: 数据库和 API 层不再默认暴露完整手机号，管理端列表默认只展示脱敏手机号。

- [x] 用户和线索手机号完整落库，同时写入 `phone_hash`。
- [x] 用户绑定和线索提交响应默认只返回脱敏手机号。
- [x] 管理端用户和线索列表默认只返回脱敏手机号。
- [x] 小程序不再把脱敏手机号当完整手机号预填提交表单。
- [x] 导出 OpenAPI、生成 API client，并完成后端、小程序验证。

口径修正:

- O5 初始实施曾把 `phone` 字段保存为脱敏值；已通过 O5.1 修正为完整手机号落库、默认响应脱敏。

验证结果（2026-05-18）:

- `uv run pytest tests/db/test_models.py tests/domains/test_user_service.py tests/domains/test_leads.py tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_lead_routes.py tests/api/test_openapi_contract.py -v`: 通过，`34 passed`。
- `uv run ruff check app/core/config.py app/core/privacy.py app/db/models.py app/domains/users app/domains/leads tests/db/test_models.py tests/domains/test_user_service.py tests/domains/test_leads.py tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_lead_routes.py`: 通过。
- `AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o5-phone-privacy-upgrade.db uv run alembic upgrade head`: 通过。
- `npm --prefix packages/api-client run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 O5.1: 手机号完整落库与默认脱敏展示修正

状态: 已完成

任务级实施计划: [260518-task-O5.1-手机号完整落库与默认脱敏展示修正-implementation-plan.md](260518-task-O5.1-手机号完整落库与默认脱敏展示修正-implementation-plan.md)

目标: 修正 O5 的落库语义，保留完整手机号用于后续授权运营闭环，同时确保 API 和前端默认展示脱敏手机号。

- [x] 用户绑定后 `users.phone` 保存完整手机号，响应返回脱敏手机号。
- [x] 线索提交后 `consult_leads.phone` 保存完整手机号，响应返回脱敏手机号。
- [x] `phone_hash` 继续写入，用于后续去重、检索或审计扩展。
- [x] migration 不再把历史完整手机号改写为脱敏值。
- [x] 完成后端、迁移、小程序类型和 lint 验证。

验证结果（2026-05-18）:

- `uv run pytest tests/domains/test_user_service.py tests/domains/test_leads.py tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_lead_routes.py -v`: 通过，`26 passed`。
- `uv run ruff check app/core/privacy.py app/domains/users/service.py app/domains/leads/service.py tests/domains/test_user_service.py tests/domains/test_leads.py tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_lead_routes.py`: 通过。
- `AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o5-phone-full-storage-upgrade.db uv run alembic upgrade head`: 通过。
- `npm --prefix packages/api-client run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 O6: 本地存储静态访问统一

状态: 已完成

任务级实施计划: [260518-task-O6-本地存储静态访问统一-implementation-plan.md](260518-task-O6-本地存储静态访问统一-implementation-plan.md)

目标: FastAPI 提供受控本地存储访问路由，让 local 和 S3 返回 URL 的前端访问语义一致。

- [x] `/local-storage/{object_path}` 可访问 local storage 根目录内文件。
- [x] 路由拒绝缺失文件、目录和路径穿越。
- [x] 非 local 存储后端不暴露本地文件路由。
- [x] 完成 storage 路由测试、OpenAPI 回归和 Ruff 验证。

验证结果（2026-05-18）:

- `uv run pytest tests/core/test_storage.py tests/api/test_openapi_contract.py -v`: 通过，`11 passed`。
- `uv run ruff check app/core/storage.py app/core/storage_local.py app/core/storage_router.py app/main.py tests/core/test_storage.py`: 通过。
- `git diff --check`: 通过。

### 任务 O7: Mesh 渲染增强 PoC

状态: 已完成

任务级实施计划: [260519-task-O7-Mesh渲染增强PoC-implementation-plan.md](260519-task-O7-Mesh渲染增强PoC-implementation-plan.md)

目标: 基于 mock mesh 生成可检查的空间模型、中间图和轻量控制图。

- [x] 新增脱敏 `structureInfos` fixture，覆盖直墙、弧墙、房间轮廓、门窗开口和结构构件。
- [x] 新增 `SpatialModelBuilder`，支持真实 `structureInfos` 与现有 mock mesh 兼容解析，包括 `elementMeshInfoList` 结构构件摘要。
- [x] 新增轻量 `ControlMapRenderer`，用标准库生成 `room-mask`、`wall-lines`、`opening-overlay` PNG 控制图。
- [x] 新增 `store_control_maps`，将控制图写入稳定对象存储路径。
- [x] 完成控制图单元测试、Ruff 和 diff 空白检查。

说明:

- 本任务是二维轻量控制图 PoC；控制图请求链路已在 O8 追加范围中接入。

验证结果（2026-05-19）:

- `uv run pytest tests/domains/test_control_maps.py -v`: 通过，`4 passed`。
- `uv run ruff check app/domains/rendering/control_maps.py tests/domains/test_control_maps.py`: 通过。
- `git diff --check`: 通过。

### 任务 O8: 真实 AI 渲染 PoC

状态: 已完成

任务级实施计划: [260518-task-O8-真实AI渲染PoC-implementation-plan.md](260518-task-O8-真实AI渲染PoC-implementation-plan.md)

目标: 接入一个真实 AI 渲染供应商，验证控制图或 image-to-image 输入能生成可人工评估的整屋效果图。

- [x] 新增 OpenAI Images 真实供应商 adapter。
- [x] worker 可通过 `AI_INTERIOR_AI_RENDERER_MODE=openai` 切换真实供应商。
- [x] pipeline 支持保存真实供应商返回的图片 bytes。
- [x] 完成 adapter contract、pipeline 和 worker mock 回归验证。
- [x] 接入 O7 控制图到真实 AI 请求链路。
- [x] 接入 Token Plan 原生图片接口并完成 live smoke。
- [x] 执行真实联网 live smoke。

完成说明（2026-05-19）:

- 当前后端已能读取 `apps/api/.env` 中的 `AI_INTERIOR_OPENAI_API_KEY`。
- 当前 Token Plan compatible base URL 不支持 `/images/generations`；已新增 `TokenPlanImagesRenderAdapter`，自动派生并调用 Token Plan 原生图片生成接口。
- 真实 smoke 走正式 `build_ai_renderer()` 路径，返回 `TokenPlanImagesRenderAdapter`、provider request id、`image/png`、`1024x1024`、图片 bytes `1331691`。

验证结果（2026-05-18 / 2026-05-19）:

- `uv run pytest tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py -v`: 通过，`13 passed`。
- `uv run pytest tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py -v`: 通过，`23 passed`。
- `uv run pytest tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py -v`: 通过，`29 passed`。
- `uv run ruff check app/core/config.py app/integrations/ai_render app/domains/rendering/pipeline.py app/workers/tasks.py tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py`: 通过。
- `uv run ruff check app/core/config.py app/integrations/ai_render app/domains/rendering/pipeline.py app/domains/rendering/control_maps.py app/workers/tasks.py tests/integrations/test_openai_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py`: 通过。
- `uv run ruff check app/core/config.py app/integrations/ai_render app/domains/rendering/pipeline.py app/domains/rendering/control_maps.py app/workers/tasks.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/workers/test_mock_render_pipeline.py tests/domains/test_control_maps.py`: 通过。
- `git diff --check`: 通过。

### 任务 O9: 质量检查最小闭环

状态: 已完成

任务级实施计划: [260518-task-O9-质量检查最小闭环-implementation-plan.md](260518-task-O9-质量检查最小闭环-implementation-plan.md)

目标: 增加 `QualityChecker` 边界，拦截不可访问、尺寸异常或场景缺失的结果资产。

- [x] 新增 `BasicQualityChecker`，覆盖空图、尺寸异常、非公开 URL 和成功场景缺失资产。
- [x] pipeline 在写入 `RenderAsset` 前执行质量检查，不合格场景转为 `FAILED`。
- [x] worker 默认启用质量检查器。
- [x] 完成质量检查和 worker pipeline 回归验证。

验证结果（2026-05-18）:

- `uv run pytest tests/domains/test_render_quality.py tests/workers/test_mock_render_pipeline.py -v`: 通过，`16 passed`。
- `uv run ruff check app/domains/rendering/quality.py app/domains/rendering/pipeline.py app/workers/tasks.py tests/domains/test_render_quality.py tests/workers/test_mock_render_pipeline.py`: 通过。
- `git diff --check`: 通过。

### 任务 O10: 渲染任务排队与过期驱动

状态: 已完成

任务级实施计划: [260518-task-O10-渲染任务排队与过期驱动-implementation-plan.md](260518-task-O10-渲染任务排队与过期驱动-implementation-plan.md)

目标: 明确排队中状态表达，并增加定时任务驱动长时间未完成任务进入 `EXPIRED`。

- [x] 新增 `QUEUED` 渲染任务状态，创建任务后明确进入排队中。
- [x] worker 从 `QUEUED` 推进到 `RENDERING`。
- [x] 新增 `expire_stale_jobs()` 和 Celery beat task，定期将超时 active 任务推进到 `EXPIRED`。
- [x] 新增 Alembic migration 更新 `render_jobs.status` check constraint。
- [x] 导出 OpenAPI、生成 API client，并补齐小程序和管理端状态映射。

验证结果（2026-05-18）:

- `uv run pytest tests/domains/test_render_status.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/workers/test_mock_render_pipeline.py tests/api/test_openapi_contract.py -v`: 通过，`59 passed`。
- `uv run ruff check app/core/config.py app/db/models.py app/domains/rendering app/workers tests/domains/test_render_status.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/workers/test_mock_render_pipeline.py`: 通过。
- `AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o10-queued-expiry-upgrade.db uv run alembic upgrade head`: 通过。
- `npm --prefix packages/api-client run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `npm --prefix apps/admin-web run typecheck`: 通过。
- `npm --prefix apps/admin-web run lint`: 通过。
- `git diff --check`: 通过。

### 任务 O11: shared-contracts 漂移检查

状态: 已完成

任务级实施计划: [260519-task-O11-shared-contracts漂移检查-implementation-plan.md](260519-task-O11-shared-contracts漂移检查-implementation-plan.md)

目标: 增加自动检查，避免 `packages/shared-contracts` 中的业务常量与后端/OpenAPI 契约漂移。

- [x] 后端 OpenAPI 暴露 `StyleCode` enum。
- [x] `StyleTemplate.code` 改为引用 `StyleCode`。
- [x] shared-contracts 增加 `check:openapi-drift` 脚本，校验 `STYLE_CODES` 是 OpenAPI `StyleCode` enum 的子集。
- [x] 根 `package.json` 增加 `check:openapi-drift` 转调入口。
- [x] 导出 OpenAPI、生成 API client，并完成后端和包验证。

验证结果（2026-05-19）:

- `uv run pytest tests/api/test_openapi_contract.py tests/domains/test_style_templates.py tests/api/test_style_template_routes.py -v`: 通过，`15 passed`。
- `uv run ruff check app/domains/styles/schemas.py tests/api/test_openapi_contract.py`: 通过。
- `npm --prefix packages/shared-contracts run check:openapi-drift`: 通过。
- `npm --prefix packages/shared-contracts run typecheck`: 通过。
- `npm --prefix packages/api-client run typecheck`: 通过。
- `git diff --check`: 通过。

### 任务 O12: 文档体系收敛

状态: 已完成

任务级实施计划: [260519-task-O12-文档体系收敛-implementation-plan.md](260519-task-O12-文档体系收敛-implementation-plan.md)

目标: 明确主计划、优化总计划和 `docs/project-progress.md` 的职责，降低文档失同步风险。

- [x] `docs/project-progress.md` 已明确为阶段性盘点 / 历史归档，不作为实时任务状态源。
- [x] 主实施计划已明确作为当前开发任务状态主索引。
- [x] 本优化总计划已明确作为 O1-O13 实时任务状态源。
- [x] 完成文档关键词检查和 `git diff --check` 验证。

验证结果（2026-05-19）:

- `rg -n "阶段性盘点|实时任务状态源|后 MVP 系统优化总计划|project-progress" docs/project-progress.md docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`: 通过。
- `git diff --check`: 通过。

### 任务 O13: 本地依赖瘦身评估

状态: 已完成

任务级实施计划: [260519-task-O13-本地依赖瘦身评估-implementation-plan.md](260519-task-O13-本地依赖瘦身评估-implementation-plan.md)

目标: 让本地最小 demo 尽量少依赖可选服务，同时保留真实 worker 所需的 Celery/Redis 能力。

- [x] 新增 `inline` 渲染队列，轻量模式下 API 创建任务可直接推进 mock 渲染流水线。
- [x] `scripts/start-local.sh` 默认改为轻量模式，使用 SQLite、local storage 和 inline queue，不启动 Docker、Redis、Celery worker 或 MinIO。
- [x] 保留 `--full` 完整 worker 模式，并通过 `--with-minio` 显式启用 MinIO。
- [x] `.env.example`、根 `package.json`、Docker Compose profile 和本地 runbook 已同步更新。

验证结果（2026-05-19）:

- `uv run pytest tests/api/test_render_job_routes.py tests/workers/test_mock_render_pipeline.py -v`: 通过，`24 passed`。
- `uv run ruff check app/core/config.py app/domains/rendering/router.py app/domains/rendering/service.py app/workers/tasks.py tests/api/test_render_job_routes.py tests/workers/test_mock_render_pipeline.py`: 通过。
- `bash -n scripts/start-local.sh`: 通过。
- `scripts/start-local.sh --check`: 通过。
- `scripts/start-local.sh --full --check`: 通过。
- `scripts/start-local.sh --full --with-minio --check`: 通过。
- `git diff --check`: 通过。

### 任务 O14: 真实 AI 渲染端到端验收

状态: 已完成

任务级实施计划: [260520-task-O14-真实AI渲染端到端验收-implementation-plan.md](260520-task-O14-真实AI渲染端到端验收-implementation-plan.md)

目标: 使用当前 Token Plan 图片生成配置，跑通 API 创建任务、inline worker 真实出图、控制图和场景图写入 local storage、用户/管理端查询结果的端到端验收闭环。

- [x] 新增显式 live smoke 脚本，避免普通测试误触发真实供应商费用。
- [x] 执行真实端到端验收。
- [x] 记录验收结果并同步计划状态。

验证结果（2026-05-20）:

- `uv run python scripts/live_render_e2e_smoke.py`: 通过，任务状态 `SUCCEEDED`，完成场景 `2`，失败场景 `0`，场景资产 `2`，控制图 `3`，场景尺寸 `1024x1024`，管理端可见。
- `uv run ruff check scripts/live_render_e2e_smoke.py`: 通过。
- `uv run python -m py_compile scripts/live_render_e2e_smoke.py`: 通过。
- `git diff --check`: 通过。

### 任务 O15: 真实出图质检与提示词调优

状态: 已完成

任务级实施计划: [260520-task-O15-真实出图质检与提示词调优-implementation-plan.md](260520-task-O15-真实出图质检与提示词调优-implementation-plan.md)

目标: 在 O14 真实链路跑通之后，新增显式手动执行的真实出图评估脚本，保存小批量真实效果图和质检报告，为人工验收和提示词调优提供可复盘样本。

- [x] 新增真实出图评估报告辅助模块和单元测试。
- [x] 新增手动真实出图评估脚本。
- [x] 执行真实评估并记录图片、报告路径和检查结果。
- [x] 同步更新任务状态和后续建议。

验证结果（2026-05-20）:

- `uv run pytest tests/domains/test_render_live_evaluation.py -v`: 通过，`2 passed`。
- `uv run ruff check app/domains/rendering/live_evaluation.py scripts/evaluate_real_render_outputs.py tests/domains/test_render_live_evaluation.py`: 通过。
- `uv run python -m py_compile scripts/evaluate_real_render_outputs.py`: 通过。
- `uv run python scripts/evaluate_real_render_outputs.py --max-cases 2`: 通过，生成 `2` 张真实效果图，自动检查 `2` 通过、`0` 失败。
- `git diff --check`: 通过。

真实评估产出:

- 输出目录: `/private/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o15-render-eval-20qjpdz2`
- 报告: `/private/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o15-render-eval-20qjpdz2/report.md`
- 样本: `living-room-modern-minimal.png` 和 `master-bedroom-warm-wood.png`，均为 `image/png`、`1024x1024`，自动检查通过。

### 任务 O16: 结构约束提示词增强

状态: 已完成

任务级实施计划: [260520-task-O16-结构约束提示词增强-implementation-plan.md](260520-task-O16-结构约束提示词增强-implementation-plan.md)

目标: 将 O7 空间模型摘要转成可读结构约束句，随 `AiRenderRequest` 传给真实 AI 渲染适配器，并在 O15 评估报告中记录约束内容，方便后续提示词调优和有/无约束对比。

- [x] 新增空间模型结构约束生成逻辑和测试。
- [x] pipeline 将每个场景的结构约束传给 renderer。
- [x] OpenAI Images 和 Token Plan adapter 将结构约束写入 prompt。
- [x] 评估脚本和报告记录请求约束。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `uv run pytest tests/domains/test_control_maps.py tests/workers/test_mock_render_pipeline.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/domains/test_render_live_evaluation.py -v`: 通过，`32 passed`。
- `uv run ruff check app/integrations/ai_render/base.py app/integrations/ai_render/openai_images.py app/integrations/ai_render/token_plan_images.py app/domains/rendering/control_maps.py app/domains/rendering/pipeline.py app/domains/rendering/live_evaluation.py scripts/evaluate_real_render_outputs.py tests/domains/test_control_maps.py tests/workers/test_mock_render_pipeline.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/domains/test_render_live_evaluation.py`: 通过。
- `uv run python -m py_compile scripts/evaluate_real_render_outputs.py`: 通过。
- `uv run python scripts/evaluate_real_render_outputs.py --max-cases 1`: 通过，生成 `1` 张带结构约束的真实效果图，自动检查通过，`layout_constraint_count=4`。
- `git diff --check`: 通过。

真实评估产出:

- 输出目录: `/private/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o15-render-eval-ncf2yz5a`
- 报告: `/private/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o15-render-eval-ncf2yz5a/report.md`
- 样本: `living-room-modern-minimal.png`，`image/png`，`1024x1024`，自动检查通过。

### 任务 O16.1: 渲染资产 ID 长度修复

状态: 已完成

任务级实施计划: [260520-task-O16.1-渲染资产ID长度修复-implementation-plan.md](260520-task-O16.1-渲染资产ID长度修复-implementation-plan.md)

目标: 修复微信开发者工具真实创建渲染任务时，PostgreSQL 因 `render_assets.id` 超过 `VARCHAR(36)` 长度限制导致创建任务 500 的问题。

- [x] 新增资产 ID 长度回归测试。
- [x] pipeline 使用标准 UUID 生成 `RenderAsset.id`。
- [x] 执行回归验证并同步状态。

验证结果（2026-05-20）:

- `uv run pytest tests/workers/test_mock_render_pipeline.py::test_render_pipeline_uses_uuid_sized_asset_ids -v`: 先失败后通过，覆盖 `render_assets.id` 长度不超过 36 位。
- `uv run pytest tests/workers/test_mock_render_pipeline.py -v`: 通过，`16 passed`。
- `uv run ruff check app/domains/rendering/pipeline.py tests/workers/test_mock_render_pipeline.py`: 通过。
- `git diff --check`: 通过。

### 任务 O16.2: 渲染任务用户提示优化

状态: 已完成

任务级实施计划: [260520-task-O16.2-渲染任务用户提示优化-implementation-plan.md](260520-task-O16.2-渲染任务用户提示优化-implementation-plan.md)

目标: 修复微信开发者工具创建渲染任务失败时，小程序直接展示 `接口请求失败（409）` 或类似系统错误的问题，改为用户可理解的中文提示。

- [x] 后端额度不足返回明确业务 `detail`。
- [x] 小程序 API 层对 409/500 提供友好兜底提示。
- [x] 执行验证并同步状态。

验证结果（2026-05-20）:

- `uv run pytest tests/api/test_render_job_routes.py::test_create_render_job_route_returns_409_when_quota_exceeded -v`: 先失败后通过。
- `uv run pytest tests/api/test_render_job_routes.py -v`: 通过，`10 passed`。
- `npm run validate:ui`: 通过。
- `npm run typecheck`: 通过。
- `npm run lint`: 通过。
- `uv run ruff check app/domains/rendering/router.py tests/api/test_render_job_routes.py`: 通过。
- `git diff --check`: 通过。
