# 渲染异常收敛路径不变量规格

> 日期：2026-07-25
> 范围：`apps/api/app/workers/tasks.py`、`_converge_invalid_snapshot_scenes`、renderer 装配、pipeline 失败收敛。
> 目的：把"冻结配置失效/异常"路径的不变量写成单一事实源，作为后续维护锚点，替代"修一条引入一条"的打补丁模式。
> 关联：[AI 唯一生产渲染链设计](../specs/2026-07-24-ai-only-production-rendering-design.md) §4/§6/§14、[阶段 A 实施计划](2026-07-24-task-ai-render-200-contract-input-correctness-implementation-plan.md)。

本文档是**约束**，不是描述。改动收敛路径前必须先核对这些不变量仍成立。

## 1. 异常分类矩阵（收敛 vs 重抛）

| 异常 | 来源 | 处理 | 理由 |
|---|---|---|---|
| `RendererConfigError` | 工厂/装配：模型缺失、密钥缺失/无法解密、协议/端点非法、URL 非法、数字参数非法（timeout/poll_interval） | **收敛**：scene→`input_snapshot_invalid`、job→FAILED 终态、不重抛 | 确定性配置失效，重试无意义，Celery 无自动重试会悬死 |
| 基础设施异常（DB OperationalError、对象存储、socket、意外 bug） | 装配/渲染任意处 | **重抛** | 可恢复，由 Celery/运维处理；**不**收敛 |
| 系统配置错误（缺 `AI_INTERIOR_CONFIG_ENCRYPTION_KEY`、Fernet 配置错） | secret_crypto 的 `RuntimeError`/`ValueError` | **重抛**（不属 `RendererConfigError`） | 是部署错误不是任务输入错误，绝不能收敛成 `input_snapshot_invalid` |

**关键边界**：worker 只捕获 `RendererConfigError` 这一个明确类型，**不**捕获内置 `RuntimeError`/`ValueError` 大类。工厂负责把所有"任务级确定性配置错误"显式包装成 `RendererConfigError`；凡未被包装的异常一律视为基础设施异常重抛。

## 2. 快照三态（renderer_config_snapshot_json）

| 值 | 处理 |
|---|---|
| `NULL` | 旧任务/直接构造 → 回退运行时取数（合法） |
| dict 且 `version=="render-config-v1"` | 严格用冻结配置（协议/模型/参数/质量/尺寸），模型被删/密钥被清→`RendererConfigError`→收敛 |
| 非 NULL 但非法（非 dict / version≠v1 / size_contract 残缺） | 硬失败 `input_snapshot_invalid`，**不**构建运行时 renderer、**不**回退 |

worker 与 pipeline `_size_contract_for_job` 对"非 NULL 但非法"必须**同判**（不允许 worker 回退 + pipeline 接受的混用）。

## 3. scene 收敛（`_converge_invalid_snapshot_scenes`）

按 scene 当前状态分类：

| scene 状态 | 处理 |
|---|---|
| SUCCEEDED / FAILED | 跳过（已终态） |
| PENDING | 经 `_claim_scene`（原子抢占带 fencing）→ `_finalize_scene_failed`（`input_snapshot_invalid`/system） |
| RENDERING + 租约活跃（含未写租约） | **绝不抢占**（fencing，旧 worker 可能存活）→ 保留原样 + 阻止 job 落终态（`has_active_rendering_scene`） |
| RENDERING + 租约已过期 | 原子 UPDATE 抢占（WHERE status=RENDERING AND lease_expires_at<=now）→ **同一事务** `interrupt_running_attempts` → `_finalize_scene_failed` |

**原子性不变量**：抢占 UPDATE 与 `interrupt_running_attempts` 必须同事务提交。先 commit 抢占再 fencing 会留窗口，旧 worker 可把 RUNNING attempt 写成 SUCCEEDED，fencing 只匹配 RUNNING 无法纠正 → "FAILED scene + SUCCEEDED attempt"。

**fencing 不变量**：抢占/换主时必须同步把该 scene 遗留的 RUNNING RenderAttempt 收敛为 INTERRUPTED（与 watchdog `reclaim_expired_scene_leases` 共用 `attempt_fencing.interrupt_running_attempts` 唯一实现）。此后旧 worker 的 `_finalize_attempt`（WHERE status='RUNNING'）自然 no-op。

## 4. job 终态判定（与 `pipeline._summarize_job` 同口径）

收敛路径在"无活跃 scene（无 PENDING、无活跃 RENDERING）"时按 DB 全部 scene 状态幂等汇总，**不**依赖本次 `finalized` 数量：

| scene 状态组合 | job 终态 | failure_summary |
|---|---|---|
| 仍有活跃 RENDERING | **不落终态**（等收尾/回收后下轮收敛） | — |
| 仍有 PENDING（claim 失败） | **不落终态**（等下轮收敛） | — |
| 全 FAILED | FAILED | `"{n} 个场景渲染失败"` |
| 有 SUCCEEDED 且有 FAILED | PARTIAL_READY | `"{n} 个场景渲染失败"` |
| 全 SUCCEEDED（failed_count==0） | SUCCEEDED | **`None`**（清空，不写 "0 个场景渲染失败"） |
| job 已终态（含 EXPIRED） | 不覆写 | — |

**幂等不变量**：scene 终结与 job 汇总分两次提交；worker 在两者之间退出后，重入必须能修复"scene 已终态、job 悬挂非终态"。

**状态机不变量**：job 状态迁移走 `_advance_path` 沿 `ALLOWED_RENDER_JOB_TRANSITIONS` 逐步校验（QUEUED→RENDERING→终态）；带条件 UPDATE 防并发覆写，rowcount≠1 即 rollback + return。

## 5. 调用方一致性

任何调用 `build_ai_renderer_from_model` / renderer 装配的调用方必须处理 `RendererConfigError`：

| 调用方 | 处理 |
|---|---|
| worker `_run_render_job_pipeline`（冻结/运行时两分支） | 捕获→收敛终态 |
| 管理端 `ai_models/service.py` test-generation | 捕获→`AiModelTestResult(success=false)`，不传播成 500 |

新增调用装配路径的代码时，必须决定 `RendererConfigError` 的归属（收敛 or 转为业务错误响应），不得让其裸传播。

## 6. 不变量核对清单（改收敛路径前自查）

- [ ] 异常分类：新异常该收敛（包成 RendererConfigError）还是重抛（基础设施）？
- [ ] 快照：worker 与 pipeline 对该快照形态判定一致？
- [ ] 原子性：涉及"换主 + fencing"的多步写是否同事务？
- [ ] fencing：scene 换主是否同步 attempt fencing？
- [ ] 终态口径：job 终态判定与 `_summarize_job` 一致（含全成功清摘要）？
- [ ] 幂等：重入能否修复中间退出的悬挂现场？
- [ ] 调用方：新增装配调用方是否处理了 RendererConfigError？
