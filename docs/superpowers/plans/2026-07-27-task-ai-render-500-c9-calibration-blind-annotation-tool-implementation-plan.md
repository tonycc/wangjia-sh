# AI-RENDER-500 C9：Calibration 双盲标注与仲裁工具实施计划

状态: 已完成（2026-07-27；工具与门禁验证通过，真实 calibration 双评已定稿，39 条全部一致、仲裁 0 条）

任务编号：AI-RENDER-500 C9

上位计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md#c9固定评测准入与生产切换决定)

前置任务级实施计划：[AI-RENDER-500 C9 真实 Calibration Fixed-Set 执行计划](2026-07-27-task-ai-render-500-c9-calibration-execute-implementation-plan.md)

## 目标

为 `stage-c-calibration-v1` 的 39 条输出/63 个匿名 panel 提供双评分员独立标注、分歧检测、完整行仲裁和 schema 合法定稿工具。评分员固定使用 `rater-a`、`rater-b`，仲裁员固定使用 `lead-01`。工具从内部 bindings 与恢复决策中只导出不含候选身份的 `target_issue_group`，不接受、不读取 `reveal-map.json`；仲裁定稿前不得揭盲。

## 涉及文件和模块

- `apps/api/scripts/stage_c_annotation.py`：安全问题组映射、评分表行模型、双评分比较、仲裁与 annotation 文档构建。
- `apps/api/scripts/build_stage_c_annotation_sheet.py`：生成两份独立 CSV、生成分歧/仲裁表、完成定稿的 CLI。
- `apps/api/tests/scripts/test_stage_c_annotation.py`：匿名性、问题组映射、缺格、分歧、完整仲裁和 schema 测试。
- `apps/api/eval/annotations/README.md`：补充默认 alias 和实际协作命令。
- `apps/api/runs/stage-c/stage-c-calibration-v1/annotation/`：git-ignore 的空白/已填评分表与分歧表。
- `docs/superpowers/plans/2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md`：关联当前任务状态。

## 开发步骤

- [x] 从 bindings 对应的不可变恢复决策/质量 issue 生成每输出一个安全 `target_issue_group`；不输出 action、candidate、asset、provider 或 panel 身份映射。
- [x] 生成 `rater-a.csv` 与 `rater-b.csv`，每输出一行、最多 3 个随机 panel，评分列覆盖 deliverable、target issue improved、protected region drift 和 final selection。
- [x] 严格校验两份表身份/顺序/alias/完整性；显式 `unknown` 可参与比较，空白单元格 fail-closed，分歧进入 `adjudication.csv`，评分员互不可见对方答案。
- [x] 仲裁员必须填写完整 final 行；构建并校验 `stage-c-recovery-human-annotation-v1` 文档，任何缺格、非法 panel 或错 split fail-closed。
- [x] 运行定向 pytest、Ruff 和 OpenAPI 漂移检查，生成本次真实 calibration 的两份空白评分表。
- [x] 更新计划状态并提交工具、测试和文档；真实评分结果仍留在 git-ignore 目录。

## 验证方式

```sh
cd apps/api
uv run pytest tests/scripts/test_stage_c_annotation.py tests/eval/test_stage_c_recovery_evaluation.py
uv run ruff check scripts/stage_c_annotation.py scripts/build_stage_c_annotation_sheet.py tests/scripts/test_stage_c_annotation.py
npm run check:openapi-drift
```

## 实施结果

- 已生成 `runs/stage-c/stage-c-calibration-v1/annotation/rater-a.csv` 与
  `rater-b.csv`，两份各 39 行；默认 alias 为 `rater-a`、`rater-b`。
- 两份评分表包含行序号和安全身份 SHA-256 指纹，身份、顺序、问题组、panel 或图片路径
  漂移均 fail-closed；工具不接受、不读取 reveal map。
- 安全问题组分布为：`global_structure_drift=13`、`multiple_blocking_issues=9`、
  `no_blocking_issue=9`、`single_furniture_missing=4`、
  `opening_missing_added_or_drift=2`、`q3_timeout_invalid_or_low_confidence=2`。
- `uv run ruff check scripts/stage_c_annotation.py scripts/build_stage_c_annotation_sheet.py
  tests/scripts/test_stage_c_annotation.py` 通过。
- `uv run pytest tests/scripts/test_stage_c_annotation.py
  tests/eval/test_stage_c_recovery_evaluation.py` 通过，共 15 个测试。
- `npm run check:openapi-drift` 通过。
- 真实评分表保留在 git-ignore 的 `runs/`；评分员完成后运行 `compare` 与 `finalize`，39 条
  双评全部一致、仲裁 0 条，定稿 annotation 通过 schema，SHA-256 为
  `1ed02cd60ffbc406b7ad750272e91a37e2e1991f05a41758ccce5e49011f5b33`。
- 定稿前未读取 reveal map；揭盲评分、受控故障重放与 calibration 配置冻结不在本任务的工具
  实现完成态内，阶段 C 结论继续保持 `EXTEND`。

## 上下游影响

- 上游依赖已冻结的 blind panels、bindings、恢复决策和评分前未读取的 reveal map。
- 下游是 `rater-a`/`rater-b` 独立评分、`lead-01` 仲裁、揭盲统计与配置冻结。
- 本任务不读取 reveal map、不运行 holdout、不改变模型/阈值或阶段 C `EXTEND` 结论。
