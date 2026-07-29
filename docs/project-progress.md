# 项目进度

> 更新日期：2026-07-29。本文档以代码仓库当前实际落地、AI-RENDER-620 R2
> 完成状态和最新正式记录为准。

## 当前口径

本项目已形成微信小程序、FastAPI API、Celery worker、对象存储、Vue 管理端的本地验收闭环，并在 MVP 主链路之上完成了**供应链能力扩展 Phase 0–1**（IAM、物料域；原 Phase 2 报价域已被智能算量 v2 干净切换取代）、一轮**管理端 UI 重构**、**AI 唯一在线链 D1-D5 收口**、**C9-R1 Q3 离线保守回放**，以及**运行时配置单一来源**收口。

当前渲染目标态为：冻结输入与 ControlBundle → 多图 AI 主生成 → Q0/Q1 固定执行
与 Q2/Q3 可配置门禁 → 单 bbox repair/一次全局重生成 → 唯一 selected 或稳定失败。
当前实际主模型输入仍是 `whitebox + semantic` 双图，尚未接入 `style_ref`；Q2/Q3
默认 `shadow`，普通业务基线 recovery=`off`。恢复代码仍存在，但本轮不启用
`plan_only/execute`。PBR、Blender、PBR shadow、Liblib、旧 Refiner 和单图控制兼容
不再是在线回退链。RealKujialeAdapter 已接线并可由运行配置选择；Mock 只保留给测试和
本地演示。用户已确认 production/体验版存在真实户型搜索与渲染流量，精确 production
SHA、模型配置和任务快照仍由 AI-RENDER-620 R8 随新建真实任务补证。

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

- **输入与控制**：当前 `ControlBundleV1` 只包含同源 whitebox/semantic；instance、
  depth、protect mask 和 style_ref 尚未进入当前 bundle。新任务家具控制算法版本为
  `filled_v3`，多图请求显式标注图1/图2角色。完整视口与风格图仍由 AI-RENDER-620
  后续整改。
- **真实开口规范化**：AI-RENDER-620 R1 已完成。真实与 Mock 酷家乐入口统一归一
  门、窗、普通开口，保留原始类型/子类型/宿主墙/自身跨度/真实标高；SceneSpec V1、
  whitebox、semantic、透视可见性和小程序 2D/3D 预览使用同一几何。未知类型、缺失
  自身几何和宿主墙不匹配均有可观测告警。
- **SceneSpec 冻结回放**：AI-RENDER-620 R2 已完成。新任务使用 `SceneSpecV2`
  冻结规范化开口、结构/布局版本、控制图与尺寸配方、StyleTemplate 和最终 Prompt；
  pipeline/preflight/控制图及重试只消费 V2 冻结输入，历史任务继续按 V1 回放。job
  与 SceneSpec 配方漂移会在供应商调用前以 `input_snapshot_invalid` 失败。
- **质量与恢复**：Q0-Q3、write-ahead attempt、候选优先质量闸、单 bbox repair、一次全局
  重生成、成本/deadline、候选裁决、唯一 selected 和 provenance 已接入；运营端已增加
  Q2/Q3 `off/shadow/enforce` 配置，Q0/Q1 固定执行；运营端同时展示恢复交付模式和
  质检是否实际参与 selected 前裁决。
- **阶段 B2**：Q3 工程接入完成，Pilot 正式记录结论为 `EXTEND`，Q3 保持 `shadow`。
- **阶段 C**：工程链和真实 calibration 已完成，当前结论 `EXTEND`。39 输出中识别出
  22 个 Q3 false negative、15 个 false positive、12 个 false failure；24 个全局重生成
  没有人工正收益。C9-R1 将 8 条干净主图保留为自动接受、31 条收敛为人工复核、0 条
  全局重生成，内部演练门为 `PASS`；正式 holdout 仍被 fail-closed 阻塞。
- **阶段 D**：D1-D7-A 与 C9-R1 已完成，状态为“工程完成、内部演练完成、公开生产阻塞”。
  API、管理端、小程序和部署链已统一为新 AI 链；
  generation/repair/regeneration/备用模型、成本/deadline、失败注入、配额、通知、幂等、
  租约和 fencing 已通过自动化验收。D6-B 已冻结三输出、专用租户、15 元批次停止线和
  自动回退；3 个真实输出均由 `lead-01` 判定 `PASS`，结论为
  `INTERNAL_DRILL_PASS`，最终模式为 `off`。D6-C C0 零付费 readiness 已完成：现有
  18 case/54 输出即使全通过也不能用单侧 95% Wilson 界证明推荐的 98%/99% 门槛；
  结论为 `BLOCKED_BEFORE_PAID_RUN`。C1 已冻结专用范围 100% 人工复核、禁止自动用户
  交付、54 输出受控证据边界、calibration 15 元/holdout 6 元停止线，以及
  summary-v2/双人 freeze 工具；公开生产 98%/99% 门槛保持未满足、不豁免。
- **当前实测策略**：按 2026-07-29 决定，AI-RENDER-620 不再执行双图/三图 A/B 或统计
  准入；功能开发完成后直接走真实小程序、酷家乐、后端、对象存储和供应商全链路实测。
  Q3 保持 `shadow`，recovery 保持 `off`，成功主结果始终允许用户查看。

### 管理端与运行时配置

- 管理端 UI 重构：工作台风格、Dashboard 图表骨架、供应链与运营各视图统一。
- 运行时配置单一来源：AI 供应商、酷家乐、微信、万象等配置统一在管理端可视化维护；密钥 Fernet 加密落库、掩码展示、连通性测试；启动幂等种子捕获非默认 env 值；feature flag（如 `consult_lead_enabled`）。

### 环境与运行时收口

- 只维护 `local` 和 `production` 两类环境口径，本地启动默认使用 API 端口 `8001`。
- 已删除微信登录替身、手动手机号绑定、固定 admin token 兜底、AI 渲染替身、本地文件存储暴露、轻量渲染队列、小程序结果页静态兜底图，以及静态 HTML 原型（C 端以 [高保真 UI 基准](product/prototypes/final-ui/README.md) 为准）。
- 文档入口已收口：当前渲染规格只保留 AI 唯一生产链、阶段 B/C、阶段 D 总记录与
  AI-RENDER-610；已完成的逐任务计划通过 Git 历史追溯，不再留在当前文档集。

## 当前保留项

- `apps/api/app/integrations/kujiale/mock.py`：酷家乐临时样本 adapter。
- `apps/api/app/integrations/kujiale/mock_meshes.json`：酷家乐临时样本 mesh 数据。

保留原因：作为自动化测试和本地演示 fixture。业务租户可通过 `kujiale_mode=real` 使用
RealKujialeAdapter，不得再把 Mock 描述为 production 唯一数据源。

## 已知待办

1. **AI-RENDER-620 R3-R8**：统一视口、接入 style_ref 三图并完成真实流程实测。
2. **R8 production 证据采集**：随新建真实任务同步保存运行 SHA、默认业务租户渲染配置、
   job 冻结快照和酷家乐原始类型分布；不再阻塞本地 R1-R7 开发。
3. **管理端 Dashboard `daily_trend`**：补近 N 天成功/失败计数和前端类型契约。
4. **生产环境准备**：密钥、对象存储、Redis、Celery worker、管理端账号、小程序真机验收。

> 2026-07-28 路线决策：D6-C C2/C3 延期且保持未完成，阶段 C 维持 `EXTEND`；
> 先执行 AI-RENDER-610 受控 production 上线。本次调整未调用供应商、未生成图片、
> 未产生供应商费用。

代码级遗留问题（渲染/布局链路梳理出的 6 项）见 [待处理问题清单](backlog.md)。

## 最近验证

2026-07-29 在当前工作区：

- AI-RENDER-620 R2 完成：SceneSpec、建单冻结、pipeline/worker、快照完整性和 scene
  compiler 相关回归 `187 passed`；最终核心冻结/回放复跑 `47 passed`；Ruff 与
  `git diff --check` 通过。未调用 AI 供应商、未生成付费图片。
- AI-RENDER-620 R1 完成：后端户型、适配器、缓存、SceneSpec、控制图、scene compiler
  和 worker 相关回归 `249 passed`，Ruff 通过；小程序 `55 passed`，typecheck、lint
  通过。未调用 AI 供应商、未生成付费图片。

2026-07-28 在 `main`：

- 效果图机位收敛为每个空间一个系统最佳视角：沿用主角、家具正面、理想距离、
  避障和凹房视线合法性评分，仅返回最高分项；历史多机位缓存通过 storage v3 隔离，
  3D/2D 两套效果图页统一移除第二预设入口，仍允许在最佳视角上微调。
- 修复生成控制链：新任务冻结 `furniture_control_style=filled_v3`，whitebox 与 Semantic
  共用同一 FurnitureLayout、相机和 z-buffer；卫生间使用可辨认的马桶/洗手台代理几何、
  非实心淋浴框和独立分类色，Prompt 明确洁具完整性并禁止替换为厨房水槽或岛台。历史
  `none/filled` 保持可回放；边缘开口按 Semantic 同口径执行近平面和画幅裁剪，部分进入
  画幅的窗不再被 Prompt 错写为“无窗”。可见开口进一步记录左/正面/右侧所属墙面，
  Prompt 明确禁止侧墙窗跨墙角移动到正面墙或家具后方。未调用供应商、未生成效果图、
  未产生供应商费用。
- 完成质检与 candidate-first 复审修复：局部修复候选 B 强制完整 Q0-Q3 复评，
  A/B 比较改用真实候选裁决；Q3 由服务端按指标和 error issue 归一 PASS/FAIL，
  warning/info 不驱动恢复，线框降级保留原始布尔值、issue presence 和 confidence；
  Q3 `FAIL` 无可执行 issue 时 fail-closed，损坏 execute 快照不得回落普通 selected。
- Q3 重投增加同场景查找/创建行锁与冻结超时租约窗口：活跃 attempt 只重试、不二次
  调用供应商，过期 attempt 才收敛 `quality_vlm_interrupted/UNKNOWN`。新任务冻结
  `q3-semantic-shadow-v3`，旧 v1/v2 保持可回放。
- 后端全量 `2106 passed`；窗户墙面归属链回归 `106 passed`；修复定向 `98 passed`、
  二次交叉回归 `69 passed`、
  v3/旧版本兼容回归 `44 passed`，Ruff 通过。管理端 `75 passed`，typecheck、lint、
  production build、UI 契约和 OpenAPI drift 均通过。

2026-07-27 在 `main`：

- 阶段 C calibration 39/39 输出终态、双盲定稿、揭盲评分和逐例失败归因完成。
- Calibration audit、holdout 门禁及 eval schema 定向验证：`115 passed`；Ruff、脱敏扫描、
  OpenAPI drift 和 `git diff --check` 通过。
- D1-D5 的代码清理、迁移、OpenAPI/client、小程序和部署静态退出已完成；D5 后端全量
  `1979 passed`，Ruff、前端验证、OpenAPI drift、Shell/Compose 和旧链/密钥扫描通过。
- C9-R1 纯离线回放完成：输入 39 输出/63 panel，策略分布 8/31/0；新增付费调用和人工
  标签均为 0，定向与相关回归 `31 passed`，真实回放重复执行逐字节一致。
- D6-A 自动化工程验收完成：最终定向 `67 passed`，worker/质量/配额/通知/API 扩展集
  `145 passed`，后端全量 `2009 passed`；Ruff、管理端 75 测试、小程序 13 测试、两端
  typecheck/lint/UI 门禁、OpenAPI drift 和旧链静态退出扫描通过。
- D6-B 演练准备完成：3 个 calibration-only 输出、专用租户、内部用户、动作/成本/deadline
  和 `execute -> plan_only -> off` 已冻结；相关回归 `84 passed`，Ruff、OpenAPI drift
  和旧链扫描通过。
- D6-B 真实演练 `d6b-20260728-r1` 完成：3 个任务均终态，1 个
  `SUCCEEDED/selected/Q3 PASS`、2 个 `FAILED/candidate/Q3 FAIL`；每例各一次 generation
  与 quality VLM，未触发 repair/A2/备用模型，最终回退到 `off`。三张本地评审图已导出，
  `lead-01` 均判定 `PASS`，报告结论为 `INTERNAL_DRILL_PASS`。后两例作为 Q3 false
  negative 留存，原始报告 SHA-256 为
  `9a95183b5c94cc432434cfe26419ca46b364a590980ae4f707d9013282443907`。
- D7-A 已归档 D1-D6-B 的提交链、删除/改写范围、migration 和数据统计、验证矩阵、
  允许残留、回退边界及未执行项。统一状态为“工程完成、内部演练完成、公开生产阻塞”。
  统一证据入口见
  [阶段 D 总计划与归档](superpowers/plans/2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)。
- D6-C C0 零付费 readiness 完成：D6-C、holdout 门禁与旧 scorer 回归 `35 passed`，
  Ruff 通过；报告结论 `BLOCKED_BEFORE_PAID_RUN`，报告 SHA-256 为
  `c7ef5796c2061d39bbe08820d7b60cbd2115aa25352583b3b5b478c38247e631`。本步骤供应商调用
  0、图片生成 0、费用 0 元。详见
  [D6-C 公开生产质量准入](runbooks/ai-render-d6c-production-admission.md)。
- D6-C C1 完成：受控 profile SHA-256 为
  `cdcf33be03ea8560a8510ebaaed8702ea2651bab611164263124d80555dccca9`；最新 readiness
  报告 SHA-256 为 `099ba48a0ae810edaaf8a0bf73a5417d25e85967334bb88da8235d7574edcf4d`，
  结论仍为 `BLOCKED_BEFORE_PAID_RUN`。定向回归 `46 passed`，Ruff、OpenAPI drift、
  旧链扫描和 diff 检查通过；供应商调用、图片生成和费用均为 0。
- AI-RENDER-610 L0 完成：候选源码基线
  `22eed921539d6d6153efc33ad89a5061fad67781`；部署定向测试 `17 passed`，
  Compose、shell、API/Admin Dockerfile、小程序静态门禁和旧链/密钥扫描通过。远端
  `main` 仍为 `aca313c6dd554dd90a154fcaccd778d703e4d9b7`，GitHub 登录失效，
  腾讯云/域名/COS/生产配置和微信真机无法确认，结论 `BLOCKED`。供应商调用、图片生成
  和费用均为 0。

完整发布前验证的标准命令集另见 [本地开发 runbook](runbooks/local-development.md)、[管理端本地验收清单](runbooks/admin-web-local-acceptance-checklist.md) 与 [小程序发布检查清单](runbooks/wechat-miniapp-release-checklist.md)，至少包括 `ruff check`、`validate:ui`、`lint:admin`、`build`、`typecheck:wechat`、`lint:wechat`、`scripts/start-local.sh --check`、`git diff --check`。

## 下一步

1. 解除 AI-RENDER-610 L0 阻塞：恢复 GitHub 登录、确认并推送发布提交、核验
   Production Environment/GHCR、腾讯云服务器、正式域名/备案、COS 和生产配置。
2. 将小程序 `trial/release` 切换到正式 HTTPS 域名并完成微信后台合法域名和真机验收。
3. 阻塞清零后进入 L1，以 recovery `off` 部署同一完整 Git SHA。
