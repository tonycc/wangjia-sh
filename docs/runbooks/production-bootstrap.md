# 生产服务器首次部署

本文适用于一台全新的腾讯云轻量应用服务器。服务器只保存 `infra/production/` 部署包、真实环境变量和 release 状态，不拉取完整源码。

## 1. 云资源与域名

1. 在腾讯云轻量应用服务器防火墙仅开放 `22`、`80`、`443`；将 `22` 来源限制为固定运维出口 IP。
2. 完成域名备案，将生产域名 A 记录指向服务器公网 IP，等待解析生效。
3. 创建私有 COS Bucket，开启版本控制和服务端加密；创建仅可读写该 Bucket 前缀的 CAM 子账号，记录 endpoint、Bucket、SecretId、SecretKey。
4. 在 GitHub Production Environment 创建 `DEPLOY_HOST`、`DEPLOY_SSH_KEY`、`SMOKE_USERNAME`、`SMOKE_PASSWORD`、`SMOKE_TENANT_ID`；暂不设置仓库变量 `PRODUCTION_BOOTSTRAPPED=true`。

## 2. 安装宿主机依赖

使用腾讯云控制台或 root SSH 登录服务器：

```bash
apt-get update
apt-get install -y ca-certificates curl jq nginx certbot python3-certbot-nginx openssl
curl -fsSL https://get.docker.com | sh
systemctl enable --now docker nginx
docker compose version
```

在受信任工作站生成独立部署密钥，私钥填入 `DEPLOY_SSH_KEY`：

```bash
ssh-keygen -t ed25519 -f ~/.ssh/wangjia-deploy -C wangjia-production-deploy
```

从首次成功的 GitHub Actions 运行下载 `production-deploy-<SHA>.tar.gz`，与公钥一起上传到服务器 `/root/bootstrap/`：

```bash
gh run download <RUN_ID> -n production-deploy-<SHA>
scp production-deploy-<SHA>.tar.gz ~/.ssh/wangjia-deploy.pub root@<SERVER_IP>:/root/bootstrap/
```

在服务器解压临时部署包并创建部署账号：

```bash
mkdir -p /root/bootstrap/package
tar -xzf /root/bootstrap/production-deploy-<SHA>.tar.gz -C /root/bootstrap/package
/root/bootstrap/package/scripts/prepare-host.sh /root/bootstrap/wangjia-deploy.pub
runuser -u wangjia-deploy -- tar -xzf /root/bootstrap/production-deploy-<SHA>.tar.gz -C /opt/wangjia-sh
```

`wangjia-deploy` 仅使用 SSH 公钥登录，密码锁定，不授予通用 sudo；Docker group 等同高权限，只允许 CI 使用该账号。

将 Nginx 站点中的占位 server name 改为正式域名：

```bash
sed -i 's/server_name _;/server_name <PRODUCTION_DOMAIN>;/' /etc/nginx/conf.d/wangjia.conf
nginx -t
systemctl reload nginx
```

## 3. 创建生产配置

以部署账号登录并创建真实文件：

```bash
ssh -i ~/.ssh/wangjia-deploy wangjia-deploy@<SERVER_IP>
cd /opt/wangjia-sh
cp .env.production.example .env.production
cp .release.env.example .release.env
chmod 600 .env.production .release.env
```

编辑 `.env.production`，替换全部 `CHANGE_ME` 与 `example` 值。密钥可分别使用 `openssl rand -hex 32` 生成；COS 变量在首次 bootstrap 前必须完整配置。编辑 `.release.env`，填写本次 Git SHA 的 API/Admin 镜像。

登录 GHCR 只读账号，token 仅授予 `read:packages`：

```bash
printf '%s' '<GHCR_READ_TOKEN>' | docker login ghcr.io -u '<GITHUB_USER>' --password-stdin
./scripts/check-env.sh .env.production .env.production.example
```

## 4. 首次启动与证书

```bash
cd /opt/wangjia-sh
./scripts/bootstrap.sh
```

bootstrap 会拉取双镜像、启动 PostgreSQL/Redis/MinIO、执行一次性 migration，在 `/healthz`、`/readyz` 通过后使用初始管理员执行认证冒烟。

随后由 root 签发证书并复验 Nginx：

```bash
certbot --nginx -d <PRODUCTION_DOMAIN> --redirect --agree-tos -m <OPS_EMAIL>
nginx -t
systemctl reload nginx
curl -fsS https://<PRODUCTION_DOMAIN>/healthz
curl -fsS https://<PRODUCTION_DOMAIN>/readyz
```

## 5. 启用自动发布

用初始平台管理员创建独立 smoke 用户，为其授予 `admin:read` 及 `render`/`ops` 模块访问，并确认其能以 `supply-web`、指定 `SMOKE_TENANT_ID` 登录。将账号写入 GitHub Production Environment Secrets，不写入服务器 release 文件。

确认备份 timer 已启动并手工执行首次备份：

```bash
systemctl status wangjia-backup.timer
runuser -u wangjia-deploy -- /opt/wangjia-sh/scripts/backup.sh
journalctl -u wangjia-backup.service -n 100 --no-pager
```

在 COS 中确认 PostgreSQL dump 和 MinIO 前缀存在后，设置仓库变量 `PRODUCTION_BOOTSTRAPPED=true`。从此 main 分支发布由 GitHub Actions 完成。
