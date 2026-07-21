# RENDER-001 EXTEND：穿模修复后盲评（v4b）

- 相对 v4：修复家具 LOD **穿墙 / 互穿**（proxy 槽位与墙/邻家具重叠时的净空放置）
- 匿名图库：`apps/api/runs/render-001-step9-blind-extend-v4b/gallery/`（S01–S04）
- 评分表：复制 `scores-template.csv` → `scores-pbr.csv`
- 揭盲密钥：`reveal-key.json`（**打分前勿打开**）

## 本轮相对 v4 的改动

- 家具净空盒：从 proxy AABB 裁掉薄墙与邻家具重叠，再 uniform fit
- 放置顺序：大体积槽位优先；已放置 LOD 世界 AABB 作为后续障碍
- 仍碰撞则均匀缩小；无法净空则回退 proxy（`penetration_reject`）
- `look_pass`: **`extend_v4b_clearance`**（v4 观感参数保留）

## 穿模诊断（AABB，四夹具）

| 夹具 | replaced | skipped | wall/lod hits |
|---|---:|---:|---:|
| living-rect-openings | 2 | 0 | 0 |
| living-l-shape | 2 | 0 | 0 |
| bedroom-rect-pbr | 3 | 0 | 0 |
| bedroom-compact-multi-opening | 2 | 1 | 0 |

## 请你盲评

1. 打开 `gallery/S01.png` … `S04.png`（**请用 v4b，勿再用 v4**）
2. 填 `scores-pbr.csv`（A/B；1–5 整数）
3. 目标：结构 ≥3.0、总分 ≥3.5
4. 填完回复「打分完成」
