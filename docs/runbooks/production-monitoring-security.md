# 生产监控与安全

## 腾讯云告警

在腾讯云可观测平台配置并绑定值班通知组：

- 系统盘使用率达到 70% 告警、85% 紧急告警。
- 内存使用率连续 5 分钟达到 85%。
- 外部 HTTPS 探测 `/healthz` 或 `/readyz` 连续 3 次失败。
- TLS 证书剩余有效期不足 20 天。
- `wangjia-backup.service` 失败，或 7 小时内没有新的成功备份。

每条告警都应包含服务器、域名、最近发布时间和对应 runbook 链接。每月执行一次通知演练。

## 网络与账号

- 轻量应用服务器防火墙仅开放 `22/80/443`；数据库、Redis、MinIO、API、Admin 端口只绑定 `127.0.0.1` 或 Compose 网络。
- SSH 禁用密码与 root 远程登录，部署账号仅允许密钥登录，22 端口限制固定来源 IP。
- `wangjia-deploy` 不授予通用 sudo。Docker group 视为 root 等价权限，私钥仅保存在 GitHub Production Environment。
- COS、GHCR、GitHub 与服务器密钥按季度轮换；离职或设备丢失时立即吊销。

## 补丁与日志

每月维护窗口执行系统、Docker、Nginx 安全更新，先备份、再更新、最后执行 `/healthz`、`/readyz` 和认证 smoke。紧急 CVE 不等待月度窗口。

Docker 日志限制为单文件 10 MB、保留 5 个文件。每月抽查 API、Nginx、Actions、systemd 日志，确认不含密码、JWT、SecretId/SecretKey、手机号或完整用户隐私。发现泄露时按安全事件处理：停止扩散、轮换密钥、清理可控日志并保留审计记录。

常用检查：

```bash
docker system df
df -h
free -h
systemctl --failed
journalctl -u wangjia-backup.service -n 100 --no-pager
certbot certificates
```
