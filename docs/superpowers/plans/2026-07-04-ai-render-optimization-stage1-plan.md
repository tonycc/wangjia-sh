# 实施计划：AI 渲染链路优化 — 阶段一（控制信号完全体 L2）

- 日期：2026-07-04
- 修订：2026-07-05 —— 随方案评审修订同步：OPT1-5（锁 owner token/续租 + 场景条件抢占）、OPT1-7（outbox 可靠投递）、OPT1-9（评测统计规程）、OPT1-10（z-buffer + 近裁剪 + 前置色板 spike + 金标准夹具）；同日二轮复核：OPT1-5 补 scene lease、OPT1-7 改复用 platform_outbox、OPT1-3 门窗归属弃纯 bbox、OPT1-9 指标改逐开口、新增 OPT1-12（相机内点前移）与 OPT1-13（RenderAttempt）、M1 拆 M1a/M1b；三轮复核：OPT1-5 lease 心跳续租、OPT1-7 dispatcher 白名单 + 配额冲正、OPT1-9 匹配集限可见开口、OPT1-13 补 write-ahead/usage 价格快照/attempt 分类；四轮终审：OPT1-7 整户扣费 + 台账冲正 schema（需 migration）、OPT1-5 续租三选一 + fencing、OPT1-6 job 过期联动、OPT1-9 顺序去混杂、OPT1-3 prompt 只述可见开口、OPT1-11 改能力发现 + 最小能力矩阵、OPT1-13 补安全留存与候选资产（S10）、新增 OPT1-14（结构语义校验 S9）
- 状态：代码全收口（2026-07-06，OPT1-1~14 全部提交，全量 854 tests passed + ruff 干净）；剩余为运营动作（spike 运行、冻结出 L1 基线、语义图/编辑模式单变量 AB、L2 门槛评审）
- 依据方案：[AI 效果图渲染链路架构与流程优化](../specs/2026-07-04-ai-render-optimization-plan.md)（§2 问题清单、§3 阶段一）
- 目标态参考：[自研 AI 效果图全局实现方案](../specs/2026-07-04-ai-render-full-solution-blueprint.md)
- 里程碑：M1a —— P0/P1 清零 + RenderAttempt/候选资产/结构语义校验/整户配额冲正上线；M1b —— 相机与尺寸冻结后出正式 L1 基线，语义控制图与编辑模式各做单变量 AB，L2 门槛评审
- 后续阶段：[阶段二（几何家具引擎）](2026-07-04-ai-render-optimization-stage2-plan.md)｜[阶段三（内容级质检，与二并行）](2026-07-04-ai-render-optimization-stage3-plan.md)｜[阶段四（L4 触发式）](2026-07-04-ai-render-optimization-stage4-plan.md)｜[阶段五（布局交互化，已纳入）](2026-07-04-ai-render-layout-interaction-plan.md)

## 执行约定

- 按 AGENTS.md 执行约束：**每轮只执行一个任务**，任务开始前创建任务级实施计划，完成并验证后更新本计划状态，再进入下一任务。
- 推荐执行顺序（2026-07-05 四轮终审去混杂，编号稳定、不代表次序）：OPT1-1~4（控制信号）→ OPT1-5~8（工程正确性）→ OPT1-13、OPT1-14（RenderAttempt/候选资产、结构语义校验）→ **OPT1-12（相机内点）先修** → OPT1-9 建评测框架与夹具但**暂不出正式基线** → 冻结相机/模型/prompt/尺寸后**产出正式 L1 基线** → OPT1-10（只换语义图，单变量 AB）→ OPT1-11（只换编辑模式，单变量 AB）。OPT1-1~8、OPT1-13~14 构成 M1a，OPT1-12/9/10/11 构成 M1b。
- 评测顺序去混杂（四轮终审）：若先出 L1 基线再修相机，则 L1 旧相机、L2 新相机，提升无法归因于相机/语义图/编辑模式——故 OPT1-12 必须在正式基线之前，且基线与每次 AB 只允许单变量变化。
- P2 问题（方案 §2 中 #10~#15）不在阶段一范围内，不得顺手实现。例外（2026-07-05）：#10 的单机位内点前移为本阶段 OPT1-12（双机位择优仍属阶段二 F5）；#13 彩平图异步化随阶段二 F4。
- 后端每任务验证基线：`cd apps/api && uv run pytest <受影响测试>` + `uv run ruff check .`；涉及状态机/契约时扩大到相关 domain 测试。

## 任务列表

### OPT1-1 openai_images 适配器控制链修复（问题 #1）

- 状态: ✅ 已完成（2026-07-05）
- 任务级实施计划: [2026-07-04-task-opt1-1-openai-adapter-control-chain-implementation-plan.md](2026-07-04-task-opt1-1-openai-adapter-control-chain-implementation-plan.md)
- 目标：`request.prompt` 直传（不再丢弃 RenderPromptBuilder 输出）；`control_image_bytes` 存在时改走 `/images/edits`（multipart 传图）；negative_prompt 并入 prompt；full_url 模式与控制图冲突时显式报错。
- 涉及：`apps/api/app/integrations/ai_render/openai_images.py`、`factory.py`、对应测试。

### OPT1-2 空结构快速失败 + 快照复用校验（问题 #2、#9）

- 状态: ✅ 已完成（2026-07-05）
- 任务级实施计划: [2026-07-05-task-opt1-2-empty-structure-fast-fail-implementation-plan.md](2026-07-05-task-opt1-2-empty-structure-fast-fail-implementation-plan.md)
- 目标：`_resolve_structure` 三层全失败改为显式抛错（快照接口返回 422 中文提示），不再静默返回空 mesh；`_find_reusable_snapshots` 跳过 rooms 为空的快照；管线兜底——目标房间缺失时 `render_room_wireframe` 返回 None、不发控制图（prompt 的 has_control_image 同步为 False）。
- 涉及：`domains/floorplans/service.py`、`domains/floorplans/router.py`、`domains/rendering/service.py`、`domains/rendering/perspective.py`、`domains/rendering/pipeline.py`。

### OPT1-3 prompt 门窗计数按目标房间过滤（问题 #3）

- 状态: ✅ 已完成（2026-07-06）
- 任务级实施计划: [2026-07-06-task-opt1-3-opening-attribution-implementation-plan.md](2026-07-06-task-opt1-3-opening-attribution-implementation-plan.md)
- 目标：门窗归属改为"开口线段与房间边界线段重合/相交（容差）"判定，结构数据自带房间关联时优先，bbox 仅作候选集加速——L 形凹口与相邻房间下纯 bbox 会误归属（2026-07-05 修订）；与 `furniture_plan._room_has_opening` 统一为共享几何 helper（其现有 bbox 判定同步修正），单一实现；四轮终审：`_geometry_sentence` 只描述**当前机位可见开口**（不写房间全量门窗数）——控制图生成器返回 `visible_opening_ids`，prompt 据此描述或不写数量，与评测口径（OPT1-9）一致、消除图文矛盾。注：`visible_opening_ids` 依赖 OPT1-10 的可见性计算，若本任务先行则先落"只归属目标房间"、可见开口过滤随 OPT1-10 补齐。
- 涉及：`domains/rendering/prompt.py`、`domains/rendering/furniture_plan.py`（或新增共享模块）、`domains/rendering/perspective.py`（可见开口 id）。

### OPT1-4 控制图纵横比跟随输出尺寸（问题 #4）

- 状态: ✅ 已完成（2026-07-06）
- 任务级实施计划: [2026-07-06-task-opt1-4-control-map-aspect-ratio-implementation-plan.md](2026-07-06-task-opt1-4-control-map-aspect-ratio-implementation-plan.md)
- 目标：从租户默认模型配置的 `image_size` 推导目标纵横比，控制图画布按其生成（长边 1280）；无法解析时回退方图。
- 涉及：`domains/rendering/pipeline.py`、`domains/rendering/perspective.py`、`integrations/ai_render/factory.py`（尺寸解析 helper 复用）。

### OPT1-5 job 并发防护（问题 #5）

- 状态: ✅ 已完成（2026-07-06）
- 任务级实施计划: [2026-07-06-task-opt1-5-job-scene-concurrency-guard-implementation-plan.md](2026-07-06-task-opt1-5-job-scene-concurrency-guard-implementation-plan.md)
- 目标：`_run_render_job_pipeline` 加 per-job Redis 锁——SET NX EX + owner token（随机值），释放走 compare-and-delete（Lua 原子），TTL 覆盖最长执行时长或任务内自动续租，杜绝"TTL 到期双跑"与"误删他人锁"；锁被占用时记录日志并退出；场景置 RENDERING 改为条件更新抢占并携带 lease（`claimed_at`/`lease_expires_at`/`claim_token`/`heartbeat_at` 字段 + migration）。四轮终审——现适配器是**同步阻塞 HTTP**（openai `_post_edit`、ali `client.stream`），"轮询中刷心跳"没有执行点，续租方式三选一并在任务级计划定稿：(a) 后台心跳线程 + 独立 DB session 定期续租；(b) lease 固定 ≥ 供应商最大 timeout × 重试上限 + 余量，并禁止把模型 timeout 配到超过该上限；(c) 重构适配器支持进度回调。provider 重试须设 `max_attempts` 与总 `retry_deadline`，禁止无限续租。watchdog（并入过期检查 beat）以租期与心跳共同判定、留 grace period，把超租期 RENDERING 重置回 PENDING；写资产/置终态一律 **claim token fencing**——旧 worker 返回时禁止写资产与终态；`acks_late` 保持关闭并注明：崩溃恢复靠 lease/watchdog/fencing 而非消息重投；该语义在阶段二扇出时沿用（OPT2-5）；`retry_failed_scene` 在 job 处于 RENDERING 时拒绝。
- 涉及：`workers/tasks.py`、`domains/rendering/service.py`、`domains/rendering/pipeline.py`（场景抢占/续租/fencing）、`db/models.py` + Alembic migration（scene lease 字段）、`core/runtime_config.py`（provider timeout/重试上限）、对应测试。

### OPT1-6 过期心跳 + EXPIRED 汇总短路（问题 #6）

- 状态: ✅ 已完成（2026-07-06）
- 任务级实施计划: [2026-07-06-task-opt1-6-progress-heartbeat-expired-shortcircuit-implementation-plan.md](2026-07-06-task-opt1-6-progress-heartbeat-expired-shortcircuit-implementation-plan.md)
- 目标：场景循环每次提交时 touch job 行（updated_at 刷新，过期语义变为"无进展时长"）；四轮终审——scene lease 心跳（OPT1-5）须同步刷新 job 活跃时间，或 `expire_stale_jobs` 查询排除"存在有效（未超租期）scene lease"的 job，否则单场景长 AI 调用期间 job 会先被 EXPIRED；`_summarize_job` 前重读 job 状态，若已 EXPIRED 则保留场景结果、跳过状态转移并记日志，不再抛非法转移异常。
- 涉及：`domains/rendering/pipeline.py`、`domains/rendering/service.py`（`expire_stale_jobs` 排除有效 lease）、`domains/rendering/state_machine.py`（如需）、对应测试。

### OPT1-7 配额扣减与 job 创建同事务（问题 #7）

- 状态: 已完成（2026-07-06）——全量 762 tests passed + ruff 干净
- 任务级实施计划: [2026-07-06-task-opt1-7-quota-transaction-outbox-implementation-plan.md](2026-07-06-task-opt1-7-quota-transaction-outbox-implementation-plan.md)
- 目标：`deduct_for_render_job` 支持 flush-only 模式，`create_render_job` 中台账行与 job/scene 行一次 commit，并发耗尽时整体回滚；同事务经 `OutboxService.write_event` 写入 render 入队事件（2026-07-05 二轮修订：复用现有 `platform_outbox`——status/attempt_count/next_attempt_at/locked_at 字段齐备，不新建表）；commit 后立即尝试入队、成功即标记已发布；补通用 dispatcher beat 任务（当前全仓只写不发）：**只消费显式注册的 event_type**（三轮修订：quantity 域 `_record_change` 已在同表写审计类事件，未注册类型不锁、不动、不归档）、locked_at 抢占、next_attempt_at 退避、超限失败归档——消除"commit 后 enqueue 失败留下已扣额度僵尸任务"的窗口；配额补偿冲正路径（方案 S8）随本任务落地。四轮终审修正——扣费维持**整户 job 1 次**（不改按场景），现有台账做不了冲正（唯一约束 `(user_id, quota_date, render_job_id)` 挡住第二行、汇总只统计 `delta<0`）：`daily_quota_ledger` **需 migration** 增加 `entry_type = debit | reversal`、`idempotency_key`、`reverses_entry_id`，唯一约束改为含 entry_type，`_build_summary`/`_find_deduction_entry` 改用全量 delta，并以约束防重复/超额冲正；冲正触发条件 = 整户无任何可交付资产且归因系统/供应商（依据 OPT3-2 的 `failure_code`/`failure_origin`，不解析字符串），且须等重试窗口关闭/任务放弃后执行（防套利）；归因自动化随 OPT3-2 接入，此前人工触发。
- 涉及：`domains/quotas/service.py`、`domains/rendering/service.py`、`db/models.py` + Alembic migration（台账 entry_type/冲正字段与约束）、`domains/outbox/`（service 扩展 + dispatcher）、`workers/`（beat 任务）、对应测试（platform_outbox 表已存在无需 migration，台账冲正需 migration）。

### OPT1-8 render-job 服务接入真实酷家乐适配器（问题 #8）

- 状态: 已完成（2026-07-06）——全量 776 tests passed + ruff 干净
- 任务级实施计划: [2026-07-06-task-opt1-8-kujiale-adapter-factory-implementation-plan.md](2026-07-06-task-opt1-8-kujiale-adapter-factory-implementation-plan.md)
- 目标：`rendering/router.py`、`admin/router.py`、worker 中硬编码的 `MockKujialeAdapter()` 改为按 runtime config 构建（复用/抽取 `get_kujiale_adapter` 的构建逻辑到共享工厂）；消除"render-job 兜底建快照必然走 mock"的隐式耦合。任务级计划定案：工厂抛域错误（不带 FastAPI 语义），floorplans 路由薄包装保持 503/501 行为；三处替换用**懒构建包装**——adapter 只在冷 plan_id 兜底时被真正调用，eager 会让 real 模式错配炸掉所有 render 端点与 expire beat；admin PATCH 的 kujiale_mode 收紧为 Literal。
- 涉及：`integrations/kujiale/factory.py`（新增）、`domains/floorplans/router.py`、`domains/rendering/router.py`、`domains/admin/router.py` + `schemas.py`、`workers/tasks.py`、对应测试。

### OPT1-9 评测集与打分流程（方案 S4）

- 状态: 已完成（2026-07-06）——评测框架就绪（scripts/eval_lib.py + run/score/build CLI + sample 夹具 + docs/eval/），全量 827 tests passed；正式 L1 基线待冻结清单执行 + 夹具采集（运营动作）
- 任务级实施计划: [2026-07-06-task-opt1-9-eval-set-scoring-implementation-plan.md](2026-07-06-task-opt1-9-eval-set-scoring-implementation-plan.md)
- 目标：固化 10~20 个真实户型结构快照为评测夹具（脱敏，按房间类型 × 结构复杂度分层）；定义指标与打分表模板（2026-07-05 二轮修订为逐开口/逐件口径，三轮定匹配集 = 控制图中实际出现的开口/占位——单机位只见约 2~3 面墙，不得按房间全量开口算召回：门窗逐开口召回率/误生成率/方位正确率/归一化位置误差，误生成同限可见视野；家具逐件类别数量准确率/占位 IoU/朝向误差，L3 起启用；汇总层逐房间通过率（控制图内开口全召回且方位正确）作为门槛口径，另记比例忠实、美观度、成功率、P95 时长、单图成本）；落实方案 S4 统计规程——每场景每配置重复 ≥3 次、记录模型版本/参数/种子（供应商支持时）、原始产出与评分明细留档、客观项双人评分与分歧仲裁、配置间比较附波动范围；参数/耗时/成本以 OPT1-13 的 RenderAttempt 为数据源；可见开口须超过最小投影面积/宽度阈值才计入召回目标（四轮，避免像素级/侧视开口污染指标）；跑批脚本支持冒烟子集与全量两档。四轮终审执行顺序——本任务先建框架与夹具，**待 OPT1-12 相机修复并冻结相机/模型/prompt/尺寸后再产出正式 L1 基线**（否则 L1 旧相机、L2 新相机，提升混杂）；语义图（OPT1-10）、编辑模式（OPT1-11）各做单变量 AB。注：OPT1-1/1-2 已先行完成，正式基线为修复后控制链 + 新相机的 L1，是 L2 决策的对照。
- 涉及：`docs/eval/`（新增）、`apps/api/scripts/`（可选跑批脚本）、评测夹具存放位置在任务级计划中确定。

### OPT1-10 语义平涂控制图（方案 S2）

- 状态: 已完成（2026-07-06）——semantic_map.py（z-buffer 语义渲染器）+ 风格配置（默认 lineart）+ visible_opening_ids 收口 + spike/AB 机制，全量 841 tests passed；spike 运行 + L1/L2 单变量 AB 为运营动作
- 任务级实施计划: [2026-07-06-task-opt1-10-semantic-control-map-implementation-plan.md](2026-07-06-task-opt1-10-semantic-control-map-implementation-plan.md)
- 目标：前置 spike——手工语义色块图直接调目标编辑模型，验证其理解自定义色板（不理解则止损：调整配色/表达或提前触发 L4 评估）；`perspective.py` 面片化（地面/天花/墙面/门窗矩形）+ 逐像素 z-buffer 填充（放弃中心距画家算法——大面片互遮/相交面/非凸/跨近裁剪面会错序）+ 近裁剪面多边形裁剪 + 门窗面片深度偏移（或墙面开洞，任务级定稿）+ 固定语义配色 + 黑色描边；runtime 配置项选择控制图风格（lineart | semantic），默认灰度发布后以评测 AB 决定切换；金标准夹具测试：L 形房间、相交面、相机贴墙、面片跨近裁剪面。
- 涉及：`domains/rendering/perspective.py`、`domains/rendering/pipeline.py`、`core/runtime_config.py`、`scripts/`（色板理解 spike）、对应测试。

### OPT1-11 编辑模式调用（方案 S3）

- 状态: 已完成（2026-07-06）——ali extra_parameters 透传 + seed 回显、prompt render_mode 措辞、能力矩阵（capabilities.py）配置时拦截 + 422、AiRenderControlMap.role、eval --render-mode，全量 854 tests passed；不写死型号，选型/spike/AB 为运营动作
- 任务级实施计划: [2026-07-06-task-opt1-11-edit-mode-capability-implementation-plan.md](2026-07-06-task-opt1-11-edit-mode-capability-implementation-plan.md)
- 目标：spike 改为**能力发现**（四轮终审——不在实施前写死旧型号；阿里官方现推荐 `wan2.7-image-pro`，Qwen 编辑已至 `qwen-image-2.0-pro`，支持 1–3 图输入、seed 仅相对稳定、多图顺序影响语义与默认比例）：探明当前可用编辑模型清单、语义结构保持、多图输入及顺序、`prompt_extend=false/true` 对忠实度影响、固定 seed 实际波动、输入尺寸/文件大小/输出比例、时延/价格/限流；据实测选型，不预设。ali 适配器按 `AiModelConfig.parameters_json` 增加 edit 分支，prompt 措辞切换为"重绘保持结构"；参考图模式保留为配置回退；评测集 AB 打分（编辑 vs 参考图）写入 docs/eval/。**能力矩阵最小版随本任务落地**（四轮，方案 F3）：`AiRenderControlMap` 补 role（先 `lineart | semantic`）与协议能力声明（支持哪些 role、edit、单图），配置时按矩阵拦截"模型是否支持结构图与 edits"——不等到 OPT2-4；depth/style_ref/多图/strength 在 OPT2-4 扩展。
- 涉及：`integrations/ai_render/ali_multimodal.py`（或新增 edit 适配器）、`integrations/ai_render/base.py`（role 最小枚举）、`domains/ai_models/`（能力矩阵声明与配置校验）、`domains/rendering/prompt.py`、`scripts/`（能力发现 spike）、对应测试。

### OPT1-12 相机内部保证点（问题 #10 前移，2026-07-05；执行顺序在 OPT1-10 之前）

- 状态: 已完成（2026-07-06）——全量 814 tests passed + ruff 干净
- 任务级实施计划: [2026-07-06-task-opt1-12-camera-interior-point-implementation-plan.md](2026-07-06-task-opt1-12-camera-interior-point-implementation-plan.md)
- 目标：`camera_for_room` 从 bbox 角落 12% 取位改为房间多边形内部保证点（网格采样最深内点，质心 + 内含校验回退）；eye/target 保证在多边形内并与墙保持最小间距；单测断言 L 形/凹多边形房间 eye 严格在多边形内。前移理由：OPT1-10 的金标准夹具（L 形、贴墙）与近裁剪实现都以"相机在房间内"为前提，z-buffer 救不了墙外视点。双机位择优不在本任务（仍属阶段二 OPT2-7）。
- 涉及：`domains/rendering/perspective.py`、对应测试。

### OPT1-13 RenderAttempt 调用留痕 + 候选资产模型（方案 S7 + S10，2026-07-05；执行顺序在 OPT1-9 之前）

- 状态: 已完成（2026-07-06）——全量 786 tests passed + ruff 干净
- 任务级实施计划: [2026-07-06-task-opt1-13-render-attempt-candidate-assets-implementation-plan.md](2026-07-06-task-opt1-13-render-attempt-candidate-assets-implementation-plan.md)
- 目标：新增 `RenderAttempt` 模型 + Alembic migration：`render_scene_id`、attempt 序号、attempt 分类（generation | quality_vlm——VLM 审图调用本身也留痕）、模型配置快照（协议/模型名/关键参数 JSON）、完整请求 payload 或其对象存储指针、控制图内容 hash、seed（供应商支持时）、`provider_request_id`、起止时间与耗时、状态（RUNNING | 成功 | 失败 | 质检拒绝 | interrupted）、结构化错误码、供应商返回 usage + 调用时单价快照（成本 = usage × 单价，两者都存）、关联 asset id。写入语义 **write-ahead**：调用前先写 RUNNING 行**并独立 commit**（外部调用前崩溃亦有痕）、返回后更新终态，残留 RUNNING 由 scene lease watchdog（OPT1-5）收敛为 interrupted；每次真实 HTTP 调用一行。安全与留存（四轮 S7）：完整 prompt 可存但**禁存 API key/Authorization**，签名 URL 查询参数脱敏，base64 图片存对象存储不入 JSON；`(scene_id, attempt_type, attempt_no)` 唯一约束；请求/响应/候选图设保留期限；原始生产数据与脱敏评测夹具权限分离。
- 候选资产模型（四轮 S10，与 RenderAttempt 同任务落地）：存储路径改 `render-jobs/{job}/scenes/{scene}/{attempt}.{ext}`（现路径无 attempt 维度、重试覆盖旧图使 attempt 指向失效）；`RenderAsset` 增状态 `candidate | selected | rejected`，`RenderScene` 增 `selected_asset_id`；对小程序 API 默认只回 selected，评测/管理端可查全部候选；rejected 设保留期与清理任务。默认单 attempt 即 selected；择优逻辑随阶段三 VLM / OPT2-7 双机位启用。
- 涉及：`db/models.py` + Alembic migration（RenderAttempt + RenderAsset 状态 + RenderScene.selected_asset_id）、`domains/rendering/pipeline.py`（写 attempt、路径含 attempt、selected 标记）、`integrations/ai_render/`（结果对象透传 usage/seed）、`domains/rendering/schemas.py`（API 只回 selected）、对应测试。

### OPT1-14 结构语义有效性校验（方案 S9，四轮新增；执行顺序在工程修复段）

- 状态: 已完成（2026-07-06）——全量 802 tests passed + ruff 干净
- 任务级实施计划: [2026-07-06-task-opt1-14-structure-semantic-validation-implementation-plan.md](2026-07-06-task-opt1-14-structure-semantic-validation-implementation-plan.md)
- 目标：OPT1-2 只校验原始 JSON 的 rooms 非空，但 `SpatialModelBuilder` 会跳过解析不出多边形的房间，构建后 `SpatialModel.rooms` 仍可为空、管线静默退化为纯文生图。新增语义有效性校验（快照创建或 job 创建阶段，结果记为结构完整度）：构建后 `SpatialModel.rooms` 非空、目标房间存在、房间多边形 ≥3 非共线点且面积超阈值、坐标有限且尺度合理（mm）；校验不过则 scene 显式失败（结构化 `failure_code`），不允许静默走纯文生图。
- 涉及：`domains/rendering/control_maps.py`（`SpatialModelBuilder` 校验）、`domains/floorplans/service.py` 或 `domains/rendering/service.py`（创建阶段校验挂点）、`domains/rendering/pipeline.py`（失败短路）、对应测试。

## 完成定义（M1a / M1b 验收，2026-07-05 拆分）

- [x] M1a（工程正确性）：OPT1-1 ~ OPT1-8、OPT1-13~14 完成并通过验证（2026-07-06；P0/P1 清零；RenderAttempt + 候选资产模型上线；结构语义校验拦截空 SpatialModel；整户配额扣费 + 台账冲正 schema 随 OPT1-7 可用）。全量 802 tests passed + ruff 干净
- [x] M1b（效果验证）代码收口（2026-07-06）：OPT1-12（相机内点）+ OPT1-9（评测框架）+ OPT1-10（语义图 + AB 机制）+ OPT1-11（编辑模式 + 能力矩阵）全部提交，全量 854 tests passed。**剩余为运营动作**（非代码）：语义色板 spike（docs/eval/semantic-spike.md）+ 编辑能力 spike（docs/eval/edit-capability-spike.md）+ 冻结配置产出正式 L1 基线 + 语义图/编辑模式各单变量 AB + L2 门槛评审（逐房间通过率 ≥80% 建议值）
- [ ] `cd apps/api && uv run pytest` 全量通过、`uv run ruff check .` 干净
- [ ] 本计划各任务状态与实际进度一致；阶段二计划另行立项（依据方案 §4）
