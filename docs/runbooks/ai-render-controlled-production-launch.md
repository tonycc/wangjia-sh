# AI 渲染受控生产环境上线

状态: 未开始；下一项 L0 零付费生产上线预检

实施计划：[AI-RENDER-610 受控生产环境上线](../superpowers/plans/2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)

生产部署入口：[腾讯云轻量应用服务器生产部署](tencent-lighthouse-production-deployment.md)

## 1. 发布口径

本轮跳过 D6-C C2/C3，目标是尽快完成 production 环境部署和专用内部租户演练，不是
公开用户自动交付。

- production 首次部署和每次升级均以 `render_recovery_mode=off` 启动。
- 普通租户始终保持 `off`。
- 专用租户只有在批次、费用和外发授权明确后才允许短时 `execute`。
- 所有输出必须人工复核；受控结果不得自动展示给普通用户。
- 演练结束或任何停止线触发后，立即执行 `execute -> plan_only -> off`。
- 阶段 C 保持 `EXTEND`，D6-C C2/C3 与 D7-B 保持未完成。

## 2. 当前可用基础

- `infra/production/docker-compose.yml`：PostgreSQL、Redis、MinIO、migration、API、
  Admin、Celery worker/beat。
- `infra/production/scripts/`：宿主机准备、环境检查、部署、Smoke、备份、恢复和回退。
- GitHub Actions production 构建/部署流程与 GHCR 镜像。
- `/healthz`、`/readyz`、管理端登录和 identity/dashboard Smoke。
- D6-A 自动化工程验收、D6-B 内部真实供应商演练和 D7-A 工程归档。

## 3. 当前阻塞

- 尚未在本任务中确认腾讯云服务器、域名/备案、GitHub Production Environment、GHCR、
  COS、生产密钥和微信真机的实际状态。
- 真实酷家乐 adapter 尚未接入；production 受控演练只能使用脱敏 fixture。
- production 供应商调用没有新授权；D6-B 授权不得复用。
- 正式 calibration/holdout 被用户决定延期，公开自动交付质量门不成立。

## 4. 下一操作

L0 只做零付费预检：

1. 冻结目标 Git SHA 与 production release 输入。
2. 运行 production Compose、部署脚本、工作流和配置模板检查。
3. 逐项盘点外部云资源和凭证状态，只记录“已确认/未确认”，不读取或输出密钥值。
4. 形成 `READY_TO_DEPLOY_OFF/BLOCKED`。

L0 不创建渲染任务、不调用供应商、不生成图片。
