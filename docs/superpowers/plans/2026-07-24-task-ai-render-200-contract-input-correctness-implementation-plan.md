# 阶段 A：契约与输入正确性 实施计划

> 任务编号：AI-RENDER-200（对应设计 §18「阶段 A」）
> 权威设计：[2026-07-24-ai-only-production-rendering-design.md](../specs/2026-07-24-ai-only-production-rendering-design.md)
> 前置：阶段 0 spike（[结论报告](2026-07-24-task-ai-render-100-spike-report.md)，有条件 GO）已确认 `wan2.7-image-pro` 多图+bbox 可用、seed/mask 不可用、保护区非冻结。
> 状态：已完成（分支 feat/ai-render-stage-a-contract，最新进度以 `git log main..HEAD` 为准；全量测试通过、ruff 全绿；在线默认模型已切 wan2.7-image-pro；经三轮外部复审修复快照 fail-closed/机位建单 422/校验器统一/hash 口径/worker 快照守卫/quality_only 过滤）
> 本计划遵循 [AGENTS.md](../../../AGENTS.md) §3/§13 任务级计划约定。

## 一、任务目标

让 AI 主渲染链的输入**可冻结、可校验、可追溯**：任务创建时冻结 SceneSpec/布局/机位/风格/模型配置/质量配置/尺寸契约；pipeline 从冻结 snapshot 读输入（不再运行时重解布局/重取模型）；控制图按真实 role 走多图 ControlBundle；preflight 在调模型前拦截输入/能力错误。

退出条件（设计 §18 阶段 A）：错误控制图不能进入供应商；所有调用可追溯到冻结输入；现有软光栅器通过同源性、遮挡、实例 ID 和固定夹具验收。达到后立即删除 Blender 残留（若还有），不等阶段 D。

## 二、现状与落点（来自只读调研）

- SceneSpecSnapshot 冻结链已建成（`scenes/freezing.py` → `builder.py` → `canonical.py` → `SceneSpecSnapshotService`，insert-only），但 **渲染主链不消费**：`pipeline._render_scenes` 运行时重建 SpatialModel（`pipeline.py:173`）、重解布局（`pipeline.py:202-218`）、重读覆盖。
- 控制图单图三分支（`pipeline.py:222-246`：wireframe/solid/semantic），上传后构造唯一 `AiRenderControlMap`，**role 硬编码 `lineart`**（`pipeline.py:266`）。
- 好列已预埋无 writer：`RenderJob.renderer_config_snapshot_json`、`RenderAttempt.input_hash/renderer_config_hash/output_manifest_hash`、`RenderAsset.render_input_hash/renderer_config_hash`（migration 260721）。
- 模型/风格/模式 worker 运行时现取（`tasks.py:225-262`），job 创建后不冻结。
- 无质量配置版本概念（`BasicQualityChecker` 阈值是 settings+类常量）；无 logical_viewport/provider_input/requested_output 尺寸契约（仅 `control_canvas_for_image_size` 单点画布）。
- 错误码无前缀分组：结构类 `structure_*`、provider 泄露异常类名、质检裸码；`capability_*` 不存在。

## 三、范围与不在范围

**在范围**（阶段 A 只做输入正确性，不做结构质量闭环——那是 B1/B2）：
1. 输入冻结扩展：模型配置快照、render_mode/control_map_style/furniture_control_style、质量配置版本、尺寸契约随 job 冻结。
2. pipeline 改从冻结 SceneSpecSnapshot 读布局/机位/风格（不再运行时重解）。
3. ControlBundle 多图构建器（whitebox/semantic/instance 同源，真实 role，content hash，bundle_hash）。
4. 分辨率/重采样契约对象（logical_viewport/provider_input/requested_output/resize_policy）。
5. preflight 确定性校验模块（结构/相机/布局/控制图尺寸/模型能力），产出 `input_*`/`capability_*` 码。
6. 错误码分组迁移（`input_*`/`capability_*`/`provider_*`/`quality_*`），含前端/配额消费方兼容映射。
7. 窗语义修正（spike 发现：semantic 窗色块被误渲染为挂画）。

**不在范围**（明确排除，避免范围蔓延）：
- Q3 结构语义报告、VLM、评测集（B1/B2）。
- bbox/mask 局部修复、重试矩阵（阶段 C）。
- 删除 Liblib/旧 Refiner/PBR 残留（阶段 D；Liblib 现仍是在线主模型，不能在本阶段动）。
- 风格资产 style_ref 绑定（设计 §7.3.4，随阶段 A 但单列为后续任务，本计划用占位）。
- OpenAPI 破坏性变更若无必要不引入；新增冻结字段若需落库走正常 migration。

## 四、涉及文件

| 动作 | 路径 | 说明 |
|---|---|---|
| 新建 | `app/domains/rendering/control_bundle.py` | ControlBundle 契约 + 构建器：多图 role/content_hash/bundle_hash |
| 新建 | `app/domains/rendering/size_contract.py` | 尺寸契约：logical_viewport/provider_input/requested_output/resize_policy |
| 新建 | `app/domains/rendering/preflight.py` | 确定性 preflight，产出 input_*/capability_* 码 |
| 新建 | `app/domains/rendering/error_codes.py` | 错误码分组常量与旧码映射 |
| 新建 | `app/domains/rendering/instance_map.py` | 家具实例图（逐实例 ID 色 + bbox/可见像素/遮挡率） |
| 修改 | `app/domains/rendering/pipeline.py` | 从冻结 snapshot 读输入；用 ControlBundle 替换单图分支；接 preflight |
| 修改 | `app/domains/rendering/service.py` | create_render_job 冻结模型配置/质量版本/尺寸契约 |
| 修改 | `app/domains/rendering/semantic_map.py` | 窗语义配色修正（与挂画/家具色块拉开） |
| 修改 | `app/domains/rendering/quality.py` | 质量配置版本化（阈值快照） |
| 修改 | `app/workers/tasks.py` | 优先读 job 冻结配置，缺失时回退运行时 |
| 修改 | `app/db/models.py` + migration | 质量配置版本、尺寸契约落点（复用已预埋 hash 列） |
| 测试 | `tests/domains/rendering/test_control_bundle.py` `test_preflight.py` `test_size_contract.py` `test_instance_map.py` | 新模块单测 |

## 五、开发步骤（每 Task 独立可验证，TDD）

### Task A1：错误码分组模块（先行，后续 Task 依赖）
- [x] A1.1 写 `tests/domains/rendering/test_error_codes.py`：断言 input_/capability_/provider_/quality_ 分组常量存在、旧码→新码映射正确（structure_room_missing→input_structure_room_missing 等）。
- [x] A1.2 运行确认 FAIL。
- [x] A1.3 新建 `error_codes.py`：分组常量 + `to_grouped_code(old)` 映射。
- [x] A1.4 运行确认 PASS。
- [x] A1.5 提交 `Add grouped render failure codes module`。

### Task A2：尺寸契约对象
- [x] A2.1 写 `test_size_contract.py`：给定模型 image_size 与控制图长边，断言 logical_viewport/provider_input/requested_output/resize_policy 推导（含 16 对齐、宽高比一致、非方图）。
- [x] A2.2 FAIL。
- [x] A2.3 新建 `size_contract.py`：`SizeContract` 值对象 + `from_model_size(image_size, long_edge)`。
- [x] A2.4 PASS。
- [x] A2.5 提交 `Add render size contract`。

### Task A3：窗语义配色修正（spike 发现）
- [x] A3.1 写 `test_semantic_map_window_palette.py`：断言窗色 ≠ 家具/挂画候选色、与门色可区分。
- [x] A3.2 FAIL（现窗色与挂画接近）。
- [x] A3.3 改 `semantic_map.py` PALETTE 窗色 + prompt 图例说明。
- [x] A3.4 PASS。
- [x] A3.5 提交 `Fix semantic map window palette distinct from decor`。

### Task A4：ControlBundle 契约与构建器
- [x] A4.1 写 `test_control_bundle.py`：同源生成 whitebox/semantic，断言 role 真实（whitebox/semantic 非 lineart）、content_hash 稳定、bundle_hash 随内容变。
- [x] A4.2 FAIL。
- [x] A4.3 新建 `control_bundle.py`：`ControlMap`（role/delivery/content_hash/width/height/object_path）+ `ControlBundle`（schema_version/scene_spec_hash/camera_hash/layout_hash/output_size/control_maps/bundle_hash）+ 构建器（复用 semantic_map 光栅器）。
- [x] A4.4 PASS。
- [x] A4.5 提交 `Add ControlBundle contract and builder`。

### Task A5：家具实例图（同源光栅器扩展）
- [x] A5.1 写 `test_instance_map.py`：2 件家具，断言各自稳定唯一 ID 色、bbox 正确、遮挡率计算。
- [x] A5.2 FAIL。
- [x] A5.3 新建 `instance_map.py`：复用 semantic_map 相机/z-buffer，逐实例 ID 色光栅化 + bbox/可见像素/遮挡率。
- [x] A5.4 PASS。
- [x] A5.5 提交 `Add furniture instance map renderer`。

### Task A6：preflight 确定性校验模块
- [x] A6.1 写 `test_preflight.py`：结构无效/相机越界/控制图尺寸与输出宽高比不一致/协议不支持 role 各产出正确 input_*/capability_* 码。
- [x] A6.2 FAIL。
- [x] A6.3 新建 `preflight.py`：复用 structure_validation + capabilities，逐项校验返回错误码。
- [x] A6.4 PASS。
- [x] A6.5 提交 `Add deterministic render preflight`。

### Task A7：输入冻结扩展（service + migration）
- [x] A7.1 写 `test_service_freeze_config.py`：create_render_job 后 job 冻结模型配置快照/render_mode/control_map_style/质量版本/尺寸契约。
- [x] A7.2 FAIL。
- [x] A7.3 改 `service.create_render_job` 冻结上述（写 `renderer_config_snapshot_json` 等已预埋列；质量版本/尺寸契约若需新列走 migration）。
- [x] A7.4 `uv run alembic upgrade head` + PASS。
- [x] A7.5 提交 `Freeze model and quality config at render job creation`。

### Task A8：pipeline 从冻结 snapshot 读输入 + 接 ControlBundle/preflight
- [x] A8.1 写 `test_pipeline_frozen_input.py`：pipeline 不再重解布局（mock 证明用 snapshot 布局）、role 真实、preflight 失败不调模型。
- [x] A8.2 FAIL。
- [x] A8.3 改 `pipeline._render_scenes`：从 `scene_spec_snapshot_id` 经 `load_spec` 读布局/机位；用 ControlBundle 替换单图分支；调 preflight，失败以 input_*/capability_* 落 scene。
- [x] A8.4 PASS + 相关 rendering 测试全绿。
- [x] A8.5 提交 `Consume frozen SceneSpec and ControlBundle in render pipeline`。

### Task A9：worker 装配读冻结配置
- [x] A9.1 写 `test_worker_frozen_config.py`：worker 优先用 job 冻结的模型/质量配置，缺失才回退运行时。
- [x] A9.2 FAIL。
- [x] A9.3 改 `tasks.py` 装配逻辑。
- [x] A9.4 PASS。
- [x] A9.5 提交 `Read frozen render config in worker`。

### Task A9b：在线默认模型切到 wan2.7（已确认决策）
- [x] A9b.1 管理端/种子把租户默认主模型从 Liblib ultra 切到 `wan2.7-image-pro`（DB 配置中心，非代码默认值）。
- [x] A9b.2 验证 worker 取到的默认模型为 wan2.7、多图 ControlBundle 被其消费、preflight 不拒绝。
- [x] A9b.3 提交配置/种子变更（若有代码侧）。

### Task A10：同源性与固定夹具验收（退出条件）
- [x] A10.1 写 `test_control_bundle_provenance.py`：whitebox/semantic/instance 同 SceneSpec/相机/z-buffer/输出尺寸，hash 不一致时 preflight 失败。
- [x] A10.2 PASS。
- [x] A10.3 全量 `uv run pytest tests/domains/rendering tests/integrations` + `uv run ruff check app tests scripts`。
- [x] A10.4 真实链 smoke：本地起 worker 跑 1 空间，验证 role 正确、可追溯（记录证据）。
- [x] A10.5 提交 + 更新本计划状态、主计划链接。

## 六、验证方式

- 每 Task：`uv run pytest <对应测试文件> -v`。
- 阶段末：`uv run pytest tests/domains/rendering tests/integrations -q`、`uv run ruff check app tests scripts`、`uv run alembic upgrade head`。
- DB 变更：model + migration 成对，说明兼容性（新增可空列，不破坏现有）。
- 真实链：本地 `npm run start:local` 起 worker 跑 1 空间真机/仿真验证。

## 七、上下游影响

- **上游**：阶段 0 能力矩阵（wan2.7 多图+bbox、无 seed/mask）是 ControlBundle role 与 preflight 能力校验的输入。
- **下游**：阶段 B1 的质量报告复用 preflight 错误码与 ControlBundle provenance；阶段 C 的局部修复用 instance_map 的 bbox。
- **契约**：若 create_render_job 响应或冻结字段进 OpenAPI，需导出 + 重生成 api-client + 漂移检查 + 前端 typecheck。
- **不触碰**：Liblib 在线主链、旧 Refiner（仍是在线路径，阶段 D 才删）、Q3/VLM、局部修复逻辑。

## 八、风险与备注

- **Liblib 仍是在线默认模型**：本阶段不改在线渲染结果，只改输入来源与契约；Liblib 单图协议与多图 ControlBundle 并存期间，preflight 须按 capabilities 正确拒绝 Liblib 消费多图（capability_*），避免错配进供应商。
- **failure_code 已被配额冲正/前端消费**：错误码分组迁移需保留旧码→新码兼容映射，不破坏现有消费方。
- **pipeline 改读冻结布局**是行为变更：需确保冻结时布局与运行时求解一致（同 `solve_room_layout` 路径），避免"冻结后家具位置变了"。
- 范围控制：本阶段不做任何 Q3/语义质量判断，不引入 VLM。

## 九、外部审核与修复（2026-07-25）

阶段 A 完成后经一轮外部审核（7 条发现）。经对抗性核查逐条验证：

- **真 P1（已修，commit `8c218d2`）**：#3 快照存在但损坏时回退运行时重解 → 改为硬失败 `input_snapshot_invalid`（区分"无快照→回退"与"有快照损坏→硬失败"，含 CLEAN_CONTEXT 直读提交态、首渲豁免边界）；#2 单图降级时 attempt.input_hash 写完整 bundle hash → 改为写实发子集 hash，签名失败场景显式失败（`input_control_map_failed`）而非留假痕。
- **审核误读（REFUTED）**：#1 实例图未接 pipeline——设计 §7.2 instance 是 `quality_only` 不发主模型、接线属阶段 C；#4 相机不查房间区域——pipeline 已在 preflight 前以 `input_camera_invalid` 拦截非法机位（含越出房间）。
- **后续阶段备忘（P2）**：#5 endpoint/能力矩阵未冻结（protocol/model/params 已冻结）；#6 provenance 预埋字段无 writer（依赖 B/C 产物）；#7 嵌套参数需纵深过滤。

验证：全量 1340 测试通过、ruff 全绿。在线默认模型已切 `wan2.7-image-pro`（DB 操作）；真实链 smoke 经 `scripts/run_spike.py --use-default-model` 验证多图渲染成功（证据 `apps/api/runs/spike-a9b-default/`，git-ignore）。

## 十、增量复审与第二轮修复（2026-07-25）

增量复审确认首轮修复有效（签名失败前置、单图 hash 方向正确），并发现 3 个残留问题，全部修复（commit `1be50cf`）：

- **#1 快照 fail-closed 两个缺口**：(a) 首渲+快照行缺失仍回退运行时；(b) `{}`/字符串/列表等非 dict `size_contract` 静默回退 runtime-derived。修复：边界收紧为"只看字段是否 NULL"——非 NULL 但任何读取/schema 校验失败一律 `input_snapshot_invalid`，删除全部豁免；NULL 才回退。`{}` falsy 缺口（`bool` 改 `is not None`）一并堵死。
- **#2 房间外机位静默替换**：`check_camera` 原 `del room` 不查房间，有限但房间外机位被 `camera_for_room` 静默换成启发式机位（复审实测 eye(-500,-500)→(3625,375)）。修复：`check_camera` 用现成 `point_in_polygon`（与 `camera_for_room` 同一函数，零口径漂移）校验 eye/target 在房间多边形内，房间外机位 `input_camera_invalid` 硬失败；pipeline 传 target_room。注：首轮我把相机问题判为 REFUTED 是错的，增量复审驳回成立。
- **#3 bytes 路径 input_hash 口径不统一**：同一张实发白模，URL 投递写子集 bundle hash、bytes 投递只写 whitebox content_hash。修复：统一用 `_derive_bundle_hash` 对实发子集计算，bytes 与 URL 同输入同 hash，并补齐 scene_spec/camera/layout/output_size 上下文。

复审撤回原"4 个 P1"，确认实例图（#1）和签名/单图修复有效，#5~#7 作为阶段 B/C 备忘。遗留（非阻塞）：eye-target 间距 <300mm 的机位仍会被静默换（`_MIN_OVERRIDE_SEPARATION_MM` 未纳入 check_camera），如需"任何 override 改道必须显式失败"可作后续跟进。验证：渲染域+worker 299 测试通过、ruff 全绿。

## 十一、第三轮复审与修复（2026-07-25）

第三轮复审发现 4 个问题，全部修复（commit `e48e33d`）：

- **#1（P1）真实建单路径静默替换非法用户机位**：这是前两轮看漏的一层——`scenes/builder.py` 在冻结时对非法 override（房间外或间距<300mm）设 `used_override=False`，直接冻结系统默认机位，worker 收到的是合法默认机位，看不到原始非法值。修复：机位校验抽成统一事实源 `perspective.validate_user_camera_xy`（有限+房间内+间距≥300mm），建单闸（freezing）/builder/preflight/perspective 四处共用；非法机位在建单冻结前返回 422（不建 job、不扣配额），不再让 Builder 静默转默认。HTTP 层实测：房外/间距 141mm/字面间距 100mm 案例均 422，合法机位 201。
- **#2（P2）worker 快照非 dict 时 Celery 异常落非终态**：修复 `_usable_frozen_renderer_config`——非 dict 或 version≠v1 → 记事件回退运行时，不崩溃。
- **#3（P2）quality_only 控制图未来会被误发主模型**：pipeline 上传留档全量，但只有 `DELIVERY_MODEL_INPUT` 的图进供应商请求（为阶段 C 接 instance 图预备）。
- **#4（P3）计划 commit 数**：状态行不再写死 commit 数（会随每次提交过期），改为以 `git log main..HEAD` 为准。

第三轮复审确认前两轮的快照 fail-closed 和 hash 统一修复有效。验证：全量 1364 测试通过、ruff 全绿。

## 十二、第四轮复审与修复（2026-07-25）

第四轮复审发现 1 个 P1：第三轮引入的 worker 快照守卫与 pipeline 策略不一致——worker 对非法/不支持版本快照"回退运行时"，pipeline 对非空 size_contract"硬失败"，导致字段完整的 v0 快照被混用（worker 用当前默认模型 + pipeline 接受旧 size_contract + 供应商被调用）。修复（commit `84e54ae`）：统一为三态边界——`renderer_config_snapshot_json` 为 NULL→回退运行时；合法 v1→冻结；非空但非法（非dict/version≠v1/内容损坏）→硬失败 `input_snapshot_invalid`，不得构建运行时 renderer。worker 侧 invalid 时直出终结（不构建 renderer），pipeline `_size_contract_for_job` 加 version 校验作独立兜底。补了 worker+真实 pipeline 联合测试（不 mock RenderPipeline 类，证明 v0 完整快照+不同当前默认模型下当前 renderer 未构建、供应商零调用、场景明确失败）——这是审核指出的前序测试盲区（此前 harness 替换了真实 pipeline）。评审在 BASE/HEAD 分别实测确认混用复现与堵死。验证：全量 1368 测试通过、ruff 全绿。

## 十三、第五轮复审与修复（2026-07-25）

第五轮复审发现 2 个"异常时未收敛到终态"问题，全部修复（commit `d031305`）：

- **#1（P1）v1 快照主模型缺失时 job 停留非终态**：快照过版本校验后 `build_renderer_from_frozen_snapshot` 在模型缺失/被删时抛 RuntimeError，worker 外层只记录+重抛，Celery 无自动重试 → job 停留 QUEUED/RENDERING。修复：冻结 renderer 重建失败时收敛（真实 claim/finalize）scene 到 `input_snapshot_invalid`、job 落 FAILED 终态、不重抛。同族的无冻结分支"未配置默认模型"悬死缺陷一并修复。
- **#2（P2）非法快照收敛产生"终态 job + RENDERING 悬挂 scene"**：`_fail_pending_scenes_for_invalid_snapshot` 只处理 PENDING 就落 job 终态。修复：泛化为 `_converge_invalid_snapshot_scenes`——活跃租约 RENDERING 绝不抢占（fencing 完好）且 job 不落终态（等其自行收尾或 watchdog 回收后下轮收敛）；过期租约原子抢占收敛。核心不变式"job 落终态时绝无活跃 RENDERING 场景"成立。

评审用 BASE 对照实测坐实原缺陷、确认 HEAD 消除，fencing 完好。验证：渲染域+worker 314 测试通过、ruff 全绿。

## 十四、第六轮复审与修复（2026-07-25）

第六轮复审发现 3 个"抢占/收敛遗漏一致性步骤"问题，全部修复（commit `b3cf9ec`）：

- **#1（P1）renderer 重建只捕获 RuntimeError**：清除 API Key（`AiModelSecretMissingError`）/非法协议端点（`ValueError`）等确定性配置错误仍悬挂。修复：定义 `_DETERMINISTIC_RENDERER_CONFIG_ERRORS = (RuntimeError, AiModelSecretMissingError, ValueError)` 统一收敛（scene→input_snapshot_invalid、job→FAILED、不重抛）；基础设施异常（DB/存储/意外 bug）保留重抛，边界不一刀切。
- **#2（P1）抢占过期 scene 遗漏 RenderAttempt fencing**：未把遗留 RUNNING attempt 更新为 INTERRUPTED，可能形成"FAILED scene + SUCCEEDED attempt"。修复：抽公共 `attempt_fencing.interrupt_running_attempts`（watchdog 与 worker 抢占共用，避免漂移），抢占后同步置 INTERRUPTED。
- **#3（P2）收敛函数无法修复"scene 已终态、job 未终态"**：`finalized==0` noop 早退。修复：删除 noop，按 DB 全部 scene 状态幂等汇总（与 `_summarize_job` 同口径），重入可修复悬挂。

评审用真实 Postgres 实测 6 场景确认边界清晰、fencing 共用、幂等正确。验证：渲染域+worker+attempt 329 测试通过、ruff 全绿。

## 十五、第七/八轮复审与收敛不变量收口（2026-07-25）

第七轮（commit `68293b2`）：抢占与 attempt fencing 改同事务原子；`_DETERMINISTIC_RENDERER_CONFIG_ERRORS` 从内置异常大类收窄为明确的 `RendererConfigError`（工厂显式包装，避免误伤 secret_crypto 系统配置错误）；全成功落 SUCCEEDED。

第八轮（commit `397806b`）：工厂数字参数（timeout/poll_interval）与 URL 校验包装为 `RendererConfigError`（自由字典参数非法不再悬挂）；管理端 test-generation 捕获 `RendererConfigError`（缺密钥不再 500）；全成功时 `failure_summary=None`（与 `_summarize_job` 同口径，不写 "0 个场景渲染失败"）。

经八轮复审，异常收敛路径的不变量已收口为单一事实源规格：[2026-07-25-render-convergence-invariants.md](../specs/2026-07-25-render-convergence-invariants.md)（异常分类矩阵、快照三态、scene 收敛、job 终态判定、调用方一致性、改动前自查清单）。后续改动收敛路径必须先核对该规格。验证：相关测试全过、ruff 全绿。
