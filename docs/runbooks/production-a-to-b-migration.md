# 从单机 A 方案演进到托管 B 方案

当前 A 方案把应用、PostgreSQL、Redis、MinIO 放在一台轻量应用服务器。性能或可用性不足时可迁移到 B 方案：CVM/容器运行应用，TencentDB for PostgreSQL、Redis 和 COS 承载状态。

## 网络边界

轻量应用服务器不能假定可直接加入所有私有 VPC 场景。是否能通过云联网连接 TencentDB 取决于地域、产品支持和账号网络配置；迁移前必须用腾讯云当前文档与实际连通性测试确认。若连接限制或带宽不可接受，推荐把应用先迁移到同 VPC 的 CVM，再接托管数据库。

## 推荐顺序

1. 创建同地域 VPC、CVM、TencentDB PostgreSQL、Redis 与私有 COS，配置最小权限安全组和 CAM。
2. 在 CVM 部署同一 Git SHA 镜像，通过临时域名验证 `/healthz`，但暂不接生产流量。
3. 执行一次 PostgreSQL 全量 dump/restore，测量停机窗口；持续写入场景需另行设计逻辑复制，不在本单机方案中隐式开启。
4. 将 MinIO 全量 `mc mirror` 到 COS，业务改用 COS endpoint/bucket/凭据；停机切换前再执行一次增量 mirror。
5. 发布窗口暂停新任务和写请求，等待 Celery 队列归零，停止旧 Worker/Beat，执行最终数据库 dump/restore 与对象同步。
6. 更新新环境的数据库、Redis、对象存储变量，运行 migration、启动应用和认证 smoke。
7. 将域名 DNS/负载均衡切换到新应用，保持旧单机只读观察，不让两套 Beat 同时运行。
8. 观察至少一个完整业务周期后再退役旧服务；COS 与数据库备份按保留策略继续保存。

## 回退条件

DNS 切换前可直接停止新环境并继续使用 A。切换后若新环境失败且尚无新写入，可回切旧域名；一旦 B 已产生新写入，禁止简单回切造成数据分叉，必须先确定权威数据源并执行受控同步。

迁移验收包括数据库行数与关键约束、对象数量与抽样哈希、Redis/Celery 队列为空、API/管理端 smoke、备份 timer/托管备份策略和监控告警。
