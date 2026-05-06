# 本地开发运行手册

本手册用于在本机运行 AI 装修渲染平台 MVP。当前 MVP 使用模拟酷家乐和模拟 AI 渲染适配器，不需要真实外部密钥。

## 1. 前置条件

- Python 3.12 或更高版本
- `uv`
- Node.js 20 或更高版本
- npm 10 或更高版本
- Docker Desktop 或兼容 Docker 环境
- 微信开发者工具

## 2. 安装依赖

在仓库根目录安装前端 workspace 依赖:

```sh
npm install
```

后端依赖由 `uv` 按 `apps/api/pyproject.toml` 管理，首次运行命令时会自动创建虚拟环境。

## 3. 启动本地依赖服务

```sh
docker compose -f infra/docker/docker-compose.local.yml up -d
```

本地依赖包含 PostgreSQL、Redis 和 MinIO 兼容对象存储。若 Docker 服务不可用，仍可用 SQLite 测试套件验证大部分后端逻辑。

## 4. 运行后端测试

```sh
cd apps/api
uv run pytest tests
uv run ruff check app tests
```

## 5. 启动 API

```sh
cd apps/api
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

常用检查:

```sh
curl http://127.0.0.1:8000/healthz
curl http://127.0.0.1:8000/internal/metrics
```

Swagger UI:

```text
http://127.0.0.1:8000/docs
```

## 6. 启动 Celery worker

```sh
cd apps/api
uv run celery -A app.workers.tasks:celery_app worker --loglevel=INFO -Q default,kujiale,render,ai,quality
```

当前 API 本地创建渲染任务时仍使用 Noop 队列边界；worker 和渲染流水线已可独立运行。若演示任务没有自动进入结果态，可按 `docs/runbooks/mvp-demo-script.md` 中的本地 pipeline 命令手动处理指定 `job_id`。

## 7. 启动管理端

在仓库根目录运行:

```sh
npm run dev:admin
```

默认地址:

```text
http://localhost:5173/
```

管理端会调用 `http://127.0.0.1:8000`。如需切换 API 地址，设置:

```sh
VITE_API_BASE_URL=http://127.0.0.1:8000 npm run dev:admin
```

## 8. 打开微信小程序

用微信开发者工具打开:

```text
apps/wechat-miniapp
```

当前小程序默认 API 地址为:

```text
http://127.0.0.1:8000
```

微信开发者工具中如遇本地请求限制，请关闭合法域名校验或使用开发工具本地调试能力。

## 9. 常用验证命令

在仓库根目录运行:

```sh
cd apps/api && uv run pytest tests && uv run ruff check app tests
npm --workspace apps/admin-web run typecheck
npm --workspace apps/admin-web run lint
npm --workspace apps/admin-web run build
npm --workspace apps/wechat-miniapp run typecheck
npm --workspace apps/wechat-miniapp run lint
git diff --check
```

## 10. 本地数据与对象文件

默认对象存储后端为 `local`，对象文件写入:

```text
/private/tmp/ai-interior-storage
```

该目录不属于仓库，不应提交。切换到 S3 兼容存储时使用 `AI_INTERIOR_OBJECT_STORAGE_*` 环境变量配置 endpoint、bucket、region、access key 和 secret key。
