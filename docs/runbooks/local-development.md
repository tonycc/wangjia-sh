# 本地启动操作

本文件只说明如何把 MVP 服务在本机启动起来，方便人工操作。当前项目使用模拟酷家乐和模拟 AI 渲染，不需要真实外部密钥。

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

## 2. 轻量一键启动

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

## 3. 完整 worker 模式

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

## 4. 打开页面

脚本启动后访问:

```text
API: http://127.0.0.1:8000
API 文档: http://127.0.0.1:8000/docs
管理端: http://localhost:5173/
```

用微信开发者工具打开:

```text
apps/wechat-miniapp
```

在微信开发者工具中建议关闭合法域名校验，方便访问本地 API:

```text
http://127.0.0.1:8000
```

## 5. 检查脚本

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

## 6. 人工操作

服务启动后，按 [MVP 演示操作](mvp-demo-script.md) 执行小程序和管理端操作。

## 7. 停止服务

按 `Ctrl+C` 会停止本脚本启动的 API、worker 和管理端。若 API 或管理端在运行脚本前已经启动，脚本会复用它们，不会在退出时关闭它们。

轻量模式不会启动 Docker 依赖。

完整 worker 模式下，Docker 里的 PostgreSQL、Redis，以及可选 MinIO 会继续运行。需要停止本地依赖时，在仓库根目录执行:

```sh
docker compose -f infra/docker/docker-compose.local.yml down
```
