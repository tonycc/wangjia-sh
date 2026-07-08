# 实施计划：AI 渲染链路优化 — 阶段四（硬约束路线 L4，触发式）

- 日期：2026-07-04
- 修订：2026-07-05 —— 二轮复核：触发条件拆为能力评审（唯一启动闸门）与部署评审（选型）；经济门槛不再拦截启动，只决定托管 vs 自托管；三轮复核：OPT4-3 控制输入按能力矩阵（role/strength）接入
- 状态：**基本完成（2026-07-08）**——OPT4-0 go+托管、OPT4-1 跳过、OPT4-2/4-3/4-4/4-5 全完成；L4 硬约束(solid 控制图 + liblib ultra)+ 双模型串联(OPT4-5)产品化落地。真机端到端(生产 key + 公网 storage)留运营验收。
- 依据方案：[AI 效果图渲染链路架构与流程优化](../specs/2026-07-04-ai-render-optimization-plan.md) §6
- 目标态参考：[全局实现方案蓝图](../specs/2026-07-04-ai-render-full-solution-blueprint.md) §6（L4）、§9 成本模型、§10 技术选型
- 里程碑：M4——以 M2/M3 评测数据完成 go/no-go 决策；若 go，L4 后端灰度上线

## 两级决策（2026-07-05 修订：能力与部署拆开——既防提前投入，也防错误挂起）

进入 OPT4-1 的启动闸门（能力评审，同时满足）：

1. **效果门槛**：阶段二/三完成后，评测集忠实率仍 < 90%（逐房间通过率口径，或产品设定的当期目标）——质量不达标即启动硬约束路线，**不以调用量为前提**：质量不达标而量小时挂起，核心产品主张（忠实）就落空了；
2. **用户批准**：OPT4-0 决议经用户确认。

部署选型（OPT4-0 内完成，不拦截启动）：按日渲染量 × API 单价 vs GPU 托管成本（函数计算 GPU 缩零 / PAI-EAS，按实测数据核算）、数据安全、运维能力，在**托管硬约束服务**（支持 ControlNet/结构条件输入的云端 API，量小按张付费）与**自托管 ComfyUI**（量大摊销）之间选择。

能力评审不满足 → 本阶段保持挂起，仅维护决策记录；编辑类模型能力仍在快速进步，L3 完成后很可能无需走到本阶段——这是预期内的好结果，不是计划失败。

## 任务列表

### OPT4-0 触发评审（M4 决策点）

- 状态: **已完成**（2026-07-07 提前触发——三臂软约束 AB 实测 0.53~0.62 远低于门槛，机制性天花板证据提前到达，未等 M3；决议已获用户批准：能力 go + 部署选托管硬约束服务，见 [docs/eval/decisions/2026-07-07-opt4-0-l4-trigger-review.md](../../eval/decisions/2026-07-07-opt4-0-l4-trigger-review.md)）
- 目标：汇总输入——评测集 L3 最终分（忠实率/美观度/成功率）、当期日渲染量与增长趋势、API 单张成本、托管硬约束服务与 GPU 自托管两类方案的报价与预估摊销；产出两级决议文档（2026-07-05 修订）：能力评审 go/no-go（只看效果门槛）+ 如 go 的部署选型（托管硬约束 API vs 自托管，含数据安全与运维评估）；含 no-go 的复评触发条件（例如量级翻倍或忠实率目标上调时重评）。
- 涉及：`docs/eval/`（决议记录）、无代码改动。

### OPT4-1 GPU 服务选型 spike

- 状态: 未开始（前置：OPT4-0 能力评审为 go 且部署选型为自托管；选型为托管硬约束服务时跳过本任务，OPT4-2 只做工作流定义、直接进 OPT4-3 适配器接入）
- 目标：ComfyUI 分别部署到阿里函数计算 GPU（缩零）与 PAI-EAS 各跑通一次最小工作流；实测冷启动时长、单图耗时、单图成本；选型结论落文档。产出一次性 spike 脚本与部署笔记，不进主干依赖。
- 涉及：`scripts/`（spike）、`docs/runbooks/`（部署笔记）。

### OPT4-2 ComfyUI 工作流固化

- 状态: **已完成**（2026-07-07,托管分支收窄形态:候选核验(百炼✗写实与硬控制不可兼得/LiblibAI✓/混元备选)+ 工作流定义 + 四轮能力 spike **判据达标**——客厅正对门试金石 3/3、5开口 4/5、伪影零。配方:LiblibAI ultra + controlType=line + solid 控制图(消隐墙线+门实心黑+窗描边)+ 可见开口摘要 prompt,¥0.23/张。全程记录见 [docs/eval/l4-hard-constraint-spike.md](../../eval/l4-hard-constraint-spike.md),spike 脚本 apps/api/scripts/spike_l4_controlnet.py）
- 目标：固化生成工作流——SDXL 或 Flux 基座 + depth ControlNet（消费阶段二 OPT2-4 深度图）+ 语义图辅助条件 + 室内 LoRA + 放大节点；工作流 JSON 版本化入库；参数确定性（固定种子可复现）；输入输出与现有 `AiRenderRequest`/`AiRenderResult` 对齐。
- 涉及：新目录（如 `infra/comfyui/` 工作流 JSON 与说明）、`docs/runbooks/`。

### OPT4-3 自托管适配器接入

**已完成(2026-07-07,托管分支形态):** 计划见 [task-opt4-3](2026-07-07-task-opt4-3-liblib-ultra-adapter-implementation-plan.md)。落地 liblib_ultra 协议适配器 + solid 控制图产线化 + 控制图公网签名 URL + prompt 防增减 + 能力矩阵/协议枚举/preset + 契约全链路同步(OpenAPI/client/admin typecheck)。919+72 测试绿。真机出图验证留运营侧。下一步 OPT4-4。


- 状态: ✅ 已完成（2026-07-07，见上；实际为 liblib_ultra 托管协议,非自托管 comfyui）
- 目标：新增 `AiRenderAdapter` 实现（协议名如 `comfyui`）：提交工作流 → 轮询/回调取图；`factory.SUPPORTED_PROTOCOLS` 扩展；`AiModelConfig` 协议枚举扩展（**涉及管理端模型配置界面与 API 契约**——OpenAPI/client/管理端下拉一并同步）；控制输入按能力矩阵声明消费（方案 F3 契约：role=structure/depth，strength 映射 ControlNet conditioning scale，三轮修订）；沿用密钥加密与出站 URL 校验。
- 涉及：`integrations/ai_render/`（新适配器）、`factory.py`、`domains/ai_models/`、`packages/api-client`（再生成）、`apps/admin-web`（配置项）、测试。

### OPT4-5 双模型串联产品化（2026-07-08 新增，已完成）

OPT4-4 实测双模型串联(liblib 定结构 → wan2.7 精修补美学)三场景完胜、门窗零挪动,遂产品化:
pipeline 支持可选 refiner 两跳(B 失败降级 A、供应商风险对冲),运行时配置
`render_refiner_model_name` 开关(空=单模型零风险回退),两跳各留 RenderAttempt。
计划 [task-opt4-5](2026-07-08-task-opt4-5-two-stage-chain-render-implementation-plan.md),
936 后端 + 75 admin 测试绿。真机端到端留运营验一单。

### OPT4-4 评测 AB 与灰度切换

- 状态: ✅ 已完成（2026-07-08，砍简形态）——单模型(A=liblib solid)vs 双模型(B=A→wan2.7 精修)两臂 AB(`scripts/run_l4_ab.py`),三场景实测双模型完胜、门窗零挪动、美学大幅提升。**灰度按用户 2026-07-08 决定不做**(产品未上线,无存量租户;AB 定配方后直接设默认模型即可)。→ 结论产品化为 OPT4-5。
- 原目标：评测集全量跑 L4 vs L3 基线对比（忠实率/美观度/时长/成本四维）；达标后按租户灰度切默认模型；回退预案 = 切回 L3 配置（适配器协议保证一键回切）。
- 涉及：`docs/eval/`、租户默认模型配置操作（无新代码，或少量灰度开关）。

## 完成定义

- [ ] OPT4-0 决议记录存档（go 或 no-go 均为有效完成）
- [ ] 若 go：L4 适配器接入且评测四维数据达标，灰度切换完成，回退路径演练过
- [ ] 涉及契约/管理端的任务完成全链路同步（OpenAPI、client 再生成、admin typecheck）
- [ ] 本计划状态与实际进度一致
