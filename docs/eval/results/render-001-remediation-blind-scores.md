# RENDER-001 审查修复版 PBR 盲评揭盲汇总

- 日期：2026-07-20
- 盲评包：`apps/api/runs/render-001-remediation-blind/`
- 来源跑批：`apps/api/runs/render-001-remediation-full-benchmark-1/`
- 评分文件：`apps/api/runs/render-001-remediation-blind/scores-template.csv`
- 揭盲文件：`apps/api/runs/render-001-remediation-blind/reveal-key.json`
- 轮次结论（历史）：**双候选均未通过 PBR 人工硬门槛；RENDER-001 当时继续 EXTEND，RENDER-002 当时保持阻塞。**

> 当前状态（2026-07-21 文档同步）：本轮之后已完成家具权威重设计、fresh 完整基准与最终双盲。最终结论见[渲染器选型决策报告](render-001-renderer-decision.md)与[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)：RENDER-001 `GO`，Blender 为唯一首选，RENDER-002 已解除阻塞且任务级计划待确认。

## 1. 评分规则

PBR 人工下限要求：

- 总分均值 ≥ 3.5；
- 任一维度均值 ≥ 3.0；
- 两名评分员任维度分歧 > 1 时需第三人仲裁。

本轮两名评分员所有面板、所有维度分差均为 **0**，无需仲裁。

## 2. 候选汇总

| 候选 | 总分均值 | 结构观感 | 材质可信度 | 灯光 | 曝光 | 整体可交付性 | 门槛结论 |
|---|---:|---:|---:|---:|---:|---:|---|
| Blender | **3.75** | **2.00** | 4.00 | 4.75 | 5.00 | 3.00 | **FAIL**：结构观感 < 3.0 |
| Three | **1.40** | **1.00** | 3.00 | 1.00 | 1.00 | 1.00 | **FAIL**：总分与多维度不足 |

## 3. 面板揭盲

| 面板 | 候选 | 夹具 | 总分 | 结构观感 | 材质可信度 | 灯光 | 曝光 | 整体可交付性 |
|---|---|---|---:|---:|---:|---:|---:|---:|
| S01 | Blender | bedroom-compact-multi-opening | 3.80 | 2.00 | 4.00 | 5.00 | 5.00 | 3.00 |
| S02 | Blender | bedroom-rect-pbr | 3.80 | 2.00 | 4.00 | 5.00 | 5.00 | 3.00 |
| S03 | Blender | living-rect-openings | 3.80 | 2.00 | 4.00 | 5.00 | 5.00 | 3.00 |
| S04 | Three | bedroom-compact-multi-opening | 1.40 | 1.00 | 3.00 | 1.00 | 1.00 | 1.00 |
| S05 | Three | bedroom-rect-pbr | 1.40 | 1.00 | 3.00 | 1.00 | 1.00 | 1.00 |
| S06 | Three | living-l-shape | 1.40 | 1.00 | 3.00 | 1.00 | 1.00 | 1.00 |
| S07 | Three | living-rect-openings | 1.40 | 1.00 | 3.00 | 1.00 | 1.00 | 1.00 |
| S08 | Blender | living-l-shape | 3.60 | 2.00 | 4.00 | 4.00 | 5.00 | 3.00 |

## 4. 决策影响

- 机械 hard gate 已在修复版 full benchmark 中通过：248/248 ok、formal 240/240 ok、RSS 无缺失、重复性全绿。
- PBR 人工 hard gate 仍未通过：Blender 总分已达 3.5 线，但结构观感只有 2.0；Three 仍不具备独立交付观感。
- 因此在本轮证据下，当时不能 `GO`，也不能创建或执行 RENDER-002。
- 由于 Blender 在机械指标、材质、灯光、曝光和整体可交付性上仍具备正向证据，本轮不是干净 `NO_GO`；本轮当时建议保持 **EXTEND**，下一轮只应聚焦 Blender 结构观感，而不是继续扩大渲染器范围。
