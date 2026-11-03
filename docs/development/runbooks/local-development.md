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
AI_INTERIOR_LOCAL_TIMEZONE=Asia/Shanghai
AI_INTERIOR_DATABASE_URL=postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior
AI_INTERIOR_LOCAL_REDIS_PORT=16379
AI_INTERIOR_REDIS_URL=redis://127.0.0.1:16379/0
AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND=celery
AI_INTERIOR_OBJECT_STORAGE_BACKEND=s3
# 配置加密主密钥（保护后台存储的业务密钥）。生成: openssl rand -base64 32 | tr '+/' '-_'
AI_INTERIOR_CONFIG_ENCRYPTION_KEY=请写入本机生成的加密主密钥
```

管理端登录:

```sh
AI_INTERIOR_ADMIN_LOCAL_USERNAME=local-admin
AI_INTERIOR_ADMIN_LOCAL_PASSWORD=请写入本机私密密码
AI_INTERIOR_ADMIN_LOCAL_DISPLAY_NAME=本地管理员
```

业务运营配置不再写入 env —— 启动后在管理端「配置」页统一设置:

- AI 供应商 + 密钥（OpenAI / 万相 model/endpoint/key）
- 微信 AppID / AppSecret / 订阅消息模板 ID
- 酷家乐 mode + app_key/app_secret
- 每日免费额度、渲染过期/扫描参数、运营开关

其中密钥在数据库中加密存储（由 `AI_INTERIOR_CONFIG_ENCRYPTION_KEY` 保护）。

S3 兼容对象存储:

```sh
AI_INTERIOR_OBJECT_STORAGE_BUCKET=ai-interior-local
AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL=http://127.0.0.1:9000
AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL=http://127.0.0.1:9000/ai-interior-local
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

脚本会启动 PostgreSQL、Redis、执行迁移、启动 API 和通用 Celery worker，并通过本地 Compose
构建和启动独立的 `model-derivation` Worker。本地 MinIO 服务使用 `pgsty/silo` 镜像：Docker Hub
已删除 `minio/minio`，该镜像保持相同的 `server /data` 启动方式和 `/minio/health/ready`。当对象存储 endpoint 为空或指向
`localhost:9000` / `127.0.0.1:9000` 时，脚本会自动启动本地 MinIO、创建
`AI_INTERIOR_OBJECT_STORAGE_BUCKET` 对应的 bucket，并把容器内对象存储地址切换为
`http://minio:9000`。MinIO 通过服务端全局 CORS 配置允许本地管理端直传；社区版不使用
Bucket 级 `PutBucketCors`。管理端开发服务器需在另一个终端执行 `npm run dev:admin`。

生产 Compose `infra/production/docker-compose.yml` 仍钉
`minio/minio:RELEASE.2025-04-22T22-12-26Z` 和
`minio/mc:RELEASE.2025-04-16T18-13-26Z`，这次不改生产部署。这两个标签已无法从
Docker Hub 拉取；已缓存过镜像的生产主机可以继续用，新机器需要单独的镜像迁移。

Compose Redis 默认映射到宿主机 `16379`，API 和通用 Worker 使用
`redis://127.0.0.1:16379/0`，模型派生 Worker 在 Compose 网络内使用
`redis://redis:6379/0`；三者实际连接同一个 Redis 实例。这样可避开本机已有的 `6379` 服务。
如需覆盖宿主机端口，请同时通过 `AI_INTERIOR_LOCAL_REDIS_PORT` 配置；启动脚本会统一派生容器内地址。

启动脚本默认将宿主机 API、通用 Celery worker 和容器模型 Worker 的时区统一为
`Asia/Shanghai`，避免 Celery 将时区差误报为系统时钟漂移；可通过
`AI_INTERIOR_LOCAL_TIMEZONE` 覆盖。通用 Worker 在本地使用单进程 `solo` 池，避免 macOS
停止 `prefork` 子进程时产生清理异常；模型转换仍由独立 Docker Worker 执行，生产部署配置不受影响。

如果 `apps/api/.env` 已配置腾讯云 COS endpoint，自动模式会继续使用 COS。需要强制切回本地
MinIO 时，将对象存储 endpoint、public base URL、bucket、region 和 addressing style 分别设为
`http://127.0.0.1:9000`、`http://127.0.0.1:9000/ai-interior-local`、
`ai-interior-local`、`us-east-1` 和 `path`，访问密钥使用本地 Compose 的 MinIO 凭据，然后
重启 `npm run start:local`。

模型 Worker 首次启动会构建固定 Blender LTS 的 `linux/amd64` 镜像，构建过程中会执行真实
FBX/OBJ/ZIP 转换冒烟；后续启动复用 Docker 构建缓存。Apple Silicon 可用于本地模拟验收，但速度
会明显慢于 x86_64；生产环境仍禁止通过 QEMU 承载模型转换。

如需显式启用本地 MinIO:

```sh
scripts/start-local.sh --with-minio
```

如果要连接外部 S3 兼容对象存储而不是本地 MinIO:

```sh
scripts/start-local.sh --no-minio
```

仅需 API 和通用 Worker、希望暂时跳过 Blender 镜像构建时：

```sh
scripts/start-local.sh --no-model-derivation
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

用微信开发者工具打开小程序独立仓库 `wangjia-sh-app` 的本地 clone:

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

停止脚本启动的 API 和通用 worker 使用 `Ctrl+C`。Docker 依赖和模型派生 Worker 会继续运行，
如需全部停止:

```sh
docker compose -f infra/docker/docker-compose.local.yml \
  --profile object-storage --profile model-derivation down
```

查看本地模型转换日志：

```sh
docker compose -f infra/docker/docker-compose.local.yml \
  --profile model-derivation logs -f model-derivation-worker
```

运行时替身边界见 [运行时替身清单](runtime-substitutes.md)。
