# AI-RENDER-610 L0：零付费生产上线预检实施计划

状态: 已完成（结论 `BLOCKED`）

任务编号：AI-RENDER-610 L0

上位计划：[AI-RENDER-610 受控生产环境上线实施计划](2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)

操作记录：[AI 渲染受控生产环境上线](../../runbooks/ai-render-controlled-production-launch.md)

## 1. 目标与边界

在不调用万相、Qwen 或其他图片/质量供应商的前提下，验证当前候选版本能否以
`render_recovery_mode=off` 安全部署到 production，形成
`READY_TO_DEPLOY_OFF/BLOCKED` 结论和可复核阻塞清单。

本任务不构建或推送正式镜像、不连接生产数据库执行 migration、不部署服务器、不创建
渲染任务、不生成图片、不产生供应商费用，也不改变阶段 C `EXTEND`。

## 2. 冻结输入

- 候选源码基线：`22eed921539d6d6153efc33ad89a5061fad67781`。
- 分支：`main`；本地相对 `origin/main` 超前状态和远端可构建性必须据实验证。
- 部署拓扑：`infra/production/docker-compose.yml` 单机 A 方案。
- 部署账号预期值：`wangjia-deploy`；实际服务器账号状态待外部盘点。
- 环境文件：`infra/production/.env.production.example` 为模板，真实
  `.env.production` 只能在生产主机保存。
- 恢复边界：首次部署和升级必须为 `off`，L0 不得切换 `plan_only/execute`。

工作区中与本任务无关的未提交代码、生成契约和未跟踪文件不属于候选源码基线，不得纳入
验证、暂存或提交。

## 3. 涉及文件或模块

- `.github/workflows/deploy.yml`
- `infra/production/docker-compose.yml`
- `infra/production/.env.production.example`
- `infra/production/scripts/`
- `infra/production/nginx/`
- `infra/production/systemd/`
- `apps/api/tests/deployment/`
- `docs/runbooks/tencent-lighthouse-production-deployment.md`
- `docs/runbooks/ai-render-controlled-production-launch.md`
- 上位计划、MVP 主计划、清理清单、规格索引和 `docs/project-progress.md`

## 4. 实施步骤

- [x] 创建 L0 独立任务级实施计划并记录候选源码基线。
- [x] 审计 Compose、生产环境模板、部署工作流、部署/备份/恢复/回退/Smoke 脚本。
- [x] 运行 production 部署定向测试、静态旧链扫描、配置模板和 shell 语法检查。
- [x] 检查仓库高置信度密钥、真实 `.env.production` 误提交和 recovery 默认模式。
- [x] 盘点候选 SHA 的远端可用性、GitHub Actions/Environment、GHCR、腾讯云服务器、
  域名/备案、COS、生产密钥和微信真机状态。
- [x] 记录每项为“已确认、未确认或阻塞”，不得读取或输出密钥值。
- [x] 形成 `READY_TO_DEPLOY_OFF/BLOCKED` 结论和 L1 进入条件。
- [x] 同步上位计划、MVP 主计划、清理清单、规格索引、运行手册和项目进度。
- [x] 验证并冻结 L0 独立提交范围。

## 5. 验证方式

```sh
cd apps/api
uv run pytest \
  tests/deployment/test_production_compose.py \
  tests/deployment/test_production_scripts.py \
  tests/deployment/test_deploy_workflow.py
cd ../..
bash -n infra/production/scripts/*.sh
npm run check:ai-render-retired-paths
git diff --check
```

根据本机 Docker、GitHub CLI 和外部云访问状态补充只读检查。缺少登录态或资源标识时标记
为“未确认/阻塞”，不得使用本地替身冒充 production 已就绪。

## 6. 上下游影响

- 上游候选源码内容不在 L0 修改；若验证发现缺陷，L0 结论为 `BLOCKED`，另立修复任务。
- 下游只有 `READY_TO_DEPLOY_OFF` 才能进入 L1；L1 仍必须以 `off` 部署并执行实际
  migration、Smoke、备份和回退。
- L0 不提供质量准入证据，不替代 D6-C C2/C3、阶段 C `GO` 或 D7-B。

## 7. 完成条件

1. 本地可验证的生产部署资产全部通过，或阻塞原因已精确记录。
2. 外部资源逐项记录实际确认状态，不以猜测填充。
3. 候选 SHA、环境模板、镜像、备份和回退边界可复核。
4. 结论只能为 `READY_TO_DEPLOY_OFF` 或 `BLOCKED`。
5. 全程供应商调用、图片生成和供应商费用均为 0。

## 8. L0 执行结果

执行日期：2026-07-28

结论：`BLOCKED`

### 8.1 已确认

- 候选源码基线为 `22eed921539d6d6153efc33ad89a5061fad67781`，生产相关资产相对
  该 SHA 无工作区漂移；其他未提交改动未纳入验证。
- production Compose 可完整展开，API/Admin Dockerfile 构建检查无警告，全部生产 shell
  脚本语法通过。
- 部署定向测试 `17 passed`，覆盖 immutable image、migration gate、环境校验、Smoke
  失败回退、备份/恢复和 GitHub workflow。
- `.env.production` 未被跟踪且本地不存在；模板占位值会被 `check-env.sh` fail-closed
  拒绝。
- `render_recovery_mode` 应用默认值为 `off`；L1 仍需在实际数据库和租户配置上复核。
- 旧链/高置信度密钥扫描通过；小程序 project/UI/typecheck/lint 静态门禁通过。

### 8.2 阻塞项

1. 候选 SHA 未推送：远端仅有 `main=aca313c6dd554dd90a154fcaccd778d703e4d9b7`，
   本地候选超前 25 个提交，GitHub Actions 无法构建该候选。
2. GitHub CLI 的 `tonycc` 登录已失效，Production Environment、部署 secrets、
   `PRODUCTION_BOOTSTRAPPED` 和 GHCR 镜像状态无法确认。
3. 没有可核验的腾讯云服务器公网 IP、正式域名/ICP 状态、部署账号或 SSH 连通性记录。
4. 没有可核验的真实 `.env.production`、COS 备份 Bucket/CAM 权限或备份来源标识。
5. 小程序 `trial/release` 仍指向 `https://zhengyu.nat300.top`，release 订阅模板 ID
   为空；目标生产域名、合法域名配置和真机验收未确认。

### 8.3 进入 L1 前的最短解除顺序

1. 恢复 GitHub 登录，确认远端仓库、Production Environment 和 GHCR 权限。
2. 确认本地 25 个提交的发布范围，推送后重新冻结可由 Actions 获取的完整 SHA。
3. 提供并核验腾讯云服务器、正式域名/备案、部署账号、COS 和生产配置文件。
4. 保持 `PRODUCTION_BOOTSTRAPPED` 非 `true`，先完成镜像与部署包构建。
5. 将小程序 `trial/release` 切到正式 HTTPS 域名并完成微信后台合法域名和真机验收。

本轮供应商调用 0、图片生成 0、供应商费用 0 元。
