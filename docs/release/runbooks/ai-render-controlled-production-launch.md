# AI 渲染受控生产环境上线

状态: L0 已完成，结论 `BLOCKED`；L1 未开始

plans：[AI-RENDER-610 受控生产环境上线](../superpowers/plans/2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)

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
- D6-A 自动化工程验收、D6-B 内部真实供应商演练和 D7-A 工程归档证据已合并到
  [阶段 D 总记录](../superpowers/plans/2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)。

## 3. 当前阻塞

- 尚未在本任务中确认腾讯云服务器、域名/备案、GitHub Production Environment、GHCR、
  COS、生产密钥和微信真机的实际状态。
- 真实酷家乐 adapter 尚未接入；production 受控演练只能使用脱敏 fixture。
- production 供应商调用没有新授权；D6-B 授权不得复用。
- 正式 calibration/holdout 被用户决定延期，公开自动交付质量门不成立。

## 4. L0 执行记录

执行日期：2026-07-28

结论：`BLOCKED`

| 检查项 | 状态 | 证据或阻塞 |
| --- | --- | --- |
| 候选源码 | 已确认 | `22eed921539d6d6153efc33ad89a5061fad67781`，生产资产无工作区漂移 |
| Compose/脚本/工作流 | 已确认 | 部署定向测试 `17 passed`；Compose、shell、Dockerfile 检查通过 |
| recovery 默认模式 | 已确认 | 应用默认 `off`；L1 仍需复核实际租户数据库配置 |
| 环境与敏感信息 | 已确认 | 真实 `.env.production` 未跟踪；占位模板 fail-closed；旧链/密钥扫描通过 |
| 远端候选 | 阻塞 | 远端仅有旧 `main`，候选超前 25 个提交且未推送 |
| GitHub Environment/GHCR | 阻塞 | GitHub CLI 登录失效，变量、secrets 和镜像状态无法确认 |
| 腾讯云服务器/域名/备案 | 阻塞 | 无可核验资源标识、部署账号或 SSH 连通性记录 |
| COS/生产配置 | 阻塞 | 无可核验 Bucket/CAM、备份来源和真实生产配置 |
| 微信发布 | 阻塞 | release 仍指向开发隧道，订阅模板 ID 与真机验收未确认 |

本轮未创建渲染任务，供应商调用 0、图片生成 0、供应商费用 0 元。

## 5. 下一操作

1. 恢复 GitHub 登录，确认 25 个本地提交的发布范围并推送，重新冻结远端完整 SHA。
2. 核验 Production Environment、GHCR、腾讯云服务器、正式域名/备案、COS 和生产配置。
3. 修正小程序 release 域名并完成微信后台合法域名和真机验收。
4. 全部阻塞清零后进入 L1，以 recovery `off` 部署。
