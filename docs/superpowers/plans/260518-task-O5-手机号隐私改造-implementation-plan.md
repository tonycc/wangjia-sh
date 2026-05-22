# 任务 O5 手机号隐私改造 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 手机号不再作为默认明文数据在 API 响应和前端展示中流转，管理端用户和线索列表默认只展示脱敏手机号。

**Architecture:** 新增隐私 helper 统一处理手机号脱敏和 HMAC hash。O5 初始实施曾将 `phone` 字段语义改为“脱敏手机号”；该落库口径已在 O5.1 中修正为 `phone` 保存完整手机号、`phone_hash` 保存 hash、默认 API 响应返回脱敏手机号。本任务不实现完整手机号导出能力。

**Tech Stack:** Python 标准库 `hmac/hashlib`、Pydantic schema、SQLAlchemy、Alembic、pytest、OpenAPI、Vue 3 管理端、微信原生小程序 TypeScript。

**状态:** 已完成

**口径修正:** 最终生效口径见 [260518-task-O5.1-手机号完整落库与默认脱敏展示修正-implementation-plan.md](260518-task-O5.1-手机号完整落库与默认脱敏展示修正-implementation-plan.md)。数据库 `phone` 字段必须保留完整手机号，默认展示和默认 API 响应使用脱敏手机号。

---

## 1. 文件范围

- 新增: `apps/api/app/core/privacy.py`
- 修改: `apps/api/app/core/config.py`
- 修改: `.env.example`
- 修改: `apps/api/app/db/models.py`
- 新增: `apps/api/app/db/migrations/versions/260518_add_phone_hash_columns.py`
- 修改: `apps/api/app/domains/users/service.py`
- 修改: `apps/api/app/domains/users/router.py`
- 修改: `apps/api/app/domains/users/schemas.py`
- 修改: `apps/api/app/domains/leads/service.py`
- 修改: `apps/api/app/domains/leads/schemas.py`
- 修改: `apps/api/tests/db/test_models.py`
- 修改: `apps/api/tests/domains/test_user_service.py`
- 修改: `apps/api/tests/domains/test_leads.py`
- 修改: `apps/api/tests/api/test_user_quota_routes.py`
- 修改: `apps/api/tests/api/test_wechat_auth_routes.py`
- 修改: `apps/api/tests/api/test_lead_routes.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.ts`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260518-task-O5-手机号隐私改造-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写模型 phone_hash 红测**

  修改 `apps/api/tests/db/test_models.py`，断言:

  ```python
  assert "phone_hash" in users.columns
  assert "phone_hash" in consult_leads.columns
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/db/test_models.py::test_metadata_contains_phone_privacy_columns -v
  ```

  预期: 先失败，因为模型尚未声明 `phone_hash`。

  结果: 已完成。红测确认失败，`users` 和 `consult_leads` 均缺少 `phone_hash` 列。

- [x] **步骤 2: 写用户手机号脱敏/hash 红测**

  修改 `apps/api/tests/domains/test_user_service.py`，断言绑定手机号后:

  ```python
  assert user.phone == "138****0000"
  assert stored.phone == "13800000000"
  assert stored.phone_hash
  assert stored.phone_hash != "13800000000"
  ```

  并新增 `list_admin_users()` 测试，确认管理端列表只返回脱敏手机号。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_user_service.py -v
  ```

  预期: 先失败，因为当前仍明文返回手机号，且管理端用户列表服务尚不存在。

  结果: 已完成。红测确认失败，绑定手机号仍返回 `13800000000`，且 `UserService.list_admin_users()` 尚不存在。O5.1 已补充断言，确认最终 `users.phone` 保存完整手机号、服务响应返回脱敏手机号。

- [x] **步骤 3: 写线索手机号脱敏/hash 红测**

  修改 `apps/api/tests/domains/test_leads.py` 和 `apps/api/tests/api/test_lead_routes.py`，断言提交线索后:

  ```python
  assert stored.phone == "13800000000"
  assert stored.phone_hash
  assert lead["phone"] == "138****0000"
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_leads.py tests/api/test_lead_routes.py -v
  ```

  预期: 先失败，因为当前线索仍明文返回手机号。

  结果: 已完成。红测确认失败，线索 API 响应仍返回 `13800000000`。O5.1 已补充断言，确认最终 `consult_leads.phone` 保存完整手机号、服务响应返回脱敏手机号。

- [x] **步骤 4: 写用户 API 脱敏红测**

  修改 `apps/api/tests/api/test_user_quota_routes.py` 和 `apps/api/tests/api/test_wechat_auth_routes.py`，断言绑定手机号响应中的 `phone` 为 `138****0000`。新增或修改管理端用户列表测试，确认 `/api/v1/admin/users` 返回脱敏手机号且需要 admin token。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py -v
  ```

  预期: 先失败，因为当前响应仍返回明文手机号。

  结果: 已完成。红测确认失败，用户绑定响应仍返回明文手机号，管理端用户列表仍为 `501`。

- [x] **步骤 5: 实现隐私 helper、字段和 migration**

  新增 `apps/api/app/core/privacy.py`:

  ```python
  def mask_phone(phone: str) -> str:
      return f"{phone[:3]}****{phone[-4:]}" if len(phone) == 11 else phone

  def hash_phone(phone: str, secret: str) -> str:
      return hmac.new(secret.encode(), phone.encode(), hashlib.sha256).hexdigest()
  ```

  修改 `Settings` 增加:

  ```python
  phone_hash_secret: str = "local-phone-hash-secret"
  ```

  在 `User` 和 `ConsultLead` 模型中新增 `phone_hash`，并新增 migration 添加字段；migration 不改写已有 `phone` 值，完整手机号继续保存在 `phone` 字段。

  结果: 已完成。已新增 `privacy.py`、`phone_hash_secret` 配置、`phone_hash` 模型字段和 `260518_add_phone_hash_columns.py` migration。

- [x] **步骤 6: 改造用户和线索服务**

  用户绑定:

  - `user.phone = phone`
  - `user.phone_hash = hash_phone(phone, settings.phone_hash_secret)`
  - `phone_bound` 判断改为 `phone_hash` 或 `phone` 是否存在。
  - `list_admin_users()` 返回脱敏手机号。

  线索提交:

  - `lead.phone = request.phone`
  - `lead.phone_hash = hash_phone(request.phone, settings.phone_hash_secret)`
  - `create_lead()` 和 `list_admin_leads()` 默认响应脱敏手机号。

  结果: 已完成。用户绑定、管理端用户列表、线索提交和管理端线索列表的目标红测均已通过。

- [x] **步骤 7: 导出 OpenAPI、生成 API client 并更新小程序**

  执行:

  ```sh
  cd apps/api
  uv run python scripts/export_openapi.py
  cd ../../packages/api-client
  npm run generate
  ```

  修改小程序 `lead-submit/index.ts`，不再从 session 预填脱敏手机号到需要完整手机号的输入框。

  结果: 已完成。OpenAPI 已重新导出，API client 已重新生成；线索提交页不再把 session 中的脱敏手机号预填到完整手机号输入框。

- [x] **步骤 8: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/db/test_models.py tests/domains/test_user_service.py tests/domains/test_leads.py tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_lead_routes.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/core/config.py app/core/privacy.py app/db/models.py app/domains/users app/domains/leads tests/db/test_models.py tests/domains/test_user_service.py tests/domains/test_leads.py tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_lead_routes.py
  AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o5-phone-privacy-upgrade.db uv run alembic upgrade head
  cd ../..
  npm --prefix packages/api-client run typecheck
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  验证结果（2026-05-18）:

  - `uv run pytest tests/db/test_models.py tests/domains/test_user_service.py tests/domains/test_leads.py tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_lead_routes.py tests/api/test_openapi_contract.py -v`: 通过，`34 passed`。
  - `uv run ruff check app/core/config.py app/core/privacy.py app/db/models.py app/domains/users app/domains/leads tests/db/test_models.py tests/domains/test_user_service.py tests/domains/test_leads.py tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_lead_routes.py`: 通过。
  - `AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o5-phone-privacy-upgrade.db uv run alembic upgrade head`: 通过。
  - `npm --prefix packages/api-client run typecheck`: 通过。
  - `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
  - `npm --prefix apps/wechat-miniapp run lint`: 通过。
  - `git diff --check`: 通过。

- [x] **步骤 9: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260518-task-O5-手机号隐私改造-implementation-plan.md`

  将 O5 标记为 `已完成`，并将 O6 标记为 `未开始（下一项）`。

  更新结果（2026-05-18）:

  - 主实施计划已记录 O5 完成状态和 O6 下一项状态。
  - 后 MVP 系统优化总计划已记录 O5 完成状态和验证结果。
  - 本任务级计划已记录所有步骤完成和验证结果。
