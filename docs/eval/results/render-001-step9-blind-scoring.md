# RENDER-001 步骤 9：PBR 双盲评分入口

- 日期：2026-07-19
- 图源：步骤 8 正式跑批中每候选×每夹具各 1 张 formal c=1 `pbr_base.png`
- 原始匿名包（gitignore）：`apps/api/runs/render-001-step9-blind/`
- **在评分完成并锁定 CSV 之前，禁止打开 `reveal-key.json`，也禁止询问/泄露候选身份**

## 1. 评分规则（冻结）

维度（各 1–5 整数；CSV 列名已用中文）：

1. 结构观感 — 墙/开口/家具尺度与遮挡是否可信
2. 材质可信度
3. 灯光
4. 曝光
5. 整体可交付性

硬门槛（揭盲后汇总）：

- 两名评分员；按候选聚合后，**平均分 ≥ 3.5**
- **任一维度平均分 ≥ 3.0**
- 同一 panel 同一维度两人分差 **> 1** → 第三人仲裁，仲裁分替换分歧维度

VLM / 自动闸只能作补充，**不能**替代本人工硬门槛。

## 2. 匿名 panel 列表

| panel_id | 夹具 | 图片（相对 `apps/api/runs/render-001-step9-blind/`） |
|---|---|---|
| S01 | living-l-shape | `gallery/S01.png` |
| S02 | bedroom-rect-pbr | `gallery/S02.png` |
| S03 | living-rect-openings | `gallery/S03.png` |
| S04 | bedroom-compact-multi-opening | `gallery/S04.png` |
| S05 | living-rect-openings | `gallery/S05.png` |
| S06 | living-l-shape | `gallery/S06.png` |
| S07 | bedroom-rect-pbr | `gallery/S07.png` |
| S08 | bedroom-compact-multi-opening | `gallery/S08.png` |

导出命令（可复现打乱顺序，seed=`20260719`）：

```sh
cd apps/api
uv run python scripts/export_blind_pbr_gallery.py \
  --run runs/render-001-step8-benchmark \
  --out runs/render-001-step9-blind
```

## 3. 填写方式

1. 复制 `apps/api/runs/render-001-step9-blind/scores-template.csv`
   → 保存为 `apps/api/runs/render-001-step9-blind/scores-pbr.csv`（仍 gitignore）
2. 评分员 A / B 各填全部 8 个面板 × 5 个中文维度列
3. 锁定 CSV 后，再由主持人打开 `reveal-key.json` 汇总到候选维度均值
4. 将汇总表（可脱敏）附入步骤 10 决策报告；原始 CSV 留在 runs/

CSV 表头：`面板编号,夹具ID,评分员,结构观感,材质可信度,灯光,曝光,整体可交付性,备注`

成本与许可证审查见 [render-001-step9-cost-license.md](render-001-step9-cost-license.md)。

## 4. 当前状态

| 项 | 状态 |
|---|---|
| 匿名化编号与图库导出 | 已完成 |
| scores-template.csv | 已生成 |
| reveal-key 密封 | 已生成（勿提前打开） |
| 评分员 A/B 填分 | 已完成（见 [揭盲汇总](render-001-step9-blind-scores.md)） |
| 仲裁 | 不需要（A/B 分差均为 0） |
| 步骤 9 闭环 | 已完成；选型见 [决策报告](render-001-renderer-decision.md)（EXTEND） |
