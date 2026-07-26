# Task B2.6：Q3 人工标注与校准实施计划

> 上位任务：[AI-RENDER-400 阶段 B2 Q3 结构语义质量实施计划](2026-07-26-task-ai-render-400-q3-semantic-quality-implementation-plan.md)
> 状态：已完成（2026-07-26，30 输出 pilot 范围）

## 目标

扩展 B1 的脱敏固定评测集、双评分员标注和统计工具，使其能评估 Q3 的空间类型、可见门窗、核心家具、构图、严重漂移、美观度和置信度。严格隔离 calibration 与 holdout；只在冻结 Prompt、模型、schema、policy 和阈值后允许计算 holdout 指标。

> 规模调整（2026-07-26，经用户确认）：本轮只执行 `q3-pilot-30-v1`，即 10 个不同
> 户型族 case × 3 次独立生成 = 30 个输出，其中 calibration 21 个、holdout 9 个。
> 该 pilot 不替代上位设计的 ≥100 case 正式评测集；本轮按用户确认跳过人工双评分与仲裁，
> 只验证 Q3 shadow 的功能、协议与运行指标。样本量会触发 `INSUFFICIENT_SAMPLE`，只可作为
> 链路验证和 `EXTEND` 证据，不能形成 `GO` 或开启 hard gate。

## 涉及模块

- `apps/api/eval/schemas/q3-human-annotation-v1.json`：Q3 人工标签契约。
- `apps/api/scripts/q3_annotation.py`、`build_q3_annotation_sheet.py`：生成双评分员 Q3 标注表、仲裁和 JSONL 记录。
- `apps/api/scripts/q3_eval.py`、`score_q3_semantic.py`：字段级混淆矩阵、置信度分桶、误杀/漏检和 split 保护。
- `apps/api/tests/scripts/test_q3_annotation.py`、`test_q3_eval.py`：仲裁、严格预测解析、统计和泄漏回归。

## 实施步骤

- [x] 核实现有 B1 manifest、annotation schema、双评分员仲裁和统计工具，冻结 Q3 字段与 calibration/holdout 边界。
- [x] 先补 Q3 标注表、仲裁与 split 泄漏的失败测试。
- [x] 新增 Q3 标注 schema，扩展 B1 标注流程而不破坏旧 Q0-Q2 记录。
- [x] 实现 Q3 字段级指标、误杀/漏检、置信度分桶和分层汇总；拒绝在未冻结配置上评分 holdout。
- [x] 生成脱敏 Q3 示例数据和 CLI，供真实双评分员及仲裁录入。
- [x] 执行受影响测试和 Ruff；真实标注、供应商运行与准入结论仍待外部数据后续完成。
- [x] 将 `quality_vlm` attempt 留痕接入 Q3 scorer，输出 JSON 有效率、调用成功率、P50/P95 和成本；对缺失、重复或跨 split attempt 拒绝统计。
- [x] 冻结并校验 Q3 evaluation config manifest，记录 Prompt、模型快照 hash、schema、policy、阈值和低置信度门槛；holdout 不接受缺项或未冻结 manifest。
- [x] 补充人工双评分、仲裁、calibration 冻结和 holdout 的执行手册，不在仓库写入真实图片、标签、生产主键或凭证。
- [x] 固定 30 输出 Q3 pilot manifest：7 个 calibration case × 3 输出、3 个 holdout case × 3 输出，保持户型族隔离。
- [x] 实现无人工 shadow pilot scorer：严格校验 30 个报告与 attempt 的一一对应，输出决策/置信度/issue 分布、JSON 有效率、调用成功率、P50/P95 和成本。
- [x] 保留 Q3 `unknown_reason` 并实现脱敏导出器：从内部资产绑定、semantic 报告和 `quality_vlm` attempt 生成 scorer 所需 JSONL，不向导出结果写内部主键。
- [x] 实现本地隔离的 Q3 pilot batch runner：按固定 manifest 创建独立 generation、同步执行同一 `run_quality_evaluation` write-ahead 路径，并输出脱敏 bindings；已完成 fake 端到端验证。
- [x] 以 `q3-pilot-30-v1` 完成一次真实 shadow 跑批；若运行环境无供应商凭证或评测资产，记录为外部执行待办，不伪造结果。

### 真实跑批前置（2026-07-26 核查）

真实跑批使用仓库根工作区受管的 `apps/api/.env`（worktree 不复制凭证），且资产绑定由
本任务新增的本地隔离 runner 自动生成并写入 git-ignore 的 `apps/api/runs/`。运行前仍须满足：

1. 已审核的租户默认主渲染模型与 Quality VLM 配置，以及可用的对象存储；
   runner 同步调用正式 `RenderPipeline` 和 `run_quality_evaluation`，不依赖队列时延；
2. Quality VLM 的 `unit_price` 必须是已确认的非零计价快照。占位 `0` 会使成本统计失真，
   runner 必须拒绝执行真实跑批；
3. 按 `q3-pilot-30-v1` 的 10 个 case 各生成 3 次，共 30 个独立输出；
4. runner 在每个输出完成 Q3 shadow 后，将内部资产 ID 和脱敏 `attempt_alias` 写入 git-ignore
   的 `runs/q3/pilot/bindings.json`；
5. 用 `export_q3_shadow_pilot.py` 导出 JSONL，再用 `score_q3_shadow_pilot.py` 生成
   `summary.json`。结论必须保持 `EXTEND`，不得伪造成 `GO` 或 hard gate 依据。

2026-07-26 的只读预检曾确认：基础环境的 `system_default` 已有已审核的
`wan2.7-image-pro` 主渲染模型，但 `render_quality_model_name` 为空，现有模型均未声明
`quality_vlm` 的四图/结构化 JSON 能力。后续已从百炼模型配置复用受管 Endpoint 与加密
凭证，创建独立 `q3-quality-vlm`（`qwen3.6-flash`），并完成真实四图 strict-JSON smoke；
模型已标记 `passed`，`render_quality_model_name` 已设为该模型。smoke 的 `FAIL` 是旧 spike
图与临时 bedroom 期望不匹配的预期质量结论，不是系统错误；供应商 request ID 和 usage 均已返回。

本地配置动作还需要运行环境注入 `AI_INTERIOR_CONFIG_ENCRYPTION_KEY`（或等价的受管密钥
挂载）。数据库中的 API 凭证为加密密文；缺少主密钥时不得尝试复制或明文导出凭证，Q3
smoke 必须在具备该密钥的 worker/API 运行环境执行。

本地 `qwen3.6-flash` 四图 smoke 先后暴露了兼容模式 Endpoint、单键
`{"semantic_quality_report": {...}}` 包装和 Prompt schema 明示三个问题，均已修复并通过
`tests/integrations/quality_vlm/test_openai_compatible.py` 回归。适配器只接受该单键包装（无额外
字段）；其他自由响应仍按 `quality_vlm_response_invalid` 处理。

原 Q3 Prompt 只引用 schema 名称、未内联字段契约时，模型会输出按图片角色组织的自由 JSON。
现已在 Prompt 中明确顶层字段、枚举、布尔/数值类型和单键包装规则；不得通过接受自由响应
绕过严格 `semantic-quality-report-v1` 解析。

## 验证

```sh
cd apps/api
uv run pytest tests/eval/test_eval_corpus.py tests/scripts/test_eval_lib.py tests/scripts/test_score_eval_vlm.py -q
uv run ruff check app eval scripts tests
```

已执行：

```sh
cd apps/api
uv run pytest tests/scripts/test_q3_annotation.py tests/scripts/test_q3_eval.py tests/eval/test_eval_corpus.py tests/eval/test_eval_schemas.py -q
uv run ruff check scripts eval tests/scripts/test_q3_annotation.py tests/scripts/test_q3_eval.py
```

再次执行（无人工 30 输出 shadow pilot、provenance 导出后）：评测/脚本相关 `98 passed`；
关键 Q3 worker 回归 `3 passed`（仅 Pillow deprecation warnings）；Ruff 与 `git diff --check` 全绿。

2026-07-26 fake 端到端执行：`run_q3_shadow_pilot.py --mode fake --execute` 在独立
`q3-pilot-fake-e2e-v2-20260726` 租户完成 30 条冻结 SceneSpec → 正式 RenderPipeline →
同一 `run_quality_evaluation` write-ahead 路径。随后导出器与 shadow scorer 对 30 个 binding、
semantic report 和 `quality_vlm` attempt 做一一校验，结果为 `PASS=30`、JSON 有效率 `30/30`、
技术成功率 `30/30`、结论 `EXTEND`。fake 模式没有供应商调用、成本字段为空，不能替代真实运行证据。

2026-07-26 真实 shadow pilot：`run_q3_shadow_pilot.py --mode real --execute` 在独立
`q3-pilot-real-20260726` 租户完成固定 30 个输出，绑定、JSONL 与 summary 位于 git-ignore 的
`apps/api/runs/q3/pilot-real-20260726/`。最终最新报告为 `FAIL=16`、`PASS=4`、`UNKNOWN=10`；
严格 JSON 有效和 Q3 调用技术成功均为 `20/30`，P50/P95 时延为 `5147/8807.5 ms`，按冻结的
`qwen3.6-flash` 北京 token 单价快照估算总成本 `¥0.2226636`。结论固定为 `EXTEND`，不得据此
启用 hard gate。运行中发现并修复两项链路问题：旧线框启发式在资产落库前硬拒绝（改为由 Q2/Q3
shadow 留痕），以及 Q3 四图超过冻结的单图像素上限（实际发送前等比缩放并对缩放字节重新 hash）。

## 边界

- 本任务不伪造供应商 Q3 输出，不会将示例数据当作准入证据；本轮跳过人工验证不删除人工标注能力，后续正式准入仍需恢复双评分与仲裁。
- holdout 仅能在冻结的 Prompt/model/schema/policy/threshold manifest 下评分；真实运行需使用脱敏 alias，不得写入生产资产 id 或凭证。
- B2 继续保持 shadow，不启用 hard gate。
- 实现工具链不等于完成正式准入：本任务的 30 输出 pilot 范围已完成，AI-RENDER-400 仍保持进行中，直到真实双评分、calibration、冻结后的 holdout 和正式准入结论均具备。
