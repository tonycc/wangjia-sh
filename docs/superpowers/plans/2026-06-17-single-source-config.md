# 单一来源配置 实施计划

> 历史记录：本文中的旧生产 Compose、环境文件和部署脚本路径仅表示当时实施状态；当前入口以 `infra/production/` 和生产 runbook 为准。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

状态: 已完成

**Goal:** 让后台成为运营配置的唯一管理入口,密钥在 DB 中加密存储,env 仅留部署引导。

**Architecture:** 复用上一轮的生效配置解析器(`get_effective_config` = 代码默认 `Settings` 叠加 DB 覆盖,30s TTL 缓存)。本轮:① 给密钥字段加 Fernet 加密(写时加密、读时解密,由注册表 `secret` 标志驱动);② 启动时把"非默认 env 值"幂等捕获入库;③ 补全后台对万相/微信的覆盖 + 字段来源("默认/已自定义");④ 最后从所有 env/compose/deploy/文档删除业务配置。

**Tech Stack:** FastAPI · pydantic-settings · SQLAlchemy · cryptography(Fernet)· pytest · Vue 3 / Element Plus(admin-web)。

**详见设计:** `docs/superpowers/specs/2026-06-17-single-source-config-design.md`

**分支:** 实施前从 `main` 切出 `feat/single-source-config`。

---

## 文件结构(决策锁定)

新增后端模块:
- `apps/api/app/core/secret_crypto.py` — Fernet 加解密(`encrypt`/`decrypt`/`is_encrypted`),密钥取自 `Settings.config_encryption_key`。
- `apps/api/app/core/config_seed.py` — 启动种子:幂等把非默认 env 值捕获入 `admin_configs`(密钥加密)。

编辑后端:
- `apps/api/app/core/config.py` — 新增 `config_encryption_key` 引导字段(其余字段不动)。
- `apps/api/app/core/runtime_config.py` — 注册表加 `wechat` 组 + `wanxiang_request_timeout_seconds`;`_load_overrides` 解密密钥字段。
- `apps/api/app/domains/admin/{schemas,router}.py` — 万相字段、wechat 端点、密钥写时加密、`customized_fields`。
- `apps/api/app/main.py` — lifespan 调用种子。
- `apps/api/pyproject.toml` — 加 `cryptography` 依赖。
- `apps/api/tests/conftest.py` — 测试注入固定 `CONFIG_ENCRYPTION_KEY`。

编辑前端:
- `apps/admin-web/src/api/client.ts`、`apps/admin-web/src/views/config/index.vue`。

清理(Phase C):`apps/api/.env`、`.env.example`、`infra/docker/docker-compose.prod.yml`、`infra/docker/.env.production.example`、`scripts/deploy.sh`、活文档。

---

# Phase A — 后端单一来源核心

## Task A1: 加 cryptography 依赖 + `config_encryption_key` 字段 + 测试主密钥

**Files:**
- Modify: `apps/api/pyproject.toml`
- Modify: `apps/api/app/core/config.py:54`(`phone_hash_secret` 等引导字段附近)
- Modify: `apps/api/tests/conftest.py:34`
- Test: `apps/api/tests/core/test_config.py`

- [x] **Step 1: 加依赖并安装**

在 `apps/api/pyproject.toml` 的 `dependencies` 列表加入(`bcrypt` 行后,保持字母序附近):
```toml
  "cryptography>=43.0.0",
```
Run: `cd apps/api && uv lock && uv sync`
Expected: 解析成功,`cryptography` 出现在 `uv.lock`。

- [x] **Step 2: 写失败测试(字段默认值)**

在 `apps/api/tests/core/test_config.py` 追加:
```python
def test_config_encryption_key_field_defaults_to_none() -> None:
    from app.core import config as config_module

    assert config_module.Settings.model_fields["config_encryption_key"].default is None
```
Run: `uv run pytest tests/core/test_config.py::test_config_encryption_key_field_defaults_to_none -q`
Expected: FAIL(KeyError: 'config_encryption_key')。

- [x] **Step 3: 加字段**

在 `apps/api/app/core/config.py` 引导密钥区(`phone_hash_secret` 附近)加:
```python
    config_encryption_key: str | None = None
```
Run: 同上测试。Expected: PASS。

- [x] **Step 4: conftest 注入测试主密钥**

在 `apps/api/tests/conftest.py` 的 `isolate_test_settings`(`setenv("AI_INTERIOR_OPENAI_API_KEY", ...)` 之后)加:
```python
    monkeypatch.setenv(
        "AI_INTERIOR_CONFIG_ENCRYPTION_KEY",
        "1NGH5xCBC_U44d8aKu1fh-2i5ODCeU2JCPKQNCTyaVI=",  # 测试用固定 Fernet key
    )
```
Run: `uv run pytest tests/core -q`
Expected: 现有 core 测试全绿。

- [x] **Step 5: Commit**
```bash
git add apps/api/pyproject.toml apps/api/uv.lock apps/api/app/core/config.py apps/api/tests/conftest.py apps/api/tests/core/test_config.py
git commit -m "feat(config): add cryptography dep + config_encryption_key bootstrap field"
```

---

## Task A2: 密钥加密模块 `secret_crypto.py`

**Files:**
- Create: `apps/api/app/core/secret_crypto.py`
- Test: `apps/api/tests/core/test_secret_crypto.py`

- [x] **Step 1: 写失败测试**
```python
import pytest

from app.core import secret_crypto


def test_encrypt_then_decrypt_roundtrips() -> None:
    token = secret_crypto.encrypt("sk-secret-123")
    assert token != "sk-secret-123"
    assert secret_crypto.decrypt(token) == "sk-secret-123"


def test_is_encrypted_true_for_ciphertext_false_for_plaintext() -> None:
    token = secret_crypto.encrypt("sk-secret-123")
    assert secret_crypto.is_encrypted(token) is True
    assert secret_crypto.is_encrypted("sk-plain") is False


def test_encrypt_without_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    monkeypatch.delenv("AI_INTERIOR_CONFIG_ENCRYPTION_KEY", raising=False)
    get_settings.cache_clear()
    with pytest.raises(RuntimeError):
        secret_crypto.encrypt("x")
    get_settings.cache_clear()


def test_decrypt_with_wrong_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    from cryptography.fernet import Fernet

    from app.core.config import get_settings

    token = secret_crypto.encrypt("sk-secret-123")
    monkeypatch.setenv("AI_INTERIOR_CONFIG_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    with pytest.raises(Exception):
        secret_crypto.decrypt(token)
    get_settings.cache_clear()
```
Run: `uv run pytest tests/core/test_secret_crypto.py -q`
Expected: FAIL(ModuleNotFoundError: app.core.secret_crypto)。

- [x] **Step 2: 实现模块**

Create `apps/api/app/core/secret_crypto.py`:
```python
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _fernet() -> Fernet:
    key = get_settings().config_encryption_key
    if not key:
        raise RuntimeError(
            "AI_INTERIOR_CONFIG_ENCRYPTION_KEY is required to encrypt/decrypt config secrets"
        )
    return Fernet(key.encode())


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def is_encrypted(value: str) -> bool:
    try:
        _fernet().decrypt(value.encode())
        return True
    except InvalidToken:
        return False
```
Run: 同上测试。Expected: PASS(4 passed)。

- [x] **Step 3: Commit**
```bash
git add apps/api/app/core/secret_crypto.py apps/api/tests/core/test_secret_crypto.py
git commit -m "feat(config): Fernet secret encrypt/decrypt helper"
```

---

## Task A3: 注册表加 `wechat` 组 + 万相超时字段

**Files:**
- Modify: `apps/api/app/core/runtime_config.py:31-49`(`MANAGED_CONFIG`)
- Test: `apps/api/tests/core/test_runtime_config.py`

- [x] **Step 1: 写失败测试**

在 `apps/api/tests/core/test_runtime_config.py` 追加:
```python
def test_registry_has_wechat_group_with_secret_app_secret() -> None:
    fields = {f.name: f for f in MANAGED_CONFIG["wechat"]}
    assert set(fields) == {
        "wechat_app_id",
        "wechat_app_secret",
        "wechat_subscribe_template_render_done",
    }
    assert fields["wechat_app_secret"].secret is True
    assert fields["wechat_app_id"].secret is False
```
Run: `uv run pytest tests/core/test_runtime_config.py::test_registry_has_wechat_group_with_secret_app_secret -q`
Expected: FAIL(KeyError: 'wechat')。

- [x] **Step 2: 实现**

在 `apps/api/app/core/runtime_config.py` 的 `ai_providers` 列表里 `wanxiang_image_size` 之后加:
```python
        ManagedField("wanxiang_request_timeout_seconds"),
```
在 `MANAGED_CONFIG` 末尾(`kujiale` 组之后)加:
```python
    "wechat": [
        ManagedField("wechat_app_id"),
        ManagedField("wechat_app_secret", secret=True),
        ManagedField("wechat_subscribe_template_render_done"),
    ],
```
Run: `uv run pytest tests/core/test_runtime_config.py -q`
Expected: PASS(含既有 `test_registry_fields_all_exist_on_settings` 校验新字段存在于 Settings)。

- [x] **Step 3: Commit**
```bash
git add apps/api/app/core/runtime_config.py apps/api/tests/core/test_runtime_config.py
git commit -m "feat(config): register wechat group + wanxiang timeout in config registry"
```

---

## Task A4: 解析器解密密钥字段

**Files:**
- Modify: `apps/api/app/core/runtime_config.py`(`_load_overrides` + 顶部 import)
- Test: `apps/api/tests/core/test_runtime_config.py`

- [x] **Step 1: 写失败测试**
```python
def test_secret_stored_as_ciphertext_is_decrypted() -> None:
    from app.core import secret_crypto

    token = secret_crypto.encrypt("sk-real-wanxiang")
    rows = [_FakeRow("ai_providers", {"wanxiang_api_key": token})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-dec")
    assert cfg.wanxiang_api_key == "sk-real-wanxiang"


def test_undecryptable_secret_degrades_to_default() -> None:
    rows = [_FakeRow("ai_providers", {"wanxiang_api_key": "not-a-valid-token"})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-bad")
    assert cfg.wanxiang_api_key is None  # 跳过损坏密钥 → 回退默认
```
Run: `uv run pytest tests/core/test_runtime_config.py -k "ciphertext or undecryptable" -q`
Expected: FAIL(`wanxiang_api_key` 等于密文,而非解密值)。

- [x] **Step 2: 实现**

在 `apps/api/app/core/runtime_config.py` 顶部 import 区加:
```python
from app.core import secret_crypto
from app.core.logging import log_event
```
将 `_load_overrides` 内层循环改为:
```python
        for field in fields:
            key = field.stored_key or field.name
            raw = stored.get(key)
            if raw is None:
                continue
            if field.secret:
                try:
                    overrides[field.name] = secret_crypto.decrypt(raw)
                except Exception:
                    log_event("config.secret.decrypt_failed", field=field.name)
                    continue
            else:
                overrides[field.name] = raw
```
Run: 同上测试 + `uv run pytest tests/core/test_runtime_config.py -q`
Expected: 全绿(注意:既有 `test_stored_key_bridges_secret_to_settings_field` 现在喂的是明文,会因 decrypt 失败而被跳过 → 需更新,见 Step 3)。

- [x] **Step 3: 更新既有 stored_key 测试为密文**

`test_stored_key_bridges_secret_to_settings_field` 与 `test_secret_override_passes_through_for_runtime` 当前把密钥写成明文。改为用密文:
```python
def test_stored_key_bridges_secret_to_settings_field() -> None:
    from app.core import secret_crypto

    rows = [
        _FakeRow("ai_providers", {"api_key": secret_crypto.encrypt("sk-openai")}),
        _FakeRow("kujiale", {
            "app_key": secret_crypto.encrypt("ak-1"),
            "app_secret": secret_crypto.encrypt("as-1"),
        }),
    ]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-bridge")
    assert cfg.openai_api_key == "sk-openai"
    assert cfg.kujiale_app_key == "ak-1"
    assert cfg.kujiale_app_secret == "as-1"
```
同理把 `test_secret_override_passes_through_for_runtime` 里的 `"wanxiang_api_key": "sk-x"` 改为 `secret_crypto.encrypt("sk-x")`。
Run: `uv run pytest tests/core/test_runtime_config.py -q`
Expected: 全绿。

- [x] **Step 4: Commit**
```bash
git add apps/api/app/core/runtime_config.py apps/api/tests/core/test_runtime_config.py
git commit -m "feat(config): resolver decrypts secret fields (degrades safely on failure)"
```

---

## Task A5: 后台 PATCH 写时加密既有密钥

**Files:**
- Modify: `apps/api/app/domains/admin/router.py`(ai_providers PATCH 的 `api_key`、kujiale PATCH 的 `app_key`/`app_secret` + import)
- Test: `apps/api/tests/api/test_admin_config_routes.py`

- [x] **Step 1: 写失败测试(存储值应为密文)**
```python
def test_update_ai_provider_config_stores_api_key_as_ciphertext(
    ctx: AdminConfigRouteContext,
) -> None:
    from app.core import secret_crypto
    from app.core.tenancy import DEFAULT_TENANT_ID
    from app.db import models as db_models

    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"api_key": "sk-plain-openai"},
    )
    with ctx.session_factory() as session:
        row = session.query(db_models.AdminConfig).filter_by(
            tenant_id=DEFAULT_TENANT_ID, key="ai_providers"
        ).one()
    stored = row.value_json["api_key"]
    assert stored != "sk-plain-openai"
    assert secret_crypto.decrypt(stored) == "sk-plain-openai"
```
Run: `uv run pytest tests/api/test_admin_config_routes.py -k ciphertext -q`
Expected: FAIL(存储为明文)。

- [x] **Step 2: 实现 — 加密写入**

在 `apps/api/app/domains/admin/router.py` import 区加:
```python
from app.core import secret_crypto
```
ai_providers PATCH 中:
```python
    if body.api_key is not None and body.api_key != "":
        patch["api_key"] = secret_crypto.encrypt(body.api_key)
```
kujiale PATCH 中:
```python
    if body.app_key is not None and body.app_key != "":
        patch["app_key"] = secret_crypto.encrypt(body.app_key)
    if body.app_secret is not None and body.app_secret != "":
        patch["app_secret"] = secret_crypto.encrypt(body.app_secret)
```
Run: `uv run pytest tests/api/test_admin_config_routes.py -q`
Expected: 全绿(既有 `test_update_ai_provider_config_takes_effect_in_effective_config` 仍通过:写时加密→解析器解密→`cfg.openai_api_key == "sk-admin-set"`;`*_configured` 掩码不受影响)。

- [x] **Step 3: Commit**
```bash
git add apps/api/app/domains/admin/router.py apps/api/tests/api/test_admin_config_routes.py
git commit -m "feat(config): encrypt admin-written secrets (openai/kujiale) at rest"
```

---

## Task A6: 启动种子 `config_seed.py`(从 env 捕获)

**Files:**
- Create: `apps/api/app/core/config_seed.py`
- Test: `apps/api/tests/core/test_config_seed.py`

- [x] **Step 1: 写失败测试**
```python
from app.core import secret_crypto
from app.core.config_seed import seed_effective_config_from_env
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models


def _session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db.base import Base

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _stored(session, key: str) -> dict:
    row = session.query(db_models.AdminConfig).filter_by(
        tenant_id=DEFAULT_TENANT_ID, key=key
    ).one_or_none()
    return row.value_json if row else {}


def test_seed_captures_non_default_secret_encrypted(monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setenv("AI_INTERIOR_WANXIANG_API_KEY", "sk-real-wx")
    get_settings.cache_clear()
    session = _session()
    seed_effective_config_from_env(session)
    stored = _stored(session, "ai_providers")
    assert "wanxiang_api_key" in stored
    assert secret_crypto.decrypt(stored["wanxiang_api_key"]) == "sk-real-wx"
    get_settings.cache_clear()


def test_seed_skips_default_values() -> None:
    session = _session()
    seed_effective_config_from_env(session)
    # openai_base_url 等于代码默认 → 不写库
    assert "openai_base_url" not in _stored(session, "ai_providers")


def test_seed_is_idempotent_and_preserves_existing(monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setenv("AI_INTERIOR_WANXIANG_API_KEY", "sk-real-wx")
    get_settings.cache_clear()
    session = _session()
    seed_effective_config_from_env(session)
    first = _stored(session, "ai_providers")["wanxiang_api_key"]
    seed_effective_config_from_env(session)
    second = _stored(session, "ai_providers")["wanxiang_api_key"]
    assert first == second  # 未重复加密/覆盖
    get_settings.cache_clear()


def test_seed_upgrades_legacy_plaintext_secret(monkeypatch) -> None:
    session = _session()
    session.add(db_models.AdminConfig(
        id="legacy", tenant_id=DEFAULT_TENANT_ID, key="ai_providers",
        value_json={"api_key": "sk-legacy-plain"},
    ))
    session.commit()
    seed_effective_config_from_env(session)
    stored = _stored(session, "ai_providers")["api_key"]
    assert stored != "sk-legacy-plain"
    assert secret_crypto.decrypt(stored) == "sk-legacy-plain"
```
Run: `uv run pytest tests/core/test_config_seed.py -q`
Expected: FAIL(ModuleNotFoundError)。

- [x] **Step 2: 实现**

Create `apps/api/app/core/config_seed.py`:
```python
import uuid

from sqlalchemy import select

from app.core import secret_crypto
from app.core.config import Settings, get_settings
from app.core.runtime_config import MANAGED_CONFIG
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models


def seed_effective_config_from_env(db, tenant_id: str = DEFAULT_TENANT_ID) -> None:
    """幂等:把非默认 env 值捕获进 admin_configs(密钥加密),并把遗留明文密钥升级为密文。"""
    settings = get_settings()
    rows = {
        r.key: r
        for r in db.scalars(
            select(db_models.AdminConfig).where(
                db_models.AdminConfig.tenant_id == tenant_id
            )
        ).all()
    }
    for group, fields in MANAGED_CONFIG.items():
        row = rows.get(group)
        value_json = dict(row.value_json) if row else {}
        changed = False
        for field in fields:
            key = field.stored_key or field.name
            if key in value_json:
                # 遗留明文密钥 → 升级为密文
                if field.secret and not _looks_encrypted(value_json[key]):
                    value_json[key] = secret_crypto.encrypt(value_json[key])
                    changed = True
                continue
            env_value = getattr(settings, field.name)
            default = Settings.model_fields[field.name].default
            if env_value is None or env_value == default:
                continue
            value_json[key] = (
                secret_crypto.encrypt(str(env_value)) if field.secret else env_value
            )
            changed = True
        if not changed:
            continue
        if row:
            row.value_json = value_json
        else:
            db.add(db_models.AdminConfig(
                id=str(uuid.uuid4()), tenant_id=tenant_id,
                key=group, value_json=value_json,
            ))
    db.commit()


def _looks_encrypted(value: str) -> bool:
    try:
        return secret_crypto.is_encrypted(value)
    except Exception:
        return False
```
Run: `uv run pytest tests/core/test_config_seed.py -q`
Expected: PASS(4 passed)。

- [x] **Step 3: Commit**
```bash
git add apps/api/app/core/config_seed.py apps/api/tests/core/test_config_seed.py
git commit -m "feat(config): idempotent startup seed capturing non-default env into DB"
```

---

## Task A7: lifespan 接线种子

**Files:**
- Modify: `apps/api/app/main.py:27-35`

- [x] **Step 1: 接线**

在 `apps/api/app/main.py` 顶部 import 加:
```python
from app.core.config_seed import seed_effective_config_from_env
```
将 lifespan 改为:
```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    db = SessionLocal()
    try:
        seed_identity(db, environment=settings.environment)
        seed_effective_config_from_env(db)
    finally:
        db.close()
    yield
```

- [x] **Step 2: 全量回归(lifespan 不破坏现有启动)**

Run: `uv run pytest -q`
Expected: 全绿(`TestClient(app)` 单测不触发 lifespan;以 `with TestClient(app)` 形式的测试会触发种子且应无错)。

- [x] **Step 3: Commit**
```bash
git add apps/api/app/main.py
git commit -m "feat(config): run config seed on API startup (lifespan)"
```

**Phase A 出口检查:** `uv run pytest -q && uv run ruff check app tests` 全绿。

---

# Phase B — 后台覆盖 + UI + 来源透明

## Task B1: 后台 AI 面板补万相字段 + customized_fields

**Files:**
- Modify: `apps/api/app/domains/admin/schemas.py`(`AdminAiProviderConfig` + Update 请求)
- Modify: `apps/api/app/domains/admin/router.py`(`_AI_FIELDS`、`_build_ai_provider_response`、ai PATCH)
- Test: `apps/api/tests/api/test_admin_config_routes.py`

- [x] **Step 1: 写失败测试**
```python
def test_ai_provider_config_exposes_wanxiang_and_sources(
    ctx: AdminConfigRouteContext,
) -> None:
    resp = ctx.client.get("/api/v1/admin/config/ai-providers").json()
    assert resp["wanxiang_endpoint"] == "https://dashscope.aliyuncs.com"  # 默认
    assert resp["wanxiang_api_key_configured"] is False
    assert "wanxiang_model" not in resp["customized_fields"]

    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"wanxiang_model": "wan2.6-t2i", "wanxiang_api_key": "sk-wx"},
    )
    resp2 = ctx.client.get("/api/v1/admin/config/ai-providers").json()
    assert resp2["wanxiang_model"] == "wan2.6-t2i"
    assert resp2["wanxiang_api_key_configured"] is True
    assert "sk-wx" not in str(resp2)
    assert "wanxiang_model" in resp2["customized_fields"]


def test_ai_provider_wanxiang_key_takes_effect(ctx: AdminConfigRouteContext) -> None:
    from app.core.runtime_config import get_effective_config
    from app.core.tenancy import DEFAULT_TENANT_ID

    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"ai_render_provider": "wanxiang", "wanxiang_api_key": "sk-wx-eff"},
    )
    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.ai_render_provider == "wanxiang"
    assert cfg.wanxiang_api_key == "sk-wx-eff"
```
Run: `uv run pytest tests/api/test_admin_config_routes.py -k "wanxiang" -q`
Expected: FAIL。

- [x] **Step 2: 扩展 schema**

在 `apps/api/app/domains/admin/schemas.py` 的 `AdminAiProviderConfig` 加(`api_key_configured` 之后):
```python
    wanxiang_endpoint: str
    wanxiang_model: str
    wanxiang_image_size: str
    wanxiang_request_timeout_seconds: int
    wanxiang_api_key_configured: bool
    customized_fields: list[str]
```
在 `UpdateAdminAiProviderConfigRequest` 加:
```python
    wanxiang_endpoint: str | None = None
    wanxiang_model: str | None = None
    wanxiang_image_size: str | None = None
    wanxiang_request_timeout_seconds: int | None = None
    wanxiang_api_key: str | None = None
```

- [x] **Step 3: 扩展 router**

`_AI_FIELDS` 加 `"wanxiang_endpoint"`、`"wanxiang_model"`、`"wanxiang_image_size"`、`"wanxiang_request_timeout_seconds"`、`"wanxiang_api_key"`。

`_build_ai_provider_response(stored, settings)` 加(沿用 stored-or-settings 模式;`customized_fields` 取 `stored` 中实际出现的 Settings 字段名):
```python
        wanxiang_endpoint=(
            stored.get("wanxiang_endpoint", settings.wanxiang_endpoint)
            if stored else settings.wanxiang_endpoint
        ),
        wanxiang_model=(
            stored.get("wanxiang_model", settings.wanxiang_model)
            if stored else settings.wanxiang_model
        ),
        wanxiang_image_size=(
            stored.get("wanxiang_image_size", settings.wanxiang_image_size)
            if stored else settings.wanxiang_image_size
        ),
        wanxiang_request_timeout_seconds=(
            int(stored.get("wanxiang_request_timeout_seconds",
                           int(settings.wanxiang_request_timeout_seconds)))
            if stored else int(settings.wanxiang_request_timeout_seconds)
        ),
        wanxiang_api_key_configured=(
            bool(stored.get("wanxiang_api_key")) if stored else bool(settings.wanxiang_api_key)
        ),
        customized_fields=_customized_ai_fields(stored),
```
在 router 顶部加辅助函数(stored 键 → Settings 字段名;复用注册表的 stored_key 映射):
```python
_AI_STORED_TO_FIELD = {"api_key": "openai_api_key"}


def _customized_ai_fields(stored: dict | None) -> list[str]:
    if not stored:
        return []
    return [_AI_STORED_TO_FIELD.get(k, k) for k in stored]
```
ai PATCH 加(加密万相密钥):
```python
    if body.wanxiang_endpoint is not None:
        patch["wanxiang_endpoint"] = body.wanxiang_endpoint
    if body.wanxiang_model is not None:
        patch["wanxiang_model"] = body.wanxiang_model
    if body.wanxiang_image_size is not None:
        patch["wanxiang_image_size"] = body.wanxiang_image_size
    if body.wanxiang_request_timeout_seconds is not None:
        patch["wanxiang_request_timeout_seconds"] = body.wanxiang_request_timeout_seconds
    if body.wanxiang_api_key is not None and body.wanxiang_api_key != "":
        patch["wanxiang_api_key"] = secret_crypto.encrypt(body.wanxiang_api_key)
```
Run: `uv run pytest tests/api/test_admin_config_routes.py -q`
Expected: 全绿。

- [x] **Step 4: Commit**
```bash
git add apps/api/app/domains/admin/schemas.py apps/api/app/domains/admin/router.py apps/api/tests/api/test_admin_config_routes.py
git commit -m "feat(config): admin AI panel manages wanxiang fields + customized_fields"
```

---

## Task B2: 新增后台 wechat 端点

**Files:**
- Modify: `apps/api/app/domains/admin/schemas.py`
- Modify: `apps/api/app/domains/admin/router.py`(新 GET/PATCH + `_build_wechat_response`)
- Test: `apps/api/tests/api/test_admin_config_routes.py`

- [x] **Step 1: 写失败测试**
```python
def test_wechat_config_get_patch_and_masking(ctx: AdminConfigRouteContext) -> None:
    from app.core.runtime_config import get_effective_config
    from app.core.tenancy import DEFAULT_TENANT_ID

    base = ctx.client.get("/api/v1/admin/config/wechat").json()
    assert base["app_secret_configured"] is False
    assert base["customized_fields"] == []

    resp = ctx.client.patch(
        "/api/v1/admin/config/wechat",
        json={"wechat_app_id": "wx-123", "wechat_app_secret": "sec-xyz"},
    )
    assert resp.status_code == 200
    got = ctx.client.get("/api/v1/admin/config/wechat").json()
    assert got["wechat_app_id"] == "wx-123"
    assert got["app_secret_configured"] is True
    assert "sec-xyz" not in str(got)

    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.wechat_app_id == "wx-123"
    assert cfg.wechat_app_secret == "sec-xyz"
```
Run: `uv run pytest tests/api/test_admin_config_routes.py -k wechat -q`
Expected: FAIL(404)。

- [x] **Step 2: schema**

`apps/api/app/domains/admin/schemas.py` 加:
```python
class AdminWechatConfig(BaseModel):
    wechat_app_id: str | None
    wechat_subscribe_template_render_done: str | None
    app_secret_configured: bool
    customized_fields: list[str]


class UpdateAdminWechatConfigRequest(BaseModel):
    wechat_app_id: str | None = None
    wechat_app_secret: str | None = None
    wechat_subscribe_template_render_done: str | None = None
```

- [x] **Step 3: router(镜像 kujiale 结构)**

import 增加 `AdminWechatConfig, UpdateAdminWechatConfigRequest`。新增:
```python
def _build_wechat_response(stored: dict | None, settings: Settings) -> AdminWechatConfig:
    return AdminWechatConfig(
        wechat_app_id=(
            stored.get("wechat_app_id", settings.wechat_app_id)
            if stored else settings.wechat_app_id
        ),
        wechat_subscribe_template_render_done=(
            stored.get("wechat_subscribe_template_render_done",
                       settings.wechat_subscribe_template_render_done)
            if stored else settings.wechat_subscribe_template_render_done
        ),
        app_secret_configured=(
            bool(stored.get("wechat_app_secret")) if stored else bool(settings.wechat_app_secret)
        ),
        customized_fields=list(stored.keys()) if stored else [],
    )


@router.get("/api/v1/admin/config/wechat", response_model=AdminWechatConfig)
def get_wechat_config(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
) -> AdminWechatConfig:
    stored = _get_stored_config(db, subject.tenant_id, "wechat")
    return _build_wechat_response(stored, settings)


@router.patch("/api/v1/admin/config/wechat", response_model=AdminWechatConfig)
def update_wechat_config(
    body: UpdateAdminWechatConfigRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
) -> AdminWechatConfig:
    patch: dict = {}
    if body.wechat_app_id is not None:
        patch["wechat_app_id"] = body.wechat_app_id
    if body.wechat_subscribe_template_render_done is not None:
        patch["wechat_subscribe_template_render_done"] = (
            body.wechat_subscribe_template_render_done
        )
    if body.wechat_app_secret is not None and body.wechat_app_secret != "":
        patch["wechat_app_secret"] = secret_crypto.encrypt(body.wechat_app_secret)
    if patch:
        _upsert_config(db, subject.tenant_id, "wechat", patch, subject.identity_user_id)
        invalidate_cache(subject.tenant_id)
    stored = _get_stored_config(db, subject.tenant_id, "wechat")
    return _build_wechat_response(stored, settings)
```
注:此处 `customized_fields` 直接用 `stored.keys()`,因 wechat 组无 stored_key 改名。
Run: `uv run pytest tests/api/test_admin_config_routes.py -q`
Expected: 全绿。

- [x] **Step 4: Commit**
```bash
git add apps/api/app/domains/admin/schemas.py apps/api/app/domains/admin/router.py apps/api/tests/api/test_admin_config_routes.py
git commit -m "feat(config): admin wechat config endpoints (app_id/secret/template, masked)"
```

---

## Task B3: 其余分组补 customized_fields

**Files:**
- Modify: `apps/api/app/domains/admin/schemas.py`(`AdminQuotaConfig`、`AdminRenderingConfig`、`AdminFeatureFlagsConfig`、`AdminKujialeConfig`)
- Modify: `apps/api/app/domains/admin/router.py`(对应 GET 构造)
- Test: `apps/api/tests/api/test_admin_config_routes.py`

- [x] **Step 1: 写失败测试**
```python
def test_quota_config_reports_customized_fields(ctx: AdminConfigRouteContext) -> None:
    base = ctx.client.get("/api/v1/admin/config/quota").json()
    assert base["customized_fields"] == []
    ctx.client.patch("/api/v1/admin/config/quota", json={"daily_free_quota": 5})
    got = ctx.client.get("/api/v1/admin/config/quota").json()
    assert got["customized_fields"] == ["daily_free_quota"]
```
Run: `uv run pytest tests/api/test_admin_config_routes.py -k customized_fields -q`
Expected: FAIL。

- [x] **Step 2: 实现**

四个响应模型各加 `customized_fields: list[str]`。在对应 GET 构造里加 `customized_fields=list(stored.keys()) if stored else []`。kujiale 的 `_build_kujiale_response` 同样加该参数(`stored.keys()`,含 `app_key`/`app_secret` 等 stored 键名,UI 仅用于"已自定义"判定,可接受)。
对 quota PATCH(无 `_build_*` 辅助、直接构造 `AdminQuotaConfig`)的返回也补 `customized_fields`(从 `_get_stored_config` 取)。
Run: `uv run pytest tests/api/test_admin_config_routes.py -q`
Expected: 全绿。

- [x] **Step 3: Commit**
```bash
git add apps/api/app/domains/admin/schemas.py apps/api/app/domains/admin/router.py apps/api/tests/api/test_admin_config_routes.py
git commit -m "feat(config): expose customized_fields on all admin config GETs"
```

---

## Task B4: admin-web client.ts 接口

**Files:**
- Modify: `apps/admin-web/src/api/client.ts`

- [x] **Step 1: 改接口 + 加 wechat API**

`AdminAiProviderConfig` 加:
```ts
  wanxiang_endpoint: string;
  wanxiang_model: string;
  wanxiang_image_size: string;
  wanxiang_request_timeout_seconds: number;
  wanxiang_api_key_configured: boolean;
  customized_fields: string[];
```
`UpdateAdminAiProviderConfigRequest` 加 `wanxiang_endpoint?`、`wanxiang_model?`、`wanxiang_image_size?`、`wanxiang_request_timeout_seconds?`、`wanxiang_api_key?`。
其余四个 `Admin*Config` 接口各加 `customized_fields: string[];`。
新增:
```ts
export interface AdminWechatConfig { wechat_app_id: string | null; wechat_subscribe_template_render_done: string | null; app_secret_configured: boolean; customized_fields: string[]; }
export interface UpdateAdminWechatConfigRequest { wechat_app_id?: string; wechat_app_secret?: string; wechat_subscribe_template_render_done?: string; }
export function getAdminWechatConfig(): Promise<AdminWechatConfig> { return apiRequest({ method: "GET", path: "/api/v1/admin/config/wechat" }); }
export function updateAdminWechatConfig(body: UpdateAdminWechatConfigRequest): Promise<AdminWechatConfig> { return apiRequest({ body, method: "PATCH", path: "/api/v1/admin/config/wechat" }); }
```

- [x] **Step 2: 验证**

Run: `npm run typecheck:admin`
Expected: 通过(无类型错误)。

- [x] **Step 3: Commit**
```bash
git add apps/admin-web/src/api/client.ts
git commit -m "feat(config): admin-web client types for wanxiang + wechat + sources"
```

---

## Task B5: admin-web config 页面 — 万相区 + 微信面板 + 来源标签

**Files:**
- Modify: `apps/admin-web/src/views/config/index.vue`

- [x] **Step 1: 万相区(AI 面板内,provider 选择器之后)**

在 AI 面板 `<el-form>` 里、OpenAI 字段之前,把现有"密钥"标签明确为 **OpenAI 密钥**,并新增万相块:
```vue
            <el-divider content-position="left">万相 (wanxiang)</el-divider>
            <el-form-item label="万相密钥">
              <el-input v-model.trim="aiForm.wanxiangApiKeyInput" type="password" show-password autocomplete="new-password" placeholder="留空保持当前" />
              <el-tag size="small" :type="aiConfig?.wanxiang_api_key_configured ? 'success' : 'info'">{{ aiConfig?.wanxiang_api_key_configured ? '已配置' : '未配置' }}</el-tag>
            </el-form-item>
            <el-form-item label="万相 Endpoint"><el-input v-model.trim="aiForm.wanxiang_endpoint" /></el-form-item>
            <el-form-item label="万相模型"><el-input v-model.trim="aiForm.wanxiang_model" /></el-form-item>
            <el-form-item label="万相图像尺寸"><el-input v-model.trim="aiForm.wanxiang_image_size" /></el-form-item>
            <el-form-item label="万相超时(秒)"><el-input-number v-model="aiForm.wanxiang_request_timeout_seconds" :min="1" :max="600" controls-position="right" /></el-form-item>
```
`aiForm` reactive 加初值:`wanxiangApiKeyInput: "", wanxiang_endpoint: "", wanxiang_model: "", wanxiang_image_size: "", wanxiang_request_timeout_seconds: 300`。
`loadAi()` 里加:`aiForm.wanxiang_endpoint = c.wanxiang_endpoint; aiForm.wanxiang_model = c.wanxiang_model; aiForm.wanxiang_image_size = c.wanxiang_image_size; aiForm.wanxiang_request_timeout_seconds = c.wanxiang_request_timeout_seconds; aiForm.wanxiangApiKeyInput = "";`
`saveAi()` 的 body 加万相字段,密钥仅在非空时带上:
```ts
    wanxiang_endpoint: aiForm.wanxiang_endpoint,
    wanxiang_model: aiForm.wanxiang_model,
    wanxiang_image_size: aiForm.wanxiang_image_size,
    wanxiang_request_timeout_seconds: aiForm.wanxiang_request_timeout_seconds,
    ...(aiForm.wanxiangApiKeyInput ? { wanxiang_api_key: aiForm.wanxiangApiKeyInput } : {}),
```

- [x] **Step 2: 微信面板(新增导航项)**

在导航 `navItems` 加 `{ key: "wechat", label: "微信" }`;新增对应 `<div v-if="activeNav === 'wechat'" ...>` 面板,字段 app_id / app_secret(password,带"已配置"标签)/ 订阅模板 id,配 `wechatForm` reactive + `loadWechat()` + `saveWechat()`(参照 `loadAi`/`saveAi`,密钥空则不传;保存前 `ElMessageBox.confirm`)。

- [x] **Step 3: 来源标签(可复用小组件/内联)**

为每个已加载配置面板的字段加一个轻量标签:当字段名在 `xxxConfig.customized_fields` 中显示 `<el-tag size="small">已自定义</el-tag>`,否则 `<el-tag size="small" type="info">默认</el-tag>`。可在各 `el-form-item` 的 label 槽内联实现。

- [x] **Step 4: 验证**

Run: `npm run typecheck:admin && npm run lint:admin`
Expected: 均通过。

- [x] **Step 5: Commit**
```bash
git add apps/admin-web/src/views/config/index.vue
git commit -m "feat(config): admin-web wanxiang section + wechat panel + source tags"
```

---

## Task B6(可选): 字段"重置为默认"

**Files:**
- Modify: `apps/api/app/domains/admin/router.py`(新增通用 reset 端点)
- Modify: `apps/admin-web/src/api/client.ts`、`apps/admin-web/src/views/config/index.vue`
- Test: `apps/api/tests/api/test_admin_config_routes.py`

- [x] **Step 1: 写失败测试**
```python
def test_reset_field_removes_customization(ctx: AdminConfigRouteContext) -> None:
    ctx.client.patch("/api/v1/admin/config/quota", json={"daily_free_quota": 5})
    resp = ctx.client.post(
        "/api/v1/admin/config/quota/reset", json={"fields": ["daily_free_quota"]}
    )
    assert resp.status_code == 200
    got = ctx.client.get("/api/v1/admin/config/quota").json()
    assert got["daily_free_quota"] == 1  # 回到代码默认
    assert got["customized_fields"] == []
```
Run: `uv run pytest tests/api/test_admin_config_routes.py -k reset -q` → FAIL。

- [x] **Step 2: 实现通用 reset**

加 schema `class ResetConfigFieldsRequest(BaseModel): fields: list[str]`,并新增端点(注册表反查 stored_key):
```python
_FIELD_TO_STORED = {"openai_api_key": "api_key", "kujiale_app_key": "app_key",
                    "kujiale_app_secret": "app_secret"}


@router.post("/api/v1/admin/config/{group}/reset")
def reset_config_fields(
    group: str,
    body: ResetConfigFieldsRequest,
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
) -> dict:
    if group not in MANAGED_CONFIG:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    stored = _get_stored_config(db, subject.tenant_id, group)
    if stored:
        for f in body.fields:
            stored.pop(_FIELD_TO_STORED.get(f, f), None)
        _upsert_config(db, subject.tenant_id, group, stored, subject.identity_user_id, replace=True)
        invalidate_cache(subject.tenant_id)
    return {"ok": True}
```
注:`_upsert_config` 需支持 `replace=True`(整行替换而非合并,以真正删键);为其加该参数,默认 `False` 保持现有合并语义。
Run: `uv run pytest tests/api/test_admin_config_routes.py -q` → 全绿。

- [x] **Step 3: 前端 reset 按钮**

`client.ts` 加 `resetAdminConfigFields(group, fields)`;UI 在"已自定义"标签旁加"重置"小链接,调用后重载该面板。
Run: `npm run typecheck:admin && npm run lint:admin` → 通过。

- [x] **Step 4: Commit**
```bash
git add apps/api/app/domains/admin/ apps/admin-web/src/ apps/api/tests/api/test_admin_config_routes.py
git commit -m "feat(config): reset-to-default per field (admin)"
```

**Phase B 出口检查:** `uv run pytest -q && uv run ruff check app tests && npm run typecheck:admin && npm run lint:admin` 全绿。**到此后台已能管理全部运营配置。**

---

# Phase C — 清理 env / compose / deploy / 文档(在 A+B 验证通过后做)

## Task C1: 清理开发与示例 env + 加主密钥

**Files:**
- Modify: `apps/api/.env`(本地,gitignored)、`.env.example`

- [x] **Step 1: 删业务行、加引导主密钥**

从 `apps/api/.env` 与 `.env.example` 删除业务变量(`AI_INTERIOR_AI_RENDER_PROVIDER`、`AI_INTERIOR_WANXIANG_*`、`AI_INTERIOR_OPENAI_*`、`AI_INTERIOR_KUJIALE_*`、`AI_INTERIOR_WECHAT_*`、`AI_INTERIOR_DAILY_FREE_QUOTA`、`AI_INTERIOR_RENDER_JOB_EXPIRE*`);新增:
```
AI_INTERIOR_CONFIG_ENCRYPTION_KEY=1NGH5xCBC_U44d8aKu1fh-2i5ODCeU2JCPKQNCTyaVI=
```
(`.env.example` 用占位 + 生成命令注释:`# python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"`)

- [x] **Step 2: 验证应用仍可启动 + 测试绿**

Run: `uv run pytest -q`
Expected: 全绿(测试 env 由 conftest 控制,不受 .env 影响)。
手动 smoke:`uv run uvicorn app.main:app --port 8011` 启动无误后 Ctrl-C。

- [x] **Step 3: Commit**
```bash
git add .env.example
git commit -m "chore(config): drop business vars from dev env; add CONFIG_ENCRYPTION_KEY bootstrap"
```
(注:`apps/api/.env` 为 gitignored,只改不提交。)

---

## Task C2: 清理生产 compose + 模板

**Files:**
- Modify: `infra/docker/docker-compose.prod.yml`
- Modify: `infra/docker/.env.production.example`

- [x] **Step 1: 删业务注入、加主密钥**

从 `docker-compose.prod.yml` 的共享锚点块删除 `AI_INTERIOR_AI_RENDER_PROVIDER`、`AI_INTERIOR_WANXIANG_*`、`AI_INTERIOR_OPENAI_*`、`AI_INTERIOR_KUJIALE_MODE`;从 api/worker 的 `environment` 块删除 `AI_INTERIOR_WECHAT_*`(保留 `AI_INTERIOR_WECHAT_SUBSCRIBE_MESSAGE_ENABLED`?—— 否,该开关也归后台;一并删除)。在锚点块加:
```yaml
  AI_INTERIOR_CONFIG_ENCRYPTION_KEY: ${CONFIG_ENCRYPTION_KEY}
```
`.env.production.example`:删除 WeChat / AI Rendering / Kujiale 段(30-46 行),在 Security 段加:
```
CONFIG_ENCRYPTION_KEY=        # python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

- [x] **Step 2: 验证 compose 解析**

Run: `cd infra/docker && docker compose -f docker-compose.prod.yml config >/dev/null && echo OK`
Expected: `OK`(YAML 与变量替换合法)。

- [x] **Step 3: Commit**
```bash
git add infra/docker/docker-compose.prod.yml infra/docker/.env.production.example
git commit -m "chore(config): prod compose carries bootstrap only + CONFIG_ENCRYPTION_KEY"
```

---

## Task C3: deploy.sh 不再写业务块 + 生成主密钥

**Files:**
- Modify: `scripts/deploy.sh`

- [x] **Step 1: 改生成逻辑**

在 `.env.production` 生成段:删除写入 `WECHAT_*`/`OPENAI_*`/`KUJIALE_MODE` 的行(~94-103);在 `JWT_SECRET` 旁加 `CONFIG_ENCRYPTION_KEY=$(python3 -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())")` 并写入文件;把"请手动填写"提示从列举 env 改为:`echo "  - 在后台「配置」页设置 AI 供应商 / 微信 / Kujiale(含密钥)"`。

- [x] **Step 2: 验证脚本语法**

Run: `bash -n scripts/deploy.sh && echo OK`
Expected: `OK`。

- [x] **Step 3: Commit**
```bash
git add scripts/deploy.sh
git commit -m "chore(config): deploy.sh generates CONFIG_ENCRYPTION_KEY, no business block"
```

---

## Task C4: 更新活文档

**Files:**
- Modify: `docs/runbooks/local-development.md`、`docs/setup/local.md`、`docs/runbooks/mvp-demo-script.md`

- [x] **Step 1: 改文档**

把"在 env 设置 AI/微信/Kujiale"的说明改为"在后台「配置」页设置";保留 `CONFIG_ENCRYPTION_KEY`、DB、对象存储等引导项说明,并加一句"业务配置(AI/微信/Kujiale/额度)统一在后台管理"。

- [x] **Step 2: Commit**
```bash
git add docs/runbooks/local-development.md docs/setup/local.md docs/runbooks/mvp-demo-script.md
git commit -m "docs: point business config at the admin UI (single source)"
```

---

## Task C5: 终验 + 收尾

- [x] **Step 1: 全量验证**
```bash
cd apps/api && uv run pytest -q && uv run ruff check app tests
cd ../.. && npm run typecheck:admin && npm run lint:admin
```
Expected: 全绿。

- [x] **Step 2: 迁移顺序提醒(写入 PR/收尾说明)**

在收尾说明中强调上线顺序(spec §9):先发 A+B(env 仍在)→ 启动种子捕获 → 后台验证(尤其万相 `*_configured`)→ 再执行 C 删 env → 重新部署。`CONFIG_ENCRYPTION_KEY` 必须先于首启存在且备份。

- [x] **Step 3: finishing-a-development-branch**

REQUIRED SUB-SKILL: `superpowers:finishing-a-development-branch`(验证测试 → 呈现 4 选项 → 执行;预期 squash/merge 回 main)。

---

## 自检(写计划后回看 spec)

- **覆盖:** spec §5.1→A1;§5.2→A2;§5.3→A3;§5.4→A4;§5.6 加密写→A5;§5.5→A6/A7;§5.6 万相/wechat/customized_fields→B1/B2/B3;§5.7→B4/B5;§12 reset→B6;§5.8→C1/C2/C3/C4;§9 迁移顺序→C5 Step2。无遗漏。
- **类型一致:** `customized_fields: list[str]` 跨 schema/前端一致;`secret_crypto.{encrypt,decrypt,is_encrypted}` 在 A2 定义、A4/A5/A6/B1/B2 复用;`seed_effective_config_from_env(db, tenant_id)` 在 A6 定义、A7 调用一致。
- **无占位符:** 各步含真实代码/命令/期望。
