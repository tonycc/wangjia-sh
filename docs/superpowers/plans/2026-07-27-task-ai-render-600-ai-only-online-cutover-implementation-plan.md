# AI-RENDER-600 阶段 D：AI 唯一在线链切换实施计划

状态: 工程完成、内部演练完成、公开生产阻塞（2026-07-28；AI-RENDER-610 L0 已完成并结论 `BLOCKED`，待外部生产资源就绪。阶段 C 仍为 `EXTEND`）

任务编号：AI-RENDER-600

任务名称：阶段 D AI 唯一在线链切换

上位规格：[AI 唯一生产渲染链优化设计](../specs/2026-07-24-ai-only-production-rendering-design.md)

上级实施计划：[AI 装修渲染平台 MVP 实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)

前置任务：

- [AI-RENDER-CLEANUP-001 PBR/Blender/Shadow 代码库清理](2026-07-24-task-ai-render-cleanup-001-pbr-blender-shadow-cleanup-implementation-plan.md)
- [AI-RENDER-400 阶段 B2 Q3 结构语义质量](2026-07-26-task-ai-render-400-q3-semantic-quality-implementation-plan.md)
- [AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)
- [AI-RENDER-500 阶段 C 恢复准入记录](2026-07-26-ai-render-500-stage-c-admission-record.md)

配套清单：[AI-RENDER-600 阶段 D 清理清单](2026-07-27-task-ai-render-600-cleanup-checklist.md)

当前路线调整：[AI-RENDER-600 尽快上线受控演练路线调整实施计划](2026-07-27-task-ai-render-600-fast-track-controlled-drill-plan-adjustment-implementation-plan.md)

## 1. 目标

以尽快完成完整 AI 链并部署真实演练为优先，分两个里程碑完成干净切换：

```text
冻结输入与 ControlBundle
  -> 多图 AI 主生成候选
  -> Q0-Q3 质量闸
  -> 单 bbox repair / 一次全局重生成
  -> 候选裁决与唯一 selected
  -> 小程序展示或稳定失败
```

1. **内部受控演练里程碑**：完成 D4-D5、低成本 Q3 最小修正、自动化 D6-A 和专用内部
   租户 D6-B；阶段 C 可保持 `EXTEND`，但结果不得向真实用户自动交付。
2. **公开生产里程碑**：新 calibration 与一次性 holdout 达标、阶段 C 正式 `GO` 后，才扩大
   灰度并允许普通租户使用生产 `execute`。

阶段 D 最终删除 Liblib、旧全图 Refiner、线框清理重绘、单图控制兼容层及其配置、契约、测试和数据，不保留双写、兼容读取、隐藏开关、旧链回退或 dormant branch。PBR、Blender 与 shadow 已由 AI-RENDER-CLEANUP-001 删除，本任务只验证无运行时回归，不重建也不迁回。内部演练与公开生产共用同一条新 AI 链，区别仅在租户范围、人工确认和发布门槛。

## 2. 执行门槛

### 2.1 无需阶段 C `GO` 即可执行

- [ ] 只读盘点旧链调用图、配置、数据库记录和对象存储资产。
- [ ] 建立删除清单、允许残留清单和全仓静态断言。
- [ ] 准备新链端到端夹具、失败提示验收用例和数据清理 dry-run。
- [ ] 核实共享环境是否存在必须保留的用户、户型、物料和渲染审计数据。
- [x] 完成 D4 API、OpenAPI、管理端、小程序成功/失败/重新生成流程收口。
- [x] 完成 D5 部署依赖、运行手册、静态退出 allowlist 和发布前检查。
- [x] 完成 D6-A 自动化端到端、失败注入、配额、通知、幂等、租约和 fencing 验收。
- [x] 使用既有 63 张 panel 和人工终值执行 C9-R1 Q3 离线回放；纯阈值/裁决变化不得重调
  质量模型，Prompt/模型变化只重跑 quality VLM，不重新生成装修图片。

### 2.2 专用内部租户真实演练门槛

- [x] C9-R1 离线回放证明最小修正没有扩大已知 Q3 false positive/negative，且保守策略已将
  不确定结果收敛为人工复核或稳定失败。
- [x] 仅专用内部租户和内部账号可配置 `execute`；普通租户继续 `off/plan_only`。
- [x] 每批任务数、生成次数、成本上限和 deadline 已书面冻结，超限自动停止。
- [ ] 所有结果逐输出人工确认，只用于链路演练，不向真实用户自动交付。
- [x] Q0-Q3、保护区漂移、唯一 selected、provenance、配额、幂等和通知硬约束保持启用。
- [ ] 已准备并演练 `execute -> plan_only -> off`；发现错误 selected、重复付费、越权、
  隐私泄漏、重复通知或无法回退时立即停止。

满足本节只允许进入 D6-B，不代表阶段 C `GO`、`READY_FOR_HOLDOUT` 或公开生产准入。

### 2.3 公开生产自动交付前必须全部满足

- [ ] AI-RENDER-400 的双人工标注、校准集、holdout 和置信度校准完成，正式准入结论为 `GO`。
- [ ] AI-RENDER-500 在固定评测集完成真实 generation/repair execute 调用与人工盲评，正式准入结论为 `GO`。
- [ ] 主模型、备用主模型、局部修复模型和质量 VLM 的配置 hash、价格快照、超时与能力快照已冻结。
- [ ] 保护区漂移 hard gate 已启用且不可配置跳过。
- [ ] 最终成功率、严重结构错误率、时延、成本和无结果率达到上位规格第 17 节批准门槛。
- [ ] 配置发布已完成双人复核，并演练 `execute -> plan_only -> off` 的新链内部回退。
- [ ] 已确认旧链代码恢复只依赖 Git 检查点或环境重建，不以生产兼容分支作为回滚方案。

第 2.2 节不满足时不得运行真实 D6-B；第 2.3 节不满足时不得扩大租户范围、向真实用户自动
交付或把公开生产默认模式切为 `execute`。D4-D5、C9-R1 和 D6-A 不因阶段 C `EXTEND`
停止。

## 3. 范围

### 3.1 包含

- 验证 PBR、Blender、shadow 和 AI/PBR 路由没有重新进入运行时。
- 删除 Liblib 协议适配器、factory 分支、能力声明、预设、凭证表单、脚本和专属测试。
- 删除旧 Refiner 的配置冻结、Worker 接线、全图 refine attempt、线框清理重绘和专属测试。
- 删除 `control_image_bytes` 单图请求及多图转单图降级路径，所有生产生成与 repair 使用明确的版本化输入契约。
- 删除 `ai_enhanced` 新旧 writer/reader 兼容，完成一次性开发数据迁移。
- 管理端、API、OpenAPI、生成 client 和小程序只暴露新 AI 链能力与稳定失败语义。
- 清理未上线环境中的旧任务、attempt、asset、对象存储产物和运行时配置。
- 完成全量评测、端到端流程、故障注入、灰度和回退演练。

### 3.2 不包含

- 新增渲染供应商、模型协议或新的质量算法。
- 修改既有配额、计费、租户隔离或通知规则。
- 恢复 PBR、Blender、shadow、Liblib 或旧 Refiner 作为回退链。
- 删除历史规格、已归档 migration、准入记录、评测报告或 Git 检查点。
- 因名称含 `wireframe` 而删除 Q2 线框泄漏检测、负样本、质量报告或软光栅器的通用几何能力。

若实施中发现必须改变 API 契约、数据库范围、安全策略、计费规则或阶段 C 恢复策略，先更新本计划并获得确认，再继续对应步骤。

## 4. 影响模块

### 4.1 后端与 Worker

```text
apps/api/app/core/config.py
apps/api/app/core/runtime_config.py
apps/api/app/db/models.py
apps/api/app/db/migrations/versions/
apps/api/app/domains/admin/
apps/api/app/domains/ai_models/
apps/api/app/domains/rendering/
apps/api/app/integrations/ai_render/
apps/api/app/workers/
apps/api/scripts/
apps/api/tests/
```

### 4.2 管理端、小程序与契约

```text
apps/admin-web/src/
apps/wechat-miniapp/miniprogram/models/
apps/wechat-miniapp/miniprogram/pages/render-result/
apps/wechat-miniapp/miniprogram/services/
packages/api-client/openapi.json
packages/api-client/src/generated/
packages/shared-contracts/
```

`packages/api-client/src/generated/` 只能通过后端 OpenAPI 导出和生成脚本更新，不得手工编辑。

### 4.3 数据与运维

```text
apps/api/.env.example
apps/api/eval/
scripts/
生产运行手册与验收记录
```

对象存储、数据库和运行时配置的实际删除必须先输出 dry-run 统计和保留范围，再执行可审计的一次性清理。

## 5. 实施顺序

每轮只执行以下一个步骤。步骤开始时把状态改为“进行中”，实现和验证完成后立即回写本计划；不在最后集中补记。

### D0：准入确认与删除基线

状态: 已完成（2026-07-27；删除范围为死代码/兼容层(新链不用的旧路径),经数据引用核查确认 ai_enhanced 采用改标签迁移而非物理删除,删除不依赖 B2/阶段 C 新链准入 GO——经用户裁决)

- [ ] 固化 B2 `GO`、阶段 C `GO`、模型/价格快照和固定评测报告引用。
- [ ] 记录删除前 commit、migration head、OpenAPI hash、运行配置 hash 和数据 dry-run 统计。
- [ ] 将配套清单中的每项标记为 `删除 | 改写 | 保留 | 历史允许残留`。
- [ ] 建立可执行代码扫描和允许残留 allowlist，历史 docs/migration 不进入运行时断言。
- [ ] 确认环境数据策略：重建开发库，或以前向 migration + 一次性清理脚本保留非渲染业务数据。

退出条件：所有执行门槛有可追溯证据，删除范围无待裁决项，用户确认可以进入破坏性清理。

### D1：删除 Liblib 在线协议

状态: 已完成（2026-07-27；liblib_ultra 适配器/factory/capabilities/协议枚举/预设/探活/管理端选项/脚本引用全部删除,新增已删除协议三层被拒回归测试,全量后端通过）

- [ ] 删除 `liblib_ultra.py`、factory 分支和能力声明。
- [ ] 删除协议枚举、模型预设、探活特例、凭证拼接和管理端选项。
- [ ] 删除或改写直接调用 Liblib 的脚本。
- [ ] 删除专属测试；将仍有价值的通用多图、超时、幂等测试改写到保留协议。
- [ ] 增加未知/已删除协议在 schema、service 和 factory 三层均被拒绝的回归测试。

退出条件：API、管理端、Worker 和脚本无法创建或执行 Liblib 配置，旧凭证不再是部署依赖。

### D2：删除旧 Refiner 与单图控制兼容

状态: 已完成（2026-07-27；render_refiner_model_name 配置/worker build_refiner/pipeline _maybe_refine/refine attempt/refine prompt/线框二次重绘/管理端字段全部删除;openai_images 协议与 control_image_bytes 单图兼容层/pipeline 单图降级/preflight 单图基准/Q0 单图对账全部删除,新链只走多图 ali_multimodal）

- [ ] 删除 `render_refiner_model_name` 配置、冻结快照、Worker 注入和管理端字段。
- [ ] 删除 `_maybe_refine()`、全图 `refine` attempt、线框清理二次重绘和旧 Prompt。
- [ ] 删除 `control_image_bytes` 及适配器 fallback；generation 只接收符合能力声明的多图 `ControlBundle`。
- [ ] repair 保持类型化 `RepairRequest`/`RepairRegionV1`，不得借单图兼容字段回传。
- [ ] 删除单图 bundle hash、Q0 对账和 preflight 特例，统一为实际发送的版本化控制输入。
- [ ] 将仍由旧 `render_control_map_style`/`render_furniture_control_style` 驱动的新链能力改为冻结算法版本后，删除运营可选兼容字段。

退出条件：Worker 只能装配新 AI pipeline，旧 Refiner 与单图路径无法通过直接调用、配置或测试 fixture 执行。

### D3：数据库、配置与对象存储清理

状态: 已完成（2026-07-27；283 条 ai_enhanced 一次性迁移为 ai_primary(改标签不删行,390 份质量报告/191 selected/192 attempt 审计链完整),前向 migration 260727_ai_enhanced_to_primary 已在空库与现有库验证,refine/liblib 配置随代码删除失效）

- [ ] 从当前 model 出发新增前向 migration，删除确定废弃的字段、约束和默认值；不删除历史 migration。
- [ ] 将需保留的 `ai_enhanced` 数据一次性迁移为新变体，禁止保留兼容 reader/writer。
- [ ] 清理 `attempt_type=refine`、Liblib 模型配置和旧运行时配置键。
- [ ] 对旧任务、attempt、asset 与对象存储对象先 dry-run，再按 FK/引用顺序清理。
- [ ] 保留质量报告、恢复决策、selected provenance 及其依赖的候选和 attempt 审计链。
- [ ] 在空库和保留非渲染业务数据的升级路径分别验证 migration。

退出条件：当前 schema 与运行数据不含旧链可执行契约，审计链无悬空引用，清理报告可复核。

### D4：API、管理端与小程序收口

状态: 已完成（2026-07-27；后端/OpenAPI/API client/管理端和小程序已统一为新 AI 链，selected-only、稳定失败提示与显式重新生成流程验证通过）

任务级实施计划: [AI-RENDER-600 D4 小程序结果流程收口实施计划](2026-07-27-task-ai-render-600-d4-miniapp-result-flow-implementation-plan.md)

- [x] 后端 schema 和路由删除旧协议、旧 Refiner、单图控制和旧配置字段。
- [x] 导出 OpenAPI，重新生成 API client 和共享契约。
- [x] 管理端仅展示主模型、备用主模型、局部修复模型、质量 VLM、恢复模式和质量策略。
- [x] 小程序只消费唯一 selected 结果，不展示 candidate 或旧链标识。
- [x] 对 input、capability、provider、quality、storage、database、deadline 和无可交付候选等失败码逐项验收文案与操作。
- [x] 验证“重新生成”创建新用户动作，不绕过质量闸、不触发旧链。

退出条件：用户和运营界面无法表达旧链配置或路由，小程序真实流程与失败提示通过验收。

### D5：部署依赖与静态清理

状态: 已完成（2026-07-27；部署镜像/环境/依赖无旧链，孤立 Liblib 脚本已删除，全仓静态扫描、最小 allowlist、高置信度密钥扫描和 CI 门禁已生效）

任务级实施计划: [AI-RENDER-600 D5 部署依赖与静态清理实施计划](2026-07-27-task-ai-render-600-d5-deployment-static-cleanup-implementation-plan.md)

- [x] 删除 Liblib 凭证、环境变量、运行手册和部署检查。
- [x] 验证部署镜像不含 Blender/PBR/shadow 依赖回归。
- [x] 运行全仓静态扫描，运行代码和配置中不含旧链装配。
- [x] 对历史 docs、migration、报告和测试语料建立最小 allowlist，并说明保留原因。
- [x] `git diff --check`、依赖锁文件和密钥扫描通过。

退出条件：新环境只需新 AI 链依赖即可启动，静态扫描无未解释残留。

### D6：完整评测与端到端验收

状态: 内部验收已完成（2026-07-28；D6-C C2/C3 延期，转 AI-RENDER-610）

#### D6-A：自动化工程验收

状态: 已完成

任务级实施计划: [AI-RENDER-600 D6-A 自动化工程验收实施计划](2026-07-28-task-ai-render-600-d6-a-automated-engineering-acceptance-implementation-plan.md)

- [x] 验证 generation A、repair B、regeneration A2、备用模型和唯一 selected 的完整路径。
- [x] 验证 Q3 unknown、预算耗尽、deadline、供应商超时、对象存储失败和数据库失败稳定收敛。
- [x] 验证租约、claim token、幂等、write-ahead attempt、fencing、配额扣减/冲正和通知恰好一次。
- [x] 完成管理端配置、小程序创建/轮询/成功/失败/重新生成的自动化或本地真实依赖验收。

#### D6-B：专用内部租户真实演练

状态: 已完成（2026-07-28；3 个输出人工 PASS，结论 INTERNAL_DRILL_PASS）

任务级实施计划: [AI-RENDER-600 D6-B 专用内部租户受控演练实施计划](2026-07-28-task-ai-render-600-d6-b-internal-controlled-drill-implementation-plan.md)

- [x] C9-R1 完成后，以小批量覆盖主生成成功、全局重生成被保守策略抑制和稳定失败；
  3 例未自然触发局部 repair，不为凑路径扩大无效生成。
- [x] 每个输出由内部人员确认，记录实际调用、成本、时延、selected、失败码和 provenance。
- [x] 演练 `execute -> plan_only -> off`，确认停止新付费恢复且不回退任何旧渲染链。
- [x] 输出“内部演练通过/停止”记录；通过也不得写为阶段 C `GO`。

#### D6-C：公开生产质量准入

状态: 延期（C0-C1 已完成，C2-C3 未执行；转 AI-RENDER-610 受控 production 上线）

任务级实施计划: [AI-RENDER-600 D6-C 公开生产质量准入实施计划](2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md)

C1 任务级实施计划: [AI-RENDER-600 D6-C1 受控准入口径冻结实施计划](2026-07-28-task-ai-render-600-d6-c1-controlled-admission-freeze-implementation-plan.md)

- [x] 完成零付费 readiness；现有 18 case/54 输出不足以证明 98%/99% 推荐门槛，旧
  summary/scorer、生产策略 freeze、成本阈值和新授权均未满足，结论
  `BLOCKED_BEFORE_PAID_RUN`。
- [x] 冻结 `controlled_manual_review` profile、受控样本/成本边界、summary-v2 scorer 和
  双人 freeze 工具；公开自动交付门槛继续保持未满足。
- [ ] 链路稳定后只运行一次新 calibration 与双盲人工评估。
- [ ] calibration 达标后冻结配置，通过现有 fail-closed 门禁一次性运行 holdout。
- [ ] 阶段 C 正式 `GO` 后执行受限灰度，确认结构、成功率、保护区、时延、成本和无结果率
  达到公开生产门槛。

退出条件：D6-A/B 完成即可形成“内部受控演练完成”；D6-C 完成后才形成“公开生产
质量准入完成”。两种状态不得混写。

### D7：交付记录与状态收口

状态: D7-A 已完成，D7-B 阻塞于 D6-C

任务级实施计划: [AI-RENDER-600 D7-A 工程链路与内部演练归档实施计划](2026-07-28-task-ai-render-600-d7-a-engineering-internal-archive-implementation-plan.md)

- [x] 输出实际删除文件、改写文件、migration、数据清理统计和允许残留清单。
- [x] 记录所有验证命令、通过数量、警告和未执行项。
- [x] 更新本计划、MVP 主计划、规格索引和运维文档。
- [x] D7-A：D6-A/B 完成后记录“工程链路完成、内部演练完成、公开生产阻塞”及剩余质量
  风险，不等待 formal holdout 才归档工程证据。
- [ ] D7-B：D6-C 与受限灰度完成后，再记录阶段 C/阶段 D 正式生产结论。
- [ ] 将 AI-RENDER-600 标记为“已完成”前，复核上位规格第 21 节验收清单和第 23.4 节删除完成判定。

退出条件：D7-A 允许阶段 D 标记为“工程完成、公开生产阻塞”；只有 D7-B 才允许阶段 D
标记为“已完成”。

### 加速上线旁路：AI-RENDER-610

状态: 阻塞（L0 已完成，结论 `BLOCKED`）

实施计划: [AI-RENDER-610 受控生产环境上线实施计划](2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)

- [x] L0：零付费 production 上线预检，结论 `BLOCKED`；本地资产通过，外部生产资源未就绪。
- [ ] L1：以 recovery `off` 部署同一 Git SHA。
- [ ] L2：冻结专用租户、脱敏 fixture、成本/deadline/人工复核和新授权。
- [ ] L3：production 最小受控真实供应商演练并回退到 `off`。
- [ ] L4：形成 `CONTROLLED_PRODUCTION_DRILL_PASS/STOP`。
- [ ] L5：真实酷家乐与正式质量准入完成后才开放普通用户。

该旁路不改变 D6-C/D7-B 状态，不得把受控 production 演练写成阶段 C `GO`。

## 6. 验证矩阵

### 6.1 后端与数据库

```sh
cd apps/api
uv run alembic upgrade head
uv run pytest
uv run ruff check .
uv run python scripts/export_openapi.py
```

数据库验证至少覆盖空库升级、现有开发库升级、一次性数据清理 dry-run/execute、FK 完整性和 migration head 唯一性。

### 6.2 契约与前端

```sh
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
```

### 6.3 静态退出断言

- 运行时代码、前端源码、环境模板和脚本中不存在 Liblib、旧 Refiner、单图控制或 PBR/Blender/shadow 装配。
- 历史 docs、归档 migration、评测报告和质量负样本允许保留关键词，但不得被 import、注册、路由或 Worker 调度。
- OpenAPI、生成 client、管理端表单和小程序模型中不存在已删除字段或枚举。
- 新链关键符号必须仍存在：`ControlBundle`、Q0-Q3、`quality_vlm`、`repair`、候选裁决、保护区比较和 selected provenance。

### 6.4 人工验收

- 管理端创建并发布一组冻结的新链配置。
- 小程序显式创建渲染任务，观察轮询、成功图、失败提示和重新生成。
- 对局部可修复、全局重生成、无可交付候选和回退模式各执行一次真实流程。
- 对 selected 资产反查 job、scene、generation attempt、repair/regeneration attempt、质量报告、恢复决策和配置 hash。

## 7. 上下游影响

- 上游：AI 模型配置、SceneSpec、布局 revision、相机、ControlBundle、对象存储和价格快照必须在切换前稳定。
- 下游：管理端配置、OpenAPI client、小程序状态/失败提示、配额、通知、评测报表和运维告警会随旧字段删除同步变化。
- 数据：旧渲染记录和对象存储产物可能被一次性清理；用户、户型、物料等非渲染数据必须明确保留。
- 运维：回退只允许关闭自动恢复或 hard gate、切到 `plan_only/off`、停止新任务；不得恢复旧渲染链。

## 8. 风险与控制

| 风险 | 影响 | 控制 |
|---|---|---|
| 把内部演练误写为生产 `GO` | 已知错误 selected 进入真实用户流量 | 双门状态、专用租户、逐输出人工确认；D6-B 不生成生产结论 |
| 按关键词误删线框质量检测或软光栅器 | 质量闸或控制图回归 | 使用调用图和保留清单，不以名称作为删除依据 |
| 单图字段同时被 repair 复用 | 删除兼容层时破坏局部修复 | D2 先把 repair 固定为类型化请求，再删除字段 |
| 数据清理破坏审计链 | selected 无法追溯 | dry-run、引用统计、FK 顺序和清理后 provenance 抽查 |
| 生成契约手工修改漂移 | 前后端类型不一致 | 只从后端 schema 导出并生成 client |
| 删除后只能靠旧链回滚 | 重新引入双链 | 回退限定为新链模式与发布版本，旧代码只保留 Git 历史 |

## 9. 完成定义

AI-RENDER-600 的“内部受控演练完成”要求 D1-D5、C9-R1、D6-A、D6-B 和 D7-A 完成；
此时必须同时标记“公开生产阻塞”，不能写为“已完成”。

AI-RENDER-600 只有同时满足以下条件才可标记为“已完成”：

1. B2 与阶段 C 正式准入均为 `GO`，新链固定评测达到批准门槛。
2. 运行仓库不存在 PBR、Blender、shadow、Liblib、旧 Refiner 和单图控制的可执行装配。
3. 数据库 schema、运行配置、OpenAPI、生成 client、管理端和小程序不含旧契约。
4. Worker 只有新 AI pipeline，失败不串到其他渲染链。
5. selected provenance 可追溯全部输入、attempt、候选、报告、决策和配置 hash。
6. 后端、migration、契约、管理端、小程序、固定评测和真实端到端验证全部通过。
7. 清理报告、允许残留清单、灰度记录和回退演练记录已归档。

仅完成计划、代码删除或自动化测试中的任一部分，均不得宣称阶段 D 完成。
