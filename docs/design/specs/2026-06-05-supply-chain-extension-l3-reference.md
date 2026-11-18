# 供应链扩展 · L3 详细设计参考

**版本**:v3.0(配套主 spec v3.0)
**日期**:2026-06-05
**配套 spec**:`docs/design/specs/2026-06-05-supply-chain-extension-design.md`(v3.0)
**目的**:为各 phase plan 提供 L3 详细设计参考素材
**状态**:参考素材库,与主 spec v3.0 核心设计对齐

**2026-08-06 实现对齐**:当前实现为 23 个 permission、3 个系统 role（含后续运营规格引入的 `ops-admin`）和 13 张 identity 表（含后续增加的 `platform_user_roles`）；租户路径强制校验 token tenant，角色软删除后 code 可复用。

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
| 权限点清单 + 默认角色 | spec | 当前 25 个 permission code + 3 个系统 role |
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
| `WRONG_CLIENT` | 403 | client_id 不符合接口约束(如 SU 推送要求 `client_id='su-plugin'`) | quantity |
| `PERMISSION_DENIED` | 403 | 缺权限点 | 所有 |
| `NO_MEMBERSHIP` | 403 | 用户在目标 tenant 无 active membership | identity (login/switch-entry) |
| `MODULE_DISABLED` | 403 | 目标 tenant 未启用所需模块 | identity, su |
| `PERMISSION_PROMOTION_DENIED` | 403 | 租户自建 role 试图包含管理类 permission(`platform:*` / `tenant:role:manage` / `tenant:member:manage` / `tenant:invite`)— 防提权黑名单(v3.0,详 §2.1.6) | identity (role CRUD) |
| `SYSTEM_ROLE_IMMUTABLE` | 403 | 删除任意系统角色；修改 `platform-admin` / `tenant-admin`；修改 `project-ops` / `brand-party` / `design-supplier` 的名称或描述 | identity (role PATCH/DELETE) |
| `SYSTEM_ROLE_PERMISSION_LOCKED` | 403 | 供应商权限覆盖不是正好 `overview:read` + `material:read` + `material:own:write` + `material:brand:manage` + `material:product:manage` | identity (role PATCH) |
| `CROSS_TENANT_ROLE` | 403 | 试图绑定其他 tenant 的自建 role 给本租户成员(v3.0,详 §2.1.8a 业务约束) | identity (PUT memberships/.../roles) |
| `TENANT_SELECTION_REQUIRED` | 400 | 多 membership 用户未传 `tenant_id`,返回候选列表 | identity (login/switch-entry) |
| `NOT_FOUND` | 404 | **通用**:用于跨租户访问防护场景(故意不暴露资源是否存在,避免枚举攻击;如成员 / 会话 / 导出 不属于当前 tenant 时) | identity, quantity |
| `<DOMAIN>_NOT_FOUND` | 404 | **域内**:明确告知客户端某域内资源不存在(如 `MATERIAL_NOT_FOUND` / `QUANTITY_SHEET_NOT_FOUND`),用于域内业务 ID 直接不存在的场景 | material, quantity |
| `INVALID_QUANTITY_PAYLOAD` | 422 | SU v2 算量 payload 不符合当前契约 | quantity |
| `CODE_EXISTS` | 409 | 当前 tenant 内 code 已存在(类目/品牌/产品/SKU/价格表等) | material |
| `MATERIAL_IN_USE` | 409 | 产品/品牌/类目仍被 active 下游实体引用,不能软删 | material |
| `INVALID_PRICE_LIST` | 422 | 价格表请求非法(如重复 SKU、价格为负、日期范围非法) | material |
| `PRICE_LIST_NOT_DRAFT` | 409 | 非 draft 价格表不允许编辑或重复 publish | material |
| `INVALID_PART_UPDATE` | 400 | 算量部品更新不符合运营版本约束 | quantity |
| `LAST_TENANT_ADMIN_REQUIRED` | 409 | 解绑或移出后该 tenant 将没有任何 active tenant-admin(v3.0 委派规则,详 spec §4.3);仅持有 `platform:membership:manage` 的平台 subject 可在改角色时强制操作 | identity (PUT memberships/.../roles, DELETE role, DELETE membership) |
| `CANNOT_DELETE_SELF` | 409 | 不能删除当前登录账号 | identity (DELETE membership) |
| `LAST_PLATFORM_ADMIN_REQUIRED` | 409 | 撤销/禁用后将没有任何 active platform-admin | identity (platform role / user status update) |
| `TENANT_CODE_EXISTS` | 409 | 租户 code 已存在 | identity (POST tenants) |
| `IDENTITY_USER_EXISTS` | 409 | 邮箱或手机号已存在 | identity (POST users) |
| `MEMBERSHIP_EXISTS` | 409 | 用户已加入目标租户 | identity (POST memberships) |
| `INVALID_ROLE_IDS` | 400 | role_ids 重复或请求格式无效 | identity (role binding) |
| `INVALID_PERMISSIONS` | 400 | permissions 列表包含重复项或其他无效结构 | identity (role CRUD) |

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
| PDF 生成 | WeasyPrint | ≥ 62 |
| 模板渲染 | Jinja2 | ≥ 3.1 |
| JWT 库 | PyJWT | ≥ 2.13 |
| 测试 | pytest | 复用 |
| Lint | ruff | 复用 |
| 包管理 | uv | 复用 |
| 前端框架 | Vue + Vite | 3 + 5 |
| 前端语言 | TypeScript | 复用 |
| UI 组件 | Element Plus | 复用 |
| 状态管理 | Pinia | 复用 |
| 路由 | Vue Router | 复用 |
| 图表 | ECharts + vue-echarts | 按需引入 |
| 前端测试 | Vitest | 当前已配置 |

---

## 2. Phase 0 L3:IAM / 租户 / 权限基础

### 2.1 identity 域表 schema

#### 2.1.1 `identity_users`(scope=global)

```python
class IdentityUser(PlatformBase):
    __tablename__ = "identity_users"
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)  # 遗留列，不再使用
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)  # argon2/bcrypt
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")  # active|disabled|locked
    platform_permission_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # mfa_secret 等敏感字段如启用 MFA 由 plan 决定

    __table_args__ = (
        UniqueConstraint("email", name="uq_identity_users_email"),
        UniqueConstraint("phone", name="uq_identity_users_phone"),
        CheckConstraint("email IS NOT NULL OR phone IS NOT NULL", name="ck_identity_users_login_identifier"),
        Index("ix_identity_users_status", "status"),
    )
```

邮箱和手机号至少保留一项，均可用于密码登录。旧 `username` 列仅保留遗留数据，不再用于建号、响应或登录；手机号单独建号后，回滚到邮箱必填版本前须先处理这些账号。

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
    # tenant_id null = 平台预设 role(platform-admin / tenant-admin / ops-admin)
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
- 平台预设 role(`is_system=true`)不能被 tenant-admin 删除。`platform-admin` / `tenant-admin` 的名称、描述和权限也不能改。`project-ops` / `brand-party` / `design-supplier` 的名称和描述不能改；权限可以按租户写入覆盖，不改全局 `role_permissions`
- 租户自建 role 的 `scope` 必须是 `tenant`(不能创建 `scope=platform` 的自建 role)
- 租户自建 role 不能绑定 `platform:*` permission 或 `tenant:role:manage` / `tenant:member:manage` / `tenant:invite`(避免提权;允许列表见 §2.7 role CRUD 接口)

#### 2.1.7 `permissions`(scope=global)

```python
class Permission(PlatformBase):
    __tablename__ = "permissions"
    code: Mapped[str] = mapped_column(String(64), nullable=False)  # 如 material:write
    scope: Mapped[str] = mapped_column(String(16), nullable=False)  # platform|tenant
    category: Mapped[str] = mapped_column(String(32), nullable=False)  # 一级目录编码
    category_name: Mapped[str] = mapped_column(String(64), nullable=False)
    category_order: Mapped[int] = mapped_column(Integer, nullable=False)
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
| `wechat-mini-app` | `wechat` | 微信小程序(占位) | v3.0 占位;实际 appid 由 `tenant_app_bindings` 表登记(每租户独立 appid,见 spec §10.6);本期不签发 token |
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
- `/api/v1/su/*` → `require_permission('quantity:ingest')` + `require_client_id('su-plugin')` + 模块授权校验

### 2.5 permission_version bump 规则与实现

**bump 触发场景**(对应 `tenant_memberships.permission_version`;本期 6 个必做场景 + 1 个预留场景):
1. 给 membership 绑定/解绑 role(`PUT /memberships/{id}/roles`) → bump 该 membership
2. membership 状态变化(active ↔ disabled) → bump
3. 该 tenant 的 `tenant_module_access` 变化 → 该 tenant 所有 active membership bump
4. **租户自定义 role 的 permission 组合变化**(`PATCH /tenants/{tid}/roles/{rid}`,改 permissions[]) → bump 绑定该 role 的所有 membership
5. **租户自定义 role 被删除**(`DELETE /tenants/{tid}/roles/{rid}`) → bump 之前绑定该 role 的所有 membership(解绑前)
6. 全局系统角色模板的 permission 不通过租户接口修改;平台升级时改模板需要数据 migration。`project-ops` / `brand-party` / `design-supplier` 的本租户权限覆盖变化时,只 bump 该租户里绑定该角色的 membership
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
- 应记录:`client_id`、`X-Client` header、IP 与登录账号的脱敏值；当前实现尚未写入尝试账号，不应将完整手机号写入审计载荷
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
  "account": "alice@example.com",  // 邮箱或手机号；旧请求键 username 仅作过渡兼容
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
    "roles": ["role-clgly"],  // 示例为“材料管理员”租户自建 role；ops-admin 仅用于受控跨域运营
    "permissions": ["material:read", "quantity:write", "..."]
  }
}
```

**响应 400 `TENANT_SELECTION_REQUIRED`**(多 membership 用户未传 tenant_id):
```json
{
  "code": "TENANT_SELECTION_REQUIRED",
  "message": "Please select a tenant",
  "available_tenants": [
    {"tenant_id": "t1", "tenant_name": "Tenant A", "roles": ["role-clgly"]},  // “材料管理员”租户自建 role
    {"tenant_id": "t2", "tenant_name": "Tenant B", "roles": ["role-sly"]}   // “算量员”租户自建 role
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
  "email": "...",
  "phone": null,
  "display_name": "...",
  "subject_scope": "tenant|platform",
  "tenant": {"id": "...", "name": "...", "code": "..."},  // tenant scope 时
  "membership": {"id": "...", "joined_at": "..."},  // tenant scope 时
  "client_id": "...",
  "client_type": "...",
  "roles": ["role-clgly"],  // 示例为“材料管理员”租户自建 role；ops-admin 仅用于受控跨域运营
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

#### 平台租户与统一身份管理接口

- `GET /api/v1/identity/tenants`：`platform:tenant:manage`，列出租户及已启用模块。
- `POST /api/v1/identity/tenants`：`platform:tenant:manage`，创建租户并设置初始 `supply` / `render` / `ops` 模块。
- `PATCH /api/v1/identity/tenants/{tenant_id}`：`platform:tenant:manage`，更新名称、描述或 `active/suspended` 状态；状态变化 bump 全租户 membership permission_version。
- `GET /api/v1/identity/users` / `POST /api/v1/identity/users` / `PATCH /api/v1/identity/users/{user_id}`：`platform:user:manage`，维护统一身份的邮箱、手机号、显示名称及启停状态；邮箱与手机号至少保留一项，显式传 `null` 可清空其中一项。
- `POST /api/v1/identity/users/{user_id}/reset-password`：`platform:user:manage`，设置统一身份新密码并撤销该账号在平台和所有租户的会话及刷新令牌；允许处理跨租户或具有平台角色的账号。审计仅记录操作人与目标用户 ID，不记录密码。
- `GET /api/v1/identity/permissions`：`platform:user:manage`，返回只读权限目录、可分配性以及系统/自定义角色引用情况。
- `GET /api/v1/identity/platform-roles` / `PUT /api/v1/identity/users/{user_id}/platform-roles`：`platform:user:manage`，维护平台角色并 bump `platform_permission_version`；禁止移除或禁用最后一个 platform-admin。
- `POST /api/v1/identity/tenants/{tenant_id}/memberships`：`platform:membership:manage`，为已有 identity user 创建 membership，可同时绑定首批 role；未传 role 时保持零权限。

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
      "code": "role-gjsly",
      "scope": "tenant",
      "name": "高级算量员",
      "is_system": false,
      "tenant_id": "<this tenant>",
      "permissions": ["material:read", "quantity:read", "quantity:write", "quantity:export", "quantity:ingest"]
    }
  ]
}
```

#### `GET /api/v1/identity/tenants/{tenant_id}/permissions`

**鉴权**:`require_permission('tenant:role:manage')` 且 URL tenant 必须等于 token tenant。
**响应**:动态返回当前可授予给租户自定义 role 的 permission；自动排除所有 `platform:*` 和 `tenant:role:manage` / `tenant:member:manage` / `tenant:invite`，管理端不得维护静态权限清单。
**分类字段**:`category` / `category_name` / `category_order` 由后端权限注册表统一维护，对应管理端一级目录；新建/编辑角色页面必须按该顺序分组展示，不得再按 Code 前缀推导分类。
**管理端入口**:`/supply/permissions`，位于“系统设置 → 权限目录”；页面结合租户角色列表展示系统角色和自定义角色引用情况。
租户端角色引用展示角色名称，单类超过 2 个时折叠为 `+N` 并通过悬浮查看完整列表；平台端因跨租户引用可能较多，系统角色与自定义角色均只展示引用数量。

#### `GET /api/v1/identity/permissions`

**鉴权**:`require_platform_permission('platform:user:manage')`
**用途**:平台管理端“权限目录”只读列表。
**管理端入口**:`/platform/permissions`。
**响应字段**:
- `code` / `scope` / `category` / `category_name` / `category_order` / `description` / `status`
- `assignable`：是否允许租户自定义角色分配
- `system_roles`：引用该权限的 active 系统角色 Code
- `custom_role_count`：引用该权限的 active 自定义角色数量

权限 Code 仍由代码清单注册；权限目录不提供新增、修改 Code 或删除能力。
权限分类以管理端一级目录为准：`overview`（概览）、`business`（业务管理）、`project`（项目管理）、`material`（物料中心）、`system`（系统设置）；平台权限使用 `platform`（平台管理）。算量菜单和算量动作权限归在项目管理下，不再单独使用 `quantity` 一级目录。

#### `POST /api/v1/identity/tenants/{tenant_id}/roles`

**鉴权**:`require_permission('tenant:role:manage')`
**请求**:
```json
{
  "name": "高级算量员",
  "description": "可推 SU + 编辑智能算量 + 看板",
  "permissions": ["material:read", "quantity:read", "quantity:write", "quantity:export", "quantity:ingest", "analytics:dashboard:read"]
}
```

**响应 201**:同 GET 单条
**校验**(防提权,在 service 层 + DB 层):
- 所有 `permissions[]` 必须存在于 `permissions` 表
- `permissions[]` 不允许重复，且只能绑定 active tenant scope permission；重复返回 `400 INVALID_PERMISSIONS`
- 不允许包含黑名单 permission（`platform:*`、`tenant:role:manage`、`tenant:member:manage`、`tenant:profile:manage`、`tenant:organization:manage`、`tenant:user:manage`、`tenant:session:manage`、`tenant:navigation:manage`、`tenant:permission:read`、`tenant:invite`、`brand_party:account:own:manage`）— 返回 `403 PERMISSION_PROMOTION_DENIED`
- `code` 不接受客户端传入，由后端按 `role-{角色名称缩写}` 自动生成；中文取拼音首字母，英文取各单词首字母，数字原样保留，例如“高级算量员”生成 `role-gjsly`
- 生成结果最长 64 字符，并避开本租户 active 自定义角色及 active 系统模板的 Code；重名时依次追加 `-2`、`-3` 等后缀
- 角色名称后续可以修改，但已生成的 `code` 保持不变；不同租户可复用相同的自定义 Code

#### `PATCH /api/v1/identity/tenants/{tenant_id}/roles/{role_id}`

**鉴权**:`require_permission('tenant:role:manage')`
**请求**:可选字段 `name` / `description` / `permissions[]`
**校验**:
- `platform-admin` / `tenant-admin`，或修改任意系统角色的名称、描述 → `403 SYSTEM_ROLE_IMMUTABLE`
- `project-ops` 可以提交本租户权限覆盖。权限仍走防提权校验，不能包含 `platform:*`、`tenant:role:manage`、`tenant:member:manage`、`tenant:profile:manage`、`tenant:organization:manage`、`tenant:user:manage`、`tenant:session:manage`、`tenant:navigation:manage`、`tenant:permission:read`、`tenant:invite`、`brand_party:account:own:manage`；业务权限可以增减，允许清空
- `brand-party` 的本租户权限固定为 `overview:read`、`material:read`、`material:own:write`、`material:brand:manage`、`material:product:manage`。缺少或额外增加权限 → `403 SYSTEM_ROLE_PERMISSION_LOCKED`
- `brand_party:account:own:manage` 不写入任何角色。每家供应商只有创建时的第一个登录账号是管理员；该账号登录时才获得这个权限，用来添加和管理本供应商员工。员工账号即使属于同一角色也没有该权限
- `design-supplier` 的名称和描述不能改。权限按 `project-ops` 的规则写入本租户覆盖。初始模板与 `brand-party` 相同，可以增减业务权限，不返回 `SYSTEM_ROLE_PERMISSION_LOCKED`
- 覆盖写入 `tenant_system_role_overrides`，不修改全局 `role_permissions`。该租户未保存覆盖时，成员仍使用全局模板
- 若 role.tenant_id != URL tenant_id 且不是系统模板 → 404
- 权限覆盖变化后，只 bump 本租户绑定该 role 的 membership 的 `permission_version`

#### `DELETE /api/v1/identity/tenants/{tenant_id}/roles/{role_id}`

**鉴权**:`require_permission('tenant:role:manage')`
**行为**:软删 role(deleted_at);自动解绑 `tenant_membership_roles` 该 role 的所有绑定;bump 受影响 membership permission_version
**校验**:`is_system=true` → `403 SYSTEM_ROLE_IMMUTABLE`。系统角色只允许按上面的 PATCH 规则改本租户权限覆盖，不能删除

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

#### `POST /api/v1/identity/tenants/{tenant_id}/users`

**鉴权**:`require_permission('tenant:invite')`;URL `tenant_id` 必须等于 token `tenant_id`
**请求**:`{ "email": "...", "phone": null, "display_name": "...", "password": "...", "role_ids": [...] }`;`email` 与 `phone` 至少填写一项，`display_name` 与 `role_ids` 可选。
**行为**:在同一事务内创建统一身份、当前租户 membership 并绑定初始 role;未传 role 时保持零权限。邮箱或手机号已存在返回 `409 IDENTITY_USER_EXISTS`,跨租户路径返回 `404 NOT_FOUND`。租户邀请已有账号可用邮箱或手机号，平台 bootstrap 已有统一身份到租户 membership 仍走 `POST /tenants/{tenant_id}/memberships`。

#### `POST /api/v1/identity/tenants/{tenant_id}/memberships/{member_id}/reset-password`

**鉴权**：租户 subject 持有 `tenant:member:manage`，URL `tenant_id` 与 token 一致。
**请求**：`{ "new_password": "..." }`，长度 8–255；生产环境经 TLS 传输，不进入审计载荷。
**行为**：仅允许重置当前租户独有、没有平台角色的成员身份。更新密码哈希后撤销该账号所有会话与刷新令牌；审计记录操作人与目标用户 ID，不记录新密码。共享租户或平台角色账号返回 `403 GLOBAL_IDENTITY_PASSWORD_RESET_DENIED`，非当前租户成员返回 `404`。

#### `PUT /api/v1/identity/tenants/{tenant_id}/memberships/{member_id}`

**鉴权**：租户 subject 持有 `tenant:member:manage`，URL `tenant_id` 与 token 一致。
**请求**：完整提交 `email`、`phone`、`display_name`、`role_ids`；邮箱和手机号至少保留一项，`display_name` 可为空。
**行为**：在同一事务中更新统一身份资料及当前租户角色。共享租户或具有平台角色的账号可编辑当前租户角色，但资料有变化时返回 `403 GLOBAL_IDENTITY_PROFILE_EDIT_DENIED`；统一身份资料须由平台管理员处理。账号冲突返回 `409 IDENTITY_USER_EXISTS`，非当前租户成员返回 `404`。

#### `DELETE /api/v1/identity/tenants/{tenant_id}/memberships/{member_id}`

**鉴权**：租户 subject 持有 `tenant:member:manage`，URL `tenant_id` 与 token 一致。
**行为**：把成员移出当前租户。软删除 membership，解除角色绑定，撤销该成员在本租户的会话和刷新令牌。统一身份保留，之后可以重新邀请，并复用原来的 membership 行。不能删除当前登录账号，返回 `409 CANNOT_DELETE_SELF`。移出后不再有企业管理员时返回 `409 LAST_TENANT_ADMIN_REQUIRED`。非当前租户成员返回 `404`。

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
3. 后端校验:用户在目标租户下存在 active membership、具备 `quantity:ingest` 权限、目标租户已启用 `supply` 模块
4. 后端写入 `user_sessions` + `refresh_tokens`,返回 JWT access_token + opaque refresh_token,session 含 `device_label='SketchUp <机器名>'`
5. 插件用系统级安全存储持久化 refresh_token:
   - Windows:Credential Manager
   - macOS:Keychain
   - Linux:libsecret(若有 DE 环境)
6. 后续 SU 推送 `POST /api/v1/su/quantities` 用 `Authorization: Bearer <access_token>`;过期时调 `POST /api/v1/auth/refresh`
7. 用户或管理员可在供应链后台"我的会话"/"用户会话"按 `client_id='su-plugin'` 独立吊销

### 2.10 SU 推送鉴权 5 项断言

`POST /api/v1/su/quantities` 必须同时满足:
1. JWT 有效(`require_subject` 通过)
2. `client_id='su-plugin'`(`require_client_id('su-plugin')` 通过)
3. membership active(从 token 解析后查 DB 验证)
4. 当前租户具备 `supply` 模块授权(查 `tenant_module_access`)
5. 当前 subject 具备 `quantity:ingest` 权限(从 token claim 验证)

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

v3.0 的 IAM 治理基线为 2 个 role；后续运营与设计资产规格增加受控系统角色 `ops-admin`，其他业务岗位 role 仍由租户自建。

Phase 0 migration 必须 seed:

**默认 app_clients(5 条;v3.0 新增 2 个微信 client 占位)**:

| client_id | client_type | display_name | enabled | 备注 |
|---|---|---|---|---|
| `platform-admin-web` | `web` | 平台管理后台 | true | 实际使用 |
| `supply-web` | `web` | 供应链后台 | true | 实际使用 |
| `su-plugin` | `plugin` | SketchUp 算量插件 | true | 实际使用 |
| `wechat-mini-app` | `wechat` | 微信小程序(占位) | **false** | v3.0 占位,Phase 0 不签发 token;`enabled=false` 让 `_validate_app_client_exists` 自然拒绝 |
| `wechat-h5` | `browser` | 微信公众号 H5(占位) | **false** | 同上 |

**默认 permissions**（菜单功能权限与动作权限并存）:

| 范围 | code | scope |
|---|---|---|
| 平台 | `platform:tenant:manage` | platform |
| 平台 | `platform:module:manage` | platform |
| 平台 | `platform:user:manage` | platform |
| 平台 | `platform:membership:manage` | platform |
| 租户(管理) | `tenant:member:manage` | tenant |
| 租户(系统设置) | `tenant:profile:manage` | tenant |
| 租户(系统设置) | `tenant:organization:manage` | tenant |
| 租户(系统设置) | `tenant:user:manage` | tenant |
| 租户(系统设置) | `tenant:session:manage` | tenant |
| 租户(系统设置) | `tenant:navigation:manage` | tenant |
| 租户(系统设置) | `tenant:permission:read` | tenant |
| 租户(管理) | `tenant:role:manage` | tenant |
| 租户(管理) | `tenant:invite` | tenant |
| 租户(概览) | `overview:read` | tenant |
| 租户(概览) | `analytics:dashboard:read` | tenant |
| 租户(业务) | `admin:read` | tenant |
| 租户(业务) | `render:job:read` | tenant |
| 租户(业务) | `admin:user:read` | tenant |
| 租户(业务) | `admin:leads:write` | tenant |
| 租户(业务) | `style:manage` | tenant |
| 租户(业务) | `ops:plan_layout:write` | tenant |
| 租户(业务) | `design_asset:read` | tenant |
| 租户(业务) | `design_asset:write` | tenant |
| 租户(业务) | `design_asset:review` | tenant |
| 租户(业务) | `design_asset:publish` | tenant |
| 租户(客服) | `support:reply` | tenant |
| 租户(项目) | `project:read` | tenant |
| 租户(项目) | `project:write` | tenant |
| 租户(算量) | `quantity:read` | tenant |
| 租户(算量) | `quantity:sync:read` | tenant |
| 租户(算量) | `quantity:write` | tenant |
| 租户(算量) | `quantity:price:read` | tenant |
| 租户(算量) | `quantity:export` | tenant |
| 租户(算量) | `quantity:ingest` | tenant |
| 租户(物料) | `material:read` | tenant |
| 租户(物料) | `material:write` | tenant |
| 租户(物料) | `material:own:write` | tenant |
| 租户(物料) | `material:category:manage` | tenant |
| 租户(物料) | `material:tag:manage` | tenant |
| 租户(物料) | `material:brand:manage` | tenant |
| 租户(物料) | `material:product:manage` | tenant |
| 租户(物料) | `material:price:write` | tenant |
| 租户(供应商) | `brand_party:manage` | tenant |
| 租户(供应商) | `brand_party:account:own:manage` | tenant |
| 租户(系统设置) | `admin:config:write` | tenant |

**默认 roles（当前 3 个，均 `is_system=true`、`tenant_id=null`）**:

| code | scope | 权限点 |
|---|---|---|
| `platform-admin` | platform | `platform:tenant:manage` + `platform:module:manage` + `platform:user:manage` + `platform:membership:manage` |
| `tenant-admin` | tenant | `tenant:member:manage` + `tenant:profile:manage` + `tenant:organization:manage` + `tenant:user:manage` + `tenant:session:manage` + `tenant:navigation:manage` + `tenant:permission:read` + `tenant:role:manage` + `tenant:invite` + `overview:read` |
| `ops-admin` | tenant | 当前全部租户业务 permission，不含租户管理类 permission |

> 注:除跨域运营所需的受控 `ops-admin` 外，算量员、材料管理员、看板查看者等业务岗位 role 不 seed；由 tenant-admin 在租户内通过 `/api/v1/identity/tenants/{tid}/roles` POST 创建。

**默认 tenant**:1 个 `system_default` tenant(沿用现有 `DEFAULT_TENANT_ID` 取值)
**默认 tenant_module_access**:`system_default` 默认启用 `supply` / `render` / `ops`
**默认 admin user**:在 `identity_users` 中新建首位后台用户,并在 `system_default` tenant 内绑定 `tenant-admin` + `ops-admin`,同时通过 `platform_user_roles` 绑定 `platform-admin`;不从旧 `admin_users` 迁移

**🔒 防提权权限黑名单**(在 service 层 + DB 触发器二重保证):
租户自定义 role **不可包含**以下 permission:
- 所有 `platform:*`
- `tenant:role:manage`、`tenant:member:manage`、`tenant:invite`(防止 tenant-admin 越级把"管理权"传给业务用户)

允许的业务 permission 包括 `project:*`、`material:*`、`quantity:*`、`analytics:*`、`admin:*` 及未来批准的租户业务前缀；平台权限和租户管理权限仍受防提权黑名单约束。

`260811_permission_categories` migration 将已有 `admin:read` 角色补授 `analytics:dashboard:read`，将已有 `quantity:read/write` 角色分别补授 `project:read/write`，并 bump membership `permission_version`，保证权限拆分后原有用户访问能力不中断。

### 2.13 IAM 干净切换策略

Phase 0 实施时采用干净切换，不做旧 `admin_users` / `admin_sessions` 的迁移、双写或兼容桥接。后台与供应链入口统一使用 `identity_users` / `user_sessions` / `refresh_tokens` / JWT / permission dependency。

**实施约束**:
- 新登录只写入 `identity_users`、`user_sessions`、`refresh_tokens`
- 旧 `admin_sessions` 不再作为任何 API 鉴权来源
- 若代码中存在 `AdminPrincipal` / `get_current_admin` 等旧抽象,在 P0-02 统一替换为 `CurrentSubject` 或 thin wrapper,wrapper 内部也只能读取新 JWT subject
- 若数据库中已存在旧 admin 表,本期只允许删除或停止引用,不做数据迁移和双写
- admin/leads/render_jobs 如仍需要后台鉴权,必须改为统一 dependency,不保留旧 session 兼容路径

### 2.14 Phase 0 退出 checklist

#### p0-01 退出(v3.0 调整)
- [ ] 13 张 identity 表(`identity_users` / `tenants` / `tenant_memberships` / `tenant_membership_roles` / `tenant_module_access` / `app_clients` / `roles` / `permissions` / `role_permissions` / `platform_user_roles` / `user_sessions` / `refresh_tokens` / `identity_audit_events`) migration 通过(开发环境 + CI)
- [ ] `roles` 表含 `tenant_id` nullable + `is_system` 字段;partial unique index 在 PG 生效
- [ ] `TenantScopedBase` / `PlatformBase` / `_AuditedBase` 基类落地,有单元测试验证字段约束
- [ ] **Seed 数据**:**5 app_clients**(3 个启用 + 2 个 wechat disabled 占位)+ **23 permissions**(4 platform + 3 tenant 管理类 + 16 tenant 业务类)+ **3 system roles**(platform-admin + tenant-admin + ops-admin)+ role-permissions 映射 + 默认 tenant + 模块授权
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
- [ ] **租户自定义 role CRUD 接口**:tenant-admin 可创建/修改/删除自建 role;系统角色拒绝删除。`platform-admin` / `tenant-admin` 拒绝修改。`project-ops` / `brand-party` / `design-supplier` 只允许按 §2.7 改本租户权限覆盖;**防提权黑名单**校验通过(创建 role 含 `platform:*` / `tenant:role:manage` 等返 `403 PERMISSION_PROMOTION_DENIED`)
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
- [ ] `views/tenant-admin/UserManagement.vue` 落地:tenant-admin 可查看本租户用户、当前 role,新增用户并整体覆盖式绑定 role
- [ ] 最少 1 个 tenant-admin 约束在 UI 与 API 错误处理中可见(`409 LAST_TENANT_ADMIN_REQUIRED`)
- [ ] 零权限新成员场景通过手工 E2E:空菜单 + "请联系本企业管理员授予权限"提示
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
    category_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("materials_categories.id"))  # p1-ext-01 导入产品可为空,列表批量维护
    brand_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("materials_brands.id"))
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_delivery_standard: Mapped[bool | None] = mapped_column(Boolean)  # p1-ext-01 导入结构化
    is_centralized: Mapped[bool | None] = mapped_column(Boolean)  # p1-ext-01 导入结构化
    remark: Mapped[str | None] = mapped_column(Text)  # p1-ext-01 导入结构化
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
- `POST /api/v1/supply/materials/products/batch-category`(p1-ext-01:批量设置产品类目;`category_id` 必须为二级类目,行级隔离返回逐行结果)
- `PATCH /api/v1/supply/materials/products/{product_id}`
- `DELETE /api/v1/supply/materials/products/{product_id}`(软删;同步软删该产品下所有未删除 SKU,保留历史价格/算量引用)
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
3. 若没有命中价格，`current_price=null`；算量导出是否允许缺价由智能算量 v2 契约决定。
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
- **p1-ext-01** ✅ 已实现:批量导入产品(Excel 模板上传),错误行返回详细位置(Excel 行号);成功率统计。管理端入口为产品管理「导入产品」;API:`POST .../products/import/preview`(上传解析预览)、`POST .../products/import`(确认导入,行级隔离);支持 .xls/.xlsx 与交标物料清单的类目分组行格式;导入后产品 `category_id` 为空,需在产品管理列表中通过「批量设置类目」(`POST .../products/batch-category`)维护一级/二级类目。
- **产品单主图（2026-10-19）**：已补齐产品管理详情页上传/替换、产品列表缩略图及 SU 项目产品展示链路。`POST /api/v1/supply/materials/products/{product_id}/image` 接收 multipart `file`，沿用 `material:write`；仅接受 PNG/JPEG/WebP、最大 10 MiB，服务端解码校验并统一重编码 PNG。产品只存可空的 `primary_image_key`，使用通用业务对象存储的 `tenants/{tenant_id}/materials/products/{product_id}/images/` 前缀。替换仅更新引用，不删除旧对象，未上传的历史产品仍显示占位。
- 产品列表/详情返回可选 `image_url`；项目产品列表返回可选 `primary_image_url`、`spec`、`unit`，保持 `project:read` 权限。规格/单位来自当前租户未删除且启用的 SKU，去重后用 ` / ` 汇总，不擅自选取首个 SKU；项目产品搜索同时覆盖规格、单位和标签。SU 材料搜索的 `primary_image_url` 使用同一产品主图。
- **p1-ext-02 后续范围**：多图、排序、品牌 Logo、SKU 独立媒体和预签名直传仍待实施。当前单主图使用有体积上限的 API 上传以集中校验图片，不引入未落地的 `materials_media_assets` / `platform_file_objects` 通用媒体表。

### 3.7 P1 监控指标

| 指标 | 类型 | 标签 | 用途 |
|---|---|---|---|
| `material_search_total` | counter | `tenant_id` | 搜索调用量 |
| `material_search_p95_ms` | histogram | - | 搜索性能 |
| `material_crud_total` | counter | `entity`(category/brand/product/sku/price_list), `op`(create/update/delete) | CRUD 操作频率 |

---

## 4. 智能算量 v2

原 Phase 2 Quote 域已干净切换删除，不保留 `quotes_*` 表、`/api/v1/su/quotes`、`/api/v1/supply/quotes*`、`quote:*` 权限或前端兼容入口。当前算量契约统一以 [智能算量 v2 设计](2026-06-21-intelligent-quantity-v2-design.md)、`apps/api/app/domains/quantity/` 和生成的 OpenAPI 为准。

当前有效边界：

- SU 接口：`POST /api/v1/su/quantities`，`protocol_version=2`；
- 鉴权：JWT、`client_id=su-plugin`、租户启用 `supply`、`quantity:ingest`；
- 数据：`quantities_*` 表承载算量单、模型版本、组件、面、部品、运营版本、材料快照、导出和同步失败；
- 管理端：`/supply/quantities`，使用 `quantity:read/write/export/price:read` 权限；
- 导出：`apps/api/app/workers/quantity_export_tasks.py` 生成含价或不含价 Excel/PDF；
- 租户隔离、幂等、版本继承、价格脱敏和导出验收以智能算量 v2 规格与测试为准。
- 算量明细读取和更新响应可选返回组件的 `project_product_id`、`project_product_code`、`catalog_code`、`product_name`；按所选模型解析同租户、同项目有效关联。列表和版本的匹配统计按有效项目产品或运营 SKU 任一存在计算，产品关联不自动生成 SKU/价格快照。现有数据直接可读，无需迁移或重新推送。

## 5. Phase 3 Analytics

Phase 3 尚未进入实施，当前不冻结 analytics 表、Outbox 事件、指标 API、看板组件或配置项。未来启动时必须基于现行 Material 与 Quantity 领域重新编写规格和plans，不得复用已删除 Quote 域的事件、指标或示例代码。

## 6. 对象存储

当前智能算量导出复用 `app/core/storage.py`，对象 key 为 `tenants/{tenant_id}/exports/quantities/{export_id}.{xlsx|pdf}`。产品单主图复用该业务存储，按租户及产品隔离对象 key，响应生成临时签名图片地址；不使用设计模型专用存储桶。多媒体文件对象表仍属后续 P1-ext，不从本次单主图实现推定已经落地。

## 7. Settings 配置

Identity、Material 与 Quantity 的运行配置以 `apps/api/app/core/config.py`、管理端运行时配置和 `.env.example` 为准。本 reference 不重复维护默认值，避免与代码漂移；新增配置必须同步 schema、部署样例、管理端入口和测试。

## 8. 待 plan 阶段决定的细节

以下项目本 L3 reference 未硬性规定,留给 plan 决策:

- JWT 库具体选型(PyJWT vs python-jose)
- HS256 vs RS256(密钥管理复杂度 vs 安全性)
- argon2 vs bcrypt password 哈希
- `materials_media_assets` 是否在 P1 主线引入(默认 P1-ext)
- 是否引入 MFA 支持(默认不强制)
- 平台级 permission_version 字段位置(建议 `identity_users.platform_permission_version`)
- pg_trgm 是 P1-01 直接启用还是按性能压测结果触发(默认按需启用)
- ~~`tenant_membership_roles` 关联表 schema 详情~~(v3.0 已在 §2.1.8a 完整列出)
- `password_reset` / 邮件验证 / MFA 等扩展接口(本期不要求,后续 spec)
- **C 端用户身份模型**:**方案已定**(独立 `consumer_users` + 每租户独立 appid + 单 openid 绑一 tenant,见 spec §10.6);Phase 0 仅做占位(`SubjectScope.CONSUMER` enum + 2 个 disabled 微信 client_id);完整表与 API 落地由 C 端入口 spec 实施
- **租户邀请流程具体实现**(v3.0 新增):邮件邀请 vs 邀请码链接 vs 平台 admin 直建,Phase 0 plan 选一种(本期可 stub 为"平台 admin 直建 + 首次登录改密码")
- **平台预设 role 的升级机制**:若未来需要给 `tenant-admin` 加新 permission,如何在不破坏现有租户授权语义的前提下完成 migration
- **租户级"默认新成员 role"配置**:是否支持 tenant-admin 配置"新加入成员自动绑定某 role"(本期默认 0 role,见 spec §4.3)

---

**文档结束**
