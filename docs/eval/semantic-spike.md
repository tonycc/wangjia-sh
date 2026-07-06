# 语义平涂色板理解 spike 协议（OPT1-10 / 方案 S2）

语义控制图（semantic）默认关闭（`render_control_map_style=lineart`）。切换为默认之前，
本 spike 验证目标编辑模型是否**理解自定义语义色板**——这是 L2 的止损闸门。

## 运行

```sh
# 用系统已配置的租户默认模型(免重敲凭据,与 worker 同一条链)
uv run python scripts/spike_semantic_palette.py --out runs/spike --use-default-model

# 或显式指定候选模型
uv run python scripts/spike_semantic_palette.py --out runs/spike \
    --protocol openai_images --endpoint <url> --model <id> --api-key <key> --size 1280x1280
```

对每个夹具的每个房间产出 `<alias>-<room>-semantic.png`（语义图）+ `-rendered.png`
（模型按色板图例重绘的效果图）。图例声明：浅棕=地面、浅灰=天花、中灰=墙面、蓝=门、绿=窗。

## 判定标准（人工，双人核对）

**通过（进入 AB）：**
- 输出保持房间形状与结构（墙的走向、房间轮廓不被改写）
- 门窗位置与语义图对应（蓝/绿区域对应的墙面出现门/窗）
- 颜色被理解为**空间语义**而非装饰（不把浅棕地面画成棕色墙纸、蓝门画成蓝色涂料）

**止损（不切默认，回到调整）：**
- 结构错乱（房间形状/门窗方位与语义图明显不符）
- 颜色被当作装饰色理解（语义色块直接变成同色材质）

## 止损后的处置（不回退本任务代码）

1. **调整配色 / 图例表达**：改 `semantic_map.PALETTE` 常量或 `PALETTE_LEGEND` 措辞，重跑 spike。
2. 若多轮调整仍不理解 → **提前触发 L4 评审**（阶段四 OPT4-0：ControlNet/自托管硬约束
   能力评审）。语义平涂作为软约束控制信号的天花板已到，需硬约束方案。

无论结果如何，`semantic` 分支代码保留（缩在 config 后默认 lineart，零生产风险）；
spike 只决定**是否将 semantic 纳入 AB / 切为默认**。

## 与 AB 的关系

spike 通过后，跑对照：

```sh
# L1 臂(lineart 基线)与 L2 臂(semantic)——除控制图风格外全同
uv run python scripts/run_eval.py --tier full --renderer real --control-style lineart --label L1 --out runs/L1 ...
uv run python scripts/run_eval.py --tier full --renderer real --control-style semantic --label L2-semantic --out runs/L2 ...
uv run python scripts/score_eval.py --run runs/L1 --out docs/eval/results/L1.md
uv run python scripts/score_eval.py --run runs/L2 --out docs/eval/results/L2-semantic.md
```

两份汇总并排 = 单变量 AB（唯一差异 = 控制图风格）。逐房间通过率提升达门槛（建议 ≥80%）
则运营切换 `render_control_map_style=semantic`。
