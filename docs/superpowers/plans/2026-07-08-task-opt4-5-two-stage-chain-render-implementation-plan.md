# 实施计划：OPT4-5 双模型串联渲染产品化

- 日期：2026-07-08
- 状态：**已完成**（2026-07-08，T1~T6 全部落地，后端 + admin 测试 + typecheck 全绿）。真机
  端到端(配 refiner 后整户出成品图)属部署侧,留运营用生产凭据验一单。
- 前置：OPT4-4 结论——双模型串联(A liblib 定结构 → B wan2.7 精修补美学)三场景实测完胜，
  门窗零挪动、美学大幅提升（runs/l4-ab，run_l4_ab.py 验证）
- 上级：[阶段四计划](2026-07-04-ai-render-optimization-stage4-plan.md)（OPT4-4 后新增）
- 目标：把 run_l4_ab 验证的两跳串联做进**生产渲染管线**，线上直接出成品图

## 核心设计决策（请确认）

### 决策 1：配置——运行时指定"精修模型"

沿用现有 runtime_config 机制（已有 `render_control_map_style` 这类运行时开关）：新增
`render_refiner_model_name`（可选，指向另一个 AiModelConfig 的 name）。

- **未配置** → 单模型(现状)，pipeline 只跑 A，行为完全不变（liblib 或任何默认模型）；
- **配置了**（如指向 wan2.7 模型）→ pipeline 启用两跳串联。

理由：不引入新实体、不改 AiModelConfig schema；默认模型仍是"A 模型"(liblib)，refiner 是
"B 模型"(wan2.7)，二者都是管理端已配置的普通模型，各自的 key/参数照常解密。

### 决策 2：pipeline 两阶段 + B 失败降级交付 A

RenderPipeline 增加可选 `refiner: AiRenderAdapter | None` + `refine_prompt`：

```
主 renderer(A) 出图 → [有 refiner?]
   ├ 无 → 交付 A(现状)
   └ 有 → A 图 bytes 喂 refiner(B) + 精修 prompt → B 图
            ├ B 成功 → 交付 B(selected),A 存为 candidate 留档
            └ B 失败 → 降级交付 A(结构已准,美学一般总比没有强)+ 结构化标记
```

**关键：B 失败不致场景失败** —— A 已是可交付的结构准图，refiner 只是增强。这也顺带实现了
供应商风险对冲(B 平台故障时 A 兜底)。

### 决策 3：精修 prompt 复用风格模板

B 的精修 prompt = 风格模板(style_template) + 固定精修措辞("严格保持墙体门窗结构不变，补充
符合风格的家具软装，丰富材质光影")。措辞取自 run_l4_ab 验证过的 REFINE_PROMPT，配置化可覆盖。

## 任务分解

- **T1 运行时配置**：`render_refiner_model_name` 入 runtime_config ManagedField + admin schema；
  worker 读取，非空则按 name 取 refiner 模型、构造 refiner renderer。
- **T2 pipeline 两跳**：RenderPipeline 加 `refiner`/`refine_prompt` 参数；场景循环在主渲染后插
  refiner 跳（复用 control_image_bytes=A图 的调用形态，与 run_l4_ab 一致）；B 失败降级 A。
- **T3 留痕与资产**：refiner 跳独立 RenderAttempt(attempt_kind=refine)；A→B 资产链(A candidate、
  B selected)；两次成本各记 usage。
- **T4 质检**：质检对最终交付图(B 或降级的 A)；空白/结构校验不变。
- **T5 管理端 + 契约**：runtime config 页加"精修模型"选择(下拉现有模型)；OpenAPI/client/typecheck 同步。
- **T6 refine prompt**：RenderPromptBuilder 加精修措辞变体或独立小构造器；带风格模板。

## 关键口径（不变 / 变化）

- **配额**：整户仍扣 1 次（不变）；但**一场景两次 API 调用**，成本翻倍，RenderAttempt 分别留痕。
- **时延**：单场景 A+B ≈ 50~90s；整户时延靠阶段二并行扇出压缩(本任务不含)。
- **回退**：不配 refiner 即回到单模型，零风险切换。

## 范围外

- 整户并行扇出(阶段二 OPT2)；A 独立降分辨率优化(已议先不做，省钱空间≈0)；
  B 换 Gemini 等其他精修模型(候选池，OPT4-4 备选注记，非现在)。

## 完成定义

- [ ] 配 refiner 模型后，整户渲染逐房间出"结构准 + 家具丰富"的成品图(staging 验 1 单)
- [ ] 不配 refiner 时行为与现状完全一致(回归绿)
- [ ] B 失败时降级交付 A 且标记，不致场景失败
- [ ] 两跳各留 RenderAttempt，成本可复算；契约/管理端同步；全量测试 + typecheck 绿
