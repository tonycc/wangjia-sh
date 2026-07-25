# AI-RENDER-300:阶段 B1 评测报告(Q0-Q2 评测基础)

> 日期:2026-07-26
> 范围:阶段 B1(确定性质量基础:Q0 输入一致性、Q1 技术质量、Q2 图像伪影 shadow 规则、固定评测集、统计体系)
> 设计依据:[阶段 B:AI 渲染质量评测与结构语义裁决设计](../specs/2026-07-26-ai-render-stage-b-quality-evaluation-design.md)(§6.5 统计口径为绑定口径)
> 实施计划:[AI-RENDER-300 实施计划](2026-07-26-task-ai-render-300-evaluation-q0-q2-implementation-plan.md)

## 0. 结论声明(冻结)

**仅内部测试,不构成生产准入。**

本报告的全部数字是 shadow 规则的评测证据与统计机械的验收证据。B1 的任何规则
不改变 selected、场景状态、配额、通知和用户结果(§14 决定 #2/#3);生产准入结论
属于 B2(Q3 结构语义)之后的单独决策,且以「真实模型全量评测 + 双评分员人工
标注」完成为前置——该前置在本报告签发时**未完成**(见 §7)。

## 1. B1 交付物清单

| 交付物 | 位置 | 状态 |
|---|---|---|
| 报告/schema/hash 契约 | `app/domains/rendering/quality_report.py`,`eval/schemas/*.json` | 完成(B1.1) |
| 报告持久化(insert-only、幂等唯一) | `render_quality_reports` 表 + `quality_service.py` + migration `260726_render_quality_reports` | 完成(B1.2) |
| Q0 输入一致性报告 | `quality_rules/q0_input.py` | 完成(B1.3) |
| Q1 技术质量报告(与旧 hard check 无漂移) | `quality_rules/q1_technical.py` | 完成(B1.4) |
| Q2 图像伪影 shadow 规则(5 条) | `quality_rules/q2_artifacts.py` | 完成(B1.5) |
| 异步 shadow 接入(独立 quality queue) | `app/workers/quality_tasks.py` + pipeline outbox | 完成(B1.6) |
| 固定评测集(108 case、户型隔离 78/30)+ 标注流程 | `eval/manifests/quality-v2.json`,`eval/negatives/manifest.json`,`scripts/build_annotation_sheet.py` | 完成(B1.7,v2 再冻结) |
| 统计层(Wilson 单侧 95%、分层、误杀/漏检、样本不足) | `scripts/eval_lib.py`(新增统计段) | 完成(B1.8) |
| Q1/Q2 规则表现 harness | `scripts/score_quality_rules.py` | 完成(B1.8) |

## 2. 统计口径(§6.5 绑定条款的落地点)

- **置信区间**:Wilson score 区间,z=1.6449(标准正态 0.95 分位)。口径约定
  (冻结于 `eval_lib.wilson_interval` docstring):「率须 ≥ 门槛」的指标(通过率、
  检出率、技术成功率)报告**单侧 95% 下界**;「率须 ≤ 门槛」的指标(误杀率、
  漏检率、UNKNOWN 占比)报告**单侧 95% 上界**。
- **样本不足**:`MIN_SAMPLE_V1 = 30`(`min-sample-v1`,版本化)。分母 < 30 的格子
  输出 `INSUFFICIENT_SAMPLE` 哨兵——`estimate`/`ci_bound` 一律置哨兵,
  **不得把点估计包装为准入结论**;分子/分母作为计数事实保留。
- **分母纪律**:一次独立 generation provider 调用产生的独立 attempt/asset 记一个
  样本;样本身份 = `(case_id, output_index)`。质量任务重试、同一报告重复投递、
  重复读取不增加分母(identity 去重,首行为准);不同 output 即使内容相同、
  `report_hash` 相同,仍按不同 generation attempt 分别计数。
- **误杀/漏检**:误杀率(FPR)= 干净样本中规则误报比例,分母只含可判干净样本;
  漏检率(FNR)= 缺陷样本中规则漏报比例,分母只含可判缺陷样本;UNKNOWN 不进
  FPR/FNR 任一分母,单独以「全样本 UNKNOWN 占比」报告。
- **分层**:按 manifest strata 六维(space_type / layout_shape / camera / occlusion /
  style / aspect)全量输出;calibration 与 holdout 始终分块报告。

## 3. 验收门槛逐项核对(计划 §7)

| 门槛 | 状态 | 证据 |
|---|---|---|
| ≥100 case,每配置每 case ≥3 次输出 | 达成(corpus 层面) | `quality-v2.json`:108 case,`outputs_per_case=3`(B1.7) |
| calibration/holdout 按户型隔离 | 达成 | split 由 family 序号的 SHA-256(带 salt)决定,同 family 永不跨侧;78 calibration / 30 holdout;`tests/eval/test_eval_corpus.py` 钉住 |
| 报告 canonical hash 稳定、insert-only、重复执行幂等 | 达成 | B1.1/B1.2 测试钉住(canonical 文档排除运行事实;唯一幂等键;重复执行同 hash) |
| 父记录删除不级联删除报告 | 达成 | B1.2 migration/repository 无删除级联,测试钉住 |
| Q0/Q1 与现有生产硬检查无行为漂移 | 达成 | B1.4 兼容适配:`map_legacy_issues_to_report_codes` + `legacy_outcome_consistent_with_report`;线框旧 hard check 一行未动(`tests/domains/test_wireframe_leak.py` 继续钉死) |
| 每条 Q2 规则有正负样本、误杀率和漏检率 | **部分达成** | 程序化正负样本:8 负样本(逐条期望码)+ 3 干净正样本,全检出、零误杀(§5);人工标注真值下的误杀/漏检:统计机械就绪并已知答案测试通过,真实标注数据**待真实评测 run**(§7) |
| 所有指标包含分子、分母和单侧 95% 置信区间 | 达成 | `summary.json` 全部比例指标四要素齐备(分子/分母/点估计/单侧界) |
| 分母按独立 generation 输出计算 | 达成 | harness `(case_id, output_index)` identity 去重;重复标注行/重复投递不增分母(测试钉住) |
| 样本不足明确输出 `INSUFFICIENT_SAMPLE` | 达成 | 见 §5/§6:24 样本的 fake run 全部比例格子如实输出哨兵 |
| 新规则只 shadow,不改变 selected、状态、配额、通知 | 达成 | Q2 `evaluate_q2_artifacts` 无异常路径、只写报告;quality worker 独立队列;B1.6 测试钉住 |
| provenance 可从资产追溯到报告和冻结输入 | 达成 | B1.6:content hash 条件更新 + 冻结输入 hash 链(canonical_json_sha256 单点) |
| 全量 pytest、ruff、migration 和 smoke 全绿 | 达成 | §8 阶段末验证原始输出 |
| B1 报告明确声明「仅内部测试,不构成生产准入」 | 达成 | §0 逐字声明 |

## 4. Q0-Q2 不能判断的问题清单(退出条件,明确列出)

B1 的 Q0(输入一致性)、Q1(技术质量)、Q2(像素伪影)**不能**判断以下任何一项——
这些问题在 B1 出口**没有任何防线**,属于 B2(Q3 结构语义)的范围:

1. **空间类型**:成图呈现的空间与目标 room_type 是否一致(卧室渲成客厅等)。
2. **门窗数量与方位**:当前机位可见门窗是否全部召回、有无多生/漏生门窗、
   门窗在画面中的方位与位置是否正确。Q1/Q2 只看像素统计,不看开口语义;
   既有「开口匹配集」打分表(`eval_lib.opening_score_rows`)是人工评审工具,
   不是自动闸。
3. **核心家具**:核心家具类别是否齐全、主要位置是否正确、家具有无漂移/替换。
4. **机位与构图**:相机位置、朝向、horizon、构图安全区是否符合冻结机位。
5. **结构漂移**:墙体、隔断、承重柱等结构性元素的位置/形状漂移
   (`quality_structure_*` 码族在 B1 只有前缀登记,没有任何规则产生它们)。
6. **美观度/风格保真**:风格是否贴合所选模板、材质与软装是否美观(B1 只有
   留白的人工评分列,无自动结论)。

## 5. Q2 规则表现:程序化正负样本(真实执行,无需人工标签)

harness:`uv run python scripts/score_quality_rules.py --mode negatives --out runs/b1-negatives`
(产物:`runs/b1-negatives/summary.json` / `report.md` / `evaluations.csv`;`runs/` git-ignore)。

样本:8 个程序化负样本(逐条带期望 issue 码,内容 hash 进仓库清单)+ 3 个干净
正样本(与负样本同族噪声基底 ×2、可接受暗图 ×1)。真值 = 清单期望码/干净,
无 UNKNOWN。执行结果(`tests/scripts/test_score_quality_rules.py` 同步钉住):

- **检出(灵敏度 proxy)**:8/8 负样本全部按期望码检出,含规则边界纪律——
  整图截断文件由 Q1 `quality_technical_decode_failed` 裁决,Q2 不重复裁决;
  整幅纯色由 Q1 `quality_technical_blank` 裁决,Q2 边框规则按设计抑制。
- **误杀(干净样本 fire rate)**:3/3 干净正样本**零误杀**(无任何规则触发)。
- **置信区间**:逐码分母为 1-2(负样本)、3(干净样本),远低于
  `MIN_SAMPLE_V1=30`——所有逐码比率格子如实输出 `INSUFFICIENT_SAMPLE`。
  这正是哨兵的意义:8+3 个程序化样本证明「规则能按期望点火、不误伤同族
  干净图」,**不能**证明任何比率门槛;比率门槛证据必须来自人工标注的
  全量评测(§7)。

| 规则码 | 检出(负样本) | 误杀(干净样本) |
|---|---|---|
| `quality_wireframe_leak_global` | 1/1 检出(比率:INSUFFICIENT_SAMPLE) | 0/3(INSUFFICIENT_SAMPLE) |
| `quality_wireframe_leak_local` | 1/1 检出(同上) | 0/3(同上) |
| `quality_technical_overexposed` | 1/1 检出(同上) | 0/3(同上) |
| `quality_technical_underexposed` | 1/1 检出(同上) | 0/3(同上) |
| `quality_technical_abnormal_border` | 1/1 检出(同上) | 0/3(同上) |
| `quality_technical_corruption` | 1/1 检出(同上) | 0/3(同上) |
| `quality_technical_blank`(Q1) | 1/1 检出(同上) | 0/3(同上) |
| `quality_technical_decode_failed`(Q1) | 1/1 检出(同上) | 0/3(同上) |

> 注:`quality_technical_format_mismatch`(Q1)**没有**程序化负样本——
> 8 个负样本不覆盖该码,上表没有它的行是「证据缺席」,不是「验证失败」;
> 其规则行为由 Q1 无漂移测试(`tests/domains/rendering/test_quality_q1.py`)
> 钉住,真实格式不符样本的误杀/漏检随 §7 人工标注数据补齐。

## 6. 端到端机械验证:FakeRenderer 合成 run(标签来源:程序化)

链路:`run_eval.py --tier full --renderer fake`(8 case = 6 calibration + 2 holdout,
3 repeats,66 attempts 全 SUCCEEDED)→ 程序化标签 → `score_quality_rules.py
--mode labeled`。产物:`runs/b1-full-fake-score/summary.json`。

**标签来源(必须如实阅读以下数字)**:FakeRenderer 输出为构造性均匀灰图
(0x80 中灰),标签为程序化生成(`rater_alias=programmatic-a/b`,
adjudication note 注明),**不是人工评审**。本 run 验证的是统计机械本身:
字节定位、标签 join、split/分层过滤、工程指标装配、哨兵行为。

**已知口径冲突(如实记录,不粉饰)**:FakeRenderer 的均匀灰图恰好命中 Q1
`quality_technical_blank` 的生产口径(灰度方差 0 < `blank_min_variance=16`)——
它是「占位图」而非「干净照片」,程序化标签却按构造意图记 pass,于是
`quality_technical_blank` 出现 24/24 的「误杀」。这不是规则 bug,也不是
统计 bug,而是**合成标签与真实判定口径的固有张力**:它恰好证明了
「误杀率 = 规则判定 × 独立真值」的语义被正确执行(真值与规则不一致时,
分子如实计数)。Q2 各规则(本任务的校准对象)在 24 个样本上零触发。
真实评测 run 的产物是模型照片,不存在此冲突。

- **分块**:overall 24 样本;calibration 18 / holdout 6,分开报告;
  分层桶正确(living_room 18 / bedroom 6;逐维六维全量输出于 summary.json)。
- **规则表现**:Q2 全族 0 误杀、0 漏检(真值无缺陷);Q1
  `quality_technical_blank` 24/24「误杀」(见上口径冲突);全部比率格子
  因 24 < 30 输出 `INSUFFICIENT_SAMPLE`——点估计未出现在任何格子里,
  哨兵行为端到端成立。
- **工程指标**:技术成功率 66/66,单侧 95% 下界 0.9606;P50 24ms / P95 25ms
  (fake renderer 本地占位,不代表供应商时延);成本「无单价快照」
  (fake 无单价,如实标注而非 0)。

## 7. 未完成前置(诚实清单):真实模型全量评测 + 人工标注

以下两项是任何「生产准入」主张的硬前置,本报告签发时**未完成**:

1. **真实模型全量固定评测**:108 case × 3 输出 × DB 已审核 wan2.7 配置
   (约 324 次独立 generation)。本环境无供应商密钥且会产生真实费用,
   不可在此执行;§9 runbook 给出完整可复跑命令。
2. **双评分员人工标注与仲裁**:对真实 run 的 324 个输出按
   `TECHNICAL_SCORE_COLUMNS` 八格双评 + 仲裁,产出 human-annotation-v1
   JSONL,再经 harness 产出**有真实分子分母的**误杀率/漏检率/UNKNOWN 占比。

在上述数据存在之前,Q2 全部规则保持 shadow;`Q2_THRESHOLDS_V1` 为 INITIAL
未校准阈值(校准后升 `Q2_THRESHOLD_VERSION`)。另注:`eval_corpus.STYLE_NAMES`
中 cream/log_wood/new_chinese 尚无生产风格模板(代码内 TODO(B1.8) 已留痕)——
真实跑批装配时需先补模板或显式降级映射,禁止静默换成默认风格。

## 8. 阶段末全量验证(原始输出)

```text
$ uv run pytest -q
1743 passed, 143 warnings in 258.49s

$ uv run ruff check app tests scripts
All checks passed!

$ uv run alembic upgrade head
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
(exit 0——当前 head 已含 260726_render_quality_reports,幂等通过)

$ uv run python scripts/run_eval.py --tier smoke --renderer fake --label b1-ci --out runs/b1-ci
[eval] b1-ci: attempts={'SUCCEEDED': 11}, 15 opening rows -> runs/b1-ci
```

## 9. 真实全量评测 runbook(生产准入前置的执行手册)

以下命令在**有 DB 已审核 wan2.7 模型配置**的环境执行;禁止通过命令行传明文
密钥(计划 §6.2)——`--use-default-model` 从 DB 租户默认模型实体读取。
`runs/` 全目录 git-ignore,产物不入库。

```sh
cd apps/api

# 0) 语料与生成器一致性(CI 口径;漂移即停)
uv run python scripts/build_eval_corpus.py --check

# 1) 全量固定评测(108 case × 3 输出;真实供应商调用,注意 RPM/日配额,
#    --sleep/--retries 吸收限流;失败原因如实进 run.json scene_failures)
uv run python scripts/run_eval.py --tier full --renderer real \
    --use-default-model --repeats 3 --sleep 1.0 --retries 3 \
    --label b1-baseline-run1 --out runs/b1-baseline-run1
# 注意:run_eval.py 当前从 eval/fixtures/ 顶层读夹具;对 108-case 冻结语料
# 跑批需先将 eval/fixtures/generated/*.json 作为输入集(复制或软链到
# eval/fixtures/,或按本报告 §10 的后续项给 run_eval 加 --fixtures-dir)。

# 2) 程序化负样本(无人工成本,先跑)
uv run python scripts/score_quality_rules.py --mode negatives --out runs/b1-negatives

# 3) 生成空白标注表(108 case × 3 = 324 行)
uv run python scripts/build_annotation_sheet.py \
    --manifest eval/manifests/quality-v2.json \
    --attempt-alias b1-baseline-run1 --out runs/annotation/sheet.csv

# 4) 双评分员各自填写 _a/_b 八格(对照 runs/b1-baseline-run1/assets/ 产物);
#    仲裁员对分歧行填 _final,合并回全表。

# 5) 仲裁汇总 → human-annotation-v1 JSONL + 分歧表
uv run python scripts/build_annotation_sheet.py --adjudicate \
    --sheet runs/annotation/sheet.csv --rater-a <alias-a> --rater-b <alias-b> \
    --adjudicator <alias-lead> \
    --annotations-out eval/annotations/q0-q2-baseline-v2.annotations.jsonl \
    --disagreements-out runs/annotation/disagreements.csv

# 6) 规则表现统计(calibration/holdout/总体/六维分层;分子分母+单侧 95% Wilson)
uv run python scripts/score_quality_rules.py --mode labeled \
    --run runs/b1-baseline-run1 --manifest eval/manifests/quality-v2.json \
    --annotations eval/annotations/q0-q2-baseline-v2.annotations.jsonl \
    --attempt-alias b1-baseline-run1 --out runs/b1-baseline-run1-score

# 7) 复核:summary.json 中 calibration 与 holdout 分块齐备;任一格
#    INSUFFICIENT_SAMPLE 即扩样,不得按点估计放行。
```

## 10. 已知限制与后续项

- `run_eval.py` 的 fixtures 目录硬编码为 `eval/fixtures/` 顶层(读不到
  `generated/` 子目录)——真实跑批需显式给夹具集(本报告 fake run 以
  临时 fixtures 目录 + `run_eval.FIXTURES_DIR` 覆盖执行,产物与正式
  `--out` 布局完全一致)。后续项:给 run_eval 加 `--fixtures-dir` 参数。
- Q2 阈值为 INITIAL(`q2-thresholds-v1`),校准数据(§7 人工标注)回来前
  不为召回付误杀成本;校准即升版本,旧报告凭版本号可解释。
- corruption 规则已知误报面(均匀墙面/天空偏离全局均值可能命中)已在
  模块 docstring 留痕,待标注集量化。
- FakeRenderer 工程指标(P50/P95、成功率)只证明装配管线,不代表供应商
  行为;真实时延/成功率/成本以 §9 run 的 run.json 为准。FakeRenderer 产物
  命中 Q1 blank 生产口径(§6 口径冲突)——它不能做「干净照片」替身,
  干净样本语料只有 §5 的 3 个程序化正样本。
- 风格模板缺口(cream/log_wood/new_chinese)见 §7;真实跑批前必须解决。
