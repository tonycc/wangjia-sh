# 任务级实施计划：OPT1-11 编辑模式调用 + 最小能力矩阵

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——代码收口,全量 854 tests passed + ruff 干净;**阶段一 14 项代码全收口**;spike/选型/AB 为运营动作
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：方案 S3（编辑模式）+ F3 最小版（能力矩阵）；M1b / 阶段一最后一项
- 非目标：多图输入/depth/style_ref/strength（OPT2-4）；spike 实际执行与选型（运营动作，需凭据与真实调用）；编辑模式设为默认（AB 后运营）

## 现状事实（已核对代码）

- **四轮红线：不写死型号**——阿里编辑系模型代际快速演进（官方推荐已至 wan2.7/qwen-image-2.0-pro 代际），任何硬编码型号在实施时即过时。能力发现（spike）探明清单/行为，**选型经 AiModelConfig 配置**，代码只提供机制。
- **ali 适配器的消息形状已是编辑模型输入形状**（image+text content）——qwen 系编辑模型走同一 multimodal-generation 消息式调用。"edit 分支"的真实缺口不是端点，而是：(a) **参数透传**——`_request_payload` 手工构造 `{size, n, negative_prompt}` 三键，`prompt_extend`/`seed`/`watermark` 等编辑关键参数无通道；(b) **prompt 措辞**——现有控制图句是"参考图"口吻，编辑模型需要"将此图重绘"的指令式口吻。
- **seed 悬空待接**（OPT1-13 遗留）：`AiRenderResult.seed`/`RenderAttempt.seed` 字段就位恒 null，注明"OPT1-11 能力发现后接"——供应商响应不回显 seed，但**请求侧配置的 seed 是已知的**，适配器回显请求 seed 即闭环。
- **能力矩阵挂点现成**：ai_models `create_model`/`update_model` 有校验模式先例（协议/端点匹配抛 `UnsafeOutboundUrlError`）+ 类型化 errors 模块;`AiRenderControlMap`（base.py）现仅 name/url/content_type/size_bytes,`control_maps` 列表在活跃路径未使用（live 传输走 `control_image_bytes` 单图）。
- **AB 机制现成**（OPT1-9/10）：`run_eval_batch` 直构 pipeline + CLI 透传 + run.json 记录——加 `--render-mode` 即得"编辑 vs 参考图"AB。
- prompt.build 已有 `has_control_image` 分支（两种家具句），加 `render_mode` 切措辞是同型扩展。
- 后台另有会话在修 feature-flags PATCH bug（task_8e32c1c5）——本任务不触碰 admin/router.py 的 feature-flags 段，无冲突面。

## 设计定案

### A. 机制先行，型号后配（执行定级）

代码交付三件机制：**参数透传 + prompt 模式切换 + 能力矩阵拦截**；spike 脚本探明"哪个型号、什么参数"，探明后运营经 AiModelConfig 配置（model_id + parameters_json），零代码变更接入新型号。这是"不预设型号"红线的工程形态。

### B. ali 适配器：通用参数透传 + seed 回显

- `AliMultimodalRenderAdapter` 增 `extra_parameters: dict`（构造参数,factory 从 `parameters_json.extra_parameters` 提取,默认 {}）:`_request_payload` 将其**合并入 parameters**（size/n/negative_prompt 之后,同键以 extra 为准——spike 需要覆盖 size 语义的自由度）。`prompt_extend=false`/`seed`/`watermark` 由此通道下发。
- **seed 回显闭环**：extra_parameters 含 `seed` 时,`AiRenderResult.seed` 回填该值（请求侧已知,无需响应回显）→ pipeline 既有逻辑写入 `RenderAttempt.seed`,OPT1-13 遗留自动闭合。
- openai 适配器不动（stage 计划只点名 ali;openai 参数面固定）。

### C. prompt 编辑措辞（`render_mode: "reference" | "edit"`）

- `prompt.build(render_mode="reference")` 新参数:`has_control_image` 时——reference 维持现句（"严格保持参考图中的墙体…"）;edit 切换为指令式重绘口吻（"这张图是房间的结构参考图。请将其重绘为写实的室内设计效果图,严格保持墙体、门、窗的位置与房间结构不变"+ 家具句拼接）。
- pipeline 增 `render_mode: str = "reference"` 参数传给 prompt;worker 从模型配置 `parameters_json.get("render_mode", "reference")` 读取（复用 build_model_snapshot 已取的 params,不加第三次查询）。**参考图模式保留为配置回退**——render_mode 是 per-model 配置,改配置即回退。

### D. 最小能力矩阵（方案 F3 最小版,新模块 `integrations/ai_render/capabilities.py`）

- `ProtocolCapabilities(roles: frozenset[str], supports_edit: bool, max_control_images: int)`;
  `CAPABILITIES = {"openai_images": ({lineart, semantic}, edit=True, 1), "ali_multimodal": ({lineart, semantic}, edit=True, 1)}`——现两协议均可消费单张结构图并支持编辑式调用;矩阵的价值在**拦截未来错配**与给 OPT2-4 留扩展位（depth/style_ref/多图/strength 届时加维度）。
- **配置时拦截**（挂 ai_models `create_model`/`update_model`,新错误 `AiModelCapabilityError` → 路由 422）：`parameters_json.render_mode == "edit"` 而协议 `supports_edit=False` → 拒绝;`parameters_json.control_map_role` 声明了协议不支持的 role → 拒绝;未知协议由 factory 既有校验兜底。测试经 monkeypatch 矩阵注入"不支持 edit 的协议"验证拦截路径。
- `AiRenderControlMap` 补 `role: str = "lineart"`（声明层字段;live 传输仍 `control_image_bytes` 单图,`control_maps` 列表 OPT2-4 多图时启用——范围定级记录）。
- 租户级 `render_control_map_style` PATCH 不加矩阵门（现两协议全支持两 role,加门需跨域查默认模型,留到出现 role 受限协议时——缺口记录）。

### E. AB 机制 + spike

- `run_eval_batch`/`run_eval.py` 增 `--render-mode reference|edit` 透传 pipeline + 写 run.json——"编辑 vs 参考图"AB 即两次跑批（其余全同,单变量）;评分复用 OPT1-9 打分表与汇总,结果写 docs/eval/results/。
- `scripts/spike_edit_capability.py`：CLI 指定候选型号与凭据,对 sample/正式夹具逐项探测——同 prompt 同图跑 `prompt_extend=true/false` 两组（忠实度对照）、固定 seed 跑 3 次（波动观察）、记录时延;产物 + probe 清单落本地目录。多图顺序/限流/价格探测走手工步骤（脚本附 curl 模板注释)——单图适配器不为 spike 扩容。
- `docs/eval/edit-capability-spike.md`：探测清单模板（模型清单/结构保持/多图及顺序/prompt_extend 影响/seed 波动/尺寸文件大小输出比例/时延价格限流,逐项留空待填)+ 选型落地步骤（AiModelConfig 怎么配 render_mode/extra_parameters）+ AB 跑批命令。

## 涉及文件

- `integrations/ai_render/ali_multimodal.py`（extra_parameters 合并 + seed 回显）、`factory.py`（提取 extra_parameters/render_mode 不入密钥）、`base.py`（AiRenderControlMap.role）
- 新增 `integrations/ai_render/capabilities.py`;`domains/ai_models/service.py` + `errors.py`（校验 + 新错误）、`domains/ai_models/router.py`（422 映射,循现有错误映射模式）
- `domains/rendering/prompt.py`（render_mode 措辞）、`domains/rendering/pipeline.py`（render_mode 参数）、`workers/tasks.py`（从模型 params 读取传入）
- `scripts/eval_lib.py` + `scripts/run_eval.py`（--render-mode）;新增 `scripts/spike_edit_capability.py`、`docs/eval/edit-capability-spike.md`
- 测试：适配器（extra 合并/同键覆盖/seed 回显）、prompt（edit 措辞/reference 不变）、capabilities（矩阵拦截 create/update + 422）、pipeline（render_mode 传导至 prompt）、eval（--render-mode 入 run.json）、attempt seed 端到端（fake 回显 → RenderAttempt.seed 非空）

## 开发步骤

- [x] 1. capabilities.py + ai_models create/update 校验挂入 + `AiModelCapabilityError` → 422;用例:未知 role 被拒、monkeypatch 无 edit 协议被拒、合法 edit 通过、update 同规则。
- [x] 2. ali 适配器 extra_parameters 合并（含同键覆盖）+ seed 回显;factory 提取 extra_parameters;适配器用例三件（合并/覆盖/seed）。
- [x] 3. prompt render_mode 措辞 + pipeline/worker 传导;用例:edit"重绘"句出现、reference 现句不变、pipeline 端到端"重绘"传导。
- [x] 4. AiRenderControlMap.role（声明层）+ eval --render-mode 透传 + run.json 记录;attempt seed 端到端用例（适配器回显 777 → RenderAttempt.seed=777）。
- [x] 5. spike_edit_capability.py（prompt_extend 对照 + seed 波动 + 时延）+ edit-capability-spike.md 探测清单模板。
- [x] 6. 全量 854 passed + ruff 干净;--render-mode CLI 冒烟（run.json 记录 render_mode）。
- 实现记录：(a) prompt reference 分支重构后字节等价（现有 prompt 测试不回归）。(b) seed 闭环走请求侧回显（供应商不回显 seed,但配置的 seed 已知）——ali 适配器 extra_parameters.seed 回填 AiRenderResult.seed,pipeline 既有逻辑落 RenderAttempt.seed。(c) worker 把 build_model_snapshot 结果 hoist 为局部变量复用（原内联,现同时供 model_snapshot 与 render_mode 读取,省一次查询）。

## 验证方式

```sh
cd apps/api && uv run pytest tests/integrations/ tests/domains/test_render_prompt.py tests/workers/test_render_pipeline.py tests/api/test_ai_model_routes.py tests/scripts/test_eval_lib.py -q
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 4（外部集成）：不写死型号——机制（透传/措辞/矩阵）与选型（spike 后配置）分离;端点形状不变,消息式编辑调用与现适配器同构;prompt_extend/seed/watermark 经通用通道。✓
- 维度 6（评测与数据）：编辑 vs 参考图 AB 单变量（--render-mode 唯一差异）;seed 闭环后 RenderAttempt 满足 S4"记录种子（供应商支持时）";spike 清单覆盖四轮列举的全部探测项。✓
- 维度 5（API 与前端）：AiModelConfig 校验收紧为 422（capability 错配此前会静默存入、运行时才炸）;渲染/管理 API 契约无变化。✓
- 维度 7（阶段依赖）：矩阵为 OPT2-4 留维度扩展位（depth/style_ref/多图/strength）;control_maps 列表启用留 OPT2-4;租户风格 PATCH 矩阵门留"出现 role 受限协议时"（缺口记录）;OPT1-13 seed 遗留在此闭合。✓
- 维度 9（一致性）：与 S3/F3 最小版逐项对齐（能力发现/edit 分支/措辞切换/参考图回退/AB 写 docs/eval/矩阵拦截）;范围定级三处记录(openai 不动、多图探测走手工、role 仅声明层)。✓
- 维度 1/2/3/8：不涉计费、无 schema/migration（parameters_json 是既有 JSON 列）、无并发语义变化、密钥不入 extra_parameters(factory 提取时结构性排除)。N/A
