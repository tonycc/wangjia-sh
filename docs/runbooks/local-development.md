# 本地开发环境

本仓库当前只维护本地开发环境和生产环境两类环境口径。本文件说明如何把 MVP 服务在本机启动起来，方便开发、调试和人工验收。默认 mock 模式使用模拟酷家乐和模拟 AI 渲染，不需要真实外部密钥。

## 0. 环境口径

当前仓库只落地以下本地运行模式:

- `local-lite`: 默认轻量本地模式，使用 SQLite、local storage 和 inline mock 渲染队列。
- `local-full`: 完整本地模式，使用 PostgreSQL、Redis、Celery worker，并可选 MinIO。

生产环境只保留配置边界和安全要求，不在本仓库维护独立部署文件。后续上线时，应由部署系统注入生产数据库、Redis、对象存储、微信、酷家乐、AI provider、管理端账号和密钥配置。

仓库不维护独立 `dev` 或 `staging` 环境。多人共享联调或上线彩排如果后续需要，应作为新的部署任务单独补充。

mock 与 fallback 的完整清单见 [Mock 与 fallback 清单](mock-and-fallback-inventory.md)。本地可以使用 mock；生产环境通过 `AI_INTERIOR_ENVIRONMENT=production` 启用配置保护，拒绝本地 mock、inline/noop 队列、本地对象存储和管理端 token fallback。

## 1. 首次准备

确认本机已安装:

- Python 3.12 或更高版本
- `uv`
- Node.js 20 或更高版本
- npm 10 或更高版本
- Docker Desktop（仅完整 worker 模式需要）
- 微信开发者工具

首次使用时，在仓库根目录安装前端依赖:

```sh
npm install
```

## 2. 本地与生产配置变量

本地开发和生产部署都会涉及 API target、管理端登录、对象存储、供应商模式和供应商密钥。所有本地私密配置只允许写入本机未提交的 `.env`、当前 shell 环境变量，或通过管理端配置中心录入，不要提交到仓库。

仓库根目录 `.env.example` 只是示例模板，不应写入真实凭证。后端服务读取 `AI_INTERIOR_` 环境变量；使用 `scripts/start-local.sh` 时，可在启动命令前传入变量或先在 shell 中 `export`。如果单独在 `apps/api` 目录启动 API，`Settings` 也会读取该目录下未提交的 `.env`。管理端 Vite 读取仓库根目录或启动命令中的 `VITE_` 变量。

本地默认使用:

```sh
AI_INTERIOR_ENVIRONMENT=local
```

生产部署必须显式使用:

```sh
AI_INTERIOR_ENVIRONMENT=production
```

### 2.1 API target

管理端开发服务默认把 `/api` 和 `/local-storage` 代理到 `http://127.0.0.1:8001`。如需临时连接其他 API，在仓库根目录启动管理端时显式指定:

```sh
VITE_API_PROXY_TARGET=http://127.0.0.1:8001 npm --workspace apps/admin-web run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

如果前端构建产物直接访问完整 API 地址，可使用:

```sh
VITE_API_BASE_URL=http://127.0.0.1:8001 npm --workspace apps/admin-web run build
```

生产构建时应把 `VITE_API_BASE_URL` 指向生产 API 地址，不使用本地代理地址。

### 2.2 管理端认证

本地管理端支持账号密码登录和静态 token fallback。本地验收优先使用账号密码登录:

```sh
AI_INTERIOR_ADMIN_LOCAL_USERNAME=local-admin
AI_INTERIOR_ADMIN_LOCAL_PASSWORD=请写入本机私密密码
AI_INTERIOR_ADMIN_LOCAL_DISPLAY_NAME=本地管理员
```

如需临时使用 token fallback，可在当前 shell 或 `apps/api/.env` 写入后端 token，并在管理端启动时传入同值:

```sh
AI_INTERIOR_ADMIN_API_TOKEN=请写入本机私密token
VITE_ADMIN_API_TOKEN=请写入本机私密token npm --workspace apps/admin-web run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

生产环境应使用部署系统或 Secret Manager 注入管理员初始账号和密钥，不要把真实 token、用户名密码或任何生产账号信息写入 Markdown、测试快照或提交记录。`AI_INTERIOR_ENVIRONMENT=production` 会拒绝非空的 `AI_INTERIOR_ADMIN_API_TOKEN`，避免生产继续使用本地 token fallback。

### 2.3 对象存储

默认本地对象存储使用本机目录，适合 mock 和本地联调:

```sh
AI_INTERIOR_OBJECT_STORAGE_BACKEND=local
AI_INTERIOR_OBJECT_STORAGE_LOCAL_ROOT=/private/tmp/wangjia-sh-local-storage
AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL=http://127.0.0.1:8001/local-storage
```

如需调试 S3 兼容存储，先启动完整模式和 MinIO:

```sh
scripts/start-local.sh --full --with-minio
```

再通过当前 shell 或 `apps/api/.env` 配置:

```sh
AI_INTERIOR_OBJECT_STORAGE_BACKEND=s3
AI_INTERIOR_OBJECT_STORAGE_BUCKET=ai-interior-local
AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL=http://localhost:9000
AI_INTERIOR_OBJECT_STORAGE_REGION=us-east-1
AI_INTERIOR_OBJECT_STORAGE_ACCESS_KEY_ID=请写入本机对象存储访问标识
AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY=请写入本机对象存储访问密钥
```

MinIO 的本地示例账号只用于本机联调。生产对象存储凭证必须由运维侧或部署系统注入。

### 2.4 供应商模式和密钥

mock 模式不需要真实酷家乐、微信或 AI 供应商密钥:

```sh
AI_INTERIOR_KUJIALE_MODE=mock
AI_INTERIOR_AI_RENDERER_MODE=mock
AI_INTERIOR_WECHAT_MOCK_MODE=true
```

真实 AI 渲染供应商联调时，后端 worker 需要读取 OpenAI 兼容配置:

```sh
AI_INTERIOR_AI_RENDERER_MODE=openai
AI_INTERIOR_OPENAI_API_KEY=请写入本机供应商密钥
AI_INTERIOR_OPENAI_BASE_URL=https://api.openai.com/v1
AI_INTERIOR_OPENAI_IMAGE_MODEL=gpt-image-2
AI_INTERIOR_OPENAI_IMAGE_SIZE=1024x1024
AI_INTERIOR_OPENAI_IMAGE_QUALITY=low
AI_INTERIOR_OPENAI_IMAGE_OUTPUT_FORMAT=jpeg
AI_INTERIOR_OPENAI_REQUEST_TIMEOUT_SECONDS=120
```

真实酷家乐联调时，先切换模式，再通过管理端「配置中心 / 酷家乐接入」录入 App Key 和 App Secret。生产环境应由安全的配置入口或 Secret Manager 注入:

```sh
AI_INTERIOR_KUJIALE_MODE=real
```

真实供应商密钥和配置不得提交到仓库。需要人工测试连接时，在管理端配置中心保存后点击「测试连接」，并确认页面只展示密钥配置状态，不展示明文密钥。

### 2.5 推荐启动顺序

mock 模式本地验收可直接运行:

```sh
npm run start:local
```

完整 worker、Redis、PostgreSQL 和可选 MinIO 联调使用:

```sh
scripts/start-local.sh --full --with-minio
```

如需单独启动管理端并指定 API target:

```sh
VITE_API_PROXY_TARGET=http://127.0.0.1:8001 npm --workspace apps/admin-web run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

## 3. 轻量一键启动

在仓库根目录运行:

```sh
npm run start:local
```

等同于:

```sh
scripts/start-local.sh
```

轻量模式是默认启动路径，脚本会自动执行:

1. 使用 SQLite 本地文件 `/private/tmp/wangjia-sh-local-lite.db`。
2. 使用 local storage `/private/tmp/wangjia-sh-local-storage`。
3. 使用 inline mock 渲染队列，在 API 进程内直接推进模拟渲染。
4. 执行数据库迁移。
5. 启动 API。
6. 启动管理端。

轻量模式不启动 Docker、PostgreSQL、Redis、Celery worker 或 MinIO，适合本地快速跑通 mock demo。

## 4. 完整 worker 模式

如需调试真实异步 worker、Redis broker 或 PostgreSQL 行为，在仓库根目录运行:

```sh
npm run start:local:full
```

等同于:

```sh
scripts/start-local.sh --full
```

脚本会自动执行:

1. 启动 PostgreSQL 和 Redis。
2. 执行数据库迁移。
3. 启动 API。
4. 启动 Celery worker。
5. 启动管理端。

PostgreSQL 在容器内仍是 `5432`，本机访问端口为 `15432`，用于避开本机已有 PostgreSQL 占用 `5432` 的情况。

MinIO 默认不再随完整 worker 模式启动。若需要调试 S3 兼容对象存储，可显式运行:

```sh
scripts/start-local.sh --full --with-minio
```

此时会额外启动 MinIO，控制台端口为 `9001`，S3 API 端口为 `9000`。

## 5. 打开页面

脚本启动后访问:

```text
API: http://127.0.0.1:8001
API 文档: http://127.0.0.1:8001/docs
管理端: http://localhost:5173/
```

用微信开发者工具打开:

```text
apps/wechat-miniapp
```

在微信开发者工具中建议关闭合法域名校验，方便访问本地 API:

```text
http://127.0.0.1:8001
```

## 6. 检查脚本

如果只想检查环境和关键文件是否齐全，不启动服务:

```sh
npm run start:local -- --check
```

完整 worker 模式检查:

```sh
scripts/start-local.sh --full --check
```

完整 worker + MinIO 模式检查:

```sh
scripts/start-local.sh --full --with-minio --check
```

如果打开小程序时报 `pages/login/index.js` 不存在，检查 TypeScript 编译配置:

```sh
npm --workspace apps/wechat-miniapp run validate:project
```

## 7. 人工操作

服务启动后，按 [MVP 演示操作](mvp-demo-script.md) 执行小程序和管理端操作。

管理端本地验收按 [管理端本地验收清单](admin-web-local-acceptance-checklist.md) 逐项执行。

## 8. 停止服务

按 `Ctrl+C` 会停止本脚本启动的 API、worker 和管理端。若 API 或管理端在运行脚本前已经启动，脚本会复用它们，不会在退出时关闭它们。

轻量模式不会启动 Docker 依赖。

完整 worker 模式下，Docker 里的 PostgreSQL、Redis，以及可选 MinIO 会继续运行。需要停止本地依赖时，在仓库根目录执行:

```sh
docker compose -f infra/docker/docker-compose.local.yml down
```
