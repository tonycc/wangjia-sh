# 轻量应用服务器规范化生产部署设计

## 1. 文档目标

本文定义 AI 装修渲染平台首次部署到腾讯云轻量应用服务器时的规范化生产方案。当前服务器为全新实例，没有需要迁移的历史数据；现阶段采用单机 Docker Compose 架构，但必须从第一天建立可追溯发布、显式数据库迁移、异机备份、健康检查、失败回滚和向腾讯云托管服务平滑演进的边界。

本文只设计生产部署与运维能力，不改变业务范围、API 契约、计费规则或渲染主链路。具体开发必须在本文确认后另行编写plans。2026-08-14 起，ASSET-MODEL-003 在不恢复旧在线 PBR/Blender 渲染链的前提下，增加隔离的 CPU-only 设计模型派生 Worker；其增量约束以[设计模型自动派生优化设计](2026-08-14-design-model-derivation-optimization-design.md)和对应任务计划为准。

## 2. 背景与问题

仓库当前已经具备 API、Admin Web 镜像、生产 Compose、Nginx 配置和 GitHub Actions 发布流程，但仍存在以下生产化缺口：

- 服务器需要完整 Git 仓库，发布依赖 `git pull`。
- 生产服务默认使用 `latest` 镜像，发布版本与回滚目标不够明确。
- API `entrypoint.sh` 在每次启动时执行 Alembic，迁移与应用进程生命周期耦合。
- PostgreSQL、Redis、MinIO 与应用在同一服务器，但没有异机备份与恢复演练闭环。
- `/healthz` 只证明 API 进程存活，不能证明 PostgreSQL、Redis 和必要表结构可用。
- MinIO Bucket 依赖公共读，Nginx `/assets/` 与 API `/storage/` 均未使用服务端凭据读取对象。
- 发布成功只依据容器启动状态，没有关键路径冒烟测试和明确的自动回滚边界。
- `.env.production` 缺少版本化模板与新增变量差异检查。

## 3. 目标与非目标

### 3.1 目标

- 满足资源门槛时，单台 x86_64 轻量应用服务器运行 Nginx、API、Admin Web、通用 Celery、CPU-only 模型派生 Worker、PostgreSQL、Redis 和 MinIO。
- 服务器不保存完整源码和 Git 历史，只保存生产部署包、真实环境变量和运行数据。
- 每个生产镜像都能追溯到唯一 Git SHA。
- 首次部署与后续发布都保证数据库迁移成功后才启动依赖数据库的进程。
- 发布后执行存活、就绪、前端和关键业务冒烟测试；可检测失败时恢复上一镜像版本。
- PostgreSQL 与 MinIO 数据定期备份到私有 COS，并能在全新环境完成恢复。
- MinIO 不需要公开 Bucket；对象访问通过应用代理，并明确单机阶段的性能权衡。
- 环境变量变更可被发现且不会自动覆盖真实密钥。
- 后续切换到腾讯云 PostgreSQL、Redis、COS 或 CVM 时，应用镜像和业务代码不因基础设施地址变化而重做。

### 3.2 非目标

- 本阶段不实现多节点高可用、CLB、自动伸缩或跨可用区容灾。
- 本阶段不引入 Prometheus、Grafana、ELK 等自建重型监控栈。
- 本阶段不实施 PostgreSQL WAL 归档或分钟级时间点恢复。
- 本阶段不购买或接入腾讯云托管 PostgreSQL、Redis；通用业务对象仍使用 MinIO 并异机备份到 COS。设计模型源文件和派生产物是 ASSET-MODEL-003 的专项例外，直接写入独立私有 COS Bucket。
- 本阶段不改变微信小程序发布流程。

## 4. 总体架构

```text
公网用户
   |
   v
Nginx / HTTPS
   |-- /admin/   -> admin-web 容器
   |-- /api/     -> api 容器
   |-- /storage/ -> api 对象代理（Nginx 缓存）
   `-- /healthz  -> api 容器

Docker 内部网络
   |-- migration（一次性）
   |-- api
   |-- admin-web
   |-- celery-worker
   |-- celery-beat
   |-- model-derivation-worker（CPU-only，单并发）
   |-- postgres + 持久化卷
   |-- redis + 持久化卷
   `-- minio + 持久化卷

宿主机 systemd timer
   `-- backup 脚本 -> 私有备份 COS Bucket

API / model-derivation-worker
   `-- 设计模型源与派生产物 -> 私有模型 COS Bucket
```

生产 Compose 必须固定使用 `--project-name wangjia-prod`，避免部署目录或文件名变化导致 Compose 创建新的网络和数据卷。

## 5. 生产部署包

仓库新增 `infra/production/`，作为唯一正式生产部署入口。建议结构如下：

```text
infra/production/
  docker-compose.yml
  .env.production.example
  nginx/
    default.conf
  scripts/
    prepare-host.sh
    bootstrap.sh
    deploy.sh
    rollback.sh
    smoke-test.sh
    check-env.sh
    backup.sh
    restore.sh
```

服务器固定目录为：

```text
/opt/wangjia-sh/
  docker-compose.yml
  .env.production
  .env.production.example
  .release.env
  .release.previous.env
  nginx/
  scripts/
```

其中：

- `.env.production` 保存长期基础设施配置与密钥，权限必须为 `600`。
- `.release.env` 只保存当前 API、Admin Web 与 Model Derivation Worker 的不可变镜像标签，内容固定为：

  ```dotenv
  API_IMAGE=ghcr.io/<owner>/wangjia-sh-api:<git-sha>
  ADMIN_WEB_IMAGE=ghcr.io/<owner>/wangjia-sh-admin-web:<git-sha>
  MODEL_DERIVATION_IMAGE=ghcr.io/<owner>/wangjia-sh-model-derivation:<model-git-sha>
  MODEL_DERIVATION_ENABLED=true
  ```

  其中 API 与 Admin Web 必须使用本次发布的 Git SHA。`MODEL_DERIVATION_IMAGE` 也必须是不可变标签（禁止 `latest`），但在模型相关路径未变更时可复用上一次成功发布的 model SHA，不必与本次 API/Admin SHA 相同。

- `.release.previous.env` 保存上一次成功版本，用于应用镜像回滚。
- `MODEL_DERIVATION_ENABLED=false` 只用于首次三镜像发布回滚到历史两镜像版本：回滚脚本停止候选模型 Worker，同时保持 release 文件仍可被新 Compose 解析；普通成功版本固定为 `true`。
- 真实 `.env.production` 不进入 Git、不由 CI 覆盖、不随发布包回传。
- Admin Web 继续使用 `apps/admin-web/Dockerfile` 构建独立 Nginx 静态文件镜像，并保留 Compose `admin-web` 服务和 `/admin/` 健康检查。

首次 bootstrap 前，由 root 一次性运行 `prepare-host.sh`：创建可通过 SSH 公钥登录、密码锁定的 `wangjia-deploy` 账号，将其加入 Docker group，并把 `/opt/wangjia-sh`、`/var/lib/wangjia-backups` 所有权交给该账号。该账号同时作为 CI SSH 部署账号和备份 systemd service 用户，因此必须使用可登录 shell，不能设置为 `nologin`；日常部署不使用 root，也不授予通用 sudo 权限。

所有生产 Compose 命令必须同时加载长期配置与发布版本，后加载的 `.release.env` 提供镜像变量：

```sh
docker compose \
  --project-name wangjia-prod \
  --file docker-compose.yml \
  --env-file .env.production \
  --env-file .release.env \
  <command>
```

生产 Compose 中 `API_IMAGE`、`ADMIN_WEB_IMAGE` 与 `MODEL_DERIVATION_IMAGE` 必须使用 `${VAR:?message}`，不得为它们提供 `latest` 默认值。

## 6. 镜像与 CI/CD

### 6.1 镜像规则

API 与 Admin Web 每次生产发布必须推送本次 Git SHA 标签：

```text
ghcr.io/<owner>/wangjia-sh-api:<git-sha>
ghcr.io/<owner>/wangjia-sh-admin-web:<git-sha>
```

Model Derivation 拆为两层镜像：

```text
ghcr.io/<owner>/wangjia-sh-blender-runtime:<blender-lts-version>
ghcr.io/<owner>/wangjia-sh-model-derivation:<model-git-sha>
```

- `wangjia-sh-blender-runtime` 仅含固定 Blender LTS 二进制，按 Blender 版本号打不可变标签；仅在 Blender 版本或 `Dockerfile.blender-runtime` 变化时重建。
- `wangjia-sh-model-derivation` 从上述基础镜像 `COPY --from` Blender，再叠加 Python Worker 与业务源码；仅在模型相关路径变化时按本次 Git SHA 重建并推送。
- 模型路径未变时，部署复用 `.release.env` 中既有的 `MODEL_DERIVATION_IMAGE`，不要求与本次 API/Admin SHA 对齐。

可以额外维护 `latest` 供人工查看，但生产 Compose 不得使用 `latest`、浮动分支标签或缺省回退值。

### 6.2 流水线阶段

GitHub Actions 将日常 CI 验证与生产发版解耦为两条工作流：

- **日常 CI（`.github/workflows/ci.yml`）**：在 PR 与推送 `main` 时自动触发，按变更路径执行对应的 `verify-*` 检查，不构建或部署生产镜像；同时通过 `workflow_call` 供生产发布工作流复用。
- **生产发布（`.github/workflows/deploy.yml`）**：仅通过手动 `workflow_dispatch` 触发（先校验目标提交已合入 `origin/main`），按以下顺序执行：

1. `verify`：调用 `ci.yml`（全量校验模式）运行后端测试与 ruff、管理端 typecheck、契约漂移检查、退役路径策略检查，以及部署脚本语法和 Compose 配置检查；勾选 `rebuild_model` 时额外执行模型镜像验收。
2. `build`：构建并推送 API、Admin Web 的 Git SHA 镜像；仅当勾选 `rebuild_model` 时，再构建/推送 Blender runtime 与 `linux/amd64` Model Derivation Git SHA 镜像（模型镜像验收必须真实执行自建 FBX 转换冒烟）。
3. `package`：打包 `infra/production/`，记录部署包版本。
4. `deploy`：通过 SSH/SCP 更新服务器部署包和 `.release.env`，不执行 `git pull`；模型未重建时以 `MODEL_DERIVATION_REUSE=1` 保留既有不可变 model 标签。
5. `smoke`：部署后运行冒烟测试并记录结果。

以上是五个逻辑阶段：workflow 使用独立 `package` job 产出可下载 artifact；`smoke` 为保持候选 release 切换的原子性，由远端 `deploy.sh` 在提交 `.release.env` 前内部执行，workflow 需用注释明确该映射。

生产部署应使用 GitHub Environment 管理生产 Secrets 与发布权限。CI 仅可写部署目录，不应获得服务器 root 密码。

## 7. 数据库迁移生命周期

### 7.1 Compose migration 服务

生产 Compose 增加一次性 `migration` 服务：

- 使用与 API 相同的 Git SHA 镜像。
- 清空默认应用入口行为，显式执行 `uv run alembic upgrade head`。
- `restart: "no"`。
- 等待 PostgreSQL 健康后运行。

核心声明必须明确写成：

```yaml
services:
  migration:
    image: ${API_IMAGE:?API_IMAGE is required}
    entrypoint: []
    command: ["uv", "run", "alembic", "upgrade", "head"]
    restart: "no"
    environment:
      <<: *api-runtime-env
    depends_on:
      postgres:
        condition: service_healthy

  api:
    image: ${API_IMAGE:?API_IMAGE is required}
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
      migration:
        condition: service_completed_successfully
```

`celery-worker`、`celery-beat` 与 `model-derivation-worker` 同样依赖 `migration: condition: service_completed_successfully`。即使修改后的 API `entrypoint.sh` 仅执行 `exec "$@"`，migration 仍显式设置 `entrypoint: []`，避免未来 API 镜像入口变化影响一次性迁移任务。

`api`、`celery-worker`、`celery-beat` 和 `model-derivation-worker` 必须依赖：

```yaml
condition: service_completed_successfully
```

因此首次 `docker compose up -d` 时会先完成迁移，迁移失败则依赖数据库的进程不启动。

### 7.2 后续发布保证

一次性服务完成后，普通 `up -d` 不保证它在每次发布时重新执行。因此发布脚本在更新应用容器前仍必须显式运行：

```sh
docker compose run --rm migration
```

Alembic `upgrade head` 是幂等操作，首次部署或发布流程中因重建而重复执行可以接受。`apps/api/entrypoint.sh` 不再隐式执行迁移，只负责执行传入的应用进程命令。

### 7.3 迁移兼容性

数据库结构变更采用 expand/contract：

1. 先增加向后兼容的新结构。
2. 发布新代码并完成数据回填。
3. 稳定后在后续版本移除旧结构。

自动回滚只回滚应用镜像，不自动执行 Alembic downgrade。破坏性迁移必须在对应plans中单独说明回滚与数据兼容策略。

## 8. 发布、冒烟测试与回滚

### 8.1 发布顺序

1. 校验 `.env.production` 与当前模板。
2. 保存当前 `.release.env` 为 `.release.previous.env`。
3. 将新 Git SHA 写入同目录的 `.release.env.tmp`，校验字段完整并设置权限为 `600`；拉取、迁移和启动候选版本时显式加载该临时文件。
4. 拉取新镜像；在切换应用前执行模型镜像内的 `Blender --version`，确认候选运行时可在当前宿主机启动。
5. 启动或确认 PostgreSQL、Redis、MinIO 健康。
6. 显式运行 migration 服务。
7. 更新 API、Admin Web、通用 Celery Worker、Beat 与 Model Derivation Worker；模型 Worker 固定单并发、单预取、非 root、CPU/内存/PID 限制。
8. 等待容器健康。
9. 执行外部冒烟测试。
10. 成功后执行 `mv .release.env.tmp .release.env` 原子替换当前版本；失败则删除临时文件。只有步骤 7 的应用容器切换已经开始时，才加载 `.release.previous.env` 并重新启动旧应用镜像；步骤 1–6 失败不重建仍在运行的旧应用容器。

`.release.env.tmp` 与 `.release.env` 必须位于同一目录、同一文件系统，确保 `mv` 的原子性。发布脚本不得在冒烟测试完成前直接覆盖 `.release.env`。
`.release.previous.env` 只能在候选镜像拉取、基础服务确认和 migration 全部成功后、应用容器切换前由当前 `.release.env` 生成；预切换失败不得覆盖已有的上一版本指针。

### 8.2 健康与冒烟分层

- `/healthz`：只检查 API 进程存活，不访问外部依赖。
- `/readyz`：检查 PostgreSQL、Redis，并执行能够证明必要表结构存在的只读查询；该运维端点不进入 OpenAPI 业务契约。
- Admin 检查：访问 `/admin/` 并确认静态入口成功返回。
- 认证冒烟：首次 bootstrap 使用 `ADMIN_LOCAL_USERNAME` / `ADMIN_LOCAL_PASSWORD` 创建的初始管理员，通过 Admin Web 的平台登录入口（`client_id=platform-admin-web`）登录并读取 `/api/v1/identity/me` 与 `/api/v1/identity/me/sessions`；首次部署通过后，由管理员创建默认租户下的专用 smoke 用户，后续发布通过 Admin Web 的租户登录入口（`client_id=supply-web`）登录该账号、读取 `/api/v1/identity/me`，并在测试结束后清理本次会话。
- 关键业务冒烟：后续发布使用专用 smoke 用户的同一会话读取 `/api/v1/admin/dashboard/summary`，覆盖认证、权限、数据库查询与核心管理端响应序列化。首次平台管理员不具备租户侧 `analytics:dashboard:read`，因此使用会话列表查询覆盖平台权限与数据库读取链路。
- HTTPS 检查：从宿主机经正式域名访问，不只检查容器内部地址。

专用 smoke 用户只授予 `/api/v1/admin/dashboard/summary` 所需的 `analytics:dashboard:read` 权限及 `render`、`ops` 模块访问，不授予写权限。其用户名和密码保存在 GitHub Production Environment Secrets，不进入 `.env.production`、部署包或 Git。若 smoke 脚本需要在服务器暂存凭据，必须使用权限为 `600` 的临时文件，并通过 `trap` 在脚本退出时删除。

冒烟测试只能发现被覆盖到的故障，不能证明全部业务正确。若新镜像启动成功但未覆盖的业务逻辑错误，自动回滚不会触发；此类问题依赖监控告警与人工回滚。

### 8.3 回滚边界

- 新镜像拉取失败、迁移失败、容器不健康或冒烟失败：发布失败。
- 迁移失败发生在应用切换前时，保留旧应用运行。
- 应用切换后失败时，将 `.release.previous.env` 对应的 API/Admin/Model Derivation 镜像重新启动。
- 通用 Celery Worker 与 Beat 必须和 API 使用相同的 API 镜像 SHA 一并回滚；Model Derivation Worker 使用同一发布 Git SHA 的独立镜像一并回滚。
- 数据库迁移不可逆或旧镜像已不兼容新 schema 时，禁止自动回滚，按plans中的人工处置流程执行。

## 9. 对象存储与访问性能

### 9.1 私有 MinIO

MinIO Bucket 不设置匿名公共读。现有 `/assets/` 直连 MinIO 和匿名 `/storage/` 上游请求需要调整：

- 首次 Compose 启动必须通过幂等的一次性 `minio-init` 服务创建 `OBJECT_STORAGE_BUCKET`；API 与 Worker 在该服务成功退出后启动。

- API 对象代理通过现有 S3/boto3 凭据读取对象。
- Nginx `/storage/` 代理到 API，并启用受控缓存。
- 对象公开 URL 使用稳定域名，不持久化 MinIO 容器地址或服务器私有 IP。
- MinIO `9000/9001` 不暴露公网，管理控制台仅允许本机或 SSH 隧道访问。

### 9.2 性能权衡

私有 Bucket 会使首次图片读取经过 Python API，CPU、连接数和内存开销高于 Nginx 直接代理公共 MinIO。单机低并发阶段接受该成本，并通过 Nginx 缓存减少重复回源。

当图片流量、并发或带宽成为瓶颈时，优先迁移至 COS + CDN 或使用受控签名 URL，而不是继续扩大 Python 代理吞吐。迁移时保持对象 key 和公开域名稳定，避免修改业务表中的资源引用。

### 9.3 设计模型私有 COS

设计模型源文件与派生产物不经过单机 MinIO：API 使用独立 `DESIGN_MODEL_COS_*` 配置签发
浏览器 PUT 并完成 staging 到不可变源对象的收口，模型 Worker 从同一 Bucket 下载源对象并
上传内容寻址 GLB/WebP/manifest。Bucket 使用地域级 endpoint、`virtual` 寻址、版本控制、
默认加密和可信管理端 CORS，不允许公开读。

生产同机模式只支持 `linux/amd64`，发布前检查至少 4 vCPU、8 GiB 宿主机内存和 3 GiB Docker
盘可用空间；转换容器默认限制 2 CPU / 4 GiB / 256 PID，Celery `concurrency=1`、
`prefetch=1`。资源不足时停止本机模型 Worker，将同一不可变镜像迁到同地域 x86_64 CVM；
不得通过降低 Artifact Profile 硬预算或在 ARM 上使用 QEMU 来绕过验收。

## 10. 备份与完整恢复

### 10.1 PostgreSQL

- 每 6 小时执行一次 `pg_dump --format=custom`。
- 备份先写入受限临时目录，校验非空和可读取后上传私有 COS。
- 初期恢复点目标 RPO 为最多约 6 小时；不承诺分钟级恢复。
- 保留最近 7 天内的全部 6 小时备份，并额外保留最近 4 周每周备份和最近 6 个月每月备份。
- 数据增长导致 `pg_dump` 时间或负载不可接受时，进入 B 方案，使用腾讯云 PostgreSQL 的备份/PITR 能力，不在轻量服务器上继续堆叠 WAL 运维复杂度。

### 10.2 COS 命名与对象前缀

备份使用独立私有 COS Bucket。完整 Bucket 名遵循腾讯云 `<BucketName-APPID>` 规则：

```text
wangjia-prod-backup-<region>-<APPID>
```

Bucket 所在地域与轻量应用服务器保持一致，创建后不得复用于开发或测试环境。`.env.production` 增加稳定的 `BACKUP_SOURCE_ID`，建议使用轻量应用服务器实例 ID，不使用可能变化的显示名称。对象前缀约定为：

```text
<BACKUP_SOURCE_ID>/postgres/6hourly/
<BACKUP_SOURCE_ID>/postgres/weekly/
<BACKUP_SOURCE_ID>/postgres/monthly/
<BACKUP_SOURCE_ID>/minio/
<BACKUP_SOURCE_ID>/restore-tests/
```

同一账号下 Bucket 名需要唯一且创建后不能改名；实际命名与长度限制以腾讯云 COS 存储桶命名规范为准。

### 10.3 MinIO

- 使用 `mc mirror` 将本地 Bucket 增量同步到私有 COS Bucket。
- COS Bucket 启用适当的版本控制、服务端加密和生命周期规则。
- 同步失败必须产生告警，不得以本地 MinIO 健康代替异机备份成功。

### 10.4 Redis

Redis 用于缓存和 Celery 队列，不作为业务事实数据源。可启用本地 RDB/AOF 处理短时重启，但完整灾难恢复不依赖 Redis 备份；恢复前应停止生产者并确认任务的幂等或补偿策略。

### 10.5 恢复闭环

恢复脚本必须能在一台全新服务器完成：

1. 安装并校验 Docker、Compose 与 Nginx。
2. 恢复部署包、固定镜像 SHA 和加密保管的生产环境配置。
3. 创建全新 PostgreSQL、Redis、MinIO 卷。
4. 使用 `pg_restore` 恢复 PostgreSQL。
5. 从 COS 镜像恢复 MinIO 对象。
6. 恢复模型 COS 凭据并只读抽查数据库所引用的源对象和派生产物仍存在；模型对象本身已直接位于跨主机 COS，不复制回本地卷。
7. 显式执行 migration。
8. 启动应用并运行完整冒烟测试。

每月至少执行一次恢复演练。`CONFIG_ENCRYPTION_KEY`、JWT 密钥、对象存储密钥和管理员凭据必须独立加密备份，不能只存在原服务器或与明文数据备份放在同一位置。

## 11. 环境变量演进

`infra/production/.env.production.example` 是生产变量模板，包含：

- `ENV_SCHEMA_VERSION`。
- 所有必填变量及生成说明。
- 可选变量、默认值与用途说明。
- 备份目标 Bucket、地域和稳定的 `BACKUP_SOURCE_ID`。
- 设计模型 COS、Worker 资源门槛、容器限制与转换超时。
- API/Admin/Model Derivation 镜像变量只在 `.release.env` 中维护，不与长期密钥混放。

发布脚本执行差异检查：

- 缺少必填变量：阻止发布。
- 缺少可选变量：警告并展示默认行为。
- 存在模板已删除的旧变量：警告但不自动删除。
- 模板版本落后：阻止发布并要求人工审阅新增变量。

Compose 对必填变量使用 `${VAR:?message}`，避免空密钥或空密码静默启动。发布脚本不得自动覆盖、删除或打印真实密钥。

备份目标与模型目标 Bucket、COS Endpoint、SecretID/SecretKey 及 `BACKUP_SOURCE_ID` 属于正式生产 bootstrap 的必填项。宿主机准备可以在 COS 尚未就绪时提前完成，但缺少异机备份或模型私有存储配置的实例不得通过 bootstrap 并被标记为生产就绪。

## 12. 监控、日志与安全

### 12.1 监控告警

使用腾讯云轻量应用服务器自带监控与外部 HTTP 探测，至少覆盖：

- CPU、内存、系统盘和公网流量。
- 宿主机存活、Docker 服务状态。
- `/healthz`、`/readyz`、`/admin/` 和正式 HTTPS 域名。
- PostgreSQL、Redis、MinIO 与 Model Derivation Worker 容器健康。
- 模型任务耗时、失败码、Worker 重启/OOM、临时磁盘和转换期间其他核心服务健康。
- 备份生成、校验和 COS 上传结果。
- TLS 证书剩余有效期。

建议阈值：磁盘 70% 预警、85% 严重；内存连续 5 分钟超过 85%；API 连续 3 次探测失败；证书剩余不足 20 天。

### 12.2 日志

Docker 日志必须轮转，初始建议单文件 10 MB、最多 5 个文件。应用日志不得包含密钥、访问令牌、真实手机号或未脱敏的业务数据。

### 12.3 网络与主机安全

- 公网仅开放 `22/80/443`。
- SSH 使用密钥认证，关闭密码登录；`22` 尽量限制为管理 IP。
- PostgreSQL、Redis、MinIO、API、Admin 端口只绑定 Docker 网络或 `127.0.0.1`。
- MinIO 控制台不开放公网。
- Nginx 统一终止 HTTPS，并设置合理的上传大小、超时和安全响应头。
- 每月执行系统与 Docker 安全更新，更新前先确认异机备份可用。

## 13. 向 B 方案演进

当单机资源、数据可靠性或恢复目标不再满足要求时，按以下顺序演进：

1. 创建同地域腾讯云 PostgreSQL、Redis 与 COS。
2. 若应用仍在轻量服务器，通过云联网打通托管数据库 VPC；更推荐迁移应用到同 VPC 的 CVM。
3. 暂停写入并等待 Celery 队列清空。
4. 使用 `pg_dump/pg_restore` 将 PostgreSQL 迁入托管实例。
5. 使用对象同步工具将 MinIO 数据迁入 COS。
6. Redis 队列不迁移，确认无待处理任务后切换连接。
7. 更新环境变量中的数据库、Redis、S3 Endpoint、Region、Bucket 和凭据。
8. 显式运行 migration，启动同一 Git SHA 镜像并完成冒烟测试。
9. 切换对象访问域名或 CDN，保留旧环境作为短期回退。

应用继续使用标准 PostgreSQL、Redis 与 S3 接口，因此 B 方案切换主要发生在基础设施和配置层。

## 14. 主要影响文件

预计实施涉及：

- `.github/workflows/`：验证、构建、部署流水线。
- `infra/production/`：新增生产部署包。
- `infra/model-derivation/`：固定 Blender LTS、真实构建冒烟和非 root CPU-only Worker 镜像。
- `infra/docker/docker-compose.prod.yml`：标记旧入口或收敛迁移说明，避免双生产入口。
- `infra/nginx/default.conf`：与新生产 Nginx 配置职责对齐。
- `scripts/deploy.sh`：替换或迁移为新的 bootstrap/deploy 职责。
- `apps/api/entrypoint.sh`：移除隐式迁移。
- `apps/api/app/main.py`：新增 readiness 与私有对象读取。
- `apps/api/tests/`：健康、就绪、存储代理与启动顺序相关测试。
- `apps/admin-web/Dockerfile`：保留独立 Admin 静态镜像构建，按需加固依赖安装方式。
- `docs/development/runbooks/`：本地开发、运行时替身、静态扫描与管理端验收清单。
- `docs/release/runbooks/`：生产部署、发布、回滚、备份恢复和 A→B 演进手册。

## 15. 验证与验收

实施完成后必须验证：

- 后端 pytest 与 ruff 通过。
- 管理端、微信小程序 typecheck 通过。
- OpenAPI 契约漂移检查通过。
- `docker compose config` 在完整模板下通过，缺少必填变量时明确失败。
- 所有 Shell 脚本通过 `bash -n` 或 `sh -n`。
- 全新环境执行 `up -d` 时，migration 成功后 API、Worker、Beat 才启动。
- migration 失败时依赖服务不启动。
- Admin Web 镜像和 `/admin/` 正常。
- 私有 MinIO Bucket 下上传、读取、缓存和 404 行为正确。
- 发布失败时恢复 API、Admin、Worker、Beat 的上一 Git SHA。
- 删除并重建应用容器后，PostgreSQL 与 MinIO 数据仍存在。
- 能从 COS 备份在全新卷中恢复数据库与对象，并通过冒烟测试。
- 服务器部署目录不包含完整源码、`.git` 或真实密钥的非必要副本。

## 16. 已确认决策

- 当前阶段采用单台轻量应用服务器，不立即购买托管数据库与 Redis。
- 使用生产加固的 A 方案，并保留向 B 方案迁移边界。
- PostgreSQL 初期采用每 6 小时 `pg_dump`，不引入 WAL 归档。
- MinIO 数据通过 `mc mirror` 备份到私有 COS。
- 首次部署使用 Compose migration 依赖链，后续发布仍显式运行 migration。
- 对象 Bucket 取消公共读，接受首次图片请求经过 API 的单机阶段成本，并由 Nginx 缓存缓解。
- Admin Web 保持独立镜像、独立服务和独立健康检查。
- 自动回滚只覆盖可被健康检查和冒烟测试发现且 schema 兼容的应用故障。
