# RENDER-001 步骤 9：双盲 PBR 评分揭盲汇总

- 日期：2026-07-19
- 原始 CSV：`apps/api/runs/render-001-step9-blind/scores-pbr.csv`（由 `scores-template.csv` 锁定）
- 揭盲密钥：`apps/api/runs/render-001-step9-blind/reveal-key.json`
- 机器汇总：`apps/api/runs/render-001-step9-blind/scores-summary.json`
- 关联：[盲评入口](render-001-step9-blind-scoring.md) · [成本与许可](render-001-step9-cost-license.md)

## 1. 仲裁

评分员 A/B 在全部 panel、全部维度上分差均为 0（分值完全一致），**无需第三人仲裁**。

## 2. 揭盲对照

| 面板 | 候选 | 夹具 | 五维均分 | 面板总分均值 |
|---|---|---|---|---:|
| S01 | blender | bedroom-compact-multi-opening | 结构1 / 材质3 / 灯光3 / 曝光5 / 交付3 | 3.00 |
| S02 | blender | living-rect-openings | 4 / 3 / 4 / 5 / 4 | 4.00 |
| S03 | three | bedroom-rect-pbr | 全 1 | 1.00 |
| S04 | blender | bedroom-rect-pbr | 3 / 3 / 4 / 4 / 3 | 3.40 |
| S05 | blender | living-l-shape | 3 / 3 / 4 / 4 / 4 | 3.60 |
| S06 | three | living-l-shape | 全 1 | 1.00 |
| S07 | three | living-rect-openings | 全 1 | 1.00 |
| S08 | three | bedroom-compact-multi-opening | 全 1 | 1.00 |

## 3. 按候选聚合与硬门槛

计划要求：平均分 ≥ 3.5，且任一维度平均分 ≥ 3.0。

| 候选 | 总分均值 | 结构 | 材质 | 灯光 | 曝光 | 交付 | 人工硬门槛 |
|---|---:|---:|---:|---:|---:|---:|---|
| blender | **3.50** | **2.75** | 3.00 | 3.75 | 4.50 | 3.50 | **FAIL**（结构 < 3.0） |
| three | **1.00** | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | **FAIL** |

## 4. 步骤 9 闭环结论

| 项 | 状态 |
|---|---|
| 匿名化编号 | 已完成 |
| 双盲填分 | 已完成 |
| 仲裁 | 不需要 |
| 成本估算 | 已完成（见 cost-license 文） |
| 许可证 / 部署审查 | 已完成（见 cost-license 文） |
| PBR 人工交付下限 | **两候选均未通过** |

含义：步骤 8 的结构/G-buffer/性能硬门槛虽已通过，但 **PBR 独立交付人工下限未过**，任一候选目前都不得因本轮盲评进入「推荐 GO」路径；选型结论见步骤 10。
