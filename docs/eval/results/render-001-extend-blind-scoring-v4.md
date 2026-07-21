# RENDER-001 EXTEND：观感补测后盲评（v4）

- 自测结论：**PASS**（结构 3.00 / 总分 **3.55**）→ 进入人工盲评
- 匿名图库：`apps/api/runs/render-001-step9-blind-extend-v4/gallery/`（S01–S04）
- 评分表：复制 `scores-template.csv` → `scores-pbr.csv`
- 揭盲密钥：`reveal-key.json`（**打分前勿打开**）
- 自测汇总（可对照）：`scores-summary.json`（AI 自测，非正式）

## 本轮相对 v3 的改动

- EEVEE：`AMBIENT_OCCLUSION_ONLY` + GTAO；阴影采样提高；降低环境光、加强主光对比
- 墙面：法线强度压到 0.35；粗糙度抬底；强制非金属（避免湿亮墙）
- 家具：入槽 `fit_margin=0.90` + 贴地 snap，减轻穿墙/互穿

## 请你盲评

1. 打开 `gallery/S01.png` … `S04.png`
2. 填 `scores-pbr.csv`（A/B；1–5 整数）
3. 目标：结构 ≥3.0、总分 ≥3.5
4. 填完回复「打分完成」

自测明细见 [render-001-extend-blind-scores-v4.md](render-001-extend-blind-scores-v4.md)（含自测分，人工请独立打分）。
