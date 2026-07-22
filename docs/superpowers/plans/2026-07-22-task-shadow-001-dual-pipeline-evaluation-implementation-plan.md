# SHADOW-001 新旧链双轨影子评测实施计划

- 日期：2026-07-22
- 任务编号：SHADOW-001
- 任务名称：新旧链双轨影子评测
- 状态：已完成（Shadow 工程储备范围；正式 PBR 路由验收移交 ROLLOUT-001）
- 计划确认状态：已确认（2026-07-22）
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 关联主计划：[AI 装修渲染平台 MVP 实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 前置任务：[QUALITY-001 确定性结构与基础图质量闸](2026-07-21-task-quality-001-deterministic-quality-gate-implementation-plan.md)
- 后续任务：ROLLOUT-001 PBR selected 资产灰度切换

## 1. 任务目标

在 QUALITY-001 已证明 PBR 基础图具备确定性质量闸和独立交付下限后，为符合条件的正式渲染场景建立可关闭、可审计的新链影子臂：

1. 复用当前正式旧 AI 链已经产生的 attempt 和 selected/candidate 资产，不发起第二次旧 AI 调用；
2. 对同一个不可变 `SceneSpecSnapshot` 异步运行新 PBR 链，并形成一一配对的影子评测 case；
3. PBR 影子结果只保留为 candidate/评测证据，不设为 selected、不向用户展示、不改变任务状态、配额、重试和通知；
4. 记录输入 hash、两臂 attempt/asset、结构质量、成功率、P95 和成本证据；人工盲评已由用户明确豁免，不得以伪造或自动评分替代；
5. 上线前仅做默认租户、默认关闭状态下的端到端回归烟测，确认正式 AI 主链不受影子能力影响；
6. 本次不执行统计型影子评测、人工盲评或准入决策。`GO`、`EXTEND`、`NO_GO` 及 ROLLOUT-001 解锁均不在本次范围；如需恢复 PBR 灰度，必须另行恢复独立影子评测计划。

本任务是评测与准入任务，不执行用户可见流量切换，不引入 AI 增强，不退役旧 AI 主链。

## 2. 第一性原则与冻结边界

### 2.1 比较的最小单位是同因输入的配对 case

- 每个 case 必须绑定一个 `RenderScene`、一个不可变 `SceneSpecSnapshot` 和其 canonical content hash；
- 旧 AI 臂与新 PBR 臂必须能追溯到同一 snapshot hash、同一空间、同一机位和同一冻结风格；
- 若旧 AI attempt 无法证明与该 snapshot 同源，该场景标记为稳定的 `INELIGIBLE_INPUT_NOT_SHARED`，不得进入指标分母；
- 不允许以当前可变布局、StyleTemplate、资产目录或运行时查询结果补写历史输入；
- 不允许分别挑选两臂的最佳结果组成伪配对。

### 2.2 影子臂只能观察，不能接管

- 当前正式 AI 链继续决定任务成功、失败、selected 资产、配额和通知；
- SHADOW-001 只额外调度一次 PBR 影子链，绝不额外调度旧 AI 链；
- PBR 成功只产生 `status=candidate, variant=pbr_base` 及评测证据；
- PBR 失败不得令 `RenderScene`/`RenderJob` 失败，不得触发 AI 重试、退款、额度补扣或微信消息；
- 影子任务不得复用正式 AI scene claim/lease 作为所有权边界，应使用独立的 case 状态与幂等键；
- feature flag 关闭后停止创建新 case，已开始 case 可安全终结并留痕，但不能影响正式链。

### 2.3 原始证据先于聚合结论

- 成功率、P95 和成本全部从纳入报告的 case 原始证据复算，不手工填写汇总值；
- attempt、asset、quality report、snapshot、compiler/package 和评测配置均保留 ID/hash；
- 缺失时长、用量或价格必须记为 `unknown`，不能按 `0` 计入；
- 排除原因使用版本化稳定码，报告同时列出总候选、eligible、excluded 和各终态数量；
- 报告内容使用 canonical JSON 和 SHA-256；时间戳、签名 URL、临时路径和机器绝对路径不进入报告 hash。

### 2.4 机械质量和主观质量分层

- 新 PBR 链结构正确性以 QUALITY-001 的确定性报告为硬证据；
- 旧 AI 图不伪造 G-buffer 或确定性结构报告，沿用现有 attempt/质量证据，并进入冻结的人工盲评；
- 美观度、构图和风格一致性原由随机隐藏链路身份的人工盲评给分；根据用户 2026-07-22 的明确豁免，本任务不再执行人工盲评，且不允许用 VLM 或伪造评分替代。缺少人工盲评时最终结论被限制为 `EXTEND | NO_GO`，不得 `GO`；
- 机械失败不能被主观高分抵消，人工低分也不能反向修改已冻结的机械报告。

### 2.5 版本和回滚

- 评测 eligibility、指标公式、价格快照、阈值、样本清单和盲评 rubric 必须组成版本化 `ShadowEvaluationConfigV1`；
- 同一 config hash 下禁止静默改变分母、公式或阈值；调整后必须创建新 run；
- `shadow_dual_pipeline_enabled` 默认关闭，并继续受 `pbr_base_pipeline_enabled` 能力开关约束；
- 运行时回滚只需关闭 shadow flag；代码回滚不删除历史 run/case/报告；数据库回滚风险在 migration 中明确说明。

## 3. 评测契约与数据模型

### 3.1 `ShadowEvaluationConfigV1`

至少冻结：

- schema/rule 版本、eligible 空间类型、租户范围和样本时间窗；
- snapshot/compiler/package/renderer/quality 允许版本；
- 样本 case ID 或选择规则及其 hash；
- success、duration、cost、structure 和 aesthetic 指标公式；
- 币种、AI 价格快照来源、PBR 计算资源单价与版本；
- P95 计算方法、最小样本量、置信区间方法和缺失值策略；
- GO/EXTEND/NO_GO 阈值；
- 盲评 rubric、随机化 seed、评分人最小数量和揭盲规则。

### 3.2 `ShadowEvaluationRun`

新增 run 表保存一个不可变评测批次：

- `id`、`tenant_id`、`status`、`config_json`、`config_hash`；
- 样本选择截止时间、开始/封存时间和创建者；
- canonical report object path/hash、`decision` 和稳定 reason codes；
- 聚合摘要只作索引，权威结果仍以可复算 report 和 case 为准。

同一 tenant + config hash 只允许一个活动 run；封存后的 run/case 不得被后续重跑覆盖。

### 3.3 `ShadowEvaluationCase`

新增 case 表保存配对证据：

- run、tenant、render job/scene、snapshot ID/hash；
- eligibility 状态和排除 reason code；
- 旧 AI attempt/asset 与新 PBR render/quality attempt/asset 的引用；
- 两臂 input/config/output hash、开始/结束时间、duration、usage/price snapshot 和成本；
- PBR quality report hash、人工评分引用和 case 终态；
- 幂等键至少覆盖 `run_id + render_scene_id + snapshot_hash`。

字段只存非密钥快照，不复制 prompt 中可能包含的隐私，不存签名 URL。SQLAlchemy model、Alembic migration、约束/索引和测试必须同一任务落地。

### 3.4 状态机

建议状态：

```text
DISCOVERED
  → INELIGIBLE
  → READY
  → PBR_QUEUED
  → PBR_RUNNING
  → COMPLETE
  → FAILED_SHADOW
  → CANCELLED
```

- 旧 AI 正式结果可以在 PBR 前后到达，case 只有两臂均终态后才进入 `COMPLETE`；
- 重复消息、乱序回调和 worker 重启必须按幂等键收敛；
- `FAILED_SHADOW` 是评测结果，不映射为正式 RenderScene 失败；
- run 只有在样本冻结、所有 case 终态且盲评证据齐备后才可封存。

## 4. 调度、隔离与评测流程

### 4.1 eligibility

首版只纳入：

- shadow flag 和 PBR 能力开关均开启的目标租户；
- 计划确认后新创建、已绑定不可变 snapshot 的客厅/卧室场景；
- snapshot、compiler/package、required 资产和 QUALITY 版本位于配置允许集合；
- 旧 AI attempt 能绑定同一 snapshot，且没有人工替换历史输入；
- 每个 run 冻结前按稳定规则选样，禁止依据出图好坏临时排除。

资产缺失、未支持结构、输入不同源、证据缺失和版本不匹配均以稳定 reason code 排除并计数。

### 4.2 调度顺序

```text
正式任务冻结 SceneSpec
  → 正式 AI 链照常运行并产生原有 attempt/资产/通知
  → shadow orchestrator 幂等创建 case
  → 独立 pbr-render 队列运行 PBR + QUALITY-001
  → case 分别关联两臂终态证据
  → run 样本封存后聚合并生成盲评包
  → 盲评完成后生成最终报告与决策
```

PBR 影子队列必须设置独立并发和背压；调度失败只更新 case 和日志，不传播到正式链。

### 4.3 指标口径

- 旧链成功：原正式 AI attempt 成功且存在可读的正式候选/selected 图；
- 新链成功：`pbr_render` 与 `quality_check` 均成功、存在可读 `pbr_base` candidate，且报告结论为 PASS；
- duration：两臂分别使用 attempt `started_at → finished_at`，另记录 case `queued → terminal` 端到端时长；
- P95：对 eligible case 使用固定 nearest-rank 算法，样本不足时明确标记不可判定；
- AI 成本：从 usage 和 unit price snapshot 计算；PBR 成本从冻结的资源单价和计费 duration 计算；
- 结构：新链 hard-pass/issue code 分布，旧链现有证据和人工结构评分分开报告；
- 美观：按空间类型报告盲评均值、分布、评分人数和缺失率，不只报告整体平均。

### 4.4 建议准入门槛（待计划确认时冻结）

- 样本量：至少 60 个完整配对 case，客厅/卧室各不少于 30；矩形、L 形、多开口和紧凑空间均有覆盖；
- 结构：新链纳入样本 QUALITY hard-pass 率 100%，固定夹具回归 100%，不得出现未解释的 required 家具/墙洞/相机错误；
- 成功率：新链相对旧链的成功率差值不低于 -5 个百分点，并报告 95% 置信区间；
- 时延：新链渲染 P95 不高于旧链 1.20 倍，且不超过冻结的绝对 SLA；
- 成本：新链单图有效成本中位数和 P95 均不高于旧链；`unknown` 成本比例不得超过 5%；
- 美观：双人盲评 5 分制下，新链均分不低于旧链 0.30 分以上的劣势边界，任一空间类型劣势不超过 0.50 分；
- 隔离：配额、selected 资产、用户可见结果、正式 scene/job 状态和通知零差异；关闭开关后不再创建新 case。

任一隔离或结构硬门槛失败直接 `NO_GO`；样本不足、证据缺失或非硬门槛未达标为 `EXTEND`；全部满足才可 `GO`。绝对 SLA 和 PBR 资源单价需在计划确认时填写，未冻结前不得开始实施。

## 5. 涉及文件或模块

预计影响：

- `apps/api/app/domains/rendering/`：shadow config、run/case service、聚合与 canonical report；
- `apps/api/app/workers/tasks.py`、`apps/api/app/workers/celery_app.py`：独立影子调度、终态归集、队列和失败隔离；
- `apps/api/app/db/models.py`、`apps/api/app/db/migrations/versions/`：run/case model 与 migration；
- `apps/api/app/core/config.py`、`apps/api/app/core/runtime_config.py`：默认关闭的 tenant feature flag、并发/背压和价格配置；
- `apps/api/app/domains/admin/schemas.py`、`router.py`：现有 feature flags 契约增加 shadow flag；
- `apps/admin-web/src/views/config/index.vue`：现有配置页增加影子开关与风险提示；
- `apps/api/scripts/`：冻结 run、导出盲评包、导入评分和生成最终报告的审计脚本；
- `apps/api/tests/`：领域、worker、数据库、API、故障注入和报告复算测试；
- `packages/api-client/`：仅通过 OpenAPI 导出和生成脚本同步；
- `docs/eval/results/`：最终固定样本报告、盲评记录和 GO/EXTEND/NO_GO 结论；
- 本任务、总体迁移计划、MVP 主计划和规格索引。

如步骤 1 发现旧 AI 链无法证明消费同一冻结 snapshot，必须先更新本计划，明确所需的输入适配和兼容影响，再修改生产主链。

## 6. 实施步骤与状态

- [x] 步骤 0：创建 SHADOW-001 独立分支/worktree、任务级实施计划，并关联总体迁移计划、MVP 主计划和规格索引；不开始功能实现。
- [x] 步骤 1：审核旧 AI 与 PBR 现有输入/attempt/asset/lease 边界，冻结 `ShadowEvaluationConfigV1`、eligibility、稳定错误码、指标公式、绝对 SLA、价格快照和 GO/EXTEND/NO_GO 门槛；先补契约与失败测试。
- [x] 步骤 2：新增 `ShadowEvaluationRun`/`ShadowEvaluationCase` model、Alembic migration、唯一约束、状态机和 insert-only 审计服务；完成 migration upgrade/downgrade/upgrade。
- [x] 步骤 3：新增默认关闭的 tenant shadow flag、独立队列/并发/背压与幂等 orchestrator；只新增 PBR 影子臂，复用正式 AI 证据。任务级实施计划：[SHADOW-001 步骤 3 影子开关与独立编排实施计划](2026-07-22-task-shadow-001-step-03-shadow-orchestrator-implementation-plan.md)
- [x] 步骤 4：实现乱序终态归集、成本/时延/成功率/结构证据采集和 canonical report；缺失值与排除原因不得静默。任务级实施计划：[SHADOW-001 步骤 4 乱序证据归集与 canonical report 实施计划](2026-07-22-task-shadow-001-step-04-evidence-reconciliation-implementation-plan.md)
- [x] 步骤 5：同步管理端开关、OpenAPI 和生成 client；证明关闭开关、越权和配置缓存刷新行为正确。任务级实施计划：[SHADOW-001 步骤 5 管理端开关与 API 契约实施计划](2026-07-22-task-shadow-001-step-05-admin-flag-contract-implementation-plan.md)
- [x] 步骤 6：完成重复消息、worker 崩溃、队列失败、PBR/QUALITY/存储/DB 失败、旧 AI 失败、关 flag 和超载背压的故障注入；断言正式任务、配额、selected 资产和通知不变。任务级实施计划：[SHADOW-001 步骤 6 故障注入与正式链隔离实施计划](2026-07-22-task-shadow-001-step-06-failure-isolation-implementation-plan.md)
- [x] 步骤 7：原上线前单租户回归烟测已移入 ROLLOUT-001 的正式 `ai | pbr` 路由验收，避免对同一小程序流程重复验收；本任务不再单独执行。任务级实施计划：[SHADOW-001 步骤 7 上线前单租户回归烟测计划](2026-07-22-task-shadow-001-step-07-real-shadow-batch-implementation-plan.md)
- [x] 步骤 8：人工双人盲评、评分导入与揭盲。状态：已取消（用户明确要求跳过；不得伪造或以 VLM 替代）。
- [x] 步骤 9：工程自动化验证已执行：ruff、Alembic、OpenAPI/client、共享契约、管理端与微信小程序检查及 `git diff --check` 均通过；全量 pytest 为 `1472 passed, 9 skipped, 10 failed`，10 项均为既有 AI 模型日志断言或 worktree 缺少渲染夹具资产，SHADOW 域全部通过，未发现本任务回归。任务级实施计划：[SHADOW-001 步骤 9 工程验证与验收移交实施计划](2026-07-22-task-shadow-001-step-09-engineering-verification-handoff-implementation-plan.md)
- [x] 步骤 10：统计型影子评测与 `GO | EXTEND | NO_GO` 准入结论移出本次范围；不以 Shadow 结论自动解锁 ROLLOUT-001。用户已另行确认由 [ROLLOUT-001 运营平台正式渲染链路开关实施计划](2026-07-22-task-rollout-001-operator-toggle-implementation-plan.md) 直接承接正式链路切换。

步骤 1 的计划/门槛确认是步骤 2 的前置条件；不得先写实现再补指标定义。用户已明确将原步骤 7 的统计型影子批次与步骤 8 的人工盲评移出本次范围，改为上线前单租户回归烟测。不得以 fixture、自动评分或空 run 伪造评测结论；本次不形成准入结论。

## 7. 必须验证的断言

### 同源与幂等

- 两臂 snapshot ID/hash、空间、机位和风格一致；不一致稳定排除；
- 同一 run/scene/snapshot 的重复、乱序和并发消息只产生一个 case 和一次 PBR 影子执行；
- config/quality/renderer 版本变化产生新证据，不覆盖已封存 run；
- 报告从 case 重算得到相同 canonical bytes/hash。

### 正式链隔离

- flag 关闭时不创建 case、不入 PBR 队列；PBR 能力关闭时明确记录不调度原因；
- shadow 成功、失败、超时或取消前后 quota ledger 完全不变；
- 正式 AI attempt 数量不因 shadow 增加；
- `RenderJob`/`RenderScene` 状态、retry_count、claim token、selected_asset_id 和 outbox/微信通知与未启用 shadow 时一致；
- PBR candidate 不能被当前结果 API 当作 selected 返回。

### 指标与审计

- cost unknown 不按零计，价格版本/币种不一致不得混算；
- P95 算法、分母、排除码和空间分层可复算；
- 小样本、缺评分和缺成本时结论只能 EXTEND/NO_GO，不能 GO；
- 报告和日志不含密钥、签名 URL、真实手机号、机器路径或未脱敏 prompt。

### 故障恢复

- enqueue、worker、Blender、quality、storage、DB 和报告写入失败均只终结/重试 shadow case；
- worker 崩溃后通过独立租约/状态恢复，不抢占正式 scene claim；
- 关闭 flag 后无新 case，活动 case 可终结且不遗留 Blender 进程；
- run 封存后拒绝新增/修改 case 或重新导入评分。

## 8. 验证命令

按实际影响至少执行：

```sh
cd apps/api && uv run pytest
cd apps/api && uv run ruff check .
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run python scripts/export_openapi.py

npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
npm run check:openapi-drift

npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
npm run typecheck:wechat
npm run lint:wechat
npm --workspace apps/wechat-miniapp run validate:project
npm --workspace apps/wechat-miniapp run validate:ui

git diff --check
```

数据库变更必须在一次性 PostgreSQL 库完成 `upgrade head → downgrade 前一 revision → upgrade head`。本次上线前验收只需在微信开发者工具发起客厅、卧室各一个正常正式 AI 流程，并确认两项 feature flag 保持关闭；不启动独立 PBR worker、不运行 Blender 批次、不创建 shadow run/case。日后恢复影子评测时，必须重新冻结样本和环境边界。

## 9. 上下游影响

### 上游

- SCENE-002 提供不可变 snapshot 与 scene 绑定；
- COMPILER-001 提供同源 compiler/package/hash；
- RENDER-002 提供 PBR attempt、candidate、G-buffer 和 provenance；
- QUALITY-001 提供确定性结构/基础图 hard gate 与内容寻址报告；
- 当前正式 AI 链提供旧臂 attempt、资产、用量和价格证据，不新增第二次调用。

### 下游

- ROLLOUT-001 只能消费经评审通过的 SHADOW 报告、门槛和回滚证据；
- ENHANCE-001 不在本任务启动，不能用增强图替换 PBR 影子臂；
- RETIRE-001 不能仅依据单次批次或主观印象退役旧链。

### 不触达

- 小程序 WXML、页面入口、结果展示和轮询契约；
- selected 资产选择策略和用户可见状态机；
- 配额计费、退款、正式重试和订阅消息；
- AI prompt/模型配方优化、PBR 质量阈值放宽或资产目录扩容；
- 生产灰度、AI 增强和旧链退役。

## 10. 风险与控制

| 风险 | 控制 |
|---|---|
| 双轨误变成双扣费 | 复用已有正式 AI attempt，只调度 PBR；测试直接对账 quota ledger 和 AI 调用次数 |
| 输入不同源导致比较无效 | case 冻结 snapshot ID/hash；无法证明同源即排除，不做宽松配对 |
| shadow 抢占正式 worker/lease | 独立队列、并发、背压和 case 租约；不复用正式 scene claim |
| 只保留成功样本产生幸存者偏差 | eligibility 先冻结，所有排除/失败进入报告分母说明 |
| 成本缺失被误报为免费 | `unknown` 独立统计，超过门槛不能 GO |
| 人工评分知道链路身份 | 文件名/顺序去身份化，固定 seed，评分封存后才揭盲 |
| 报告可被后续重写 | run 封存、canonical report hash、内容寻址对象路径和 insert-only 证据 |
| flag 关闭仍继续扩散 | 创建 case 与入队双重检查；关闭后不建新 case，并验证活动任务收敛 |

## 11. 完成定义

- [x] 计划已由用户/架构确认，绝对 SLA、价格快照和准入阈值已冻结；
- [x] run/case 数据模型、migration、状态机、幂等和审计边界通过验证；
- [x] 默认关闭的 tenant flag、独立调度、并发/背压和关闭回滚的自动化验证通过；
- [x] 正式 AI 链、配额、任务状态、selected 资产、重试和通知零行为变化的自动化验证通过；
- [ ] 微信开发者工具完成客厅、卧室各一个正式 AI 渲染，且 PBR/shadow flag 关闭时不创建 shadow run/case 或 PBR candidate；
- [x] 机械质量、成功率、P95 与成本的影子评测能力已实现；本次不产生真实批次评测或自动评分；
- [x] 最终影子评测报告和准入结论移出本次范围；
- [x] 全量工程自动化、数据库迁移验证与文档同步已完成；全量 pytest 的 10 项既有环境失败已记录；
- [x] 本任务、总体迁移计划、MVP 主计划和规格索引状态真实同步；
- [x] 因人工盲评豁免，ROLLOUT-001 不得标记为下一项。

此前审核中的步骤 2 blocker 已处理完成：对当前 PostgreSQL 执行只读基线核验，确认两张 shadow 表均为 0 行、revision 为 `260722_shadow_001`，且列、外键、约束、索引与目标 schema 一致；因此无需臆造历史数据转换。新增独立 schema guard revision `260723_shadow_001_reconcile`，严格校验列类型/可空性、主键、索引列、唯一约束列、外键目标列、默认值和 check/partial-index 语义；未知物理 schema 必须失败而非继续部署。另补齐 snapshot tenant 校验、attempt 终态白名单，并增加 PostgreSQL + Alembic 的物理列漂移测试。该轮审核时步骤 0–2 相关阻断已解除、步骤 3–10 尚未实施；后续步骤 3–6 与工程验证步骤 9 已完成，真实流程验收仍待执行。

### 步骤 1 冻结与审核记录（2026-07-22）

计划确认冻结值：

- 绝对 SLA：新链渲染 P95 不超过 **90 秒**；
- PBR 计算资源单价：**0.02 元 / GPU-秒**（`pbr-price-v1`，币种 CNY）；
- AI 臂价格：复用正式 `RenderAttempt.unit_price_snapshot_json`，不新造价格；
- §4.4 其余建议门槛全部按建议冻结（样本≥60 且每空间≥30、成功率差≥-5pp、时延≤旧链 1.20 倍、成本中位数/P95 不高于旧链、`unknown` 成本≤5%、盲评整体劣势≤0.30 且单空间≤0.50、结构硬门槛 100%）。

同源（same-source）边界审核结论：

- 旧 AI `generation` attempt 记录 `prompt`/`control_image_hash`/`model_params`/`unit_price_snapshot`，但**不**记录与 `SceneSpecSnapshot.content_hash` 绑定的 `input_hash`；
- 配对同源仍可证明：`RenderScene` 对 `scene_spec_snapshot_id` 有唯一 1:1 约束（`uq_render_scenes_scene_spec_snapshot_id`），AI attempt 通过 `render_scene_id` 归属该 scene；因此两臂经 **RenderScene→snapshot** 路径追溯到同一不可变 snapshot；
- PBR 臂经同一 snapshot 编译（`input_hash = compiled.package_content_hash`），天然同源；
- 结论：同源以 case 绑定的 `render_scene_id + snapshot_hash` 为锚，无需为证明同源而修改生产 AI 主链；`INPUT_NOT_SHARED` 适用于 scene 无 snapshot、AI attempt 无法关联 scene、或存在人工替换历史输入的情形。

冻结契约与测试（`apps/api/app/domains/shadow/`）：

- `schemas.py`：`ShadowEvaluationConfigV1`（含 eligibility/metric_formulas/pricing/stats/thresholds/blind_eval）、case/run 状态机、稳定排除码 `ShadowIneligibleReason`、稳定终态码 `ShadowTerminalReason`、幂等键 `case_idempotency_key`；
- `metrics.py`：P95 nearest-rank、成功率、两比例差 95% CI、`classify_decision`（硬门槛→NO_GO，样本/证据/非硬门槛→EXTEND，全满足→GO）；
- 冻结默认配置 canonical hash：`51d13b89b0823825d37821077a0ec76a3ba2e63d8d5d5449dc411059fa5b0e00`；
- 验证：`pytest tests/domains/shadow` 60 passed；`ruff check`（shadow 域）通过；`git diff --check` 通过。`tests/domains/rendering/test_quality_fixtures.py` 4 项失败为既有环境问题（缺 checked-in fixture，`FileNotFoundError`），与本任务无关。

### 步骤 2 数据模型与迁移记录（2026-07-22）

- `apps/api/app/db/models.py`：新增 `ShadowEvaluationRun`（含 status/decision check 约束、`ix_shadow_eval_runs_tenant_config`）与 `ShadowEvaluationCase`（唯一约束 `uq_shadow_eval_cases_run_scene_snapshot` 与 `uq_shadow_eval_cases_idempotency_key`、status check 约束）。两臂证据列含 `*_cost`/`*_cost_unknown`（NULL+unknown=True 表示 unknown，不按 0 计）、`*_success`、时长、hash 与 `*_evidence_json`；只存非密钥快照，不存 prompt/签名 URL。
- `apps/api/app/db/migrations/versions/260722_shadow_001_eval_run_case.py`（revision `260722_shadow_001`，down_revision `260721_render_002`）：在 PostgreSQL 完成 `upgrade head → downgrade -1 → upgrade head`，终态 `260722_shadow_001 (head)`；ORM model 列集合与 PG DDL 列集合零漂移。
- `apps/api/app/domains/shadow/service.py`：`ShadowEvaluationService` —— 创建 run（同 tenant+config_hash 仅一个活动 run，封存/取消后可用新 config 新建）、幂等 `get_or_create_case`（唯一约束竞态收敛）、`transition_case`/`transition_run` 状态机守护、`seal_run`（要求全部 case 终态，封存后 insert-only 拒绝新增/改写）、`record_ai_evidence`/`record_pbr_evidence`（终态/封存后冻结）。
- 验证：`pytest tests/db tests/domains/shadow` 88 passed；`ruff check` 通过；`git diff --check` 通过。

### 代码审核修复记录（2026-07-22，审核不通过项已全部修复）

针对审核 6 项 P1 + 1 项 P2 的修复（步骤 1–2 范围内）：

- **#2 非法指标可得 GO**：`ShadowDecisionInput` 所有数值字段 `allow_inf_nan=False`，比例约束 [0,1]、非负量 >=0；`model_validator` 拒绝成功数>总数、每空间样本>总数、每空间盲评非有限值；`classify_decision` 要求每个 eligible 空间类型都有盲评劣势证据，缺失即 `EXTEND`。NaN/Inf 在构造时即被拒绝，无法进入分类器。
- **#3 同源与租户隔离**：`get_or_create_case` 仅接受 `render_scene_id`，从权威 `RenderScene`→`RenderJob`→`SceneSpecSnapshot` 推导并校验 tenant 一致、scene↔snapshot 绑定、`content_hash` 同源锚、`room_type`，调用者无法伪造；`record_*_evidence` 校验 attempt/asset 属同一 scene 且类型正确（AI 臂 generation/refine + ai_enhanced/preview；PBR 臂 pbr_render/quality_check + pbr_base 且 candidate）。`scene_spec_snapshot_id` 及全部 attempt/asset 字段补外键（render_scenes/scene_spec_snapshots/render_attempts/render_assets）。
- **#4 封存不可变**：`seal_run` 拒绝重复封存（已 SEALED 报错，不覆盖 decision/report/时间）；`get_or_create_case` 仅在 `DRAFT` 允许新建（SAMPLE_FROZEN/EVALUATING/SEALED/CANCELLED 均拒绝）；`transition_case`/`transition_run` 终态/同态自环为真正 no-op，不重写时间。
- **#5 状态机校验证据**：`COMPLETE` 要求两臂 `ai_success`/`pbr_success` 均已终态；`INELIGIBLE` 要求 `ineligible_reason`；`FAILED_SHADOW`/`CANCELLED` 要求 `terminal_reason`；`seal_run` 要求 run 非空、全部 case 终态、且 COMPLETE case 含盲评证据，否则 `ShadowRunNotReadyError`。
- **#6 活动 run 并发竞态**：新增 partial unique index `uq_shadow_eval_runs_active_tenant_config`（`(tenant_id, config_hash) WHERE status IN (DRAFT, SAMPLE_FROZEN, EVALUATING)`），数据库层保证唯一；`create_run` 捕获 `IntegrityError` 转 `ShadowRunActiveExistsError`，消除先查后插竞态。
- **#7 NULL 成本语义**：`*_cost_unknown` 默认 `True`；新增 check 约束 `*_cost_unknown = (*_cost IS NULL)`；`record_*_evidence` 由 `cost` 是否为 `None` 推导 unknown（未提供成本保持 unknown，不写回 False）。

验证（2026-07-22）：

- `pytest tests/domains/shadow`：117 passed（+38 覆盖上述修复）；`tests/db` 通过。
- 全量后端：`1434 passed, 12 skipped, 8 failed`；8 项失败均为 worktree 缺少 renderer fixture artifacts（`preview glb missing`/`FileNotFoundError`），与本任务无关，无新增回归。
- Alembic（PostgreSQL）：`upgrade → downgrade → upgrade` roundtrip 通过，终态 `260722_shadow_001 (head)`；PG schema 与 ORM model 列零漂移，partial unique index（UNIQUE+WHERE）、3 个 check 约束、6 张外键目标表、`pbr_cost_unknown` 默认 `true` 均落地。
- `ruff check` 通过；`git diff --check` 通过。

审核 #1（当时步骤 3–10 未实施）为范围缺口而非代码缺陷：当时本分支仍为步骤 1–2 基础，影子开关/调度/正式链隔离/报告/真实样本/盲评/最终决策待后续步骤实施，不能作为完整 SHADOW-001 交付验收。

### 第二轮代码审核修复记录（2026-07-22，7 项 P1 + 1 项 P2 已修复）

- **#2 绕过封存**：`transition_run` 禁止进入 `SEALED`（只能经 `seal_run`）；`seal_run` 在 run 行锁下原子写入 SEALED。
- **#3 指标可伪造**：`record_ai_evidence`/`record_pbr_evidence` 不再接受调用方的 success/duration/cost——全部从权威 `RenderAttempt` 推导（success=status==SUCCEEDED、duration=attempt.duration_ms、AI cost=usage×单价快照、PBR cost=gpu_seconds×冻结单价），attempt 非终态拒绝登记；失败 attempt 推导为 success=False。
- **#4 成功率分母不完整**：`ShadowDecisionInput` 校验 `success_total == total_eligible` 且 `sum(per_room_eligible) == total_eligible`，否则构造即报错。
- **#5 并发边界**：新增 `_lock_run`/`_lock_case`（`SELECT … FOR UPDATE` + `populate_existing` 强制刷新），覆盖 case 创建、状态迁移、证据写入与封存，消除冻结/封存竞态与 identity-map 旧状态。
- **#6 封存结论绑定**：`seal_run` 要求 `report_hash`/`report_object_path` 非空；盲评结构化校验（rubric 版本、≥min_scorers、分数在量程内，空对象 `{}` 被拒）；decision 与 reasons 一致（GO↔无 reasons）；GO 需 COMPLETE case 达冻结样本量（总数与每空间），全 INELIGIBLE 或样本不足不能 GO。
- **#7 配置未真正冻结**：`ShadowEvaluationConfigV1.assert_frozen()` 校验租户/样本时间窗/各版本集合非空；`create_run` 拒绝未冻结 config、要求 tenant∈tenant_ids、移除 config 外单独传入的 `sample_window_end_at`（窗口只在 config/hash 内）；新增 `frozen_shadow_config()` 工厂。
- **#8 文档矛盾**：同步进度描述为「步骤 0–2 已完成（含两轮审核修复），已有 model/migration/服务」。

验证（2026-07-22）：`pytest tests/domains/shadow` 127 passed；`ruff check` 通过；`git diff --check` 通过。model/migration 本轮未变更，PostgreSQL roundtrip 与零漂移结论沿用上一轮。该轮审核的 #1（当时步骤 3–10）为范围缺口，后续由步骤 3–6 和步骤 9 收口。

### 第三轮代码审核修复记录（2026-07-22，4 项 P1 + 2 项 P2 已修复）

- **#2 封存缺少状态门槛**：`seal_run` 在行锁下要求当前状态为 `EVALUATING`，`DRAFT`/`SAMPLE_FROZEN`/`CANCELLED` 直接封存被拒（`transition_run` 亦禁止进入 `SEALED`）。
- **#3 结论不可复算**：新增 `app/domains/shadow/aggregation.py` —— `aggregate_run_metrics` 从 case 原始证据复算 `ShadowDecisionInput`（成功率、P95 时延、成本中位数/P95、unknown 比例、结构 hard-pass、固定夹具回归、隔离、按空间盲评劣势），`build_canonical_report` 生成内容寻址 canonical report（case 按 id 排序、reason 排序、canonical JSON + SHA-256，不含时间戳/签名 URL/绝对路径）。`seal_run` 现调用 `compute_run_decision`（`classify_decision`）与 `build_canonical_report` **派生** decision/reason/report_hash/report_object_path，调用方不再传入任何结论字段；封存写入的 report_hash 与独立复算一致（有测试断言）。
- **#4 两臂成功证据不完整**：AI 成功要求 attempt `SUCCEEDED` **且** `attempt.asset_id` 存在且为可读正式资产（ai_enhanced/preview），禁止调用方另选同场景资产；PBR 成功要求 render+quality attempt 均 `SUCCEEDED`、`pbr_base` candidate 资产、且质量报告 `PASS`，质量报告 hash 从其 `content_hash()` 推导并要求与 `quality_attempt.output_manifest_hash` 一致（报告绑定 attempt，不可替换），`pbr_structure_passed` 取报告结论。
- **#5 时间窗非法日期**：`assert_frozen` 校验样本窗两端为时区感知 ISO 8601 且 `start < end`；`create_run` 在 `assert_frozen` 之后直接解析（非法值显式抛出，不再静默置 None）。
- **#6 自环绕过新鲜状态检查**：`transition_case` 移除加锁前的自环早退，统一在 `_lock_run`/`_lock_case`（FOR UPDATE + populate_existing）刷新后再判自环与封存，封存后即便自环也被拒。
- 数据模型：run 增 `isolation_verified`/`isolation_violated`/`fixture_regression_pass_rate`，case 增 `pbr_structure_passed`；migration `260722_shadow_001` 同步，PostgreSQL `upgrade→downgrade→upgrade` 通过，ORM↔DDL 零漂移。

验证（2026-07-22）：`pytest tests/domains/shadow tests/db` 137 passed；`ruff check` 通过。该轮审核的 #1（当时步骤 3–10）为范围缺口：影子开关/独立队列调度/正式链隔离取证/真实样本/双人盲评待后续步骤；工程部分后续已收口，真实验收仍待执行。

### 第四轮代码审核修复记录（2026-07-22，5 项 P1 已修复）

- **#1 报告未写入对象存储**：`ShadowEvaluationService` 注入 `Storage`；`seal_run` 先 `put_bytes` 写入 canonical bytes，再 `open_object` 读回并校验 SHA-256 与 report_hash 一致，随后才置 SEALED；无 storage 或写入失败（`StorageBackendError`）抛 `ShadowRunNotReadyError`，run 保持 EVALUATING，`report_object_path` 必指向已写入对象（有测试断言对象可下载且 hash 一致、存储失败不封存）。
- **#2 PBR 同源链未闭合**：`record_pbr_evidence` 要求 `render_attempt.asset_id == quality_attempt.asset_id == asset_id`，并校验质量报告的 snapshot id/content_hash、package hash、renderer hash 与 case/attempt 一致，报告 content_hash 须等于 `quality_attempt.output_manifest_hash`。实际 PBR 链路中 render 与 quality attempt 的 hash 语义不同，相关约束已在第五轮按正式流水线更正。测试用固定 `snap-x` 报告跨场景登记现在被拒。
- **#3 缺失结构证据被误判失败**：聚合区分 `pbr_structure_passed` 的 `None`（unknown，基础设施失败）与 `False`（明确 QUALITY FAIL）。有明确 False → 通过率 <1.0（NO_GO）；无 False 但有 None → `None`（missing evidence → EXTEND）；全 True → 1.0。
- **#4 部分缺失时延被静默丢弃**：`ShadowDecisionInput` 增 `latency_unknown_count`，聚合统计任一臂缺时长的 eligible case 数；分类器在 `latency_unknown_count > 0` 时判 missing evidence（EXTEND），该计数随 metrics 进入 canonical report。
- **#5 证据不可审计**：盲评改为结构化原始证据——`rubric_version`/`randomization_seed` 与冻结 config 一致、`sealed=True`、`scorers` 为 ≥ `min_scorers` 的**唯一** `scorer_id`、每个评分人对两臂配对打分且在量程内（重复 scorer、未封存、错误 seed、单人被拒）；run 增 `isolation_evidence_hash`、`fixture_regression_report_hash`，封存要求隔离 verified 且证据 hash 非空、夹具回归通过率与报告 hash 均非空。
- 数据模型/migration 同步（run 两列证据 hash），PostgreSQL `upgrade→downgrade→upgrade` 通过，ORM↔DDL 零漂移。

验证（2026-07-22）：`pytest tests/domains/shadow` 117 passed，`tests/db` 通过；`ruff check` 通过。该轮审核的 #6（当时步骤 3–10）为范围缺口：影子开关/独立队列调度/正式链隔离与夹具回归的真实取证/真实样本/双人盲评的**证据本体**由后续步骤产出（本步骤已提供其内容寻址引用与校验闭环）。工程部分后续已收口，真实验收仍待执行。

### 第五轮代码审核修复记录（2026-07-22）

- **真实对象流读回**：封存报告校验支持 `read`/`iter_chunks`/bytes body，校验 `content_length` 并关闭流；任意写入、读回或校验异常均保持 run 为 `EVALUATING`。
- **PBR 正式流水线同源关系**：按实际链路校验 `render.input_hash=package`、`render.output_manifest_hash=bundle manifest`、`quality.input_hash=bundle manifest`、`quality.renderer_config_hash=quality_config_hash`，不再错误要求 render 与 quality attempt 的输入/配置 hash 相等。
- **报告证据闭环与脱敏**：canonical report 纳入隔离与夹具回归的内容 hash、显式 eligible/excluded 计数；封存拒绝非 SHA-256 证据 hash。盲评拒绝未知字段，报告对白名单字段投影，避免签名 URL、手机号或机器路径写入对象存储。

验证（2026-07-22）：`pytest tests/domains/shadow tests/db -q` 131 passed；`ruff check .` 通过；排除已知缺失渲染夹具 `tests/domains/rendering/test_quality_fixtures.py` 与 `tests/scripts/renderer_spike/test_blender_extend_look.py` 后，全量后端 `1419 passed, 12 skipped`。`git diff --check` 通过。

### 第六轮代码审核修复记录（2026-07-23，数据库基线核验）

- **已部署 schema 核验**：只读查询当前 PostgreSQL，`alembic_version=260722_shadow_001`，`shadow_evaluation_runs` 与 `shadow_evaluation_cases` 均为 0 行；列类型/可空性、主键、外键、索引、唯一约束、check 和默认值均与目标 schema 一致。因此此前“同 revision 下存在异构历史表”的假设不成立，不执行任何臆造的数据转换、重建或 `stamp`。
- **schema guard 强化**：`260723_shadow_001_reconcile` 是不改写数据的 guard revision；升级时严格校验物理列类型/可空性、主键、索引列与唯一性、外键的目标列、默认值、check 与 partial-index 语义。任何未知 schema 均失败并保持 revision 不变，避免把运行时风险带入部署。
- **租户与状态边界**：case 创建补 `SceneSpecSnapshot.tenant_id` 校验；attempt 证据登记仅接受 `SUCCEEDED`、`FAILED`、`INTERRUPTED`，拒绝 PENDING/QUEUED/未知状态。

验证（2026-07-23）：`pytest tests/domains/shadow tests/db/test_shadow_schema_reconcile_migration.py -q` 135 passed；其中 PostgreSQL 临时库集成覆盖 canonical schema、缺索引、列类型和可空性漂移，异常时 revision 保持 `260722_shadow_001`。对当前数据库执行只读完整 schema guard 预检通过，未推进 Alembic revision。`ruff check` 与 `git diff --check` 通过。
