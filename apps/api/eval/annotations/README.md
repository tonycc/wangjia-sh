# 人工标注与仲裁(阶段 B1)

存放双评分员标签与仲裁结果(`*.jsonl`,每行一条记录),schema 见 `../schemas/human-annotation-v1.json`。

- B1 标签只覆盖技术质量(technical)与 Q2 图像伪影(q2_artifacts),结构语义标签属 B2 另建。
- 评分员/仲裁员只用 alias;输出以 attempt_alias + output_index 引用评测 run 内资产,绝不暴露内部 DB id(设计 §11)。

## 标注流程(Task B1.7,`scripts/build_annotation_sheet.py`)

### 1. 生成空白标注表

```sh
cd apps/api
uv run python scripts/build_annotation_sheet.py \
    --manifest eval/manifests/quality-v2.json \
    --attempt-alias <run 别名,如 b1-baseline-run1> \
    --out runs/annotation/<run>/sheet.csv
```

每个 `(case_id, output_index)` 一行(108 case × 3 次独立 generation = 324 行)。
八格标注,`_a`/`_b`/`_final` 三列族(与 `eval_lib` 打分表约定一致)。
**各列极性不同,按下表逐格判**:

| 格 | 取值 | 含义(极性) |
| --- | --- | --- |
| `decode_ok` | 1/0 | **1=通过**(字节可完整解码);0=解码失败 → quality_technical_decode_failed |
| `format_ok` | 1/0 | **1=通过**(MIME/格式与契约一致);0=格式不符 → quality_technical_format_mismatch |
| `blank_or_solid` | 1/0 | **1=命中**(空白/纯色图)→ quality_technical_blank;0=未见 |
| `overexposed` / `underexposed` | 1/0 | **1=命中**(严重过曝/欠曝)→ 对应 Q2 artifact + technical code;0=未见 |
| `abnormal_border` | 1/0 | **1=命中**(异常边框)→ Q2 abnormal_border;0=未见 |
| `wireframe` | none/local/global | 线框泄漏,必须区分局部/全图(§6.3);none=未见 |
| `corruption` | 1/0 | **1=命中**(图像损坏)→ Q2 corruption;0=未见 |
| `note` | 自由文本 | 仲裁说明(排障用,不进统计口径) |

即:`*_ok` 两列「1=好」,伪影各列「1=有问题」。三态布尔:**留白=未评**。
留白不是共识——漏评行进分歧表,标签为 `unknown`,绝不静默当 pass。

### 2. 双评分员独立标注

两位评分员(alias 制)各自只填 `_a` 或 `_b` 列族,互不可见对方列。B1 只判
技术质量与 Q2 伪影,不要求判断复杂结构语义(Q3 属 B2)。

### 3. 仲裁汇总

```sh
uv run python scripts/build_annotation_sheet.py --adjudicate \
    --sheet runs/annotation/<run>/sheet.csv \
    --rater-a <alias> --rater-b <alias> --adjudicator <alias> \
    --annotations-out eval/annotations/<eval_set>.annotations.jsonl \
    --disagreements-out runs/annotation/<run>/disagreements.csv
```

- 八格全一致 → `status=agree`,final 取共识值(无需仲裁员);
- 任一格分歧或漏评 → 行进**分歧表**;仲裁员对分歧行填写**完整 `_final`
  行**(全部八格,不是只填分歧那一格——定稿语义是整行覆盖,不做逐格
  回落),然后把分歧行**合并回完整标注表**再重跑本步,记录
  `status=adjudicated` + `adjudicator_alias`;
- **`--sheet` 必须始终是完整的 324 行标注表**(与 manifest 的
  Σoutputs_per_case 一致)。行数不符时仲裁直接失败(exit 非 0)——防止
  拿分歧子集当全量静默出标签;确需对部分行仲裁时显式加 `--partial`;
- 产物:annotations JSONL(human-annotation-v1,测试过 schema)+ 分歧表 CSV。
  填表期间的中间 CSV 在 git-ignore 的 `runs/`,定稿 JSONL 才进仓库。

标注的图片本体:评测 run 的生成图一律在对象存储评测目录或 git-ignore 的
`runs/`(§6.4),标注表/JSONL 只用 `attempt_alias + output_index` 引用。
# Q3 人工标注与校准

## 本轮无人工 Shadow Pilot

本轮按确认范围使用 [`q3-pilot-30-v1`](../manifests/q3-pilot-30-v1.json) 的 10 个 case
× 3 次独立生成，共 30 个输出；不执行人工双评分、仲裁、Prompt 校准或正式 holdout。
运行负责人在 git-ignore 的 `runs/q3/pilot/bindings.json` 写入 30 条内部绑定：

```json
{
  "bindings": [
    {
      "case_id": "gen-fam00-living-midwall-s",
      "output_index": 0,
      "render_asset_id": "仅此临时文件使用的内部 ID",
      "attempt_alias": "q3-pilot-run-01"
    }
  ]
}
```

导出器读取绑定并生成不含内部主键的严格 Q3 报告与 `quality_vlm` attempt JSONL：

```sh
uv run python scripts/export_q3_shadow_pilot.py \
  --bindings runs/q3/pilot/bindings.json \
  --predictions-out runs/q3/pilot/predictions.jsonl \
  --attempts-out runs/q3/pilot/attempts.jsonl
```

然后执行：

```sh
cd apps/api
uv run python scripts/score_q3_shadow_pilot.py \
  --manifest eval/manifests/q3-pilot-30-v1.json \
  --predictions runs/q3/pilot/predictions.jsonl \
  --attempts runs/q3/pilot/attempts.jsonl \
  --out runs/q3/pilot/summary.json
```

输出只包含决策、置信度、issue、严格 JSON 有效率、调用成功率、P50/P95 和成本，结论
固定为 `EXTEND`。它不输出人工真值 precision/recall/F1、误杀或漏检，不能作为 `GO`、
hard gate 或用户可见裁决依据。

## 后续正式人工校准

Q3 使用独立的 `q3-human-annotation-v1`，不修改 B1 的技术质量标签。双评分员先填
`_a`/`_b` 列，存在分歧或缺格时由仲裁员填写完整 `_final` 列；未完成的标签保留
`UNKNOWN`，不允许静默当作 `PASS`。

```sh
cd apps/api
uv run python scripts/build_q3_annotation_sheet.py \
  --attempt-alias q3-calibration-run --out runs/q3/annotation-sheet.csv

uv run python scripts/build_q3_annotation_sheet.py --adjudicate \
  --sheet runs/q3/annotation-sheet.csv --rater-a rater-a --rater-b rater-b \
  --adjudicator lead-01 --annotations-out eval/annotations/q3.annotations.jsonl \
  --disagreements-out runs/q3/disagreements.csv
```

模型预测 JSONL 每行仅包含 `case_id`、`output_ref` 和通过严格 schema 的 `report`。
人类终值和模型预测由 `score_q3_semantic.py` 在本地按输出身份配对；缺失、重复或跨
split 的记录会失败，避免暗中改变样本分母。calibration 可以迭代配置；holdout 必须在
Prompt、模型、schema、policy 和 threshold 指纹均冻结后运行一次。

同一次评分还必须提供脱敏 `quality_vlm` attempt JSONL。每行包含 `case_id`、`output_ref`、
`split`、固定值 `attempt_type=quality_vlm`、`status`、`duration_ms`、`usage_json`、
`unit_price_snapshot_json` 和严格 JSON 解析结果 `json_valid`。scorer 会要求 attempt 与
仲裁标签一一对应，并输出 JSON 有效率、调用成功率、P50/P95 与成本；不得用生成 attempt
或质量任务重复投递充数。

```sh
uv run python scripts/score_q3_semantic.py \
  --annotations eval/annotations/q3.annotations.jsonl \
  --predictions runs/q3/predictions.jsonl --attempts runs/q3/attempts.jsonl \
  --config runs/q3/frozen-config.json \
  --split holdout --out runs/q3/holdout-summary.json
```

[`q3-human-annotation-v1.example.json`](q3-human-annotation-v1.example.json) 是纯合成字段示例，
只用于验证格式，不得作为标注或准入证据。这里不提交真实图片、生产主键、供应商凭证、
人工标签或准入结论。`runs/` 下的真实输入、输出和统计报告保持 git-ignore；没有真实
双标注与供应商运行时，B2.6 不能产出 `GO | EXTEND | NO_GO` 决策。

正式人工协作、冻结与 holdout 执行顺序见 [Q3 Calibration 与 Holdout 执行手册](q3-calibration-runbook.md)。

## 阶段 C execute 固定集与双盲评测

阶段 C 的真实 execute 固定集使用
[`stage-c-recovery-execute-v1.json`](../manifests/stage-c-recovery-execute-v1.json)，并以
[`stage-c-recovery-evaluation-v1.json`](../schemas/stage-c-recovery-evaluation-v1.json) 校验。
它从阶段 B 的 `q0-q2-baseline-v2` 选择 18 个脱敏 fixture，每个 fixture 固定 3 次独立
generation，共 54 个基础输出。质量任务重试、局部修复和全局重生成均不得增加这个基础
generation 分母。

执行时先在 calibration split 跑完、完成双评分和仲裁，并冻结 prompt、模型、价格、质量
policy、恢复 policy 和比较阈值的 hash。冻结后只允许一次性运行 holdout；任何配置变动、
fixture/hash 漂移或缺失问题组都使本轮保持 `EXTEND`，必须新建版本后重跑。

真实 run 通过固定 runner 启动；评测租户必须已由双人复核冻结为 `execute`，runner 不会修改
该租户配置，也不会接受 fake 或隔离克隆配置：

```sh
cd apps/api
uv run python scripts/run_stage_c_execute_fixed_set.py \
  --label <run-label> --tenant-id <frozen-eval-tenant> \
  --out runs/stage-c/<run-label>/calibration \
  --split calibration \
  --execute --mode real --recovery-mode execute --no-isolate
```

runner 始终校验完整 frozen manifest 的 18 个 fixture/54 个基础输出，但每次只接受一个显式
split：calibration 为 39 个输出，holdout 为 15 个输出。必须先完成 calibration 的双盲评分、
仲裁和配置冻结，才能以新的 run 标签执行 `--split holdout`；禁止一次性跨 split 执行。空的
run 目录或每输出超过 3 个候选时，会在供应商调用前失败。它在 git-ignore 的
`runs/stage-c/<run>/` 写入：

- `bindings.json`：仅供运行负责人使用的 scene/asset 内部绑定；
- `blind-panels/` 与 `blind-panels.json`：随机 `panel-xxxxxx` 文件和盲评清单，不含原资产
  ID、候选动作、供应商 request ID、对象路径或 URL；
- `reveal-map.json`：panel 到候选/动作/资产/供应商请求的受限映射，仅在两名评分员完成独立
  评分和仲裁后才可读取。

主候选直接通过时只有 1 个真实 panel；产生 repair 或重生成时最多 3 个。runner 不会把自然
generation 猜测为某个问题组，11 类问题的受控故障重放映射必须在正式裁决中单独留证。

### Calibration 双盲评分与仲裁

运行负责人使用内部 `bindings.json` 和不可变恢复决策生成两份独立评分表。命令只导出安全
问题组，不接受 `reveal-map.json`；揭盲文件在两名评分员完成评分和仲裁定稿前不得读取。
默认 alias 固定为 `rater-a`、`rater-b`、`lead-01`：

```sh
cd apps/api
uv run python scripts/build_stage_c_annotation_sheet.py prepare \
  --blind-panels runs/stage-c/stage-c-calibration-v1/calibration/blind-panels.json \
  --bindings runs/stage-c/stage-c-calibration-v1/calibration/bindings.json \
  --out-dir runs/stage-c/stage-c-calibration-v1/annotation
```

分别把 `rater-a.csv`、`rater-b.csv` 及 `calibration/blind-panels/` 交给对应评分员，双方不可
查看对方表格。评分员不得修改身份、分层、问题组、panel ID 或图片路径，只填写各 panel 的
三列评分、`final_selection` 和可选 `note`：

| 字段 | 取值 | 判断口径 |
| --- | --- | --- |
| `deliverable` | `1` / `0` / `unknown` | 图片整体是否可直接交付；`1` 表示可交付 |
| `target_issue_improved` | `1` / `0` / `unknown` | `target_issue_group` 所述问题是否消除或明显改善；`1` 表示改善 |
| `protected_region_drift` | `1` / `0` / `unknown` | 非目标保护区域是否出现有害漂移；`1` 表示有漂移 |
| `final_selection` | 当前行 panel ID / `none` / `unknown` | 选择最佳可交付 panel；均不可交付填 `none`，无法判断填 `unknown` |

空白不是 `unknown`。两份表每个评分格都必须显式填写；任何空格、错 alias、错 panel、行顺序
或身份字段漂移都会失败。两份完整评分表收齐后生成分歧表：

```sh
uv run python scripts/build_stage_c_annotation_sheet.py compare \
  --rater-a-sheet runs/stage-c/stage-c-calibration-v1/annotation/rater-a.csv \
  --rater-b-sheet runs/stage-c/stage-c-calibration-v1/annotation/rater-b.csv \
  --adjudication-out runs/stage-c/stage-c-calibration-v1/annotation/adjudication.csv
```

`lead-01` 仅处理 `adjudication.csv` 中的分歧行。每一行都必须重新填写全部 panel 的三项评分
及 `final_selection`，不能只填写发生分歧的单元格。若分歧数为 0，保留只有表头的
`adjudication.csv`。完成后定稿：

```sh
uv run python scripts/build_stage_c_annotation_sheet.py finalize \
  --rater-a-sheet runs/stage-c/stage-c-calibration-v1/annotation/rater-a.csv \
  --rater-b-sheet runs/stage-c/stage-c-calibration-v1/annotation/rater-b.csv \
  --adjudication-sheet runs/stage-c/stage-c-calibration-v1/annotation/adjudication.csv \
  --annotations-out runs/stage-c/stage-c-calibration-v1/annotation/annotations.json
```

所有评分中间件和真实定稿均留在 git-ignore 的 `runs/`。`finalize` 成功后才可由运行负责人
读取 reveal map、计算分组指标并冻结 calibration 配置；评分员和仲裁员不参与揭盲。

定稿 annotation 的 SHA-256 冻结后，运行负责人使用四个显式 hash 执行揭盲评分。脚本会把
annotation、reveal、bindings、manifest、数据库 scene/asset/attempt/report/decision 严格
配对；任一输入或身份漂移都会在输出前失败：

```sh
uv run python scripts/score_stage_c_recovery_calibration.py \
  --annotations runs/stage-c/stage-c-calibration-v1/annotation/annotations.json \
  --reveal-map runs/stage-c/stage-c-calibration-v1/calibration/reveal-map.json \
  --bindings runs/stage-c/stage-c-calibration-v1/calibration/bindings.json \
  --manifest eval/manifests/stage-c-recovery-execute-v1.json \
  --expected-annotations-sha256 1ed02cd60ffbc406b7ad750272e91a37e2e1991f05a41758ccce5e49011f5b33 \
  --expected-reveal-map-sha256 b73ef0deebe143d42adc0200eeda716e3a5f72ddfec970a88b10ab5a993c1a0b \
  --expected-bindings-sha256 dd6dcadf5c71418718c0278b067fdc2f64a4f7eabad9010c69fa53d39d65fdaa \
  --expected-manifest-sha256 244c3059f2c48c5b51c3bf16c0781915d2f1833a5236a80df37445d1d7c5d1cf \
  --out runs/stage-c/stage-c-calibration-v1/calibration-summary.json
```

输出遵循
[`stage-c-recovery-calibration-summary-v1.json`](../schemas/stage-c-recovery-calibration-summary-v1.json)，
只包含聚合后的 action、人工质量、选图、成本、时延、provenance 和覆盖率指标，不包含
scene/asset/attempt/report/decision ID、对象路径、URL、Prompt 或供应商 request。合法的一次
`quality_vlm_response_invalid` 补偿调用单独计数；超出冻结预算或成功后再次付费才计为重复
调用。缺失 usage 的调用成本记为未知，不得补 0。calibration summary 固定保持 `EXTEND`，
直到受控故障重放、配置冻结和一次性 holdout 另行完成。

人工定稿使用
[`stage-c-recovery-human-annotation-v1.json`](../schemas/stage-c-recovery-human-annotation-v1.json)：
每个基础输出记录 1-3 个真实 panel 的可交付性、目标问题改善、保护区漂移与最终选择；主候选
直接通过时只有 1 个 panel，不得伪造候选。两位评分员
分别完成全行；任一缺格或分歧必须由仲裁员给出完整 final 行。`unknown`、`none`、缺失问题组
或无法揭盲的 panel 均不得被统计为通过。合成格式样例见
[`stage-c-recovery-human-annotation-v1.example.json`](stage-c-recovery-human-annotation-v1.example.json)，
它不是评测证据。

运行结果必须覆盖固定集声明的 11 类恢复/故障/对抗问题组。自然 generation 未出现的组只能
通过已记录的受控故障重放补齐；不能把未观察到的问题当作通过，也不能把 B2 的 30 输出
shadow pilot 当作阶段 C 准入样本。全部分组、holdout、成本、P95、无结果率与人工分歧具备
完整证据前，阶段 C 结论保持 `EXTEND`，生产模式维持 `off`/`plan_only`。

### Calibration 失败归因与 Holdout 门禁

`calibration-summary.json` 冻结后，用其 SHA-256 和前述四份输入 hash 导出逐例失败归因。
导出器只保留 case/output/panel alias、候选 action、稳定 reason code、Q0-Q3 决策与 issue
code、人工终值；不输出内部 scene/asset/report/decision ID、URL、对象路径、Prompt 或
供应商 request：

```sh
uv run python scripts/audit_stage_c_recovery_calibration.py \
  --summary runs/stage-c/stage-c-calibration-v1/calibration-summary.json \
  --annotations runs/stage-c/stage-c-calibration-v1/annotation/annotations.json \
  --reveal-map runs/stage-c/stage-c-calibration-v1/calibration/reveal-map.json \
  --bindings runs/stage-c/stage-c-calibration-v1/calibration/bindings.json \
  --manifest eval/manifests/stage-c-recovery-execute-v1.json \
  --expected-summary-sha256 0cc99e1e8d6c4f9ee22f5881e5dfcd8241866cc8a9b3e10114d86e227d42c4e5 \
  --expected-annotations-sha256 1ed02cd60ffbc406b7ad750272e91a37e2e1991f05a41758ccce5e49011f5b33 \
  --expected-reveal-map-sha256 b73ef0deebe143d42adc0200eeda716e3a5f72ddfec970a88b10ab5a993c1a0b \
  --expected-bindings-sha256 dd6dcadf5c71418718c0278b067fdc2f64a4f7eabad9010c69fa53d39d65fdaa \
  --expected-manifest-sha256 244c3059f2c48c5b51c3bf16c0781915d2f1833a5236a80df37445d1d7c5d1cf \
  --out runs/stage-c/stage-c-calibration-v1/calibration-audit.json
```

本轮真实 audit SHA-256 为
`9f5528a3172faf537024bbe80f3742545b1c7ac0bf076387ef8ff043bf875a8d`。逐输出计数为：
`q3_false_negative_primary=22`、`q3_false_positive_selected=15`、
`false_failure_primary_available=12`、`global_regeneration_no_human_benefit=24`、
`human_unknown=30`、`system_selection_mismatch=28`；没有观察到
`deterministic_human_disagreement`。这些分类可重叠，不能相加当作独立输出分母。

holdout runner 现在强制要求以下两个文件：

- `--calibration-summary`：由后续修正版 scorer 产生的
  `stage-c-recovery-calibration-summary-v2`，且 `calibration_verdict` 必须为
  `READY_FOR_HOLDOUT`；
- `--calibration-freeze`：符合
  [`stage-c-recovery-calibration-freeze-v1.json`](../schemas/stage-c-recovery-calibration-freeze-v1.json)
  的双人批准文件，冻结 summary、annotation、reveal、bindings、manifest、renderer
  snapshot 与 recovery 配置 hash。

未来只有新 calibration 达标并完成上述冻结后，才可执行：

```sh
uv run python scripts/run_stage_c_execute_fixed_set.py \
  --label <new-holdout-run-label> --tenant-id <frozen-eval-tenant> \
  --out runs/stage-c/<new-holdout-run-label>/holdout \
  --split holdout \
  --calibration-summary runs/stage-c/<calibration-run>/calibration-summary.json \
  --calibration-freeze runs/stage-c/<calibration-run>/calibration-freeze.json \
  --execute --mode real --recovery-mode execute --no-isolate
```

门禁先于输出目录、数据库和供应商调用校验。当前
`stage-c-recovery-calibration-summary-v1` 固定为 `EXTEND`，不能生成有效 freeze，也不能
进入 holdout；calibration split 反向拒绝两个 holdout 专用参数。
