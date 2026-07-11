# 实施计划：AI 渲染链路优化 — 阶段三（内容级质检）

- 日期：2026-07-04
- 修订：2026-07-05 —— 二轮复核：OPT3-3 增加校准前置与"重试必须改参数"约束、OPT3-4 数据源改 RenderAttempt（阶段一 OPT1-13）、OPT3-5 #11 定级说明；三轮复核：OPT3-2 失败编码作为配额补偿归因依据（方案 S8）、OPT3-3 VLM 调用本身写 RenderAttempt（quality_vlm）；四轮终审：OPT3-2 改独立 `failure_code`/`failure_origin` 字段（不解析字符串）、任务依赖分档（M1a 后可做 OPT3-1/2/5，M1b 后才做 OPT3-3/4）、OPT3-3 重试候选走候选资产模型
- 状态：未开始（前置：阶段一 M1a 完成；可与阶段二并行推进）
- 依据方案：[AI 效果图渲染链路架构与流程优化](../specs/2026-07-04-ai-render-optimization-plan.md) §5（含 P2 问题 #11、#12、#14、#15 的收编）
- 目标态参考：[全局实现方案蓝图](../specs/2026-07-04-ai-render-full-solution-blueprint.md) §7.6 质量子系统（分级拦截）
- 里程碑：M3 组成部分——空白图自动拦截、重试有上限（质检数据回流评测 OPT3-4 已暂缓，见文末 backlog）

## 执行约定

- 沿用阶段一约定：每轮一个任务，任务开始前建任务级计划，完成验证后更新状态。
- 质检分级原则：结构校验（零成本，已有）→ 内容校验（纯 Python，本阶段）→ 语义校验（VLM，触发式、默认关、有成本护栏）。
- 与阶段二的并行边界：本阶段不改渲染管线的场景循环结构（OPT2-5 扇出归阶段二）；质检器以现有 `QualityChecker` 协议为挂点，两阶段互不阻塞。
- 任务依赖分档：**M1a 后可执行**（阶段一已完成）——OPT3-1（空白检测）、OPT3-2（重试上限 + 结构化失败编码）、OPT3-5（P2 清理）。原 M1b 档的 **OPT3-3/OPT3-4 已暂缓**（见文末 backlog）——其前置 M1b（L2 达标 ≥80%）随软约束路线被 L4 取代而从未达成，重启需先改挂 L4 语义质检基线。

## 任务列表

### OPT3-1 空白/纯色图检测（问题 #15）

- 状态: ✅ 已完成（2026-07-11）——`BasicQualityChecker.check_render_result` 解码产出图算灰度像素方差/单色占比,低于阈值(`render_blank_image_min_variance` / `render_blank_image_max_single_color_ratio`)判 `blank_or_solid_image` → 场景失败;Pillow 显式入依赖(worker 侧,原经 weasyprint 间接);解码失败不作判定(避免误杀);2 新测试(纯色拦下/渐变通过),全量 991 绿。
- 目标：`BasicQualityChecker` 之上增加内容校验——产出图解码后计算像素方差/单色占比，低于阈值判为无效（threshold 走配置）；命中时 scene 置 FAILED、失败原因结构化。图像解码依赖按 AGENTS.md §11 说明必要性后引入（优先 Pillow，仅 worker 侧使用）。
- 涉及：`domains/rendering/quality.py`、`core/config.py` 或 runtime_config、`apps/api/pyproject.toml`（如新增依赖）、单测（纯色/正常样图夹具）。

### OPT3-2 场景重试上限与失败原因编码（问题 #14）

- 状态: ✅ 已完成（2026-07-11）——`RenderScene` 加 `failure_code`/`failure_origin`(migration 260711);各失败点写结构化归因(结构/控制图/质检→system,`AiRenderError`→provider);`retry_failed_scene` 加 `render_scene_max_retries`(默认 3)上限,超限抛 `RenderSceneRetryLimitError`;配额冲正 `reverse_for_render_job` 读 `failure_origin`(user 责任不冲正,S8,不解析字符串);schema 暴露字段 + openapi/client 同步;4 新测试。全量 993 绿。
- 目标：`retry_failed_scene` 增加重试上限（配置，建议默认 3），超限拒绝并返回明确原因；四轮终审——失败原因用**独立结构化字段** `failure_code` 与 `failure_origin = user | system | provider`（不再解析 `"code: message"` 字符串，配额冲正不能依赖字符串解析），scene/attempt 上落库；它是配额补偿的归因依据（方案 S8：整户无交付且 origin ∈ {system, provider} 时冲正 1 次）。
- 涉及：`domains/rendering/service.py`、`db/models.py` + migration（scene/attempt 的 failure_code/failure_origin）、`domains/rendering/schemas.py`（暴露字段）、`domains/quotas/`（冲正读取该字段）、对应测试；response 契约变化同步 OpenAPI/client。

### OPT3-5 P2 健壮性清理（问题 #11、#12）

- 状态: ✅ 已完成（2026-07-11）——#11 `_store_render_result` 缺 `image_bytes` 显式 `AiRenderError`(不再 `image_url.encode()` 兜底写坏存储),调用点加 `except AiRenderError` 优雅失败(provider 归因);#12 `KujialeCache.get_floorplan_by_plan_id` + `_resolve_floorplan` 先查缓存免重复打 API,`get_floorplan` 的 plan_id-as-keyword 兜底加 `keyword_fallback` 日志;新测试。全量 994 绿。
- 目标：(#11) `_store_render_result` 不再以 `image_url.encode()` 兜底写存储——`image_bytes` 缺失时显式失败（AiRenderResult 语义收紧）。定级说明（2026-07-05）：评审曾建议提前至阶段一；核查现有两个生产适配器（openai/ali）均保证返回非空 `image_bytes`，该兜底当前不可达，属契约隐患而非在发损坏，维持阶段三收编；(#12) `_resolve_floorplan` 先查 `KujialeCache`（DB 已存搜索结果）再打 API，`get_floorplan` 的 plan_id-as-keyword 兜底降级为最后手段并加日志。
- 涉及：`domains/rendering/pipeline.py`、`domains/floorplans/service.py`、`integrations/kujiale/real.py`、`integrations/kujiale/cache.py`（如需补查询方法）、测试。

## 完成定义

- [ ] 纯色/空白产出图被自动拦截并结构化归因；重试有上限
- [ ] `cd apps/api && uv run pytest` 全量通过、`uv run ruff check .` 干净；涉及契约的任务完成 OpenAPI/client 同步
- [ ] 本计划状态与实际进度一致

## 暂缓（backlog）

以下两项在 L4 硬约束路线下从"质量关键件"降级——**非上线必需**，且前置（M1b / L2 达标 ≥80%）随软约束路线被 L4 取代而从未达成。保留设计论证、标明重启条件，不进当前主线（阶段三主线只留 OPT3-1/2/5）。

### OPT3-3 运行时 VLM 对照审图（触发式，默认关）

- 原目标：租户配置的多模态模型对（控制图, 产出图）核对门窗/家具位置一致性 → 0~1 分；`RenderAsset` 加质检分数/明细字段（+ migration）；低分自动重试一次（每场景至多一次，成本护栏，写 RenderAttempt、不重复扣配额——方案 S8），**重试必须改参数**（换 seed；无 seed 供应商改其它参数或换模型配置，禁同配置重跑）；重试候选走候选资产模型（OPT1-13，candidate/selected/rejected 不覆盖原图）；VLM 调用本身以 `quality_vlm` 写 RenderAttempt（可审计）。
- **重启条件**：L4 真机上线后，实测忠实度失败率高到值得对每张图付 VLM 成本时；校准基线改挂 **L4 语义质检**（非原 M1b 的 L2），先以人工标注样本定误杀/漏检阈值，未达标只记分不拦截。

### OPT3-4 质检数据回流评测

- 原目标：以 RenderAttempt 留痕（OPT1-13）为数据源，质检分/失败码/成本/耗时导出汇总（脚本或管理端只读视图），并入 `docs/eval/` 打分流程，替代部分人工打分项。
- **重启条件**：评测确有自动化需求、且 OPT3-1/2（及可选的 OPT3-3）质检数据已积累时。
