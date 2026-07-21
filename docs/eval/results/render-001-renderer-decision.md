# RENDER-001 渲染器选型决策报告

- 日期：2026-07-20
- 任务：RENDER-001 确定性渲染器能力 spike
- 结论：**GO — 选择 Blender 4.5.11 LTS EEVEE 作为 RENDER-002 唯一首选实现**
- 评审：用户于 **2026-07-20** 确认样例并完成两名评分员盲评
- 依据：历史步骤 7–11 证据、2026-07-20 审查修复、家具权威重设计、fresh 20 次完整基准与最终双盲 PBR 评分

> 2026-07-20 最终附注：历史 `EXTEND` 证据保留不删除。用户发现衣柜缺失、床组错位和沙发反向后，旧结构观感包作废；本轮以 canonical 资产、关系布局、冻结矩阵和 renderer 无二次布局重建家具权威链。fresh 完整基准 168/168 计划运行成功、160/160 formal 通过，最终双盲显示 Blender 总分 4.40、最低维度 3.25，全部硬门槛通过。故最终结论由 `EXTEND` 更新为 **GO**。

## 1. 决策摘要

| 项 | 结果 |
|---|---|
| 最终结论 | **GO** |
| RENDER-002 首选 | **blender**（EEVEE 4.5.11 LTS） |
| 是否解锁 RENDER-002 | **是**（可创建任务级计划；本任务不直接实施生产接入） |
| three 候选 | 机械硬门槛通过；PBR 人工观感失败，保留为对照，不作为生产首选 |
| 主因 | Blender 通过家具权威机械闸、20 次重复性、资源/恢复、许可工程评估和最终双盲 PBR 门槛 |

## 2. 硬门槛核对

| 门槛 | blender | three | 证据 |
|---|---|---|---|
| 四夹具六类输出 / 结构 ID·depth·normal·开口 / 家具权威 | PASS | PASS | 家具权威 smoke 8/8 + fresh full benchmark formal 160/160 |
| 断网 / 残留进程 | PASS | PASS | fresh full benchmark `residual_ok=true` |
| 并发 2 全成功；并发 4 有证据 | PASS | PASS | 修复版 full benchmark |
| warm P95 ≤ 30s（c=1） | PASS（9.61–26.57s） | PASS（3.60–5.90s） | `runs/render-001-furniture-authority-full-benchmark-1/summary.json` |
| 峰值 RSS ≤ 4 GiB | PASS（P95 773–849MB） | PASS（P95 290–293MB） | `missing_peak_rss_run_ids=[]` |
| PBR 自动闸（非空/曝光带） | PASS | PASS | evaluator |
| PBR 人工下限（均分≥3.5 且维均≥3.0） | **PASS**：总分 4.40，最低维度 3.25 | **FAIL**：总分 2.20，灯光/曝光/可交付性不足 | [家具权威盲评揭盲](render-001-furniture-authority-blind-scores.md) |
| 许可证工程评估无已知阻断 | PASS* | PASS* | *非法律意见 |
| 综合 100 分评分 | **93.6 / 100** | **不进入** | Blender 通过全部硬门槛；Three PBR 人工门槛失败 |

按计划：未过全部硬门槛的候选**不得**按 100 分表争夺 `GO`，因此 Three.js 不进入综合评分。Blender 是唯一通过候选，不存在另一通过候选的 5 分差约束冲突。

## 3. PBR 盲评要点

- 2026-07-19 历史盲评：blender 总分 **3.50** 但结构观感 **2.75**；three 总分 **1.00**。
- 2026-07-20 修复版盲评：Blender 总分 **3.75**，但结构观感 **2.00**；材质 4.00、灯光 4.75、曝光 5.00、整体可交付性 3.00。
- 2026-07-20 修复版盲评：Three 总分 **1.40**；结构 1.00、材质 3.00、灯光 1.00、曝光 1.00、整体可交付性 1.00。
- 2026-07-20 家具权威最终盲评：Blender 总分 **4.40**，结构 3.25、材质 5.00、灯光 5.00、曝光 5.00、整体可交付性 3.75，**PASS**。
- 2026-07-20 家具权威最终盲评：Three.js 总分 **2.20**，结构 3.00、材质 4.00、灯光 1.00、曝光 1.00、整体可交付性 2.00，**FAIL**。
- 最终两名评分员所有维度分差均为 0，无需仲裁。

历史明细见 [render-001-step9-blind-scores.md](render-001-step9-blind-scores.md) 与 [render-001-remediation-blind-scores.md](render-001-remediation-blind-scores.md)；最终明细见 [render-001-furniture-authority-blind-scores.md](render-001-furniture-authority-blind-scores.md)。

## 4. 性能与成本（参考）

| 候选 | warm P95 | 估算算力成本（g4dn 参照） |
|---|---:|---:|
| blender | 9.61–26.57 s（四夹具 P95） | ≈ $0.00125 / 图 |
| three | 3.60–5.90 s（四夹具 P95） | ≈ $0.00044 / 图 |

成本与部署细节：[render-001-step9-cost-license.md](render-001-step9-cost-license.md)。
开发机零账单不得当作生产成本；旧报告 RSS/显存为 `unavailable`。家具权威 fresh full benchmark 的 RSS P95：Blender 约 0.72–0.79 GiB，Three.js 约 0.27 GiB。

## 5. 综合评分与 GO 判定

Blender 通过全部硬门槛后按冻结的 100 分维度评分：

| 维度 | 得分 | 依据 |
|---|---:|---|
| 结构与相机忠实度 | 30 / 30 | 四夹具结构、家具矩阵、关系、ID、depth、normal 与重复性全绿 |
| G-buffer 完整性与可用性 | 20 / 20 | 六类输出、无损 ID、protect mask 与解析稳定性通过 |
| PBR 独立交付质量 | 17.6 / 20 | 最终双盲 4.40 / 5，按比例折算 |
| P95、并发与恢复 | 10 / 10 | warm P95≤30s；历史并发 2/4、timeout/cancel 与残留检查通过 |
| 单图成本 | 8 / 10 | 估算约 $0.00125/图，可接受但高于 Three.js 对照 |
| 部署、许可与运维 | 8 / 10 | 官方 LTS、清单和离线运行无阻断；保留 GPL runtime/镜像维护成本 |
| **总分** | **93.6 / 100** | ≥80 推荐线 |

最终 `GO` 条件全部满足：Blender 通过全部硬门槛、总分 93.6≥80、PBR 人工门槛通过；其他通过候选为空，因此不存在两名通过候选分差小于 5 的情形。Three.js 继续作为机械对照保留，但不进入 RENDER-002 首选。

## 6. EXTEND 补测历史与关闭

### 6.1 Blender PBR 观感历史

| 轮次 | 家具 | 结构 | 总分 | 门槛 |
|---|---|---:|---:|---|
| 步骤 9 | proxy/初始 | 2.75 | 3.50 | FAIL（结构） |
| EXTEND v1 | 真实 LOD（朝向坏） | 2.00 | 4.00 | FAIL（结构；家具倒下） |
| EXTEND v2 | 直立盒代理（无真实 LOD） | 3.00 | 3.80 | 附条件 PASS |
| EXTEND v3 | 真实 LOD（朝向修复） | 3.00 | 3.30 | FAIL（总分） |
| EXTEND v4 | **真实 LOD + AO/阴影/墙面** | **3.00** | **3.55** | **自测 PASS → 待人工盲评** |
| EXTEND v7 | 真实 LOD + 布局修复尝试 | 4.00 | 4.60 | 人工 PASS（历史局部证据；后续审查确认不能单独关闭 EXTEND） |

v4 自测：[render-001-extend-blind-scores-v4.md](render-001-extend-blind-scores-v4.md)。
人工入口：[render-001-extend-blind-scoring-v4.md](render-001-extend-blind-scoring-v4.md)。
上述历史轮次均不单独作为最终结论。家具权威重设计、fresh 完整基准与最终双盲已补齐 PBR、人类评分、RSS、重复性、Three 对照与范围隔离证据，`EXTEND` 于 2026-07-20 关闭并更新为 **GO**。

审查后处理：生产布局污染已移除，fixture 改回 RENDER-001 私有冻结事实；Blender PBR/G-buffer 已改为同几何。最终家具权威包已经重建正式机械与人工证据，不再依赖旧 v7 关闭任务。

### 6.2–6.4 代码已修，机械复验已通过

2. **Three PBR**：已补 render LOD、完整 PBR maps staging 和修复版曝光/色彩输出；Three smoke 4/4 PASS。
3. **资源**：峰值 RSS 采样已在 full benchmark 核销，双候选 P95 均小于 4 GiB。
4. **重复性**：默认 `repeats=20` full benchmark 已核销，八组候选×夹具全部 `ok=true`，semantic/instance/protect exact hash、PBR SSIM、depth/normal 最大差异均过线。
5. 家具权威最终 PBR 盲评已完成：Blender 通过、Three.js 失败；允许以 Blender 为唯一首选创建 RENDER-002 任务级实施计划。

## 7. 对上下游的明确建议

| 对象 | 建议 |
|---|---|
| RENDER-002 | **解除阻塞；Blender 为唯一首选，可创建任务级实施计划** |
| 首选实现 | Blender 4.5.11 LTS EEVEE；生产接入仍需按 RENDER-002 独立计划执行 |
| Three 路径 | 机械 hard gate 已过，但 PBR 观感失败；不建议作为 RENDER-002 首选 |
| 用户/架构评审 | 最终评分已完成，本报告给出 **GO** 结论 |

## 8. 证据索引

| 文档 | 内容 |
|---|---|
| [step7 smoke](render-001-step7-smoke.md) | 首夹具硬门槛 |
| [step8 benchmark](render-001-step8-benchmark.md) | 248 次跑批 / 并发 |
| [step9 scores](render-001-step9-blind-scores.md) | 盲评揭盲 |
| [step9 cost/license](render-001-step9-cost-license.md) | 成本与许可 |
| [step11 verification](render-001-step11-verification.md) | 自动化 / smoke / 范围漂移 |
| [remediation analysis](render-001-remediation-full-benchmark-analysis.md) | 2026-07-20 修复版 full benchmark 机械汇总 |
| [remediation blind scores](render-001-remediation-blind-scores.md) | 2026-07-20 修复版 PBR 盲评揭盲 |
| [furniture authority redesign](render-001-furniture-authority-redesign.md) | 家具 canonical、关系布局与冻结矩阵设计 |
| [furniture authority blind scores](render-001-furniture-authority-blind-scores.md) | 最终双盲揭盲与 PBR 人工门槛 |
| `apps/api/runs/render-001-step8-benchmark/` | 原始 JSONL/CAS |
| `apps/api/runs/render-001-step9-blind/` | 评分与揭盲 |
| `apps/api/runs/render-001-remediation-full-benchmark-1/` | 修复版 248 次跑批 / RSS / 重复性 |
| `apps/api/runs/render-001-remediation-blind/` | 修复版 8 面板盲评包 |
| `apps/api/runs/render-001-furniture-authority-full-benchmark-1/` | 家具权威 fresh 20 次完整基准 |
| `apps/api/runs/render-001-furniture-authority-blind/` | 最终 8 面板评分、揭盲与机器汇总 |
