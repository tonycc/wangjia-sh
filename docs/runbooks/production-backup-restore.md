# 生产备份与恢复

## 备份策略

systemd timer 每 6 小时执行一次 `backup.sh`，目标 RPO 为 6 小时。COS 路径为：

```text
<BACKUP_SOURCE_ID>/postgres/6hourly/<UTC_TIMESTAMP>.dump
<BACKUP_SOURCE_ID>/minio/<OBJECT_KEY>
```

PostgreSQL 使用 custom-format `pg_dump`；MinIO 使用 `mc mirror --overwrite`。COS Bucket 必须保持私有、启用版本控制与生命周期，CAM 凭据只允许该备份前缀。

日常检查与手工备份：

```bash
systemctl list-timers wangjia-backup.timer
systemctl status wangjia-backup.timer
journalctl -u wangjia-backup.service --since '24 hours ago' --no-pager
runuser -u wangjia-deploy -- /opt/wangjia-sh/scripts/backup.sh
```

SecretKey 只保存在权限 `600` 的 `.env.production` 和独立密码库中，不复制到工单、日志或备份文件名。

## 新卷恢复

恢复脚本永远拒绝项目名 `wangjia-prod`，也拒绝任何已存在的目标卷。先准备 smoke 环境变量，再执行：

```bash
cd /opt/wangjia-sh
export SMOKE_USERNAME='<RECOVERY_SMOKE_USER>'
export SMOKE_PASSWORD='<RECOVERY_SMOKE_PASSWORD>'
export SMOKE_CLIENT_ID='supply-web'
export SMOKE_TENANT_ID='<TENANT_ID>'
./scripts/restore.sh \
  --source '<BACKUP_SOURCE_ID>/postgres/6hourly/<TIMESTAMP>.dump' \
  --project wangjia-restore-drill \
  --confirm-empty
```

也可将已下载的 dump 文件作为 `--source`，并用 `RESTORE_SOURCE_ID` 指定对应 MinIO 备份前缀。恢复过程创建独立 PostgreSQL/Redis/MinIO 卷，运行 `pg_restore`、对象 mirror、migration、应用启动和 smoke。生产原地覆盖恢复不提供快捷开关，必须另行审批并人工切流。

恢复验收至少确认：唯一数据库记录存在、唯一对象可读取、`/readyz` 通过、认证 smoke 通过、Worker 能消费测试任务。验收后清理演练项目：

```bash
docker compose --project-name wangjia-restore-drill --file docker-compose.yml \
  --env-file .env.production --env-file .release.env down --volumes
```

每月执行一次完整恢复演练，记录 dump key、耗时、验收结果和处置人；不要删除用于演练的 COS 备份。
