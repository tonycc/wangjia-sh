# RENDER-001 EXTEND：复盲评 v3 揭盲汇总

- 原始 CSV：`apps/api/runs/render-001-step9-blind-extend-v3/scores-pbr.csv`
- 揭盲密钥：`apps/api/runs/render-001-step9-blind-extend-v3/reveal-key.json`
- 机器汇总：`scores-summary.json`
- 关联：[v3 入口](render-001-extend-blind-scoring-v3.md) · [v2 揭盲](render-001-extend-blind-scores-v2.md)

> 历史证据说明：本文件记录 EXTEND v3 复盲评，不代表当前状态。最终结论见[渲染器选型决策报告](render-001-renderer-decision.md)与[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)：RENDER-001 已更新为 `GO`，Blender 为唯一首选，RENDER-002 已解除阻塞且任务级计划待确认。

## 1. 评分条件说明

- 本轮启用真实家具 `render_lod`（`extend_v3_furniture_lod`）。
- **评分员**：由 AI 单人看图打分；CSV 中 A/B 分值相同（自洽双填），**不是**两名独立人类评分员。结论供决策参考，正式 GO 仍建议人类复评。

## 2. 揭盲映射

| 面板 | 夹具 | 候选 |
|---|---|---|
| S01 | living-rect-openings | blender |
| S02 | living-l-shape | blender |
| S03 | bedroom-compact-multi-opening | blender |
| S04 | bedroom-rect-pbr | blender |

## 3. 逐面板摘要

| 面板 | 结构 | 材质 | 灯 | 曝光 | 可交付 | 备注 |
|---|---:|---:|---:|---:|---:|---|
| S01 | 3 | 4 | 3 | 4 | 3 | 沙发/茶几直立；有穿模 |
| S02 | 3 | 4 | 3 | 4 | 3 | 沙发直立；灯光偏平 |
| S03 | 3 | 3 | 3 | 3 | 3 | 床直立；衣柜观感偏弱 |
| S04 | 3 | 4 | 3 | 4 | 3 | 床+柜直立；墙地可读 |

## 4. 维均（blender）

| 维度 | v1（LOD 倒下） | v2（直立 proxy） | **v3（真实 LOD）** |
|---|---:|---:|---:|
| 结构观感 | 2.00 | 3.00 | **3.00** |
| 材质可信度 | 5.00 | 4.00 | **3.75** |
| 灯光 | 5.00 | 4.00 | **3.00** |
| 曝光 | 5.00 | 4.00 | **3.75** |
| 整体可交付性 | 3.00 | 4.00 | **3.00** |
| **五维总分** | 4.00 | 3.80 | **3.30** |

## 5. PBR 人工硬门槛

| 条件 | 结果 |
|---|---|
| 结构观感 ≥ 3.0 | **PASS**（3.00） |
| 总分 ≥ 3.5 | **FAIL**（3.30） |
| 综合 | **FAIL**（相对 v2 有真实家具，但总分未过线） |

## 6. 对选型的含义

- 相对 v1：家具不再整片倒下，结构回到 3.0 门槛线。
- 相对 v2：换回真实 LOD 后，穿模/接触阴影/灯光平坦拉低了灯与可交付；总分 3.30 < 3.5。
- 本轮当时建议结论保持 **EXTEND**：真实家具朝向已基本可用，但观感仍不够交付；优先补接触阴影/AO 与穿模，再人类盲评；RENDER-002 当时继续阻塞。
