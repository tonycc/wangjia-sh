# 本地开发环境

本仓库当前只维护 `local` 和 `production` 两类环境口径。本地环境不再提供轻量替身闭环，除酷家乐临时样本外均走真实依赖路径，目的是让 Redis、Celery、S3、微信和 AI 供应商配置问题在本地及时暴露。

## 1. 前置依赖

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

## 2. 必要配置

私密配置只写入本机未提交的 `apps/api/.env`、当前 shell 环境变量或管理端配置中心。API 和 worker 从 `apps/api` 目录启动，因此后端配置文件应放在 `apps/api/.env`；不要提交真实密钥、真实手机号、openid、session token 或生产账号信息。

本地基础配置:

```sh
AI_INTERIOR_ENVIRONMENT=local
AI_INTERIOR_DATABASE_URL=postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior
AI_INTERIOR_REDIS_URL=redis://localhost:6379/0
AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND=celery
AI_INTERIOR_OBJECT_STORAGE_BACKEND=s3
AI_INTERIOR_KUJIALE_MODE=mock
AI_INTERIOR_AI_RENDERER_MODE=openai
```

管理端登录:

```sh
AI_INTERIOR_ADMIN_LOCAL_USERNAME=local-admin
AI_INTERIOR_ADMIN_LOCAL_PASSWORD=请写入本机私密密码
AI_INTERIOR_ADMIN_LOCAL_DISPLAY_NAME=本地管理员
```

微信登录与手机号授权:

```sh
AI_INTERIOR_WECHAT_APP_ID=请写入本机测试 AppID
AI_INTERIOR_WECHAT_APP_SECRET=请写入本机测试 AppSecret
```

OpenAI 兼容图片生成:

```sh
AI_INTERIOR_OPENAI_API_KEY=请写入本机供应商密钥
AI_INTERIOR_OPENAI_BASE_URL=https://api.openai.com/v1
AI_INTERIOR_OPENAI_IMAGE_MODEL=gpt-image-2
AI_INTERIOR_OPENAI_IMAGE_SIZE=1024x1024
AI_INTERIOR_OPENAI_IMAGE_QUALITY=low
AI_INTERIOR_OPENAI_IMAGE_OUTPUT_FORMAT=jpeg
AI_INTERIOR_OPENAI_REQUEST_TIMEOUT_SECONDS=120
```

S3 兼容对象存储:

```sh
AI_INTERIOR_OBJECT_STORAGE_BUCKET=ai-interior-local
AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL=http://localhost:9000
AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL=http://localhost:9000/ai-interior-local
AI_INTERIOR_OBJECT_STORAGE_REGION=us-east-1
AI_INTERIOR_OBJECT_STORAGE_ACCESS_KEY_ID=请写入本机对象存储访问标识
AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY=请写入本机对象存储访问密钥
```

`AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL` 应指向小程序和管理端可访问的公开资源地址；如果桶不是公开读，需要配置 CDN、公有桶策略或后续改成签名 URL 展示。

## 3. 启动服务

在仓库根目录运行:

```sh
npm run start:local
```

脚本会启动 PostgreSQL、Redis、执行迁移、启动 API、启动 Celery worker 和管理端。当对象存储 endpoint 为空或指向 `localhost:9000` / `127.0.0.1:9000` 时，脚本会自动启动本地 MinIO 并创建 `AI_INTERIOR_OBJECT_STORAGE_BUCKET` 对应的 bucket。

如需显式启用本地 MinIO:

```sh
scripts/start-local.sh --with-minio
```

如果要连接外部 S3 兼容对象存储而不是本地 MinIO:

```sh
scripts/start-local.sh --no-minio
```

`--full` 仍兼容旧命令，但现在等同于默认本地模式。`--lite` 已删除。

启动后访问:

```text
API: http://127.0.0.1:8001
API 文档: http://127.0.0.1:8001/docs
管理端: http://localhost:5173/
MinIO Console: http://127.0.0.1:9001/
```

管理端开发服务只代理 `/api` 到 API；旧的本地文件暴露路径已删除。

## 4. 小程序联调

用微信开发者工具打开:

```text
apps/wechat-miniapp
```

本地联调时可关闭合法域名校验，API 地址使用:

```text
http://127.0.0.1:8001
```

登录必须通过 `wx.login` 换取后端 session，手机号必须通过 `open-type="getPhoneNumber"` 授权。

## 5. 检查与停止

只检查本地命令和关键文件:

```sh
npm run start:local -- --check
```

停止脚本启动的 API、worker 和管理端使用 `Ctrl+C`。Docker 依赖会继续运行，如需停止:

```sh
docker compose -f infra/docker/docker-compose.local.yml down
```

运行时替身边界见 [运行时替身清单](runtime-substitutes.md)。
