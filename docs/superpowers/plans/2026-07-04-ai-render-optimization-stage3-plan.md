# 实施计划：AI 渲染链路优化 — 阶段三（内容级质检）

- 日期：2026-07-04
- 修订：2026-07-05 —— 二轮复核：OPT3-3 增加校准前置与"重试必须改参数"约束、OPT3-4 数据源改 RenderAttempt（阶段一 OPT1-13）、OPT3-5 #11 定级说明；三轮复核：OPT3-2 失败编码作为配额补偿归因依据（方案 S8）、OPT3-3 VLM 调用本身写 RenderAttempt（quality_vlm）；四轮终审：OPT3-2 改独立 `failure_code`/`failure_origin` 字段（不解析字符串）、任务依赖分档（M1a 后可做 OPT3-1/2/5，M1b 后才做 OPT3-3/4）、OPT3-3 重试候选走候选资产模型
- 状态：未开始（前置：阶段一 M1a 完成；可与阶段二并行推进）
- 依据方案：[AI 效果图渲染链路架构与流程优化](../specs/2026-07-04-ai-render-optimization-plan.md) §5（含 P2 问题 #11、#12、#14、#15 的收编）
- 目标态参考：[全局实现方案蓝图](../specs/2026-07-04-ai-render-full-solution-blueprint.md) §7.6 质量子系统（分级拦截）
- 里程碑：M3 组成部分——空白图自动拦截、重试有上限、质检数据回流评测

## 执行约定

- 沿用阶段一约定：每轮一个任务，任务开始前建任务级计划，完成验证后更新状态。
- 质检分级原则：结构校验（零成本，已有）→ 内容校验（纯 Python，本阶段）→ 语义校验（VLM，触发式、默认关、有成本护栏）。
- 与阶段二的并行边界：本阶段不改渲染管线的场景循环结构（OPT2-5 扇出归阶段二）；质检器以现有 `QualityChecker` 协议为挂点，两阶段互不阻塞。
- 任务依赖分档（四轮终审——原"M1a 后即可开始"过粗）：**M1a 后可执行** OPT3-1（空白检测）、OPT3-2（重试上限 + 结构化失败编码）、OPT3-5（P2 清理）；**M1b 后才能执行** OPT3-3（VLM 校准依赖 M1b 评测集与语义控制图 OPT1-10）、OPT3-4（依赖 OPT1-9 跑批与评分流程）。

## 任务列表

### OPT3-1 空白/纯色图检测（问题 #15）

- 状态: 未开始
- 目标：`BasicQualityChecker` 之上增加内容校验——产出图解码后计算像素方差/单色占比，低于阈值判为无效（threshold 走配置）；命中时 scene 置 FAILED、失败原因结构化。图像解码依赖按 AGENTS.md §11 说明必要性后引入（优先 Pillow，仅 worker 侧使用）。
- 涉及：`domains/rendering/quality.py`、`core/config.py` 或 runtime_config、`apps/api/pyproject.toml`（如新增依赖）、单测（纯色/正常样图夹具）。

### OPT3-2 场景重试上限与失败原因编码（问题 #14）

- 状态: 未开始
- 目标：`retry_failed_scene` 增加重试上限（配置，建议默认 3），超限拒绝并返回明确原因；四轮终审——失败原因用**独立结构化字段** `failure_code` 与 `failure_origin = user | system | provider`（不再解析 `"code: message"` 字符串，配额冲正不能依赖字符串解析），scene/attempt 上落库；它是配额补偿的归因依据（方案 S8：整户无交付且 origin ∈ {system, provider} 时冲正 1 次）。
- 涉及：`domains/rendering/service.py`、`db/models.py` + migration（scene/attempt 的 failure_code/failure_origin）、`domains/rendering/schemas.py`（暴露字段）、`domains/quotas/`（冲正读取该字段）、对应测试；response 契约变化同步 OpenAPI/client。

### OPT3-3 VLM 对照审图（触发式，默认关）

- 状态: 未开始
- 目标：新增语义质检——以租户配置的多模态模型对（控制图, 产出图）提问核对门窗/家具位置一致性，输出 0~1 分；`RenderAsset` 增加质检分数与明细字段（**model + migration 同步**）；校准前置（2026-07-05）：先以人工标注样本集（复用评测集打分明细）实测误杀率/漏检率并定阈值，未达校准目标只记分不拦截、不开自动重试；自动重试必须改变生成参数——换 seed，无 seed 供应商（gpt-image）改其它参数或换模型配置，禁止同配置重跑；低分自动重试一次（每场景至多一次，成本护栏，重试写 RenderAttempt 且不重复扣用户配额——方案 S8）；重试产出的新图走 OPT1-13 候选资产模型（candidate，选中改 selected、被拒 rejected，不覆盖原图）；VLM 审图调用本身以 `quality_vlm` 类别写 RenderAttempt（审图也有成本，须可审计）；总开关默认关，评测期启用。
- 涉及：`domains/rendering/quality.py`、`db/models.py` + Alembic migration、`domains/rendering/pipeline.py`（重试挂点）、`core/runtime_config.py`、测试。

### OPT3-4 质检数据回流评测

- 状态: 未开始
- 目标：以 RenderAttempt 留痕（阶段一 OPT1-13）为数据源，渲染任务的质检分数/失败编码/成本/耗时可导出汇总（脚本或管理端查询），并入 `docs/eval/` 打分表流程，逐步替代部分人工打分项；评测跑批脚本（阶段一 OPT1-9 产物）读取质检结果自动填表。
- 涉及：`docs/eval/`、`apps/api/scripts/`（汇总脚本）、可选管理端只读视图（如做，遵循管理端列表页规范）。

### OPT3-5 P2 健壮性清理（问题 #11、#12）

- 状态: 未开始
- 目标：(#11) `_store_render_result` 不再以 `image_url.encode()` 兜底写存储——`image_bytes` 缺失时显式失败（AiRenderResult 语义收紧）。定级说明（2026-07-05）：评审曾建议提前至阶段一；核查现有两个生产适配器（openai/ali）均保证返回非空 `image_bytes`，该兜底当前不可达，属契约隐患而非在发损坏，维持阶段三收编；(#12) `_resolve_floorplan` 先查 `KujialeCache`（DB 已存搜索结果）再打 API，`get_floorplan` 的 plan_id-as-keyword 兜底降级为最后手段并加日志。
- 涉及：`domains/rendering/pipeline.py`、`domains/floorplans/service.py`、`integrations/kujiale/real.py`、`integrations/kujiale/cache.py`（如需补查询方法）、测试。

## 完成定义

- [ ] 纯色/空白产出图被自动拦截并结构化归因；重试有上限
- [ ] VLM 审图链路可用（默认关），RenderAsset 质检字段落库（migration 已跑 `uv run alembic upgrade head`）
- [ ] 质检数据进入评测打分流程，人工打分项减少
- [ ] `cd apps/api && uv run pytest` 全量通过、`uv run ruff check .` 干净；涉及契约的任务完成 OpenAPI/client 同步
- [ ] 本计划状态与实际进度一致
