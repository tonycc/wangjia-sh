# P0-01 身份基础实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`(推荐)或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox(`- [ ]`)跟踪状态。

状态: 未开始

**目标:** 建立统一 identity 域数据底座,包含租户、membership、role/permission、客户端、会话 token 基础表、模块授权与 identity audit,为 P0-02 的鉴权接口和后续供应链业务域提供稳定模型。

**架构:** 后端新增 `identity` domain;所有身份与租户基础表先通过 SQLAlchemy model + Alembic migration 落地;seed 只创建平台/租户最小默认角色,业务角色由租户管理员在 p0-04 自建。

**技术栈:** FastAPI、SQLAlchemy 2、Alembic、PostgreSQL、pytest、ruff。

**上游依据:** [主 spec §9.2 Phase 0](../specs/2026-06-05-supply-chain-extension-design.md#92-phase-0iam--租户--权限基础1-2-周)、[主 spec §10.6](../specs/2026-06-05-supply-chain-extension-design.md#106-附录subject-边界与-c-端身份演进记录v30)、[L3 ref §2.1](../specs/2026-06-05-supply-chain-extension-l3-reference.md#21-identity-域表-schema)、[L3 ref §2.14](../specs/2026-06-05-supply-chain-extension-l3-reference.md#214-phase-0-退出-checklist)。

---

## 范围

- 新增 identity 域 12 张表:`identity_users`、`tenants`、`tenant_memberships`、`tenant_membership_roles`、`tenant_module_access`、`app_clients`、`roles`、`permissions`、`role_permissions`、`user_sessions`、`refresh_tokens`、`identity_audit_events`。
- 新增 `TenantScopedBase`、`PlatformBase`、`_AuditedBase` 基类或等价复用方式。
- Seed 默认 tenant、5 个 app client(3 个启用 + 2 个 disabled wechat 占位)、15 个 permission、2 个 seed role(`platform-admin`、`tenant-admin`)、默认模块授权。
- 新增 `SubjectScope` 四值:`platform` / `tenant` / `anonymous` / `consumer`;本期只保留 consumer 占位,不建立 C 端用户表。
- 建立 identity-aware audit service,支持 subject 四元组写入;consumer scope 写入明确拒绝。
- 采用 IAM 干净切换策略:后台与供应链入口统一使用 `identity_users` / `user_sessions` / JWT / permission dependency,不保留旧 admin session 兼容路径。

## 不做

- 不实现登录、refresh、select-tenant、permission dependency 或任何 HTTP API;这些属于 p0-02。
- 不实现 supply-web 登录页、会话页、菜单过滤;这些属于 p0-03。
- 不实现租户自定义 role UI;这些属于 p0-04。
- 不创建 `consumer_users`、`tenant_app_bindings`、`consumer_sessions`、`consumer_audit_events`。
- 不 seed 材料管理员、算量员等业务角色;这些角色由 p0-04 在租户内创建。

## 预计涉及文件

- `apps/api/app/domains/identity/__init__.py`
- `apps/api/app/domains/identity/models.py`
- `apps/api/app/domains/identity/audit_schemas.py`
- `apps/api/app/domains/identity/audit_service.py`
- `apps/api/app/domains/identity/seed.py`
- `apps/api/app/db/base.py`
- `apps/api/app/db/models.py`
- `apps/api/alembic/versions/<revision>_add_identity_foundation.py`
- `apps/api/tests/domains/identity/test_identity_models.py`
- `apps/api/tests/domains/identity/test_identity_seed.py`
- `apps/api/tests/domains/identity/test_identity_audit_service.py`
- 如仓库已有旧 admin 鉴权抽象:`apps/api/app/domains/admin/*` 中仅允许停止引用或改为新 identity thin wrapper,不做双写桥接

## 实施步骤

- [ ] 1. 阅读现有 SQLAlchemy/Alembic/model 注册方式,确认 model import、UUID、时间戳、软删除、审计字段的本地约定。
- [ ] 2. 新增或复用 `PlatformBase` / `TenantScopedBase` / `_AuditedBase`,并用单元测试覆盖字段、默认值、tenant 约束和审计字段。
- [ ] 3. 实现 12 张 identity 表 model,严格按 L3 ref 定义唯一约束、索引、FK、nullable、status 字段和 `roles.scope` / `roles.tenant_id` / `roles.is_system`。
- [ ] 4. 为 `roles` 实现 platform role 与 tenant role 的唯一约束:platform role code 全局唯一,tenant role code 在同一 tenant 内唯一。
- [ ] 5. 为 `tenant_membership_roles` 实现约束:禁止 tenant membership 绑定 platform-scoped role;tenant-scoped role 只能绑定同 tenant membership。
- [ ] 6. 新增 Alembic migration,确保本地开发库与 CI 数据库均可 upgrade;若使用 PostgreSQL partial index,在 migration 中显式命名。
- [ ] 7. 实现 seed 逻辑:默认 tenant、5 个 app client、15 个 permission、2 个 seed role、role-permissions、默认 `tenant_module_access(module_code='supply', enabled=true)`。
- [ ] 8. 实现 `SubjectScope` 与 identity audit schema/service;`CONSUMER` 写入返回 `NotImplementedError`,避免本期误用。
- [ ] 9. 定义 IAM 干净切换边界:旧 `admin_sessions` 不再作为 API 鉴权来源;如保留旧函数名,内部也只能读取新 JWT subject。
- [ ] 10. 补齐 pytest,覆盖 migration smoke、seed 幂等、role 约束、membership-role 约束、audit 写入、consumer 拒绝写入、旧 admin session 不可用。

## 验证方式

- [ ] `cd apps/api && uv run alembic upgrade head`
- [ ] `cd apps/api && uv run pytest tests/domains/identity`
- [ ] `cd apps/api && uv run pytest tests/domains/admin tests/domains/leads tests/domains/render_jobs`
- [ ] `cd apps/api && uv run ruff check .`

## 退出条件

- [ ] 12 张 identity 表 migration 通过,开发环境和 CI 均可创建。
- [ ] `roles` 的 `tenant_id` nullable、`scope`、`is_system`、partial unique index 生效。
- [ ] `TenantScopedBase` / `PlatformBase` / `_AuditedBase` 基类或等价复用方式有测试覆盖。
- [ ] Seed 数据完整且幂等:5 app clients、15 permissions、2 seed roles、默认 tenant、模块授权。
- [ ] `SubjectScope` 含 4 个值;consumer scope audit 写入被显式拒绝。
- [ ] identity audit service 能写入 subject 四元组。
- [ ] IAM 干净切换策略落地,旧 admin session 不再作为 API 鉴权来源。
