# 实施计划：AI 渲染链路优化 — 阶段二（几何家具引擎 L3）

- 日期：2026-07-04
- 修订：2026-07-05 —— 随方案评审修订同步：OPT2-1 契约补版本/坐标语义、OPT2-4 改为深度图导出（z-buffer 随 OPT1-10 落地）、OPT2-5 补 scene 原子抢占与 chord 失败语义、性能验收可测化；同日二轮复核：OPT2-5 补 scene lease/watchdog 与 acks_late 定案、OPT2-7 收缩为双机位择优（单机位内点前移阶段一 OPT1-12）、OPT2-8 定案 anchor 模式；三轮复核：OPT2-5 补 lease 心跳续租与供应商护栏（并发上限/429 退避/熔断）、OPT2-4 控制输入契约（role/strength/能力矩阵）、OPT2-8 参考图走 style_ref；四轮终审：OPT2-4 降为契约扩展（最小版随阶段一 OPT1-11 落地）、OPT2-7 双机位产出走候选资产模型、anchor/双机位候选沿用 selected_asset_id
- 状态：未开始（前置：阶段一 M1b 完成——L2 门槛评审通过，逐房间通过率 ≥80% 建议值）
- 依据方案：[AI 效果图渲染链路架构与流程优化](../specs/2026-07-04-ai-render-optimization-plan.md) §4（F1~F6）
- 目标态参考：[全局实现方案蓝图](../specs/2026-07-04-ai-render-full-solution-blueprint.md) §7.3 布局引擎、§7.4 控制信号工厂
- 里程碑：M2（OPT2-1~4，M1b 后 ~3 周）——控制图含家具体块、家具布局符合率进评测；M3 组成部分（OPT2-5~8，M2 后 ~2 周）
- 上一阶段：[阶段一计划](2026-07-04-ai-render-optimization-stage1-plan.md)；下一阶段：[阶段三计划](2026-07-04-ai-render-optimization-stage3-plan.md)（与本阶段并行推进）

## 执行约定

- 沿用阶段一约定：每轮一个任务，任务开始前建任务级计划，完成验证后更新状态。
- 本阶段核心产出是**布局引擎**——"数据和规则引擎越来越值钱"的落点；OPT2-1 的契约设计是全阶段最重要的决策点。
- 每完成一个影响出图的任务（OPT2-3/2-7/2-8），在评测集上补跑对比，分数落 `docs/eval/`。
- 单机位相机内点已前移至阶段一 OPT1-12（2026-07-05）；OPT2-7 仅余"双机位择优"可选项，是否启用以评测数据定。

## 任务列表

### OPT2-1 布局求解器：输出契约 + 最小规则集（F1a）

- 状态: ✅ 已完成（2026-07-08，commit c56a3aa）——`furniture_layout.py` 几何求解器(占位框+房间局部坐标+朝向,可序列化可覆盖契约:稳定 slot_id+schema/catalog/ruleset 版本+结构 hash);MVP 确定性(最长锚墙→靠墙贪心扫描→central 螺旋),AABB 不重叠+在界,catalog 全家具补真实尺寸;17 测试。前提证实:酷家乐不返回家具(实测 elements 仅 pillar)。完整约束集留 OPT2-2。计划 [task-opt2-1](2026-07-08-task-opt2-1-furniture-layout-solver-implementation-plan.md)
- 目标：新建布局模块，定义**可覆盖的布局输出契约**（2026-07-04 已定决策，为后续"户型页调整家具摆位"预埋）：每件家具稳定 ID（room_id + 家具槽位）、房间局部坐标（mm）、占位框尺寸、显式朝向字段、schema 版本号，可 JSON 序列化；契约同时补齐版本与坐标语义（2026-07-05 修订）——绑定 `structure_snapshot_id`（或结构 hash）、坐标原点与轴方向、旋转正方向约定、catalog/ruleset 版本、layout revision，为 LI-2 的乐观锁与结构快照失效/迁移预埋，防止旧布局错套新结构。家具 catalog 补充真实尺寸元数据。求解器 MVP：主件锚墙放置 → 次件依附 → 碰撞/出界回退，确定性（同输入同输出）。
- 涉及：`domains/rendering/furniture_plan.py`（catalog 扩展）、新模块 `domains/rendering/layout.py`、单测。

### OPT2-2 布局求解器：完整约束集 + 回归夹具（F1b）

- 状态: ✅ 已完成（2026-07-08，commit 192795e）——求解器接 openings:门洞 0.8m 通道作障碍(不压门)、窗墙标签驱动床头避窗/书桌朝窗、多边形内检测(point-in-polygon,凹房正确)取代纯 bbox;无解逐件 skip;6 新测试(墙偏好/门通道/避窗/凹房内/真实夹具回归 cache-l-8r-02:不重叠+在房内+不压门),全量 958 绿。
- 原目标：补齐约束——门洞通道 ≥0.8m、床头避窗、书桌朝窗、动线连通近似；无解时降级策略（逐件减配而非失败）；以评测集房间（含 L 形、超小间）建回归夹具，断言不压门洞、不重叠、不出多边形。
- 涉及：`domains/rendering/layout.py`、测试夹具。

### OPT2-3 家具体块进控制信号（F2）

- 状态: 🟡 部分完成（2026-07-08）——**prompt 从布局派生已做**(commit 140631b,`layout_to_prompt_text` 接入 pipeline,只述实际放下的家具,图文一致);**家具体块进控制图 = 实测决策点**(降级,见 [task-opt2-1](2026-07-08-task-opt2-1-furniture-layout-solver-implementation-plan.md) 语境校正):L4 路线下家具位置钉进 solid 控制图 vs 双模型 B 自由补(实测 B 补得自然),需 spike 定;控制图变密有 spike 副作用风险。待运营真机 spike 后定。
- 目标：布局占位框拉伸为 3D 盒体，并入阶段一 OPT1-10 的面片集合走同一投影/z-buffer 填充；语义配色扩展（床/柜/沙发/桌椅各一类色）；prompt 同步收缩——位置信息由控制图承载，文字只描述材质/风格，家具文字描述从布局结果派生（图文同源，杜绝矛盾）。
- 涉及：`domains/rendering/perspective.py`、`domains/rendering/prompt.py`、`domains/rendering/pipeline.py`、单测（含家具遮挡关系）。

### OPT2-4 深度图导出（F3）

- 状态: 未开始
- 目标：z-buffer 本体已随 OPT1-10 语义图落地（遮挡正确性所需，2026-07-05 修订）；本任务复用同一几何遍历把深度缓冲导出为灰度 PNG；存 `render-jobs/{job}/control-maps/`，并填充 `AiRenderRequest.control_maps`（当前后端不消费、仅存档——忠实度阶梯 L3 行同步注明，此阶段模型收不到深度图；为 L4 备好输入）；控制输入契约**扩展**（四轮修正：最小版 role `lineart | semantic` + 能力拦截已随阶段一 OPT1-11 落地）：本任务补 role `depth | style_ref`、`strength`（0~1）与多图能力矩阵维度（单/多图、强度可调否），配置侧按矩阵拦截——OPT2-8 style_ref 与阶段四 depth 消费共用，避免返工。
- 涉及：`domains/rendering/perspective.py`、`domains/rendering/pipeline.py`、`integrations/ai_render/base.py`（role 扩 depth/style_ref + strength）、`domains/ai_models/`（能力矩阵扩展）、单测（已知几何 → 断言深度单调性）。

### OPT2-5 场景级任务扇出（F4）

- 状态: ⛔ 不做——被**逐空间渲染**产品方案替代（2026-07-11）。用户选择"效果页选空间逐个渲染"：每次渲染就是含 1 个场景的 job（`CreateRenderJobRequest.structure_room_ids` 过滤），天然不串行卡、不动 Celery/pipeline，无需 chord 扇出 + 供应商护栏这套架构。见 memory [[per-space-render-l4-gotchas]]。下方原扇出设计保留备查。
- 目标：`process_render_job` 拆为编排任务 + per-scene 渲染任务（chord 汇总）；job 心跳随场景任务完成更新（承接 OPT1-6 语义）；per-job 锁上移到编排层（承接 OPT1-5）；扇出后重复投递发生在 scene 层、job 锁保护不到——scene 任务以条件更新 `PENDING → RENDERING` 原子抢占并沿用 OPT1-5 的 lease 语义（claimed_at/lease_expires_at/claim_token/heartbeat_at——长 AI 调用期间心跳续租，防 watchdog 误重置引发重复付费），抢占失败直接退出、不调模型不写资产；watchdog 以租期与心跳共同判定，把超租期 RENDERING 场景重置回 PENDING 并补投，写资产/置终态校验 claim token（与 chord 对账合并为一个巡检任务）；供应商护栏（三轮修订）：per-provider/模型配置并发上限（Redis 信号量或专用队列并发数）、429/5xx 指数退避 + jitter（错误码落 RenderAttempt）、连续失败熔断，上限与阈值走 runtime_config——扇出后场景并发直打供应商，无护栏则 P95 与成本不可控；`acks_late` 取值与 lease 恢复策略一并定案——崩溃恢复靠 lease，不再单靠 job 过期；明确 chord 失败语义：result backend 配置、汇总超时、回调丢失兜底（编排侧对账任务收敛终态）、部分失败恢复；场景失败隔离与重试语义保持不变；提速目标为可测形式（2026-07-05 修订）——约定 worker 并发（≥ 场景数）与供应商并发额度内，整户时长趋近单场景时长。
- 涉及：`workers/tasks.py`、`domains/rendering/pipeline.py`（拆分）、`workers/celery_app.py`、`core/runtime_config.py`（供应商并发/退避/熔断配置）、集成测试。

### OPT2-6 彩平图预览异步化（问题 #13）

- 状态: 未开始
- 目标：彩平图生成从 HTTP 同步改为异步（202 + 轮询，或轻量 preview 任务模型）；**涉及 API 契约变更**——OpenAPI 导出、api-client 再生成、契约漂移检查、小程序调用与轮询改造需一并完成。
- 涉及：`domains/floorplans/router.py`、`colored_preview_service.py`、`workers/`、`packages/api-client`（再生成）、`apps/wechat-miniapp` 对应页面。

### OPT2-7 相机双机位择优（F5 余项）

- 状态: 未开始（范围收缩，2026-07-05：单机位内点已前移至阶段一 OPT1-12）
- 目标：可选项（默认关）：每房间双机位、质检得分择优；两个机位产出走阶段一 OPT1-13 的候选资产模型（candidate → selected/rejected，非覆盖），择优结果写 `selected_asset_id`；如启用，评测集补跑对比并评估成本翻倍的影响。
- 涉及：`domains/rendering/perspective.py`、`domains/rendering/pipeline.py`、单测。

### OPT2-8 跨房间风格一致性（F6）

- 状态: 未开始
- 目标：同一 job 内固定风格参数/种子（适配器参数支持时透传）——默认路径，与 OPT2-5 全并行扇出兼容；配置开关（默认关，2026-07-05 定案为 anchor 模式，不做"并行中首个成功"的竞态定义）：先渲染一个 anchor 房间，成功后以其产出图作为风格参考并行扇出其余房间（编辑模式多图输入）；开启时整户关键路径 = anchor + 并行批次，P95 验收按 OPT2-5 倍数 ×2 评估（建议值，评测定案）；anchor 参考图以 `role=style_ref` 进 `control_maps`（契约见 OPT2-4/方案 F3）；anchor 验证产生的多候选走 OPT1-13 候选资产模型；评测集增加"跨房间一致性"主观分项。
- 涉及：`integrations/ai_render/ali_multimodal.py`、`domains/rendering/pipeline.py`、`core/runtime_config.py`。

## 完成定义（M2 + M3 组成部分）

- [ ] OPT2-1~4 完成：控制图含家具体块，评测集产出"家具布局符合率"分项与 L3 对比分（M2）
- [ ] OPT2-5~8 完成：指定 worker 并发与供应商限流配置下，6 场景整户端到端 P95 ≤ 单场景 P95 × 1.5（建议初值，评测定案；anchor 模式开启时按 OPT2-8 调整倍数）；彩平图不再同步阻塞；场景崩溃恢复走 lease/watchdog 有集成测试（M3 组成部分）
- [ ] `cd apps/api && uv run pytest` 全量通过、`uv run ruff check .` 干净；OPT2-6 完成契约全链路同步（OpenAPI/client/小程序 typecheck）
- [ ] 本计划状态与实际进度一致；布局输出契约文档化（[阶段五·布局交互化](2026-07-04-ai-render-layout-interaction-plan.md)已确认纳入，OPT2-1~3 完成即解锁其启动条件）
