# 管理端运行时配置 实现计划（方案 C）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

状态: 已完成

**Goal:** 让管理端可编辑的 5 组配置（quota/rendering/feature_flags/ai_providers/kujiale，含密钥）保存后在 ~30s 内对 API 与 worker 真正生效。

**Architecture:** 新增"配置注册表 + 有效配置解析器"`get_effective_config(db) -> Settings`（env `Settings` 经 `model_copy` 叠加 `AdminConfig` 的 DB 覆盖，每进程 ~30s TTL 缓存，读 DB 失败回退 env）。运行时消费方改读解析器；后台 GET/PATCH 复用解析器 + 注册表校验。

**Tech Stack:** FastAPI、pydantic-settings、SQLAlchemy、现有 `AdminConfig` 表、Celery worker。

**Spec:** `docs/superpowers/specs/2026-06-17-admin-runtime-config-design.md`

**命令在 `apps/api/` 下：`uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest <path> -v`。ruff line-length=100。Postgres 需起：`docker compose -f infra/docker/docker-compose.local.yml up -d postgres`。**

**已知实现现实（写入计划，非偏离 spec）:**
- `consult_lead_enabled` / `render_retry_enabled` 当前**不是 Settings 字段、也无运行时消费方**（仅 admin 存储）→ 本计划给 `Settings` 补这两个布尔（默认 True），纳入注册表使其"可解析";但**不新增门控逻辑**（它们仍不 gate 任何行为，wiring 属后续）。
- `render_job_expiry_check_interval_seconds` 被 `celery_app.py` 在**启动期**读取设 beat 频率 → 改它需重启 beat 才生效（celery 限制）。该字段仍纳入解析器（用于 admin 显示/其它消费），但 beat 频率非实时。**此站点保持读 env**。
- `wechat_app_id/secret/subscribe_template` 不在 spec 的 5 组内 → 保持 env-only（仅 `wechat_subscribe_message_enabled` 经 feature_flags 可管）。worker 里这些字段经解析器**透传 env 值**即可。

---

## 文件结构
| 动作 | 文件 | 职责 |
|------|------|------|
| 新建 | `app/core/runtime_config.py` | 注册表 `MANAGED_CONFIG` + `get_effective_config(db)` + `invalidate_cache()` |
| 修改 | `app/core/config.py` | 补 `kujiale_app_key/secret`、`consult_lead_enabled`、`render_retry_enabled` |
| 修改 | `app/domains/quotas/router.py`、`rendering/router.py`、`users/service.py` | 额度改读解析器 |
| 修改 | `app/workers/tasks.py` | worker 用 `get_effective_config(db_session)` |
| 修改 | `app/domains/floorplans/router.py` | `get_kujiale_adapter` 用解析器 |
| 修改 | `app/domains/admin/router.py`、`schemas.py` | GET/PATCH 复用解析器 + 注册表校验 + 加 `ai_render_provider` |
| 修改 | `apps/admin-web/src/api/client.ts`、`src/views/config/index.vue` | provider 选择 + 类型 |
| 测试 | `tests/core/test_runtime_config.py` + 各消费/admin 测试更新 | |

---

## Stage 1 — 基础：Settings 字段 + 注册表 + 解析器

### Task 1: Settings 补字段

**Files:** Modify `app/core/config.py`

- [x] **Step 1: 加字段** — 在 `kujiale_mode: Literal["mock", "real"] = "mock"` 之后加：
```python
    kujiale_app_key: str | None = None
    kujiale_app_secret: str | None = None
```
在 `wechat_subscribe_template_render_done: str | None = None` 之后加：
```python
    consult_lead_enabled: bool = True
    render_retry_enabled: bool = True
```
- [x] **Step 2: 验证导入** — Run: `uv run --directory /Users/max/projects/wangjia-sh/apps/api python -c "from app.core.config import Settings; s=Settings(); print(s.kujiale_app_key, s.consult_lead_enabled, s.render_retry_enabled)"`
  Expected: `None True True`
- [x] **Step 3: 提交**
```bash
cd /Users/max/projects/wangjia-sh && git add apps/api/app/core/config.py
git commit -m "feat(config): add kujiale keys + consult/retry flags to Settings"
```

### Task 2: 配置注册表 + 解析器

**Files:** Create `app/core/runtime_config.py`; Test `tests/core/test_runtime_config.py`

- [x] **Step 1: 写失败测试** — 创建 `apps/api/tests/core/test_runtime_config.py`：
```python
from app.core.runtime_config import (
    MANAGED_CONFIG,
    get_effective_config,
    invalidate_cache,
)


class _FakeRow:
    def __init__(self, key, value_json):
        self.key = key
        self.value_json = value_json


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeDB:
    def __init__(self, rows, raise_exc=False):
        self._rows = rows
        self._raise = raise_exc

    def scalars(self, _stmt):
        if self._raise:
            raise RuntimeError("db down")
        return _FakeScalars(self._rows)


def setup_function() -> None:
    invalidate_cache()


def test_no_overrides_returns_env_defaults() -> None:
    cfg = get_effective_config(_FakeDB([]), tenant_id="t-none")
    assert cfg.daily_free_quota == 1  # env default


def test_db_override_takes_effect() -> None:
    rows = [_FakeRow("quota", {"daily_free_quota": 9})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-quota")
    assert cfg.daily_free_quota == 9


def test_secret_override_passes_through_for_runtime() -> None:
    rows = [_FakeRow("ai_providers", {"ai_render_provider": "wanxiang", "wanxiang_api_key": "sk-x"})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-ai")
    assert cfg.ai_render_provider == "wanxiang"
    assert cfg.wanxiang_api_key == "sk-x"


def test_unmanaged_field_is_not_overridable() -> None:
    rows = [_FakeRow("quota", {"jwt_secret_key": "hacked"})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-unmanaged")
    assert cfg.jwt_secret_key != "hacked"  # not in registry → ignored


def test_db_error_falls_back_to_env() -> None:
    cfg = get_effective_config(_FakeDB([], raise_exc=True), tenant_id="t-err")
    assert cfg.daily_free_quota == 1


def test_registry_fields_all_exist_on_settings() -> None:
    from app.core.config import Settings
    s = Settings()
    for fields in MANAGED_CONFIG.values():
        for f in fields:
            assert hasattr(s, f.name), f.name
```

- [x] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/core/test_runtime_config.py -q`（模块不存在）

- [x] **Step 3: 实现** — 创建 `apps/api/app/core/runtime_config.py`：
```python
import time
from dataclasses import dataclass
from threading import Lock

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models


@dataclass(frozen=True)
class ManagedField:
    name: str  # 必须是 Settings 的属性名
    secret: bool = False


# admin group key（与 AdminConfig.key 一致） -> 该组可被 DB 覆盖的字段
MANAGED_CONFIG: dict[str, list[ManagedField]] = {
    "quota": [ManagedField("daily_free_quota")],
    "rendering": [
        ManagedField("render_job_expire_after_minutes"),
        ManagedField("render_job_expiry_check_interval_seconds"),
    ],
    "feature_flags": [
        ManagedField("consult_lead_enabled"),
        ManagedField("render_retry_enabled"),
        ManagedField("wechat_subscribe_message_enabled"),
    ],
    "ai_providers": [
        ManagedField("ai_render_provider"),
        ManagedField("openai_base_url"),
        ManagedField("openai_image_model"),
        ManagedField("openai_image_size"),
        ManagedField("openai_image_quality"),
        ManagedField("openai_image_output_format"),
        ManagedField("openai_request_timeout_seconds"),
        ManagedField("openai_api_key", secret=True),
        ManagedField("wanxiang_api_key", secret=True),
        ManagedField("wanxiang_endpoint"),
        ManagedField("wanxiang_model"),
        ManagedField("wanxiang_image_size"),
    ],
    "kujiale": [
        ManagedField("kujiale_mode"),
        ManagedField("kujiale_app_key", secret=True),
        ManagedField("kujiale_app_secret", secret=True),
    ],
}

_TTL_SECONDS = 30.0
_cache: dict[str, tuple[float, Settings]] = {}
_lock = Lock()


def _load_overrides(db, tenant_id: str) -> dict:
    rows = db.scalars(
        select(db_models.AdminConfig).where(db_models.AdminConfig.tenant_id == tenant_id)
    ).all()
    by_key = {row.key: (row.value_json or {}) for row in rows}
    overrides: dict = {}
    for group, fields in MANAGED_CONFIG.items():
        stored = by_key.get(group) or {}
        for field in fields:
            if stored.get(field.name) is not None:
                overrides[field.name] = stored[field.name]
    return overrides


def get_effective_config(db, tenant_id: str = DEFAULT_TENANT_ID) -> Settings:
    now = time.monotonic()
    with _lock:
        cached = _cache.get(tenant_id)
        if cached and now - cached[0] < _TTL_SECONDS:
            return cached[1]
    base = get_settings()
    try:
        overrides = _load_overrides(db, tenant_id)
    except Exception:
        return base  # DB 不可用 → 回退 env（不缓存，下次重试）
    effective = base.model_copy(update=overrides) if overrides else base
    with _lock:
        _cache[tenant_id] = (now, effective)
    return effective


def invalidate_cache(tenant_id: str | None = None) -> None:
    with _lock:
        if tenant_id is None:
            _cache.clear()
        else:
            _cache.pop(tenant_id, None)
```

- [x] **Step 4: 跑测试确认通过** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/core/test_runtime_config.py -q`
- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/core/runtime_config.py tests/core/test_runtime_config.py
cd /Users/max/projects/wangjia-sh && git add apps/api/app/core/runtime_config.py apps/api/tests/core/test_runtime_config.py
git commit -m "feat(config): config registry + effective-config resolver (env+DB, TTL, fallback)"
```

---

## Stage 2 — 消费方接入

> 通则：消费点把 `settings.X` 换成 `get_effective_config(db).X`（db：API 用已有 `db_session`，worker 用 `SessionLocal()` 已建的 `db_session`）。解析器返回的是 `Settings`，未管字段透传 env，读法不变。

### Task 3: 额度消费点（API ×2 + service ×1）

**Files:** Modify `app/domains/quotas/router.py`、`app/domains/rendering/router.py`、`app/domains/users/service.py`

- [x] **Step 1: quotas/router.py** — 把
```python
    settings: Annotated[Settings, Depends(get_settings)],
) -> QuotaService:
    return QuotaService(
        db_session=db_session,
        daily_limit=settings.daily_free_quota,
    )
```
改为（去掉 settings 依赖，用解析器）：
```python
) -> QuotaService:
    return QuotaService(
        db_session=db_session,
        daily_limit=get_effective_config(db_session).daily_free_quota,
    )
```
顶部加 `from app.core.runtime_config import get_effective_config`；若 `Settings`/`get_settings` 变为未使用则一并删导入（以 ruff 为准）。

- [x] **Step 2: rendering/router.py:41** — 同样把 `daily_limit=settings.daily_free_quota,` 改为 `daily_limit=get_effective_config(db_session).daily_free_quota,`（确认该函数有 `db_session` 依赖；无则加 `db_session: Annotated[Session, Depends(get_db_session)]`）。加 import。

- [x] **Step 3: users/service.py:54** — 把 `settings = get_settings()` + `settings.daily_free_quota` 改为 `cfg = get_effective_config(self.db_session)` + `cfg.daily_free_quota`。加 import。

- [x] **Step 4: 跑相关测试 + ruff** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/quotas tests/domains/rendering tests/domains/users -q` 然后 `uv run ruff check app/domains/quotas app/domains/rendering app/domains/users`

- [x] **Step 5: 提交**
```bash
cd /Users/max/projects/wangjia-sh && git add apps/api/app/domains/quotas apps/api/app/domains/rendering/router.py apps/api/app/domains/users/service.py
git commit -m "feat(config): quota consumers read effective config"
```

### Task 4: worker 消费点（额度/过期/订阅/AI provider）

**Files:** Modify `app/workers/tasks.py`

- [x] **Step 1: 在两个 `db_session = SessionLocal()` 的任务里，建 session 后取有效配置** — 在使用配置之前加 `cfg = get_effective_config(db_session)`，并把该任务内的 `settings.daily_free_quota`(:160)、`settings.render_job_expire_after_minutes`(:165)、`settings.wechat_subscribe_message_enabled`(:33 所在函数)、`settings.wechat_app_id/secret`(:39-40)、`build_ai_renderer(settings)`(:99) 中的 `settings` 改为 `cfg`。顶部加 `from app.core.runtime_config import get_effective_config`。

> 注意：`build_ai_renderer` 签名不变（它接收 Settings；`cfg` 就是 Settings）。`wechat_app_id/secret` 未在注册表 → `cfg` 透传 env 值，行为不变。

- [x] **Step 2: 跑 worker 测试 + ruff** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/workers -q` 然后 `uv run ruff check app/workers/tasks.py`
- [x] **Step 3: 提交**
```bash
cd /Users/max/projects/wangjia-sh && git add apps/api/app/workers/tasks.py
git commit -m "feat(config): render worker reads effective config"
```

### Task 5: 酷家乐工厂

**Files:** Modify `app/domains/floorplans/router.py`

- [x] **Step 1: get_kujiale_adapter 改用解析器** — 把
```python
def get_kujiale_adapter(settings: Annotated[Settings, Depends(get_settings)]) -> KujialeAdapter:
    if settings.kujiale_mode == "mock":
```
改为：
```python
def get_kujiale_adapter(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> KujialeAdapter:
    if get_effective_config(db_session).kujiale_mode == "mock":
```
加 import：`from app.core.runtime_config import get_effective_config`（`Session`/`get_db_session` 已在用）。
- [x] **Step 2: 跑 floorplans 测试 + ruff** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/api/test_colored_preview_route.py tests/domains -k floorplan -q` 然后 `uv run ruff check app/domains/floorplans/router.py`
- [x] **Step 3: 提交**
```bash
cd /Users/max/projects/wangjia-sh && git add apps/api/app/domains/floorplans/router.py
git commit -m "feat(config): kujiale adapter factory reads effective config"
```

---

## Stage 3 — 后台 GET/PATCH 复用解析器 + 加 provider

### Task 6: admin GET/PATCH 用解析器 + 注册表校验 + 加 ai_render_provider

**Files:** Modify `app/domains/admin/router.py`、`app/domains/admin/schemas.py`; Test `tests/...admin...`（按现有 admin 测试文件）

- [x] **Step 1: schemas.py** — 在 `AdminAiProviderConfig` 顶部加 `ai_render_provider: str`；在 `UpdateAdminAiProviderConfigRequest` 顶部加 `ai_render_provider: str | None = None`。

- [x] **Step 2: router.py GET 复用解析器** — 5 个 GET 配置端点里，把"手工 `stored.get(..., settings.x)`"统一改为先 `cfg = get_effective_config(db, subject.tenant_id)`，响应字段读 `cfg.x`；密钥字段保持 `*_configured = bool(cfg.x)`。顶部加 `from app.core.runtime_config import get_effective_config, invalidate_cache`。
  - `_build_ai_provider_response`：加 `ai_render_provider=cfg.ai_render_provider`（用 cfg 替代 settings/stored 合并）。
  - `_AI_FIELDS` 加 `"ai_render_provider"`。

- [x] **Step 3: router.py PATCH 校验 + 失效缓存** — 每个 PATCH：在 `_upsert_config(...)` 之后加 `invalidate_cache(subject.tenant_id)`。ai-providers 的 PATCH：`if body.ai_render_provider is not None:` 时校验 `body.ai_render_provider in ("openai", "wanxiang")`(否则 `raise HTTPException(422)`) 再 `patch["ai_render_provider"] = body.ai_render_provider`。

- [x] **Step 4: 测试** — 更新/新增 admin 配置测试：PATCH `ai_render_provider="wanxiang"` 后 GET 返回 wanxiang；PATCH 非法 provider → 422；PATCH quota 后 `get_effective_config` 反映新值（同进程，因 invalidate）。跑 `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests -k admin -q`。

- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/admin
cd /Users/max/projects/wangjia-sh && git add apps/api/app/domains/admin apps/api/tests
git commit -m "feat(config): admin GET/PATCH use effective config + validate; add ai_render_provider"
```

### Task 7: admin-web provider 选择

**Files:** Modify `apps/admin-web/src/api/client.ts`、`src/views/config/index.vue`

- [x] **Step 1: client.ts** — `AdminAiProviderConfig` 加 `ai_render_provider: string;`；`UpdateAdminAiProviderConfigRequest` 加 `ai_render_provider?: string;`。
- [x] **Step 2: config/index.vue** — AI 供应商表单加一项：
```html
            <el-form-item label="渲染供应商">
              <el-segmented v-model="aiForm.ai_render_provider" :options="['openai', 'wanxiang']" />
            </el-form-item>
```
`aiForm` reactive 默认加 `ai_render_provider: "openai" as string,`；`loadAi` 里加 `aiForm.ai_render_provider = c.ai_render_provider;`；`saveAi` body 加 `ai_render_provider: aiForm.ai_render_provider,`。
- [x] **Step 3: typecheck + 提交**
```bash
cd /Users/max/projects/wangjia-sh && npm run typecheck:admin
git add apps/admin-web/src/api/client.ts apps/admin-web/src/views/config/index.vue
git commit -m "feat(admin-web): AI provider (openai|wanxiang) selector"
```

---

## Stage 4 — 全量验证 + E2E

### Task 8: 验证

- [x] **Step 1: 全量 + ruff** — 起 Postgres 后 `cd apps/api && uv run pytest -q && uv run ruff check app tests`。Expected: 全过、ruff 干净。
- [x] **Step 2: admin-web typecheck + lint** — `cd /Users/max/projects/wangjia-sh && npm run typecheck:admin && npm run lint:admin`。
- [x] **Step 3: 真实 E2E（手动）** — 起本地后端 + 管理端;后台改 `ai_render_provider`/`daily_free_quota` 保存;~30s 内(或 API 立即,因 invalidate)新建渲染任务用新 provider、额度用新值。

## Self-Review 记录
- **Spec 覆盖**：注册表+解析器(§2/Task2)、5 组(MANAGED_CONFIG)、消费方(§3/Task3-5)、后台复用+校验+provider(§4/Task6-7)、Settings 补字段(§5/Task1)、容错回退(Task2 实现+测试)、密钥脱敏(Task6 *_configured)、TTL(Task2)。密钥 v1 不加密(spec §6,未做加密=符合)。
- **已知现实**已在计划顶部声明(2 个 flag 无消费/补字段;beat 间隔启动期;wechat 密钥 env-only)——非偏离,是落地说明。
- **类型一致**：`ManagedField{name,secret}`、`get_effective_config(db, tenant_id)->Settings`、`invalidate_cache(tenant_id=None)` 全计划一致;消费方一律 `get_effective_config(db).字段`。
- **无占位符**：核心(注册表/解析器)给全量代码;消费方给精确改法 + 站点行号;admin/admin-web 给字段级改动。
