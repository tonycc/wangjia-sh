# P0-02 认证 Token 与权限实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`(推荐)或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox(`- [ ]`)跟踪状态。

状态: 已完成

**目标:** 在 p0-01 identity 基础表之上实现统一登录、JWT access token、refresh token 轮换、租户选择、入口切换、permission dependency、租户模块授权和租户 role/membership 管理 API。

**架构:** `auth` 接口负责凭证、token 与入口上下文;`identity` 接口负责当前 subject、session、租户模块授权、租户自定义 role 与 membership-role 绑定。所有业务接口后续只依赖统一 dependency,旧 admin session 不再作为鉴权来源。

**技术栈:** FastAPI、Pydantic、SQLAlchemy 2、Alembic、PyJWT 或现有 JWT 工具、pytest、ruff、OpenAPI。

**上游依据:** [主 spec §2.2-§4.3](../specs/2026-06-05-supply-chain-extension-design.md)、[主 spec §9.2 Phase 0](../specs/2026-06-05-supply-chain-extension-design.md#92-phase-0iam--租户--权限基础1-2-周)、[L3 ref §2](../specs/2026-06-05-supply-chain-extension-l3-reference.md#2-phase-0-l3iam--租户--权限基础)。

---

## 范围

- 实现 `/api/v1/auth/*`:`login`、`refresh`、`select-tenant`、`logout`、`switch-entry`。
- 实现 `/api/v1/identity/*`:`me`、我的 session 列表/吊销、租户成员 session 列表/吊销、租户模块授权 CRUD、租户自定义 role CRUD、membership-role 覆盖式绑定。
- 签发 access token JWT,claim 含 subject、scope、client_id、tenant_id、membership_id、permission_version 等 spec 定义字段。
- refresh token 支持轮换、吊销、复用攻击检测。
- 实现四个 dependency:`require_subject`、`require_permission`、`require_platform_permission`、`require_client_id`。
- 实现 permission resolution 与 `permission_version` 校验/bump。
- 实现租户模块授权检查:禁用 supply 模块时阻断 supply-web 登录上下文与 SU 推送链路。
- 实现防提权:tenant-admin 不可创建/绑定平台权限、租户管理类高危权限或 platform role。
- 实现最少 1 个 tenant-admin 约束。
- 实现 SU 插件鉴权 smoke test。
- 全局清理旧 admin session 鉴权调用;如保留旧函数名,内部也必须委托到新 JWT subject。

## 不做

- 不新增 identity 基础表或 seed;这些属于 p0-01。
- 不实现前端登录页、session 页面或菜单过滤;这些属于 p0-03。
- 不实现 tenant role/member 管理 UI;这些属于 p0-04。
- 不实现材料、报价、分析业务接口。

## API 清单

| 接口 | 作用 | 主要鉴权 |
| --- | --- | --- |
| `POST /api/v1/auth/login` | 用户凭证登录,返回入口/租户选择状态 | 匿名 |
| `POST /api/v1/auth/refresh` | refresh token 轮换并签发新 access token | refresh token |
| `POST /api/v1/auth/select-tenant` | 多 membership 用户选择租户并签发 tenant token | 已登录 subject |
| `POST /api/v1/auth/logout` | 吊销当前 session/refresh token | 当前 session |
| `POST /api/v1/auth/switch-entry` | platform/supply 入口切换 | 当前 subject + client/scope 规则 |
| `GET /api/v1/identity/me` | 当前 subject、tenant、membership、roles、permissions | `require_subject` |
| `GET /api/v1/identity/me/sessions` | 我的会话列表 | `require_subject` |
| `DELETE /api/v1/identity/me/sessions/{session_id}` | 吊销我的某个会话 | `require_subject` |
| `GET /api/v1/identity/tenants/{tenant_id}/sessions` | 租户成员会话列表 | `tenant:member:manage` |
| `DELETE /api/v1/identity/tenants/{tenant_id}/sessions/{session_id}` | 吊销租户成员会话 | `tenant:member:manage` |
| `GET /api/v1/identity/tenants/{tenant_id}/modules` | 查询租户模块授权 | `platform:module:manage` 或 tenant 管理可读策略 |
| `PUT /api/v1/identity/tenants/{tenant_id}/modules/{module_code}` | 启停租户模块 | `platform:module:manage` |
| `GET /api/v1/identity/tenants/{tenant_id}/roles` | 列出租户角色 | `tenant:role:manage` |
| `POST /api/v1/identity/tenants/{tenant_id}/roles` | 创建租户自定义 role | `tenant:role:manage` |
| `PATCH /api/v1/identity/tenants/{tenant_id}/roles/{role_id}` | 修改租户自定义 role | `tenant:role:manage` |
| `DELETE /api/v1/identity/tenants/{tenant_id}/roles/{role_id}` | 删除租户自定义 role | `tenant:role:manage` |
| `PUT /api/v1/identity/tenants/{tenant_id}/memberships/{membership_id}/roles` | 整体覆盖成员 role 绑定 | `tenant:member:manage` |

## permission_version bump 场景

- [x] membership 启用/禁用。
- [x] membership-role 绑定变化。
- [x] 租户自定义 role 的 permission 组合变化。
- [x] 租户自定义 role 删除。
- [x] 租户模块授权启用/禁用。
- [x] identity user 禁用/锁定或恢复。
- [x] 预留:permission 自身禁用或权限点集合版本变化,本期只保留实现扩展点,不纳入退出测试。

## 实施步骤

- [x] 1. 基于 p0-01 model 建立 auth/identity service 分层:credential、token、session、permission、module access、role、membership role。
- [x] 2. 实现登录流程:单 membership 直接签发 tenant token;多 membership 返回 `TENANT_SELECTION_REQUIRED`;无 membership 或模块禁用返回明确错误。
- [x] 3. 实现 refresh token 轮换、吊销、复用攻击检测,并补充 session 失效状态。
- [x] 4. 实现 JWT 签发/校验,校验 `client_id`、scope、tenant、membership、permission_version、session 状态。
- [x] 5. 实现四个 FastAPI dependency,跨 scope 返回 `403 WRONG_SCOPE`,客户端不匹配返回 `403 WRONG_CLIENT`,权限缺失返回 `403 PERMISSION_DENIED`。
- [x] 6. 实现 `/auth/switch-entry` 5 条规则,覆盖 platform-admin、tenant subject、SU plugin、错误 client、模块禁用。
- [x] 7. 实现 `/identity/me`、我的会话、租户成员会话 API。
- [x] 8. 实现租户模块授权 CRUD;模块授权变化时 bump 该租户所有 active membership 的 `permission_version`。
- [x] 9. 实现租户自定义 role CRUD;拒绝修改/删除 `is_system=true` role,拒绝防提权权限点。
- [x] 10. 实现 membership-role 覆盖式绑定;拒绝绑定 platform role 或跨 tenant role,并保证最少 1 个 tenant-admin。
- [x] 11. 为 SU 推送链路接入 `require_client_id('su-plugin')` + `quantity:ingest` + tenant module enabled smoke 测试。
- [x] 12. 全局检索并替换旧 admin session 鉴权入口,确保后台和供应链接口都只走新 dependency。
- [x] 13. 导出 OpenAPI 并检查前端 type 生成链路是否仍可运行;如本仓库已有生成命令,从后端 schema 重新生成,不手改生成产物。

## 验证方式

- [x] `cd apps/api && uv run pytest tests/domains/identity`
- [x] `cd apps/api && uv run pytest tests/api/test_auth_identity.py`
- [x] `cd apps/api && uv run pytest tests/api/test_supply_su_auth.py`
- [x] `cd apps/api && uv run ruff check .`
- [x] 如仓库已有 OpenAPI 导出命令,执行导出并确认 `/api/v1/auth/*` 与 `/api/v1/identity/*` 均出现在 schema 中。

## 退出条件

- [x] 所有 `/api/v1/auth/*` 与 `/api/v1/identity/*` 接口实现并通过 OpenAPI 校验。
- [x] JWT 签发/校验/refresh 轮换通过 pytest;refresh token 复用攻击检测有测试。
- [x] 四个 dependency 通过 unit test;跨 scope 调用返回 `403 WRONG_SCOPE`。
- [x] 6 个本期 `permission_version` bump 场景均有测试;预留场景不要求本期测试。
- [x] 多 membership 登录、选租户、入口切换流程 e2e 通过。
- [x] 租户模块授权 CRUD 生效,并能影响登录和 SU 推送链路。
- [x] 租户自定义 role CRUD 与 membership-role 绑定满足防提权、跨租户、system role、最少 1 个 tenant-admin 约束。
- [x] 零权限新成员登录后 `GET /identity/me` 返回 `permissions: []`,访问业务 endpoint 返回 `403 PERMISSION_DENIED`。
- [x] 旧 admin session 不再能通过任何 API 鉴权。
