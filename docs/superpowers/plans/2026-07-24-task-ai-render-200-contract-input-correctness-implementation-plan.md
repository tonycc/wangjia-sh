# 阶段 A：契约与输入正确性 实施计划

> 任务编号：AI-RENDER-200（对应设计 §18「阶段 A」）
> 权威设计：[2026-07-24-ai-only-production-rendering-design.md](../specs/2026-07-24-ai-only-production-rendering-design.md)
> 前置：阶段 0 spike（[结论报告](2026-07-24-task-ai-render-100-spike-report.md)，有条件 GO）已确认 `wan2.7-image-pro` 多图+bbox 可用、seed/mask 不可用、保护区非冻结。
> 状态：已完成（分支 feat/ai-render-stage-a-contract，12 个 commit；全量 1330 测试通过、ruff 全绿；在线默认模型已切 wan2.7-image-pro）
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
- [ ] A1.1 写 `tests/domains/rendering/test_error_codes.py`：断言 input_/capability_/provider_/quality_ 分组常量存在、旧码→新码映射正确（structure_room_missing→input_structure_room_missing 等）。
- [ ] A1.2 运行确认 FAIL。
- [ ] A1.3 新建 `error_codes.py`：分组常量 + `to_grouped_code(old)` 映射。
- [ ] A1.4 运行确认 PASS。
- [ ] A1.5 提交 `Add grouped render failure codes module`。

### Task A2：尺寸契约对象
- [ ] A2.1 写 `test_size_contract.py`：给定模型 image_size 与控制图长边，断言 logical_viewport/provider_input/requested_output/resize_policy 推导（含 16 对齐、宽高比一致、非方图）。
- [ ] A2.2 FAIL。
- [ ] A2.3 新建 `size_contract.py`：`SizeContract` 值对象 + `from_model_size(image_size, long_edge)`。
- [ ] A2.4 PASS。
- [ ] A2.5 提交 `Add render size contract`。

### Task A3：窗语义配色修正（spike 发现）
- [ ] A3.1 写 `test_semantic_map_window_palette.py`：断言窗色 ≠ 家具/挂画候选色、与门色可区分。
- [ ] A3.2 FAIL（现窗色与挂画接近）。
- [ ] A3.3 改 `semantic_map.py` PALETTE 窗色 + prompt 图例说明。
- [ ] A3.4 PASS。
- [ ] A3.5 提交 `Fix semantic map window palette distinct from decor`。

### Task A4：ControlBundle 契约与构建器
- [ ] A4.1 写 `test_control_bundle.py`：同源生成 whitebox/semantic，断言 role 真实（whitebox/semantic 非 lineart）、content_hash 稳定、bundle_hash 随内容变。
- [ ] A4.2 FAIL。
- [ ] A4.3 新建 `control_bundle.py`：`ControlMap`（role/delivery/content_hash/width/height/object_path）+ `ControlBundle`（schema_version/scene_spec_hash/camera_hash/layout_hash/output_size/control_maps/bundle_hash）+ 构建器（复用 semantic_map 光栅器）。
- [ ] A4.4 PASS。
- [ ] A4.5 提交 `Add ControlBundle contract and builder`。

### Task A5：家具实例图（同源光栅器扩展）
- [ ] A5.1 写 `test_instance_map.py`：2 件家具，断言各自稳定唯一 ID 色、bbox 正确、遮挡率计算。
- [ ] A5.2 FAIL。
- [ ] A5.3 新建 `instance_map.py`：复用 semantic_map 相机/z-buffer，逐实例 ID 色光栅化 + bbox/可见像素/遮挡率。
- [ ] A5.4 PASS。
- [ ] A5.5 提交 `Add furniture instance map renderer`。

### Task A6：preflight 确定性校验模块
- [ ] A6.1 写 `test_preflight.py`：结构无效/相机越界/控制图尺寸与输出宽高比不一致/协议不支持 role 各产出正确 input_*/capability_* 码。
- [ ] A6.2 FAIL。
- [ ] A6.3 新建 `preflight.py`：复用 structure_validation + capabilities，逐项校验返回错误码。
- [ ] A6.4 PASS。
- [ ] A6.5 提交 `Add deterministic render preflight`。

### Task A7：输入冻结扩展（service + migration）
- [ ] A7.1 写 `test_service_freeze_config.py`：create_render_job 后 job 冻结模型配置快照/render_mode/control_map_style/质量版本/尺寸契约。
- [ ] A7.2 FAIL。
- [ ] A7.3 改 `service.create_render_job` 冻结上述（写 `renderer_config_snapshot_json` 等已预埋列；质量版本/尺寸契约若需新列走 migration）。
- [ ] A7.4 `uv run alembic upgrade head` + PASS。
- [ ] A7.5 提交 `Freeze model and quality config at render job creation`。

### Task A8：pipeline 从冻结 snapshot 读输入 + 接 ControlBundle/preflight
- [ ] A8.1 写 `test_pipeline_frozen_input.py`：pipeline 不再重解布局（mock 证明用 snapshot 布局）、role 真实、preflight 失败不调模型。
- [ ] A8.2 FAIL。
- [ ] A8.3 改 `pipeline._render_scenes`：从 `scene_spec_snapshot_id` 经 `load_spec` 读布局/机位；用 ControlBundle 替换单图分支；调 preflight，失败以 input_*/capability_* 落 scene。
- [ ] A8.4 PASS + 相关 rendering 测试全绿。
- [ ] A8.5 提交 `Consume frozen SceneSpec and ControlBundle in render pipeline`。

### Task A9：worker 装配读冻结配置
- [ ] A9.1 写 `test_worker_frozen_config.py`：worker 优先用 job 冻结的模型/质量配置，缺失才回退运行时。
- [ ] A9.2 FAIL。
- [ ] A9.3 改 `tasks.py` 装配逻辑。
- [ ] A9.4 PASS。
- [ ] A9.5 提交 `Read frozen render config in worker`。

### Task A9b：在线默认模型切到 wan2.7（已确认决策）
- [ ] A9b.1 管理端/种子把租户默认主模型从 Liblib ultra 切到 `wan2.7-image-pro`（DB 配置中心，非代码默认值）。
- [ ] A9b.2 验证 worker 取到的默认模型为 wan2.7、多图 ControlBundle 被其消费、preflight 不拒绝。
- [ ] A9b.3 提交配置/种子变更（若有代码侧）。

### Task A10：同源性与固定夹具验收（退出条件）
- [ ] A10.1 写 `test_control_bundle_provenance.py`：whitebox/semantic/instance 同 SceneSpec/相机/z-buffer/输出尺寸，hash 不一致时 preflight 失败。
- [ ] A10.2 PASS。
- [ ] A10.3 全量 `uv run pytest tests/domains/rendering tests/integrations` + `uv run ruff check app tests scripts`。
- [ ] A10.4 真实链 smoke：本地起 worker 跑 1 空间，验证 role 正确、可追溯（记录证据）。
- [ ] A10.5 提交 + 更新本计划状态、主计划链接。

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
