# RENDER-001 家具权威盲评揭盲汇总

- 日期：2026-07-20
- 原始锁定评分：`apps/api/runs/render-001-furniture-authority-blind/scores-pbr.csv`
- 机器汇总：`apps/api/runs/render-001-furniture-authority-blind/scores-summary.json`
- 揭盲键：`apps/api/runs/render-001-furniture-authority-blind/reveal-key.json`
- 机械证据：`apps/api/runs/render-001-furniture-authority-full-benchmark-1/summary.json`
- 结论：**Blender 通过 PBR 人工硬门槛；Three.js 未通过。**

## 1. 数据校验

- 8 个面板 × 2 名评分员，共 16 行，五个维度均为 1–5 整数；
- A/B 两名评分员所有面板、所有维度分差为 0；
- 最大分差 0，不需要第三人仲裁；
- 评分锁定后才读取 `reveal-key.json`。

## 2. 候选汇总

| 候选 | 总均分 | 结构观感 | 材质可信度 | 灯光 | 曝光 | 整体可交付性 | 人工门槛 |
|---|---:|---:|---:|---:|---:|---:|---|
| Blender | **4.40** | **3.25** | 5.00 | 5.00 | 5.00 | 3.75 | **PASS** |
| Three.js | **2.20** | 3.00 | 4.00 | **1.00** | **1.00** | **2.00** | **FAIL** |

门槛为总均分 ≥ 3.5 且任一维度均值 ≥ 3.0。Blender 全部满足；Three.js 的总分、灯光、曝光和整体可交付性不满足。

## 3. 面板揭盲

| 面板 | 候选 | 夹具 | 总分 | 结构 | 材质 | 灯光 | 曝光 | 可交付性 |
|---|---|---|---:|---:|---:|---:|---:|---:|
| S01 | Blender | `bedroom-compact-multi-opening` | 4.60 | 4 | 5 | 5 | 5 | 4 |
| S02 | Blender | `bedroom-rect-pbr` | 4.40 | 3 | 5 | 5 | 5 | 4 |
| S03 | Blender | `living-rect-openings` | 4.60 | 4 | 5 | 5 | 5 | 4 |
| S04 | Three.js | `bedroom-compact-multi-opening` | 2.20 | 3 | 4 | 1 | 1 | 2 |
| S05 | Three.js | `bedroom-rect-pbr` | 2.20 | 3 | 4 | 1 | 1 | 2 |
| S06 | Three.js | `living-l-shape` | 2.20 | 3 | 4 | 1 | 1 | 2 |
| S07 | Three.js | `living-rect-openings` | 2.20 | 3 | 4 | 1 | 1 | 2 |
| S08 | Blender | `living-l-shape` | 4.00 | 2 | 5 | 5 | 5 | 3 |

S08 单面板结构分为 2，但协议门槛按候选维度均值判断；Blender 四夹具结构均值为 3.25，达到 ≥3.0。该局部弱项应作为 RENDER-002 的回归样例保留，不构成 RENDER-001 人工硬门槛失败。

## 4. 选型影响

- 家具权威 fresh 完整基准 168/168 计划运行成功、160/160 formal 通过，8 个候选×夹具组合重复性全绿；
- Blender 通过全部机械硬门槛和 PBR 人工硬门槛，可进入 100 分综合评分；
- Three.js 未通过 PBR 人工硬门槛，不进入综合评分，也不作为 RENDER-002 首选；
- 最终 `GO/EXTEND/NO_GO` 与综合评分见 [渲染器选型决策报告](render-001-renderer-decision.md)。
