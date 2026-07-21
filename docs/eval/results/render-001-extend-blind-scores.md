# RENDER-001 EXTEND：复盲评揭盲汇总

- 原始 CSV：`apps/api/runs/render-001-step9-blind-extend/scores-pbr.csv`
- 揭盲密钥：`apps/api/runs/render-001-step9-blind-extend/reveal-key.json`
- 关联：[复盲评入口](render-001-extend-blind-scoring.md) · [观感补测](render-001-extend-pbr-look.md)

> 历史证据说明：本文件记录首轮 EXTEND 复盲评，不代表当前状态。最终结论见[渲染器选型决策报告](render-001-renderer-decision.md)与[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)：RENDER-001 已更新为 `GO`，Blender 为唯一首选，RENDER-002 已解除阻塞且任务级计划待确认。

## 1. 揭盲映射

| 面板 | 夹具 | 候选 |
|---|---|---|
| S01 | bedroom-compact-multi-opening | blender |
| S02 | bedroom-rect-pbr | blender |
| S03 | living-rect-openings | blender |
| S04 | living-l-shape | blender |

（本轮仅 blender 四面板；A/B 完全一致，无仲裁。）

## 2. 维均（blender）

| 维度 | 均值 |
|---|---:|
| 结构观感 | **2.00** |
| 材质可信度 | 5.00 |
| 灯光 | 5.00 |
| 曝光 | 5.00 |
| 整体可交付性 | 3.00 |
| **五维总分** | **4.00** |

硬门槛：结构观感 2.00＜3.0 → **仍 FAIL**（尽管材质/灯光/曝光已到 5）。

## 3. 定性反馈（评分员）

结构低分主因：**家具方向不对，很多都倒了**（LOD 朝向/轴向错误，非材质或曝光）。

## 4. 对补测的含义

- §6.1 观感改动中，墙地贴图与灯光已明显抬升（材质/灯/曝光=5）。
- 阻塞项转为 **家具 LOD 放置朝向**（用户确认：家具方向不对、很多倒了）。
- 已跟进修复：Y-up 校正不再双重叠加；holder 对齐 slot；按宽高深比例选 90° 基；比例差过大则回退直立 proxy。
- 新盲评包：`apps/api/runs/render-001-step9-blind-extend-v2/`（入口见下）。
- 在本轮证据下，RENDER-002 当时继续阻塞。

## 5. 朝向修复后复评

见 [render-001-extend-blind-scoring-v2.md](render-001-extend-blind-scoring-v2.md)。
