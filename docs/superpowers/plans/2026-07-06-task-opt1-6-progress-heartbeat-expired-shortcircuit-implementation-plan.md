# 任务级实施计划：OPT1-6 过期心跳 + EXPIRED 汇总短路

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——全量 745 tests passed + ruff 干净
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：优化方案 §2 问题 #6（30 分钟过期按总时长而非进展判定，长任务无心跳会被误过期；被 EXPIRED 后 `_summarize_job` 非法转移抛异常，留下"EXPIRED 但场景全成功"矛盾态）

## 现状事实（已核对代码，OPT1-5 落地后）

- `_claim_scene` / `_release_scene`（OPT1-5 新增）都各自 commit，但**只写 scene 行、不 touch job**——job.updated_at 仅在 `run()` 开头的状态推进时刷新一次，之后整个场景循环期间不动；多场景 job 总时长超 30 分钟仍会被 expire beat 误杀。
- `_summarize_job` 直接 `_set_job_status`：若 beat 已把 job 置 EXPIRED（另一 session），`ensure_render_job_transition_allowed(EXPIRED, SUCCEEDED)` 抛 `InvalidRenderJobStatusTransitionError` → `run()` 崩、worker 记 failed，DB 留"EXPIRED 但场景全 SUCCEEDED"矛盾态；且 job 对象在本 session 内是旧快照，汇总前必须重读。
- `expire_stale_jobs` 只按 `updated_at <= cutoff` 过滤活跃 job，不看场景租约。
- `reclaim_expired_scene_leases`（OPT1-5）回收时已刷新 job.updated_at，且 beat 中先 reclaim 后 expire——两侧语义已对齐一半，本任务补齐场景执行侧。
- `TimestampMixin.updated_at` 带 `onupdate`：显式赋值即随所在 commit 落库，无额外往返。
- 现有过期测试 `tests/domains/test_render_job_creation.py:178` 只断言状态、不断言 failure_summary 文案。

## 设计定案

1. **心跳落点：pipeline 内直接 touch job（偏离记录）**——`_claim_scene` 与 `_release_scene` 在既有 commit 内顺带 `scene.render_job.updated_at = now`（场景开始与结束都算进展，零额外往返）。OPT1-5 曾预告"OPT1-6 复用 `on_scene_progress` 回调"，定稿改为域内直写：job 活跃时间是域状态，归 pipeline 管；worker 回调只管 Redis 锁续租这类 infra 事——职责更清晰，且不依赖 worker 是否注入回调（直跑 pipeline 的测试/脚本同样获得心跳）。
2. **过期语义 = 无进展时长**：`expire_stale_jobs` 的 failure_summary 文案从"超过 X 分钟未完成"改为"超过 X 分钟无进展"（语义如实）。
3. **expire 排除有效租约（第二道防线）**：查询加 `NOT EXISTS(场景 status=RENDERING 且 lease_expires_at > now)`。数学上心跳后冗余——lease(420s) < 过期窗(30min)，有效租约蕴含 claim 发生在 ≤7 分钟前、job.updated_at 必新——保留它是防"lease 被配得大于过期窗"的错配（不变量护栏，理由随代码注释）。
4. **`_summarize_job` EXPIRED 短路**：汇总前 `db_session.refresh(job)` 重读；若已 EXPIRED——保留场景结果（各场景已独立 commit）、**不做状态转移、不改 failure_summary**（保留"已过期"文案）、`log_event("render.job.expired_before_summary")` 后返回。`state_machine.py` 不改：绕开非法转移而非合法化 EXPIRED→X。
5. 与 fencing 的协同（已就位，无需改动）：job 被 EXPIRED 时若场景仍持有效租约，执行者照常 finalize（token 未变、fencing 放行）→ 汇总短路保结果；租约过期被 reclaim 的场景重置 PENDING 但 EXPIRED job 不再重入队（OPT1-5 的 ACTIVE 过滤）。

## 涉及文件

- `app/domains/rendering/pipeline.py`——`_claim_scene`/`_release_scene` touch job；`_summarize_job` refresh + 短路
- `app/domains/rendering/service.py`——`expire_stale_jobs` 排除有效租约 + 文案
- 测试：`tests/workers/test_render_pipeline.py`（心跳观察、EXPIRED 短路）、`tests/domains/test_render_job_creation.py`（排除有效租约用例，现有过期用例保持通过——其 job 无租约不受排除影响）
- 预计不动：`state_machine.py`

## 开发步骤

- [x] 1. pipeline touch job：`_claim_scene`（抢占成功后）/`_release_scene`（fencing 放行后）内 `scene.render_job.updated_at = now`，随所在 commit 落库。测试改用**helper 直调 + 陈旧值**（比第二-session 观察更确定，规避微秒相等风险）：置 `updated_at=陈旧值`→`_claim_scene`→断言 > 陈旧值；`_finalize_scene_succeeded` 同法。
- [x] 2. `_summarize_job` 短路：`refresh(job)` 后 EXPIRED 则 `log_event` 返回；tmp_path 文件库 + 渲染期间第二 session 置 job EXPIRED——断言 `run()` 不抛、场景 SUCCEEDED、job 保持 EXPIRED、failure_summary 保留、asset 落库(fencing 放行,token 未变)。
- [x] 3. `expire_stale_jobs`：`~exists()` 排除持未过期租约的 job + 文案改"无进展"；两用例——未过期租约 → 不过期(expired_count 0)；租约已过期 → 照常过期(expired_count 1)。现有过期用例(job 无租约)不受影响。
- [x] 4. 全量 745 passed + ruff 干净。

## 实现记录（2026-07-06）

- **心跳测试改 helper 直调**：计划原设想用第二-session 观察 job.updated_at 在两场景渲染点的先后，但两次 `datetime.now(UTC)` 之间仅隔快速的内存 DB 提交,存在微秒相等的偶发风险。改为直调 `_claim_scene`/`_finalize_scene_succeeded`,以"预置陈旧值(2020) → 断言被刷新到 > 陈旧值"的方式确定性验证心跳触发,不依赖两次真实时钟严格递增。
- **sqlite 时区**：`DateTime(timezone=True)` 在 sqlite 回读为 naive(生产 Postgres 为 aware),心跳测试的陈旧值用 naive 字面量匹配(附 `# noqa: DTZ001` 注释)。
- **status 不被心跳覆写**：finalize 心跳只改 `updated_at`(单列 dirty),SQLAlchemy UPDATE 仅含变更列,故另一 session 写入的 EXPIRED status 不会被本 session 的心跳提交覆盖——EXPIRED 短路测试据此成立(job 终态 EXPIRED + updated_at 被心跳前移共存)。

## 承接关系

- OPT2-5 扇出后"每个场景任务完成更新 job 心跳"沿用同一 `updated_at = now` 语义,挂点从场景循环内移到 per-scene 任务收尾,语义不变。
- expire 的租约排除与 OPT1-5 的 reclaim 形成完整闭环:未过期租约→不过期;过期租约→reclaim 重置 PENDING + 重入队,EXPIRED job 不再重入队(OPT1-5 ACTIVE 过滤)。

## 验证方式

```sh
cd apps/api && uv run pytest tests/workers/test_render_pipeline.py tests/domains/test_render_job_creation.py tests/domains/test_scene_retry.py -q
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 3（状态机与并发）：四轮遗留的"job/scene 活性联动"在此收口——场景任何进展即 job 心跳，expire 另有租约排除兜底错配；EXPIRED 竞态从"抛异常留矛盾态"变为"短路保结果"；不新增转移边，状态机不变。✓
- 维度 7（阶段依赖）：承接 OPT1-5 的租约字段与 reclaim 先行语义；OPT2-5 扇出后"场景任务完成更新 job 心跳"沿用同一 touch 语义（挂点从循环内移到场景任务收尾，语义不变）。✓
- 维度 9（一致性）：与方案 §2 #6 修复方向及四轮补充（"心跳同步刷新 **或** 过期查询排除有效 lease"——本计划两者都做并说明为何冗余仍保留）一致；对 OPT1-5 预告的 `on_scene_progress` 复用改为域内直写，偏离理由已记录。✓
- 维度 1/2/4/5/6/8：不涉计费、无 schema 变更（复用 OPT1-5 字段）、不改外部调用、无 API 契约变化、不涉评测与留存。N/A
