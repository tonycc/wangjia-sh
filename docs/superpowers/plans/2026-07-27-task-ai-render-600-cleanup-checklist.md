# AI-RENDER-600 阶段 D 清理清单

状态: 工程完成、内部演练完成、公开生产阻塞（2026-07-28；AI-RENDER-610 L0 已完成，结论 `BLOCKED`）

任务编号：AI-RENDER-600

实施计划：[AI-RENDER-600 阶段 D：AI 唯一在线链切换实施计划](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

路线调整：[AI-RENDER-600 尽快上线受控演练路线调整实施计划](2026-07-27-task-ai-render-600-fast-track-controlled-drill-plan-adjustment-implementation-plan.md)

上位规格：[AI 唯一生产渲染链优化设计 §23](../specs/2026-07-24-ai-only-production-rendering-design.md#23-旧实现退出与代码清理)

## 1. 使用规则

- [x] D1-D3 死代码、兼容层和旧变体迁移已按用户确认的删除边界完成；不以阶段 C
  `GO` 作为已完成清理的追认条件。
- [x] 阶段 C `GO` 前允许继续 D4-D5、C9-R1、D6-A 和满足专用租户边界的 D6-B；不得扩大
  灰度、向真实用户自动交付或把普通租户默认模式切为 `execute`。
- [x] 每项实施前核对当前调用图和工作区改动，禁止覆盖他人未确认修改。
- [x] `删除` 表示移除可执行实现；历史文档、归档 migration、报告和 Git 历史不因关键词命中而删除。
- [x] `改写` 表示保留通用能力，但移除旧协议分支或兼容语义。
- [ ] 数据删除必须先生成 dry-run 统计，再记录执行结果、失败项和恢复方式。
- [x] 每完成一项立即勾选并记录验证，不得一次性提前勾选。

## 2. 演练与生产证据

- [x] B2 正式准入记录：结论 `GO`。
- [x] 阶段 C 准入记录：当前结论 `EXTEND`，真实 calibration、人工盲评和逐例失败归因可追溯。
- [x] C9-R1：既有 63 张 panel/人工终值离线回放和最小保守修正完成；8 条自动接受、
  31 条人工复核、0 条全局重生成，内部演练门为 `PASS`。
- [x] D6-B 内部演练前：专用租户、内部账号、批次任务数、成本上限、deadline、人工确认和
  `execute -> plan_only -> off` 回退边界全部冻结。
- [x] D6-B 内部演练：3 个真实输出均已终态并由 `lead-01` 判定 `PASS`，结论
  `INTERNAL_DRILL_PASS`，最终模式为 `off`。
- [x] D6-C C0：零付费 readiness 结论为 `BLOCKED_BEFORE_PAID_RUN`；现有 18 case/54
  输出统计能力不足，生产策略/阈值/freeze/新授权缺口已机器化归档。
- [x] D6-C C1：冻结专用范围、100% 人工复核、禁止自动用户交付、54 输出受控证据边界、
  calibration 15 元/holdout 6 元停止线和未豁免的公开生产门槛。
- [ ] 公开生产前：阶段 C 新 calibration 与一次性 holdout 达标，正式结论为 `GO`。
- [ ] 主模型、备用主模型、repair 模型、quality VLM 的配置和价格快照。
- [x] 保护区漂移 hard gate 已由 D6-A 自动化证据覆盖。
- [x] 删除前 Git commit、migration head、已提交 OpenAPI blob 和 D6-B 运行配置 hash 已归档。
- [ ] 数据库旧记录计数、对象存储待清理对象数与预计字节数。
- [x] 非渲染业务数据保留范围和环境恢复方式已归档；开发库通过前向 migration 保留。

## 3. Liblib 清理

### 3.1 后端实现

- [x] 删除 `apps/api/app/integrations/ai_render/liblib_ultra.py`。
- [x] 改写 `apps/api/app/integrations/ai_render/factory.py`，删除 import、`SUPPORTED_PROTOCOLS` 成员、URL 和 adapter 分支。
- [x] 改写 `apps/api/app/integrations/ai_render/capabilities.py`，删除 `liblib_ultra` 能力声明。
- [x] 改写 `apps/api/app/domains/ai_models/schemas.py`，从 `AiProtocol` 删除 `liblib_ultra`。
- [x] 改写 `apps/api/app/domains/ai_models/presets.py`，删除 Liblib 预设。
- [x] 改写 `apps/api/app/domains/ai_models/service.py`，删除 Liblib 探活、凭证和默认模型特例。
- [x] 改写 `apps/api/app/domains/rendering/pipeline.py`，删除 `_SINGLE_IMAGE_CHECK_PROTOCOL` 和 Liblib 分支。

### 3.2 管理端与脚本

- [x] 改写 `apps/admin-web/src/views/config/AiModelDialog.vue`，删除 Liblib 选项、AK/SK 拼接和专属参数。
- [x] 改写 `apps/admin-web/src/views/config/AiModelDialog.test.ts`，删除 Liblib 用例并增加已删除协议不可选断言。
- [x] 删除 `apps/api/scripts/gen_furniture_photos.py` 的 Liblib 直接调用；该归档脚本已整体删除，历史来源仅在文档审计链保留。
- [x] 改写 `apps/api/scripts/check_object_storage.py`，确认不存在 Liblib 专属配置或分支。
- [x] 删除 `.env.example`、部署配置和运行手册中的 Liblib 凭证项；审计确认当前模板与手册无此类残留。

### 3.3 测试

- [x] 删除 `apps/api/tests/integrations/test_liblib_ultra.py`。
- [x] 改写 `apps/api/tests/integrations/test_ai_render_factory.py` 和 `test_ai_render_capabilities.py`。
- [x] 改写 AI model route、preset、service 测试中的 Liblib 用例。
- [x] 改写 pipeline、preflight、Q0 和 worker 测试中的单图 Liblib fixture。
- [x] 将仍有价值的通用供应商错误、超时、幂等和签名安全测试迁移到保留适配器；不保留 Liblib 实现只为通过测试。

## 4. 旧 Refiner 清理

### 4.1 配置与 API

- [x] 删除 `apps/api/app/core/config.py` 的 `render_refiner_model_name`。
- [x] 删除 `apps/api/app/core/runtime_config.py` 的对应 managed field。
- [x] 删除 `apps/api/app/domains/admin/schemas.py` 和 `router.py` 的请求、响应与 patch 字段。
- [x] 改写 `apps/api/app/domains/rendering/config_freeze.py`，删除 refiner snapshot 和 execute 互斥兼容检查。
- [x] 改写 `apps/api/app/workers/tasks.py`，删除 refiner 模型解析和 pipeline 注入。

### 4.2 Pipeline 与 Prompt

- [x] 删除 `apps/api/app/domains/rendering/pipeline.py` 的 `_maybe_refine()` 及其调用。
- [x] 删除全图 `attempt_type=refine` 的 write-ahead、成功、失败和恢复路径。
- [x] 删除 `apps/api/app/domains/rendering/prompt.py` 的 `build_refine_wireframe_cleanup()`。
- [x] 删除线框泄漏后二次全图重绘逻辑；Q2 线框检测与阶段 C issue-to-action 决策继续保留。
- [x] 保证全局错误只允许阶段 C 的一次主模型重生成，局部错误只允许类型化 bbox repair。

### 4.3 管理端与测试

- [x] 删除 `apps/admin-web/src/views/config/index.vue` 的“精修模型”字段和请求拼装。
- [x] 由 OpenAPI 变更同步更新 `apps/admin-web/src/api/client.ts`，不得遗漏旧字段。
- [x] 改写 service config freeze、worker frozen config、render pipeline 和 wireframe leak 测试。
- [x] 新增断言：新 job snapshot 不含 `refiner`，Worker 不创建 `refine` attempt。

## 5. 单图控制兼容清理

### 5.1 请求契约与适配器

- [x] 删除 `apps/api/app/integrations/ai_render/base.py` 的 `control_image_bytes` 和对应 MIME 兼容字段。
- [x] 改写 `apps/api/app/integrations/ai_render/ali_multimodal.py`，删除单图 base64 fallback。
- [x] 删除 `apps/api/app/integrations/ai_render/openai_images.py` 及单图 multipart fallback。
- [x] generation 请求必须发送冻结 `ControlBundle` 中由协议能力声明支持的全部必需角色。
- [x] repair 请求必须使用类型化 `RepairRequest`/`RepairRegionV1`；不得继续借用旧单图字段。

### 5.2 Pipeline、Q0 与 preflight

- [x] 删除 `pipeline.py` 的单图降级、whitebox-only hash 和能力校验豁免。
- [x] 改写 `quality_rules/q0_input.py`，删除单图子集特殊对账口径。
- [x] 删除 `role=lineart` 和 `solid -> lineart` 的协议兼容映射。
- [x] 核对 `render_control_map_style` 和 `render_furniture_control_style`：新链必需行为先冻结为算法/配置版本，再删除旧运营可选字段。
- [x] 删除单图协议 fixture，新增多图角色缺失、顺序漂移、hash 漂移和能力不足的硬失败测试。

## 6. 数据库与运行数据清理

- [x] 核对 `RenderAsset.variant` 当前默认值，新 writer 使用
  `ai_primary | ai_repaired | ai_regenerated` 及明确保留的 `preview`。
- [x] 一次性迁移需保留的 `ai_enhanced` 记录；迁移后删除兼容 reader、writer 和默认值。
- [ ] 清理 `RenderAttempt.attempt_type=refine` 记录，先确认其是否被 selected provenance、质量报告或恢复决策引用。
- [x] 清理 `AiModel.protocol=liblib_ultra/openai_images` 配置和相关密文引用。
- [ ] 清理运行时配置中的 `render_refiner_model_name`、旧控制图选择和 Liblib 专属键。
- [ ] 盘点并清理旧任务、candidate/asset 和对象存储产物；selected 审计链需要的资产不得误删。
- [x] 新增前向 Alembic migration；不手工修改或删除 `260721_render_002_pbr_pipeline.py`、`260722_shadow_001_eval_run_case.py`、`260723_shadow_001_schema_reconcile.py`、`260724_ai_render_cleanup.py` 等历史 migration。
- [x] 在空库完整升级和保留业务数据升级两条路径验证最终 schema。
- [ ] 输出数据清理报告：表级行数、对象数、字节数、跳过原因、失败项和恢复方式。

## 7. 管理端、API 与小程序

- [x] 管理端模型协议列表仅包含经保留和准入的协议。
- [x] 管理端渲染配置不再显示 Refiner、旧控制图风格或旧家具线框选项。
- [x] API request/response、枚举和错误码不含 Liblib、Refiner、单图兼容或旧变体。
- [x] 重新导出 `packages/api-client/openapi.json` 并生成 `packages/api-client/src/generated/`。
- [x] `packages/shared-contracts/` 与后端契约一致，漂移检查通过。
- [x] 小程序只展示唯一 selected 资产；candidate 不作为降级展示。
- [x] 小程序覆盖 input、capability、provider、quality、storage、database、deadline 和无可交付候选的稳定失败提示。
- [x] “重新生成”不绕过 hard gate、成本/deadline、配额和幂等规则。

## 8. PBR、Blender 与 Shadow 回归检查

- [x] `apps/api/app` 不存在 PBR pipeline、PBR Worker、Blender adapter 或 shadow 调度注册。
- [x] `apps/admin-web/src`、小程序、OpenAPI 和运行配置不存在 AI/PBR 路由选择。
- [x] 部署镜像、依赖和健康检查不安装或调用 Blender。
- [x] PBR/shadow 历史 migration 和文档只作为审计记录保留，不被运行时代码引用。
- [x] AI 终局失败不会回退 PBR、Liblib、旧 Refiner 或其他旧链。

## 9. 必须保留

- [x] `SceneSpecSnapshot`、布局 revision、用户机位和冻结配置。
- [x] 确定性家具布局、碰撞、遮挡和可见性计算。
- [x] `semantic_map.py`、`perspective.py` 中新 ControlBundle 仍调用的通用软光栅能力。
- [x] 白模图、Semantic 图、实例图、深度图和保护 mask 的生成能力。
- [x] `ControlBundle`、输入/资产 hash、对象存储和 provenance。
- [x] 租约、claim token、幂等、write-ahead attempt、fencing 和事务失败收敛。
- [x] Q0-Q3、Q2 线框泄漏检测、质量负样本、固定评测集、成本和时延统计。
- [x] generation、repair、quality_vlm attempt 及恢复决策审计。
- [x] 小程序显式渲染、任务轮询、稳定错误码、配额和通知语义。
- [x] 历史规格、归档 migration、准入记录、评测报告和只读 Git 检查点。

## 10. 静态扫描与允许残留

- [x] 为 `liblib_ultra|LiblibAI|render_refiner_model_name|_maybe_refine|control_image_bytes|ai_enhanced` 建立运行代码零命中断言。
- [x] 为 `pbr|blender|shadow` 建立运行时零装配断言；测试语料中的普通 CSS shadow 或 glTF 名称不作为渲染旧链命中。
- [x] `wireframe` 逐命中人工分类：旧 Refiner/旧控制输入删除，Q2 检测、负样本和必要软光栅能力保留。
- [x] 历史 docs、migration 和报告命中进入 allowlist，记录路径和保留原因。
- [x] 检查 import、factory 注册、协议枚举、Worker task、Celery route、API schema、环境变量和前端选项，不只做文本计数。

## 11. 验证与交付

- [x] Alembic 空库升级、现有开发库升级和前向数据迁移验证通过。
- [x] 后端全量 pytest 与 Ruff 通过。
- [x] OpenAPI 导出、API client 生成、契约漂移和共享包 typecheck 通过。
- [x] 管理端 typecheck、lint、UI validation 通过。
- [x] 小程序 typecheck、lint、project validation、UI validation 通过。
- [x] D6-A：自动化 E2E、配额、通知、幂等、租约、fencing 和失败注入通过。
- [x] D6-B：专用内部租户真实 generation、Q3 selected/稳定失败与新链内部回退演练通过，
  每个输出已有人工确认；未为凑齐 repair/regeneration 路径额外生成图片。
- [x] D6-C C0：付费前 readiness 工具、回归和确定性报告完成；供应商调用、图片生成和
  新增费用均为 0。
- [x] D6-C C1：受控 profile、summary-v2、评分 CLI 与双人 calibration freeze 工具
  完成；旧 calibration 仍为 `EXTEND`，未产生供应商调用。
- [ ] D6-C：新 calibration、人工盲评、一次性 holdout 和公开生产门槛达标。
- [ ] AI-RENDER-610：production 以 `off` 部署，专用租户完成最小受控演练和回退；该项
  不替代 D6-C 或 D7-B。
- [x] AI-RENDER-610 L0：本地部署资产与零付费边界验证通过；远端候选、GitHub
  Production Environment、服务器/域名/COS/生产配置和微信真机状态形成阻塞清单。
- [x] `git diff --check` 和敏感信息检查通过。
- [x] 输出 D7-A 工程与内部演练归档并同步实施计划、MVP 主计划、规格索引和项目进度。

## 12. 完成判定

- [x] 运行仓库不存在可执行的 PBR、Blender、shadow、Liblib、旧 Refiner 和单图控制路径。
- [x] 管理端和 API 无法创建旧配置，小程序无法触发或展示旧路径。
- [x] Worker 只有新 AI pipeline，失败不会串到其他渲染链。
- [x] 数据库 schema、运行配置、OpenAPI 和生成 client 不含旧契约。
- [x] D7-A 内部演练完成判定：新链单元、集成、契约、自动化 E2E 和专用租户真实演练通过；
  状态必须写为“内部演练完成、公开生产阻塞”。
- [ ] D7-B 正式完成判定：B2、阶段 C 与阶段 D 的准入/验收证据均可追溯，阶段 C 正式
  `GO`，且结论允许公开生产切换。
