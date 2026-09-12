# AI-RENDER-610：受控生产环境上线plans

状态: 历史 L0 记录已过时（用户确认 production 已有真实流量；精确 SHA/config 在
AI-RENDER-620 R8 新建真实任务中采集）

任务编号：AI-RENDER-610

来源决策：用户于 2026-07-28 明确要求跳过 D6-C C2，以尽快完成上线步骤。

前置归档：[阶段 D AI 唯一在线链切换总记录](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

延期质量任务：[D6-C 公开生产质量准入](2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md)

部署手册：[腾讯云轻量应用服务器生产部署](../../release/runbooks/tencent-lighthouse-production-deployment.md)

操作记录：[AI 渲染受控生产环境上线](../../release/runbooks/ai-render-controlled-production-launch.md)

## 1. 目标与上线定义

在不运行新 calibration/holdout 的前提下，尽快把当前唯一 AI 链部署到 production
环境，并用专用租户、内部账号、脱敏 fixture 和 100% 人工复核完成最小真实供应商演练。

本计划中的“上线”只表示：

- API、Celery worker、管理端、PostgreSQL、Redis、对象存储和新 AI 链在 production
  环境运行。
- 普通租户保持 `off`，专用受控租户才允许短时 `execute`。
- 每个输出必须由内部人员确认，禁止向普通用户自动交付。
- 演练后立即执行 `execute -> plan_only -> off`，保留完整审计证据。

本计划不表示阶段 C `GO`、D6-C/D7-B 完成、公开生产自动交付或 98%/99% 质量门槛达标。

## 2. 已知边界

- D6-C C2/C3 延期且未执行；旧 calibration 仍为 `EXTEND`。
- RealKujialeAdapter 已接线，用户已确认 production/体验版户型搜索和渲染存在真实流量；
  但 production 运行 SHA、数据库配置与 job 快照尚未归档，不能把用户侧可见结果等同于
  L1-L5 全部验收完成。
- 当前实际 ControlBundle 仍是 whitebox/semantic 双图，Q3 保持 `shadow`，recovery
  保持 `off`；输入保真与 style_ref 三图整改转 AI-RENDER-620。
- 生产 Compose、部署、迁移、备份、回退和 Smoke 脚本已存在。
- 服务器、域名/备案、GitHub Production Environment、GHCR、COS、生产密钥和微信真机状态
  属外部环境，必须在 L0 据实盘点。
- D6-B 的三 fixture/15 元授权不得复用；任何 production 供应商调用仍需新的明确授权。

## 3. 实施顺序

### L0：零付费生产上线预检

状态: 已完成（结论 `BLOCKED`）

- [x] 冻结候选 Git SHA，并将生产域名/服务器、部署账号、镜像、
  `.env.production`、备份和回退逐项记录为已确认或阻塞。
- [x] 运行 production Compose/脚本/工作流测试、配置模板检查、镜像构建前验证和密钥扫描。
- [x] 盘点腾讯云服务器、域名/备案、GitHub Environment、GHCR、COS 和微信真机的实际状态。
- [x] 形成 `BLOCKED` 结论；供应商调用、图片生成和费用均为 0。

L0 历史执行快照（2026-07-28）：

- 候选源码基线为 `22eed921539d6d6153efc33ad89a5061fad67781`；production Compose、
  API/Admin Dockerfile 和全部生产 shell 脚本检查通过。
- 部署定向测试 `17 passed`；环境模板占位值、旧链和高置信度密钥扫描均 fail-closed。
- 应用 recovery 默认值为 `off`；L1 仍需在实际数据库和租户配置上复核。
- 当时远端缺少候选提交，GitHub 登录失效，Production Environment、GHCR 和部署 secrets
  无法确认。
- 腾讯云服务器、正式域名/备案、部署账号、COS、真实生产配置和微信真机状态没有可核验
  证据。
- 小程序 `trial/release` 当时仍指向临时域名，正式域名和订阅模板未完成。

进入 L1 的最短顺序：恢复 GitHub 登录并推送发布 SHA，确认 Production Environment/GHCR，
再核验腾讯云、域名/备案、COS、生产配置和微信合法域名。该快照只记录 L0 当时状态；
执行 L1 前必须重新盘点外部资源，不能沿用历史判断。

### L1：以 `off` 部署 production

状态: 未开始（L0 阻塞项解除后进入）

- [ ] 构建并冻结同一完整 Git SHA 的 API/Admin 镜像和部署包。
- [ ] 执行环境校验、备份、migration、Compose 部署和 `/healthz`、`/readyz`、管理端 Smoke。
- [ ] 确认普通租户和专用租户 recovery mode 均为 `off`，不存在启动即付费调用。
- [ ] 演练版本回退；失败时恢复上一 release，不回退旧渲染链。

### L2：配置专用受控租户

状态: 未开始

- [ ] 在管理端配置 production AI 供应商、质量模型、对象存储和专用内部账号，不在仓库或
  对话中暴露密钥。
- [ ] 冻结专用租户、脱敏 fixture、最大任务数、最大调用数、成本上限、deadline、
  100% 人工复核和 `execute -> plan_only -> off` 回退边界。
- [ ] 普通租户继续 `off`；小程序不得向普通用户暴露受控结果。
- [ ] 取得 production 外发范围与最大费用的新明确授权。

### L3：production 最小受控演练

状态: 未开始

- [ ] 只对专用租户短时开启 `execute`，运行获批的最小 fixture 批次。
- [ ] 逐输出记录任务终态、attempt、成本、时延、Q0-Q3、selected/provenance 和人工结论。
- [ ] 达到任务数、调用数、费用、deadline 或安全停止线时立即停止。
- [ ] 完成后无条件切回 `plan_only` 再切 `off`。

### L4：观测、回退与受控上线结论

状态: 未开始

- [ ] 验证 API/worker/数据库/Redis/对象存储、通知、配额、重复调用和失败收敛。
- [ ] 执行 production rollback drill，确认数据和审计链保留。
- [ ] 形成 `CONTROLLED_PRODUCTION_DRILL_PASS/STOP`，不得写为阶段 C `GO`。
- [ ] 若通过，只允许继续专用内部流量；普通用户自动交付保持关闭。

### L5：真实用户上线前置

状态: 延期

- [ ] 接入真实酷家乐 adapter 并完成小程序户型确认、3D 结构、任务创建和管理端详情验收。
- [ ] 恢复 D6-C C2/C3 或形成经批准的等价正式质量证据。
- [ ] 阶段 C 正式 `GO` 后才允许扩大灰度、公开自动交付和 D7-B 收口。

## 4. 每轮执行规则

- 每轮只推进一个 L0-L5 子任务，并在开始前创建独立任务级plans。
- L0-L2 的只读检查、部署和配置冻结不得产生供应商调用。
- L3 前必须重新展示脱敏外发范围、最大输出数和最大费用，并取得明确授权。
- 外部资源或凭证缺失时标记具体阻塞，不用本地替身冒充 production 成功。
- 所有状态同步到本计划、阶段 D/MVP 主计划、规格索引和项目进度。

## 5. 完成条件

L0-L4 完成后，AI-RENDER-610 只能标记为“受控 production 演练完成、公开自动交付
阻塞”。只有 L5 与 D6-C/D7-B 正式完成后，项目才可以写为公开生产上线完成。
