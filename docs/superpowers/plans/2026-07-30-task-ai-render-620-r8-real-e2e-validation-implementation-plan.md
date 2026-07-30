# AI-RENDER-620 R8：真实流程端到端实测实施计划

状态: 进行中（零费用准备）

任务编号：AI-RENDER-620-R8

上级计划：[AI-RENDER-620 真实户型输入保真与三图风格控制整改实施计划](2026-07-29-task-ai-render-620-input-fidelity-style-ref-implementation-plan.md)

## 1. 本次目标

将 R0-R7 的同一候选 Git SHA 部署到体验版连接的 production 后端，不做双图/三图 A/B，
直接从微信小程序完成至少一轮“真实酷家乐户型 → 结构/布局 → 系统视角 → 风格 →
三图供应商请求 → 对象存储 → 结果页”的可追溯实测。

本任务保持 Q3=`shadow`、recovery=`off`。真实部署、真实酷家乐读取和对象存储验证不授权
额外 AI 图片调用；真实主渲染和 Q3 质量模型调用必须在执行前列明脱敏外发范围、预计
调用次数和费用上限，并取得本任务的新明确授权。

## 2. 涉及模块

- 发布链：`.github/workflows/deploy.yml`、`infra/production/`、生产运行 SHA 与健康检查。
- 小程序：体验版 API 域名、真实选户型/布局/视角/风格/结果页。
- 后端：酷家乐结构、SceneSpec/CameraViewport/ControlBundle、渲染任务与 shadow 报告。
- 证据：管理端任务详情、数据库非敏感摘要、对象存储资产及本任务运行记录。

## 3. 实施步骤

- [ ] 冻结候选 SHA、工作区状态、远端差异和自动部署触发条件。
- [x] 运行 production Compose、部署脚本、工作流、OpenAPI 及 R7 后端/两端前端部署前
  自动化验证。
- [ ] 在候选 production 发布中执行 Alembic migration，并确认数据库 revision 与候选
  head 一致；本地数据库未运行，不以 SQLite 或空库替代 production 迁移证据。
- [ ] 核对 production Q3=`shadow`、recovery=`off`、默认模型、StyleTemplate、
  style reference、酷家乐 AppUID 和对象存储配置；只记录配置状态与脱敏标识。
- [ ] 从历史问题中选择一个代表性真实户型；优先覆盖家具较多并含真实窗的空间，具体
  房间数由该户型实际结构决定，不设置 A/B 样本量。
- [ ] 固定首轮外发范围、预计主渲染/Q3 调用次数、单价依据和人民币费用上限，取得明确
  授权；未授权前调用数必须为 0。
- [ ] 推送候选 SHA，确认 GitHub Actions 构建、部署和 production smoke 均成功，确认
  API/Worker 运行同一 SHA。
- [ ] 在体验版完整执行真实流程，记录 job/scene/attempt、输入 hash、三图角色与最终
  结果，禁止记录签名 URL、密钥、手机号或用户隐私。
- [ ] 人工核对视角、门窗、家具、整体空间比例、风格和小程序结果来源标签；核对 Q2/Q3
  shadow 不改变 selected，recovery 仍为 off。
- [ ] 发现问题时定位并修复，再用相同真实流程复测；每次新增付费调用前重新核对剩余额度。
- [ ] 同步本计划、上级计划、主计划和规格索引的真实状态。

## 4. 当前执行记录

执行日期：2026-07-30

- R7 已提交为 `b2f13abea52f45304d1f308670f998b15d5a57a3`；本地 `main` 比远端
  `origin/main` 领先 6 个提交，包含 R2-R7。R8 准备改动尚未提交，因此最终候选 SHA
  尚未冻结。
- 推送 `main` 会由 `.github/workflows/deploy.yml` 自动检测 API、管理端和契约改动，
  构建相同 SHA 的不可变镜像并部署 production；小程序源码只做验证，不会由该工作流
  自动上传体验版。
- 体验版/正式版 API 域名均为 `https://gzzyai.com`；`/healthz` 和 `/readyz`
  当前分别返回 `ok` 与 `ready`。
- Bash 语法、production Compose config、OpenAPI drift、退役旧链扫描通过；
  production Compose/脚本/工作流/静态扫描定向测试 `22 passed`。
- 发现 R7 的现行 Q2/Q3 shadow 响应缺少退役旧链扫描白名单，已补充精确路径和原因；
  修复后扫描 `997 tracked files / 20 allowlist rules` 通过。
- 新增只读脚本 `apps/api/scripts/render_r8_production_preflight.py`，仅输出模式、配置完整性、
  非敏感模型标识/单价、已审批风格图数量、活动任务和待投递渲染事件数量；敏感字段
  不输出。脚本测试及 Ruff 通过，`2 passed`。
- production 管理端 Chrome 标签页存在，但自动化未能读取页面主体，不能据此确认数据库
  配置；GitHub CLI 登录令牌已失效；本地 Docker 未启动，本地数据库也未运行。
- 截至当前：未推送、未部署、未创建渲染任务，供应商调用 0，新增费用 0 元。

## 5. 验证方式

- production release、API、Worker 与候选 Git SHA 一致，健康检查和部署 smoke 通过。
- 至少一个真实任务可追溯到酷家乐结构、SceneSpec、CameraViewport、三图
  ControlBundle、供应商 attempt、selected 资产和 Q2/Q3 shadow 报告。
- 最终结果在体验版可见并明确标注来源；失败时仍显示预览、最近结果或可操作失败状态。
- Q3 保持 `shadow`，recovery 保持 `off`，无自动候选替换或自动重生成。

## 6. 停止线

- production 配置无法证明 Q3=`shadow` 或 recovery=`off`。
- 候选 SHA、API 与 Worker 运行 SHA 不一致，或部署 smoke 失败。
- 外发范围、调用次数、单价或费用上限未确认。
- 控制图/风格图包含超出装修渲染所需的用户隐私或不可授权内容。
- 首轮复现窗变门、意外开口或严重视角漂移且无法从冻结输入定位；停止新增付费调用，
  先修复确定性链路。

## 7. 上下游影响

- 上游：R0-R7 已提交的结构、视口、构图、三图输入、preflight 和结果可见性能力。
- 下游：R8 完成后才能将 AI-RENDER-620 标记为完成；该结论仅代表真实功能实测，不代表
  A/B 或统计质量准入。
