# 任务 5 用户身份与每日额度实施计划

> **给智能体执行者的要求:** 必需子技能：使用 `superpowers:executing-plans` 按任务逐项执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 实现 MVP 本地模式下的模拟微信登录、手机号绑定、每日额度查询和额度扣减服务，让后续渲染任务创建可以复用用户与额度能力。

**架构:** 用户身份逻辑放在 `app.domains.users`，额度逻辑放在 `app.domains.quotas`。Router 只处理 HTTP 入参、依赖注入和错误映射；服务层负责 SQLAlchemy 持久化、幂等逻辑和领域错误。当前任务只实现本地 mock session token，不引入真实微信鉴权、JWT、鉴权 middleware 或 RBAC。

**技术栈:** Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2.x、pytest、FastAPI TestClient。

---

## 范围

本计划只覆盖主 MVP 实施计划中的任务 5：

- 实现模拟微信登录接口 `POST /api/v1/auth/mock-wechat-login`。
- 实现手机号绑定接口 `POST /api/v1/users/me/phone`。
- 实现额度读取接口 `GET /api/v1/quotas/me/today`。
- 实现每日额度扣减服务，写入 `DailyQuotaLedger`。
- 测试首次扣减、达到每日上限、超额拒绝、同一渲染任务 ID 幂等。

本任务不得实现真实微信登录、真实 session 鉴权、用户权限系统、渲染任务创建、风格模板、worker 流水线或前端页面。

## 文件

- 修改: `apps/api/app/core/config.py`
- 修改: `.env.example`
- 修改: `apps/api/app/domains/users/router.py`
- 修改: `apps/api/app/domains/users/schemas.py`
- 新增: `apps/api/app/domains/users/service.py`
- 新增: `apps/api/app/domains/quotas/__init__.py`
- 新增: `apps/api/app/domains/quotas/router.py`
- 新增: `apps/api/app/domains/quotas/schemas.py`
- 新增: `apps/api/app/domains/quotas/service.py`
- 修改: `apps/api/app/main.py`
- 修改: `apps/api/tests/api/test_openapi_contract.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 测试: `apps/api/tests/domains/test_user_service.py`
- 测试: `apps/api/tests/domains/test_quota_service.py`
- 测试: `apps/api/tests/api/test_user_quota_routes.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/project-progress.md`
- 修改: `docs/superpowers/plans/2026-05-04-task-5-user-identity-daily-quota-implementation-plan.md`

## 数据契约

用户接口：

- `POST /api/v1/auth/mock-wechat-login`
  - 请求：`{"openid":"mock-openid-001"}`
  - 响应：`{"user_id":"<uuid>","session_token":"mock-session:<user_id>"}`
  - 行为：若 openid 已存在则复用用户；不存在则创建用户。
- `POST /api/v1/users/me/phone`
  - MVP 暂无真实鉴权，使用 `X-Mock-User-Id` header 定位当前用户。
  - 请求：`{"phone":"13800000000"}`
  - 响应：`CurrentUser`

额度接口：

- `GET /api/v1/quotas/me/today`
  - MVP 暂无真实鉴权，使用 `X-Mock-User-Id` header 定位当前用户。
  - 响应字段：`daily_limit`、`used`、`remaining`
  - 每日免费额度来自 `Settings.daily_free_quota`，默认值为 `1`。

额度服务：

- 扣减额度通过新增 `DailyQuotaLedger` 行实现，扣减行 `delta=-1`，原因使用 `render_job_create`。
- `used` 按当天 `delta < 0` 的绝对值汇总。
- 当 `remaining == 0` 时抛出 `QuotaExceededError`。
- 当同一个 `user_id + quota_date + render_job_id` 已存在扣减记录时，重复扣减必须幂等返回当前额度摘要，不再新增 ledger 行。

## 任务 5.1: 添加配置与配额 Schema

**文件:**

- 修改: `apps/api/app/core/config.py`
- 修改: `.env.example`
- 新增: `apps/api/app/domains/quotas/__init__.py`
- 新增: `apps/api/app/domains/quotas/schemas.py`
- 测试: `apps/api/tests/domains/test_quota_service.py`

- [x] **步骤 1: 编写失败的配置和配额 schema 测试**

新增 `apps/api/tests/domains/test_quota_service.py`，先覆盖 `Settings().daily_free_quota == 1`，并导入 `QuotaSummary`。测试应断言 `QuotaSummary(daily_limit=1, used=0, remaining=1)` 可正常构造。

- [x] **步骤 2: 运行失败的配置和配额 schema 测试**

运行：

```bash
cd apps/api
uv run pytest tests/domains/test_quota_service.py -v
```

预期：失败，因为 `Settings.daily_free_quota` 和 `app.domains.quotas.schemas` 尚不存在。

- [x] **步骤 3: 添加每日额度配置**

在 `apps/api/app/core/config.py` 的 `Settings` 中添加：

- `daily_free_quota: int = 1`

在 `.env.example` 中添加：

- `AI_INTERIOR_DAILY_FREE_QUOTA=1`

- [x] **步骤 4: 添加配额响应 schema**

创建 `apps/api/app/domains/quotas/__init__.py` 和 `apps/api/app/domains/quotas/schemas.py`。`schemas.py` 定义 `QuotaSummary`，字段为：

- `daily_limit: int`
- `used: int`
- `remaining: int`

- [x] **步骤 5: 运行配置和配额 schema 测试**

运行：

```bash
cd apps/api
uv run pytest tests/domains/test_quota_service.py -v
```

预期：当前 schema 与配置相关测试通过，后续服务行为测试尚未添加。

## 任务 5.2: 实现用户服务

**文件:**

- 新增: `apps/api/app/domains/users/service.py`
- 测试: `apps/api/tests/domains/test_user_service.py`

- [x] **步骤 1: 编写失败的用户服务测试**

新增 `apps/api/tests/domains/test_user_service.py`，使用内存 SQLite session。覆盖：

- `mock_wechat_login("mock-openid-001")` 首次调用创建用户并返回 `mock-session:<user_id>`。
- 使用相同 openid 再次登录复用同一个用户 ID，不新增用户。
- `bind_phone(user_id, "13800000000")` 更新用户手机号并返回 `CurrentUser`。
- 未知 user ID 绑定手机号抛出 `UserNotFoundError`。

- [x] **步骤 2: 运行失败的用户服务测试**

运行：

```bash
cd apps/api
uv run pytest tests/domains/test_user_service.py -v
```

预期：失败，因为 `app.domains.users.service` 尚不存在。

- [x] **步骤 3: 实现用户服务**

创建 `apps/api/app/domains/users/service.py`，定义：

- `UserNotFoundError`
- `UserService`
- `mock_wechat_login(openid)`
- `bind_phone(user_id, phone)`
- `get_user(user_id)`

使用 `uuid.uuid4()` 创建用户 ID。session token 使用确定性本地格式 `mock-session:<user_id>`。本任务不引入真实 token 签名或过期逻辑。

- [x] **步骤 4: 运行用户服务测试**

运行：

```bash
cd apps/api
uv run pytest tests/domains/test_user_service.py -v
```

预期：通过。

## 任务 5.3: 实现额度服务

**文件:**

- 新增: `apps/api/app/domains/quotas/service.py`
- 测试: `apps/api/tests/domains/test_quota_service.py`

- [x] **步骤 1: 扩展失败的额度服务测试**

在 `apps/api/tests/domains/test_quota_service.py` 中新增行为测试，使用内存 SQLite session，并先创建一个 `User`。覆盖：

- `get_today_quota(user_id)` 初始返回 `daily_limit=1`、`used=0`、`remaining=1`。
- `deduct_for_render_job(user_id, render_job_id="render-job-001")` 首次扣减成功，返回 `used=1`、`remaining=0`。
- 已达到上限后，使用不同 `render_job_id` 再扣减抛出 `QuotaExceededError`。
- 使用相同 `render_job_id` 重复扣减不新增 ledger 行，仍返回 `used=1`、`remaining=0`。
- 未知 user ID 查询或扣减抛出 `UserNotFoundError`。

- [x] **步骤 2: 运行失败的额度服务测试**

运行：

```bash
cd apps/api
uv run pytest tests/domains/test_quota_service.py -v
```

预期：失败，因为 `app.domains.quotas.service` 尚不存在或行为未实现。

- [x] **步骤 3: 实现额度服务**

创建 `apps/api/app/domains/quotas/service.py`，定义：

- `QuotaExceededError`
- `QuotaService`
- `get_today_quota(user_id)`
- `deduct_for_render_job(user_id, render_job_id)`

服务构造函数接收 `db_session` 和 `daily_limit`。扣减日期使用当前 UTC 日期。通过查询 `DailyQuotaLedger` 判断已用额度和重复 `render_job_id`。本任务不新增数据库唯一约束，避免扩展迁移范围。

- [x] **步骤 4: 运行额度服务测试**

运行：

```bash
cd apps/api
uv run pytest tests/domains/test_quota_service.py -v
```

预期：通过。

## 任务 5.4: 接入用户与额度路由

**文件:**

- 修改: `apps/api/app/domains/users/router.py`
- 新增: `apps/api/app/domains/quotas/router.py`
- 修改: `apps/api/app/main.py`
- 测试: `apps/api/tests/api/test_user_quota_routes.py`
- 测试: `apps/api/tests/api/test_openapi_contract.py`

- [x] **步骤 1: 编写失败的用户与额度路由测试**

新增 `apps/api/tests/api/test_user_quota_routes.py`。使用 FastAPI TestClient，并把数据库 session dependency 覆盖为内存 SQLite。覆盖：

- `POST /api/v1/auth/mock-wechat-login` 返回 HTTP 200、用户 ID 和 `mock-session:` token。
- `POST /api/v1/users/me/phone` 使用 `X-Mock-User-Id` 绑定手机号，返回 `CurrentUser`。
- 未带 `X-Mock-User-Id` 调用手机号绑定返回 HTTP 401。
- `GET /api/v1/quotas/me/today` 使用 `X-Mock-User-Id` 返回 `daily_limit`、`used`、`remaining`。

- [x] **步骤 2: 运行失败的用户与额度路由测试**

运行：

```bash
cd apps/api
uv run pytest tests/api/test_user_quota_routes.py -v
```

预期：失败，因为用户路由仍返回 `501`，额度路由尚未挂载。

- [x] **步骤 3: 接入用户路由服务**

修改 `apps/api/app/domains/users/router.py`：

- 使用 `Annotated` + `Depends` 注入 `get_db_session` 和 `UserService`。
- `mock_wechat_login` 调用 `UserService.mock_wechat_login`。
- `bind_phone` 从 `X-Mock-User-Id` header 读取当前用户 ID，缺失返回 `401`，未知用户返回 `404`。
- `list_admin_users` 保持 `501`，因为管理端用户列表不属于任务 5 的 MVP 用户自助链路。

- [x] **步骤 4: 新增额度路由并挂载**

创建 `apps/api/app/domains/quotas/router.py`：

- `GET /api/v1/quotas/me/today`
- 从 `X-Mock-User-Id` header 读取当前用户 ID。
- 注入 `QuotaService`，使用 `Settings.daily_free_quota`。
- 缺失 header 返回 `401`，未知用户返回 `404`。

修改 `apps/api/app/main.py`，include quotas router。

- [x] **步骤 5: 运行用户、额度路由和 OpenAPI 测试**

运行：

```bash
cd apps/api
uv run pytest tests/api/test_user_quota_routes.py tests/api/test_openapi_contract.py -v
```

预期：通过，且 OpenAPI 中包含 `/api/v1/quotas/me/today`。

- [x] **步骤 6: 导出 OpenAPI 并生成 API client**

运行：

```bash
cd apps/api
uv run python scripts/export_openapi.py
cd ../../packages/api-client
npm run generate
npm run typecheck
```

预期：`packages/api-client/openapi.json` 和 `packages/api-client/src/generated/schema.d.ts` 已更新，API client 类型检查通过。

## 任务 5.5: 最终验证与文档更新

**文件:**

- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/project-progress.md`
- 修改: `docs/superpowers/plans/2026-05-04-task-5-user-identity-daily-quota-implementation-plan.md`

- [x] **步骤 1: 运行任务 5 验证集合**

运行：

```bash
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py tests/integrations/test_kujiale_mock.py tests/domains/test_floorplan_service.py tests/api/test_floorplan_routes.py tests/domains/test_user_service.py tests/domains/test_quota_service.py tests/api/test_user_quota_routes.py -v
uv run ruff check app/core/config.py app/domains/users app/domains/quotas app/main.py tests/domains/test_user_service.py tests/domains/test_quota_service.py tests/api/test_user_quota_routes.py
cd ../../packages/api-client
npm run typecheck
```

预期：测试全部通过；任务 5 涉及文件的 Ruff 检查通过。

- [x] **步骤 2: 更新主 MVP 计划中的任务状态**

验证通过后，更新主 MVP 计划：

- 将任务 5 `状态:` 改为 `已完成`。
- 将任务 5 步骤 1 到步骤 5 标记为 `- [x]`。
- 将下一项任务标记移动到任务 6，设置为 `状态: 未开始（下一项）`。

- [x] **步骤 3: 更新本任务级计划**

将本文件中已完成的步骤标记为 `- [x]`。未验证或阻塞的步骤保持未勾选，并在最终交付说明中记录阻塞原因。

- [x] **步骤 4: 更新项目进度**

更新 `docs/project-progress.md`，记录任务 5 已完成，概述用户身份、手机号绑定、额度查询和额度扣减服务，并列出已通过的验证命令。

- [x] **步骤 5: 最终交付说明**

交付说明必须包含：

- 完成了什么。
- 修改了哪些关键文件。
- 执行了哪些验证命令和结果。
- 主实施计划和本任务级计划是否已更新。
- 是否存在遗留阻塞或下一步建议。
