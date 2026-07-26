# Q3 Calibration 与 Holdout 执行手册

本手册用于 B2.6 的真实人工标注与质量模型评测。所有文件只使用 case/attempt alias，
图片保存在隔离对象存储或 git-ignore 的 `runs/`；不得将生产主键、用户图片、地址、
手机号、API key 或签名 URL 写入评测产物。

> 本轮 `q3-pilot-30-v1` 按用户确认跳过本手册的人工步骤，仅执行
> [`README.md`](README.md) 中的无人工 shadow pilot 汇总。以下内容为后续正式准入保留。

## 角色

| 角色 | 职责 | 不负责 |
| --- | --- | --- |
| 运行负责人 | 发起脱敏 Q3 shadow 跑批，导出预测与 attempt 留痕 | 修改标签、调整 holdout 结果 |
| 评分员 A/B | 独立查看效果图与控制图，填写各自列族 | 查看对方标签、修改模型配置 |
| 仲裁员 | 仅处理分歧或漏评行，填写完整 `_final` 列 | 改写原始 A/B 标签 |
| 评测负责人 | 根据 calibration 证据确定并冻结配置 | 在 holdout 后继续改 Prompt/阈值 |
| 准入评审 | B2.7 审阅统计与证据，签发结论 | 直接启用 hard gate |

## Calibration

1. 只选用 `quality-v2.json` 中 `split=calibration` 的 78 个 case；每个 case 运行 3 次
   独立 generation，共 234 个输出。holdout 的 30 个 case 在此阶段不得发给评分员、
   不得查看模型结果。
2. 用当前 Q3 shadow 配置对每个输出生成严格 `semantic-quality-report-v1` 报告和一条
   `quality_vlm` attempt。运行负责人导出以下脱敏文件：
   - `predictions.jsonl`：`case_id`、`output_ref` 和 `report`；
   - `attempts.jsonl`：`case_id`、`output_ref`、`split`、`attempt_type=quality_vlm`、
     `status`、`duration_ms`、`usage_json`、`unit_price_snapshot_json`、`json_valid`；
   - 实际效果图、whitebox、semantic、instance 图：只放在隔离评测目录，供人工查看。
3. 生成标注表后，评分员 A/B 分别填写 `_a`/`_b` 列。留白不是通过；任何分歧或漏评行
   必须由仲裁员填齐整行 `_final` 列。

```sh
cd apps/api
uv run python scripts/build_q3_annotation_sheet.py \
  --attempt-alias <calibration-run-alias> --out runs/q3/calibration/sheet.csv

uv run python scripts/build_q3_annotation_sheet.py --adjudicate \
  --sheet runs/q3/calibration/sheet.csv --rater-a <alias-a> --rater-b <alias-b> \
  --adjudicator <alias-adjudicator> \
  --annotations-out runs/q3/calibration/annotations.jsonl \
  --disagreements-out runs/q3/calibration/disagreements.csv
```

4. 填写 `q3-evaluation-config-v1`。`model_config_hash` 是任务创建时冻结的、去密钥模型
   快照 canonical SHA-256；不能以模型名称替代。初始配置可 `frozen=false`，但每次
   calibration 打分都必须保存当次 config 文件和输出 summary。

```sh
uv run python scripts/score_q3_semantic.py \
  --annotations runs/q3/calibration/annotations.jsonl \
  --predictions runs/q3/calibration/predictions.jsonl \
  --attempts runs/q3/calibration/attempts.jsonl \
  --config runs/q3/calibration/evaluation-config.json \
  --split calibration --out runs/q3/calibration/summary.json
```

5. 根据 calibration summary 调整 Prompt、模型或阈值。任何变化都产生新的配置文件和新
   summary；不得覆写旧 evidence。阈值、Prompt、模型或 schema 有变化时，旧 calibration
   只作为历史证据，不能和新配置合并。

## Freeze 与 Holdout

1. 评测负责人选定 calibration 配置后，复制为新的 holdout config：`mode=holdout`、
   `frozen=true`，并保留完全相同的 Prompt/model/schema/policy/threshold/低置信度值。
2. 将冻结 config 的内容 hash、calibration summary 路径、评测负责人和冻结时间写入
   评测证据记录。此后不得修改该文件；修改即视为新 calibration 周期。
3. 只此一次运行 30 个 holdout case × 3 次独立 generation，共 90 个输出，使用同样的
   标注、导出和评分命令，仅将路径和 `--split` 改为 `holdout`。
4. scorer 会拒绝未冻结或缺项的 holdout config、跨 split 户型族、预测/attempt 漏配、
   重复输出和非 `quality_vlm` attempt。出现任一错误先修正数据链路，不得删行凑分母。

## 交付给 B2.7 的证据

- calibration 与 holdout 的 config、summary、annotations、predictions、attempts 的内容 hash；
- 每字段 precision、recall、F1、误杀/漏检、UNKNOWN、低置信度与分层样本数；
- JSON 有效率、调用成功率、P50/P95、成本与错误码分布；
- 标注分歧数量、仲裁完成率及所有 `UNKNOWN` 的数量；
- 保留或淘汰的配置记录，以及最终 `GO | EXTEND | NO_GO` 决策。

不能用美观度抵消结构指标；B2 保持 shadow，B2.7 结论本身也不自动开启 hard gate。
