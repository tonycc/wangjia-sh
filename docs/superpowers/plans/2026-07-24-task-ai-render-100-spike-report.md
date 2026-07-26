# 阶段 0：供应商能力 Spike 结论报告

> 任务编号：AI-RENDER-100
> 日期：2026-07-24
> 权威设计：[2026-07-24-ai-only-production-rendering-design.md](../specs/2026-07-24-ai-only-production-rendering-design.md) §18 阶段 0
> 实施计划：[2026-07-24-task-ai-render-100-provider-capability-spike-implementation-plan.md](2026-07-24-task-ai-render-100-provider-capability-spike-implementation-plan.md)
> 状态：已完成（结论：**有条件 GO**，见 §5）

## 1. 验证对象与方法

- 模型：`wan2.7-image-pro`（`ali_multimodal` 协议，DB 租户 `system_default` 配置中心密钥）。
- 夹具：`eval/fixtures/sample-convex-01.json`（1 客厅，含 1 门 1 窗）。
- 控制图：生产同款光栅器 `render_room_solid`（白模）+ `render_room_semantic`（语义），经对象存储预签名 URL 供模型 fetch。
- 证据：`apps/api/runs/spike-wan27-01/`、`runs/spike-wan27-02/`（git-ignore，一次性）。
- 调用路径：与生产一致的 `AliMultimodalRenderAdapter`，扩展了多图 `control_maps` 与 `extra_edit_parameters` 透传（commit `21a8137`）。

## 2. 能力矩阵实测值

| 能力 | 实测 | 证据 / 备注 |
|---|---|---|
| 多图输入 | ✅ | whitebox+semantic 两图按 messages content 顺序下发，顺序即"图1/图2"语义；上限 9 张 |
| 中文 prompt | ✅ | 全中文指令，模型正确理解"白模/语义/保持门窗/改门" |
| bbox 定点编辑 | ✅ | `parameters.bbox_list`，**结构为 `[图][框][坐标]` 三层**（首版按两层 `[图][坐标]` 报 400 `InvalidParameter`，改三层后 200） |
| mask 修复 | ❌ | 官方文档无此参数，未测到 |
| seed | ❌ | 实测：传 `seed=12345` 返回 HTTP 200 **静默忽略**（不报 400、不回显、非文档参数）。比报错更需警惕——会造成"已固定 seed"错觉；`AiRenderResult.seed=None` |
| 输出尺寸 | ✅ | 请求 `2048*2048`，返回实测 2048×2048，一致 |

能力矩阵已回填 `apps/api/app/integrations/ai_render/capabilities.py`（commit `940ce28`）。

## 3. 结构保持 / 成本 / 时延

### 3.1 多图主渲染（case `multi-image-primary`）

| 检查项 | 结果 |
|---|---|
| 房间类型 | ✅ 客厅，无偏差 |
| 左墙门 | ✅ 同位置同尺寸渲染为实木门 |
| 相机/透视 | ✅ 一点透视完全一致，无漂移 |
| 地板范围 | ✅ 与语义图"地"区域一致 |
| 右墙窗 | ⚠️ 渲染为挂画而非窗（见 §4 偏差） |

- 时延：14.3s / 15.9s（两次）；成本：约 18939 total_tokens/次（2048²）。
- 结论：**墙体、门、相机透视、地板范围这些硬结构全部稳定保持**。

### 3.2 bbox 局部修复（case `bbox-repair`，以主渲染输出为底图）

| 区域 | 结果 |
|---|---|
| bbox 内门 | ✅ 按指令改为白色极简门，定点生效 |
| 门位置/尺寸 | ✅ 完全一致 |
| 相机/大结构 | ✅ 无漂移 |
| 地板纹理 | ⚠️ 重绘（纹理走向改变） |
| 墙面颜色 | ⚠️ 轻微偏移（中性灰→暖白） |
| 右侧挂画 | ❌ 明显重绘（内容+画框都变） |

- 时延：19.1s；成本：约 18800 total_tokens/次。

## 4. 偏差与根因

1. **窗被渲染成挂画**：semantic 图窗用绿色实心块、solid 图窗为描边框，模型未识别为"窗"。**非结构漂移**（位置/尺寸正确），属控制图配色与 prompt 语义问题，可通过"窗专用色 + prompt 明确图例"修正，不阻塞架构。
2. **bbox 保护区非冻结**：wan2.7 的 bbox 是"引导重绘区域"而非"冻结保护区"。相机与大结构稳定，但地板/墙色/陈设会被重绘。**这是设计 §20 预判风险的真实证据**，直接决定 §10.4「修复前后比较 + 保护区域漂移拒绝」是必需而非可选。

## 5. 组合判定与 GO/NO-GO

**没有单一模型同时满足主渲染 + 局部修复全部能力**（wan2.7 有多图+bbox 但无 seed/mask；qwen-image 有 seed 但无 bbox/mask）。实测后判定：

- **主渲染模型**：`wan2.7-image-pro` —— 多图结构控制实测达标（硬结构稳定）。
- **局部修复模型**：`wan2.7-image-pro`（bbox 模式）—— 定点编辑可用，但必须配 §10.4 保护区域漂移检测；不能接受"保护区冻结"的假设。
- **seed 不可复现**：wan2.7 无 seed，原设计 §11.2「改 seed 重试」对该模型不可用；重试条件变更须改控制表达/prompt/模型，不能依赖 seed。该约束已于 2026-07-26 回写上位设计和阶段 B 设计。
- **mask 不可用**：局部修复只能用 bbox（矩形），不能用像素级 mask；对不规则区域修复是约束，需在设计中标注。

**结论：有条件 GO。** 主链（多图主渲染 + bbox 局部修复）在 `wan2.7-image-pro` 上可以落地，进入阶段 A 的前提是阶段 A 必须同时实现：控制图窗语义修正、§10.4 修复前后比较与保护区域漂移拒绝，并在设计中把"seed 不可用、mask 不可用、保护区非冻结"三条约束固化。

## 6. 对设计文档的回写记录

以下约束已于 2026-07-26 回写上位设计和阶段 B 设计：

1. §11.2 重试矩阵：`quality_technical_blank` 等 seed 重试动作对 wan2.7 不适用，改为“改控制表达/Prompt/切备用模型”。
2. §7.2 / §9：局部修复明确"仅 bbox、无 mask"，不规则区域的修复策略另行约定。
3. §10.4：标注"供应商 bbox 不冻结保护区，漂移检测为硬门槛"。
4. §7.3.2：semantic 图窗配色需与"挂画/家具"色块拉开，并由 prompt 提供图例。

## 7. 遗留与下一步

- 本 spike 用 1 户型 1 空间 1 机位，样本量不足以支撑 §17.3 准入门槛；阶段 B1 的固定评测集需按 ≥100 case × 每配置每 case ≥3 次独立生成扩样。wan2.7 不支持 seed，不得把重复次数写成 seed 数。
- 窗语义修正、三图（含 style_ref）主渲染未在本轮验证（style_ref 资产绑定属阶段 A）；建议阶段 A 启动后补一轮含 style_ref 的多图验证。
- qwen-image-2.0-pro 作为"有 seed 备用主模型"的对照验证未做（阶段 A 选配）。

## 8. 验证命令与产物

- 适配器契约测试：`uv run pytest tests/integrations/test_ali_multimodal_multiimage.py -v`（3 passed）。
- 全量 integration：`uv run pytest tests/integrations/ -q`（131 passed）、`uv run ruff check app tests scripts`（clean）。
- spike runner：`uv run python scripts/run_spike.py --renderer real --use-default-model --tenant-id system_default --model wan2.7-image-pro --bbox-case --out runs/spike-<ts>`。
- 关键提交：`21a8137`（多图+bbox 适配器）、`0abd19a`（spike runner）、`940ce28`（能力矩阵回填）。
