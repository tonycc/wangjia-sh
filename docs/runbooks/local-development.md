# 本地启动操作

本文件只说明如何把 MVP 服务在本机启动起来，方便人工操作。当前项目使用模拟酷家乐和模拟 AI 渲染，不需要真实外部密钥。

## 1. 首次准备

确认本机已安装:

- Python 3.12 或更高版本
- `uv`
- Node.js 20 或更高版本
- npm 10 或更高版本
- Docker Desktop
- 微信开发者工具

首次使用时，在仓库根目录安装前端依赖:

```sh
npm install
```

## 2. 一键启动

在仓库根目录运行:

```sh
npm run start:local
```

等同于:

```sh
scripts/start-local.sh
```

脚本会自动执行:

1. 启动 PostgreSQL、Redis 和 MinIO。
2. 执行数据库迁移。
3. 启动 API。
4. 启动 Celery worker。
5. 启动管理端。

PostgreSQL 在容器内仍是 `5432`，本机访问端口为 `15432`，用于避开本机已有 PostgreSQL 占用 `5432` 的情况。

## 3. 打开页面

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

## 4. 检查脚本

如果只想检查环境和关键文件是否齐全，不启动服务:

```sh
npm run start:local -- --check
```

如果打开小程序时报 `pages/login/index.js` 不存在，检查 TypeScript 编译配置:

```sh
npm --workspace apps/wechat-miniapp run validate:project
```

## 5. 人工操作

服务启动后，按 [MVP 演示操作](mvp-demo-script.md) 执行小程序和管理端操作。

## 6. 停止服务

按 `Ctrl+C` 会停止本脚本启动的 API、worker 和管理端。若 API 或管理端在运行脚本前已经启动，脚本会复用它们，不会在退出时关闭它们。

Docker 里的 PostgreSQL、Redis 和 MinIO 会继续运行。需要停止本地依赖时，在仓库根目录执行:

```sh
docker compose -f infra/docker/docker-compose.local.yml down
```
