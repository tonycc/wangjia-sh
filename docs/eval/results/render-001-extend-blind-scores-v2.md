# RENDER-001 EXTEND：复盲评 v2 揭盲汇总

- 原始 CSV：`apps/api/runs/render-001-step9-blind-extend-v2/scores-pbr.csv`
- 揭盲密钥：`apps/api/runs/render-001-step9-blind-extend-v2/reveal-key.json`
- 机器汇总：`scores-summary.json`
- 关联：[v2 入口](render-001-extend-blind-scoring-v2.md) · [v1 揭盲](render-001-extend-blind-scores.md)

> 历史证据说明：本文件记录 EXTEND v2 复盲评，不代表当前状态。最终结论见[渲染器选型决策报告](render-001-renderer-decision.md)与[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)：RENDER-001 已更新为 `GO`，Blender 为唯一首选，RENDER-002 已解除阻塞且任务级计划待确认。

## 1. 条件说明（重要）

本轮 PBR **未使用真实家具 LOD**（`enable_furniture_lod` 关闭），家具为直立 preview **盒代理**；墙地顶贴图、玻璃开口与灯光仍启用。
因此本轮分数衡量的是「无倒下代理 + 材质/灯」观感，**不能**单独作为「真实家具可交付」的 GO 证据。

## 2. 揭盲映射

| 面板 | 夹具 | 候选 |
|---|---|---|
| S01 | bedroom-compact-multi-opening | blender |
| S02 | bedroom-rect-pbr | blender |
| S03 | living-rect-openings | blender |
| S04 | living-l-shape | blender |

A/B 完全一致，无仲裁。

## 3. 维均（blender）

| 维度 | v1（真实 LOD，倒下） | **v2（直立 proxy）** |
|---|---:|---:|
| 结构观感 | 2.00 | **3.00** |
| 材质可信度 | 5.00 | 4.00 |
| 灯光 | 5.00 | 4.00 |
| 曝光 | 5.00 | 4.00 |
| 整体可交付性 | 3.00 | **4.00** |
| **五维总分** | 4.00 | **3.80** |

## 4. PBR 人工硬门槛

| 条件 | 结果 |
|---|---|
| 结构观感 ≥ 3.0 | **PASS**（3.00） |
| 总分 ≥ 3.5 | **PASS**（3.80） |
| 综合 | **PASS（附条件：无真实家具 LOD）** |

## 5. 对选型的含义

- 相对 v1：关掉倒下的 LOD 后，结构从 2→3，可交付从 3→4；材质/灯/曝光略降（4）。
- **仍非干净 GO**：真实家具轴向未解决；RSS 未采；Three 上轮全维度失败未复测。
- 本轮当时建议结论保持 **EXTEND**：下一优先是稳定接入真实 `render_lod`（或换轴向一致资产）后再盲评；RENDER-002 当时继续阻塞。
