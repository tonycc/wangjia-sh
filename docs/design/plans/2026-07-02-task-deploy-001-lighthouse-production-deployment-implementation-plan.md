# DEPLOY-001 轻量应用服务器规范化生产部署plans

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将当前依赖完整仓库、`latest` 镜像和启动时隐式迁移的单机部署，改造成使用不可变镜像、显式迁移、私有对象存储、可回滚发布与 COS 异机备份的轻量应用服务器生产闭环。

**Architecture:** 生产服务器只保存 `infra/production` 部署包、长期环境配置与当前发布版本，不保存完整源码。GitHub Actions 验证并构建 Git SHA 镜像，服务器通过 Compose 一次性 migration 服务、候选 release 文件、分层健康检查和冒烟测试完成发布；PostgreSQL 与 MinIO 由 systemd timer 定期备份至私有 COS。

**Tech Stack:** FastAPI、SQLAlchemy 2、Redis、boto3/S3、Docker Compose、Nginx、Bash、systemd、GitHub Actions、PostgreSQL 16、MinIO、腾讯云 COS。

---

任务编号: `DEPLOY-001`

任务名称: 轻量应用服务器规范化生产部署

状态: 已完成

任务级plans: 当前文档

关联设计: [轻量应用服务器规范化生产部署设计](../specs/2026-07-02-lighthouse-production-deployment-design.md)

## 涉及模块

- API 运行时健康检查与私有对象读取。
- API 容器入口与数据库迁移生命周期。
- `infra/production/` 生产 Compose、Nginx、环境模板和运维脚本。
- GitHub Actions 验证、构建、部署与冒烟流水线。
- PostgreSQL/MinIO 备份、恢复与 systemd timer。
- 首次部署、日常发布、回滚和 A→B 演进手册。

## 上下游影响

- 上游：GitHub Actions、GHCR、域名/DNS、腾讯云轻量应用服务器、COS Bucket 与 CAM 密钥。
- 下游：API、Admin Web、Celery Worker/Beat、PostgreSQL、Redis、MinIO、微信小程序调用的正式 API 域名。
- 不改变：业务 API request/response、数据库业务表结构、微信小程序发布机制、后台业务配置单一来源。

## 文件职责锁定

- `apps/../development/api-integration/app/core/readiness.py`：仅负责 PostgreSQL/Redis 就绪检查。
- `apps/../development/api-integration/app/core/storage.py`、`storage_s3.py`：定义并实现带凭据的对象读取接口。
- `apps/../development/api-integration/app/main.py`：暴露 `/healthz`、`/readyz` 与存储代理，不包含底层存储实现细节。
- `infra/production/docker-compose.yml`：唯一生产 Compose 入口。
- `infra/production/.env.production.example`：长期生产配置模板，不含镜像版本。
- `infra/production/scripts/prepare-host.sh`：由 root 一次性创建部署账号、目录、Nginx 和 systemd 主机配置。
- `infra/production/scripts/check-env.sh`：环境模板差异和必填项校验。
- `infra/production/scripts/bootstrap.sh`：首次服务器初始化与首次启动。
- `infra/production/scripts/deploy.sh`：候选版本发布、迁移、冒烟和提交 release。
- `infra/production/scripts/rollback.sh`：仅恢复上一应用镜像版本。
- `infra/production/scripts/smoke-test.sh`：HTTP/认证冒烟并注销会话。
- `infra/production/scripts/backup.sh`：生成并上传 PostgreSQL/MinIO 备份。
- `infra/production/scripts/restore.sh`：在新卷恢复数据库与对象。
- `infra/production/systemd/`：备份 service/timer 模板。
- `.github/workflows/deploy.yml`：验证、构建、上传部署包和远程发布。

### Task 1: 增加 API 就绪探针

状态: 已完成

**Files:**
- Create: `apps/../development/api-integration/app/core/readiness.py`
- Create: `apps/../development/api-integration/tests/core/test_readiness.py`
- Modify: `apps/../development/api-integration/app/main.py`
- Modify: `apps/../development/api-integration/tests/test_health.py`

- [x] **Step 1: 为依赖检查编写失败测试**

```python
# apps/../development/api-integration/tests/core/test_readiness.py
from app.core.readiness import check_readiness


class FakeResult:
    def scalar_one(self) -> int:
        return 1


class FakeSession:
    def __init__(self) -> None:
        self.sql: list[str] = []
        self.closed = False

    def execute(self, statement):
        self.sql.append(str(statement))
        return FakeResult()

    def close(self) -> None:
        self.closed = True


class FakeRedis:
    def __init__(self) -> None:
        self.ping_called = False

    def ping(self) -> bool:
        self.ping_called = True
        return True

    def close(self) -> None:
        pass


def test_check_readiness_checks_database_schema_and_redis() -> None:
    session = FakeSession()
    redis = FakeRedis()

    check_readiness(
        session_factory=lambda: session,
        redis_factory=lambda _url: redis,
        redis_url="redis://test/0",
    )

    assert any("identity_users" in sql for sql in session.sql)
    assert redis.ping_called is True
    assert session.closed is True
```

- [x] **Step 2: 运行测试并确认失败**

Run: `cd apps/api && uv run pytest tests/core/test_readiness.py -q`

Expected: FAIL，提示 `app.core.readiness` 不存在。

- [x] **Step 3: 实现最小就绪检查**

```python
# apps/../development/api-integration/app/core/readiness.py
from collections.abc import Callable
from typing import Any

from redis import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal


def check_readiness(
    *,
    session_factory: Callable[[], Any] = SessionLocal,
    redis_factory: Callable[[str], Any] = Redis.from_url,
    redis_url: str | None = None,
) -> None:
    session = session_factory()
    redis_client = redis_factory(redis_url or get_settings().redis_url)
    try:
        session.execute(text("SELECT 1 FROM identity_users LIMIT 1"))
        if redis_client.ping() is not True:
            raise RuntimeError("Redis ping failed")
    finally:
        session.close()
        redis_client.close()
```

在 `apps/../development/api-integration/app/main.py` 增加不进入 OpenAPI 的端点，并避免向客户端泄漏内部异常：

```python
from fastapi.responses import JSONResponse
from app.core.readiness import check_readiness

@app.get("/readyz", include_in_schema=False)
def readyz():
    try:
        check_readiness()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "not_ready"})
    return {"status": "ready", "service": "ai-interior-api"}
```

- [x] **Step 4: 增加 HTTP 成功/失败测试**

在 `apps/../development/api-integration/tests/test_health.py` 通过 `monkeypatch.setattr("app.main.check_readiness", ...)` 分别验证 `200 {"status":"ready"}` 与 `503 {"status":"not_ready"}`，并断言 `/openapi.json` 不包含 `/readyz`。

- [x] **Step 5: 运行受影响测试和 ruff**

Run: `cd apps/api && uv run pytest tests/test_health.py tests/core/test_readiness.py -q && uv run ruff check app/core/readiness.py app/main.py tests/test_health.py tests/core/test_readiness.py`

Expected: 所有测试 PASS，ruff 无错误。

- [x] **Step 6: 提交 Task 1**

```bash
git add apps/../development/api-integration/app/core/readiness.py apps/../development/api-integration/app/main.py apps/../development/api-integration/tests/core/test_readiness.py apps/../development/api-integration/tests/test_health.py
git commit -m "Add API readiness probe"
```

### Task 2: 使用 S3 凭据读取私有对象

状态: 已完成

**Files:**
- Modify: `apps/../development/api-integration/app/core/storage.py`
- Modify: `apps/../development/api-integration/app/core/storage_s3.py`
- Modify: `apps/../development/api-integration/app/main.py`
- Modify: `apps/../development/api-integration/tests/core/test_storage.py`
- Create: `apps/../development/api-integration/tests/../development/api-integration/test_storage_proxy.py`

- [x] **Step 1: 为 S3 私有读取编写失败测试**

在 `FakeS3Client` 增加 `get_object` 记录，并增加测试：

```python
class FakeStreamingBody:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.closed = False

    def iter_chunks(self, chunk_size: int = 65536):
        yield self.data

    def close(self) -> None:
        self.closed = True


# 在现有 FakeS3Client.__init__ 中增加：
# self.get_calls: list[dict] = []
# self.get_response: dict = {}
# 并添加方法：
def get_object(self, **kwargs):
    self.get_calls.append(kwargs)
    return self.get_response


def test_s3_storage_opens_private_object_with_credentials() -> None:
    client = FakeS3Client()
    client.get_response = {
        "Body": FakeStreamingBody(b"private-image"),
        "ContentType": "image/webp",
        "ContentLength": 13,
    }
    storage = S3Storage(
        bucket="ai-interior-test",
        region="us-east-1",
        endpoint_url="http://minio:9000",
        public_base_url=None,
        access_key_id="access",
        secret_access_key="secret",
        client=client,
    )

    opened = storage.open_object("renders/scene.webp")

    assert client.get_calls == [{"Bucket": "ai-interior-test", "Key": "renders/scene.webp"}]
    assert opened.content_type == "image/webp"
    assert b"".join(opened.body.iter_chunks()) == b"private-image"
```

- [x] **Step 2: 运行测试并确认失败**

Run: `cd apps/api && uv run pytest tests/core/test_storage.py::test_s3_storage_opens_private_object_with_credentials -q`

Expected: FAIL，提示 `S3Storage` 没有 `open_object`。

- [x] **Step 3: 增加统一读取契约**

在 `apps/../development/api-integration/app/core/storage.py` 增加：

```python
class StorageObjectNotFoundError(RuntimeError):
    pass


class StorageBackendError(RuntimeError):
    pass


@dataclass(frozen=True)
class StorageDownload:
    body: Any
    content_type: str
    content_length: int | None


class Storage(Protocol):
    def open_object(self, path: str) -> StorageDownload: ...
```

在 `S3Storage` 中实现：

```python
def open_object(self, path: str) -> StorageDownload:
    normalized_path = normalize_storage_path(path)
    response = self.client.get_object(Bucket=self.bucket, Key=normalized_path)
    return StorageDownload(
        body=response["Body"],
        content_type=response.get("ContentType") or "application/octet-stream",
        content_length=response.get("ContentLength"),
    )
```

- [x] **Step 4: 将存储代理改为服务端带凭据读取**

在 `apps/../development/api-integration/app/main.py` 删除匿名 MinIO URL 拼接和 `httpx.Client`，改为：

```python
storage = build_storage(settings)

try:
    opened = await anyio.to_thread.run_sync(storage.open_object, safe_path)
except StorageObjectNotFoundError:
    return Response(status_code=404)
except StorageBackendError:
    return Response(status_code=502)

def stream_body():
    try:
        yield from opened.body.iter_chunks(chunk_size=65536)
    finally:
        opened.body.close()
```

同时在 `storage.py` 定义 `StorageObjectNotFoundError`、`StorageBackendError`，在 `storage_s3.py` 捕获 `botocore.exceptions.ClientError`，将 `NoSuchKey`、`NoSuchBucket`、`404` 映射为前者，其他错误映射为后者。

- [x] **Step 5: 增加代理 200/404/502 测试**

`apps/../development/api-integration/tests/../development/api-integration/test_storage_proxy.py` 使用可注入的 fake storage，验证：

```python
assert client.get("/storage/renders/scene.webp").content == b"private-image"
assert client.get("/storage/missing.webp").status_code == 404
assert client.get("/storage/backend-error.webp").status_code == 502
assert client.get("/storage/../secret").status_code == 404
```

- [x] **Step 6: 运行存储测试和 ruff**

Run: `cd apps/api && uv run pytest tests/core/test_storage.py tests/../development/api-integration/test_storage_proxy.py -q && uv run ruff check app/core/storage.py app/core/storage_s3.py app/main.py tests/core/test_storage.py tests/../development/api-integration/test_storage_proxy.py`

Expected: 所有测试 PASS，代理不再发起匿名 HTTP 请求。

- [x] **Step 7: 提交 Task 2**

```bash
git add apps/../development/api-integration/app/core/storage.py apps/../development/api-integration/app/core/storage_s3.py apps/../development/api-integration/app/main.py apps/../development/api-integration/tests/core/test_storage.py apps/../development/api-integration/tests/../development/api-integration/test_storage_proxy.py
git commit -m "Proxy private storage objects with S3 credentials"
```

### Task 3: 建立生产 Compose 与显式 migration 生命周期

状态: 已完成

**Files:**
- Modify: `apps/../development/api-integration/entrypoint.sh`
- Create: `infra/production/docker-compose.yml`
- Create: `infra/production/.env.production.example`
- Create: `infra/production/.release.env.example`
- Create: `apps/../development/api-integration/tests/deployment/test_production_compose.py`

- [x] **Step 1: 编写生产工件结构测试**

```python
# apps/../development/api-integration/tests/deployment/test_production_compose.py
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
COMPOSE = ROOT / "infra/production/docker-compose.yml"


def test_production_compose_requires_immutable_images_and_migration_gate() -> None:
    source = COMPOSE.read_text(encoding="utf-8")
    assert "${API_IMAGE:?" in source
    assert "${ADMIN_WEB_IMAGE:?" in source
    assert "entrypoint: []" in source
    assert 'command: ["uv", "run", "alembic", "upgrade", "head"]' in source
    assert source.count("condition: service_completed_successfully") >= 3
    assert ":latest" not in source


def test_api_entrypoint_does_not_run_migrations() -> None:
    source = (ROOT / "apps/../development/api-integration/entrypoint.sh").read_text(encoding="utf-8")
    assert "alembic" not in source
    assert 'exec "$@"' in source
```

- [x] **Step 2: 运行测试并确认失败**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_compose.py -q`

Expected: FAIL，生产 Compose 尚不存在且 entrypoint 仍包含 Alembic。

- [x] **Step 3: 简化 API entrypoint**

```sh
#!/bin/sh
set -eu
exec "$@"
```

- [x] **Step 4: 创建生产 Compose**

Compose 必须包含 `postgres`、`redis`、`minio`、`migration`、`api`、`admin-web`、`celery-worker`、`celery-beat`；核心约束如下：

```yaml
x-api-runtime-env: &api-runtime-env
  AI_INTERIOR_ENVIRONMENT: production
  AI_INTERIOR_DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:?}:${POSTGRES_PASSWORD:?}@postgres:5432/${POSTGRES_DB:?}
  AI_INTERIOR_REDIS_URL: redis://redis:6379/0
  AI_INTERIOR_JWT_SECRET_KEY: ${JWT_SECRET_KEY:?}
  AI_INTERIOR_PHONE_HASH_SECRET: ${PHONE_HASH_SECRET:?}
  AI_INTERIOR_CONFIG_ENCRYPTION_KEY: ${CONFIG_ENCRYPTION_KEY:?}
  AI_INTERIOR_OBJECT_STORAGE_BUCKET: ${OBJECT_STORAGE_BUCKET:?}
  AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL: http://minio:9000
  AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL: ""
  AI_INTERIOR_OBJECT_STORAGE_REGION: ${OBJECT_STORAGE_REGION:-us-east-1}
  AI_INTERIOR_OBJECT_STORAGE_ACCESS_KEY_ID: ${MINIO_ROOT_USER:?}
  AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY: ${MINIO_ROOT_PASSWORD:?}
  AI_INTERIOR_PUBLIC_API_BASE_URL: ${PUBLIC_API_BASE_URL:?}

x-logging: &default-logging
  driver: json-file
  options:
    max-size: "10m"
    max-file: "5"

services:
  migration:
    image: ${API_IMAGE:?API_IMAGE is required}
    entrypoint: []
    command: ["uv", "run", "alembic", "upgrade", "head"]
    restart: "no"
    environment: *api-runtime-env
    depends_on:
      postgres:
        condition: service_healthy

  api:
    image: ${API_IMAGE:?API_IMAGE is required}
    environment:
      <<: *api-runtime-env
      AI_INTERIOR_CORS_ALLOWED_ORIGINS: ${CORS_ALLOWED_ORIGINS:?}
      AI_INTERIOR_ADMIN_LOCAL_USERNAME: ${ADMIN_LOCAL_USERNAME:-admin}
      AI_INTERIOR_ADMIN_LOCAL_PASSWORD: ${ADMIN_LOCAL_PASSWORD:?}
      WEB_CONCURRENCY: ${WEB_CONCURRENCY:-2}
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
      migration:
        condition: service_completed_successfully
    ports: ["127.0.0.1:${API_HOST_PORT:-8000}:8000"]
    restart: unless-stopped
    logging: *default-logging
```

Worker 与 Beat 使用同一个 `API_IMAGE` 和 `api-runtime-env`，并依赖 PostgreSQL、Redis、migration；Admin 使用 `${ADMIN_WEB_IMAGE:?}` 并通过 `${ADMIN_HOST_PORT:-8080}` 绑定本机。PostgreSQL、Redis、MinIO 使用命名卷；MinIO 通过 `${MINIO_API_HOST_PORT:-9000}`、`${MINIO_CONSOLE_HOST_PORT:-9001}` 仅绑定 `127.0.0.1`，便于隔离验收项目改用独立端口。

生产 Compose 同时包含一次性 `minio-init` 服务，等待 MinIO healthy 后以 `mc mb --ignore-existing` 幂等创建私有 `OBJECT_STORAGE_BUCKET`；API 与 Worker 依赖该服务成功退出，避免首次部署在 Bucket 尚不存在时接受对象写入。

- [x] **Step 5: 创建长期配置与 release 模板**

`.env.production.example` 包含 `ENV_SCHEMA_VERSION=1`、数据库/Redis/MinIO、安全密钥、域名、CORS、COS 备份、`BACKUP_SOURCE_ID`，以及 `API_HOST_PORT`、`ADMIN_HOST_PORT`、`MINIO_API_HOST_PORT`、`MINIO_CONSOLE_HOST_PORT`；`.release.env.example` 只包含：

```dotenv
API_IMAGE=ghcr.io/example/wangjia-sh-api:0123456789abcdef
ADMIN_WEB_IMAGE=ghcr.io/example/wangjia-sh-admin-web:0123456789abcdef
```

- [x] **Step 6: 验证 Compose 和测试**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_compose.py -q`

Run: `cd ../.. && docker compose --project-name wangjia-prod --file infra/production/docker-compose.yml --env-file infra/production/.env.production.example --env-file infra/production/.release.env.example config >/dev/null`

Expected: pytest PASS，Compose config 退出码为 0。

- [x] **Step 7: 提交 Task 3**

```bash
git add apps/../development/api-integration/entrypoint.sh apps/../development/api-integration/tests/deployment/test_production_compose.py infra/production/docker-compose.yml infra/production/.env.production.example infra/production/.release.env.example
git commit -m "Add production Compose migration lifecycle"
```

### Task 4: 增加生产 Nginx 私有对象缓存

状态: 已完成

**Files:**
- Create: `infra/production/nginx/default.conf`
- Extend: `apps/../development/api-integration/tests/deployment/test_production_compose.py`

- [x] **Step 1: 增加失败测试**

```python
def test_nginx_proxies_admin_api_readiness_and_cached_storage() -> None:
    source = (ROOT / "infra/production/nginx/default.conf").read_text(encoding="utf-8")
    assert "location /admin/" in source
    assert "location /../development/api-integration/" in source
    assert "location /storage/" in source
    assert "proxy_cache storage_cache" in source
    assert "location /readyz" in source
    assert "127.0.0.1:9000" not in source
```

- [x] **Step 2: 运行测试并确认失败**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_compose.py::test_nginx_proxies_admin_api_readiness_and_cached_storage -q`

Expected: FAIL，生产 Nginx 文件不存在。

- [x] **Step 3: 创建 Nginx 配置**

文件顶部定义：

```nginx
proxy_cache_path /var/cache/nginx/storage
  levels=1:2 keys_zone=storage_cache:10m max_size=1g inactive=24h use_temp_path=off;
```

`server` 中保留 `/admin/`、`/../development/api-integration/`、`/healthz`，增加 `/readyz`，并将 `/storage/` 代理到 `127.0.0.1:8000/storage/`：

```nginx
location /storage/ {
  proxy_pass http://127.0.0.1:8000/storage/;
  proxy_cache storage_cache;
  proxy_cache_valid 200 24h;
  proxy_cache_valid 404 1m;
  proxy_cache_lock on;
  add_header X-Cache-Status $upstream_cache_status always;
  proxy_read_timeout 120s;
}
```

删除 `/assets/` 对 MinIO 公共 Bucket 的直连。

- [x] **Step 4: 验证 Nginx 语法**

Run: `docker run --rm -v "$PWD/infra/production/nginx/default.conf:/etc/nginx/conf.d/default.conf:ro" nginx:alpine nginx -t`

Expected: `syntax is ok` 和 `test is successful`。

- [x] **Step 5: 提交 Task 4**

```bash
git add infra/production/nginx/default.conf apps/../development/api-integration/tests/deployment/test_production_compose.py
git commit -m "Add production Nginx storage cache"
```

### Task 5: 实现生产环境模板校验

状态: 已完成

**Files:**
- Create: `infra/production/scripts/check-env.sh`
- Create: `apps/../development/api-integration/tests/deployment/test_production_scripts.py`

- [x] **Step 1: 编写环境校验脚本测试**

测试通过 `subprocess.run` 创建临时 `.env.production`，覆盖：完整配置返回 0、缺少 `CONFIG_ENCRYPTION_KEY` 返回非 0、`ENV_SCHEMA_VERSION` 不一致返回非 0、旧变量仅输出警告。

```python
result = subprocess.run(
    ["bash", str(CHECK_ENV), str(env_file), str(template_file)],
    text=True,
    capture_output=True,
)
assert result.returncode != 0
assert "CONFIG_ENCRYPTION_KEY" in result.stderr
```

- [x] **Step 2: 运行测试并确认失败**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_scripts.py -q`

Expected: FAIL，脚本不存在。

- [x] **Step 3: 实现 check-env.sh**

脚本使用固定必填变量列表，不执行 `eval`，仅比较变量名与非空值，并拒绝 `CHANGE_ME`、`example`、空字符串等模板占位值：

```bash
required=(
  ENV_SCHEMA_VERSION POSTGRES_USER POSTGRES_PASSWORD POSTGRES_DB
  MINIO_ROOT_USER MINIO_ROOT_PASSWORD OBJECT_STORAGE_BUCKET
  PUBLIC_API_BASE_URL JWT_SECRET_KEY PHONE_HASH_SECRET
  CONFIG_ENCRYPTION_KEY ADMIN_LOCAL_PASSWORD CORS_ALLOWED_ORIGINS
  COS_BACKUP_ENDPOINT COS_BACKUP_BUCKET COS_BACKUP_SECRET_ID
  COS_BACKUP_SECRET_KEY BACKUP_SOURCE_ID
)
```

模板与真实配置的 `ENV_SCHEMA_VERSION` 必须一致；缺少必填项或仍使用占位值时退出 1；模板不存在于真实配置的可选项输出 warning；真实配置中的旧变量输出 warning，不自动改写。

COS 备份变量属于正式生产 bootstrap 的必填项：宿主机账号、目录和基础软件可以在 COS 尚未就绪时通过 `prepare-host.sh` 提前准备，但 `bootstrap.sh` 在备份目标未配置时必须失败，不能把无异机备份的实例标记为生产就绪。

- [x] **Step 4: 运行脚本测试和语法检查**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_scripts.py -q`

Run: `bash -n infra/production/scripts/check-env.sh`

Expected: 测试 PASS，语法检查退出码为 0。

- [x] **Step 5: 提交 Task 5**

```bash
git add infra/production/scripts/check-env.sh apps/../development/api-integration/tests/deployment/test_production_scripts.py
git commit -m "Validate production environment templates"
```

### Task 6: 实现候选发布、冒烟与回滚

状态: 已完成

**Files:**
- Create: `infra/production/scripts/prepare-host.sh`
- Create: `infra/production/scripts/bootstrap.sh`
- Create: `infra/production/scripts/smoke-test.sh`
- Create: `infra/production/scripts/deploy.sh`
- Create: `infra/production/scripts/rollback.sh`
- Modify: `apps/../development/api-integration/tests/deployment/test_production_scripts.py`

- [x] **Step 1: 编写发布状态机静态与行为测试**

测试断言 deploy 脚本包含同目录临时文件、双 env 加载、显式 migration、冒烟后 `mv`、失败 trap 和 rollback；并用 fake `docker`/`curl` PATH 验证冒烟失败时当前 release 不被覆盖。

```python
assert ".release.env.tmp" in deploy_source
assert "run --rm migration" in deploy_source
assert "mv \"$CANDIDATE\" \"$CURRENT\"" in deploy_source
assert "application_switch_started=0" in deploy_source
assert 'if [ "$application_switch_started" -eq 1 ]' in deploy_source
```

同一测试文件还需断言 `prepare-host.sh` 使用 `useradd --create-home --shell /bin/bash wangjia-deploy`、将密码字段设为不可匹配但非锁定的 `NP`、加入 docker group，并为 `/opt/wangjia-sh`、`/var/lib/wangjia-backups` 设置 `wangjia-deploy` 所有权；出现 `nologin` 或 `passwd --lock` 时测试失败。

- [x] **Step 2: 运行测试并确认失败**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_scripts.py -q`

Expected: FAIL，发布脚本不存在。

- [x] **Step 3: 实现 smoke-test.sh**

脚本依次检查 `/healthz`、`/readyz`、`/admin/`，再使用 `jq -n` 构造登录请求：

```bash
login_payload=$(jq -n \
  --arg username "$SMOKE_USERNAME" \
  --arg password "$SMOKE_PASSWORD" \
  --arg client_id "$SMOKE_CLIENT_ID" \
  --arg tenant_id "${SMOKE_TENANT_ID:-}" \
  '{username:$username,password:$password,client_id:$client_id}
   + if $tenant_id == "" then {} else {tenant_id:$tenant_id} end')
```

公开就绪端点允许在应用启动窗口内有限重试。从响应读取 `access_token` 后始终调用 `/../development/api-integration/v1/identity/me`；首次 `platform-admin-web` 管理员继续调用 `/../development/api-integration/v1/identity/me/sessions`，后续 `supply-web` 专用 smoke 用户调用 `/../development/api-integration/v1/admin/dashboard/summary`。最后无论成功失败都调用 `/../development/api-integration/v1/auth/logout` 并清理临时响应文件。

- [x] **Step 4: 实现 prepare-host.sh**

该脚本只允许 root 执行，并接收部署 SSH 公钥文件路径：

```bash
if ! id wangjia-deploy >/dev/null 2>&1; then
  useradd --create-home --shell /bin/bash wangjia-deploy
  usermod --password 'NP' wangjia-deploy
fi
getent group docker >/dev/null
usermod --append --groups docker wangjia-deploy
install -d -o wangjia-deploy -g wangjia-deploy -m 0750 /opt/wangjia-sh
install -d -o wangjia-deploy -g wangjia-deploy -m 0700 /var/lib/wangjia-backups
install -d -o wangjia-deploy -g wangjia-deploy -m 0700 /home/wangjia-deploy/.ssh
install -o wangjia-deploy -g wangjia-deploy -m 0600 "$1" \
  /home/wangjia-deploy/.ssh/authorized_keys
```

账号必须可通过 SSH 公钥登录，因此不能使用 `nologin` shell，也不能使用会让 OpenSSH 拒绝账号的锁定密码字段；使用不可匹配但非锁定的 `NP` 禁止密码认证。脚本同时安装 Nginx 站点配置并以 root 执行 `nginx -t`/reload。部署账号不获得通用 sudo 权限，Docker group 权限视为高权限并仅用于 CI 部署。

- [x] **Step 5: 实现 bootstrap.sh**

bootstrap 必须由 `wangjia-deploy` 执行：检查账号、目录所有权、`docker`、Compose、`curl`、`jq`、`openssl`、Nginx 已通过 root 准备；校验 `/opt/wangjia-sh/.env.production` 与 `.release.env`；使用双 env 文件执行 `pull` 与 `up -d`；等待 `/healthz`、`/readyz`；最后将初始管理员变量映射为 `SMOKE_USERNAME`、`SMOKE_PASSWORD`、`SMOKE_CLIENT_ID=platform-admin-web` 调用 `smoke-test.sh`。脚本不得打印密钥，Certbot 首次签发由 runbook 显式执行。

- [x] **Step 6: 实现 deploy.sh**

`deploy.sh <owner> <git-sha>` 必须：

1. 写 `.release.env.tmp` 并 `chmod 600`。
2. 验证镜像值只包含同一 SHA。
3. 使用候选 env 拉取镜像。
4. `up -d postgres redis minio`。
5. `run --rm migration`。
6. migration 成功后、应用切换前，当前 release 存在时复制为 `.release.previous.env`。
7. `up -d --no-deps api admin-web celery-worker celery-beat`。
8. 执行 smoke。
9. 成功后 `mv "$CANDIDATE" "$CURRENT"`。
10. 失败 trap 始终删除候选文件；只有应用切换已经开始时才调用 `rollback.sh`。

状态边界必须明确：

```bash
application_switch_started=0

on_error() {
  rm -f "$CANDIDATE"
  if [ "$application_switch_started" -eq 1 ]; then
    "$SCRIPT_DIR/rollback.sh"
  fi
}
trap on_error ERR

# pull、基础服务、migration：失败时只清理候选文件

application_switch_started=1
# 从执行 ../development/api-integration/admin-web/worker/beat 的 up -d 命令开始，失败才回滚
```

`application_switch_started=1` 必须在应用 `up -d` 命令之前设置，以覆盖只更新部分容器便失败的情况。migration 成功但尚未切换应用时继续运行旧容器，依赖 expand/contract 保证旧代码与新 schema 兼容。

- [x] **Step 7: 实现 rollback.sh**

脚本只加载 `.env.production` 与 `.release.previous.env`，恢复 API、Admin、Worker、Beat；不得执行 Alembic downgrade，不重建 PostgreSQL/Redis/MinIO 卷。旧 schema 不兼容时输出明确错误并退出，要求人工处置。

- [x] **Step 8: 运行测试与语法检查**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_scripts.py -q`

Run: `bash -n infra/production/scripts/prepare-host.sh infra/production/scripts/bootstrap.sh infra/production/scripts/smoke-test.sh infra/production/scripts/deploy.sh infra/production/scripts/rollback.sh`

Expected: 测试 PASS，语法检查退出码为 0。

- [x] **Step 9: 提交 Task 6**

```bash
git add infra/production/scripts/prepare-host.sh infra/production/scripts/bootstrap.sh infra/production/scripts/smoke-test.sh infra/production/scripts/deploy.sh infra/production/scripts/rollback.sh apps/../development/api-integration/tests/deployment/test_production_scripts.py
git commit -m "Add immutable production release workflow"
```

### Task 7: 实现 PostgreSQL/MinIO 异机备份与恢复

状态: 已完成

**Files:**
- Create: `infra/production/scripts/backup.sh`
- Create: `infra/production/scripts/restore.sh`
- Create: `infra/production/systemd/wangjia-backup.service`
- Create: `infra/production/systemd/wangjia-backup.timer`
- Modify: `infra/production/scripts/prepare-host.sh`
- Modify: `apps/../development/api-integration/tests/deployment/test_production_scripts.py`

- [x] **Step 1: 编写备份/恢复脚本契约测试**

测试断言：备份使用 `pg_dump --format=custom`、COS 目标包含 `BACKUP_SOURCE_ID`、MinIO 使用 `mc mirror`、恢复使用 `pg_restore`、脚本启用 `set -euo pipefail` 且不输出 SecretKey。

- [x] **Step 2: 运行测试并确认失败**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_scripts.py -q`

Expected: FAIL，备份/恢复工件不存在。

- [x] **Step 3: 实现 backup.sh**

脚本加载 `.env.production`，在权限为 `700` 的 `/var/lib/wangjia-backups` 创建时间戳目录，执行：

```bash
docker compose ... exec -T postgres \
  pg_dump --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --format=custom \
  > "$dump_file"
test -s "$dump_file"
```

随后使用临时 `minio/mc` 容器连接 COS，将 dump 上传到：

```text
<BACKUP_SOURCE_ID>/postgres/6hourly/<timestamp>.dump
```

mc 调用必须通过环境变量读取凭据，并使用 S3v4：

```bash
mc alias set cos "$COS_BACKUP_ENDPOINT" "$COS_BACKUP_SECRET_ID" "$COS_BACKUP_SECRET_KEY" --api S3v4
mc cp "$dump_file" "cos/$COS_BACKUP_BUCKET/$BACKUP_SOURCE_ID/postgres/6hourly/$timestamp.dump"
mc mirror --overwrite \
  "local/$OBJECT_STORAGE_BUCKET" \
  "cos/$COS_BACKUP_BUCKET/$BACKUP_SOURCE_ID/minio"
```

`local` alias 指向 Compose 内的 `http://minio:9000`。所有临时 mc 配置目录在 `trap` 中删除，命令日志不得启用 `set -x`。

- [x] **Step 4: 实现 restore.sh**

`restore.sh --source <dump-file-or-cos-key> --project <restore-project> --confirm-empty` 必须要求目标项目名不能为 `wangjia-prod`，确认目标卷为空，创建新的 PostgreSQL 与 MinIO 卷，执行 `pg_restore --clean --if-exists --no-owner`，恢复 MinIO 对象，再运行 migration、启动应用和 smoke。默认拒绝覆盖任何非空卷；生产原地恢复必须使用独立人工处置流程，不由该脚本开放快捷开关。

- [x] **Step 5: 创建 systemd service/timer**

```ini
# wangjia-backup.service
[Unit]
Description=Wangjia production backup
After=docker.service

[Service]
Type=oneshot
WorkingDirectory=/opt/wangjia-sh
ExecStart=/opt/wangjia-sh/scripts/backup.sh
User=wangjia-deploy
```

```ini
# wangjia-backup.timer
[Timer]
OnCalendar=*-*-* 00/6:15:00
Persistent=true
RandomizedDelaySec=300

[Install]
WantedBy=timers.target
```

在仅允许 root 执行的 `prepare-host.sh` 中将两个 unit 安装到 `/etc/systemd/system/`，执行 `systemctl daemon-reload` 和 `systemctl enable --now wangjia-backup.timer`；失败时不得忽略错误。service 使用已经创建且拥有部署目录、备份目录和 Docker group 权限的 `wangjia-deploy`。

- [x] **Step 6: 运行测试和语法检查**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_scripts.py -q`

Run: `bash -n infra/production/scripts/backup.sh infra/production/scripts/restore.sh`

Expected: 测试 PASS，脚本语法正确。

- [x] **Step 7: 提交 Task 7**

```bash
git add infra/production/scripts/backup.sh infra/production/scripts/restore.sh infra/production/scripts/prepare-host.sh infra/production/systemd apps/../development/api-integration/tests/deployment/test_production_scripts.py
git commit -m "Add offsite backup and restore tooling"
```

### Task 8: 重构 GitHub Actions 生产流水线

状态: 已完成

**Files:**
- Modify: `.github/workflows/deploy.yml`
- Create: `apps/../development/api-integration/tests/deployment/test_deploy_workflow.py`

- [x] **Step 1: 编写 workflow 失败测试**

```python
def test_deploy_workflow_verifies_builds_packages_and_deploys_sha_images() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")
    for job in ("verify:", "build:", "package:", "deploy:"):
        assert job in source
    assert "git pull" not in source
    assert ":latest" not in source
    assert "environment: production" in source
    assert "PRODUCTION_BOOTSTRAPPED" in source
    assert "infra/production" in source
    assert "github.sha" in source
    assert "actions/upload-artifact" in source
    assert "actions/download-artifact" in source
    assert "smoke is executed inside deploy.sh" in source
```

- [x] **Step 2: 运行测试并确认失败**

Run: `cd apps/api && uv run pytest tests/deployment/test_deploy_workflow.py -q`

Expected: FAIL，当前 workflow 仍含 `git pull` 和 `latest`。

- [x] **Step 3: 拆分 verify/build/package/deploy jobs**

`verify` 执行：

```yaml
- uses: actions/setup-python@v5
  with:
    python-version: "3.12"
- uses: astral-sh/setup-uv@v6
- uses: actions/setup-node@v4
  with:
    node-version: "20"
    cache: npm
- run: npm ci
- run: cd apps/api && uv sync --frozen
- run: cd apps/api && uv run pytest tests && uv run ruff check app tests
- run: npm run typecheck:admin
- run: npm run typecheck:wechat
- run: npm run check:openapi-drift
- run: bash -n infra/production/scripts/*.sh
- run: docker compose --project-name wangjia-prod --file infra/production/docker-compose.yml --env-file infra/production/.env.production.example --env-file infra/production/.release.env.example config >/dev/null
```

`build` 仅推送 `${{ github.sha }}` 标签。`package` 将 `infra/production/` 打成保留可执行位的 `production-deploy-${{ github.sha }}.tar.gz`，使用 `actions/upload-artifact` 保存；这一步是设计中的 package 阶段，SCP 仅负责后续传输，不能替代打包。

```yaml
package:
  needs: verify
  runs-on: ubuntu-latest
  steps:
    - uses: actions/checkout@v4
    - run: tar -C infra/production -czf "production-deploy-${GITHUB_SHA}.tar.gz" .
    - uses: actions/upload-artifact@v4
      with:
        name: production-deploy-${{ github.sha }}
        path: production-deploy-${{ github.sha }}.tar.gz
        if-no-files-found: error
        retention-days: 30
```

`deploy` 使用 `environment: production`，依赖 `build` 与 `package`，下载对应 artifact，并以仓库变量 `PRODUCTION_BOOTSTRAPPED == 'true'` 作为自动部署门禁；首次 bootstrap 前 push 只验证、构建和产出部署包，不尝试连接空服务器。SCP 将 tar 包上传到 `/opt/wangjia-sh/incoming/`，SSH 以 `wangjia-deploy` 解压到部署目录后调用：

```sh
cd /opt/wangjia-sh
./scripts/deploy.sh "${IMAGE_OWNER}" "${GITHUB_SHA}"
```

部署账号不能使用 root；GHCR 只读凭据在服务器首次 bootstrap 时配置。首次部署从 workflow artifact 下载部署包并人工运行 `prepare-host.sh`、`bootstrap.sh`，成功后再设置 `PRODUCTION_BOOTSTRAPPED=true`。`deploy` job 将 `SMOKE_USERNAME`、`SMOKE_PASSWORD`、`SMOKE_CLIENT_ID=supply-web`、`SMOKE_TENANT_ID` 从 GitHub Production Environment Secrets 注入 SSH action 的远端环境，脚本不得把这些值写入 release 文件或日志。

设计中的 smoke 逻辑阶段由 `deploy.sh` 在候选镜像切换后、`.release.env.tmp` 提交前内部执行，以保持发布原子性；workflow 必须用注释说明这一点，避免维护者误认为 smoke 阶段遗漏。

- [x] **Step 4: 验证 workflow 结构**

Run: `cd apps/api && uv run pytest tests/deployment/test_deploy_workflow.py -q`

Run: `rg -n "git pull|:latest" .github/workflows/deploy.yml`

Expected: pytest PASS；`rg` 无输出。

- [x] **Step 5: 提交 Task 8**

```bash
git add .github/workflows/deploy.yml apps/../development/api-integration/tests/deployment/test_deploy_workflow.py
git commit -m "Build and deploy immutable production images"
```

### Task 9: 编写部署、发布、回滚与恢复手册

状态: 已完成

**Files:**
- Create: `docs/release/runbooks/tencent-lighthouse-production-deployment.md`
- Create: `docs/release/runbooks/production-a-to-b-migration.md`
- Delete: `docs/runbooks/production-bootstrap.md`
- Delete: `docs/runbooks/production-release.md`
- Delete: `docs/runbooks/production-backup-restore.md`
- Delete: `docs/runbooks/production-monitoring-security.md`
- Modify: `README.md`
- Delete: `infra/docker/docker-compose.prod.yml`
- Delete: `infra/docker/.env.production.example`
- Delete: `infra/nginx/default.conf`
- Delete: `scripts/deploy.sh`
- Delete: `scripts/init-minio.sh`

- [x] **Step 1: 删除旧生产入口**

当前服务器全新且旧生产入口尚无外部消费者，因此删除旧 Compose、旧 env 模板、旧 Nginx、旧部署脚本和公共 MinIO 初始化脚本；本地 `infra/docker/docker-compose.local.yml` 与 `scripts/start-local.sh` 保持不变。删除前后用 `rg` 确认所有活跃 workflow、README 和 runbook 均改用 `infra/production/`。

- [x] **Step 2: 编写顺序式首次部署手册**

必须列出腾讯云防火墙、域名、备案、COS/CAM、GitHub Secrets、部署用户、Docker/Nginx/Certbot、GHCR 登录、真实 env 创建、bootstrap、证书签发、初始管理员冒烟和 smoke 用户创建的确切顺序与命令。

- [x] **Step 3: 在统一手册中编写日常发布与回滚章节**

说明 GitHub Actions 自动路径、手动重跑、`.release.env`/candidate/previous 状态、冒烟失败、schema 不兼容时禁止自动回滚，以及如何查看 Compose/Nginx/Worker 日志。

- [x] **Step 4: 在统一手册中编写备份恢复章节**

说明 6 小时 RPO、COS 命名、timer 检查、手动备份、全新卷恢复、每月演练、密钥独立保管和恢复验收。

- [x] **Step 5: 在统一手册中编写监控与安全章节**

逐项写明腾讯云告警配置：磁盘 70%/85%、内存连续 5 分钟 85%、外部 `/healthz`/`readyz` 连续 3 次失败、证书不足 20 天、备份 timer 失败；同时列出仅开放 `22/80/443`、SSH 密钥登录、22 端口来源限制、Docker/Nginx 月度安全更新和日志脱敏检查。

- [x] **Step 6: 编写 A→B 演进手册**

说明轻量服务器通过云联网连接托管数据库的限制、迁移到 CVM 的推荐路径、PostgreSQL dump/restore、Redis 队列排空、MinIO→COS 同步和域名切换。

- [x] **Step 7: 更新 README 文档入口并检查链接**

Run: `rg -n "infra/docker/docker-compose.prod.yml|scripts/deploy.sh" README.md docs .github infra scripts`

Expected: 所有活文档和 workflow 均指向新生产入口；历史文档若保留旧路径，明确标记为历史。

- [x] **Step 8: 提交 Task 9**

```bash
git add README.md docs/runbooks infra/docker infra/nginx scripts
git commit -m "Document production deployment operations"
```

### Task 10: 完成全量验证与计划状态更新

状态: 已完成

**Files:**
- Modify: `docs/design/plans/2026-07-02-task-deploy-001-lighthouse-production-deployment-implementation-plan.md`

- [x] **Step 1: 运行后端全量验证**

Run: `cd apps/api && uv run pytest tests`

Expected: 全部 PASS。

Run: `cd apps/api && uv run ruff check app tests`

Expected: 无错误。

- [x] **Step 2: 运行前端与契约验证**

Run: `npm run typecheck:admin && npm run typecheck:wechat && npm run check:openapi-drift`

Expected: 全部退出码为 0。

- [x] **Step 3: 验证生产工件**

Run: `bash -n infra/production/scripts/*.sh`

Run: `docker compose --project-name wangjia-prod --file infra/production/docker-compose.yml --env-file infra/production/.env.production.example --env-file infra/production/.release.env.example config >/dev/null`

Run: `docker run --rm -v "$PWD/infra/production/nginx/default.conf:/etc/nginx/conf.d/default.conf:ro" nginx:alpine nginx -t`

Expected: 脚本、Compose、Nginx 全部验证成功。

- [x] **Step 4: 执行隔离的首次启动验收**

先构建本地验收镜像并创建仅位于 `/tmp` 的 release 文件：

```bash
docker build -t wangjia-api:acceptance -f apps/../development/api-integration/Dockerfile .
docker build -t wangjia-admin:acceptance -f apps/admin-web/Dockerfile .
printf '%s\n' \
  'API_IMAGE=wangjia-api:acceptance' \
  'ADMIN_WEB_IMAGE=wangjia-admin:acceptance' \
  > /tmp/wangjia-release-acceptance.env
API_HOST_PORT=18000 \
ADMIN_HOST_PORT=18080 \
MINIO_API_HOST_PORT=19000 \
MINIO_CONSOLE_HOST_PORT=19001 \
docker compose \
  --project-name wangjia-prod-acceptance \
  --file infra/production/docker-compose.yml \
  --env-file infra/production/.env.production.example \
  --env-file /tmp/wangjia-release-acceptance.env \
  up -d
docker compose \
  --project-name wangjia-prod-acceptance \
  --file infra/production/docker-compose.yml \
  --env-file infra/production/.env.production.example \
  --env-file /tmp/wangjia-release-acceptance.env \
  ps -a
```

Expected: migration 状态为成功退出，API、Worker、Beat 与 Admin 均运行且健康；`apps/../development/api-integration/tests/deployment/test_production_compose.py` 已覆盖 migration 失败时依赖服务不启动所需的 Compose 条件。

验收完成后只删除测试项目和测试卷：

```bash
API_HOST_PORT=18000 \
ADMIN_HOST_PORT=18080 \
MINIO_API_HOST_PORT=19000 \
MINIO_CONSOLE_HOST_PORT=19001 \
docker compose \
  --project-name wangjia-prod-acceptance \
  --file infra/production/docker-compose.yml \
  --env-file infra/production/.env.production.example \
  --env-file /tmp/wangjia-release-acceptance.env \
  down --volumes
rm -f /tmp/wangjia-release-acceptance.env
```

- [x] **Step 5: 执行发布/回滚演练**

Run: `cd apps/api && uv run pytest tests/deployment/test_production_scripts.py -q`

Expected: 成功发布、冒烟失败保持当前 release、环境版本不匹配阻断、migration 失败阻断和 previous release 回滚用例全部 PASS。在隔离验收项目中再执行一次 `deploy.sh` 成功路径，并用不存在的候选镜像标签执行失败路径，确认 `.release.env` 只在成功冒烟后变化。记录结果摘要，不提交运行日志。

- [x] **Step 6: 执行备份/恢复演练**

在测试服务器写入一条带唯一标识的数据库记录和对象，执行：

```bash
cd /opt/wangjia-sh
./scripts/backup.sh
./scripts/restore.sh \
  --source "${LATEST_TEST_DUMP_KEY}" \
  --project wangjia-restore-drill \
  --confirm-empty
```

Expected: `wangjia-restore-drill` 使用独立卷启动，唯一数据库记录与对象均存在，`smoke-test.sh` 通过；演练完成后删除 restore-drill 项目和测试卷，不删除 COS 备份。

**验证记录（2026-07-02）:**

- Step 1–3 已完成：后端 `695 passed`、ruff 通过；管理端/小程序 typecheck 与 OpenAPI drift 通过；全部 Bash 脚本、Compose config、Nginx `-t` 通过。
- Step 4 阻塞：本机 Docker Hub/CloudFront 连续返回 EOF，`python:3.12-slim` 基础镜像无法拉取，因此隔离验收镜像和 Compose 首次启动未完成。期间已修正 API Dockerfile 的根目录 build context 与容器内 `curl` 依赖。
- Step 5 的自动化部分已完成：`test_production_scripts.py` 共 10 个用例通过，覆盖成功发布、环境版本阻断、migration 失败不回滚、smoke 失败回滚与 previous release；依赖 Step 4 的隔离项目实机演练未执行，因此本步骤保持未勾选。
- Step 6 需要真实测试服务器、COS Bucket/CAM 凭据和可恢复测试数据，当前工作区不具备这些外部资源，未执行。
- 因 Step 4–6 尚未全部通过，Step 7 不更新总状态，Task 10 保持阻塞，计划总状态保持进行中。

**验证记录（2026-07-03）:**

- Step 4 原 Docker Hub EOF 阻塞已解除，API 与 Admin 验收镜像均构建成功；同时移除了只适用于腾讯云内网的 APT/PyPI 强制镜像源。
- 隔离项目 `wangjia-prod-acceptance` 启动成功：migration `Exited (0)`，API/Admin/PostgreSQL/Redis/MinIO 均为 healthy，Worker 与 Beat 正常运行；`/healthz`、`/readyz`、`/admin/` 均返回成功。
- 验收发现 Admin 容器的 `localhost` 健康检查优先连接 IPv6 而失败，已改为 `127.0.0.1` 并增加回归测试；修正后容器为 healthy。
- 验收结束后已删除隔离容器、网络、专用测试卷与 `/tmp` release 文件。
- Step 5 已完成：使用本地临时 Registry 和独立 Compose project，真实执行 `1111111 → 2222222` 发布、`3333333` 不存在镜像失败路径及 `2222222 → 1111111` 回滚；两个版本使用不同镜像摘要，回滚前后容器镜像 ID 确实发生切换，全部冒烟通过。
- 演练发现并修复三项问题：冒烟检查缺少启动重试、首次平台管理员错误访问租户 Dashboard、预切换失败会提前覆盖 `.release.previous.env`。`test_production_scripts.py` 与 `test_production_compose.py` 共 15 个用例通过，ruff、Bash 语法、Compose config 与 `git diff --check` 通过。
- Step 5 验收结束后已再次删除隔离容器、网络、专用测试卷、本地 Registry 与 `/tmp` 文件。Step 6 的真实 COS 恢复演练仍待执行，因此 Task 10 与计划总状态保持进行中。
- 为便于首次部署逐步执行，原四份生产专题 runbook 已合并为 `docs/release/runbooks/tencent-lighthouse-production-deployment.md`，并按腾讯云资源、首次启动、HTTPS、自动发布、备份恢复、回滚监控的顺序提供命令与成功标准。

**验证记录（2026-07-04）:**

- Step 6 首次真实备份失败：新建 COS Bucket 拒绝 path-style 请求，旧脚本的 `mc alias` 未显式设置 `--path off`；同时 `mc` 容器以 root 写入配置挂载目录，导致 `wangjia-deploy` 无权执行 trap 清理。
- 已在 `backup.sh` 与 `restore.sh` 中强制 COS virtual-hosted-style，并让 `mc` 容器使用调用者 UID/GID 和 `/tmp/.mc` 配置目录；部署脚本测试 12 个用例、ruff 与 Bash 语法检查通过。
- 修复部署到服务器后，PostgreSQL dump 已成功上传 COS；随后发现生产 Compose 未创建配置中的 MinIO Bucket。已补充幂等 `minio-init` 服务，并在备份脚本中增加空桶创建兜底。
- 服务器于 `20260704T051745Z` 重新备份成功：PostgreSQL dump 已上传 COS，空 MinIO Bucket 的 mirror 正常完成。
- 已创建数据库与 MinIO 验收标记 `restore_drill_20260704T071005Z`。随后备份的 PostgreSQL dump 上传成功，但 MinIO mirror 因 CAM 缺少 COS 列表权限返回 `Access Denied`，该次备份不计为通过。
- 已为 backup/restore 增加显式 COS 列表权限预检，避免 `mc mirror` 输出错误后仍产生假成功；待补齐 `cos:GetBucket` 等最小权限后重新执行标记备份。
- CAM 最小权限补齐后，服务器于 `20260704T084929Z` 完成有效标记备份：PostgreSQL dump 上传成功，MinIO 验收对象 `restore_drill_20260704T071005Z.txt` 完整传输 `31 B`，全程未再出现 `Access Denied`。该备份可作为独立恢复演练来源。
- 已使用上述备份执行独立项目 `wangjia-restore-drill` 的恢复脚本，服务器端执行成功；恢复 MinIO 中的对象标记已验收，`mc stat` 显示对象大小为 `31 B`，`mc cat` 返回完整标记 `restore_drill_20260704T071005Z`。
- 恢复数据库中的标记已验收，查询返回唯一一行，`key` 与 `value_json.marker` 均为 `restore_drill_20260704T071005Z`。
- Worker 验收发现真实任务注册缺陷：Worker 收到 Beat 投递的 `app.workers.tasks.expire_stale_render_jobs` 和验收任务 `celery.ping` 时均报告 `Received unregistered task` 并丢弃消息；当前 Celery 应用启动配置未导入任务模块。
- 已在 Celery 应用中显式包含 `app.workers.tasks`，并新增独立进程注册回归测试；修复前测试准确报告三个项目任务缺失，修复后 Worker 测试 `23 passed`、生产部署测试 `15 passed`，ruff 通过。
- 修复已提交并推送为 `d3dbaf4af580a2403a8f7dfe2a1753b38e674bf8`；GitHub Actions Run `28702695225` 的 verify、build、package 均成功，deploy 按首次部署开关预期跳过，部署 artifact 已下载并通过 SHA-256 校验。
- 自动上传部署包时已绕过本机代理并连通服务器，但 `wangjia-deploy` 与 `root` 均拒绝现有本机公钥，服务器更新暂时受 SSH 身份配置阻塞。
- 已修复服务器部署账号的 home、登录 shell、`authorized_keys` 与仅公钥认证策略；本机通过 `ssh-agent` 可正常使用受口令保护的部署私钥，部署包已上传且服务器端 SHA-256 与本机一致。
- 启用 `PRODUCTION_BOOTSTRAPPED=true` 后，Run `28703050953` 的 verify、build、package 成功，但 deploy 的 SCP 步骤明确报告私钥受 passphrase 保护且 `INPUT_PASSPHRASE` 为空；需为 Production Environment 增加私钥口令 Secret，并在 scp/ssh action 中显式传入。
- 已增加 `DEPLOY_SSH_PASSPHRASE` Environment Secret 与 workflow 传递配置；Run `28703295778` 的部署包上传成功，候选镜像、migration 和应用容器均启动，但 smoke 默认请求 Nginx 80 端口的 `/healthz` 并持续返回 404，发布脚本按设计自动恢复 `.release.previous.env`，生产数据库和数据卷未变更。
- 该失败暴露 `deploy.sh` 与 `restore.sh` 的 smoke 地址不一致：恢复脚本显式使用 API/Admin 内部端口，发布脚本未读取 `.env.production` 中的 `API_HOST_PORT` 与 `ADMIN_HOST_PORT`。需修复后再次发布。
- 已修复 `deploy.sh`：从 `.env.production` 读取 API/Admin 宿主机端口并为 smoke 显式设置内部地址，同时保留调用方覆盖能力；回归测试准确复现无端口请求后转绿。另将 `prepare-host.sh` 的锁定账号改为 OpenSSH 可接受的不可匹配 `NP` 密码字段，避免重跑脚本再次破坏公钥部署。
- 上述修复完成后生产部署相关测试 `16 passed`，ruff、Bash 语法和 `git diff --check` 通过；待推送并重新执行真实发布。
- 修复推送为 `f69a04dcb0596cd349df21e117297ce12711bcac` 后，GitHub Actions Run `28703531130` 的 verify、build、package、deploy 全部成功，生产 smoke 通过，`.release.env` 和生产 Worker 均使用该 Git SHA 镜像。
- 生产 Worker 的注册任务检查返回 `app.workers.tasks.expire_stale_render_jobs`、`app.workers.tasks.process_render_job` 与 `quantity.export`；恢复项目更新到同一镜像后，无副作用任务 `quantity.export[0f4a5b0c-719d-47b5-9506-c92cbc6adf70]` 成功完成。
- 演练清理已完成：生产数据库标记删除 `1` 行且复查计数为 `0`，生产 MinIO 标记对象已删除，`wangjia-restore-drill` 的容器、网络和 PostgreSQL/Redis/MinIO 测试卷均无残留；COS 中 `20260704T084929Z` 恢复来源备份保留。
- Step 1–6 均已通过，Task 10 与计划总状态更新为已完成。

- [x] **Step 7: 更新计划真实状态**

只有上述验证全部通过后，将本计划总状态与 Task 1–10 状态更新为 `已完成`，将每个已执行步骤从 `- [ ]` 改为 `- [x]`。任何未执行或失败步骤保持未勾选，并在计划和交付说明记录阻塞原因。

- [x] **Step 8: 提交最终状态与必要修正**

```bash
git add docs/design/plans/2026-07-02-task-deploy-001-lighthouse-production-deployment-implementation-plan.md
git commit -m "Complete production deployment implementation"
```

## 最终交付标准

- 生产服务器无需完整项目源码即可首次部署和后续发布。
- 生产应用镜像仅使用可追溯 Git SHA。
- 首次和后续发布都在 migration 成功后启动依赖数据库的服务。
- 私有 MinIO 对象通过 API 凭据读取并由 Nginx 缓存。
- 冒烟失败可恢复上一组 API/Admin/Worker/Beat 镜像。
- PostgreSQL 与 MinIO 可备份到 COS，并在新卷完整恢复。
- `.env.production` 演进可被检测，不会被 CI 自动覆盖。
- 全部仓库验证与隔离生产演练通过后，计划状态才可标记为完成。
