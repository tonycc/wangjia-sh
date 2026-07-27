# 项目进度

> 更新日期：2026-07-27。本文档以代码仓库当前 `main` 实际落地和最新准入记录为准。

## 当前口径

本项目已形成微信小程序、FastAPI API、Celery worker、对象存储、Vue 管理端的本地验收闭环，并在 MVP 主链路之上完成了**供应链能力扩展 Phase 0–1**（IAM、物料域；原 Phase 2 报价域已被智能算量 v2 干净切换取代）、一轮**管理端 UI 重构**、**AI 唯一在线链 D1-D4 收口**，以及**运行时配置单一来源**收口。

当前渲染运行目标态为：冻结输入与 ControlBundle → 多图 AI 主生成 → Q0-Q3 → 单 bbox
repair/一次全局重生成 → 唯一 selected 或稳定失败。PBR、Blender、shadow、Liblib、旧
Refiner 和单图控制兼容不再是在线回退链。运行时仍保留酷家乐临时样本数据；真实酷家乐 API
尚未接入。

## 已完成范围

### MVP 主链路

- 小程序 C 端主流程：微信快捷登录、手机号授权、户型搜索与确认、2D/3D 户型结构查看、风格选择、户型布局确认、创建渲染任务、等待页、结果页、咨询提交。
- 后端主链路：用户身份、手机号绑定、每日额度、户型快照、结构快照、渲染任务状态机、Celery 入队、AI 渲染、对象存储、线索归档。
- MVP 管理端：账号密码登录、角色权限、审计记录、Dashboard、用户、线索、渲染任务、风格模板、免费额度、渲染策略、运营开关。

### 供应链能力扩展（Phase 0–1 已落地，原 Phase 2 已被智能算量 v2 取代）

- **Phase 0 IAM 基础**：多租户身份、平台/租户登录分流、平台 token 显式绑定校验、认证 token 与权限、供应链认证 UI 外壳、租户角色管理 UI。
- **Phase 1 物料域**：物料品牌/分类/产品/SKU/价目表 模型与接口，管理端物料供应 UI。
- **原 Phase 2 报价域**：已被智能算量 v2 干净切换取代，无兼容入口；现由 quantity 域承载 SU 算量接入（`POST /api/v1/su/quantities`）与导出。

### AI 唯一在线链（当前主线）

- **输入与控制**：SceneSpec/layout revision、相机、尺寸和模型配置冻结；同源白模、Semantic、
  instance、depth、protect mask 组成版本化 ControlBundle。
- **质量与恢复**：Q0-Q3、write-ahead attempt、候选优先质量闸、单 bbox repair、一次全局
  重生成、成本/deadline、候选裁决、唯一 selected 和 provenance 已接入。
- **阶段 B2**：Q3 正式人工准入为 `GO`。
- **阶段 C**：工程链和真实 calibration 已完成，当前结论 `EXTEND`。39 输出中识别出
  22 个 Q3 false negative、15 个 false positive、12 个 false failure；24 个全局重生成
  没有人工正收益。holdout fail-closed 门禁已启用，当前配置不能进入正式 holdout。
- **阶段 D**：D1-D4 已完成，删除 Liblib、旧 Refiner、单图兼容和旧变体运行语义；
  API、管理端和小程序已统一为新 AI 链；下一项为 D5 部署依赖与静态清理。
- **上线策略**：阶段 C `EXTEND` 不再阻塞 D4-D5 和 D6-A 自动化验收。完成 C9-R1 低成本
  Q3 离线回放后，可在专用内部租户小批量运行 D6-B `execute`，逐输出人工确认；公开生产
  自动交付仍需一次新 calibration、holdout 和阶段 C 正式 `GO`。

### 管理端与运行时配置

- 管理端 UI 重构：工作台风格、Dashboard 图表骨架、供应链与运营各视图统一。
- 运行时配置单一来源：AI 供应商、酷家乐、微信、万象等配置统一在管理端可视化维护；密钥 Fernet 加密落库、掩码展示、连通性测试；启动幂等种子捕获非默认 env 值；feature flag（如 `consult_lead_enabled`）。

### 环境与运行时收口

- 只维护 `local` 和 `production` 两类环境口径，本地启动默认使用 API 端口 `8001`。
- 已删除微信登录替身、手动手机号绑定、固定 admin token 兜底、AI 渲染替身、本地文件存储暴露、轻量渲染队列、小程序结果页静态兜底图，以及静态 HTML 原型（C 端以 `docs/product/prototypes/final-ui/` 设计稿为基准）。

## 当前保留项

- `apps/api/app/integrations/kujiale/mock.py`：酷家乐临时样本 adapter。
- `apps/api/app/integrations/kujiale/mock_meshes.json`：酷家乐临时样本 mesh 数据。

保留原因：酷家乐真实 API 还没有正式对接，小程序确认户型和渲染链路仍需要 `MockKujialeAdapter` 提供户型与 mesh 数据。真实 adapter 完成并通过小程序户型确认、3D 结构展示、渲染任务创建和管理端任务详情验收后，再删除上述两项。详见 [运行时替身清单](runbooks/runtime-substitutes.md)。

## 已知待办

1. **D4-D5 上线工程收口**：小程序真实成功/失败/重新生成流程、失败文案、部署依赖、
   运行手册、静态退出 allowlist 和发布前检查。
2. **C9-R1 低成本质量修正**：复用既有 63 张 panel 和人工终值；优先纯规则回放，不重新
   生成装修图片。
3. **D6-A/B 受控演练**：先自动化 E2E/失败注入，再以专用内部租户小批量真实 `execute`，
   逐输出人工确认并演练 `execute -> plan_only -> off`。
4. **正式质量准入**：链路稳定后只运行一次新 calibration 和一次性 holdout；达标后才扩大
   灰度并允许真实用户自动交付。
5. **接入真实酷家乐 adapter**，替换当前临时样本数据源（公开生产真实户型的核心阻塞）。
6. **管理端 Dashboard `daily_trend`**：补近 N 天成功/失败计数和前端类型契约。
7. **生产环境准备**：密钥、对象存储、Redis、Celery worker、管理端账号、小程序真机验收。

代码级遗留问题（渲染/布局链路梳理出的 6 项）见 [待处理问题清单](backlog.md)。

## 最近验证

2026-07-27 在 `main`：

- 阶段 C calibration 39/39 输出终态、双盲定稿、揭盲评分和逐例失败归因完成。
- Calibration audit、holdout 门禁及 eval schema 定向验证：`115 passed`；Ruff、脱敏扫描、
  OpenAPI drift 和 `git diff --check` 通过。
- D1-D3 的代码清理、迁移、OpenAPI/client 和 execute 闭环测试已完成，详细验证见
  AI-RENDER-600 阶段计划；D4-D7 尚未完成。

完整发布前验证的标准命令集另见 [本地开发 runbook](runbooks/local-development.md)、[管理端本地验收清单](runbooks/admin-web-local-acceptance-checklist.md) 与 [小程序发布检查清单](runbooks/wechat-miniapp-release-checklist.md)，至少包括 `ruff check`、`validate:ui`、`lint:admin`、`build`、`typecheck:wechat`、`lint:wechat`、`scripts/start-local.sh --check`、`git diff --check`。

## 下一步

1. 执行 D4：完成小程序真实成功/失败/重新生成流程和管理端/API 收口。
2. 执行 D5：完成部署依赖、运行手册、静态退出 allowlist 和发布前检查。
3. 执行 C9-R1：现有 63 张 panel 离线回放与最小保守修正，不生成新装修图片。
4. 执行 D6-A/B：自动化 E2E/失败注入后，专用内部租户小批量真实演练并回退。
5. 归档 D7-A，状态写为“内部演练完成、公开生产阻塞”。
6. 链路稳定后只执行一次新 calibration/holdout；阶段 C 正式 `GO` 后扩大灰度。
7. 并行准备真实酷家乐 adapter 与生产环境依赖，公开生产前完成真机验收。
