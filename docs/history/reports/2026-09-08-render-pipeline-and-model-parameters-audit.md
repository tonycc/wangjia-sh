# 效果图渲染全链路与模型参数审核

审核日期：2026-09-08。类型：只读代码审核、隔离复现、本地配置核对；不是修复plans。

## 1. 结论与范围

整体架构已具备结构解析、模型感知布局、绑定预准备、SceneSpec 冻结、相机合同、多图输入留痕、任务租约和候选恢复等基础，但**目前不能把“任务成功”解释为“与用户预览一致且通过全部质量硬闸”**。优先修正预览与付费输入一致性、交付前质量检查和任务状态收敛，再做提示词与模型参数实验。

审核覆盖后端真实路由、service、worker、provider adapter、质量/恢复分支，并只读追踪独立小程序仓库的预览与提交调用。后端基线 HEAD 为 `7ecdc88`；小程序 HEAD 为 `c9ab761`，包含已有未提交改动。审核期间另一任务继续修改摆放证据相关文件；涉及该范围的结论单独标注为集成边界，不能作为其最终验收。

本次读取本地开发数据库默认租户 `system_default` 的非敏感模型参数、冻结快照和质量统计，事务只读并回滚。环境为 `local`，不是生产。最近一笔该租户任务创建于 2026-09-01，历史统计不能代替当前代码的真实出图验收。未调用收费模型、未改业务代码或运行配置、未提交或推送。

## 2. 实际执行链

```mermaid
flowchart LR
  A[小程序免费预览与用户相机] --> B[按选中风格 prepare]
  B --> C[校验 token 与冻结 SceneSpec]
  C --> D[同事务建任务 扣额度 写 outbox]
  D --> E[Worker 抢占场景与读取冻结输入]
  E --> F[生成结构与家具参考图]
  F --> G[万相多图编辑调用]
  G --> H[基础图片检查与存储]
  H --> I{恢复模式}
  I -->|off / plan_only| J[先选中交付 后异步质量报告]
  I -->|execute| K[同步质量报告 恢复裁决 候选选择]
```

需要区分：服务端几何检查和输入 hash 可以约束发出去的内容，但供应商收到的是普通多模态图片及文字指令。当前没有专用 ControlNet 强度、几何锁定或严格保护区参数，不能因为传了 depth/normal/semantic 就推断生成结果必然遵守物理布局。[请求装配](../../../apps/../development/api-integration/app/integrations/ai_render/ali_multimodal.py#L130)

已有合理设计包括：绑定 token 与冻结输入、建单/扣额/outbox 同事务、默认 `n=1`、固定宽高比和用户相机、控制图身份留痕、独立心跳与场景 claim token、Q2/Q3 先观察再校准。下面的问题主要出在这些机制的连接处。

## 3. 当前链路的优先问题

### R01 · P1：免费预览与付费渲染使用不同风格绑定，布局可能变化

免费 preview 构建 binding context 时传 `style_template_id=None`；正式 prepare 使用用户选中的风格。StyleKit 可以更换模型，而模型尺寸参与重新求解。小程序取得 prepare token 后直接 create，没有用 prepare 的绑定/布局刷新预览和相机，也未校验用户看过的布局是否与待提交布局一致。

隔离复现：同一个 5×4 米客厅，通用沙发与指定风格沙发两套候选，调用真实 `solve_model_aware_room_layout`。免费预览与风格 prepare 选择不同模型，沙发横坐标从 1480 mm 变为 2500 mm，相差 1020 mm。这个变化不需要并发或旧缓存即可发生。

影响：预览、缩略图、用户选择的相机与最终控制图可能不是同一套家具和位置；还可能在提交时遇到新的相机碰撞。

建议：让免费预览和正式提交复用同一风格上下文及持久化 preparation；结构、风格、绑定或布局变化后重新展示并更新相机。验收应比对结构、布局、绑定资产与相机的身份，而不只比对房间 ID。

证据：[免费预览上下文](../../../apps/../development/api-integration/app/domains/scene_compiler/service.py#L307)、[正式 prepare](../../../apps/../development/api-integration/app/domains/rendering/binding_preparation.py)；独立小程序 `miniprogram/pkg-design/lib/render-space/prepare-create.ts:97–119`。

### R02 · P1：声明为 enforce 的 Q0/Q1，当前交付路径并未完整执行

`quality_gate` 固定声明 Q0/Q1 为 `enforce`，但 `recovery=off/plan_only` 走“先 selected、后异步报告”。交付前仅运行 `BasicQualityChecker`，不会执行报告体系中的全部输入溯源、字节 hash、格式、解码与画幅检查。把 Q2/Q3 配为 enforce，也不会自动改变这条分支。

本地默认租户恰好是 `recovery=off`。历史上存在已 selected 资产同时带 `quality_input_provenance_missing` / `quality_input_control_map_mismatch` 等错误报告；它们分别来自 7 月和 8 月，仅作已有状态佐证，不认定为本轮代码刚造成。另一份异常边框报告属于观察范围，不与 Q0 错误混为一谈。

建议：质量硬闸与“是否允许付费恢复”分离。所有模式均在选中资产前完成必需 Q0/Q1；Q2/Q3 按各自模式执行。未通过或必要报告缺失时不能直接选中。

证据：[质量模式合同](../../../apps/../development/api-integration/app/domains/rendering/quality_gate.py#L40)、[交付分支](../../../apps/../development/api-integration/app/domains/rendering/pipeline.py#L1350)、[基础检查](../../../apps/../development/api-integration/app/domains/rendering/quality.py#L197)。

### R03 · P1：任务汇总可在场景仍渲染时提前成功

`_summarize_job` 只统计成功和失败数量；失败数为 0 就标记 job 成功，没有先排除 PENDING/RENDERING。重复执行、锁失效或场景已被其他 worker 抢占时，当前 worker 跳过场景后仍会进入汇总。

最小复现得到：`job=SUCCEEDED, scene=RENDERING, asset_count=0`。此时用户可能提前收到完成状态，后续 worker 见任务终态直接退出，心跳对 job=RENDERING 的条件更新也会失败。

建议：按数据库当前场景状态聚合；有任何活跃场景就保持进行中；无场景不能视为成功；终态更新使用条件写入并保留 fencing 语义。

证据：[_summarize_job](../../../apps/../development/api-integration/app/domains/rendering/pipeline.py#L2791)、[续租条件](../../../apps/../development/api-integration/app/workers/tasks.py#L245)。

### R04 · P1：同步生图请求结果不确定时，重试可能重复付费

adapter 将 HTTP 读写异常统一转为可重试错误；guard 在尚未取得 request ID 时重新执行整个 POST。供应商可能已接收并生成，只是响应连接提前中断。request ID 只有完整响应解析后才写入，因此这类失败没有幂等保护。

MockTransport 复现调用序列为 `POST → POST → GET`：第一次 POST 后抛读连接错误，第二次重新提交。当前默认总重试期限为 60 秒，300 秒超时一般不会触发再次 POST，但在 60 秒内断连时仍会。

建议：按“明确未送达”“明确拒绝”“上游结果未知”分类；结果未知不自动重提。供应商支持异步任务时，优先持久化 task ID 后查询；成功后的图片下载应独立重试，不重新生成。

证据：[异常归类](../../../apps/../development/api-integration/app/integrations/ai_render/ali_multimodal.py#L52)、[重提交分支](../../../apps/../development/api-integration/app/integrations/ai_render/provider_guard.py#L355)。

### R05 · P2：watchdog 回收使用旧查询结果，可能覆盖已续租或已完成的场景

`reclaim_expired_scene_leases` 先 SELECT 过期场景，再通过 ORM 直接设为 PENDING；生成 UPDATE 仅包含主键条件。SELECT 之后另一执行者续租或完成，watchdog 仍会覆盖新状态并中断 attempt。

隔离时序复现：在回收查询之后插入 worker 的 SUCCEEDED 更新，最终被写回 PENDING；捕获的 SQL 为 `UPDATE render_scenes ... WHERE render_scenes.id = ?`。这是确定性模拟交错时序，不是生产并发压测。

建议：回收 UPDATE 同时检查旧 status、claim token 和过期条件，按 rowcount 决定是否中断 attempt；回收与 attempt fencing 保持同事务。

证据：[回收实现](../../../apps/../development/api-integration/app/domains/rendering/service.py#L477)。

### R06 · P2：手动重试及 watchdog 重入没有 outbox 保障

建新任务使用事务 outbox，但 `retry_failed_scene` 和 watchdog 都先提交状态再直接入队。若 broker 暂时不可用，数据库已变成 PENDING，消息未持久化；再次手动重试因不再是 FAILED 而被拒绝，watchdog 也不回收 PENDING。

最小复现：队列抛连接错误后，`job=RENDERING, scene=PENDING, outbox_events=0`。

建议：所有重入都复用建单的事务 outbox 模式；直接投递只作为加速。同步检查重试状态更新的并发条件。

证据：[手动重试提交与入队](../../../apps/../development/api-integration/app/domains/rendering/service.py#L577)、[回收入队](../../../apps/../development/api-integration/app/domains/rendering/service.py#L504)。

### R07 · P2：提示词中的全景要求与用户选择的视角可能冲突

提示词一方面要求严格锁定用户相机与画面裁切，另一方面无条件追加广角全景、主要家具完整入镜，并对全房家具清单要求卫生间三件套、客餐厅两组家具完整保留。用户选择局部构图、俯仰视角，或部分家具在画外时，两组要求不能同时满足。

卧室还有独立冲突：仅按房间类型，就强制加入现代样板间、暖灰浅米、软包床、地毯、床头灯和“床占画面宽度 45%–55%”。用中式古典、工业风分别构造主卧 prompt，均出现这段内容；它不读取所选风格、实际家具外观或相机投影比例。

这些属于可确认的指令冲突；其对实际图像的影响程度仍需真实出图对照实验。

建议：以当前相机可见对象集合生成画面要求；区分“房间中存在”与“应出现在本帧”。用户机位已确定时去掉重新建议广角/全景/eye-level 的通用句；风格、床型和配色取冻结设计，不在通用模板写死。按目标相机投影校验家具锚点，避免固定高度投影被称为地面中心。

证据：[洁具与餐桌椅要求](../../../apps/../development/api-integration/app/domains/rendering/prompt.py#L445)、[全景与相机锁](../../../apps/../development/api-integration/app/domains/rendering/prompt.py#L513)、[卧室模板](../../../apps/../development/api-integration/app/domains/rendering/prompt.py#L596)、[无条件追加](../../../apps/../development/api-integration/app/domains/rendering/prompt.py#L772)。

### R08 · P2：当前本地质量模型配置不可用

默认租户配置 `render_quality_model_name=q3-quality-vlm`，但该租户没有对应的未删除模型。实际调用当前冻结函数得到 `status=unavailable, error_code=quality_vlm_config_missing`。其他测试租户存在同名模型，不能跨租户视为可用。

历史 selected 资产的语义报告统计为 13 份 UNKNOWN；这说明已有记录不能提供有效语义通过率，也不证明每一份 UNKNOWN 原因相同。

建议：配置独立且验证通过的多图质量 VLM，并在管理端直接展示“未配置/不可用/观察/强制”的实际状态。先恢复观察数据和人工校准，再考虑 enforce。

证据：[模型冻结与不可用状态](../../../apps/../development/api-integration/app/domains/rendering/config_freeze.py#L275)。这是本地配置问题，未核对生产配置。

### R09 · P2：默认万相不支持独立 negative_prompt，部分反向约束没有生效保障

当前 adapter 对所有模型都发送独立 `negative_prompt`。官方编辑指南明确将 `wan2.7-image-pro` 的 `negative_prompt` 和 `prompt_extend` 列为不支持。因此仅存于反向字段的禁项不能视为已被模型执行；正向正文中重复写过的约束仍在。未经真实调用，不能断言供应商一定报错或一定忽略字段。

建议：按型号编译参数，将万相必须遵守的禁止项合并为简洁正文；不发送不支持字段，并对最终 payload 做型号契约检查。

证据：[反向参数下发](../../../apps/../development/api-integration/app/integrations/ai_render/ali_multimodal.py#L140)、[万相编辑指南能力表](https://help.aliyun.com/zh/model-studio/wan-image-edit)。

### R10 · P2：请求尺寸被当成输出尺寸，真实横图可通过竖图检查

adapter 的尺寸判断优先读 usage，缺失时直接使用 requested_output 兜底，再和 requested_output 比较，没有解码下载的实际图片。

用 Pillow 创建合法 1280×960 PNG，MockTransport 返回 `image/png`、有效图片内容、仅含 image_count 的 usage；请求 960×1280。adapter 成功返回 `width=960,height=1280`，解码结果却是 1280×960。结合 R02 的交付路径，基础检查不会核对这两个画幅是否相同。

建议：下载后解码真实像素和格式，以实际字节执行画幅/完整性检查；usage 保留为独立审计字段，不能把请求值当成输出证据。

证据：[返回尺寸检查](../../../apps/../development/api-integration/app/integrations/ai_render/ali_multimodal.py#L98)、[尺寸 fallback](../../../apps/../development/api-integration/app/integrations/ai_render/ali_multimodal.py#L205)。

## 4. 调用参数核对

### 4.1 当前主生图模型

本地默认模型是 `wan2.7-image-pro`，同步多图编辑。下表的“实际”来自当前装配代码、默认租户配置和冻结合同；不代表本轮真实向供应商发起过请求。

| 参数/输入 | 当前配置或实发行为 | 判断与建议 |
|---|---|---|
| `model` | `wan2.7-image-pro` | 支持当前多图编辑方向；不建议在一致性问题未修正前先换模型 |
| `image_size` / `size` | 管理端是 `2K`；实发被 viewport 覆盖为 `960*1280` | 保持固定 3:4 有利于预览一致，但运营尺寸选项没有决定正式结果；应显示最终生效分辨率。若提高细节，可评测同为 3:4 的更高显式尺寸，不直接恢复会自选比例的 `2K` |
| `n` | 默认 1；`extra_parameters.n` 可覆盖 | 单场景一个候选时应固定为 1；目前 n=4 能通过校验但只取第一张，按单图估算的预算会漏计其余图片 |
| `negative_prompt` | 独立字段发送冻结反向词 | 当前万相不支持，见 R09；必要禁项转为简洁正文 |
| `seed` | 当前不传；能力矩阵声明不支持 | 当前万相官方已支持 seed。适合固定样本做 A/B；相同 seed 也不保证逐像素一致，重试应记录种子策略 |
| `watermark` | 当前未显式传 | 官方默认 false；可以显式冻结所需值，减少默认行为漂移 |
| `prompt_extend` | 当前未传 | 当前万相不支持，不作为本链路调参项 |
| `thinking_mode` | 当前未传 | 官方说明仅无图片、非组图输入时生效；当前编辑链不是有效优化旋钮 |
| 控制图 | v7 基础结构/语义/深度/法线/轮廓图，加可选风格/家具外观图 | 总数需按模型校验；多张图均作为普通多模态输入，由顺序和 prompt 解释用途；没有独立权重字段 |
| 风格图策略 | `dual_fallback` | 缺风格参考时允许回退，应在生成前展示实际覆盖情况；若业务承诺指定效果风格，再采用 required |
| HTTP timeout | 300 秒 | 是单个 HTTP 操作的配置，不等于从排队、控制图下载到质检的整体 SLA |
| 并发/退避 | guard 默认每配置并发 2、最多 3 次尝试、重试期限 60 秒、退避起始 1 秒，上限 10 秒 | 基础保护合理；仍需区分可安全重试的阶段，并按真实供应商账户/模型配额协调限流 |
| 单价快照 | `0.10 元/张`，版本含 `eval-estimate` | 是历史估算。官方北京原价为 `0.50 元/张`；当前值只相当于该原价的 1/5。应按实际地域、合同优惠与计费张数校准，不能据此推定实际账单 |

本地最近 10 次主模型 attempt 的 prompt 为 1764–2075 字符，反向词 186–272 字符；adapter 还会追加图片角色说明。没有证据说明这批万相请求触及提示词长度上限。建议对**最终发送文本**做模型级预算和可观测统计，避免随着家具数量和描述增长而静默截断。

尺寸应解码实际图片字节核验。目前 adapter 优先信任 usage 尺寸，缺失时使用请求尺寸兜底，不能证明返回字节就是该尺寸。供应商文档同时允许输出尺寸有小幅差异，严格相等策略也可能误拒合法响应；应明确可接受误差与同画幅处理，不能擅自裁剪改变用户构图。[适配器尺寸判断](../../../apps/../development/api-integration/app/integrations/ai_render/ali_multimodal.py#L105)

供应商事实来源：[万相 2.7 API](https://help.aliyun.com/zh/model-studio/wan-image-generation-and-editing-api-reference)、[万相编辑能力表](https://help.aliyun.com/zh/model-studio/wan-image-edit)、[wan2.7-image-pro 定价](https://help.aliyun.com/zh/model-studio/wan2-7-image-pro)。价格为公开原价，不包含账户优惠。

### 4.2 模型能力与参数入口

**P2，切换模型时触发：** 当前 `get_capabilities` 只按 `ali_multimodal` 协议给出统一的 9 张图、bbox 可编辑、seed 不可用。相同协议下的 Qwen-Image 模型和万相并不拥有相同能力；例如 Qwen 编辑模型输入图上限与当前 v7 组合不同。配置预检会放行不适用的参数或图数。

建议按 `provider + model_id + API版本/模式` 建能力配置，至少包含图数、像素、文本长度、seed、负向词、bbox/mask、尺寸与输出张数；`extra_parameters` 按模型白名单校验，不能任意覆盖输出数量。不能把 CFG、steps、strength、temperature 等未在本模型接口开放的字段当作可用调参项。

证据：[能力矩阵](../../../apps/../development/api-integration/app/integrations/ai_render/capabilities.py#L50)、[自由参数合并](../../../apps/../development/api-integration/app/integrations/ai_render/ali_multimodal.py#L143)、[Qwen 官方编辑 API](https://help.aliyun.com/zh/model-studio/qwen-image-edit-api)。

冻结快照目前没有冻结 endpoint，worker 仍使用数据库当前端点。建议至少记录端点身份/hash 或明确端点变化对在途任务的影响；这属于可重放完整性的改进，当前实现注释已承认其行为，不单列为高优先级故障。

同层 `parameters.seed`、`parameters.watermark` 等任意字段即使保存也不一定下发：主 renderer 工厂实际只消费 `image_size`、`timeout_seconds`、`extra_parameters`，guard 另消费 `guard_*`。管理端应展示最终有效参数，避免“保存成功”等同于“模型实际使用”。[参数入口](../../../apps/../development/api-integration/app/integrations/ai_render/factory.py#L68)

### 4.3 质量 VLM 与阈值

下表是质量模块的代码行为；当前默认租户的质量模型缺失，不能描述为正在成功调用。

| 参数 | 代码行为 | 审核判断 |
|---|---|---|
| `temperature` | 固定 0 | 适合降低评估波动，但不保证确定性 |
| `response_format` | `json_object` | 不保证字段符合业务 schema，必须严格校验；见 E02 |
| 输入图 | effect / whitebox / semantic / instance 共 4 图 | 顺序明确；按角色校准可读分辨率，门窗等小目标不能被过度缩小 |
| `max_images` | 能力要求至少 4，调用固定 4 张 | 是单次评估图数限制，不是候选数量 |
| `max_pixels_per_image` | 按能力限制等比缩小后重编码 | 有效限制输入像素；还应有保障细节可辨的下限 |
| timeout | 配置的 `timeout_seconds`，缺省 60 秒 | 需纳入场景剩余 deadline |
| 输出 token | 未显式设置上限 | 见 E03；人工成本声明不能替代实际输出限制 |
| JSON 无效重试 | 最多额外 1 次 | 计入成本与 deadline；格式错误不应变成结构失败 |
| Q2 过曝/欠曝 | 灰度至少 250 占比超过 25%；至多 5 占比超过 35% | 是待校准规则，白墙、深色风格可能影响分布，当前保留 shadow 合理 |
| 线框问题 | Q2 不产生阻断 issue，Q3 线框不直接驱动 FAIL | 属于误杀后的策略降级；不能宣传为线框已被硬拦截 |

证据：[VLM 请求](../../../apps/../development/api-integration/app/integrations/quality_vlm/openai_compatible.py#L116)、[Q2 规则](../../../apps/../development/api-integration/app/domains/rendering/quality_rules/q2_artifacts.py#L128)、[Q3 策略](../../../apps/../development/api-integration/app/workers/quality_tasks.py#L160)。

## 5. 启用质量强制检查与自动恢复前的缺口

以下为代码已存在的问题，但本地 `recovery=off` 且质量模型不可用，不能描述为正在发生的自动修复故障。

### E01 · P1：execute 裁决会接受已被判定不可交付的候选

真实 `_evaluate_candidate_verdict` 已能将格式/hash 等错误置为 `deliverable=False`，但 `plan_recovery` 未命中特定错误集合后，末尾仍返回 `ACCEPT_PRIMARY`，没有检查 `primary_deliverable`；candidate executor 直接选择 A。

隔离复现分别给出 `quality_technical_format_mismatch`、`quality_technical_hash_mismatch`、强制模式下 `quality_technical_overexposed`，均得到 `deliverable=False → ACCEPT_PRIMARY`。

建议：未分类的 blocking issue 默认失败；任何 ACCEPT 或最终 selected 必须再次验证候选可交付。不要仅靠错误码枚举覆盖保证安全。

证据：[默认接受分支](../../../apps/../development/api-integration/app/domains/rendering/recovery_planner.py#L278)、[候选执行](../../../apps/../development/api-integration/app/domains/rendering/candidate_first_execute.py#L106)。

### E02 · P2：Q3 归一化会把证据不足当通过，或把格式问题当真实质量失败

两种已复现的情况：

- report 的 `confidence=0`、两项 recall=0、provider decision=FAIL，但布尔检查为真且无 issue，归一化结果为 PASS。
- `room_type_match` 返回 JSON 字符串 `"true"`，宽松接收将其替换为 False，随后生成真实的房间类型不匹配错误并判 FAIL。

影响：启用自动恢复后，前者可能放过缺证据图片，后者可能触发无意义的付费重生成。当前不能用原始总体评分代替确定性裁决，但也不能丢弃矛盾或无效证据。

建议：字段缺失/类型错误/互相矛盾及低置信度先进入 UNKNOWN 或有限格式重试。recall、confidence 阈值应从人工标注样本校准；本报告不任意指定数值。美学分用于合格候选排序，不能覆盖结构硬闸。

证据：[报告归一化](../../../apps/../development/api-integration/app/domains/rendering/semantic_quality.py)、[质量评测设计](2026-07-26-ai-render-stage-b-quality-evaluation-design.md)。

### E03 · P2：VLM 输出预算和恢复 deadline 不是完整硬上限

质量模型实际发送 `temperature=0`、`response_format=json_object`，没有发送输出 token 上限。`max_call_cost_fen` 只读人工声明，不约束供应商最大输出。恢复 deadline 仅判断当前是否已到期，不判断剩余时间是否足以完成即将调用的冻结 timeout；最小复现显示仅剩 1 秒仍允许新恢复调用。

建议：为质量 VLM 显式设置模型支持的输出限制，核对 JSON 与思考模式兼容性；按剩余时间设置调用期限并在发起前预留最坏调用预算。成本应累计全部主生成、评估、恢复及已发生的重试，并使用保守可验证上界。

证据：[VLM payload](../../../apps/../development/api-integration/app/integrations/quality_vlm/openai_compatible.py#L129)、[预算与 deadline](../../../apps/../development/api-integration/app/domains/rendering/recovery_budget.py#L147)、[调用编排](../../../apps/../development/api-integration/app/domains/rendering/pipeline.py#L1458)。JSON 对象输出不等于字段 schema 有效，参考[官方结构化输出说明](https://help.aliyun.com/en/model-studio/qwen-structured-output)。

局部修复提示词还应包含“对象中文名称、具体错误、目标状态与必须保持的区域”；当前调用传入 target slot ID，不能只靠“修复某个 slot”期待模型理解修复目标。[局部修复调用](../../../apps/../development/api-integration/app/domains/rendering/pipeline.py#L1877)

## 6. 摆放与小程序集成边界

服务器已修复过安装形式、离地高度、支撑接触及相机障碍传递，不能沿用旧记忆认定这些服务端修复仍缺失。但在本次读取的小程序工作区：

- `three-scene.ts:1132` 构建家具 DTO 未读取 `base_elevation_mm`。
- `furniture-models.ts:222/246` 把模型底部归零且外层 y 固定为 0。
- `camera-navigation.ts:109/1623` 家具障碍 bottom 固定为 0。

因此启用非落地家具时，客户端预览、遮挡和服务器控制图/机位闸会不一致。应作为 SEM-LAYOUT 后续集成验收的阻断项；审核期间证据接入仍在另一任务进行，未判断其最终完成状态。此次未修改小程序。

## 7. 优化与修复顺序

1. 先修 R01/R02/R03：统一预览与提交输入、交付前执行质量硬闸、修复活跃场景汇总；同时处理结果未知时的 POST 重试。
2. 修复 watchdog 条件更新和所有重入 outbox；补真正穿过 worker/数据库/消息边界的回归案例。
3. 明确展示实际分辨率、风格参考覆盖和质检可用性；修复本地 Q3 配置，核对真实价格；建立模型级参数契约。
4. 以固定房间、资产、用户相机、风格和 seed 做单变量实验：精简冲突 prompt；比较基础图与增加几何辅助图；比较同画幅分辨率。度量门窗与家具位置、视角一致性、人工可交付率、单次成功成本和 P95 耗时。
5. 完成 E01–E03 及非落地家具端到端验收后，再评估启用 Q3 enforce / recovery execute。当前有恢复代码不代表已经开启或已通过上线验收。

外观参考图还有两个可独立实验的方向：目前按全房家具占地面积分配 top-K 名额，可改为考虑当前画面可见面积，避免身后大件挤掉画内小件；adapter 可复用服务端已经物化并验证的图片字节，减少再次串行下载和 base64 复制。二者需以实际质量与耗时数据决定，不应预设“图越多越好”。

当前布局也允许按视觉密度缩放模型。本次复现中原始 2200 mm 沙发被布局缩放为 2800 mm；这是代码注明的概念效果图策略。若业务需要保证真实 SKU 尺寸可落地，应另行确认产品约束，不能把视觉等比缩放当作实物尺寸保真。

## 8. 验证记录

- 主任务链相关测试：108 passed，覆盖建单、重试、状态机、attempt、worker 和输入一致性。
- 模型适配器、能力、guard、prompt、尺寸相关测试：125 passed。
- 质量报告、候选恢复和 VLM 相关测试：111 passed。
- 使用隔离 SQLite、纯函数和 MockTransport 复现本文明确列出的缺陷；不触发外部收费调用。
- `uv run` 首次被沙箱缓存读取权限阻挡，改用项目现有 `.venv/bin/python -m pytest` 完成验证。

主任务验证命令（在 `apps/api`）：

```sh
.venv/bin/python -m pytest -q tests/domains/test_render_job_creation.py tests/domains/test_scene_retry.py tests/domains/test_render_state_machine.py tests/domains/test_render_attempt.py tests/workers/test_render_pipeline.py tests/domains/rendering/test_render_input_consistency.py
```

审核复现材料保存在 `/private/tmp/wangjia-render-review-20260908/`，不加入业务代码或测试套件。现有测试通过说明既有覆盖通过，不抵消这些新增复现。未做当前版本真机/真实模型效果验收、生产配置审核、账户账单核销或全库回归。
