# RENDER-001 EXTEND：真实家具 LOD 复盲评（v3）

- 上一轮（v2）：结构 3.0 / 总分 3.80，附条件 PASS（**无真实家具**，直立 proxy 盒）
- 本包：`apps/api/runs/render-001-step9-blind-extend-v3/gallery/`（S01–S04）
- 评分表：`scores-template.csv` → 存为 `scores-pbr.csv`
- 揭盲密钥：`reveal-key.json`（打分前勿打开）

本包相对 v2：默认开启种子 `render_lod`；在世界空间（package Y-up）用 proxy AABB + 高度加权 + 底/顶顶点密度选 24 向；均匀缩放入槽（不做 per-axis 拉伸）。

请评结构观感（及其他维度）。目标仍是结构 ≥3.0、总分 ≥3.5。填完回复「打分完成」。

**状态**：已由 AI 代评并揭盲 → [render-001-extend-blind-scores-v3.md](render-001-extend-blind-scores-v3.md)（总分 3.30，FAIL；仍建议人类复评）。
