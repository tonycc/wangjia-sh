# 阶段 0：供应商能力 Spike 实施计划

> 任务编号：AI-RENDER-100（对应设计 §18「阶段 0：供应商能力 Spike」）
> 权威设计：[2026-07-24-ai-only-production-rendering-design.md](../specs/2026-07-24-ai-only-production-rendering-design.md)
> 状态：已完成（结论报告：[2026-07-24-task-ai-render-100-spike-report.md](2026-07-24-task-ai-render-100-spike-report.md)，**有条件 GO**）
> 本计划遵循 [AGENTS.md](../../../AGENTS.md) §3 任务级计划约定。

## 一、任务目标

在扩展生产契约和删除现有模型链前，用真实账号验证「至少一个国内可部署模型组合」能同时满足：

- 主渲染：`whitebox + semantic + style_ref` 三图输入，中文 prompt 下保持空间类型、门窗、核心家具、机位；
- 局部修复：bbox / mask 定点编辑，保护区域不漂移。

退出条件（设计 §18 阶段 0）：**至少一个主模型和一个局部修复模型组合**在最小评测集上通过结构、成本、时延、可用性门槛；否则暂停后续主链重构并重新评估输入组合或供应商。

## 二、前置条件（阻塞项）

**本 spike 是对真实付费供应商的调用，需要 API 密钥。** 经核查：

- `apps/api/.env` 无 dashscope/百炼 key（只有对象存储、管理端、配置加密主密钥）。
- 运行时渲染经管理端配置中心读 Fernet 加密密钥；本地 DB 是否已配置可用租户默认模型未知。

**必须先解决其一：**
1. 用户提供一个 DashScope/百炼 API key（写 `apps/api/.env`，不提交）；或
2. 确认本地 DB 已有可用租户默认模型，spike 经 `--use-default-model` 复用其加密密钥。

密钥不落库、不入库、不写日志；仅经 `scripts/run_spike.py --api-key-env` 从环境变量读取。

## 三、已确认的能力事实（来自官方文档，免密钥，作为 spike 假设基线）

| 能力 | wan2.7-image-pro | qwen-image-2.0-pro |
|---|---|---|
| 多图输入 | messages content 数组，顺序即图1/2/3，0–9 张 | 1–3 张 |
| bbox 定点编辑 | `parameters.bbox_list`（仅 pro/标准），每图≤2 框 | ❌ |
| mask 修复 | ❌ | ❌ |
| seed | ❌（仅 wan2.5-i2i 有） | ✅ `[0, 2^31-1]` |
| 中文 prompt | ✅ | ✅ |
| 端点 | 同步 `multimodal-generation/generation`；异步 `image-generation/generation` | 同步 `multimodal-generation/generation` |
| 尺寸 | `size=宽*高`，总像素 [768², 2048²]，比 [1:8, 8:1]；`1K`/`2K` 档 | 总像素 [512², 2048²] |

**关键张力（spike 必须裁决）**：wan2.7 有多图+bbox 但无 seed/mask；qwen-image 有 seed 但无 bbox/mask。**没有单一模型同时满足主渲染+局部修复全部能力。** 设计默认「主模型+局部修复模型」组合，spike 需判定：
- 组合 P1：wan2.7-image-pro 主渲染 + wan2.7 bbox 局部修复（接受无 seed、无 mask）；
- 组合 P2：qwen-image-2.0-pro 主渲染（有 seed）+ 探索局部修复替代（无 bbox，靠 prompt 或放弃定点）；
- 或重新评估输入组合。

## 四、涉及文件

| 动作 | 路径 | 说明 |
|---|---|---|
| 修改 | `apps/api/app/integrations/ai_render/base.py` | `AiRenderRequest` 增 `extra_edit_parameters: dict`（透传 bbox_list 等）；`AiRenderControlMap` role 注释扩 `whitebox/instance/style_ref` |
| 修改 | `apps/api/app/integrations/ai_render/ali_multimodal.py` | `_request_payload` 支持多 `control_maps` 按序拼 content（顺序=图1..N）；`parameters` 透传 `bbox_list`/`seed` |
| 修改 | `apps/api/app/integrations/ai_render/capabilities.py` | 能力矩阵扩字段 `supports_multi_image/supports_bbox_edit/supports_seed/max_control_images`，填 wan2.7/qwen 实测值 |
| 新建 | `apps/api/scripts/run_spike.py` | spike runner：加载夹具→构造三图→调真实适配器→存图+落 run.json（耗时/cost/status/尺寸） |
| 新建 | `apps/api/scripts/spike_lib.py` | 复用 `eval_lib` 的 storage/fixture，封装多图构造与判定记录 |
| 新建 | `apps/api/eval/spike_fixtures/` | 最小夹具：1 户型 1 空间 1 机位，生成 whitebox/semantic/style_ref 三图 + bbox 修复用例 |
| 新建 | `apps/api/tests/integrations/test_ali_multimodal_multiimage.py` | 适配器契约单测（mock httpx，验证多图 content 顺序、bbox_list 透传） |
| 新建 | `docs/superpowers/plans/2026-07-24-task-ai-render-100-spike-report.md` | spike 结论报告：能力矩阵实测值、结构/成本/时延、组合判定、GO/NO-GO |

## 五、开发步骤

### Task 0：基线与密钥确认（前置，阻塞）
- [x] 0.1 用户确认密钥来源（实际经 DB 配置中心租户 system_default 密钥）（前置条件 §二 之 1 或 2）。
- [x] 0.2 密钥写入 `apps/api/.env` 为 `DASHSCOPE_API_KEY=`（本地，不提交）；`git check-ignore apps/api/.env` 确认被忽略。
- [x] 0.3 用最小同步请求验证 key 可用（真实多图调用已 200）（一次 1K 文生图，记录 http status 非 401/403）。

### Task 1：适配器多图 + bbox 能力（TDD）
- [x] 1.1 写失败测试 `test_ali_multimodal_multiimage.py::test_multi_control_maps_ordered_content`：传 3 张 `control_maps`，断言 `_request_payload` 的 content 含 3 个 image 项且顺序与输入一致（图1=whitebox, 图2=semantic, 图3=style_ref）。
- [x] 1.2 运行 `uv run pytest tests/integrations/test_ali_multimodal_multiimage.py -v`，确认 FAIL。
- [x] 1.3 改 `ali_multimodal._request_payload`：当 `request.control_maps` 非空时按序追加 image 项（下载 bytes→base64 data URL），prompt 末尾 text 项引用图序。
- [x] 1.4 运行测试，确认 PASS。
- [x] 1.5 写失败测试 `test_bbox_list_passthrough`：`extra_edit_parameters={"bbox_list":[[],[x1,y1,x2,y2]]}` 时断言 parameters 含该键。
- [x] 1.6 实现 `AiRenderRequest.extra_edit_parameters` 透传到 `parameters`，确认 PASS。
- [x] 1.7 `uv run pytest tests/integrations && uv run ruff check app tests`。
- [x] 1.8 提交 `Add multi-image and bbox support to ali multimodal adapter`。

### Task 2：spike 夹具与 runner
- [x] 2.1 复用 `semantic_map.py`/`perspective.py` 生成 1 空间 1 机位的 whitebox、semantic 两图；style_ref 用一张已审核风格图（来自 design_assets 或夹具内置测试图）。
- [x] 2.2 `spike_lib.py`：构造 `AiRenderRequest`（三图 + 中文 prompt + 可见门窗/家具清单），封装计时与结果落盘。
- [x] 2.3 `run_spike.py`：`--cases multi-image|bbox-repair|seed|limits`，逐用例调用真实适配器，产物（输入图、输出图、run.json）写 `runs/spike-<ts>/`（git-ignore）。
- [x] 2.4 本地 dry-run：`--renderer fake` 验证 runner 框架可跑通（不付费）。

### Task 3：真实能力验证（付费，逐用例记录）
- [x] 3.1 **多图主渲染**（wan2.7-image-pro）：三图输入 + 中文 prompt，记录空间类型/门窗/家具/机位保持（人工目检 + 记录），跑 ≥3 次。
- [x] 3.2 **bbox 局部修复**（wan2.7-image-pro）：对主渲染图给 1 个 bbox，验证定点编辑生效且保护区域不漂移。
- [x] 3.3 **seed 行为**：wan2.7 传 seed（实测 HTTP 200 静默忽略，非报错）；qwen-image-2.0-pro 传 seed 验证可复现性（未做，列为阶段 A 可选）。
- [x] 3.4 **画幅与像素预算**：横/竖画幅、接近 2048² 上限与 16 对齐，记录实际返回尺寸与请求的偏差。
- [x] 3.5 **稳定性/成本/时延**：每用例记录 P50/P95、http 429/5xx、单次成本（usage 字段）。
- [ ] 3.6 （可选）**qwen-image 主渲染对照**：同夹具验证有 seed 的主渲染是否结构保持等价，作为组合 P2 证据。

### Task 4：能力矩阵回填与结论
- [x] 4.1 把 Task 3 实测值填入 `capabilities.py` 新字段。
- [x] 4.2 写 `test_capabilities.py` 断言 wan2.7/qwen 的能力声明（防回归）。
- [x] 4.3 撰写 spike 报告：能力矩阵、结构/成本/时延数据、组合 P1/P2 判定、**GO / NO-GO / 需重评估** 结论。
- [x] 4.4 `uv run pytest tests/integrations tests/test_capabilities.py && uv run ruff check app tests`。
- [x] 4.5 提交 `Record AI render stage-0 provider capability spike`。

## 六、验证方式

- 适配器改动：`uv run pytest tests/integrations/test_ali_multimodal_multiimage.py -v`、`uv run ruff check app tests`。
- spike 证据：`runs/spike-*/run.json` + 输出图 + spike 报告的能力矩阵实测表。
- 不改动生产渲染路径、DB schema、OpenAPI 契约；`run_eval.py` 现有行为不回归（`uv run pytest tests -k eval` 抽查）。

## 七、上下游影响

- **上游**：设计 §18 阶段 0 是阶段 A–D 的准入闸；本 spike 的 GO/NO-GO 决定是否进入阶段 A。
- **下游**：能力矩阵实测值是阶段 A「多图 ControlBundle + 能力协商 + preflight」的输入；组合判定决定主/局部修复模型选型。
- **偏差记录**：PBR/Blender/shadow 已在 `fa8491d` 提前删除（先于阶段 D），设计文档「阶段 0 不过则暂停重构」的前置性已被越过；本计划不改动该既成事实，但在 spike 报告中如实记录。
- **不触碰**：生产 `RenderPipeline`、Liblib 适配器（属阶段 D）、旧 Refiner、DB migration、OpenAPI。

## 八、风险与备注

- spike 产出图为一次性证据，不入库（`runs/` 已 git-ignore）。
- bbox_list 仅 wan2.7-image-pro/标准支持，spike 主用该型号；qwen-image 作 seed 对照。
- 若 wan2.7 三图结构保持不达标，spike 报告需给出「改输入组合（如 whitebox+style_ref 两图）或换供应商」的备选，而非强行 GO。
