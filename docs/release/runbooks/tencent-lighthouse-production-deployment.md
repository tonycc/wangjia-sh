# 腾讯云轻量应用服务器生产部署操作手册

本文是当前项目生产部署的唯一顺序式操作入口，适用于一台全新的腾讯云轻量应用服务器。请从第 1 步开始逐项执行，不要跳过成功标准。服务器只保存 `infra/production/` 生成的部署包、真实环境变量和 release 状态，不拉取完整项目源码。设计模型 FBX 自动派生使用独立 CPU-only Worker 镜像；它只负责离线资产 ETL，不属于用户效果图的在线 AI 渲染链。

后续如果单机资源不足，再参考[单机 A 方案向托管 B 方案演进](production-a-to-b-migration.md)。

AI 渲染当前只允许按
受控生产环境上线执行：首次部署和升级必须以
recovery `off` 启动，普通租户保持关闭；专用租户的真实供应商调用必须另行冻结批次并
取得明确授权。D6-C C2/C3 已延期，不得把部署成功写成阶段 C `GO` 或公开自动交付完成。

## 0. 使用规则与占位符

命令前会标明执行位置：

- **腾讯云控制台**：在浏览器中操作。
- **本地电脑**：保存源码和 SSH 私钥的受信任工作站。
- **GitHub**：仓库 Settings 或 Actions 页面。
- **服务器 root**：通过腾讯云终端或 root SSH 执行。
- **服务器部署用户**：以 `wangjia-deploy` 登录后执行。

先记录以下值，执行命令时替换尖括号占位符：

| 占位符 | 含义 | 示例 |
| --- | --- | --- |
| `<SERVER_IP>` | 轻量服务器公网 IP | `203.0.113.10` |
| `<PRODUCTION_DOMAIN>` | 已备案的生产域名 | `app.example.com` |
| `<OPS_EMAIL>` | 证书到期通知邮箱 | `ops@example.com` |
| `<GITHUB_OWNER>` | GitHub 仓库所有者 | `example-org` |
| `<FULL_GIT_SHA>` | 本次发布的完整 40 位 Git SHA | `0123...cdef` |
| `<RUN_ID>` | 首次构建成功的 GitHub Actions Run ID | `123456789` |
| `<GITHUB_USER>` | 可读取 GHCR 私有镜像的账号 | `deploy-bot` |
| `<COS_ENDPOINT>` | COS 地域级 S3 兼容 endpoint；脚本强制 virtual-hosted-style | `https://cos.ap-guangzhou.myqcloud.com` |
| `<COS_BUCKET>` | 带 APPID 后缀的私有 Bucket 名 | `wangjia-backup-1250000000` |
| `<MODEL_COS_BUCKET>` | 设计模型源文件与派生产物的私有 Bucket | `wangjia-models-1250000000` |
| `<BACKUP_SOURCE_ID>` | 当前服务器的唯一备份来源标识 | `lighthouse-guangzhou-01` |
| `<POSTGRES_USER>` / `<POSTGRES_DB>` | `.env.production` 中的数据库用户和库名 | `ai_interior` |
| `<OBJECT_STORAGE_BUCKET>` | `.env.production` 中的业务对象桶 | `ai-interior-prod` |
| `<SMOKE_USERNAME>` / `<SMOKE_TENANT_ID>` | 专用 smoke 用户和默认租户 ID | 创建用户后记录 |
| `<LATEST_TEST_DUMP_KEY>` | COS 中最新测试 dump 的完整对象 key | 第 11.2 步获取 |

安全约束：

- 不要把 SSH 私钥、GHCR Token、数据库密码、JWT 密钥或 COS Secret 写入聊天、Git、截图和工单。
- `.env.production`、`.release.env` 必须保持权限 `600`。
- 任一步成功标准未满足时先停止，不要继续执行后续步骤。

## 1. 创建并检查腾讯云资源

### 1.1 创建轻量服务器

**执行位置：腾讯云控制台**

1. 创建中国内地轻量应用服务器，选择 Ubuntu LTS `x86_64` 系统镜像；当前固定 Blender 运行时不支持在 ARM 实例上生产运行。
2. 设计模型 Worker 与 API 同机时，实例至少准备 `4 vCPU / 8 GiB`，并为 Docker 数据目录保留至少 `3 GiB` 可用空间；低于该规格时先升级实例或把 Worker 迁移到同地域独立 x86_64 CVM，不要用 QEMU 硬撑生产转换。
3. 记录公网 IP，并确认系统盘容量满足当前数据、约 707 MB 的模型 Worker 镜像、单任务临时文件与后续镜像增长需求。
4. 如果需要使用该实例办理备案，确认购买时长与剩余有效期满足腾讯云当前备案要求，参见[备案云资源](https://cloud.tencent.com/document/product/243/18908)。

成功标准：服务器状态为“运行中”，可通过腾讯云 Web 终端登录。

### 1.2 配置防火墙

**执行位置：腾讯云控制台 → 轻量应用服务器 → 防火墙**

仅保留以下入站端口：

| 端口 | 用途 | 来源 |
| --- | --- | --- |
| `22/TCP` | SSH | 固定运维出口 IP，避免 `0.0.0.0/0` |
| `80/TCP` | HTTP 与证书签发 | 全部 IPv4/IPv6 |
| `443/TCP` | HTTPS | 全部 IPv4/IPv6 |

不要开放 PostgreSQL、Redis、API 或 Admin 的内部端口。轻量服务器防火墙的官方操作说明见[管理防火墙模板](https://cloud.tencent.com/document/product/1207/96198)。

成功标准：公网只能访问计划中的 `22/80/443`。

### 1.3 完成域名、备案与解析

**执行位置：腾讯云控制台**

1. 准备已实名认证且主体一致的域名。
2. 中国内地服务器应先完成 ICP 备案或接入备案；未完成前不要正式开放网站。参考[腾讯云备案场景](https://cloud.tencent.com/document/product/243/18910)。
3. 在 DNSPod 添加 `<PRODUCTION_DOMAIN>` 的 A 记录，指向 `<SERVER_IP>`。
4. 等待解析生效。

**执行位置：本地电脑**

```bash
dig +short <PRODUCTION_DOMAIN>
```

成功标准：命令返回 `<SERVER_IP>`。

### 1.4 创建 COS 主业务/备份/模型 Bucket 与 CAM 凭据

**执行位置：腾讯云控制台 → 对象存储 COS**

1. 创建与服务器同地域的私有备份 Bucket `<COS_BUCKET>`。
2. 另建私有设计模型 Bucket `<MODEL_COS_BUCKET>`，用于不可变 FBX/OBJ/ZIP 源对象、GLB/WebP 派生产物和 manifest；不要与公开图片 Bucket 混用。
3. 另建私有主业务 Bucket `<PRIMARY_COS_BUCKET>`，存放效果图、产品图、户型原始数据和导出文件；对象只经 API `/storage` 签名代理对外，无需 CORS，不配置公开读。
4. 三个 Bucket 均开启版本控制；官方路径见[版本控制配置](https://cloud.tencent.com/document/product/436/19884)。
5. 开启默认服务端加密，建议使用 SSE-COS；原理与可选方式见[数据安全性提升](https://cloud.tencent.com/document/product/436/118303)。
6. 为备份设置保留周期；为模型 Bucket 设置仅清理未完成分块上传和经确认的孤儿对象的生命周期规则，不自动删除数据库仍引用的内容寻址产物。
7. 模型 Bucket CORS 只允许可信管理端 Origin 的 `PUT/GET/HEAD`，允许 `Content-Type`、boto3 预签名实际要求的 `x-amz-meta-upload-intent-id` 及业务使用的 `x-cos-meta-*` 请求头，并暴露 `ETag`；不配置公开读。

**执行位置：腾讯云控制台 → 访问管理 CAM**

1. 创建备份专用子用户或可生成永久 API 密钥的专用身份。
2. 只允许其列出目标 Bucket，并读写 `<BACKUP_SOURCE_ID>/` 前缀下的对象。
3. 记录 SecretId 和 SecretKey，立即放入密码管理器。

最小权限至少包含：

- Bucket 读取：`cos:GetBucket`、`cos:HeadBucket`、`cos:ListMultipartUploads`。
- 对象读取：`cos:GetObject`、`cos:HeadObject`。
- 对象写入：`cos:PutObject`。
- 分块上传：`cos:InitiateMultipartUpload`、`cos:UploadPart`、`cos:CompleteMultipartUpload`、`cos:AbortMultipartUpload`、`cos:ListParts`。

Bucket 读取权限作用于 `<COS_BUCKET>`，对象权限只作用于 `<COS_BUCKET>/<BACKUP_SOURCE_ID>/*`。备份流程不需要删除 COS 对象，不授予 `cos:DeleteObject`。

为模型链路创建另一组 CAM 凭据，只允许 `<MODEL_COS_BUCKET>/design-assets/*`：API 需要
`GetObject`、`HeadObject`、`PutObject` 和 `DeleteObject`（删除仅用于已确认上传后的 staging
对象）；模型 Worker 需要 `GetObject`、`HeadObject` 和 `PutObject`，不授予 Bucket 策略修改、
公开 ACL 或跨 Bucket 权限。当前 Compose 为 API 与 Worker 注入同一组模型凭据，因此生产可先
使用上述权限并把进一步拆分 API/Worker 身份列为后续加固项。

为主业务 Bucket 创建第三组 CAM 凭据，只允许 `<PRIMARY_COS_BUCKET>`：Bucket 级 `GetBucket`、
`HeadBucket`，对象级 `GetObject`、`HeadObject`、`PutObject`、`DeleteObject` 以及上述分块上传权限；
不授予 `PutObjectACL`、公开读或跨 Bucket 权限。

COS 支持资源级 CAM 授权，权限粒度说明见[CAM 对象存储授权](https://cloud.tencent.com/document/product/598/69901)。
2024 年后创建的 Bucket 不支持 path-style；应用与运维脚本均使用 virtual-hosted-style，规则见[腾讯云 COS 域名合规问题](https://cloud.tencent.com/document/product/436/102489)。`COS_BACKUP_ENDPOINT` 保持地域级 endpoint，不要在其中重复填写 Bucket 名。

成功标准：已获得 `<COS_ENDPOINT>`、三个 Bucket、三组 CAM 凭据和 `<BACKUP_SOURCE_ID>`；三个 Bucket 均保持私有，模型 Bucket 的浏览器预签名 PUT CORS 已配置。

## 2. 触发首次镜像和部署包构建

生产服务器不编译项目。GitHub Actions 负责验证源码、构建 GHCR 镜像并生成部署包。

发布 verify 会执行 `npm run check:ai-render-retired-paths`，确认部署依赖和跟踪文件中没有
已删除的 Liblib、旧 Refiner、单图控制、PBR/Blender 在线渲染链或高置信度密钥。允许保留的
历史 migration、负向测试、Q0-Q3 shadow、glTF PBR 和 UI shadow 边界见
AI 渲染旧链静态退出检查。该检查失败时不得构建或
发布镜像。`infra/model-derivation/` 中固定版本的 Blender 是隔离的离线设计资产转换器，不是
上述退出检查所禁止的在线渲染回退。

**执行位置：GitHub**

1. 确认待部署代码已经进入 `main`。
2. 暂时不要创建值为 `true` 的仓库变量 `PRODUCTION_BOOTSTRAPPED`。
3. 在 Actions 中运行 `Build and Deploy Production`。
4. 等待 `verify`、`build`、`package` 成功；此时 `deploy` 被跳过是正常现象。
5. 记录 Run ID、完整 Git SHA，并确认 artifact 名称为 `production-deploy-<FULL_GIT_SHA>`。

成功标准：API、Admin Web、Model Derivation 三个 GHCR 镜像和部署 artifact 均对应同一个完整 Git SHA；Model Derivation 镜像平台为 `linux/amd64`，构建阶段的真实 FBX 转换冒烟已通过。

## 3. 安装服务器基础依赖

**执行位置：服务器 root**

```bash
apt-get update
apt-get install -y ca-certificates curl jq nano nginx certbot python3-certbot-nginx openssl
curl -fsSL https://get.docker.com | sh
systemctl enable --now docker nginx
docker --version
docker compose version
nginx -v
```

成功标准：Docker、Docker Compose、Nginx 均输出版本，`systemctl status docker nginx` 无失败状态。

## 4. 创建部署密钥并上传首次部署包

### 4.1 生成专用 SSH 密钥

**执行位置：本地电脑**

```bash
ssh-keygen -t ed25519 -f ~/.ssh/wangjia-deploy -C wangjia-production-deploy
chmod 600 ~/.ssh/wangjia-deploy
```

私钥 `~/.ssh/wangjia-deploy` 只能保存在受信任工作站和 GitHub Production Environment Secret；公钥可以上传服务器。

### 4.2 下载 artifact

**执行位置：本地电脑**

使用 GitHub CLI：

```bash
gh run download <RUN_ID> -n production-deploy-<FULL_GIT_SHA>
ls -lh production-deploy-<FULL_GIT_SHA>.tar.gz
```

也可以从 GitHub Actions 页面下载并解压外层 artifact，最终必须得到 `production-deploy-<FULL_GIT_SHA>.tar.gz`。

### 4.3 上传部署包与公钥

**执行位置：服务器 root**

```bash
mkdir -p /root/bootstrap
```

**执行位置：本地电脑**

```bash
scp production-deploy-<FULL_GIT_SHA>.tar.gz \
  ~/.ssh/wangjia-deploy.pub \
  root@<SERVER_IP>:/root/bootstrap/
```

成功标准：服务器 `/root/bootstrap/` 中存在 tar 包和 `wangjia-deploy.pub`。

## 5. 准备宿主机和部署账号

**执行位置：服务器 root**

```bash
mkdir -p /root/bootstrap/package
tar -xzf /root/bootstrap/production-deploy-<FULL_GIT_SHA>.tar.gz \
  -C /root/bootstrap/package
/root/bootstrap/package/scripts/prepare-host.sh \
  /root/bootstrap/wangjia-deploy.pub
runuser -u wangjia-deploy -- tar -xzf \
  /root/bootstrap/production-deploy-<FULL_GIT_SHA>.tar.gz \
  -C /opt/wangjia-sh
```

脚本会创建 `wangjia-deploy`、配置公钥、加入 Docker group、安装 Nginx 配置、创建备份目录并启用备份 timer。该账号的密码字段设置为不可匹配但非锁定的 `NP`，从而禁止密码登录并保留 SSH 公钥登录；不授予通用 sudo。Docker group 本身等价于高权限。

替换 Nginx 域名：

```bash
sed -i 's/server_name _;/server_name <PRODUCTION_DOMAIN>;/' \
  /etc/nginx/conf.d/wangjia.conf
nginx -t
systemctl reload nginx
```

**执行位置：本地电脑**

```bash
ssh -i ~/.ssh/wangjia-deploy wangjia-deploy@<SERVER_IP> 'id && docker compose version'
```

成功标准：SSH 公钥登录成功，输出包含 `docker` 用户组，Nginx 配置测试通过。

确认新账号登录正常后，再禁用 SSH 密码和 root 远程登录。操作时保留当前 root 会话，先不要关闭：

**执行位置：服务器 root**

```bash
install -d -m 0755 /etc/ssh/sshd_config.d
printf '%s\n' \
  'PasswordAuthentication no' \
  'KbdInteractiveAuthentication no' \
  'PermitRootLogin no' \
  > /etc/ssh/sshd_config.d/99-wangjia-hardening.conf
sshd -t
systemctl reload ssh
```

另开一个本地终端重新验证 `wangjia-deploy` 能登录，确认成功后再退出原 root 会话。若 `sshd -t` 失败，禁止 reload，先修正配置。

## 6. 创建生产环境配置

### 6.1 创建文件

**执行位置：服务器部署用户**

```bash
ssh -i ~/.ssh/wangjia-deploy wangjia-deploy@<SERVER_IP>
cd /opt/wangjia-sh
cp .env.production.example .env.production
cp .release.env.example .release.env
chmod 600 .env.production .release.env
```

### 6.2 生成密钥

普通随机密钥可多次执行以下命令分别生成，不要复用：

```bash
openssl rand -hex 32
```

`CONFIG_ENCRYPTION_KEY` 必须是 Fernet 可接受的 URL-safe Base64 32 字节密钥：

```bash
openssl rand -base64 32 | tr '+/' '-_'
```

### 6.3 编辑 `.env.production`

**执行位置：服务器部署用户**

```bash
nano /opt/wangjia-sh/.env.production
```

至少逐项替换：

- PostgreSQL、JWT、手机号哈希、配置加密和初始管理员密码。
- `PUBLIC_API_BASE_URL=https://<PRODUCTION_DOMAIN>`。
- `CORS_ALLOWED_ORIGINS=https://<PRODUCTION_DOMAIN>`；如有多个可信前端域名，按后端支持格式填写，不使用 `*`。
- COS endpoint、Bucket、SecretId、SecretKey、`BACKUP_SOURCE_ID`。
- `DESIGN_MODEL_COS_*`：填写模型专用 Bucket/CAM，endpoint 使用地域级地址，寻址方式保持 `virtual`。
- `MODEL_DERIVATION_*`：同机部署固定保留默认 `4 vCPU / 8 GiB` 宿主机门槛、`2 CPU / 4g` 容器限制、单并发和 `1200s` 转换超时；本阶段不执行服务器并发压力和资源峰值测试，如需调整必须单独评审配置及故障隔离影响。
- `OBJECT_STORAGE_COS_*`：填写主业务专用私有 Bucket/CAM，不得与模型、备份 Bucket 相同。

### 6.4 编辑 `.release.env`

```bash
nano /opt/wangjia-sh/.release.env
```

内容必须使用同一个完整 Git SHA：

```dotenv
API_IMAGE=ghcr.io/<GITHUB_OWNER>/wangjia-sh-api:<FULL_GIT_SHA>
ADMIN_WEB_IMAGE=ghcr.io/<GITHUB_OWNER>/wangjia-sh-admin-web:<FULL_GIT_SHA>
PLAN_WEB_IMAGE=ghcr.io/<GITHUB_OWNER>/wangjia-sh-plan-web:<FULL_GIT_SHA>
MODEL_DERIVATION_IMAGE=ghcr.io/<GITHUB_OWNER>/wangjia-sh-model-derivation:<FULL_GIT_SHA>
MODEL_DERIVATION_ENABLED=true
```

### 6.5 登录 GHCR 并校验配置

创建仅有 `read:packages` 权限且可读取当前私有包的 GHCR Token，然后执行：

```bash
read -r -s -p 'GHCR token: ' GHCR_TOKEN
printf '%s' "$GHCR_TOKEN" | docker login ghcr.io \
  -u '<GITHUB_USER>' --password-stdin
unset GHCR_TOKEN
./scripts/check-env.sh .env.production .env.production.example
./scripts/check-model-derivation-host.sh .env.production
```

成功标准：输出 `Production environment validation passed.`，两个文件权限均为 `600`：

```bash
stat -c '%a %U:%G %n' .env.production .release.env
```

## 7. 首次启动并验证 HTTP

**执行位置：服务器部署用户**

```bash
cd /opt/wangjia-sh
./scripts/bootstrap.sh
```

bootstrap 会先执行 x86_64/CPU/内存/Docker 磁盘预检，拉取三个应用镜像，并在候选模型镜像内执行 `Blender --version` 以捕获宿主机指令集或运行库不兼容；随后实测主业务 COS Bucket 的读写列删权限，启动 PostgreSQL/Redis、执行 migration、启动 API/Admin/通用 Worker/Beat/Model Derivation Worker，并使用初始平台管理员执行认证冒烟。

检查容器与端点：

```bash
docker compose --project-name wangjia-prod \
  --file docker-compose.yml \
  --env-file .env.production \
  --env-file .release.env ps -a
curl -fsS http://127.0.0.1/healthz
curl -fsS http://127.0.0.1/readyz
curl -fsS http://127.0.0.1/admin/ -o /dev/null
```

成功标准：migration 成功退出；API、Admin、PostgreSQL、Redis 和 `model-derivation-worker` healthy；通用 Worker、Beat 正常运行；Blender 输出固定 LTS 版本；三个 curl 均成功。

失败时不要重复运行迁移或删除数据卷，先查看：

```bash
docker compose --project-name wangjia-prod \
  --file docker-compose.yml \
  --env-file .env.production \
  --env-file .release.env logs --tail=200 api postgres migration model-derivation-worker
```

## 8. 配置 HTTPS

确认 DNS 已生效且腾讯云防火墙开放 `80/443`。

**执行位置：服务器 root**

```bash
certbot --nginx -d <PRODUCTION_DOMAIN> --redirect \
  --agree-tos -m <OPS_EMAIL>
nginx -t
systemctl reload nginx
certbot renew --dry-run
curl -fsS https://<PRODUCTION_DOMAIN>/healthz
curl -fsS https://<PRODUCTION_DOMAIN>/readyz
curl -fsS https://<PRODUCTION_DOMAIN>/admin/ -o /dev/null
```

成功标准：HTTPS 证书有效，HTTP 自动跳转 HTTPS，三个公网检查均成功。

## 9. 配置 GitHub 自动发布

### 9.1 创建专用 smoke 用户

**执行位置：生产管理端**

1. 使用 `.env.production` 中的初始管理员登录管理端。
2. 在默认租户创建独立 smoke 用户。
3. 只授予 Dashboard 所需的 `analytics:dashboard:read` 权限及 `render`、`ops` 模块访问，不授予写权限。
4. 记录该用户、密码和租户 ID，并验证可通过 `supply-web` 登录。

### 9.2 配置 GitHub Environment 与变量

**执行位置：GitHub → Settings → Environments → production**

创建以下 Secrets：

- `DEPLOY_HOST`：`<SERVER_IP>`
- `DEPLOY_SSH_KEY`：`~/.ssh/wangjia-deploy` 私钥全文
- `SMOKE_USERNAME`
- `SMOKE_PASSWORD`
- `SMOKE_TENANT_ID`

然后在仓库 Actions Variables 创建：

```text
PRODUCTION_BOOTSTRAPPED=true
```

### 9.3 验证与触发生产发布

日常 PR 和合入 `main` 只会自动运行 `CI`（`.github/workflows/ci.yml`），不会自动构建镜像或部署到生产服务器。

需要发版时，在 GitHub Actions 中针对 `main` 手动运行 `Build and Deploy Production`（或本地执行 `gh workflow run deploy.yml`，如需更新模型派生镜像则附加 `-f rebuild_model=true`），确认 `guard-main`、`verify`、`build`、`package`、`deploy` 全部成功。工作流会强制校验目标提交已合入 `origin/main`，拒绝直接从功能分支部署生产。

API 全量 pytest 会按稳定 node ID 分成四个并行 shard，每个 shard 都输出最慢 30 个测试；四个
shard 任一失败都会阻止发布。API 与 Admin Web 生产镜像由独立 job 并行构建；默认情况下
`rebuild_model=false`，部署以 `MODEL_DERIVATION_REUSE=1` 保留生产机既有的不可变 model 标签，
避免每次发布重新拉取含 Blender 的模型层。只有涉及模型派生路径改动并在触发发布时勾选
「重新构建并拉取模型派生镜像」（`rebuild_model=true`），才会执行模型镜像验收、推送
`wangjia-sh-blender-runtime` 并构建推送 `wangjia-sh-model-derivation:<git-sha>`。日常 PR/main
的 `CI` 仍按路径过滤，仅在派生 Worker 实际执行的路径变化时跑 Blender 验收，仅测试或文档变化
不会使模型验收层失效。

成功标准：服务器没有执行 `git pull`；新 API/Admin Git SHA 镜像（以及本次重建时的 model SHA）
通过 migration 和 smoke 后才写入 `.release.env`。

### 9.4 现有生产库跨越 STYLE-COVER contract 门禁

生产 `migration-expand` 当前固定推进到 `261224_user_plans`，并在应用切换前验证
47 个全局语义类别，以及手机号、供应商分类、组织、客服工单、角色权限覆盖、产品有效期/审核批次、
算量策略与审批流、网站登录手机号、用户方案等当前应用依赖的表。
对已经存在的生产库，runner 会先检查
`style_templates.cover_reference_asset_id` 已由独立 contract migration 删除；如果旧列仍在，
部署会在应用切换前安全失败，并保留当前 `.release.env` 和运行中的应用。

首次空库没有历史数据，可以直接重放完整迁移链，不需要执行本节的排空步骤。已有生产库按
以下顺序操作：

1. 先执行并核验一次生产备份。
2. 从当前 `.release.env` 记录正在运行的 API 镜像 owner 和完整 Git SHA，不得使用尚未部署的
   candidate SHA。
3. 确认当前应用已经不再读取 legacy 封面列，并排空所有旧实例。
4. 使用当前 release 身份执行独立 contract migration：

优先从 GitHub Actions 手动运行 `Run Production STYLE-COVER Contract Migration`，并输入确认口令
`DROP_STYLE_COVER_AFTER_BACKUP_AND_DRAIN`。该工作流与常规生产部署共用 `production-deploy`
并发锁，会校验当前 `.release.env`、唯一运行中的 API 镜像，在迁移前创建并上传生产备份，
然后以当前 release SHA 调用门禁脚本；不会使用尚未部署的 candidate SHA。

仅在 Actions 不可用且已由运维人员独立完成备份与实例排空时，才在服务器执行：

```bash
cd /opt/wangjia-sh
./scripts/run-contract-migration.sh <IMAGE_OWNER> <CURRENT_GIT_SHA>
```

脚本会再次核对 `.release.env`、实际运行镜像、排空确认和 legacy 封面数据；任一门禁失败都
不得手工删列或 stamp revision。

5. 重新运行同一 candidate 的 `Build and Deploy Production`。此时 `migration-expand` 才会
   越过 merge revision，执行 `260907_semcat_registry`、`260909_wall_cabinet_rug` 和
   `260914_asset_room_types`，并在切换应用前校验目录及设计资产房间类型字段。
6. 在生产 PostgreSQL 中核验结果：

```sql
SELECT version_num FROM alembic_version ORDER BY version_num;
SELECT count(*)
FROM design_asset_semantic_categories
WHERE tenant_id = '*' AND deleted_at IS NULL;
SELECT code
FROM design_asset_semantic_categories
WHERE tenant_id = '*' AND deleted_at IS NULL
ORDER BY sort_order, code;
```

成功标准：当前 revision 为 `261219_wall_decor_categories`，全局类别数为 47，且
`design_assets.applicable_room_type_codes_json` 已存在；列表包含
`armchair`、`dining_table`、`kitchen_wall_cabinet` 和 `rug`。目录迁移不会自动重分类存量
设计资产；资产回填必须先运行只读审计，再按租户显式 `--apply`，历史 `dining` 仍需审核
清单。

## 10. 执行首次备份

**执行位置：服务器 root**

```bash
systemctl status wangjia-backup.timer
systemctl list-timers wangjia-backup.timer
runuser -u wangjia-deploy -- /opt/wangjia-sh/scripts/backup.sh
journalctl -u wangjia-backup.service -n 100 --no-pager
```

COS 中应出现：

```text
<BACKUP_SOURCE_ID>/postgres/6hourly/<UTC_TIMESTAMP>.dump
<BACKUP_SOURCE_ID>/minio/<OBJECT_KEY>
```

当前策略每 6 小时执行 custom-format `pg_dump`，并把主业务 Bucket 增量复制到备份 Bucket，目标 RPO 为 6 小时。复制只新增或更新，不删除备份对象。`minio/` 是沿用的历史前缀，内容为主业务对象。

备份与恢复都通过 `scripts/object-storage.sh` 在当前 API 镜像内执行，不依赖 `minio/mc`。

成功标准：命令输出 `Backup uploaded for ...`，备份 Bucket 中同时存在 PostgreSQL dump 和 `minio/` 对象前缀（主业务 Bucket 为空时没有该前缀）。

若旧脚本遗留了 root 所有的临时目录，由 root 将本次失败目录归还部署用户后删除；只处理日志中对应的时间戳目录，不要清空整个备份根目录：

```bash
chown -R wangjia-deploy:wangjia-deploy \
  /var/lib/wangjia-backups/<FAILED_UTC_TIMESTAMP>
runuser -u wangjia-deploy -- rm -rf \
  /var/lib/wangjia-backups/<FAILED_UTC_TIMESTAMP>
```

如果出现 `AccessDenied`，说明对应 CAM 身份缺少列表或读写权限。本次备份不合格；补齐最小权限后重试。

## 11. 执行首次独立恢复演练

恢复脚本拒绝覆盖 `wangjia-prod`，并使用独立项目、新卷和独立的空 Bucket。恢复项目会启动 API 与 Worker，因此脚本拒绝使用生产主业务、模型或备份 Bucket。演练前在同地域新建一个私有 Bucket，并准备可读写它的 CAM 密钥。下面创建只用于恢复验收的无敏感标记，备份后再从生产环境删除；COS 中的演练备份保留。

### 11.1 创建数据库和对象验收标记

**执行位置：服务器部署用户**

```bash
cd /opt/wangjia-sh
RESTORE_MARKER="restore_drill_$(date -u +%Y%m%dT%H%M%SZ)"
printf '请保存本次标记：%s\n' "$RESTORE_MARKER"

docker compose --project-name wangjia-prod \
  --file docker-compose.yml \
  --env-file .env.production \
  --env-file .release.env exec -T postgres \
  psql --username '<POSTGRES_USER>' --dbname '<POSTGRES_DB>' \
  --set=marker="$RESTORE_MARKER" <<'SQL'
INSERT INTO admin_configs (
  id, tenant_id, key, value_json, created_at, updated_at
) VALUES (
  md5(random()::text || clock_timestamp()::text),
  'system_default',
  :'marker',
  json_build_object('marker', :'marker'),
  now(),
  now()
);
SQL

printf '%s\n' "$RESTORE_MARKER" > "/tmp/$RESTORE_MARKER.txt"
OBJECT_STORAGE_WORK_DIR=/tmp ./scripts/object-storage.sh upload OBJECT_STORAGE_COS \
  "ops/restore-drill/$RESTORE_MARKER.txt" "/work/$RESTORE_MARKER.txt"
rm "/tmp/$RESTORE_MARKER.txt"
```

`<POSTGRES_USER>`、`<POSTGRES_DB>` 必须与 `.env.production` 一致。保存 `RESTORE_MARKER`；如果中途重新登录服务器，先用保存的值重新执行 `RESTORE_MARKER='<保存的标记>'`。

成功标准：SQL 输出 `INSERT 0 1`，对象上传命令无报错。

### 11.2 重新备份并找到最新 dump key

**执行位置：服务器部署用户**

```bash
cd /opt/wangjia-sh
./scripts/backup.sh
```

**执行位置：腾讯云 COS 控制台**

复制最新 dump 的完整对象 key，例如：

```text
<BACKUP_SOURCE_ID>/postgres/6hourly/20260703T120000Z.dump
```

确认同一备份来源的 `minio/ops/restore-drill/<RESTORE_MARKER>.txt` 也存在。

### 11.3 执行恢复

**执行位置：服务器部署用户**

为避免密码进入 shell history，交互读取 smoke 密码：

```bash
cd /opt/wangjia-sh
export SMOKE_USERNAME='<SMOKE_USERNAME>'
read -r -s -p 'Smoke password: ' SMOKE_PASSWORD
export SMOKE_PASSWORD
export SMOKE_CLIENT_ID='supply-web'
export SMOKE_TENANT_ID='<SMOKE_TENANT_ID>'
export RESTORE_OBJECT_STORAGE_COS_BUCKET='<RESTORE_BUCKET_WITH_APPID>'
read -r -p 'Restore COS SecretId: ' RESTORE_OBJECT_STORAGE_COS_SECRET_ID
read -r -s -p 'Restore COS SecretKey: ' RESTORE_OBJECT_STORAGE_COS_SECRET_KEY
export RESTORE_OBJECT_STORAGE_COS_SECRET_ID RESTORE_OBJECT_STORAGE_COS_SECRET_KEY
./scripts/restore.sh \
  --source '<LATEST_TEST_DUMP_KEY>' \
  --project wangjia-restore-drill \
  --confirm-empty
unset SMOKE_USERNAME SMOKE_PASSWORD SMOKE_CLIENT_ID SMOKE_TENANT_ID
```

恢复 Bucket 与生产主业务 Bucket 共用密钥时，可以不设置两个 `RESTORE_OBJECT_STORAGE_COS_SECRET_*`。**不要对恢复项目手工执行 `docker compose up`**：脱离上述变量后，它会连接 `.env.production` 中的生产 Bucket。

成功标准：输出 `Restore project wangjia-restore-drill passed smoke verification.`。

### 11.4 验收恢复数据

确认以下内容：

- 恢复项目 `/readyz` 和认证 smoke 已通过。
- 第 11.1 步创建的数据库标记存在。
- 第 11.1 步上传的对象标记可以读取。
- Worker 能消费一条无副作用的测试任务。

查询恢复数据库：

```bash
docker compose --project-name wangjia-restore-drill \
  --file docker-compose.yml \
  --env-file .env.production \
  --env-file .release.env exec -T postgres \
  psql --username '<POSTGRES_USER>' --dbname '<POSTGRES_DB>' \
  --command "SELECT key, value_json FROM admin_configs WHERE key = '$RESTORE_MARKER';"
```

查询恢复对象：

```bash
OBJECT_STORAGE_COS_BUCKET="$RESTORE_OBJECT_STORAGE_COS_BUCKET" \
OBJECT_STORAGE_COS_SECRET_ID="${RESTORE_OBJECT_STORAGE_COS_SECRET_ID:-}" \
OBJECT_STORAGE_COS_SECRET_KEY="${RESTORE_OBJECT_STORAGE_COS_SECRET_KEY:-}" \
  ./scripts/object-storage.sh stat OBJECT_STORAGE_COS \
  "ops/restore-drill/$RESTORE_MARKER.txt"
```

成功标准：数据库返回唯一一行且 key 等于 `RESTORE_MARKER`，`stat` 返回对象信息。

### 11.5 清理生产标记和恢复项目

确认验收记录已保存后执行：

```bash
cd /opt/wangjia-sh

docker compose --project-name wangjia-prod \
  --file docker-compose.yml \
  --env-file .env.production \
  --env-file .release.env exec -T postgres \
  psql --username '<POSTGRES_USER>' --dbname '<POSTGRES_DB>' \
  --command "DELETE FROM admin_configs WHERE key = '$RESTORE_MARKER';"

./scripts/object-storage.sh delete OBJECT_STORAGE_COS \
  "ops/restore-drill/$RESTORE_MARKER.txt"

docker compose --project-name wangjia-restore-drill \
  --file docker-compose.yml \
  --env-file .env.production \
  --env-file .release.env --profile plan-web down --volumes
```

`--profile plan-web` 不能省略，否则网站开启时，恢复项目的网站容器会继续运行。

随后在腾讯云控制台清空并删除演练专用 Bucket，并清除 shell 中的 `RESTORE_OBJECT_STORAGE_COS_*` 变量。不要删除 COS 中用于演练的备份。以后每月执行一次完整恢复演练。

## 12. 后续功能更新后的发布

发布脚本维护三个状态文件：

- `.release.env`：当前已通过 smoke 的版本。
- `.release.env.tmp`：候选版本，失败时删除。
- `.release.previous.env`：migration 成功后、应用切换前保存的上一版本。

`MODEL_DERIVATION_ENABLED` 是三镜像发布状态的一部分。正常 M2 版本固定为 `true`；如果首次
三镜像发布从历史两镜像版本回滚，脚本会写入 `false`、停止并移除候选模型 Worker，只恢复
旧 API/Admin/通用 Worker/Beat。下一次成功发布会重新写回 `true`，无需手工伪造旧模型镜像。

正常流程：

1. 代码合并到 `main`。
2. GitHub Actions 执行 verify、build、package、deploy。
3. 服务器拉取同一 Git SHA 的 API/Admin/Model Derivation 镜像，并先验证候选 Blender 运行时可在当前 x86_64 宿主机启动。
4. migration 成功后切换 API、Admin、通用 Worker、Beat 和 Model Derivation Worker。
5. smoke 成功后提交 `.release.env`；失败则保持或恢复上一应用版本。
6. 最后切换户型编辑网站（`PLAN_WEB_ENABLED=true` 时）。这一步失败时发布任务会报错，但管理端和小程序已经是新版本，不会回滚。**此时不要重跑发布**，否则上一版本的记录会被当前版本覆盖，之后无法回滚；按日志修正后只执行 `./scripts/switch-plan-web.sh`。

除第 6 步失败外，优先在 GitHub Actions 页面重跑失败 job。确需手工发布时，以交互方式读取 smoke 密码：

```bash
cd /opt/wangjia-sh
export SMOKE_USERNAME='<SMOKE_USERNAME>'
read -r -s -p 'Smoke password: ' SMOKE_PASSWORD
export SMOKE_PASSWORD
export SMOKE_CLIENT_ID='supply-web'
export SMOKE_TENANT_ID='<SMOKE_TENANT_ID>'
./scripts/deploy.sh '<GITHUB_OWNER>' '<FULL_GIT_SHA>'
unset SMOKE_USERNAME SMOKE_PASSWORD SMOKE_CLIENT_ID SMOKE_TENANT_ID
```

不要把 smoke 密码直接写入 shell history。

### 12.1 开通户型编辑网站

网站默认关闭，发布时只构建镜像、不启动。以下用 `<PLAN_DOMAIN>` 表示网站域名，建议使用主域名的子域名，如 `plan.example.com`；改用全新域名需先完成备案。

开通前确认：

- 服务器内存：网站接口进程约占 500 MB。执行 `free -h`，可用内存不足 1.5 GB 时先升配。
- 该租户的酷家乐模式为 `real`，授权范围允许 C 端用户使用，且配额足够。
- 短信签名和正文模板已审核通过，模板只有验证码一个变量；人机验证已创建验证。
- 用户协议和隐私政策的正文已定稿。

**执行位置：腾讯云控制台**

1. 添加 `<PLAN_DOMAIN>` 的 A 记录，指向 `<SERVER_IP>`。
2. 模型 Bucket 的 CORS 新增一条规则：Origin 为 `https://<PLAN_DOMAIN>`，只允许 `GET` 和 `HEAD`。缺少时 3D 家具无法显示。
3. 在 CAM 创建网站专用密钥，只授予发送短信和核验验证码的权限。

**执行位置：服务器部署用户**

编辑 `/opt/wangjia-sh/.env.production`，参照 `.env.production.example` 加入全部 `PLAN_WEB_*`：

- `PLAN_WEB_ENABLED=true`。
- `PLAN_WEB_BASE_URL=https://<PLAN_DOMAIN>`，末尾不带斜杠。
- `PLAN_WEB_TENANT_ID` 留空时与小程序共用租户。

然后校验并启动。当前版本尚未包含网站镜像时，先正常发布一次，发布会自动启动网站：

```bash
cd /opt/wangjia-sh
./scripts/check-env.sh .env.production .env.production.example
./scripts/switch-plan-web.sh
```

**执行位置：服务器 root**

```bash
install -o root -g root -m 0644 /opt/wangjia-sh/nginx/plan-web.conf \
  /etc/nginx/conf.d/zz-plan-web.conf
sed -i 's/server_name plan.example.com;/server_name <PLAN_DOMAIN>;/' \
  /etc/nginx/conf.d/zz-plan-web.conf
nginx -t
systemctl reload nginx
certbot --nginx -d <PLAN_DOMAIN> --redirect --agree-tos -m <OPS_EMAIL>
certbot renew --dry-run
```

文件名不要改：nginx 用最先加载的站点处理未匹配的域名和 IP 访问，网站的配置必须排在 `wangjia.conf` 之后。证书由 certbot 写入该文件，之后仓库中的 nginx 改动不会自动生效，需手工合并。

**执行位置：本地电脑**

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://<PLAN_DOMAIN>/
curl -s -o /dev/null -w '%{http_code}\n' https://<PLAN_DOMAIN>/api/v1/plan-web/me
curl -s -o /dev/null -w '%{http_code}\n' https://<PLAN_DOMAIN>/api/v1/admin/dashboard/summary
curl -s -o /dev/null -w '%{http_code}\n' https://<PRODUCTION_DOMAIN>/api/v1/plan-web/me
curl -s -o /dev/null -w '%{http_code}\n' https://<PRODUCTION_DOMAIN>/healthz
```

成功标准：依次返回 `200`、`401`、`404`、`404`、`200`；再用手机完成一次登录、找户型、摆家具、看 3D 和保存。

停用网站时把 `PLAN_WEB_ENABLED` 改为 `false`，再执行 `./scripts/switch-plan-web.sh`。用户方案保留在数据库中。修改其他 `PLAN_WEB_*` 后也执行同一脚本生效。

## 13. 回滚与排障

### 13.1 回滚上一应用版本

```bash
cd /opt/wangjia-sh
./scripts/rollback.sh
```

回滚只恢复 API、Admin、通用 Worker、Beat 和 Model Derivation Worker 镜像，不执行 Alembic downgrade，也不修改 PostgreSQL、Redis 卷或 COS 对象。若旧代码不兼容新 schema，停止自动重试，发布兼容修复镜像或在新卷执行受控恢复。

`PLAN_WEB_ENABLED=true` 时会一并回滚网站；上一版本还没有网站镜像时，网站会被停用。

**户型编辑网站开放注册后**（`PLAN_WEB_ENABLED=true` 且已有用户注册），不得回滚到不含迁移
`261224_user_plans` 的版本：旧版本合并账号时会连带删除用户方案，更早的版本还会因没有 `openid` 的用户
导致管理端用户列表报错。此时应发布修复镜像；需要止损时按 12.1 停用网站，
用户方案保留在数据库中。

### 13.2 主存储从 MinIO 切换到 COS

仅适用于仍运行 `wangjia-prod-minio-1` 的旧环境，按顺序执行：

1. 创建主业务专用私有 Bucket 与 CAM 密钥，见 1.4。
2. 执行一次 `./scripts/backup.sh`，确认旧备份成功。
3. 编辑 `.env.production`：新增全部 `OBJECT_STORAGE_COS_*`，把 `ENV_SCHEMA_VERSION` 改为 `3`。**保留** `MINIO_ROOT_USER`、`MINIO_ROOT_PASSWORD` 和 `OBJECT_STORAGE_BUCKET`，迁移与回退都要使用；校验脚本只会对它们给出 legacy 警告。
4. 触发生产发布。必须先完成第 3 步：发布会先解压新脚本再校验环境变量，缺少新变量时发布会中止，定时备份也会失败。发布在切换应用前会实测 COS 读写列删，失败则保持旧版本运行；但新版 `backup.sh` 此时已经生效，不再备份 MinIO 对象，应尽快修正并重新发布。
5. 发布成功后立即复制旧对象。复制完成前，旧图片会暂时返回 404：

   ```bash
   cd /opt/wangjia-sh
   ./scripts/migrate-minio-to-cos.sh
   ```

6. 验收：在管理端打开一张旧图片，上传一张产品图，完成一次出图，再执行一次 `./scripts/backup.sh`。

MinIO 容器与数据卷不再由 Compose 管理，但会继续运行，Compose 会提示 orphan container，属于预期。观察期内不要使用 `--remove-orphans`，也不要清理 `minio/minio` 镜像。

`rollback.sh` 只回滚应用镜像，仍然使用 COS。旧版本应用写入效果图时会附带 `public-read` ACL，回滚期间新生成的效果图可能可匿名访问；CAM 未授予 `PutObjectACL` 时则会写入失败。

要退回 MinIO，须重新部署切换前的部署包，把 `ENV_SCHEMA_VERSION` 改回 `2`，并把切换后新增的 COS 对象复制回 MinIO。

观察期结束后，先确认备份与恢复演练均正常，再由运维人员停止并删除 MinIO 容器、数据卷与 `.env.production` 中的旧变量。

### 13.3 常用排障命令

```bash
cd /opt/wangjia-sh
docker compose --project-name wangjia-prod --file docker-compose.yml \
  --env-file .env.production --env-file .release.env ps
docker compose --project-name wangjia-prod --file docker-compose.yml \
  --env-file .env.production --env-file .release.env logs --tail=200 api
docker compose --project-name wangjia-prod --file docker-compose.yml \
  --env-file .env.production --env-file .release.env logs --tail=200 celery-worker celery-beat
docker compose --project-name wangjia-prod --file docker-compose.yml \
  --env-file .env.production --env-file .release.env logs --tail=200 model-derivation-worker
./scripts/check-model-derivation-host.sh .env.production
journalctl -u nginx -n 200 --no-pager
journalctl -u wangjia-backup.service -n 100 --no-pager
curl -fsS https://<PRODUCTION_DOMAIN>/healthz
curl -fsS https://<PRODUCTION_DOMAIN>/readyz
```

健康检查只能证明被覆盖的链路正常，功能性错误仍需结合认证 smoke、业务检查和日志判断。

## 14. 日常安全与监控

### 14.1 腾讯云告警

在腾讯云可观测平台配置并绑定值班通知组：

- 系统盘使用率达到 70% 告警、85% 紧急告警。
- 内存使用率连续 5 分钟达到 85%。
- `model-derivation-worker` 重启、OOM 或连续派生失败；转换时同时观察 API、PostgreSQL 和 Redis 是否仍健康。
- 外部 HTTPS 探测 `/healthz` 或 `/readyz` 连续 3 次失败。
- 网站开放后，外部 HTTPS 探测 `https://<PLAN_DOMAIN>/api/v1/plan-web/auth/captcha` 连续 3 次失败。
- TLS 证书剩余有效期不足 20 天。
- `wangjia-backup.service` 失败，或 7 小时内没有成功备份。
- 网站开放后，`plan-web-api` 日志出现 `plan_web.sms.site_daily_limit_near`（验证码发送量达到全站每日上限的 80%）或
  `plan_web.sms.site_daily_limit_reached`（已达上限，新用户无法登录，已登录的用户不受影响）。
- `plan_web.import.site_daily_limit_reached`：当天新建的酷家乐方案达到全站上限，用户打不开从未导入过的户型，
  打开过的不受影响。
- `plan_web.login.ip_failure_limit_reached`：某个 IP 一小时内登录失败 300 次，该 IP 暂停登录到下一个整点。

短信额度告警的处理：先在腾讯云短信控制台确认发送量是否异常。确认是正常增长后，调高 `.env.production` 的
`PLAN_WEB_SMS_DAILY_LIMIT`（默认 2000）并执行 `./scripts/switch-plan-web.sh`，当天已发送的数量会继续累计；
若是恶意请求，应先调整验证码的拦截策略，不要调高上限。

导入上限告警的处理：核对酷家乐剩余配额，配额足够再调高 `PLAN_WEB_IMPORT_SITE_DAILY_LIMIT`
（默认 500）并执行 `./scripts/switch-plan-web.sh`。登录失败告警多为批量尝试验证码：日志中带有 IP，确认是攻击后在 nginx 或安全组封禁；
若是公司或运营商共用出口，等到下一个整点自动恢复。

### 14.2 每月检查

```bash
docker system df
df -h
free -h
systemctl --failed
systemctl list-timers wangjia-backup.timer
certbot certificates
```

每月维护窗口先执行并确认备份，再更新系统、Docker 与 Nginx，最后重新执行健康和认证 smoke。每月抽查 API、Nginx、Actions 与 systemd 日志，确认不包含密码、Token、SecretId/SecretKey、手机号或完整用户隐私。

SSH 应禁用密码登录和 root 远程登录；部署密钥、GHCR Token、COS 凭据按季度轮换，人员离职或设备丢失时立即吊销。

## 15. 首次部署完成清单

- [ ] 防火墙只开放 `22/80/443`，SSH 来源已限制。
- [ ] 域名已备案并解析到服务器。
- [ ] 私有 COS Bucket 已启用版本控制、加密和生命周期。
- [ ] CAM 备份身份只允许目标 Bucket/前缀。
- [ ] 主业务 COS Bucket 为私有读写，且未与模型、备份共用。
- [ ] 模型专用 COS Bucket/CORS 已配置，CAM 只允许 `design-assets/*` 所需对象操作。
- [ ] 宿主机为 x86_64 且至少 4 vCPU / 8 GiB，模型 Worker 资源预检与 Blender 版本检查通过。
- [ ] 服务器只保存部署包，没有完整源码仓库。
- [ ] `.env.production`、`.release.env` 权限为 `600`。
- [ ] bootstrap、migration、模型 Worker 健康、认证 smoke 全部通过。
- [ ] HTTPS 与证书自动续期测试通过。
- [ ] GitHub 自动发布成功。
- [ ] 首次备份在 COS 中可见。
- [ ] 独立新卷恢复演练成功且已清理测试卷。
- [ ] 腾讯云告警与值班通知已启用。
