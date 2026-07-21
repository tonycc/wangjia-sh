# RENDER-001 分析报告

- 文档定位：历史审查修复版 run 分析，不是最终选型结论。
- run: `runs/render-001-remediation-full-benchmark-1`
- scores: `runs/render-001-step9-blind/scores-pbr.csv`
- mechanical_ok: `true`
- decision_hint: `MECHANICAL_PASS_REVIEW_REQUIRED`
- n_formal_ok/n_formal: `240/240`
- residual_ok: `true`
- repeatability_ok: `true`
- missing_peak_rss_count: `0`

说明：本报告的 `decision_hint` 只表示机械 hard gate 已通过，不等于 RENDER-001 最终 `GO`。`scores` 字段使用的是 2026-07-19 历史评分 CSV，仅用于验证 analyze CLI 可读取评分文件；修复版 PBR 盲评已在 `apps/api/runs/render-001-remediation-blind/scores-template.csv` 完成，本轮揭盲结论见 [修复版盲评评分汇总](./render-001-remediation-blind-scores.md)。最终选型已被后续家具权威结果更新，见 [渲染器决策报告](./render-001-renderer-decision.md) 与 [家具权威盲评揭盲汇总](./render-001-furniture-authority-blind-scores.md)。

## 修复版人工盲评结论（历史轮次）

- Blender：总分 **3.75**，但结构观感 **2.00**，未通过结构 ≥3.0 hard gate。
- Three：总分 **1.40**，未通过人工 hard gate。
- 最大评分员分差 **0**，无需仲裁。
- 机械 hard gate 已通过，但人工 PBR hard gate 未通过；该轮次当时结论为 **EXTEND**，RENDER-002 当时继续阻塞。后续已被家具权威最终双盲更新为 `GO`。

## 候选运行计数

- `blender`: ok=124 failed=0
- `three`: ok=124 failed=0

## 人工评分摘要

- `unknown`: count=16 average=2.0833

## 重复性

- `blender|bedroom-compact-multi-opening`: ok=True runs=20 pbr_ssim=0.9999999997290077 depth_diff=0.0 normal_diff=0.0
- `blender|bedroom-rect-pbr`: ok=True runs=20 pbr_ssim=1.0 depth_diff=0.0 normal_diff=0.0
- `blender|living-l-shape`: ok=True runs=20 pbr_ssim=1.0 depth_diff=0.0 normal_diff=0.0
- `blender|living-rect-openings`: ok=True runs=20 pbr_ssim=1.0 depth_diff=0.0 normal_diff=0.0
- `three|bedroom-compact-multi-opening`: ok=True runs=20 pbr_ssim=1.0 depth_diff=0.0 normal_diff=0.0
- `three|bedroom-rect-pbr`: ok=True runs=20 pbr_ssim=1.0 depth_diff=0.0 normal_diff=0.0
- `three|living-l-shape`: ok=True runs=20 pbr_ssim=1.0 depth_diff=0.0 normal_diff=0.0
- `three|living-rect-openings`: ok=True runs=20 pbr_ssim=1.0 depth_diff=0.0 normal_diff=0.0
