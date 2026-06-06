# 供应链扩展 · L3 详细设计参考

**版本**:v3.0(配套主 spec v3.0)
**日期**:2026-06-05
**配套 spec**:`docs/superpowers/specs/2026-06-05-supply-chain-extension-design.md`(v3.0)
**目的**:为各 phase plan 提供 L3 详细设计参考素材
**状态**:参考素材库,与主 spec v3.0 核心设计对齐

---

## 0. 文档定位

### 0.1 这份文档是什么

- 配套主 spec(v2.0 → v3.0)按方案 A 收敛为 L1+L2 后,L3 详细设计(API 规格、表字段、错误码、状态机细节、退出 checklist)整理到本文档
- v3.0 同步反映了"角色简化 + 租户自治 + C 端方向定稿"等主 spec 变更
- 按 phase 章节组织,每章节自包含,plan 启动时可直接复制对应章节作为起点
- 包含具体 API 规格、表 schema 字段、错误码、状态机细节、退出 checklist 等

### 0.2 使用方式

1. **plan 启动时**:从对应 phase 章节(§2 Phase 0 / §3 Phase 1 / §4 Phase 2 / §5 Phase 3)取 L3 素材作为 plan 起点
2. **plan 内可修订**:实施时若发现 L3 设计需要调整,直接在 plan 内改;本文档不强制保持同步
3. **spec L1+L2 约束**:本文档所有 L3 必须遵守主 spec v3.0 的不变量(scope 体系、subject_scope 四态(含 consumer 预留)、Outbox 模式、TenantScopedBase/PlatformBase 基类、角色简化模型、租户自治、新成员零权限等)

### 0.2.1 文档优先级(决策冲突时仲裁)

```
主 spec v3.0(L1 战略 + L2 架构 + 不变量)
       ▲
       │ plan 不能反向修改
       │
   L3 reference(本文档:API/字段/错误码细节)
       ▲
       │ plan 可以细化或临时偏离
       │
   phase plan(具体 task 拆解)
```

规则:
- **主 spec 是最高权威**:plan 与 L3 reference 都不能违反 spec 的不变量;若发现冲突,先改 spec 再下传
- **L3 reference 是参考素材**:plan 写作时从这里取材;若 plan 中决策与 L3 ref 冲突,以 plan 为准(因为 plan 经过实施验证),但偏离应在 plan 顶部 banner 说明
- **已被确认并执行的 plan**:plan 中的任务拆解可以细化 L3 ref,但**不能反向改变主 spec 的核心设计**;若实施中发现 spec 设计有问题,必须先回到 spec 修订(触发 review),再相应更新下游
- **历史版本** 不作为决策依据(本文档不维护历史)

### 0.3 与 spec 的边界

| 内容类型 | 归属 | 示例 |
|---|---|---|
| 域职责、依赖关系、技术选型 | spec | "identity 域负责统一 IAM" |
| 表的归属域 + scope 分类 | spec | "`materials_skus` 属 material 域,scope=tenant" |
| 表的具体字段、索引、约束 SQL | **L3 ref** | `code: String(64), UniqueConstraint(tenant_id, code)` |
| API 风格(URL 前缀、auth 方式) | spec | "供应链 API 用 `/api/v1/supply/*`" |
| API 完整规格(req/resp/error) | **L3 ref** | 完整 OpenAPI 风格规格 |
| 权限点清单 + 默认角色 | spec | 15 个 permission code + 2 个 seed role(v3.0) |
| Permission_version bump 触发的具体场景代码 | **L3 ref** | "角色绑定变化时执行 SQL UPDATE..." |
| Phase 目标 + plan 列表 + 高层退出条件 | spec | "Phase 0 目标:建立 IAM 基础" |
| Phase 退出 checklist 可执行项 | **L3 ref** | 具体可勾选 checklist |

---

## 1. 通用 L3(跨 phase 共享)

### 1.1 SQLAlchemy 基类完整定义

按 spec §5.2 拆两套基类(避免对全局表强加 `tenant_id`):

```python
from datetime import datetime
from sqlalchemy import String, DateTime, Integer
from sqlalchemy.orm import Mapped, mapped_column, declarative_base

Base = declarative_base()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


# 通用基础列(所有表共享)
class _AuditedBase(Base):
    __abstract__ = True
    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # UUID v7
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)  # 平台 seed 时可为 null
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 乐观锁


# 租户内业务表基类(scope='tenant')
class TenantScopedBase(_AuditedBase):
    __abstract__ = True
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # 子类必须在 __table_args__ 加 (tenant_id, ...其他) 复合索引


# 平台 / 全局 / 横切表基类(scope ∈ {platform, global, cross-cutting})
class PlatformBase(_AuditedBase):
    __abstract__ = True
    # 不带 tenant_id;若需 tenant 引用,由子类显式声明 FK
```

### 1.2 通用错误码集合

| 错误码 | HTTP | 业务语义 | 使用域 |
|---|---|---|---|
| `AUTH_INVALID` | 401 | Token 无效 / 过期 | identity, 所有需鉴权域 |
| `PERMISSION_VERSION_MISMATCH` | 401 | JWT claim 的 `permission_version` 与 DB 当前值不一致;客户端 refresh 或重新登录拿新 token(详 §2.5) | identity (refresh / require_subject) |
| `WRONG_SCOPE` | 403 | Token scope 与路由 scope 不匹配(如 platform token 调 `/api/v1/supply/*`) | identity, supply, su |
| `WRONG_CLIENT` | 403 | client_id 不符合接口约束(如 SU 推送要求 `client_id='su-plugin'`) | quote |
| `PERMISSION_DENIED` | 403 | 缺权限点 | 所有 |
| `NO_MEMBERSHIP` | 403 | 用户在目标 tenant 无 active membership | identity (login/switch-entry) |
| `MODULE_DISABLED` | 403 | 目标 tenant 未启用所需模块 | identity, su |
| `PERMISSION_PROMOTION_DENIED` | 403 | 租户自建 role 试图包含管理类 permission(`platform:*` / `tenant:role:manage` / `tenant:member:manage` / `tenant:invite`)— 防提权黑名单(v3.0,详 §2.1.6) | identity (role CRUD) |
| `SYSTEM_ROLE_IMMUTABLE` | 403 | 试图修改/删除 `is_system=True` 的平台预设 role(`platform-admin` / `tenant-admin`)| identity (role PATCH/DELETE) |
| `CROSS_TENANT_ROLE` | 403 | 试图绑定其他 tenant 的自建 role 给本租户成员(v3.0,详 §2.1.8a 业务约束) | identity (PUT memberships/.../roles) |
| `TENANT_SELECTION_REQUIRED` | 400 | 多 membership 用户未传 `tenant_id`,返回候选列表 | identity (login/switch-entry) |
| `RATE_LIMITED` | 429 | 限流命中 | quote (SU 推送) |
| `INGEST_FAILED` | 500 | 数据库写入失败 | quote |
| `NOT_FOUND` | 404 | **通用**:用于跨租户访问防护场景(故意不暴露资源是否存在,避免枚举攻击;如成员 / 会话 / 导出 不属于当前 tenant 时) | identity, quote(资源归属校验) |
| `<DOMAIN>_NOT_FOUND` | 404 | **域内**:明确告知客户端某域内资源不存在(如 `MATERIAL_NOT_FOUND` / `QUOTE_NOT_FOUND`),用于域内业务 ID 直接不存在的场景 | material, quote |
| `MATERIAL_MAPPING_CONFLICT` | 409 | SKU 映射冲突 | quote |
| `CODE_EXISTS` | 409 | 当前 tenant 内 code 已存在(类目/品牌/产品/SKU/价格表等) | material |
| `MATERIAL_IN_USE` | 409 | 产品/品牌/类目仍被 active 下游实体引用,不能软删 | material |
| `PRICE_NOT_AVAILABLE` | 409 | SKU 无当前生效价格,不能写入报价价格快照 | quote |
| `INVALID_PRICE_LIST` | 422 | 价格表请求非法(如重复 SKU、价格为负、日期范围非法) | material |
| `PRICE_LIST_NOT_DRAFT` | 409 | 非 draft 价格表不允许编辑或重复 publish | material |
| `INVALID_BOM_ITEM` | 422 | BoM 行数据异常 | quote |
| `ROLE_CODE_EXISTS` | 409 | 同 tenant 内 role.code 已存在(v3.0,租户自建 role 唯一约束) | identity (POST roles) |
| `LAST_TENANT_ADMIN_REQUIRED` | 409 | 解绑后该 tenant 将没有任何 active tenant-admin(v3.0 委派规则,详 spec §4.3);仅持有 `platform:membership:manage` 的平台 subject 可强制操作 | identity (PUT memberships/.../roles, DELETE role) |

错误响应统一格式:`{ "code": "<ERROR_CODE>", "message": "<人类可读>", "trace_id": "<...>" }`

### 1.3 完整技术栈版本

| 类别 | 选型 | 版本 |
|---|---|---|
| 后端运行时 | Python | 3.12 |
| Web 框架 | FastAPI | 复用现有版本 |
| 数据校验 | Pydantic | v2 |
| ORM | SQLAlchemy | 2.x |
| Migration | Alembic | 复用 |
| 异步任务 | Celery | 复用 |
| 缓存/队列 backend | Redis | 复用 |
| 数据库 | PostgreSQL | 复用现有版本(建议 ≥ 14 支持 `gin_trgm_ops`) |
| 对象存储 | S3 兼容(boto3) | 复用 |
| Excel 导出 | openpyxl | ≥ 3.1.5 |
| PDF 生成 | WeasyPrint | ≥ 63.0 |
| 模板渲染 | Jinja2 | ≥ 3.1.4 |
| 文件上传 | python-multipart | ≥ 0.0.12 |
| JWT 库 | PyJWT 或 python-jose | **Phase 0 plan 决定** |
| 测试 | pytest | 复用 |
| Lint | ruff | 复用 |
| 包管理 | uv | 复用 |
| 前端框架 | Vue + Vite | 3 + 5 |
| 前端语言 | TypeScript | 复用 |
| UI 组件 | Element Plus | 复用 |
| 状态管理 | Pinia | 复用 |
| 路由 | Vue Router | 复用 |
| 图表 | ECharts + vue-echarts | 按需引入 |
| 虚拟滚动 | vue-virtual-scroller | ^2.0.0-beta.8(可选,P2 决定) |
| 前端测试 | Vitest | 如现有未配置 |

---

## 2. Phase 0 L3:IAM / 租户 / 权限基础

### 2.1 identity 域表 schema

#### 2.1.1 `identity_users`(scope=global)

```python
class IdentityUser(PlatformBase):
    __tablename__ = "identity_users"
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)  # 可选
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)  # argon2/bcrypt
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")  # active|disabled|locked
    platform_permission_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # mfa_secret 等敏感字段如启用 MFA 由 plan 决定

    __table_args__ = (
        UniqueConstraint("email", name="uq_identity_users_email"),
        Index("ix_identity_users_status", "status"),
    )
```

#### 2.1.2 `tenants`(scope=platform)

```python
class Tenant(PlatformBase):
    __tablename__ = "tenants"
    code: Mapped[str] = mapped_column(String(64), nullable=False)  # URL-safe 短码
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|suspended
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("code", name="uq_tenants_code"),)
```

#### 2.1.3 `tenant_memberships`(scope=global,FK to tenants)

```python
class TenantMembership(PlatformBase):
    __tablename__ = "tenant_memberships"
    identity_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("identity_users.id"), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|disabled
    permission_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

    __table_args__ = (
        UniqueConstraint("identity_user_id", "tenant_id", name="uq_membership_user_tenant"),
        Index("ix_membership_tenant_status", "tenant_id", "status"),
    )

# membership 与 role 的多对多通过单独的 tenant_membership_roles 关联表
```

#### 2.1.4 `tenant_module_access`(scope=platform)

```python
class TenantModuleAccess(PlatformBase):
    __tablename__ = "tenant_module_access"
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    module_code: Mapped[str] = mapped_column(String(32), nullable=False)  # 本期 = 'supply_chain'
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("tenant_id", "module_code", name="uq_module_access_tenant_module"),
    )
```

#### 2.1.5 `app_clients`(scope=platform)

```python
class AppClient(PlatformBase):
    __tablename__ = "app_clients"
    # 取值详见 §2.2:3 个启用 client + 2 个 disabled 微信占位
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # web|plugin|wechat|browser|mobile;Phase 0 实际仅 web/plugin 走 IAM login
    client_type: Mapped[str] = mapped_column(String(16), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (UniqueConstraint("client_id", name="uq_app_clients_client_id"),)
```

#### 2.1.6 `roles`(scope=global)

v3.0 引入租户自定义 role:`tenant_id` nullable,null = 平台预设模板,非 null = 该租户自建。

```python
class Role(PlatformBase):
    __tablename__ = "roles"
    # tenant_id null = 平台预设 role(platform-admin / tenant-admin)
    # tenant_id 非 null = 该租户自建 role,组合业务 permission
    tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenants.id"), nullable=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)  # platform|tenant
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # is_system=True 表示平台预设,租户不可修改/删除
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        # 唯一约束:
        # - 平台预设(tenant_id IS NULL):code 全局唯一(用 partial unique index)
        # - 租户自建(tenant_id 非 null):(tenant_id, code) 唯一
        Index(
            "uq_roles_platform_code",
            "code",
            unique=True,
            postgresql_where=text("tenant_id IS NULL"),
        ),
        Index(
            "uq_roles_tenant_code",
            "tenant_id", "code",
            unique=True,
            postgresql_where=text("tenant_id IS NOT NULL"),
        ),
        Index("ix_roles_tenant", "tenant_id"),
    )
```

**业务约束**(在 service 层 + DB 触发器或 service 校验保证):
- 平台预设 role(`is_system=true`)不能被 tenant-admin 删除/修改
- 租户自建 role 的 `scope` 必须是 `tenant`(不能创建 `scope=platform` 的自建 role)
- 租户自建 role 不能绑定 `platform:*` permission 或 `tenant:role:manage` / `tenant:member:manage` / `tenant:invite`(避免提权;允许列表见 §2.7 role CRUD 接口)

#### 2.1.7 `permissions`(scope=global)

```python
class Permission(PlatformBase):
    __tablename__ = "permissions"
    code: Mapped[str] = mapped_column(String(64), nullable=False)  # 如 material:write
    scope: Mapped[str] = mapped_column(String(16), nullable=False)  # platform|tenant
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("code", name="uq_permissions_code"),)
```

#### 2.1.8 `role_permissions`(scope=global)

```python
class RolePermission(PlatformBase):
    __tablename__ = "role_permissions"
    role_id: Mapped[str] = mapped_column(String(36), ForeignKey("roles.id"), nullable=False)
    permission_id: Mapped[str] = mapped_column(String(36), ForeignKey("permissions.id"), nullable=False)

    __table_args__ = (UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),)
```

#### 2.1.8a `tenant_membership_roles`(scope=global)

v3.0:成员-角色多对多;同一 tenant 内成员可绑定多个 role(权限并集生效)。

```python
class TenantMembershipRole(PlatformBase):
    __tablename__ = "tenant_membership_roles"
    membership_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenant_memberships.id"), nullable=False
    )
    role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("membership_id", "role_id", name="uq_membership_role"),
        Index("ix_membership_role_membership", "membership_id"),
        Index("ix_membership_role_role", "role_id"),
    )
```

**业务约束**(在 service 层校验):
- 绑定时,`role` 必须满足:`role.tenant_id IS NULL`(平台预设)或 `role.tenant_id = membership.tenant_id`(本租户自建);跨租户绑定返回 `403 CROSS_TENANT_ROLE`
- 绑定 `platform-admin` 给租户成员被拒(因 `platform-admin.scope='platform'`;平台兜底 membership / role 绑定操作走 `platform:membership:manage`)
- 解绑 `tenant-admin` 时若该 tenant 没有其他 active tenant-admin 绑定,返回 `409 LAST_TENANT_ADMIN_REQUIRED`(详 spec §4.3 委派规则)

#### 2.1.9 `user_sessions`(scope=global)

```python
class UserSession(PlatformBase):
    __tablename__ = "user_sessions"
    identity_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("identity_users.id"), nullable=False)
    tenant_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=True)  # platform 会话可为 null
    membership_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenant_memberships.id"), nullable=True)
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)  # FK to app_clients.client_id
    client_type: Mapped[str] = mapped_column(String(16), nullable=False)
    device_label: Mapped[str | None] = mapped_column(String(128), nullable=True)  # SU 插件用户机器名
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (
        Index("ix_sessions_user_revoked", "identity_user_id", "revoked_at"),
        Index("ix_sessions_tenant", "tenant_id"),
    )
```

#### 2.1.10 `refresh_tokens`(scope=global)

```python
class RefreshToken(PlatformBase):
    __tablename__ = "refresh_tokens"
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("user_sessions.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_token_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("refresh_tokens.id"))  # 轮换链路
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 已被换用
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_refresh_tokens_hash"),
        Index("ix_refresh_session", "session_id"),
    )
```

#### 2.1.11 `identity_audit_events`(scope=global)

```python
class IdentityAuditEvent(PlatformBase):
    __tablename__ = "identity_audit_events"
    subject_scope: Mapped[str] = mapped_column(String(16), nullable=False)  # platform|tenant|anonymous
    identity_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("identity_users.id"))
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_type: Mapped[str] = mapped_column(String(16), nullable=False)
    tenant_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenants.id"))
    membership_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenant_memberships.id"))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(64))
    target_id: Mapped[str | None] = mapped_column(String(36))
    payload_diff: Mapped[dict | None] = mapped_column(JSONB)
    result: Mapped[str] = mapped_column(String(16), nullable=False)  # success|failure
    error_code: Mapped[str | None] = mapped_column(String(64))
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("ix_identity_audit_subject_time", "subject_scope", "identity_user_id", "created_at"),
        Index("ix_identity_audit_tenant_time", "tenant_id", "created_at"),
        Index("ix_identity_audit_action_time", "action", "created_at"),
        Index("ix_identity_audit_trace", "trace_id"),
    )
```

### 2.2 client_id / client_type 映射

本期 `app_clients` seed 数据(v3.0:加 2 个微信 client 占位,本期不实际签发 token):

| client_id | client_type | display_name | 备注 |
|---|---|---|---|
| `platform-admin-web` | `web` | 平台管理后台 | 同 SPA,`/platform/*` 路由 |
| `supply-web` | `web` | 供应链后台 | 同 SPA,`/supply/*` 路由 |
| `su-plugin` | `plugin` | SketchUp 算量插件 | 桌面客户端 |
| `wechat-mini-app` | `wechat` | 微信小程序(占位) | v3.0 占位;实际 appid 由 `tenant_app_bindings` 表登记(每租户独立 appid,见 spec §10.6.1);本期不签发 token |
| `wechat-h5` | `browser` | 微信公众号 H5(占位) | v3.0 占位;本期不签发 token |

**`client_type` 取值集合**:`web` / `plugin` / `wechat` / `browser` / `mobile`(mobile 为 iOS/Android 原生 App 预留,无 seed)

**业务断言**:做 SU 推送权限校验时**统一用 `client_id='su-plugin'`**(更严格),不用 `client_type='plugin'`。

**C 端入口预案**(实施留 C 端入口 spec):
- C 端用户登录路径不是 `/api/v1/auth/login`,而是 `/api/v1/consumer/auth/wx-login`(用 wx code 换 openid)
- C 端 token 不进 `user_sessions`,走独立 `consumer_sessions` 表
- C 端不签 `subject_scope='tenant'` 的 IAM JWT;它有独立的 `subject_scope='consumer'` 的 token(session cookie 或短期 JWT)
- 本期 Phase 0:`app_clients` seed 加这 2 条占位,但**不实现** `wx-login` 链路;且 IAM dependency(`require_subject` 等)遇到 `client_id ∈ {wechat-mini-app, wechat-h5}` 的 token 一律 401(因为本期 IAM 流程根本不会签发这种 token,但加防御)

### 2.3 JWT access token claim 完整字段

```json
{
  "sub": "<identity_user_id>",
  "tenant_id": "<tenant_id 或 null>",
  "membership_id": "<membership_id 或 null>",
  "session_id": "<user_sessions.id>",
  "client_id": "platform-admin-web|supply-web|su-plugin",
  "client_type": "web|plugin",  // IAM 本期实际签发;完整 client_type 集合见 §2.2
  "subject_scope": "platform|tenant",
  "roles": ["role-code-1", "role-code-2"],
  "scopes": ["permission:code:1", "permission:code:2"],  // 展开权限点便于前端判断
  "permission_version": 7,
  "iat": 1717545600,
  "exp": 1717549200
}
```

**字段约束**:
- `subject_scope='platform'` 时,`tenant_id` 与 `membership_id` 必为 null
- `subject_scope='tenant'` 时,`tenant_id` 与 `membership_id` 必为非空
- access token 过期时间建议 15min(可配置),refresh token 30 天

### 2.4 dependency scope 校验完整规则

| Dependency | 隐式要求 | 不满足时响应 |
|---|---|---|
| `require_subject()` | token 有效 + session 未吊销 + permission_version 一致 | `401 AUTH_INVALID` |
| `require_permission(*tenant_codes)` | `subject_scope='tenant'` + claim 含 `tenant_id`/`membership_id` + 拥有所列权限点 | 401 无 token / `403 WRONG_SCOPE` platform token 访问 / `403 PERMISSION_DENIED` 缺权限 |
| `require_platform_permission(*platform_codes)` | `subject_scope='platform'` + 拥有所列权限点 | 401 / `403 WRONG_SCOPE` tenant token 访问 / `403 PERMISSION_DENIED` 缺权限 |
| `require_client_id(*client_ids)` | token 的 `client_id` 在允许列表中 | `403 WRONG_CLIENT` |

**业务路由约定**:
- `/api/v1/supply/*` → `require_permission(*tenant_codes)`
- `/api/v1/identity/tenants/{tenant_id}/modules*` → `require_platform_permission('platform:module:manage')`
- `/api/v1/identity/tenants/{tenant_id}/roles*` → tenant subject 使用 `require_permission('tenant:role:manage')`;platform subject 仅允许 bootstrap / 兜底 membership 操作,不直接维护租户自定义 role
- `/api/v1/identity/tenants/{tenant_id}/memberships*` → tenant subject 使用 `require_permission('tenant:member:manage')` 或 `tenant:role:manage`;platform bootstrap / 兜底使用 `require_platform_permission('platform:membership:manage')`
- `/api/v1/su/*` → `require_permission('quote:ingest')` + `require_client_id('su-plugin')` + 模块授权校验

### 2.5 permission_version bump 规则与实现

**bump 触发场景**(对应 `tenant_memberships.permission_version`;本期 6 个必做场景 + 1 个预留场景):
1. 给 membership 绑定/解绑 role(`PUT /memberships/{id}/roles`) → bump 该 membership
2. membership 状态变化(active ↔ disabled) → bump
3. 该 tenant 的 `tenant_module_access` 变化 → 该 tenant 所有 active membership bump
4. **租户自定义 role 的 permission 组合变化**(`PATCH /tenants/{tid}/roles/{rid}`,改 permissions[]) → bump 绑定该 role 的所有 membership
5. **租户自定义 role 被删除**(`DELETE /tenants/{tid}/roles/{rid}`) → bump 之前绑定该 role 的所有 membership(解绑前)
6. 平台预设 role(is_system=true)的 permission 不可改;若平台升级时改了,需要写专门的数据 migration + bump 全表
7. **预留**:permission 本身被禁用 → 包含该 permission 的所有 role 绑定的 membership bump(本期不实现 permission 禁用机制,不纳入 Phase 0 退出测试)

**实现策略**(具体由 Phase 0 plan 决定):
- 简单方案:同事务内 UPDATE bump `permission_version = permission_version + 1`
- 批量 bump(场景 3/4/5):用 SQL `UPDATE tenant_memberships SET permission_version = permission_version + 1 WHERE ...`,事务内执行
- bump 后:旧 access token 在下次请求被 `require_subject` 拒绝(claim 与 DB 不一致),客户端 refresh 拿新 token

**平台级**:`identity_users.platform_permission_version`,bump 场景类似(platform role 绑定/解绑、platform permission 模板变化)。

### 2.6 audit subject 字段完整定义

audit 记录字段:

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `subject_scope` | enum | ✓ | `platform` / `tenant` / `anonymous` / `consumer`(`consumer` 为 v3.0 占位,Phase 0 不写入 IAM audit) |
| `identity_user_id` | string | 视情况 | `anonymous` 时可为 null(账号不存在);否则必填(consumer 场景不进本表,详见下文 C 端独立 audit) |
| `client_id` | string | ✓ | 总是必填 |
| `client_type` | string | ✓ | 总是必填 |
| `tenant_id` | string | 仅 `tenant` | platform/anonymous 时为 null |
| `membership_id` | string | 仅 `tenant` | platform/anonymous 时为 null |
| `action` | string | ✓ | 操作动作(如 `material.create`、`auth.login.success`) |
| `target_type` | string | 视情况 | 操作对象类型(如 `material_sku`) |
| `target_id` | string | 视情况 | 操作对象 ID |
| `payload_diff` | jsonb | 视情况 | 变更前后 diff(写操作) |
| `result` | enum | ✓ | `success` / `failure` |
| `error_code` | string | 失败时 | 业务错误码 |
| `trace_id` | string | ✓ | 链路追踪 |
| `ip_address` | string | ✓ | 客户端 IP |
| `user_agent` | string | 推荐 | 客户端 UA |
| `created_at` | timestamp | ✓ | |

**登录失败 / 匿名特例**(`subject_scope='anonymous'`):
- `identity_user_id` 可为 null(账号不存在)或 best-effort 填入(账号存在但密码错误)
- `tenant_id` / `membership_id` 必为 null
- 必须记录:`client_id`、`X-Client` header、IP、尝试用户名(写入 `payload_diff.attempted_username`)
- 用于安全审计与暴力破解检测

**C 端 audit 独立**(v3.0 预案,Phase 0 不实施):
- C 端用户操作走独立 `consumer_audit_events` 表(数据量级与 IAM audit 完全不同,混表会拖累性能与查询)
- C 端 audit subject:`consumer_user_id` + `tenant_id` + `app_type` + `app_id` + 类似字段
- `SubjectScope.CONSUMER` enum 值在 Phase 0 预留,但 `IdentityAuditService.record(subject_scope=CONSUMER, ...)` 应抛 `NotImplementedError("use ConsumerAuditService")` — 防止业务方误用

### 2.7 API 完整规格

#### `POST /api/v1/auth/login`

**请求体**:
```json
{
  "username": "alice@example.com",  // 或 username
  "password": "<plaintext-over-tls>",
  "client_id": "platform-admin-web|supply-web|su-plugin",
  "tenant_id": "<tenant_id>"  // optional;多 membership 时必传
}
```

**Header**:`X-Client: <client_id>/<version>`(可选,与 body `client_id` 一致性校验)

**响应 200**(成功):
```json
{
  "access_token": "<JWT>",
  "refresh_token": "<opaque>",
  "expires_in": 900,
  "subject": {
    "identity_user_id": "...",
    "tenant_id": "...",
    "membership_id": "...",
    "subject_scope": "tenant",
    "client_id": "supply-web",
    "roles": ["material-operator"],  // v3.0:示例为租户自建 role(承载业务能力);平台仅 seed platform-admin/tenant-admin
    "permissions": ["material:read", "quote:write", "..."]
  }
}
```

**响应 400 `TENANT_SELECTION_REQUIRED`**(多 membership 用户未传 tenant_id):
```json
{
  "code": "TENANT_SELECTION_REQUIRED",
  "message": "Please select a tenant",
  "available_tenants": [
    {"tenant_id": "t1", "tenant_name": "Tenant A", "roles": ["material-operator"]},  // v3.0:租户自建 role 示例
    {"tenant_id": "t2", "tenant_name": "Tenant B", "roles": ["quote-operator"]}      // 同上
  ]
}
```
**不签发 token**;客户端选完 tenant 后重试 login(带 `tenant_id`)。

**其他错误**:
- `401 AUTH_INVALID` 账号/密码错误
- `403 NO_MEMBERSHIP` 传了 tenant_id 但用户在该 tenant 无 active membership
- `403 MODULE_DISABLED` 目标 tenant 未启用 supply_chain 且 client 非 platform
- `403 PERMISSION_DENIED` 用户在目标 tenant 无可用权限(membership 存在但 role 为空)

**特殊行为**:
- 平台账号(`client_id='platform-admin-web'`):忽略请求体 `tenant_id`,签发 `subject_scope='platform'` token

#### `POST /api/v1/auth/refresh`

**请求体**:`{ "refresh_token": "<opaque>" }`

**响应 200**:同 login,返回新 access_token + 新 refresh_token(轮换)

**错误**:
- `401 AUTH_INVALID` token 失效/过期/已用/已吊销
- `401 PERMISSION_VERSION_MISMATCH` permission_version 与 DB 不一致(需重新登录)

**轮换规则**:旧 refresh token 标 `used_at`,新 refresh token 的 `parent_token_id` 指向旧 token。重用旧 token → 检测到 token 复用攻击 → 吊销整条 session 链。

#### `POST /api/v1/auth/logout`

**请求体**:无(从 Authorization header 拿 token)
**响应 204**:
**行为**:吊销当前 user_session + 所有关联 refresh_token

#### `POST /api/v1/auth/select-tenant`

**用途**:**已登录用户**在同 client_id 内换 tenant(不改 client)
**请求**:`{ "tenant_id": "<target>" }`
**鉴权**:需有效 session
**响应 200**:同 login,新 access+refresh token 绑定目标 tenant
**错误**:`403 NO_MEMBERSHIP` / `403 MODULE_DISABLED`

#### `POST /api/v1/auth/switch-entry`

**用途**:**已登录 Web 用户**切换 `/platform/*` ↔ `/supply/*` 入口(可同时换 tenant)
**请求**:`{ "target_client_id": "platform-admin-web|supply-web", "target_tenant_id": "<optional>" }`
**鉴权**:需有效 session + `client_type='web'`
**响应 200**:同 login,新 token 含新 client/tenant 上下文

**Tenant 上下文规则**(5 条):
1. 目标 `client_id='platform-admin-web'`:忽略 `target_tenant_id`,新 token `subject_scope='platform'`,tenant claim 为 null
2. 目标 `client_id='supply-web'` + 用户在目标 tenant 无 active membership:`403 NO_MEMBERSHIP`
3. 目标 tenant 未启用 `supply_chain`:`403 MODULE_DISABLED`
4. 目标 `client_id='supply-web'` + 未传 `target_tenant_id` + 用户有多个 active membership:`400 TENANT_SELECTION_REQUIRED` + 候选列表
5. 目标 `client_id='supply-web'` + 用户只有一个 active membership:自动绑定该租户

**其他错误**:`403 PERMISSION_DENIED`(目标 client 无相应权限)

#### `GET /api/v1/identity/me`

**鉴权**:需有效 session
**响应 200**:
```json
{
  "identity_user_id": "...",
  "username": "...",
  "display_name": "...",
  "subject_scope": "tenant|platform",
  "tenant": {"id": "...", "name": "...", "code": "..."},  // tenant scope 时
  "membership": {"id": "...", "joined_at": "..."},  // tenant scope 时
  "client_id": "...",
  "client_type": "...",
  "roles": ["material-operator"],  // v3.0:示例为租户自建 role(承载业务能力);平台仅 seed platform-admin/tenant-admin
  "permissions": ["material:read", "..."],
  "modules_enabled": ["supply_chain"],  // tenant scope 时,该 tenant 启用的模块
  "session_id": "...",
  "session_expires_at": "..."
}
```

**用途**:供应链后台初始化、菜单过滤、按钮显隐的**唯一后端来源**。

#### `GET /api/v1/identity/sessions`

**鉴权**:需有效 session
**响应 200**:
```json
{
  "sessions": [
    {
      "id": "...",
      "client_id": "supply-web",
      "client_type": "web",
      "device_label": null,
      "user_agent": "Chrome/...",
      "ip_address": "1.2.3.4",
      "issued_at": "...",
      "last_seen_at": "...",
      "expires_at": "...",
      "is_current": true,
      "revoked_at": null
    },
    {
      "id": "...",
      "client_id": "su-plugin",
      "client_type": "plugin",
      "device_label": "MacBook-Pro-Alice",
      "issued_at": "...",
      "last_seen_at": "...",
      "is_current": false,
      "revoked_at": null
    }
  ]
}
```

#### `GET /api/v1/identity/members/{member_id}/sessions`

**鉴权**:`require_permission('tenant:member:manage')`
**响应**:同上格式,返回该 member 的所有 sessions(仅限当前 tenant 范围内)
**错误**:`404 NOT_FOUND` member 不属于当前 tenant

#### `POST /api/v1/identity/sessions/{session_id}/revoke`

**鉴权**:本人会话或 `require_permission('tenant:member:manage')`
**请求**:无 body 或 `{ "reason": "user_action" }`
**响应 204**
**行为**:同步吊销 session 及其下所有有效 refresh_token
**租户边界**:若不是吊销本人会话,则目标 session 必须属于当前 token 的 `tenant_id`;否则返回 `404 NOT_FOUND`,禁止跨租户枚举或吊销。

#### `GET /api/v1/identity/tenants/{tenant_id}/modules`

**鉴权**:`require_platform_permission('platform:module:manage')`
**响应**:返回该 tenant 的所有 module access 记录

#### `PUT /api/v1/identity/tenants/{tenant_id}/modules/{module_code}`

**鉴权**:`require_platform_permission('platform:module:manage')`
**请求**:`{ "enabled": true }`
**行为**:启用某模块;若状态变化,bump 该 tenant 所有 membership 的 `permission_version`

#### `DELETE /api/v1/identity/tenants/{tenant_id}/modules/{module_code}`

**鉴权**:`require_platform_permission('platform:module:manage')`
**行为**:禁用某模块;若状态变化,bump 该 tenant 所有 membership 的 `permission_version`

#### `GET /api/v1/identity/tenants/{tenant_id}/roles`

**鉴权**:`require_permission('tenant:role:manage')`(且 token 的 `tenant_id` 必须等于 URL `tenant_id`,否则 403)
**响应 200**:返回该租户可见的全部 role(平台预设 `is_system=true` + 该租户自建)

```json
{
  "roles": [
    {
      "id": "...",
      "code": "tenant-admin",
      "scope": "tenant",
      "name": "Tenant Admin",
      "is_system": true,
      "tenant_id": null,
      "permissions": ["tenant:member:manage", "tenant:role:manage", "tenant:invite"]
    },
    {
      "id": "...",
      "code": "高级算量员",
      "scope": "tenant",
      "name": "高级算量员",
      "is_system": false,
      "tenant_id": "<this tenant>",
      "permissions": ["material:read", "quote:read", "quote:write", "quote:export", "quote:ingest"]
    }
  ]
}
```

#### `POST /api/v1/identity/tenants/{tenant_id}/roles`

**鉴权**:`require_permission('tenant:role:manage')`
**请求**:
```json
{
  "code": "高级算量员",  // 在该 tenant 内唯一
  "name": "高级算量员",
  "description": "可推 SU + 编辑报价 + 看板",
  "permissions": ["material:read", "quote:read", "quote:write", "quote:export", "quote:ingest", "analytics:dashboard:read"]
}
```

**响应 201**:同 GET 单条
**校验**(防提权,在 service 层 + DB 层):
- 所有 `permissions[]` 必须存在于 `permissions` 表
- 不允许包含黑名单 permission(`platform:*` / `tenant:role:manage` / `tenant:member:manage` / `tenant:invite`)— 返回 `403 PERMISSION_PROMOTION_DENIED`
- `code` 在 (tenant_id, code) 唯一,冲突返回 `409 ROLE_CODE_EXISTS`

#### `PATCH /api/v1/identity/tenants/{tenant_id}/roles/{role_id}`

**鉴权**:`require_permission('tenant:role:manage')`
**请求**:可选字段 `name` / `description` / `permissions[]`
**校验**:
- 若 role.is_system=true → `403 SYSTEM_ROLE_IMMUTABLE`
- 若 role.tenant_id != URL tenant_id → 404
- `permissions[]` 同样走防提权校验
- 修改后 bump 所有绑定该 role 的 membership 的 `permission_version`

#### `DELETE /api/v1/identity/tenants/{tenant_id}/roles/{role_id}`

**鉴权**:`require_permission('tenant:role:manage')`
**行为**:软删 role(deleted_at);自动解绑 `tenant_membership_roles` 该 role 的所有绑定;bump 受影响 membership permission_version
**校验**:`is_system=true` → 403

#### `GET /api/v1/identity/tenants/{tenant_id}/memberships`

**鉴权**:`require_permission('tenant:member:manage')`(或 `tenant:role:manage`);平台兜底查看可用 `require_platform_permission('platform:membership:manage')`
**响应**:返回本租户全部 memberships(含 user info + 已绑定 role 列表)

#### `PUT /api/v1/identity/tenants/{tenant_id}/memberships/{member_id}/roles`

**鉴权**:`require_permission('tenant:member:manage')`;平台 bootstrap / 兜底操作可用 `require_platform_permission('platform:membership:manage')`
**用途**:重设某成员的 role 绑定(整体覆盖,不是增量)
**请求**:`{ "role_ids": ["role-uuid-1", "role-uuid-2"] }`
**校验**:
- 所有 role_id 必须属于本 tenant(平台 `tenant-admin` 模板 role 也可绑)
- 不能给 tenant membership 绑定 `platform-admin`(platform scope role 不进入 `tenant_membership_roles`;平台管理员授权走平台级用户管理,不属于本接口)
- tenant subject 调用时 URL `tenant_id` 必须等于 token `tenant_id`;platform subject 调用时仅允许管理 tenant membership 绑定,不能维护租户自定义 role CRUD
- bump 该 membership 的 `permission_version`

#### `POST /api/v1/identity/tenants/{tenant_id}/invitations`(可选,v3.0 接口预留)

**鉴权**:`require_permission('tenant:invite')`;平台 bootstrap 首位 tenant-admin 可用 `require_platform_permission('platform:membership:manage')`
**请求**:`{ "email": "...", "role_ids": [...] }`
**行为**:发邀请邮件 / 生成邀请链接;具体实现细节由 Phase 0 plan 决定(本期可 stub:直接创建 identity_users + membership + 绑 role,密码用邀请码首次登录设置)。platform subject 调用时只用于 bootstrap / 兜底 membership,不得创建或修改租户自定义 role。

### 2.8 入口选择 vs 租户选择 两步独立流程

| 决策 | 触发 | 由谁完成 | 是否影响 token |
|---|---|---|---|
| **入口选择**(平台后台 vs 供应链后台) | 用户访问 Web 后台入口,或已登录用户切换入口 | 前端发起:未登录走 `login`(带目标 `client_id`);已登录走 `switch-entry` | ✅ 必须签发匹配该入口的 token |
| **租户选择**(多 membership 选一个) | 用户在某 client 下有多个 active membership | 后端 API(`select-tenant` 已登录 / `login` 未登录 / `switch-entry` 跨入口) | ✅ 必须重签 token |

**统一设计模式**:所有"多 membership 选 tenant"场景(login / select-tenant / switch-entry)都走"未传 tenant_id 时返回 400 + 候选列表,客户端选完后重试"。

### 2.9 SU 插件鉴权流程详细 step

1. 用户在 SU 插件输入账号密码,调 `POST /api/v1/auth/login`
2. 请求带 `client_id='su-plugin'` + `X-Client: su-plugin/<version>`,按场景提交 `tenant_id`:
   - 单 membership 用户:可不传,后端自动绑定
   - 多 membership 用户:必须传;若未传后端返回 `400 TENANT_SELECTION_REQUIRED`,插件 UI 让用户选完后重试 login
3. 后端校验:用户在目标租户下存在 active membership、具备 `quote:ingest` 权限、目标租户已启用 `supply_chain` 模块
4. 后端写入 `user_sessions` + `refresh_tokens`,返回 JWT access_token + opaque refresh_token,session 含 `device_label='SketchUp <机器名>'`
5. 插件用系统级安全存储持久化 refresh_token:
   - Windows:Credential Manager
   - macOS:Keychain
   - Linux:libsecret(若有 DE 环境)
6. 后续 SU 推送 `POST /api/v1/su/quotes` 用 `Authorization: Bearer <access_token>`;过期时调 `POST /api/v1/auth/refresh`
7. 用户或管理员可在供应链后台"我的会话"/"成员会话"按 `client_id='su-plugin'` 独立吊销

### 2.10 SU 推送鉴权 5 项断言

`POST /api/v1/su/quotes` 必须同时满足:
1. JWT 有效(`require_subject` 通过)
2. `client_id='su-plugin'`(`require_client_id('su-plugin')` 通过)
3. membership active(从 token 解析后查 DB 验证)
4. 当前租户具备 `supply_chain` 模块授权(查 `tenant_module_access`)
5. 当前 subject 具备 `quote:ingest` 权限(从 token claim 验证)

任一不满足返回 401/403,错误码按 §1.2。

### 2.11 Phase 0 配置项

`app/core/config.py` 新增 settings(向后兼容,默认值合理):
```python
# Phase 0 IAM 配置
jwt_secret_key: str  # 必须从环境变量
jwt_algorithm: str = "HS256"  # 或 RS256,由 Phase 0 plan 决定
jwt_access_token_expire_minutes: int = 15
jwt_refresh_token_expire_days: int = 30
password_hash_scheme: str = "argon2"  # 或 bcrypt
session_max_active_per_user: int = 20  # 单用户最多并发 session 数
```

### 2.12 Seed 数据

v3.0 简化:平台只 seed 2 个 role,业务 role 由租户自建。

Phase 0 migration 必须 seed:

**默认 app_clients(5 条;v3.0 新增 2 个微信 client 占位)**:

| client_id | client_type | display_name | enabled | 备注 |
|---|---|---|---|---|
| `platform-admin-web` | `web` | 平台管理后台 | true | 实际使用 |
| `supply-web` | `web` | 供应链后台 | true | 实际使用 |
| `su-plugin` | `plugin` | SketchUp 算量插件 | true | 实际使用 |
| `wechat-mini-app` | `wechat` | 微信小程序(占位) | **false** | v3.0 占位,Phase 0 不签发 token;`enabled=false` 让 `_validate_app_client_exists` 自然拒绝 |
| `wechat-h5` | `browser` | 微信公众号 H5(占位) | **false** | 同上 |

**默认 permissions(15 个,v3.0 含新增 `platform:membership:manage`)**:

| 范围 | code | scope |
|---|---|---|
| 平台 | `platform:tenant:manage` | platform |
| 平台 | `platform:module:manage` | platform |
| 平台 | `platform:user:manage` | platform |
| 平台 | `platform:membership:manage` | platform |
| 租户(管理) | `tenant:member:manage` | tenant |
| 租户(管理) | `tenant:role:manage` | tenant |
| 租户(管理) | `tenant:invite` | tenant |
| 租户(业务) | `material:read` | tenant |
| 租户(业务) | `material:write` | tenant |
| 租户(业务) | `material:price:write` | tenant |
| 租户(业务) | `quote:read` | tenant |
| 租户(业务) | `quote:write` | tenant |
| 租户(业务) | `quote:export` | tenant |
| 租户(业务) | `quote:ingest` | tenant |
| 租户(业务) | `analytics:dashboard:read` | tenant |

**默认 roles(仅 2 个,均 `is_system=true`、`tenant_id=null`)**:

| code | scope | 权限点 |
|---|---|---|
| `platform-admin` | platform | `platform:tenant:manage` + `platform:module:manage` + `platform:user:manage` + `platform:membership:manage` |
| `tenant-admin` | tenant | `tenant:member:manage` + `tenant:role:manage` + `tenant:invite` |

> 注:**业务 role**(如算量员、材料管理员、看板查看者)**不 seed**;由 tenant-admin 在租户内通过 `/api/v1/identity/tenants/{tid}/roles` POST 创建。

**默认 tenant**:1 个 `system_default` tenant(沿用现有 `DEFAULT_TENANT_ID` 取值)
**默认 tenant_module_access**:`(system_default, supply_chain, enabled=true)`
**默认 admin user**:在 `identity_users` 中新建首位后台用户,并在 `system_default` tenant 内绑定 `tenant-admin` role;不从旧 `admin_users` 迁移

**🔒 防提权权限黑名单**(在 service 层 + DB 触发器二重保证):
租户自定义 role **不可包含**以下 permission:
- 所有 `platform:*`
- `tenant:role:manage`、`tenant:member:manage`、`tenant:invite`(防止 tenant-admin 越级把"管理权"传给业务用户)

允许的 permission 白名单 = `material:*` + `quote:*` + `analytics:*` + 未来业务域 permission(以 `material:`、`quote:`、`analytics:` 等业务前缀开头)。

### 2.13 IAM 干净切换策略

当前系统尚无真实运行数据与线上用户,Phase 0 不做旧 `admin_users` / `admin_sessions` 的迁移、双写或兼容桥接。后台与供应链入口统一切到 `identity_users` / `user_sessions` / `refresh_tokens` / JWT / permission dependency。

**实施约束**:
- 新登录只写入 `identity_users`、`user_sessions`、`refresh_tokens`
- 旧 `admin_sessions` 不再作为任何 API 鉴权来源
- 若代码中存在 `AdminPrincipal` / `get_current_admin` 等旧抽象,在 P0-02 统一替换为 `CurrentSubject` 或 thin wrapper,wrapper 内部也只能读取新 JWT subject
- 若数据库中已存在旧 admin 表,本期只允许删除或停止引用,不做数据迁移和双写
- admin/leads/render_jobs 如仍需要后台鉴权,必须改为统一 dependency,不保留旧 session 兼容路径

### 2.14 Phase 0 退出 checklist

#### p0-01 退出(v3.0 调整)
- [ ] 12 张 identity 表(`identity_users` / `tenants` / `tenant_memberships` / `tenant_membership_roles` / `tenant_module_access` / `app_clients` / `roles` / `permissions` / `role_permissions` / `user_sessions` / `refresh_tokens` / `identity_audit_events`)migration 通过(开发环境 + CI)
- [ ] `roles` 表含 `tenant_id` nullable + `is_system` 字段;partial unique index 在 PG 生效
- [ ] `TenantScopedBase` / `PlatformBase` / `_AuditedBase` 基类落地,有单元测试验证字段约束
- [ ] **Seed 数据**:**5 app_clients**(3 个启用 + 2 个 wechat disabled 占位)+ **15 permissions**(v3.0:4 platform + 3 tenant 管理类 + 8 tenant 业务类)+ **2 seed roles**(platform-admin + tenant-admin)+ role-permissions 映射 + 默认 tenant + 模块授权
- [ ] `SubjectScope` enum 含 4 个值(`platform` / `tenant` / `anonymous` / `consumer`);`IdentityAuditService.record(subject_scope=CONSUMER, ...)` 抛 `NotImplementedError`(C 端占位)
- [ ] identity-aware audit service 抽象完成,subject 四元组写入正常
- [ ] IAM 干净切换策略落地(详 §2.13),旧 `admin_sessions` 不再作为 API 鉴权来源
- [ ] 首位后台用户在 `identity_users` 中创建,并在 default tenant 内绑定 `tenant-admin` role

#### p0-02 退出(v3.0 调整)
- [ ] 所有 `/api/v1/auth/*` 和 `/api/v1/identity/*` 接口实现并通过 OpenAPI 校验
- [ ] JWT 签发/校验/refresh 轮换通过 pytest;refresh token 复用攻击检测有 e2e 测试
- [ ] `require_subject` / `require_permission` / `require_platform_permission` / `require_client_id` 四个 dependency 通过 unit test,跨 scope 调用返回 `403 WRONG_SCOPE`
- [ ] `permission_version` bump 6 个本期场景全部覆盖测试(含**租户 role permission 组合变化**、**role 删除**、模块授权变化等);permission 禁用为预留场景,本期不测
- [ ] 多 membership 用户 login 流程(单/多 membership / 缺 tenant 返 400 / 选完重试)e2e 通过
- [ ] `switch-entry` 5 条规则全部 e2e 测试(尤其 platform→supply 跨 scope)
- [ ] 租户模块授权 CRUD 接口通过测试,启用/禁用后该 tenant 所有 membership permission_version bump
- [ ] **租户自定义 role CRUD 接口**:tenant-admin 可创建/修改/删除自建 role;is_system role 拒绝改/删返 403;**防提权黑名单**校验通过(创建 role 含 `platform:*` / `tenant:role:manage` 等返 `403 PERMISSION_PROMOTION_DENIED`)
- [ ] **membership-role 绑定接口**:`PUT /tenants/{tid}/memberships/{mid}/roles` 整体覆盖式绑定;绑定 platform-admin 给 tenant 内成员被拒
- [ ] **零权限新成员验证**:创建一个 `tenant_memberships` 行(不绑任何 role)后,该用户登录 `GET /identity/me` 返回 `permissions: []`;任何业务 endpoint 返 `403 PERMISSION_DENIED`

#### p0-03 退出
- [ ] supply-web 登录页(`Login.vue` / `TenantSelect.vue` / `EntrySelect.vue`)通过手工 E2E 测试
- [ ] `stores/auth.ts` token 失效拦截(401 → 自动 refresh → 失败跳登录页)
- [ ] `stores/identity.ts` 含 subject / tenant / membership / roles / permissions
- [ ] `MySessions.vue` 可查看自己所有 session 并吊销,自吊销当前 session 触发登出
- [ ] 菜单按 `meta.permission` 过滤
- [ ] SU 插件鉴权 smoke test(curl 或 pytest fixture 模拟)通过整个链路
- [ ] pytest 全部通过、ruff 0 issue、OpenAPI 导出与前端 typecheck 通过

#### p0-04 退出
- [ ] `views/tenant-admin/RoleManagement.vue` 落地:tenant-admin 可列出/创建/编辑/删除本租户自定义 role
- [ ] role 创建/编辑 UI 支持 permission 多选,并对 `platform:*` / `tenant:role:manage` / `tenant:member:manage` / `tenant:invite` 等防提权黑名单做前端提示与后端错误展示
- [ ] `views/tenant-admin/MemberRoles.vue` 落地:tenant-admin 可查看本租户成员、当前 role,并整体覆盖式绑定 role
- [ ] 最少 1 个 tenant-admin 约束在 UI 与 API 错误处理中可见(`409 LAST_TENANT_ADMIN_REQUIRED`)
- [ ] 零权限新成员场景通过手工 E2E:空菜单 + "请联系本租户管理员授予权限"提示
- [ ] pytest 全部通过、ruff 0 issue、前端 typecheck 通过

### 2.15 Phase 0 监控指标

新增 `app/core/metrics.py`:

| 指标 | 类型 | 标签 | 用途 |
|---|---|---|---|
| `auth_login_total` | counter | `client_id`, `result`(success/failure/tenant_selection_required) | 登录成功率 |
| `auth_login_failure_total` | counter | `client_id`, `error_code` | 失败按原因分布 |
| `auth_refresh_total` | counter | `result` | refresh 成功率 |
| `auth_token_reuse_detected_total` | counter | - | refresh token 复用攻击触发 |
| `active_sessions_gauge` | gauge | `client_id` | 当前活跃 session 数 |
| `permission_version_bump_total` | counter | `trigger_scenario` | bump 频率 |

---

## 3. Phase 1 L3:Material

### 3.1 material 域表 schema

#### 3.1.1 `materials_categories`

```python
class MaterialCategory(TenantScopedBase):
    __tablename__ = "materials_categories"
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("materials_categories.id"))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_categories_tenant_code"),
        Index("ix_categories_tenant_parent", "tenant_id", "parent_id"),
    )
```

#### 3.1.2 `materials_brands`

```python
class MaterialBrand(TenantScopedBase):
    __tablename__ = "materials_brands"
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    country: Mapped[str | None] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="active")

    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_brands_tenant_code"),)
```

#### 3.1.3 `materials_products`

```python
class MaterialProduct(TenantScopedBase):
    __tablename__ = "materials_products"
    category_id: Mapped[str] = mapped_column(String(36), ForeignKey("materials_categories.id"))
    brand_id: Mapped[str] = mapped_column(String(36), ForeignKey("materials_brands.id"))
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|discontinued

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_products_tenant_code"),
        Index("ix_products_tenant_category", "tenant_id", "category_id"),
        Index("ix_products_tenant_brand", "tenant_id", "brand_id"),
    )
```

#### 3.1.4 `materials_skus`

```python
class MaterialSku(TenantScopedBase):
    __tablename__ = "materials_skus"
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("materials_products.id"))
    code: Mapped[str] = mapped_column(String(64), nullable=False)  # SKU 编号
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    spec: Mapped[str | None] = mapped_column(String(128))  # 规格描述
    unit: Mapped[str] = mapped_column(String(16), nullable=False)  # m2|piece|m|kg
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|discontinued
    # 不存价格 —— 价格走 materials_price_lists

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_skus_tenant_code"),
        Index("ix_skus_tenant_product", "tenant_id", "product_id"),
    )
```

#### 3.1.5 `materials_price_lists`

```python
class MaterialPriceList(TenantScopedBase):
    __tablename__ = "materials_price_lists"
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)  # null 表示永久
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft|published|archived

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_price_lists_tenant_code"),
        Index("ix_price_lists_tenant_effective", "tenant_id", "effective_from"),
    )
```

#### 3.1.6 `materials_price_list_items`

```python
class MaterialPriceListItem(TenantScopedBase):
    __tablename__ = "materials_price_list_items"
    price_list_id: Mapped[str] = mapped_column(String(36), ForeignKey("materials_price_lists.id"))
    sku_id: Mapped[str] = mapped_column(String(36), ForeignKey("materials_skus.id"))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="CNY")
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("price_list_id", "sku_id", name="uq_price_item_list_sku"),
        Index("ix_price_items_tenant_sku", "tenant_id", "sku_id"),
    )
```

#### 3.1.7 `materials_media_assets`(P1-ext)

```python
class MaterialMediaAsset(TenantScopedBase):
    __tablename__ = "materials_media_assets"
    owner_type: Mapped[str] = mapped_column(String(16), nullable=False)  # product|brand|sku
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)
    file_object_id: Mapped[str] = mapped_column(String(36), ForeignKey("platform_file_objects.id"))
    media_type: Mapped[str] = mapped_column(String(16), nullable=False)  # image|model_3d|video
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    description: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_media_owner", "owner_type", "owner_id"),)
```

**租户 FK 约束**:
- `products.category_id` / `products.brand_id` / `skus.product_id` / `price_list_items.price_list_id` / `price_list_items.sku_id` 均必须校验被引用对象属于同一 `tenant_id`。
- `materials_media_assets.owner_id` 按 `owner_type` 指向 category/brand/product/sku 时,也必须校验 owner 属于同一 `tenant_id`。
- 跨租户引用统一返回 `404 NOT_FOUND`(不暴露其他租户资源存在性),并记录 security audit。
- 品牌 Logo 不在 `materials_brands` 直接存 OSS key;P1-ext 通过 `materials_media_assets(owner_type='brand') + platform_file_objects` 维护。

### 3.2 material API 详细规格

#### `GET /api/v1/supply/materials`

**鉴权**:`require_permission('material:read')`
**Query params**:
- `keyword`(可选,字符串):匹配 SKU code/name/产品 name/品牌 name
- `category_id`(可选):限定类目
- `brand_id`(可选):限定品牌
- `status`(可选):active|discontinued
- `min_price` / `max_price`(可选,Decimal):价格区间(基于当前生效价格表)
- `page`(默认 1)、`page_size`(默认 20,最大 100)

**响应 200**:
```json
{
  "total": 123,
  "page": 1,
  "page_size": 20,
  "items": [
    {
      "sku_id": "...",
      "code": "TILE-800-A1",
      "name": "瓷砖 800x800 A1 款",
      "product": {"id": "...", "name": "...", "code": "..."},
      "brand": {"id": "...", "name": "..."},
      "category_path": [{"id": "...", "name": "瓷砖"}, ...],
      "spec": "800x800x10mm",
      "unit": "m2",
      "current_price": {"amount": "65.00", "currency": "CNY", "price_list_id": "..."},
      "primary_image_url": "...",
      "status": "active"
    }
  ]
}
```

#### `GET /api/v1/supply/materials/{sku_id}`

**鉴权**:`require_permission('material:read')`
**响应 200**:完整 SKU 详情(含所有 media、所有有效价格、产品/品牌/类目完整信息)
**错误**:`404 MATERIAL_NOT_FOUND`

#### Material CRUD endpoint 组

**鉴权**:`require_permission('material:write')`
**状态**:P1 正式 CRUD 以以下拆分 endpoint 为准,不使用单一聚合创建入口。

**P1 定稿 endpoint**:
- `GET /api/v1/supply/materials/categories`
- `POST /api/v1/supply/materials/categories`
- `PATCH /api/v1/supply/materials/categories/{category_id}`
- `DELETE /api/v1/supply/materials/categories/{category_id}`(软删)
- `GET /api/v1/supply/materials/brands`
- `POST /api/v1/supply/materials/brands`
- `PATCH /api/v1/supply/materials/brands/{brand_id}`
- `DELETE /api/v1/supply/materials/brands/{brand_id}`(软删)
- `GET /api/v1/supply/materials/products`
- `POST /api/v1/supply/materials/products`
- `PATCH /api/v1/supply/materials/products/{product_id}`
- `DELETE /api/v1/supply/materials/products/{product_id}`(软删;若有关联 active SKU,返回 `409 MATERIAL_IN_USE`)
- `GET /api/v1/supply/materials/skus`
- `POST /api/v1/supply/materials/skus`
- `PATCH /api/v1/supply/materials/skus/{sku_id}`
- `DELETE /api/v1/supply/materials/skus/{sku_id}`(软删或 `status='discontinued'`)

**写接口响应**:`201` 或 `200`,返回对应实体;所有写操作记录 audit。

#### `POST /api/v1/supply/price-lists`

**鉴权**:`require_permission('material:price:write')`
**请求**:
```json
{
  "code": "2026-Q1",
  "name": "2026 Q1 价格表",
  "effective_from": "2026-01-01",
  "effective_to": "2026-03-31",
  "items": [
    {"sku_id": "...", "unit_price": "65.00", "currency": "CNY"}
  ]
}
```
**响应 201**

**价格表定稿 endpoint**:
- `GET /api/v1/supply/price-lists`
- `GET /api/v1/supply/price-lists/{price_list_id}`
- `POST /api/v1/supply/price-lists`
- `PATCH /api/v1/supply/price-lists/{price_list_id}`(仅 draft 可改基础信息与 items)
- `POST /api/v1/supply/price-lists/{price_list_id}/publish`
- `POST /api/v1/supply/price-lists/{price_list_id}/archive`

**当前生效价规则**:
1. 只考虑 `status='published'` 且 `effective_from <= today` 且 (`effective_to IS NULL` 或 `effective_to >= today`) 的价格表。
2. 若同一 SKU 命中多个 published 价格表,选 `effective_from` 最新的一张;若仍并列,选 `created_at` 最新的一张。
3. 若没有命中价格,`current_price=null`;Quote 映射时若 SKU 无当前价,返回 `409 PRICE_NOT_AVAILABLE`。
4. `publish` 时允许时间段重叠,但必须记录 audit;若业务后续要求强排他,在 P1 plan 中改为 publish 校验冲突。

**Material / PriceList request-response 契约简表**:

| Endpoint 组 | Request schema(核心字段) | Response | 主要错误 |
|---|---|---|---|
| `POST/PATCH /materials/categories` | `code`, `name`, `parent_id?`, `sort_order?`, `description?` | `MaterialCategory` | `409 CODE_EXISTS`, `404 NOT_FOUND`(parent 跨租户/不存在) |
| `POST/PATCH /materials/brands` | `code`, `name`, `country?`, `description?`, `status?` | `MaterialBrand` | `409 CODE_EXISTS` |
| `POST/PATCH /materials/products` | `code`, `name`, `category_id`, `brand_id`, `description?`, `status?` | `MaterialProduct` | `404 NOT_FOUND`(category/brand 跨租户/不存在), `409 CODE_EXISTS` |
| `POST/PATCH /materials/skus` | `product_id`, `code`, `name`, `spec?`, `unit`, `status?` | `MaterialSku` | `404 NOT_FOUND`(product 跨租户/不存在), `409 CODE_EXISTS` |
| `POST/PATCH /price-lists` | `code`, `name`, `effective_from`, `effective_to?`, `items[]`(`sku_id`, `unit_price`, `currency`, `notes?`) | `MaterialPriceList` + items | `404 NOT_FOUND`(sku 跨租户/不存在), `409 CODE_EXISTS`, `422 INVALID_PRICE_LIST` |
| `POST /price-lists/{id}/publish` | 无 body | published `MaterialPriceList` | `404 NOT_FOUND`, `409 PRICE_LIST_NOT_DRAFT` |
| `POST /price-lists/{id}/archive` | 无 body | archived `MaterialPriceList` | `404 NOT_FOUND` |

`CODE_EXISTS`、`INVALID_PRICE_LIST`、`PRICE_LIST_NOT_DRAFT` 已纳入 §1.2 通用错误码表;P1 plan 写 OpenAPI 时按本表展开到具体 response model。

### 3.3 pg_trgm 启用细节

**默认搜索方案**:PG 内置 `ILIKE '%kw%'` + 多字段 OR(SKU 名/code、产品名、品牌名)

**升级 pg_trgm**(P1-01 plan 决定是否本期启用):
```sql
-- migration 首行
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 在 SKU/产品名加 trgm 索引
CREATE INDEX ix_skus_name_trgm ON materials_skus
    USING gin (name gin_trgm_ops);
CREATE INDEX ix_products_name_trgm ON materials_products
    USING gin (name gin_trgm_ops);
```

**查询写法**(SQLAlchemy):
```python
from sqlalchemy import or_, text
query.filter(
    or_(
        MaterialSku.name.ilike(f"%{kw}%"),
        MaterialSku.code.ilike(f"%{kw}%"),
        text("materials_skus.name % :kw").bindparams(kw=kw),  # trgm 相似度
    )
)
```

**测试环境**:本期测试统一用 PostgreSQL(与生产同源),**不引入 SQLite 适配**。若现有测试用 SQLite,plan 阶段切到 testcontainers 或 docker-compose 启 PG。

### 3.4 前端路由代码示例

```ts
// router 新增条目
{
  path: '/supply/material',
  meta: { title: '材料库', permission: 'material:read' },
  children: [
    { path: 'list', component: () => import('@/views/material/MaterialList.vue') },
    { path: 'detail/:id', component: () => import('@/views/material/MaterialDetail.vue') },
    { path: 'categories', component: () => import('@/views/material/CategoryTree.vue') },
    { path: 'brands', component: () => import('@/views/material/BrandList.vue') },
    { path: 'price-lists', component: () => import('@/views/material/PriceListEditor.vue') },
  ],
}
```

### 3.5 `stores/material.ts` 字段

```ts
interface MaterialStore {
  categoryTree: Category[]
  currentFilters: {
    keyword?: string
    categoryId?: string
    brandId?: string
    status?: 'active' | 'discontinued'
    minPrice?: number
    maxPrice?: number
  }
  searchResults: { total: number; items: SkuListItem[] }
  searchLoading: boolean
  currentSku: SkuDetail | null

  actions: {
    fetchCategoryTree(): Promise<void>
    search(params: SearchParams): Promise<void>
    fetchSku(id: string): Promise<void>
  }
}
```

### 3.6 P1 退出 checklist

#### p1-01 退出
- [ ] 6 张 material 表 migration 通过
- [ ] 所有 `/api/v1/supply/materials/*` 和 `/api/v1/supply/price-lists` 接口实现并通过 OpenAPI 校验
- [ ] 搜索接口在 1000+ SKU 数据下 P95 < 200ms(默认 ILIKE);若启用 pg_trgm,P95 < 100ms
- [ ] 价格表 CRUD 支持多版本;查询接口正确返回当前生效价
- [ ] 类目树 CRUD;支持多级嵌套与 sort_order
- [ ] 单元测试覆盖率 ≥ 80%
- [ ] 类目/品牌/产品/SKU CRUD、价格表与价格项 CRUD、产品上架/下架操作均落 audit 记录(对应主 spec §4.4 material 域清单)

#### p1-02 退出
- [ ] 材料中心 UI(列表/详情/类目/品牌/产品/SKU/价格)所有页面手工 E2E 通过
- [ ] 算量员/管理员在 supply-web 内搜索 SKU 通过
- [ ] 大列表(>500 行)滚动流畅
- [ ] pytest 全部通过、ruff 0 issue、前端 typecheck 通过

#### P1-ext(可选)
- **p1-ext-01**:批量导入产品(Excel 模板上传),错误行返回详细位置;成功率统计
- **p1-ext-02**:产品图片上传(`POST /api/v1/supply/materials/{sku_id}/media` + 品牌 Logo 上传);走预签名 URL,前端不直传 API;`materials_media_assets` 表完整投入使用

### 3.7 P1 监控指标

| 指标 | 类型 | 标签 | 用途 |
|---|---|---|---|
| `material_search_total` | counter | `tenant_id` | 搜索调用量 |
| `material_search_p95_ms` | histogram | - | 搜索性能 |
| `material_crud_total` | counter | `entity`(category/brand/product/sku/price_list), `op`(create/update/delete) | CRUD 操作频率 |

---

## 4. Phase 2 L3:Quote

### 4.1 quote 域表 schema

#### 4.1.1 `quotes_projects`

```python
class QuoteProject(TenantScopedBase):
    __tablename__ = "quotes_projects"
    code: Mapped[str] = mapped_column(String(64), nullable=False)  # 项目编号(SU 推送提供)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    client_name: Mapped[str | None] = mapped_column(String(128))
    address: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|archived

    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_projects_tenant_code"),)
```

#### 4.1.2 `quotes_imports`

```python
class QuoteImport(TenantScopedBase):
    __tablename__ = "quotes_imports"
    quote_project_id: Mapped[str] = mapped_column(String(36), ForeignKey("quotes_projects.id"))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    imported_by: Mapped[str] = mapped_column(String(36))  # identity_user_id
    plugin_version: Mapped[str | None] = mapped_column(String(32))
    su_version: Mapped[str | None] = mapped_column(String(32))
    protocol_version: Mapped[str] = mapped_column(String(16), default="v1")
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|superseded

    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_imports_idem"),
        Index("ix_imports_project_status", "quote_project_id", "status"),
    )
```

#### 4.1.3 `quotes_scenes`

```python
class QuoteScene(TenantScopedBase):
    __tablename__ = "quotes_scenes"
    import_id: Mapped[str] = mapped_column(String(36), ForeignKey("quotes_imports.id"))
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    area_m2: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (Index("ix_scenes_tenant_import", "tenant_id", "import_id"),)
```

#### 4.1.4 `quotes_bom_items`

```python
class BomItem(TenantScopedBase):
    __tablename__ = "quotes_bom_items"
    scene_id: Mapped[str] = mapped_column(String(36), ForeignKey("quotes_scenes.id"))
    import_id: Mapped[str] = mapped_column(String(36), ForeignKey("quotes_imports.id"))
    surface_type: Mapped[str] = mapped_column(String(32))  # floor|wall|ceiling|window|door|other
    material_tag: Mapped[str] = mapped_column(String(128), nullable=False)  # SU 推送标签
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    # 映射后快照字段(算量员映射 SKU 时填充)
    mapped_sku_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sku_code_snapshot: Mapped[str | None] = mapped_column(String(64))
    sku_name_snapshot: Mapped[str | None] = mapped_column(String(128))
    brand_name_snapshot: Mapped[str | None] = mapped_column(String(128))
    unit_price_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    price_list_id_snapshot: Mapped[str | None] = mapped_column(String(36))
    notes: Mapped[str | None] = mapped_column(Text)  # 算量员手工备注

    __table_args__ = (
        Index("ix_bom_tenant_scene", "tenant_id", "scene_id"),
        Index("ix_bom_tenant_import", "tenant_id", "import_id"),
        Index("ix_bom_tenant_mapped", "tenant_id", "mapped_sku_id"),
    )
```

#### 4.1.5 `quotes_exports`

```python
class QuoteExport(TenantScopedBase):
    __tablename__ = "quotes_exports"
    quote_project_id: Mapped[str] = mapped_column(String(36), ForeignKey("quotes_projects.id"))
    format: Mapped[str] = mapped_column(String(16), nullable=False)  # excel|pdf
    template: Mapped[str] = mapped_column(String(32))  # detailed|summary|simple
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|processing|completed|failed
    file_object_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("platform_file_objects.id"))
    error_message: Mapped[str | None] = mapped_column(Text)
    celery_task_id: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_exports_tenant_project", "tenant_id", "quote_project_id"),)
```

**租户 FK 约束**:
- `quotes_imports.quote_project_id`、`quotes_scenes.import_id`、`quotes_bom_items.scene_id/import_id`、`quotes_exports.quote_project_id` 均必须校验被引用对象属于同一 `tenant_id`。
- `quotes_bom_items.mapped_sku_id` 与 `price_list_id_snapshot` 写入时必须来自当前 tenant 的 Material 数据;跨租户引用返回 `404 NOT_FOUND`。
- API 层所有 quote `{id}` / `{item_id}` / `{export_id}` 组合都必须按当前 `tenant_id` 过滤,禁止只按单 ID 查询。

### 4.2 SU 推送接口完整规格

#### `POST /api/v1/su/quotes`

**鉴权**:JWT + `client_id='su-plugin'` + `quote:ingest` + 租户启用 `supply_chain`

**Payload**:
```json
{
  "idempotency_key": "su-2026-06-05-abc123",
  "protocol_version": "v1",
  "project": {
    "code": "PRJ-2026-001",
    "name": "府系 A 栋样板间",
    "client_name": "保利地产",
    "address": "..."
  },
  "plugin_meta": {
    "su_version": "2024",
    "plugin_version": "1.2.0"
  },
  "scenes": [
    {
      "code": "living-room",
      "name": "客厅",
      "area_m2": 35.2,
      "sort_order": 1,
      "bom": [
        { "surface": "floor", "material_tag": "瓷砖-800x800-A1", "quantity": 35.2, "unit": "m2" },
        { "surface": "wall",  "material_tag": "乳胶漆-米白",     "quantity": 78.5, "unit": "m2" }
      ]
    }
  ]
}
```

**响应 200**:
```json
{
  "quote_id": "<quote_project_id>",
  "import_id": "<quote_import_id>",
  "web_url": "https://.../supply/quote/<quote_project_id>"
}
```

**错误**:
| 情况 | HTTP | 响应 |
|---|---|---|
| Token 无效/过期 | 401 | `AUTH_INVALID` |
| 不是 SU 插件 client | 403 | `WRONG_CLIENT` |
| 模块未启用 | 403 | `MODULE_DISABLED` |
| 缺 `quote:ingest` 权限 | 403 | `PERMISSION_DENIED` |
| Payload 格式错误 | 422 | Pydantic 校验错误详情 |
| 数据库写入失败 | 500 | `INGEST_FAILED` + `trace_id` |
| 限流(60/min/会话) | 429 | `RATE_LIMITED` + `retry_after_seconds` |

### 4.3 SU 推送处理逻辑(事务内)

1. 校验 JWT 完成 5 项断言(详 §2.10),从 token 取 `tenant_id` / `identity_user_id` / `membership_id`
2. 按 `(tenant_id, idempotency_key)` 去重:同 key 已存在则直接返回已有 `{quote_id, import_id}`
3. Pydantic schema 校验 payload
4. 调 `QuoteService.ingest_su_payload(payload, subject)`,事务内:
   - 找/建 `QuoteProject`(按 `tenant_id + project.code`)
   - 锁定同 `quote_project_id` 的上一批 active `QuoteImport`,读取其 BoM SKU 映射快照(用于继承)
   - 把同 `quote_project_id` 的旧 `QuoteImport.status` 改为 `superseded`
   - 创建新 `QuoteImport`(`status='active'`,绑定 idempotency_key)
   - 写入 `QuoteScene` 和 `BomItem`,全部绑定到新 `import_id`
   - **自动继承上一批次相同 `material_tag` 的 SKU 映射**(使用已锁定旧批次的 bom_items 中相同 material_tag 的 mapped_sku_id 与价格快照,复制到新批次的对应行)
   - 写入 outbox 事件 `quote.ingested`,payload `{quote_id, import_id, tenant_id, bom_count, scene_count}`
5. 返回 `{quote_id, import_id, web_url}`

**事务约束**:整个 ingest 在单一 `session.begin()` 内,Outbox 与业务表同事务。

**幂等冲突处理**:`UniqueConstraint("tenant_id", "idempotency_key")` 命中时捕获 `IntegrityError`,查回已有 `QuoteImport` 返回结果,不抛 500。

### 4.4 supply quote API 详细规格

#### `GET /api/v1/supply/quotes`

**鉴权**:`require_permission('quote:read')`
**Query**:`status`(active/archived)、`keyword`、`page`、`page_size`、`from_date` / `to_date`
**响应**:报价项目列表(`QuoteProject` + 当前 active import 概览)

#### `GET /api/v1/supply/quotes/{id}`

**鉴权**:`require_permission('quote:read')`
**响应 200**:
```json
{
  "project": { "id": "...", "code": "...", "name": "...", "imported_at": "..." },
  "import": { "id": "...", "plugin_version": "...", "status": "active" },
  "scenes": [
    {
      "id": "...",
      "code": "living-room",
      "name": "客厅",
      "area_m2": "35.2",
      "bom_items": [
        {
          "id": "...",
          "surface_type": "floor",
          "material_tag": "瓷砖-800x800-A1",
          "quantity": "35.2",
          "unit": "m2",
          "mapped_sku": {
            "sku_id": "...",
            "code": "TILE-800-A1",
            "name": "瓷砖 800x800 A1",
            "brand_name": "马可波罗",
            "unit_price": "65.00",
            "currency": "CNY"
          },
          "subtotal": "2288.00"
        }
      ],
      "scene_total": "...",
      "unmapped_count": 0
    }
  ],
  "project_total": "...",
  "currency": "CNY"
}
```

#### `PATCH /api/v1/supply/quotes/{id}/bom/{item_id}`

**鉴权**:`require_permission('quote:write')`
**请求**:`{ "quantity"?: "35.0", "notes"?: "..." }`
**响应 200**:更新后的 bom item

#### `POST /api/v1/supply/quotes/{id}/bom/{item_id}/mapping`

**鉴权**:`require_permission('quote:write')`
**请求**:`{ "sku_id": "..." }`
**响应 200**:
- 服务端查 SKU + 当前生效价格,把快照字段(`sku_code_snapshot` / `sku_name_snapshot` / `brand_name_snapshot` / `unit_price_snapshot` / `price_list_id_snapshot`)写入 bom_item
- 返回更新后的 bom_item

#### `POST /api/v1/supply/quotes/{id}/exports`

**鉴权**:`require_permission('quote:export')`
**请求**:`{ "format": "excel|pdf", "template": "detailed|summary|simple" }`
**响应 202**:
```json
{
  "export_id": "...",
  "status": "pending",
  "poll_url": "/api/v1/supply/quotes/{id}/exports/{export_id}"
}
```

异步走 Celery,前端轮询 `GET poll_url` 查 status。完成后 `status='completed'` 含 `download_url`(预签名 OSS URL,过期时间 1h)。

#### `GET /api/v1/supply/quotes/{id}/exports/{export_id}`

**鉴权**:`require_permission('quote:export')`
**响应 200**:
```json
{
  "export_id": "...",
  "quote_id": "...",
  "format": "excel",
  "template": "detailed",
  "status": "pending|processing|completed|failed",
  "download_url": "https://signed-url-or-null",
  "error_message": null,
  "expires_at": "2026-06-05T12:00:00Z"
}
```
**校验**:`export_id` 必须属于 URL 中的 quote project 与当前 tenant,否则返回 `404 NOT_FOUND`。

#### `POST /api/v1/supply/quotes/{id}/archive`

**鉴权**:`require_permission('quote:write')`
**行为**:将 `QuoteProject.status` 改为 `archived`;物理保留 imports/scenes/bom/exports;记录 audit。

#### `DELETE /api/v1/supply/quotes/{id}`

**鉴权**:`require_permission('quote:write')`
**行为**:软删除 quote project(`deleted_at=now`),默认列表不再返回;物理数据保留用于审计与恢复;记录 audit。

### 4.5 WeasyPrint 系统依赖完整列表

WeasyPrint 不是纯 Python,**任一缺失会导致导出阶段卡住**。

**必装系统库**(Debian/Ubuntu apt 名):
- `libpango-1.0-0` `libpangoft2-1.0-0`(文本布局)
- `libharfbuzz0b`(字形 shaping)
- `libcairo2`
- `libgdk-pixbuf-2.0-0`
- `shared-mime-info`

**中文字体**(任选一组,确保 PDF 中文不裁字):
- 推荐:`fonts-noto-cjk` + `fonts-noto-cjk-extra`
- 备选:`fonts-wqy-microhei` + `fonts-wqy-zenhei`

**macOS Homebrew**(本地开发):
```bash
brew install pango cairo gdk-pixbuf libffi
# 字体:从 Apple 系统已带或手动安装 Noto Sans CJK
```

**三处必须同步**(p2-04 plan 退出条件):
1. **Docker**:`apps/api/Dockerfile` 加 `apt-get install ...`
2. **本地启动文档**:`docs/setup/local.md` 加 macOS 指南
3. **CI**:CI 容器或 base image 同样安装;在 `apps/api/tests/` 加 smoke test "生成 1 页含中文 PDF" 作为 CI 阻断点

### 4.6 Excel/PDF 导出实现策略

**Celery 任务**(`workers/quote_export_tasks.py`):
```python
@celery_app.task(bind=True, max_retries=3)
def export_quote(self, export_id: str):
    export = repo.get(export_id)
    try:
        export.status = "processing"
        export.started_at = now_utc()
        repo.save(export)

        quote = quote_service.get_full(export.quote_project_id, tenant_id=export.tenant_id)

        if export.format == "excel":
            file_bytes = excel_renderer.render(quote, template=export.template)
        elif export.format == "pdf":
            html = jinja_env.get_template(f"quote_{export.template}.html").render(quote=quote)
            file_bytes = weasyprint.HTML(string=html).write_pdf()

        file_obj = storage.upload(
            key=f"tenants/{export.tenant_id}/exports/quotes/{export.id}.{export.format}",
            content=file_bytes,
        )
        export.file_object_id = file_obj.id
        export.status = "completed"
        export.completed_at = now_utc()
        repo.save(export)
    except Exception as e:
        export.status = "failed"
        export.error_message = str(e)
        repo.save(export)
        raise self.retry(exc=e, countdown=60)
```

**模板存放**:`apps/api/app/domains/quote/templates/` + Jinja2

### 4.7 quote 前端

**路由**:
```ts
{ path: '/supply/quote', meta: { title: '报价', permission: 'quote:read' }, children: [
  { path: 'list', component: () => import('@/views/quote/QuoteList.vue') },
  { path: ':id', component: () => import('@/views/quote/QuoteDetail.vue') },
]}
```

**`stores/quote.ts` 字段**:
```ts
interface QuoteStore {
  currentQuote: QuoteDetail | null
  bomDraft: Map<string, Partial<BomItem>>  // 未保存的草稿,key 为 bom_item_id
  unsavedMappings: Map<string, string>  // 未保存的 SKU 映射,key 为 bom_item_id,value 为 sku_id
  exportJobs: ExportJob[]  // 进行中的导出任务

  actions: {
    fetchQuote(id): Promise<void>
    updateBomItem(itemId, patch): void  // 本地草稿
    saveBomItem(itemId): Promise<void>
    mapSku(itemId, skuId): void  // 本地
    saveMapping(itemId): Promise<void>
    requestExport(quoteId, format, template): Promise<string>  // 返回 export_id
    pollExport(exportId): Promise<ExportStatus>
  }
}
```

### 4.8 P2 退出 checklist

#### p2-01 退出
- [ ] 5 张 quote 表 migration 通过
- [ ] `platform_outbox` 表 migration 通过(若 P1 未创建,则由 p2-01 创建完整 schema;publisher 留 p3-01)
- [ ] QuoteService 单元测试覆盖率 ≥ 80%
- [ ] 事务边界规范落地:写 Outbox 与业务表同事务,异常 rollback,幂等冲突捕获

#### p2-02 退出
- [ ] `POST /api/v1/su/quotes` 通过完整 e2e 测试(curl 模拟 SU 插件):正常流程、idempotency、多批次自动继承映射、错误码全覆盖
- [ ] SU 插件鉴权 5 项断言每项有失败用例
- [ ] 限流 60/min/会话 有压测验证
- [ ] outbox 事件 `quote.ingested` 写入成功

#### p2-03 退出
- [ ] 报价列表/详情/BoM 编辑 UI 通过手工 E2E
- [ ] `MemberSessions.vue` 落地,管理员可吊销本租户成员的 SU 会话(实现 QT-15,需 `tenant:member:manage`)
- [ ] 大 BoM(>500 行)滚动流畅(必要时启用 vue-virtual-scroller)
- [ ] 算量员能完成"映射 → 汇总 → 导出"完整流程

#### p2-04 退出
- [ ] SKU 映射 UI 通过 E2E;支持类目筛选 + 关键词搜索
- [ ] Excel 导出三种模板(detailed/summary/simple)生成正确
- [ ] PDF 导出含封面 + 盖章位
- [ ] WeasyPrint 系统依赖在 Docker / 本地 / CI 三处验证;CI smoke test 通过
- [ ] 异步任务前端轮询 + 完成下载链接通过 E2E
- [ ] BoM 与材料库的价格快照不被后续调价影响(用例:导出后改价格表,重新查报价金额不变)
- [ ] 同项目二次推送时,新批次自动继承上次的 SKU 映射;旧批次数据物理保留
- [ ] SKU 映射、报价导出、报价归档/删除操作均落 audit 记录(对应主 spec §4.4 quote 域清单)

### 4.9 P2 监控指标

| 指标 | 类型 | 标签 | 用途 |
|---|---|---|---|
| `quote_ingestions_total` | counter | `status`(success/failed), `tenant_id` | SU 同步成功率 |
| `quote_ingestion_p95_ms` | histogram | - | ingest 性能 |
| `quote_exports_total` | counter | `format`(excel/pdf), `status` | 导出量 |
| `quote_export_duration_seconds` | histogram | `format` | 导出耗时 |
| `material_mapping_rate` | gauge | `tenant_id` | 当前所有 BoM 项映射 SKU 的覆盖率(业务异常信号) |

**告警**:
- SU 同步失败率 > 1% / 5min
- 报价导出 P95 > 30s
- BoM 平均映射率 < 50%

---

## 5. Phase 3 L3:Analytics

### 5.1 analytics 域表 schema

#### 5.1.1 `analytics_event_log`(scope=tenant)

```python
class AnalyticsEventLog(TenantScopedBase):
    __tablename__ = "analytics_event_log"
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    aggregate_id: Mapped[str | None] = mapped_column(String(36), index=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_from_outbox_id: Mapped[str] = mapped_column(String(36), nullable=False)

    __table_args__ = (
        Index("ix_event_log_tenant_type_time", "tenant_id", "event_type", "occurred_at"),
    )
```

#### 5.1.2 `analytics_consumed_events`(scope=cross-cutting,跨租户去重)

```python
class AnalyticsConsumedEvent(Base):
    __tablename__ = "analytics_consumed_events"
    # 主键就是 event_id (outbox 行 id)
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    consumed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    consumer: Mapped[str] = mapped_column(String(64), nullable=False)  # 标识哪个 consumer 消费的
```

> 注:`analytics_consumed_events` 不继承 `_AuditedBase` / `PlatformBase`,避免同时拥有 `id` 与 `event_id` 两个主键。`event_id` 是唯一幂等键,也是该表唯一主键。

#### 5.1.3 `analytics_metric_snapshots`(scope=tenant)

```python
class AnalyticsMetricSnapshot(TenantScopedBase):
    __tablename__ = "analytics_metric_snapshots"
    metric_key: Mapped[str] = mapped_column(String(64), nullable=False)  # quote_amount_daily
    bucket: Mapped[str] = mapped_column(String(16), nullable=False)  # day|week|month
    bucket_start: Mapped[date] = mapped_column(Date, nullable=False)
    # 空对象 {} 表示无维度;禁止 NULL,否则 PG unique constraint 无法阻止重复无维度快照
    dimensions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

    __table_args__ = (
        UniqueConstraint("tenant_id", "metric_key", "bucket", "bucket_start", "dimensions",
                         name="uq_snapshot_unique"),
        Index("ix_snapshot_tenant_metric_time", "tenant_id", "metric_key", "bucket_start"),
    )
```

#### 5.1.4 `analytics_dashboard_configs`(scope=tenant)

```python
class AnalyticsDashboardConfig(TenantScopedBase):
    __tablename__ = "analytics_dashboard_configs"
    key: Mapped[str] = mapped_column(String(64), nullable=False)  # supply_chain_overview
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    layout: Mapped[dict] = mapped_column(JSONB, nullable=False)
    visibility: Mapped[str] = mapped_column(String(16), default="tenant")  # MVP 仅 tenant;user 级看板留 P3+

    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_dashboard_tenant_key"),)
```

### 5.2 `platform_outbox` 完整 schema(scope=cross-cutting)

> **⚠ 创建阶段(主 spec §9.5)**:`platform_outbox` 表**不是** p3-01 创建,而是在首次需要预埋事件的 phase 创建:
> - **首选**:`p1-01 material-domain` 创建(若 Material 域本期发 `material.price_changed` 等事件)
> - **兜底**:`p2-01 quote-domain-skeleton` 创建(`quote.ingested` 事件)— 二选一,不重复创建
> - **p3-01 仅消费已存在的表**:实现 publisher worker + analytics 域 4 张表 + 订阅 worker;不重复定义 schema
>
> 本节 schema 是表创建时的权威字段定义,由首次创建它的 plan 完整 migration 落地;后续 phase 若需新增字段(如 batch_id),走 schema 升级 migration。

```python
class OutboxEvent(PlatformBase):
    __tablename__ = "platform_outbox"
    tenant_id: Mapped[str | None] = mapped_column(String(36), index=True)  # 路由用,可 null(platform 事件)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)  # quote.ingested, material.price_changed
    aggregate_id: Mapped[str | None] = mapped_column(String(36), index=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)  # pending|processing|published|failed
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    __table_args__ = (
        Index("ix_outbox_status_next", "status", "next_attempt_at"),
        Index("ix_outbox_type_time", "event_type", "created_at"),
    )
```

### 5.3 Outbox 写入路径(业务方使用模式)

```python
# 业务事务里同时写主表和 outbox(同一事务,原子化)
class QuoteService:
    def ingest_su_payload(self, payload: SuQuotePayload, subject: Subject) -> QuoteResult:
        with self.session.begin():
            # 1. 业务写入
            quote_project = self._upsert_project(payload.project, subject.tenant_id)
            new_import = self._create_import(quote_project, payload, subject)
            self._supersede_old_imports(quote_project.id, exclude_id=new_import.id)
            self._create_scenes_and_bom(new_import, payload.scenes, subject.tenant_id)
            self._inherit_previous_mappings(new_import, subject.tenant_id)

            # 2. 写 outbox (同事务)
            self.outbox.publish(
                event_type="quote.ingested",
                tenant_id=subject.tenant_id,
                aggregate_id=quote_project.id,
                payload={
                    "quote_id": quote_project.id,
                    "tenant_id": subject.tenant_id,
                    "import_id": new_import.id,
                    "scene_count": len(payload.scenes),
                    "bom_count": sum(len(s.bom) for s in payload.scenes),
                    "imported_by": subject.identity_user_id,
                },
            )

        return QuoteResult(quote_id=quote_project.id, import_id=new_import.id)
```

### 5.4 Outbox publisher worker(`workers/outbox_publisher.py`)

```python
@celery_app.task(name="outbox.publish_pending")
def publish_pending_outbox_events():
    """Celery Beat 每 5 秒触发"""
    batch_size = settings.outbox_publisher_batch_size  # 默认 100
    now = now_utc()

    with session_scope() as session:
        # 用 FOR UPDATE SKIP LOCKED 避免多 worker 重复
        events = session.execute(
            select(OutboxEvent)
            .where(
                OutboxEvent.status.in_(["pending", "processing"]),
                or_(
                    OutboxEvent.next_attempt_at.is_(None),
                    OutboxEvent.next_attempt_at <= now,
                ),
            )
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        ).scalars().all()

        for event in events:
            event.status = "processing"
            event.locked_at = now
            event.attempt_count += 1
            # processing 超过 visibility timeout 后允许 publisher 重新投递;避免投递后永久卡住
            event.next_attempt_at = now + timedelta(seconds=settings.outbox_visibility_timeout_seconds)

        session.commit()

        for event in events:
            try:
                # 只投递 outbox id;consumer 重新读 OutboxEvent,确保拿到 tenant_id/status/attempt_count
                process_outbox_event.delay(event.id)
            except Exception as e:
                event.last_error = str(e)
                if event.attempt_count >= settings.outbox_max_retry_attempts:
                    event.status = "failed"
                    event.failed_at = now
                    metrics.outbox_failed_total.labels(event_type=event.event_type).inc()
                else:
                    event.status = "pending"
                    # 指数退避: 30s / 1m / 5m / 30m / 1h
                    delays = [30, 60, 300, 1800, 3600]
                    event.next_attempt_at = now + timedelta(seconds=delays[event.attempt_count - 1])
                session.commit()
```

### 5.5 Analytics projector(`workers/analytics_projector.py`)

```python
@celery_app.task(name="analytics.consume_outbox_event")
def process_outbox_event(outbox_id: str):
    """消费 outbox 事件,幂等写入 analytics 表"""
    try:
        with session_scope() as session:
            event = session.execute(
                select(OutboxEvent)
                .where(OutboxEvent.id == outbox_id)
                .with_for_update()
            ).scalar_one_or_none()
            if not event or event.status == "published":
                return

            # 先插入幂等记录抢占消费权;并发重复投递时,只有一个 worker 能成功插入
            try:
                session.add(AnalyticsConsumedEvent(
                    event_id=outbox_id,
                    consumer="analytics_projector",
                ))
                session.flush()
            except IntegrityError:
                session.rollback()
                mark_outbox_published_if_consumed(outbox_id)
                return  # 已被其他 worker 消费

            # 路由到对应处理器
            handler = EVENT_HANDLERS.get(event.event_type)
            if not handler:
                logger.warning(f"No handler for {event.event_type}")
                event.status = "published"
                event.published_at = now_utc()
                session.commit()
                return

            try:
                # handler 必须使用 event.tenant_id 写 tenant-scoped analytics 表
                handler(session, event)
                event.status = "published"
                event.published_at = now_utc()
                session.commit()
            except Exception:
                # 关键:先 rollback,确保 handler 已写入的 event_log/snapshot 不会部分提交
                session.rollback()
                raise
    except Exception as e:
        record_outbox_failure(outbox_id, str(e))
        raise


def mark_outbox_published_if_consumed(outbox_id: str):
    with session_scope() as session:
        event = session.get(OutboxEvent, outbox_id)
        if event and event.status != "published":
            event.status = "published"
            event.published_at = now_utc()
            session.commit()


def record_outbox_failure(outbox_id: str, error_message: str):
    with session_scope() as session:
        event = session.execute(
            select(OutboxEvent)
            .where(OutboxEvent.id == outbox_id)
            .with_for_update()
        ).scalar_one_or_none()
        if not event or event.status == "published":
            return

        event.last_error = error_message
        if event.attempt_count >= settings.outbox_max_retry_attempts:
            event.status = "failed"
            event.failed_at = now_utc()
            metrics.outbox_failed_total.labels(event_type=event.event_type).inc()
        else:
            event.status = "pending"
            delays = [30, 60, 300, 1800, 3600]
            event.next_attempt_at = now_utc() + timedelta(seconds=delays[event.attempt_count - 1])
        session.commit()


EVENT_HANDLERS = {
    "quote.ingested": handle_quote_ingested,
    "material.price_changed": handle_price_changed,
    # ...
}
```

### 5.6 失败重试与幂等策略

- **消费侧幂等键**:`event.id`(outbox 行 id),`analytics_consumed_events` PK
- **重试**:单事件最多 5 次,指数退避 30s / 1m / 5m / 30m / 1h(由 outbox `next_attempt_at` 控制)
- **达上限**:`status='failed'`,`last_error` 记录原因;触发 `outbox_failed_total` 告警
- **失败事件池**:MVP 不新增独立失败队列;failed 事件留在 `platform_outbox`,管理端提供"失败事件"列表 + 手动 `POST /api/v1/supply/admin/outbox/{event_id}/retry` 重置 `status='pending'`
- **监控**:`outbox_pending_age_seconds`(最老 pending 事件年龄) + `outbox_failed_total{event_type}`

### 5.7 analytics API 详细规格

#### `GET /api/v1/supply/dashboards/{key}`

**鉴权**:`require_permission('analytics:dashboard:read')`
**响应**:看板配置 JSON(layout + widgets)

#### `GET /api/v1/supply/metrics/{key}?from=&to=&bucket=&dimensions=`

**鉴权**:`require_permission('analytics:dashboard:read')`
**Query**:
- `from` / `to`:日期范围
- `bucket`:day|week|month
- `dimensions`:JSON 编码,如 `{"brand_id": "..."}`

**响应**:
```json
{
  "metric_key": "quote_amount_daily",
  "bucket": "day",
  "data": [
    {"bucket_start": "2026-06-01", "value": "12500.00"},
    {"bucket_start": "2026-06-02", "value": "15800.00"}
  ]
}
```

#### `GET /api/v1/supply/admin/outbox?status=failed`

**鉴权**:`require_permission('analytics:dashboard:read')` 或 `require_permission('tenant:member:manage')`
**响应**:当前 tenant 的 failed 事件列表;不得返回其他 tenant 或 platform 事件

#### `POST /api/v1/supply/admin/outbox/{event_id}/retry`

**鉴权**:`require_permission('tenant:member:manage')`;这是有副作用的运维动作,不能只用 `analytics:dashboard:read`
**行为**:仅允许重试当前 tenant 的 failed 事件;reset `status='pending'`, `next_attempt_at=now`, `attempt_count=0`,事件会被下次 publisher 重试

### 5.8 看板前端

**路由**:
```ts
{
  path: '/supply/analytics',
  meta: { title: '供应链看板', permission: 'analytics:dashboard:read' },
  component: () => import('@/views/analytics/SupplyChainDashboard.vue'),
}
```

**Widgets**(`views/analytics/widgets/`):
- `QuoteAmountTrend.vue`(AN-03)
- `MaterialUsageRanking.vue`(AN-04)
- `SuSyncStats.vue`(AN-06)
- `QuoteStatusPie.vue`(AN-02)
- `CategorySalesDistribution.vue`(AN-05)
- `OperatorActivity.vue`(AN-07)

每个 widget 接受 `{ from, to, bucket, filters }` props,内部调 `/api/v1/supply/metrics/<key>`。

**看板导出**:P3 MVP 不新增后端导出 API;供应链看板 PDF/PNG 由前端基于当前筛选状态本地生成(如浏览器打印 PDF / canvas 截图),导出内容不写数据库。

### 5.9 P3 退出 checklist

#### p3-01 退出
- [ ] Outbox publisher worker 落地并消费已存在的 `platform_outbox` 表(若前置 phase 未创建,本 plan 必须先补完整 schema migration)
- [ ] `FOR UPDATE SKIP LOCKED` 多 worker 并发测试通过(无重复消费)
- [ ] 失败重试:5 次指数退避验证通过;达上限 `status='failed'` + 告警触发
- [ ] `analytics_event_log` + `analytics_metric_snapshots` + `analytics_dashboard_configs` + `analytics_consumed_events` 4 张表 migration 通过
- [ ] Analytics projector 消费 `quote.ingested` 写入 event_log,幂等检查通过(重复投递不重复写)
- [ ] Material/Quote 业务写入 → Outbox 投递 → analytics 表更新 < 5s P95

#### p3-02 退出
- [ ] 供应链看板页(6 个 widgets)实现,数据正确
- [ ] 时间维度(day/week/month)和维度交叉(项目/品牌/类目)筛选可用;年/自定义 bucket 留后续增强
- [ ] 看板导出 PDF/PNG 可用
- [ ] 看板查询不查业务表(检查 SQL log)
- [ ] **基于已有事件**新增聚合指标只改 analytics 域,业务域零变动(若新指标需业务域未发出的事件,走业务域 spec 修订流程)
- [ ] Outbox failed 事件能在 supply-web 管理视图列出、手动 retry

### 5.10 P3 监控指标

| 指标 | 类型 | 标签 | 用途 |
|---|---|---|---|
| `outbox_pending_age_seconds` | gauge | - | 最老 pending 事件年龄 |
| `outbox_failed_total` | counter | `event_type` | failed 事件累计 |
| `outbox_published_total` | counter | `event_type` | published 累计 |
| `analytics_projector_lag_seconds` | gauge | `event_type` | event 从 outbox 写入到 analytics 表的延迟 |
| `dashboard_query_duration_ms` | histogram | `dashboard_key` | 看板查询性能 |

---

## 6. 完整 OSS 路径模板

复用 `app/core/storage.py`。所有路径以 `tenants/{tenant_id}/` 开头(便于按租户清理与配额管理):

| 内容 | 路径模板 | 用途 |
|---|---|---|
| 材料产品图 | `tenants/{tenant_id}/materials/{product_id}/{asset_id}.{jpg|png|webp}` | P1-ext |
| 材料 3D 模型 | `tenants/{tenant_id}/materials/{product_id}/{asset_id}.glb` | P3+ |
| 品牌 Logo | `tenants/{tenant_id}/brands/{brand_id}/logo.{png|svg}` | P1-ext |
| 报价 Excel | `tenants/{tenant_id}/exports/quotes/{export_id}.xlsx` | P2 |
| 报价 PDF | `tenants/{tenant_id}/exports/quotes/{export_id}.pdf` | P2 |
| 批量导入模板 / 上传 | `tenants/{tenant_id}/imports/products/{import_id}.xlsx` | P1-ext |

业务表只存 `file_object_id`,不直接存 OSS 路径(由 `platform_file_objects` 表维护映射)。

### 6.1 `platform_file_objects` schema(scope=cross-cutting)

若现有项目已有等价文件对象表,按现有表复用;否则新增下列字段作为统一契约:

```python
class PlatformFileObject(PlatformBase):
    __tablename__ = "platform_file_objects"
    tenant_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenants.id"), index=True)
    bucket: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(128))
    byte_size: Mapped[int | None] = mapped_column(Integer)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)  # material_media|quote_export|import_upload
    storage_provider: Mapped[str] = mapped_column(String(32), default="oss")
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|deleted

    __table_args__ = (
        UniqueConstraint("bucket", "object_key", name="uq_file_object_bucket_key"),
        Index("ix_file_objects_tenant_purpose", "tenant_id", "purpose"),
    )
```

---

## 7. 完整 settings 配置项

`app/core/config.py` 新增(所有项有合理默认值,向后兼容):

```python
# Phase 0 IAM
jwt_secret_key: str  # 必须环境变量
jwt_algorithm: str = "HS256"
jwt_access_token_expire_minutes: int = 15
jwt_refresh_token_expire_days: int = 30
password_hash_scheme: str = "argon2"
session_max_active_per_user: int = 20

# Phase 1 Material
material_search_enable_fuzzy: bool = True  # 是否启用 pg_trgm
material_default_page_size: int = 20
material_max_page_size: int = 100

# Phase 2 Quote
quote_su_rate_limit_per_minute: int = 60
quote_export_excel_max_rows: int = 50000
quote_export_pdf_max_pages: int = 200
quote_export_signed_url_expire_seconds: int = 3600

# Phase 3 Analytics / Outbox
outbox_publisher_batch_size: int = 100
outbox_publisher_poll_interval_seconds: int = 5
outbox_visibility_timeout_seconds: int = 300  # processing 超时后允许重新投递
outbox_max_retry_attempts: int = 5
outbox_pending_alert_threshold_seconds: int = 300  # 5 分钟未消费触发告警
```

---

## 8. 待 plan 阶段决定的细节

以下项目本 L3 reference 未硬性规定,留给 plan 决策:

- JWT 库具体选型(PyJWT vs python-jose)
- HS256 vs RS256(密钥管理复杂度 vs 安全性)
- argon2 vs bcrypt password 哈希
- `materials_media_assets` 是否在 P1 主线引入(默认 P1-ext)
- 是否引入 MFA 支持(默认不强制)
- 平台级 permission_version 字段位置(建议 `identity_users.platform_permission_version`)
- 是否引入独立失败队列(默认否,失败留 outbox)
- pg_trgm 是 P1-01 直接启用还是按性能压测结果触发(默认按需启用)
- 报价 Excel/PDF 三种模板的具体样式(由业务方提供模板)
- ~~`tenant_membership_roles` 关联表 schema 详情~~(v3.0 已在 §2.1.8a 完整列出)
- `password_reset` / 邮件验证 / MFA 等扩展接口(本期不要求,后续 spec)
- **C 端用户身份模型**:**方案已定**(独立 `consumer_users` + 每租户独立 appid + 单 openid 绑一 tenant,见 spec §10.6.1);Phase 0 仅做占位(`SubjectScope.CONSUMER` enum + 2 个 disabled 微信 client_id);完整表与 API 落地由 C 端入口 spec 实施
- **租户邀请流程具体实现**(v3.0 新增):邮件邀请 vs 邀请码链接 vs 平台 admin 直建,Phase 0 plan 选一种(本期可 stub 为"平台 admin 直建 + 首次登录改密码")
- **平台预设 role 的升级机制**:若未来需要给 `tenant-admin` 加新 permission,如何在不破坏现有租户授权语义的前提下完成 migration
- **租户级"默认新成员 role"配置**:是否支持 tenant-admin 配置"新加入成员自动绑定某 role"(本期默认 0 role,见 spec §4.3)

---

**文档结束**
