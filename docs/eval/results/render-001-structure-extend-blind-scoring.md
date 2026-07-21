# RENDER-001 Blender 结构观感 EXTEND 盲评入口

- 日期：2026-07-20
- 状态：已作废（2026-07-20 用户验收发现衣柜缺失、床组位置错误、沙发朝向错误）
- 盲评包：`apps/api/runs/render-001-structure-extend-blender-blind/`
- 来源复验：`apps/api/runs/render-001-structure-extend-blender-benchmark-2/`
- 诊断依据：[Blender 结构观感 EXTEND 诊断](render-001-structure-look-diagnosis.md)
- 决策约束：本包不得继续评分或用于更新选型结论；家具权威语义重设计见 [render-001-furniture-authority-redesign.md](render-001-furniture-authority-redesign.md)。最终已由新家具权威盲评包完成选型，见[家具权威盲评入口](render-001-furniture-authority-blind-scoring.md)与[揭盲汇总](render-001-furniture-authority-blind-scores.md)：RENDER-001 `GO`，Blender 为唯一首选，RENDER-002 已解除阻塞且任务级计划待确认。

> 本包的 ceiling、机位、结构法线和灯光机械复验记录仍可作为历史证据，但家具正确性不成立，因此四张 PBR 面板不能作为有效人工评审输入。

## 1. 本轮变更

- Blender spike 根据真实 floor 三角网格生成 ceiling，不再使用房间 AABB 矩形顶板；L 型房保持真实凹口。
- 四个 fixture 机位回到已通过机械闸的区域；三个 fixture 抬高 target，紧凑卧室保留已知合法 target 以确保三个洞口可对账。
- GLB 导入后的结构 mesh 在 Blender 内按原多边形重建独立平面顶点，清除 split normal 造成的对角明暗缝，不改变几何和 ID。
- 8 米 Area Light 改为房间内部无阴影 Point Light，消除跨墙、家具和地面的硬三角光区。
- 所有变更都位于 RENDER-001 spike/fixture 范围，没有修改正式 SceneCompiler、worker、API、配额和 selected 资产。

## 2. 机械复验

- renderer spike 定向全量 pytest：`65 passed, 3 skipped`；Ruff 通过。
- 四夹具 smoke：`4/4 ok`、`residual_ok=true`，全部 evaluator issue 为空。
- Blender-only formal：`4/4 ok`，RSS 全部采集，`residual_ok=true`。
- formal 汇总的顶层 `ok=false` 是因为本轮每夹具只执行 1 次、通用 repeatability hard gate 要求 20 次；既有修复版 full benchmark 的 20 次重复性证据保持有效。本轮只验证结构观感变更，不重做选型性能基线。

本轮 fixture package hash：

| fixture | package hash 前缀 |
|---|---|
| `living-rect-openings` | `3c513b35fb9348a8` |
| `living-l-shape` | `60328872a89246da` |
| `bedroom-rect-pbr` | `d825fab84d1db9d0` |
| `bedroom-compact-multi-opening` | `1c910be10e624d93` |

## 3. 评分方式

1. 评分前只打开 `gallery-index.json` 和 `gallery/`，不要打开 `reveal-key.json`。
2. 两名评分员分别在 `scores-template.csv` 填写 1–5 整数。
3. 评分维度：结构观感、材质可信度、灯光、曝光、整体可交付性。
4. 任一面板、任一维度两名评分员分差大于 1 时，引入第三名评分员仲裁。
5. 锁定评分后才能揭盲并更新决策报告。

PBR 人工硬门槛保持不变：总分均值 ≥ 3.5，且任一维度均值 ≥ 3.0。

## 4. 待办

- [x] 终止评分并将本包标记为作废，不再揭盲或更新 `GO/EXTEND/NO_GO`。
- [x] 按家具权威语义重设计完成新夹具和机械闸后，另行生成全新的盲评包，并完成最终评分与揭盲。
