# 生产发布与回滚

## 自动发布

main 分支 push 后，GitHub Actions 依次执行 verify、build、package、deploy。镜像只使用 Git SHA 标签；部署包上传到 `/opt/wangjia-sh/incoming/`，服务器不执行 `git pull`。

`deploy.sh` 使用以下状态文件：

- `.release.env`：当前已通过冒烟的 release。
- `.release.env.tmp`：候选 release，失败时删除。
- `.release.previous.env`：切换前 release，用于应用回滚。

发布顺序为拉镜像、启动基础服务、显式 migration、切换 API/Admin/Worker/Beat、执行 smoke、提交当前 release。migration 前失败不会重建旧应用；应用切换后失败才执行回滚。

## 手动重跑

优先在 GitHub Actions 页面重跑失败 job。必要时以部署账号执行：

```bash
cd /opt/wangjia-sh
SMOKE_USERNAME='<USER>' \
SMOKE_PASSWORD='<PASSWORD>' \
SMOKE_CLIENT_ID='supply-web' \
SMOKE_TENANT_ID='<TENANT_ID>' \
./scripts/deploy.sh '<GITHUB_OWNER>' '<FULL_GIT_SHA>'
```

不要把 smoke 密码写入 shell history；生产操作建议从受控 secret 注入环境。

## 回滚

```bash
cd /opt/wangjia-sh
./scripts/rollback.sh
```

回滚只恢复上一组 API、Admin Web、Celery Worker、Celery Beat 镜像，不执行 Alembic downgrade，也不修改 PostgreSQL、Redis、MinIO 卷。若旧代码与已升级 schema 不兼容，脚本会停止并要求人工处置；此时不要反复自动回滚，应发布兼容修复镜像或按恢复手册在新卷恢复。

## 排障命令

```bash
cd /opt/wangjia-sh
docker compose --project-name wangjia-prod --file docker-compose.yml \
  --env-file .env.production --env-file .release.env ps
docker compose --project-name wangjia-prod --file docker-compose.yml \
  --env-file .env.production --env-file .release.env logs --tail=200 api
docker compose --project-name wangjia-prod --file docker-compose.yml \
  --env-file .env.production --env-file .release.env logs --tail=200 celery-worker celery-beat
journalctl -u nginx -n 200 --no-pager
curl -fsS https://<PRODUCTION_DOMAIN>/healthz
curl -fsS https://<PRODUCTION_DOMAIN>/readyz
```

功能性错误可能在进程健康时仍发生，因此发布结论必须以认证与关键业务端点 smoke 为准，而不能只看容器状态。
