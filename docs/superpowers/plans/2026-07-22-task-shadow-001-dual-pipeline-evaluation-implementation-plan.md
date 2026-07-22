# SHADOW-001 新旧链双轨影子评测实施计划

- 日期：2026-07-22
- 任务编号：SHADOW-001
- 任务名称：新旧链双轨影子评测
- 状态：未开始（计划待确认）
- 计划确认状态：待确认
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
4. 记录输入 hash、两臂 attempt/asset、结构质量、成功率、P95、成本和人工盲评证据；
5. 对冻结样本集生成内容寻址、可复算的评测报告，形成 `GO | EXTEND | NO_GO` 结论；
6. 只有 SHADOW-001 经评审为 `GO`，才允许创建并开始 ROLLOUT-001。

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
- 美观度、构图和风格一致性由随机隐藏链路身份的人工盲评给分；VLM 如使用只能作为补充字段，不得单独决定 GO；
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
- [ ] 步骤 1：审核旧 AI 与 PBR 现有输入/attempt/asset/lease 边界，冻结 `ShadowEvaluationConfigV1`、eligibility、稳定错误码、指标公式、绝对 SLA、价格快照和 GO/EXTEND/NO_GO 门槛；先补契约与失败测试。
- [ ] 步骤 2：新增 `ShadowEvaluationRun`/`ShadowEvaluationCase` model、Alembic migration、唯一约束、状态机和 insert-only 审计服务；完成 migration upgrade/downgrade/upgrade。
- [ ] 步骤 3：新增默认关闭的 tenant shadow flag、独立队列/并发/背压与幂等 orchestrator；只新增 PBR 影子臂，复用正式 AI 证据。
- [ ] 步骤 4：实现乱序终态归集、成本/时延/成功率/结构证据采集和 canonical report；缺失值与排除原因不得静默。
- [ ] 步骤 5：同步管理端开关、OpenAPI 和生成 client；证明关闭开关、越权和配置缓存刷新行为正确。
- [ ] 步骤 6：完成重复消息、worker 崩溃、队列失败、PBR/QUALITY/存储/DB 失败、旧 AI 失败、关 flag 和超载背压的故障注入；断言正式任务、配额、selected 资产和通知不变。
- [ ] 步骤 7：冻结不少于 60 个成对 case 的代表性样本；使用真实 Blender 运行影子批次，生成隐藏身份和稳定随机化的盲评包。
- [ ] 步骤 8：至少双人完成盲评，导入评分并揭盲；复算成功率、结构、P95、成本、美观和置信区间，输出内容寻址最终报告。
- [ ] 步骤 9：执行全量 pytest/ruff、Alembic、OpenAPI/client、admin/wechat 检查、真实队列/开关回滚演练和 `git diff --check`。
- [ ] 步骤 10：根据冻结门槛形成 `GO | EXTEND | NO_GO`；同步所有计划和规格索引。仅 `GO` 解锁 ROLLOUT-001。

步骤 1 的计划/门槛确认是步骤 2 的前置条件；不得先写实现再补指标定义。步骤 7–8 的人工证据未完成时，任务不得标记完成。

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

数据库变更必须在一次性 PostgreSQL 库完成 `upgrade head → downgrade 前一 revision → upgrade head`。真实验收还必须启动独立 PBR worker，以冻结样本完成 Blender 批次、残留进程检查、开关回滚演练和双人盲评；缺少这些证据时步骤 7–10 保持未完成。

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

- [ ] 计划已由用户/架构确认，绝对 SLA、价格快照和准入阈值已冻结；
- [ ] run/case 数据模型、migration、状态机、幂等和审计边界通过验证；
- [ ] 默认关闭的 tenant flag、独立调度、并发/背压和关闭回滚通过验证；
- [ ] 正式 AI 链、配额、任务状态、selected 资产、重试和通知零行为变化；
- [ ] 至少 60 个完整同源配对 case 完成真实 Blender 影子评测；
- [ ] 机械质量、成功率、P95、成本与双人盲评均可从原始证据复算；
- [ ] 最终报告内容寻址且结论为 `GO | EXTEND | NO_GO`；
- [ ] 全量自动化、数据库 roundtrip、真实队列/开关演练和人工盲评完成；
- [ ] 本任务、总体迁移计划、MVP 主计划和规格索引状态真实同步；
- [ ] 只有最终 `GO` 时才把 ROLLOUT-001 标记为下一项。

当前仅完成步骤 0。计划尚未确认，未开始任何 SHADOW-001 功能代码、数据库迁移、API 契约或运行时配置变更。
