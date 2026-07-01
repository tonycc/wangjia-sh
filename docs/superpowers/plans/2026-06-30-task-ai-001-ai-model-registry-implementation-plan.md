# AI-001 AI 模型配置中心实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将运营端固定的 AI 供应商表单替换为可保存多套配置、测试连接并选择单一默认模型的 AI 模型配置中心。

**Architecture:** 新增租户级 `ai_model_configs` 表和独立 `ai_models` domain，由服务层负责密钥加密、验证状态和默认模型事务。渲染主链路不再读取 `AdminConfig.ai_providers`，而是按任务租户读取默认模型，并通过协议工厂构建 Alibaba Multimodal 或 OpenAI Images 适配器。

**Tech Stack:** FastAPI、SQLAlchemy 2、Alembic、Pydantic、httpx、pytest、Vue 3、TypeScript、Element Plus、Vitest、OpenAPI TypeScript

**状态:** 进行中

**设计规格:** [AI 模型配置中心设计](../specs/2026-06-30-ai-model-registry-design.md)

---

## 文件结构与职责

### 后端新增文件

- `apps/api/app/domains/ai_models/models.py`：模型配置持久化结构与数据库约束。
- `apps/api/app/domains/ai_models/schemas.py`：预设、CRUD、测试结果和详情响应契约。
- `apps/api/app/domains/ai_models/presets.py`：通义万相、百炼 Token Plan、OpenAI、自定义预设注册表。
- `apps/api/app/domains/ai_models/errors.py`：领域异常。
- `apps/api/app/domains/ai_models/service.py`：租户隔离 CRUD、密钥处理、验证状态、默认模型事务。
- `apps/api/app/domains/ai_models/router.py`：管理端 REST API。
- `apps/api/app/core/outbound_url.py`：公网 HTTPS URL 与 DNS/IP 安全校验。
- `apps/api/app/integrations/ai_render/ali_multimodal.py`：统一通义万相和百炼 Token Plan 的图片生成协议。
- `apps/api/app/integrations/ai_render/factory.py`：按模型协议构建 renderer。
- `apps/api/app/db/migrations/versions/260630_create_ai_model_configs.py`：新表、检查约束和部分唯一索引。

### 前端新增文件

- `apps/admin-web/src/views/config/AiModelConfig.vue`：模型列表、空状态和页面级动作。
- `apps/admin-web/src/views/config/AiModelDialog.vue`：新增/编辑模型弹窗。
- `apps/admin-web/src/views/config/ai-model-form.ts`：预设填充、协议参数默认值和表单转换。
- `apps/admin-web/src/views/config/AiModelConfig.test.ts`：页面状态与动作测试。
- `apps/admin-web/src/views/config/ai-model-form.test.ts`：纯函数表单测试。

### 主要修改文件

- `apps/api/app/db/models.py`：导入新 domain model，供 Alembic 和测试发现。
- `apps/api/app/main.py`：注册模型管理 router。
- `apps/api/app/workers/tasks.py`：按任务租户默认模型构建 renderer。
- `apps/api/app/domains/floorplans/router.py`：彩平图按当前租户默认模型构建 renderer。
- `apps/api/app/domains/admin/router.py`、`schemas.py`：移除旧 AI 供应商配置 API。
- `apps/admin-web/src/views/config/index.vue`：用 `AiModelConfig` 替换旧表单。
- `apps/admin-web/src/api/client.ts`：新增模型管理 API 封装并移除旧封装。
- `apps/admin-web/scripts/validate-ui-contract.mjs`：更新 UI 契约。
- `packages/api-client/openapi.json`、`src/generated/schema.d.ts`：仅通过生成命令更新。

---

### Task 1: 新增模型配置表与迁移

**状态:** 已完成

**Files:**
- Create: `apps/api/app/domains/ai_models/__init__.py`
- Create: `apps/api/app/domains/ai_models/models.py`
- Create: `apps/api/app/db/migrations/versions/260630_create_ai_model_configs.py`
- Modify: `apps/api/app/db/models.py`
- Test: `apps/api/tests/domains/ai_models/test_models.py`

- [x] **Step 1: 编写 model 失败测试**

```python
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import RenderJob
from app.domains.ai_models.models import AiModelConfig


def make_model(*, id: str, tenant_id: str, name: str, is_default: bool) -> AiModelConfig:
    return AiModelConfig(
        id=id,
        tenant_id=tenant_id,
        name=name,
        provider_preset="openai",
        protocol="openai_images",
        endpoint_mode="base_url",
        endpoint="https://api.openai.com/v1",
        model_id="gpt-image-2",
        api_key_ciphertext="encrypted",
        parameters_json={"image_size": "1024x1024"},
        is_default=is_default,
    )


def test_tenant_can_have_only_one_default_model() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([
            make_model(id="m1", tenant_id="t1", name="primary", is_default=True),
            make_model(id="m2", tenant_id="t1", name="backup", is_default=True),
        ])
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        else:
            raise AssertionError("expected unique default constraint")


def test_different_tenants_can_each_have_default_model() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([
            make_model(id="m1", tenant_id="t1", name="primary", is_default=True),
            make_model(id="m2", tenant_id="t2", name="primary", is_default=True),
        ])
        db.commit()
        assert len(db.scalars(select(AiModelConfig)).all()) == 2


def test_render_job_records_tenant_id() -> None:
    assert RenderJob.__table__.columns["tenant_id"].nullable is False
```

- [x] **Step 2: 运行测试确认红灯**

Run: `cd apps/api && uv run pytest tests/domains/ai_models/test_models.py -v`

Expected: FAIL，提示 `app.domains.ai_models.models` 不存在。

- [x] **Step 3: 实现最小 model 与约束**

```python
# apps/api/app/domains/ai_models/models.py
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase


class AiModelConfig(TenantScopedBase):
    __tablename__ = "ai_model_configs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_ai_model_configs_tenant_name"),
        Index(
            "uq_ai_model_configs_tenant_default",
            "tenant_id",
            unique=True,
            sqlite_where=text("is_default = 1"),
            postgresql_where=text("is_default = true"),
        ),
        Index("ix_ai_model_configs_tenant_updated", "tenant_id", "updated_at"),
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_preset: Mapped[str] = mapped_column(String(32), nullable=False)
    protocol: Mapped[str] = mapped_column(String(32), nullable=False)
    endpoint_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    api_key_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    parameters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(16), default="unverified", nullable=False
    )
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_message: Mapped[str | None] = mapped_column(Text)
```

在 `apps/api/app/db/models.py` 底部添加：

```python
from app.domains.ai_models.models import AiModelConfig  # noqa: E402, F401
```

迁移 `260630_create_ai_model_configs.py` 使用 `down_revision = "260626_kujiale_cache"`，创建与 model 一致的字段、租户名称唯一约束、租户更新时间索引和 PostgreSQL 部分唯一索引：

```python
op.create_index(
    "uq_ai_model_configs_tenant_default",
    "ai_model_configs",
    ["tenant_id"],
    unique=True,
    postgresql_where=sa.text("is_default = true"),
)
```

迁移头固定为 `revision = "260630_ai_models"`。同一 migration 为 `render_jobs` 增加非空 `tenant_id`：先用 `server_default="system_default"`（即 `DEFAULT_TENANT_ID`）回填历史任务，创建 `ix_render_jobs_tenant_id`，再移除 server default。`RenderJob` model 同步增加 `tenant_id: Mapped[str]`，新任务必须由 route/service 显式传入 subject 租户。

- [x] **Step 4: 验证 model 和 migration**

Run: `cd apps/api && uv run pytest tests/domains/ai_models/test_models.py -v`

Expected: PASS，2 tests passed。

Run: `cd apps/api && uv run alembic upgrade head`

Expected: 成功升级到 `260630_ai_models`，数据库出现 `ai_model_configs` 表及 `render_jobs.tenant_id`。

验证结果（2026-06-30）：

- RED：`/Users/max/projects/wangjia-sh/apps/api/.venv/bin/python -m pytest tests/domains/ai_models/test_models.py -v` 按预期因 `ModuleNotFoundError: app.domains.ai_models` 失败。
- GREEN：同一定向 pytest 通过，`3 passed`。
- Migration：`uv run alembic current` 输出 `260630_ai_models (head)`；`uv run alembic upgrade head` 退出码为 0。
- Ruff：改动 Python 文件定向检查通过，输出 `All checks passed!`。
- 迁移链与工作区：`alembic heads` 输出唯一 head `260630_ai_models`，`git diff --check` 通过。

质量修复验证（2026-06-30）：

- 新任务创建链路由 route 通过现有 `get_default_tenant_context` 显式传入 `tenant_id`，`RenderJobService.create_render_job` 不提供默认值；定向回归覆盖 model、route、创建服务、storage、leads、质量检查、场景重试和 worker pipeline，共 `63 passed`。
- 后端全量测试通过，结果为 `563 passed, 2 warnings`；两条 warning 为既有 HTTP 状态码弃用提示和测试 JWT 密钥长度提示。
- 改动 Python 文件定向 Ruff 检查通过，输出 `All checks passed!`；`git diff --check` 通过。
- PostgreSQL migration 完成 downgrade 到 `260626_kujiale_cache` 后重新 upgrade head；当前 revision 为 `260630_ai_models`。既有 53 条渲染任务均回填为 `system_default`，`default` 和空租户记录均为 0。

- [x] **Step 5: 提交 Task 1**

```sh
git add apps/api/app/domains/ai_models apps/api/app/db/models.py apps/api/app/db/migrations/versions/260630_create_ai_model_configs.py apps/api/tests/domains/ai_models/test_models.py
git commit -m "Add AI model configuration storage"
```

---

### Task 2: 实现公网 HTTPS 请求地址校验

**状态:** 已完成

**Files:**
- Create: `apps/api/app/core/outbound_url.py`
- Test: `apps/api/tests/core/test_outbound_url.py`

- [x] **Step 1: 编写 URL 安全失败测试**

```python
import socket

import pytest

from app.core.outbound_url import UnsafeOutboundUrlError, validate_public_https_url


@pytest.mark.parametrize("url", [
    "http://api.example.com/v1",
    "https://localhost/v1",
    "https://127.0.0.1/v1",
    "https://user:pass@api.example.com/v1",
])
def test_rejects_unsafe_urls(url: str) -> None:
    with pytest.raises(UnsafeOutboundUrlError):
        validate_public_https_url(url)


def test_rejects_hostname_resolving_to_private_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443))
    ])
    with pytest.raises(UnsafeOutboundUrlError):
        validate_public_https_url("https://model.example.com/v1")


def test_accepts_public_https(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
    ])
    assert validate_public_https_url("https://api.example.com/v1") == "https://api.example.com/v1"
```

- [x] **Step 2: 运行测试确认红灯**

Run: `cd apps/api && uv run pytest tests/core/test_outbound_url.py -v`

Expected: FAIL，提示 `app.core.outbound_url` 不存在。

- [x] **Step 3: 实现 URL 校验器**

```python
# apps/api/app/core/outbound_url.py
import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit


class UnsafeOutboundUrlError(ValueError):
    pass


def validate_public_https_url(url: str) -> str:
    try:
        parsed = urlsplit(url.strip())
        hostname = parsed.hostname
        parsed_port = parsed.port
    except ValueError as error:
        raise UnsafeOutboundUrlError("请求地址格式无效") from error
    port = 443 if parsed_port is None else parsed_port
    if not 1 <= port <= 65535:
        raise UnsafeOutboundUrlError("请求地址端口必须在 1 到 65535 之间")
    if parsed.scheme != "https" or not hostname:
        raise UnsafeOutboundUrlError("请求地址必须是公网 HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeOutboundUrlError("请求地址不能包含用户名或密码")
    if hostname.lower() == "localhost":
        raise UnsafeOutboundUrlError("请求地址不能使用 localhost")
    try:
        addresses = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as error:
        raise UnsafeOutboundUrlError("请求地址域名无法解析") from error
    if not addresses:
        raise UnsafeOutboundUrlError("请求地址域名未解析到任何 IP 地址")
    for entry in addresses:
        try:
            address = ipaddress.ip_address(entry[4][0])
        except ValueError as error:
            raise UnsafeOutboundUrlError("请求地址解析结果不是有效 IP 地址") from error
        if not address.is_global:
            raise UnsafeOutboundUrlError("请求地址不能解析到内网或保留地址")
    return urlunsplit(parsed._replace(path=parsed.path.rstrip("/")))
```

#### 质量修复要求

- [x] 将非法 IPv6、非法端口、DNS Unicode 解析失败和不可解析 IP 统一收敛为中文 `UnsafeOutboundUrlError`，不得吞掉无关编程异常。
- [x] DNS 返回空地址列表时 fail-closed；任一地址非公网或不可解析时拒绝。
- [x] 仅移除 URL path 的尾斜杠，完整保留 query 和 fragment 语义，并补充公网 IPv6 接受测试。
- [x] 显式端口必须在 `1..65535` 范围内；端口为 `0` 时拒绝，只有未提供端口时才回退到 `443`。

- [x] **Step 4: 运行安全测试与 ruff**

Run: `cd apps/api && uv run pytest tests/core/test_outbound_url.py -v && uv run ruff check app/core/outbound_url.py tests/core/test_outbound_url.py`

Expected: PASS，全部 URL 分类测试通过，ruff 无错误。

质量修复验证（2026-07-01）：定向测试 21 个通过，core 回归 66 个通过，后端全量回归 584 个通过；ruff 与 `git diff --check` 通过。全量回归保留 2 条与本次修改无关的既有警告。

- [x] **Step 5: 提交 Task 2**

```sh
git add apps/api/app/core/outbound_url.py apps/api/tests/core/test_outbound_url.py docs/superpowers/plans/2026-06-30-task-ai-001-ai-model-registry-implementation-plan.md
git commit -m "Reject invalid outbound URL ports"
```

---

### Task 3: 定义预设、Schema 与领域错误

**状态:** 已完成

**Files:**
- Create: `apps/api/app/domains/ai_models/presets.py`
- Create: `apps/api/app/domains/ai_models/schemas.py`
- Create: `apps/api/app/domains/ai_models/errors.py`
- Test: `apps/api/tests/domains/ai_models/test_presets.py`

- [x] **Step 1: 编写预设失败测试**

```python
from app.domains.ai_models.presets import get_model_presets


def test_presets_expose_confirmed_names_and_protocols() -> None:
    presets = {item.code: item for item in get_model_presets()}
    assert presets["wanxiang"].name == "通义万相"
    assert presets["bailian_token_plan"].name == "百炼 Token Plan"
    assert presets["bailian_token_plan"].protocol == "ali_multimodal"
    assert presets["openai"].protocol == "openai_images"
    assert presets["custom"].endpoint is None
```

- [x] **Step 2: 运行测试确认红灯**

Run: `cd apps/api && uv run pytest tests/domains/ai_models/test_presets.py -v`

Expected: FAIL，提示预设模块不存在。

实际结果：测试收集阶段因 `app.domains.ai_models.errors` 不存在而失败（符合预期红灯）。

- [x] **Step 3: 实现预设与 Pydantic 契约**

```python
# presets.py
from app.domains.ai_models.schemas import AiModelPreset

_PRESETS = (
    AiModelPreset(code="wanxiang", name="通义万相", protocol="ali_multimodal", endpoint="https://dashscope.aliyuncs.com", endpoint_mode="base_url", default_model_id="wan2.7-image-pro", parameters={"image_size": "2K", "timeout_seconds": 300}),
    AiModelPreset(code="bailian_token_plan", name="百炼 Token Plan", protocol="ali_multimodal", endpoint=None, endpoint_mode="base_url", default_model_id="qwen-image-2.0-pro", parameters={"image_size": "1024*1024", "timeout_seconds": 300}),
    AiModelPreset(code="openai", name="OpenAI", protocol="openai_images", endpoint="https://api.openai.com/v1", endpoint_mode="base_url", default_model_id="gpt-image-2", parameters={"image_size": "1024x1024", "quality": "low", "output_format": "jpeg", "timeout_seconds": 120}),
    AiModelPreset(code="custom", name="自定义配置", protocol=None, endpoint=None, endpoint_mode="base_url", default_model_id=None, parameters={}),
)


def get_model_presets() -> tuple[AiModelPreset, ...]:
    return _PRESETS
```

`schemas.py` 必须定义以下精确类型：

```python
from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field

AiProtocol = Literal["ali_multimodal", "openai_images"]
EndpointMode = Literal["base_url", "full_url"]
VerificationStatus = Literal["unverified", "passed", "failed"]

class AiModelPreset(BaseModel):
    code: str
    name: str
    protocol: AiProtocol | None
    endpoint: str | None
    endpoint_mode: EndpointMode
    default_model_id: str | None
    parameters: dict[str, Any]

class AiModelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    provider_preset: Literal["wanxiang", "bailian_token_plan", "openai", "custom"]
    protocol: AiProtocol
    endpoint_mode: EndpointMode
    endpoint: str = Field(min_length=1)
    model_id: str = Field(min_length=1, max_length=128)
    api_key: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)

class AiModelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    provider_preset: str | None = None
    protocol: AiProtocol | None = None
    endpoint_mode: EndpointMode | None = None
    endpoint: str | None = None
    model_id: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    parameters: dict[str, Any] | None = None

class AiModelResponse(BaseModel):
    id: str
    name: str
    provider_preset: str
    protocol: AiProtocol
    endpoint_mode: EndpointMode
    endpoint: str
    model_id: str
    parameters: dict[str, Any]
    api_key_configured: bool
    api_key_masked: str
    is_default: bool
    verification_status: VerificationStatus
    last_tested_at: datetime | None
    last_test_message: str | None

class AiModelTestResult(BaseModel):
    success: bool
    message: str
    tested_at: datetime
```

`errors.py` 定义 `AiModelNotFoundError`、`AiModelNameConflictError`、`AiModelDefaultConflictError`、`AiModelNotVerifiedError` 和 `AiModelSecretMissingError`。

质量修复要求：`get_model_presets()` 跨调用返回深拷贝隔离的预设值（包括嵌套 `parameters`）；运行时序列化证明 `AiModelResponse` 不输出额外传入的 `api_key`。

质量修复红灯：隔离测试 `1 failed`，第二次调用返回的名称为“已污染”，确认预设对象跨调用共享。

- [x] **Step 4: 验证预设和 schema**

Run: `cd apps/api && uv run pytest tests/domains/ai_models/test_presets.py -v && uv run ruff check app/domains/ai_models`

Expected: PASS，预设名称与协议断言通过。

质量修复结果：隔离测试 `1 passed`；定向测试 `19 passed`；`ai_models` 领域回归 `22 passed`；ruff 检查通过；后端全量 `603 passed, 2 warnings`。

- [x] **Step 5: 提交 Task 3**

```sh
git add apps/api/app/domains/ai_models apps/api/tests/domains/ai_models/test_presets.py
git commit -m "Define AI model presets and contracts"
```

---

### Task 4: 实现模型配置服务

**状态:** 已完成

**Files:**
- Create: `apps/api/app/domains/ai_models/service.py`
- Test: `apps/api/tests/domains/ai_models/test_service.py`

- [x] **Step 1: 编写 CRUD、加密与默认切换失败测试**

测试 fixture 使用 SQLite `Session`、真实 `secret_crypto.encrypt/decrypt` 和两个租户，并实现以下具名用例及精确断言：

- `test_create_encrypts_api_key_and_never_returns_plaintext`：以 `api_key="plain-key"` 创建后，断言数据库密文不等于 `plain-key`、解密结果等于 `plain-key`、响应只有 `api_key_configured` 和 `api_key_masked`。
- `test_list_is_scoped_to_tenant`：分别创建 `t1`、`t2` 模型，断言 `list_models("t1")` 只返回 `t1` 模型。
- `test_update_connection_field_resets_verification`：先把实体设为 `passed`，更新 `model_id` 后断言状态为 `unverified` 且最近测试字段为空。
- `test_clear_api_key_resets_verification`：传 `clear_api_key=True` 后断言密文字段为空、状态为 `unverified`。
- `test_set_default_requires_passed_verification`：未验证模型调用 `set_default` 抛 `AiModelNotVerifiedError`。
- `test_set_default_switches_models_in_one_tenant_only`：切换 `t1` 默认模型后，`t1` 只有新模型为默认，`t2` 默认模型不变。
- `test_delete_rejects_default_model`：删除默认模型抛 `AiModelDefaultConflictError`。

- [x] **Step 2: 运行服务测试确认红灯**

Run: `cd apps/api && uv run pytest tests/domains/ai_models/test_service.py -v`

Expected: FAIL，提示 `AiModelService` 不存在。

- [x] **Step 3: 实现服务最小闭环**

`AiModelService` 必须提供 `list_models`、`get_model`、`create_model`、`update_model`、`delete_model`、`set_default` 和 `get_default_entity`。所有查询同时过滤 `tenant_id` 与模型 ID；查不到时抛 `AiModelNotFoundError`。`create_model` 使用 `uuid4()` 生成 ID，`delete_model` 仅删除 `is_default=False` 的实体。

实现约束：

```python
CONNECTION_FIELDS = {"protocol", "endpoint_mode", "endpoint", "model_id", "api_key", "clear_api_key"}

def _reset_verification(entity: AiModelConfig) -> None:
    entity.verification_status = "unverified"
    entity.last_tested_at = None
    entity.last_test_message = None
```

`create_model` 和 `update_model` 在落库前调用 `validate_public_https_url`；密钥使用 `secret_crypto.encrypt`。`set_default` 先检查 `verification_status == "passed"`，再在同一事务中把当前租户所有默认记录置为 `False`，最后设置目标记录为 `True`。

- [x] **Step 4: 运行服务测试与 ruff**

Run: `cd apps/api && uv run pytest tests/domains/ai_models/test_service.py -v && uv run ruff check app/domains/ai_models/service.py tests/domains/ai_models/test_service.py`

Expected: PASS，7 个服务测试全部通过。

验证结果（2026-07-01）：

- 首次 RED：`uv run pytest tests/domains/ai_models/test_service.py -v` 按预期在收集阶段因 `ModuleNotFoundError: No module named 'app.domains.ai_models.service'` 失败。
- 事务自审 RED：新增密钥加密失败回滚用例后，原实现会把名称留在 Session dirty state；扩大 `update_model` 事务边界后该用例通过。
- GREEN：服务定向测试 `23 passed`；`ai_models` 领域回归 `45 passed`。
- Ruff：`uv run ruff check app/domains/ai_models tests/domains/ai_models/test_service.py` 输出 `All checks passed!`。
- 后端全量：`626 passed, 2 warnings`；两条 warning 为既有 HTTP 状态码弃用提示和测试 JWT 密钥长度提示。
- 工作区检查：`git diff --check` 通过。

- [x] **Step 5: 提交 Task 4**

```sh
git add apps/api/app/domains/ai_models/service.py apps/api/tests/domains/ai_models/test_service.py
git commit -m "Implement AI model registry service"
```

质量修复决策（2026-07-01）：

- 按设计规格，PATCH 的 `api_key` 为空、`None` 或缺失时均保持原密钥，仅 `clear_api_key=true` 清除；clear 与 api_key 同时出现时 clear 优先。
- Task 3 已确认的其它可空 PATCH 字段保持 `str | None` 契约；显式 `null` 与遗漏统一解释为“不修改”，不得写入数据库 NULL 或重置验证状态。
- `IntegrityError` 仅按 PostgreSQL constraint name 或 SQLite 唯一约束消息精确转换：租户名称唯一冲突转 `AiModelNameConflictError`，租户默认部分唯一冲突转 `AiModelDefaultConflictError`，未知错误 rollback 后原样抛出。
- 损坏密文仅捕获 `InvalidToken`，记录不含秘密值的 warning 并返回安全掩码；配置缺失等其它异常必须传播。
- 先增加上述回归测试并确认当前实现 RED，再修改生产代码；最终重新执行服务定向、`ai_models` 全域、ruff、后端全量和 diff-check。

质量修复验证结果（2026-07-01）：

- RED：新增质量用例首次运行结果为 `12 failed, 2 passed`；失败分别覆盖空字符串密钥误替换、可空 PATCH 字段误写 NULL、默认唯一冲突未转换、未知完整性错误误报名称冲突、损坏密文无日志及配置错误被静默吞掉。
- GREEN：服务定向测试 `37 passed`；`ai_models` 领域回归 `59 passed`。
- Ruff：`uv run ruff check app/domains/ai_models tests/domains/ai_models/test_service.py` 输出 `All checks passed!`。
- 后端全量：`640 passed, 2 warnings`；两条 warning 为既有 HTTP 状态码弃用提示和测试 JWT 密钥长度提示。
- 质量结论：空值 PATCH 保持原值，clear 语义优先；名称与默认约束精确转换，未知 `IntegrityError` 原样抛出；所有写失败均 rollback；损坏密文日志只包含 model ID。

---

### Task 5: 合并 Alibaba Multimodal 适配器并实现协议工厂

**状态:** 已完成

**Files:**
- Create: `apps/api/app/integrations/ai_render/ali_multimodal.py`
- Create: `apps/api/app/integrations/ai_render/factory.py`
- Create: `apps/api/app/integrations/ai_render/safe_http.py`
- Delete: `apps/api/app/integrations/ai_render/wanxiang_images.py`
- Delete: `apps/api/app/integrations/ai_render/token_plan_images.py`
- Modify: `apps/api/app/integrations/ai_render/openai_images.py`
- Modify: `apps/api/app/workers/tasks.py`
- Modify: `apps/api/app/domains/admin/router.py`
- Modify: `apps/api/pyproject.toml`
- Modify: `apps/api/uv.lock`
- Test: `apps/api/tests/integrations/test_ali_multimodal_render.py`
- Test: `apps/api/tests/integrations/test_ai_render_factory.py`
- Test: `apps/api/tests/integrations/test_safe_http.py`
- Modify: `apps/api/tests/integrations/test_openai_image_render.py`
- Delete: `apps/api/tests/integrations/test_wanxiang_image_render.py`
- Delete: `apps/api/tests/integrations/test_token_plan_image_render.py`
- Modify: `apps/api/tests/api/test_admin_config_routes.py`
- Modify: `apps/api/tests/workers/` 中受旧 renderer 工厂调用影响的测试

- [x] **Step 1: 编写统一适配器和工厂失败测试**

`test_ali_multimodal_render.py` 使用可注入的 `httpx.Client(MockTransport)`，实现并断言：

- `test_ali_adapter_sends_prompt_control_image_and_negative_prompt`：首个 content 是 `data:image/png;base64,` 图片，第二个是 prompt，parameters 同时包含 `negative_prompt` 与 `n=1`。
- `test_ali_adapter_accepts_dashscope_usage_size`：`usage.size="1280*1280"` 得到 `width=1280`、`height=1280`。
- `test_ali_adapter_accepts_token_plan_width_height_usage`：`usage.width/height` 原样进入结果。
- `test_ali_adapter_rejects_missing_image_url`：响应只有 text content 时抛 `AiRenderError`。
- `test_ali_adapter_validates_download_url_before_get`：私网图片 URL 在执行 GET 前抛 `UnsafeOutboundUrlError`。

`test_ai_render_factory.py` 实现并断言：

- `test_factory_builds_ali_multimodal_adapter`：协议为 `ali_multimodal` 时返回统一适配器。
- `test_factory_builds_openai_images_adapter`：协议为 `openai_images` 时返回 OpenAI adapter。
- `test_factory_rejects_missing_secret`：密文为空时抛 `AiModelSecretMissingError`。
- `test_factory_uses_full_url_without_appending_path`：完整地址不会重复追加生成路径。

`test_safe_http.py` 使用可注入 resolver/connector 边界实现并断言：连接阶段重新解析若包含私网地址则拒绝且不发起连接；解析为公网地址时 connector 接收已验证 IP 而非 hostname，并保留原 hostname 作为 Host/TLS SNI。

- [x] **Step 2: 运行测试确认红灯**

Run: `cd apps/api && uv run pytest tests/integrations/test_ali_multimodal_render.py tests/integrations/test_ai_render_factory.py -v`

Expected: FAIL，统一适配器和工厂模块不存在。

实际 RED（2026-07-01）：计划定向命令收集阶段出现 2 个预期错误，均为 `ModuleNotFoundError: app.integrations.ai_render.ali_multimodal`；安全 transport 定向测试另出现 1 个预期 `ModuleNotFoundError: app.integrations.ai_render.safe_http`。尚未写生产实现。

- [x] **Step 3: 实现统一适配器**

构造函数保留 client 注入：

```python
class AliMultimodalRenderAdapter:
    def __init__(
        self,
        *,
        api_key: str,
        endpoint_url: str,
        model: str,
        size: str,
        timeout_seconds: float,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.endpoint_url = endpoint_url
        self.model = model
        self.size = size.replace("x", "*")
        self.client = client or httpx.Client(timeout=timeout_seconds, follow_redirects=False)
```

`render_scene` 合并现有两个适配器已经验证过的行为：控制图 base64、prompt、negative prompt、`n=1`、图片 URL 提取、`usage.size` 与 `usage.width/height` 尺寸解析、下载内容检查。生成请求和下载请求前都调用 `validate_public_https_url`。

安全约束：纯 validator 存在 DNS rebinding/TOCTOU 风险；默认生产 client 使用受控 transport/network backend，在连接阶段解析全部地址、拒绝空结果或任一非公网地址、固定选择已验证 IP 建连，同时保留原 hostname 作为 HTTP Host 与 TLS SNI；禁止校验后再由底层对 hostname 做无约束二次解析。注入 `MockTransport` 的测试仍在 POST/GET 前执行 URL validator。

- [x] **Step 4: 实现 renderer 工厂并删除 URL sniff**

```python
ALI_GENERATION_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
OPENAI_GENERATION_PATH = "/images/generations"

def resolve_generation_url(protocol: str, endpoint_mode: str, endpoint: str) -> str:
    if endpoint_mode == "full_url":
        return validate_public_https_url(endpoint)
    suffix = ALI_GENERATION_PATH if protocol == "ali_multimodal" else OPENAI_GENERATION_PATH
    return validate_public_https_url(f"{endpoint.rstrip('/')}{suffix}")

def build_ai_renderer_from_model(entity: AiModelConfig) -> AiRenderAdapter:
    api_key = secret_crypto.decrypt(entity.api_key_ciphertext)
    endpoint_url = resolve_generation_url(entity.protocol, entity.endpoint_mode, entity.endpoint)
    if entity.protocol == "ali_multimodal":
        return AliMultimodalRenderAdapter(
            api_key=api_key,
            endpoint_url=endpoint_url,
            model=entity.model_id,
            size=str(entity.parameters_json.get("image_size", "2K")),
            timeout_seconds=float(entity.parameters_json.get("timeout_seconds", 300)),
        )
    return OpenAIImagesRenderAdapter(
        api_key=api_key,
        base_url=endpoint_url.removesuffix(OPENAI_GENERATION_PATH),
        model=entity.model_id,
        size=str(entity.parameters_json.get("image_size", "1024x1024")),
        quality=str(entity.parameters_json.get("quality", "low")),
        output_format=str(entity.parameters_json.get("output_format", "jpeg")),
        timeout_seconds=float(entity.parameters_json.get("timeout_seconds", 120)),
    )
```

删除 `is_token_plan_base_url`；`workers/tasks.py` 的 wanxiang 过渡分支显式构造 Alibaba generation URL，OpenAI 分支保持 OpenAI adapter，不再根据 Token Plan URL 猜测协议。`admin/router.py` 的万相生成探测迁移到统一 Alibaba adapter，并更新 monkeypatch 测试。旧两个测试文件中的有效断言迁移完成后删除旧 import 和重复测试内容。

`OpenAIImagesRenderAdapter` 支持显式 `generation_url`：`endpoint_mode=full_url` 时生成 POST 精确命中配置 URL，不追加 `/images/generations`；若请求带 control maps，full URL 同样使用该完整 URL（不猜测 edits 派生路径）。旧 `base_url` 用法继续分别请求 `/images/generations` 和 `/images/edits`。

受控 transport 直接使用 `httpcore` public `ConnectionPool`/`NetworkBackend` 边界，因此将 `httpcore` 声明为直接依赖并更新 lockfile，避免依赖未声明的 `httpx` 传递依赖。

- [x] **Step 5: 运行适配器回归测试**

Run: `cd apps/api && uv run pytest tests/integrations/test_ali_multimodal_render.py tests/integrations/test_ai_render_factory.py tests/integrations/test_safe_http.py tests/integrations/test_openai_image_render.py -v`

Expected: PASS，统一适配器、工厂与 OpenAI 回归测试全部通过。

同时运行受影响的 admin config、worker 测试、全后端测试与 ruff，并用 `rg` 确认生产代码/测试不再引用 `WanxiangImageRenderAdapter`、`TokenPlanImagesRenderAdapter` 或 `is_token_plan_base_url`。

- [x] **Step 6: 提交 Task 5**

```sh
git add docs/superpowers/plans/2026-06-30-task-ai-001-ai-model-registry-implementation-plan.md apps/api/app/integrations/ai_render apps/api/app/workers/tasks.py apps/api/app/domains/admin/router.py apps/api/pyproject.toml apps/api/uv.lock apps/api/tests/integrations apps/api/tests/api/test_admin_config_routes.py
git commit -m "Unify image rendering protocol adapters"
```

Task 5 验证结果（2026-07-01）：

- RED：统一 adapter/factory 计划定向测试在生产模块创建前出现 2 个预期 `ModuleNotFoundError`；安全 transport 定向测试另出现 1 个预期 `ModuleNotFoundError`。OpenAI full URL 请求捕获用例先因构造函数不支持 `generation_url` 出现 2 个预期 `TypeError`；worker 迁移用例先分别返回旧 Wanxiang/Token Plan adapter，2 个断言失败。
- GREEN：统一 Ali、factory、安全 transport 与 OpenAI 回归共 `37 passed`；全部 integrations 共 `74 passed`；admin config 与 workers 受影响测试共 `33 passed, 1 warning`。
- 安全 transport：默认生产 client 使用 `httpcore.ConnectionPool` 与受控 `NetworkBackend`；连接阶段重新解析全部地址，空结果或任一非公网地址均拒绝，connector 仅接收已验证 IP。结构性测试确认原 hostname 继续作为 HTTP Host 和 TLS SNI；redirect 与环境代理均关闭。`httpcore>=1.0.9` 已声明为直接依赖并同步 lockfile。
- 协议迁移：worker 不再按 Token Plan URL 猜测协议；wanxiang 过渡分支与 admin 生成探测均使用统一 Ali adapter。OpenAI `base_url` 继续保留 generations/edits 路径语义，`full_url`（包括 control maps）精确请求配置 URL。
- Ruff：改动文件以及 `app tests` 全域均输出 `All checks passed!`。
- 后端全量：`661 passed, 2 warnings`；warning 为既有 HTTP 422 常量弃用提示与测试 JWT 密钥长度提示。
- 清理：生产代码和测试中不再引用 `WanxiangImageRenderAdapter`、`TokenPlanImagesRenderAdapter`、`is_token_plan_base_url`、`wanxiang_images` 或 `token_plan_images`；旧模块和重复测试已删除。

Task 5 质量修复要求（2026-07-01）：

- 为 `safe_http` 增加仅依赖 `httpcore`/`httpx` 公共异常层级的映射 context manager；pool 请求、response stream 迭代/关闭、pool 关闭/退出均映射到最具体的 `httpx` 异常，`UnsafeOutboundUrlError` 保持原样。
- 所有上游响应必须流式、有界读取：`MAX_PROVIDER_JSON_BYTES = 2 * 1024 * 1024`、`MAX_IMAGE_BYTES = 25 * 1024 * 1024`、`MAX_ERROR_BODY_BYTES = 4096`。读取前校验 `Content-Length`，随后逐块累计并在越界时立即中止、关闭 response；Ali 生成 JSON/图片和 OpenAI JSON 均受限。
- 上游非 2xx 错误只暴露固定文本与 HTTP 状态，不拼接上游 body/message、URL 或 secret；网络异常转不含敏感上下文的通用 `AiRenderError`。
- OpenAI 仅接受 2xx；200 坏 JSON、非法/空 base64 均转 `AiRenderError`，base64 使用 `validate=True`；Ali 同步收紧网络异常和流式解析，安全 URL 异常继续原样传播。
- admin 万相生成探测捕获 `AiRenderError` 与 `UnsafeOutboundUrlError` 并返回脱敏结构化失败；私网 endpoint 不得造成 500 或回显完整 URL/secret。
- Ali/OpenAI adapter 仅关闭自身创建的 client；worker pipeline 和 admin probe 在成功/异常路径 finally 关闭 renderer，fake renderer 通过可选 `close` 兼容。`RenderPipeline` 不负责关闭注入资源。
- 先逐类新增测试并确认 RED，再改生产代码；修复后重新执行计划组、全部 integrations、admin/workers、ruff、后端全量、旧符号扫描和 diff-check。质量修复完成前 Step 5/6 保持未完成，Task 6 不启动。

Task 5 质量修复结果（2026-07-01）：

- RED：异常映射用例确认 `httpcore.ConnectError` 原样泄漏；限额常量缺失先出现 2 个预期导入错误，补常量后有限读取、脱敏、严格解析与 adapter 生命周期共 `10 failed, 1 passed`；worker 成功/异常 close 共 `2 failed`；admin 私网 endpoint 与 finally close 共 `2 failed`。
- GREEN：`safe_http` 定向 `4 passed`；统一 Ali、factory、安全 transport 与 OpenAI 计划组 `48 passed`；全部 integrations `85 passed`；admin config 与 workers `37 passed, 1 warning`。
- 限额与脱敏：provider JSON 上限 2 MiB、图片上限 25 MiB、错误摘要上限 4096 bytes；生产实现对非 2xx 完全不读取/回显上游 body，因此错误摘要上限未被消费。JSON 与图片均先检查 `Content-Length`，再逐块累计，越界立即失败并由 stream context 关闭 response。
- 异常与解析：`httpcore` timeout/network/protocol/unsupported/proxy 异常在请求、stream 迭代/关闭、pool 关闭/退出边界映射为最具体 `httpx` 异常并保留 cause；`UnsafeOutboundUrlError` 不映射。Ali/OpenAI 网络错误转换为脱敏 `AiRenderError`；OpenAI 仅接受 2xx，坏 JSON、非法或空 base64 均拒绝。
- 生命周期：admin probe 在成功/失败路径关闭自建 adapter；worker pipeline 在成功/异常路径关闭 renderer，且通过可选 `close` 兼容 fake。Ali/OpenAI adapter 不关闭注入 client，仅关闭自身创建的 client。
- Ruff：`uv run ruff check app tests` 输出 `All checks passed!`。
- 后端全量：`676 passed, 2 warnings`；warning 为既有 HTTP 422 常量弃用提示与测试 JWT 密钥长度提示。

Task 5 异常链脱敏要求（2026-07-01）：

- adapter 边界把 `httpx.HTTPError` 转为通用 `AiRenderError` 时必须切断异常链；`AiRenderError.__cause__` 为 `None`、context 被抑制，格式化 traceback 不得包含上游异常中的签名 URL、query secret 或响应细节。
- 分别以 OpenAI generation、Ali generation、Ali download 的 `ConnectError`/`ReadError` 覆盖该约束，先确认现有 `raise ... from error` RED，再使用 `raise AiRenderError(...) from None` 或等价实现修复。
- `safe_http` 内部从 `httpcore` 到 `httpx` 的公共异常映射可继续保留 cause，最终必须由 adapter 边界切断；`UnsafeOutboundUrlError` 继续原样传播。
- 质量修复完成前 Task 5 保持进行中、Step 5/6 保持未完成；Task 6 不启动。

Task 5 异常链脱敏结果（2026-07-01）：

- RED：OpenAI generation、Ali generation、Ali download 三条用例均确认 `AiRenderError.__cause__` 指向带 `token=secret-query-value` 的 `httpx` 异常，格式化 traceback 可包含敏感 URL。
- GREEN：三处 adapter 网络异常边界改为 `raise AiRenderError(generic) from None`；三条脱敏定向用例 `3 passed`，确认 `__cause__ is None`、context 被抑制且 traceback 不含 secret。
- 回归：计划 renderer 组 `49 passed`；全部 integrations `86 passed`；admin config 与 workers `37 passed, 1 warning`；后端全量 `677 passed, 2 warnings`。
- Ruff、旧符号扫描与 diff-check 通过；`safe_http` 内部 cause 保留、`UnsafeOutboundUrlError` 原样传播、full URL/control maps 与 client 生命周期语义均未改变。

---

### Task 6: 实现连接测试、实际生成测试与管理 API

**状态:** 进行中

**任务级实施计划:** [2026-07-01-task-ai-001-ai-model-management-api-implementation-plan.md](2026-07-01-task-ai-001-ai-model-management-api-implementation-plan.md)

**Files:**
- Create: `apps/api/app/domains/ai_models/router.py`
- Modify: `apps/api/app/domains/ai_models/service.py`
- Modify: `apps/api/app/main.py`
- Modify: `apps/api/app/domains/admin/router.py`
- Modify: `apps/api/app/domains/admin/schemas.py`
- Test: `apps/api/tests/api/test_ai_model_routes.py`

- [x] **Step 1: 编写 API 失败测试**

测试必须实现以下具名用例：

- `test_list_presets_uses_confirmed_display_names`：断言响应包含“通义万相”“百炼 Token Plan”“OpenAI”“自定义配置”。
- `test_create_list_get_update_model_without_returning_secret`：完成 POST/GET/PATCH 闭环，所有响应均不包含 `api_key` 或密文。
- `test_other_tenant_cannot_read_or_modify_model`：另一租户 GET/PATCH/DELETE 均返回 404。
- `test_connection_test_marks_model_passed`：mock 模型列表包含目标 ID，断言返回 success 且实体状态为 passed。
- `test_connection_test_failure_marks_model_failed`：mock 401，断言返回失败且实体状态为 failed。
- `test_generation_test_uses_real_protocol_adapter_mock`：patch renderer 的 `render_scene`，断言被调用一次且返回成功。
- `test_set_default_requires_passed_status`：未验证模型返回 409。
- `test_delete_default_returns_409`：默认模型 DELETE 返回 409。
- `test_legacy_ai_provider_routes_are_removed`：四个旧 AI provider config endpoint 均返回 404。

- [x] **Step 2: 运行 API 测试确认红灯**

Run: `cd apps/api && uv run pytest tests/api/test_ai_model_routes.py -v`

Expected: FAIL，模型管理路由返回 404。

实际 RED（2026-07-01）：`tests/api/test_ai_model_routes.py` 新增 9 个用例，当前全部按预期失败；`/api/v1/admin/ai-model-presets` 与 `/api/v1/admin/ai-models*` 均返回 `404`，同时旧 `/api/v1/admin/config/ai-providers*` 仍然可访问，`test_legacy_ai_provider_routes_are_removed` 断言到现状 `200`，验证缺口聚焦在新路由注册与旧路由移除。

- [x] **Step 3: 实现连接测试服务方法**

在 `AiModelService` 新增 `test_connection(tenant_id, model_id) -> AiModelTestResult` 与 `test_generation(tenant_id, model_id) -> AiModelTestResult`。两者必须先通过租户过滤取得实体并解密密钥；任何返回消息都不得拼接密钥或完整上游响应。

连接测试地址规则：

```python
def resolve_models_url(protocol: str, endpoint_mode: str, endpoint: str) -> str:
    base = endpoint.rstrip("/")
    generation_path = ALI_GENERATION_PATH if protocol == "ali_multimodal" else OPENAI_GENERATION_PATH
    if endpoint_mode == "full_url":
        if not base.endswith(generation_path):
            raise UnsafeOutboundUrlError("完整请求地址与所选协议不匹配")
        base = base.removesuffix(generation_path)
    suffix = "/compatible-mode/v1/models" if protocol == "ali_multimodal" else "/models"
    return validate_public_https_url(f"{base}{suffix}")
```

使用 `httpx.Client(follow_redirects=False)` 请求模型列表。成功且包含目标 `model_id` 时记录 `passed`；401/403、缺少模型、网络错误或非法响应记录 `failed`。`last_test_message` 只保存脱敏中文摘要。

实际生成测试调用 `build_ai_renderer_from_model`，使用 1K/低质量测试参数构造独立 adapter，不修改模型正常生产参数；捕获 `AiRenderError` 并返回结构化结果。

- [x] **Step 4: 实现管理 router**

router 使用：

```python
router = APIRouter(prefix="/api/v1/admin", tags=["admin-ai-models"])
WriteSubject = Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))]
RenderModule = Annotated[CurrentSubject, Depends(require_module("render"))]
```

实现规格中定义的 9 个 endpoint。所有 service 调用传入 `subject.tenant_id`；写操作传入 `subject.identity_user_id`。领域异常映射到 404、409、422。

在 `app/main.py` 注册 `ai_models_router`。从 `admin/router.py` 和 `admin/schemas.py` 移除 `/api/v1/admin/config/ai-providers*` 及其 schema，不保留兼容路由。

- [x] **Step 5: 运行 API 测试和 admin 回归**

Run: `cd apps/api && uv run pytest tests/api/test_ai_model_routes.py tests/api/test_admin_config_routes.py -v`

Expected: PASS；旧 AI provider 路由 404，其余 admin config 路由保持通过。

验证结果（2026-07-01）：

- `uv run pytest tests/api/test_ai_model_routes.py tests/api/test_admin_config_routes.py -v`：`13 passed`
- `uv run ruff check app/domains/ai_models app/domains/admin tests/api/test_ai_model_routes.py tests/api/test_admin_config_routes.py`：`All checks passed!`
- 新增 `/api/v1/admin/ai-model-presets` 与 `/api/v1/admin/ai-models*` 已通过 CRUD、跨租户隔离、连接测试、实际生成测试、设默认与删除默认模型约束验证。
- 旧 `/api/v1/admin/config/ai-providers*` 路由已返回 `404`；其余保留的 quota / wechat admin config 回归保持通过。

- [ ] **Step 6: 提交 Task 6**

```sh
git add apps/api/app/domains/ai_models apps/api/app/domains/admin apps/api/app/main.py apps/api/tests/api/test_ai_model_routes.py apps/api/tests/api/test_admin_config_routes.py
git commit -m "Add AI model management API"
```

---

### Task 7: 将渲染主链路切换到租户默认模型

**状态:** 进行中

**任务级实施计划:** [2026-07-01-task-ai-001-tenant-default-rendering-implementation-plan.md](2026-07-01-task-ai-001-tenant-default-rendering-implementation-plan.md)

**Files:**
- Modify: `apps/api/app/workers/tasks.py`
- Modify: `apps/api/app/domains/floorplans/router.py`
- Modify: `apps/api/app/domains/rendering/router.py`
- Modify: `apps/api/app/domains/rendering/service.py`
- Test: `apps/api/tests/workers/test_render_pipeline.py`
- Test: `apps/api/tests/api/test_colored_preview_route.py`
- Test: `apps/api/tests/api/test_render_job_routes.py`

- [x] **Step 1: 编写默认模型主链路失败测试**

fixture 为两个租户分别创建默认模型，并实现以下具名测试：

- `test_worker_uses_render_job_tenant_default_ai_model`：断言 renderer 工厂收到任务租户模型 ID。
- `test_worker_does_not_fall_back_to_admin_config_ai_provider`：只写旧 JSON 配置且无默认模型时断言 worker 明确失败。
- `test_colored_preview_uses_subject_tenant_default_ai_model`：断言彩平图使用登录 subject 租户模型。
- `test_colored_preview_returns_503_without_default_ai_model`：断言状态码和中文 detail。
- `test_create_render_job_returns_503_without_default_ai_model`：断言任务未写入、额度未扣减、队列未调用。

所有断言禁止使用 `DEFAULT_TENANT_ID` 代替任务或 subject 租户。

- [x] **Step 2: 运行主链路测试确认红灯**

Run: `cd apps/api && uv run pytest tests/workers/test_render_pipeline.py tests/api/test_colored_preview_route.py tests/api/test_render_job_routes.py -k "default_ai_model or tenant_default" -v`

Expected: FAIL，当前代码仍从 `Settings` / `AdminConfig.ai_providers` 构建 renderer。

实际 RED（2026-07-01）：新增 4 个定向用例后，`test_worker_uses_render_job_tenant_default_ai_model` 因 `workers/tasks.py` 还没有 `build_ai_renderer_from_model` 入口失败；`test_colored_preview_uses_subject_tenant_default_ai_model` 因 `floorplans/router.py` 尚未暴露默认模型构建点失败；`test_colored_preview_returns_503_without_default_ai_model` 仍触发真实 renderer 网络请求；`test_create_render_job_returns_503_without_default_ai_model` 仍返回 `201` 并创建任务。失败点与 Task 7 预期完全一致。

- [x] **Step 3: 实现默认模型解析**

`workers/tasks.py` 必须先加载 `RenderJob` 并取得 Task 1 已新增的 `tenant_id`。渲染任务创建逻辑必须把 `subject.tenant_id` 写入新任务，禁止通过用户或默认租户间接猜测。

核心流程：

```python
model_config = AiModelService(db_session).get_default_entity(render_job.tenant_id)
if model_config is None:
    raise RuntimeError("尚未配置默认 AI 模型")
renderer = build_ai_renderer_from_model(model_config)
```

彩平图 route 使用 `subject.tenant_id` 获取默认模型。渲染任务创建接口在扣减额度和入队前检查默认模型，缺失时返回 503，避免创建必然失败的任务。

- [x] **Step 4: 运行主链路回归测试**

Run: `cd apps/api && uv run pytest tests/workers/test_render_pipeline.py tests/api/test_colored_preview_route.py tests/api/test_render_job_routes.py -v`

Expected: PASS，默认模型、租户隔离、无配置 503 和现有渲染状态测试全部通过。

验证结果（2026-07-01）：

- `uv run pytest tests/workers/test_render_pipeline.py tests/api/test_colored_preview_route.py tests/api/test_render_job_routes.py -v`：`36 passed`
- `uv run ruff check app/workers/tasks.py app/domains/floorplans/router.py app/domains/rendering/router.py app/domains/rendering/service.py tests/workers/test_render_pipeline.py tests/api/test_colored_preview_route.py tests/api/test_render_job_routes.py`：`All checks passed!`
- worker 已按 `RenderJob.tenant_id` 解析默认模型，不再回退到旧 `AdminConfig.ai_providers`。
- 彩平图 route 与渲染任务创建入口都已改为按当前租户检查默认模型；缺失时返回 `503` 和中文提示“尚未配置默认 AI 模型”。

- [ ] **Step 5: 提交 Task 7**

```sh
git add apps/api/app/workers/tasks.py apps/api/app/domains/floorplans apps/api/app/domains/rendering apps/api/app/db apps/api/tests/workers/test_render_pipeline.py apps/api/tests/api/test_colored_preview_route.py apps/api/tests/api/test_render_job_routes.py
git commit -m "Use tenant default AI model for rendering"
```

---

### Task 8: 导出 OpenAPI 并生成 API client

**状态:** 进行中

**任务级实施计划:** [2026-07-01-task-ai-001-api-client-generation-implementation-plan.md](2026-07-01-task-ai-001-api-client-generation-implementation-plan.md)

**Files:**
- Modify by generator: `packages/api-client/openapi.json`
- Modify by generator: `packages/api-client/src/generated/schema.d.ts`
- Modify: `apps/admin-web/src/api/client.ts`
- Test: `apps/admin-web/src/api/client.test.ts`

- [x] **Step 1: 先写 admin client endpoint 测试**

```typescript
it("calls AI model CRUD and state endpoints", async () => {
  await listAdminAiModels();
  await testAdminAiModelConnection("m1");
  await setAdminAiModelDefault("m1");
  expect(fetchMock).toHaveBeenCalledWith(
    "/api/v1/admin/ai-models/m1/set-default",
    expect.objectContaining({ method: "POST" }),
  );
});
```

- [x] **Step 2: 导出和生成契约**

Run: `cd apps/api && uv run python scripts/export_openapi.py`

Expected: 更新 `packages/api-client/openapi.json`，包含 `/api/v1/admin/ai-models`，不包含旧 `/api/v1/admin/config/ai-providers`。

Run: `npm --workspace packages/api-client run generate`

Expected: `schema.d.ts` 出现 `AiModelCreate`、`AiModelResponse`、`AiModelTestResult`。

实际结果（2026-07-01）：

- `uv run python scripts/export_openapi.py`：成功更新 `packages/api-client/openapi.json`
- `npm --workspace packages/api-client run generate`：成功更新 `packages/api-client/src/generated/schema.d.ts`
- `openapi.json` 已包含 `/api/v1/admin/ai-model-presets`、`/api/v1/admin/ai-models*`
- `openapi.json` 已不再包含旧 `/api/v1/admin/config/ai-providers*`
- `schema.d.ts` 已生成 `AiModelCreate`、`AiModelPreset`、`AiModelResponse`、`AiModelTestResult`、`AiModelUpdate`

- [x] **Step 3: 实现 admin client 封装**

`client.ts` 使用生成的 `components["schemas"]` 类型，新增：

```typescript
export function listAdminAiModelPresets(): Promise<AiModelPreset[]>;
export function listAdminAiModels(): Promise<AiModelResponse[]>;
export function createAdminAiModel(body: AiModelCreate): Promise<AiModelResponse>;
export function updateAdminAiModel(id: string, body: AiModelUpdate): Promise<AiModelResponse>;
export function deleteAdminAiModel(id: string): Promise<void>;
export function testAdminAiModelConnection(id: string): Promise<AiModelTestResult>;
export function testAdminAiModelGeneration(id: string): Promise<AiModelTestResult>;
export function setAdminAiModelDefault(id: string): Promise<AiModelResponse>;
```

删除旧 `getAdminAiProviderConfig`、`updateAdminAiProviderConfig`、`testAdminAiProviderConfig` 和 `testAdminAiProviderGenerationConfig`。

- [x] **Step 4: 验证 client 与契约漂移**

Run: `npm --workspace apps/admin-web run test -- src/api/client.test.ts && npm run check:openapi-drift && npm --workspace packages/api-client run typecheck`

Expected: PASS，client 测试、漂移检查和生成类型检查均通过。

验证结果（2026-07-01）：

- `npm --workspace apps/admin-web run test -- src/api/client.test.ts`：`3 passed`
- `npm run check:openapi-drift`：`shared-contracts OpenAPI drift check passed`
- `npm --workspace packages/api-client run typecheck`：通过
- `apps/admin-web/src/api/client.ts` 已新增 `listAdminAiModelPresets`、`listAdminAiModels`、`createAdminAiModel`、`updateAdminAiModel`、`deleteAdminAiModel`、`testAdminAiModelConnection`、`testAdminAiModelGeneration`、`setAdminAiModelDefault`
- 旧 `getAdminAiProviderConfig`、`updateAdminAiProviderConfig`、`testAdminAiProviderConfig`、`testAdminAiProviderGenerationConfig` 已移除

- [ ] **Step 5: 提交 Task 8**

```sh
git add apps/admin-web/src/api/client.ts apps/admin-web/src/api/client.test.ts packages/api-client/openapi.json packages/api-client/src/generated/schema.d.ts
git commit -m "Generate AI model management client"
```

---

### Task 9: 实现运营端 AI 模型配置页面

**状态:** 进行中

**任务级实施计划:** [2026-07-01-task-ai-001-ai-model-config-ui-implementation-plan.md](2026-07-01-task-ai-001-ai-model-config-ui-implementation-plan.md)

**Files:**
- Create: `apps/admin-web/src/views/config/AiModelConfig.vue`
- Create: `apps/admin-web/src/views/config/AiModelDialog.vue`
- Create: `apps/admin-web/src/views/config/ai-model-form.ts`
- Create: `apps/admin-web/src/views/config/AiModelConfig.test.ts`
- Create: `apps/admin-web/src/views/config/ai-model-form.test.ts`
- Modify: `apps/admin-web/src/views/config/index.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`

- [x] **Step 1: 编写表单纯函数失败测试**

```typescript
it("applies 百炼 Token Plan preset without classifying it as OpenAI", () => {
  const form = applyPreset(emptyAiModelForm(), bailianPreset);
  expect(form.provider_preset).toBe("bailian_token_plan");
  expect(form.protocol).toBe("ali_multimodal");
  expect(form.endpoint).toBe("");
});

it("does not send an empty API key when editing", () => {
  const payload = toUpdatePayload({ ...existingForm, apiKeyInput: "" });
  expect(payload).not.toHaveProperty("api_key");
});
```

- [x] **Step 2: 编写页面失败测试和 UI 契约**

页面测试必须覆盖以下精确行为：

- 模型列表没有默认项时显示“尚未配置默认 AI 模型”。
- 点击“添加模型”后 `AiModelDialog` 的 `modelValue` 为 true。
- 点击“实际生成测试”先调用 `ElMessageBox.confirm`，确认后才调用 API。
- `verification_status !== "passed"` 时“设为默认”按钮不可用。
- 默认模型卡片不渲染删除动作。

在 `validate-ui-contract.mjs` 要求 `AiModelConfig.vue` 包含：

```javascript
required: ["AI 模型", "添加模型", "默认使用", "基础连接测试", "实际生成测试", "百炼 Token Plan"]
```

- [x] **Step 3: 运行前端测试确认红灯**

Run: `npm --workspace apps/admin-web run test -- src/views/config/ai-model-form.test.ts src/views/config/AiModelConfig.test.ts && npm --workspace apps/admin-web run validate:ui`

Expected: FAIL，新组件和契约片段不存在。

实际 RED（2026-07-01）：

- `src/views/config/ai-model-form.test.ts` 因 `./ai-model-form` 不存在而失败。
- `src/views/config/AiModelConfig.test.ts` 因 `./AiModelConfig.vue` 不存在而失败。
- 失败点与 Task 9 预期一致，说明当前缺口集中在新表单纯函数、模型配置页组件和入口替换。

- [x] **Step 4: 实现表单模型与弹窗**

`ai-model-form.ts` 定义：

```typescript
export interface AiModelFormState {
  id: string | null;
  name: string;
  provider_preset: string;
  protocol: "ali_multimodal" | "openai_images";
  endpoint_mode: "base_url" | "full_url";
  endpoint: string;
  model_id: string;
  apiKeyInput: string;
  parameters: Record<string, string | number>;
}

export function emptyAiModelForm(): AiModelFormState;
export function applyPreset(form: AiModelFormState, preset: AiModelPreset): AiModelFormState;
export function toCreatePayload(form: AiModelFormState): AiModelCreate;
export function toUpdatePayload(form: AiModelFormState): AiModelUpdate;
```

`AiModelDialog.vue` 使用 Element Plus dialog，包含供应商预设/自定义配置切换、配置名称、协议、请求地址模式、请求地址、模型 ID、API Key 和折叠高级配置。footer 只提供“取消”和“保存模型”，保存不自动设为默认。

- [x] **Step 5: 实现模型列表与状态动作**

`AiModelConfig.vue`：

- 加载预设与模型列表；
- 无默认模型时显示 warning alert；
- 卡片显示默认、已验证、验证失败、未验证状态；
- 保存后刷新列表；
- 基础连接测试后刷新状态；
- 实际生成测试弹出费用确认；
- 设为默认弹出影响确认；
- 默认模型不提供删除动作；
- API 错误统一使用 `getErrorMessage`。

在 `config/index.vue` 将旧 AI provider 表单替换为：

```vue
<AiModelConfig v-if="activeNav === 'ai-models'" />
```

导航项改为 `{ key: "ai-models", label: "AI 模型" }`，移除旧 AI 表单 state 和方法。

- [x] **Step 6: 验证管理端**

Run: `npm --workspace apps/admin-web run test -- src/views/config/ai-model-form.test.ts src/views/config/AiModelConfig.test.ts`

Expected: PASS，表单与页面测试全部通过。

Run: `npm run typecheck:admin && npm --workspace apps/admin-web run lint && npm --workspace apps/admin-web run validate:ui`

Expected: PASS，TypeScript、ESLint 和 UI 契约均无错误。

验证结果（2026-07-01）：

- `npm --workspace apps/admin-web run test -- src/views/config/ai-model-form.test.ts src/views/config/AiModelConfig.test.ts`：`8 passed`
- `npm run typecheck:admin`：通过
- `npm --workspace apps/admin-web run lint`：通过
- `npm --workspace apps/admin-web run validate:ui`：`管理端 UI 契约验证通过`
- 已新增 `AiModelConfig.vue`、`AiModelDialog.vue`、`ai-model-form.ts` 及对应测试文件。
- `config/index.vue` 已用 `AiModelConfig` 替换旧 `AI 供应商` 表单入口，导航项切换为 `AI 模型`。

- [ ] **Step 7: 提交 Task 9**

```sh
git add apps/admin-web/src/views/config apps/admin-web/scripts/validate-ui-contract.mjs
git commit -m "Redesign AI model configuration UI"
```

---

### Task 10: 全链路回归、真实 smoke 与文档收口

**状态:** 进行中

**任务级实施计划:** [2026-07-01-task-ai-001-rollout-verification-implementation-plan.md](2026-07-01-task-ai-001-rollout-verification-implementation-plan.md)

**Files:**
- Modify: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- Modify: `docs/superpowers/plans/2026-06-30-task-ai-001-ai-model-registry-implementation-plan.md`
- Modify: `docs/superpowers/specs/README.md`

- [x] **Step 1: 执行后端全量验证**

Run: `cd apps/api && uv run pytest`

Expected: 全部 pytest 通过；不得残留 `wanxiang_images`、`token_plan_images` 或旧 AI config API 的 ImportError。

Run: `cd apps/api && uv run ruff check .`

Expected: ruff 无错误。

Run: `cd apps/api && uv run alembic upgrade head`

Expected: 当前数据库升级到 AI model config migration，无 pending revision。

- [x] **Step 2: 执行前端与契约全量验证**

Run: `npm --workspace apps/admin-web run test && npm run typecheck:admin && npm --workspace apps/admin-web run lint && npm --workspace apps/admin-web run validate:ui`

Expected: 管理端测试、类型、lint 与 UI 契约全部通过。

Run: `npm run check:openapi-drift && npm --workspace packages/api-client run typecheck && npm --workspace packages/shared-contracts run typecheck`

Expected: OpenAPI 无漂移，共享契约和生成 client 类型检查通过。

- [x] **Step 3: 验证旧字段与旧适配器清理**

Run: `rg -n "ai_render_provider|wanxiang_api_key|WanxiangImageRenderAdapter|TokenPlanImagesRenderAdapter|/config/ai-providers" apps packages --glob '!**/node_modules/**'`

Expected: 无运行时代码引用；允许历史 migration 和明确标注的历史文档保留。

- [ ] **Step 4: 人工配置默认模型并执行计费 smoke**

通过运营端新增一个模型、执行基础连接测试并设为默认。实际生成测试必须由用户在费用确认框中主动确认后执行。

Expected: 生成成功，页面显示最近测试结果；日志、响应和前端状态均不出现明文 API Key。

- [ ] **Step 5: 同步计划状态**

仅在 Step 1–4 全部通过后：

- 在 `docs/superpowers/specs/README.md` 的当前权威规格中加入 `2026-06-30-ai-model-registry-design.md`，在当前实施计划入口加入本计划；
- 将本计划 `状态` 更新为 `已完成`；
- 勾选全部已完成步骤；
- 将主计划任务 `O17` 更新为 `已完成` 并记录验证命令与结果；
- 运行 `git diff --check`。

验证结果（2026-07-01）：

- 后端全量验证通过：`cd apps/api && uv run pytest` 结果为 `676 passed, 1 warning`；为完成收口，补充了默认模型测试种子，并将遗留测试迁移到新的模型工厂入口。
- 后端静态校验通过：`cd apps/api && uv run ruff check .` 输出 `All checks passed!`；`cd apps/api && uv run alembic upgrade head` 成功。
- 前端与契约验证通过：`npm --workspace apps/admin-web run test` 为 `71 passed`，`npm run typecheck:admin`、`npm --workspace apps/admin-web run lint`、`npm --workspace apps/admin-web run validate:ui`、`npm run check:openapi-drift`、`npm --workspace packages/api-client run typecheck`、`npm --workspace packages/shared-contracts run typecheck` 全部通过。
- 残留引用扫描通过：`rg -n "ai_render_provider|wanxiang_api_key|WanxiangImageRenderAdapter|TokenPlanImagesRenderAdapter|/config/ai-providers" apps packages --glob '!**/node_modules/**'` 返回 `No matches found`。
- 真实 smoke 尚未执行：需要用户在可用 AI 模型密钥环境中手动新增模型、测试连接、设为默认，并在确认费用后主动执行一次实际生成测试；在此之前 Task 10 保持 `进行中`。

- [ ] **Step 6: 提交 Task 10**

```sh
git add docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md docs/superpowers/plans/2026-06-30-task-ai-001-ai-model-registry-implementation-plan.md docs/superpowers/specs/README.md
git commit -m "Complete AI model registry rollout"
```

---

## 上下游影响

- **上游配置:** 运营端不再写入 `AdminConfig.ai_providers`。
- **渲染 worker:** 必须按 RenderJob 租户读取默认模型；无默认模型时任务不得入队。
- **彩平图:** 使用当前登录 subject 的租户默认模型。
- **API 契约:** 删除旧 AI provider config API，新增模型管理 API，属于破坏性变更。
- **数据库:** 新增表和索引；不读取、不删除旧 JSON 配置数据。
- **密钥:** 继续使用现有配置加密主密钥，明文只存在于单次请求内存。
- **网络安全:** 所有模型生成地址和返回图片地址只允许公网 HTTPS。

## 退出条件

- [ ] Alembic 从当前 head 升级成功。
- [ ] 后端 pytest 与 ruff 全量通过。
- [ ] 管理端测试、typecheck、lint、UI 契约全量通过。
- [ ] OpenAPI 导出、client 生成与漂移检查通过。
- [ ] 每个渲染入口均按租户读取默认模型。
- [ ] 未配置默认模型时返回明确 503。
- [ ] 至少一个模型通过基础连接测试并设为默认。
- [ ] 经用户确认后完成一次真实生成 smoke。
- [ ] 日志、API 和前端均不泄露明文 API Key。
