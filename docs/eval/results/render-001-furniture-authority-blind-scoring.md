# RENDER-001 家具权威阶段 A 机械复验与盲评入口

- 日期：2026-07-20
- 状态：评分已完成并揭盲；Blender PASS、Three.js FAIL；最终选型为 `GO / Blender`
- 设计依据：[家具权威语义与变换重设计](render-001-furniture-authority-redesign.md)
- 盲评包：`apps/api/runs/render-001-furniture-authority-blind/`
- 评分模板：`apps/api/runs/render-001-furniture-authority-blind/scores-template.csv`
- 面板索引：`apps/api/runs/render-001-furniture-authority-blind/gallery-index.json`
- 密封揭盲键：`apps/api/runs/render-001-furniture-authority-blind/reveal-key.json`
- 最终揭盲：[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)
- 决策结果：RENDER-001 `GO`，Blender 为 RENDER-002 唯一首选；Three.js 保留为机械对照

## 1. 本轮改造

本轮放弃 renderer 运行时单位、AABB、朝向、落地、缩放和避障猜测，从资产与布局事实重新建立唯一权威：

1. 对沙发、茶几、床、床头柜和衣柜审计真实 GLB，并冻结 source → canonical 校准矩阵；
2. 在 fixture package 构建阶段先解析确定资产，再按床组、衣柜和会客组关系求解布局；
3. package 同时冻结 canonical → world 与 source → world 矩阵、世界前向和关系 ID；
4. Blender 与 Three.js 只加载真实 LOD 并原样应用 source → world 矩阵，不再二次布局；
5. required LOD 缺失、矩阵不完整、朝向/靠墙/并排/前后关系错误或可见像素不足时整帧失败。

本轮只修改 RENDER-001 spike 私有契约、fixture builder、adapter/driver 和 evaluator，没有修改正式 API、数据库、worker、配额、selected 资产或生产渲染主链。

## 2. 冻结输入

| 夹具 | package content hash |
|---|---|
| `living-rect-openings` | `948dfc1401f13e8edee1a5f226352bed48f9b2c4c33a0f2bfdc5efe2775af912` |
| `living-l-shape` | `ea27caae8edc1384ca0d481b9b53f55193b326af1c544e98715864a0b5271994` |
| `bedroom-rect-pbr` | `032764a4f41f2947fdf50a9ba27e4b667eb595c32df7f3dbeac22ccc5f7163f7` |
| `bedroom-compact-multi-opening` | `b40793747e16ec579602a6dd35fd67327ba82074c53e296225cfbd53a2e1460a` |

## 3. 机械复验结果

### 3.1 双候选四夹具 smoke

- Blender：`apps/api/runs/render-001-furniture-authority-blender-smoke-2/`，4/4 `ok=true`、4/4 `eval_ok=true`、`residual_ok=true`；
- Three.js：`apps/api/runs/render-001-furniture-authority-three-smoke-2/`，4/4 `ok=true`、4/4 `eval_ok=true`、`residual_ok=true`；
- 两个客厅夹具均加载 2/2 个 required 真实 LOD，并通过 3 条关系闸；
- 两个卧室夹具均加载 3/3 个 required 真实 LOD，并通过 4 条关系闸；
- Blender 与 Three.js 的 required 家具 instance 像素数基本一致，说明两条链路消费的是同一冻结变换。

Blender 可见像素证据：

| 夹具 | 家具像素数 |
|---|---|
| `living-rect-openings` | 茶几 17,984；沙发 59,655 |
| `living-l-shape` | 茶几 10,151；沙发 38,533 |
| `bedroom-rect-pbr` | 床 192,789；床头柜 10,501；衣柜 168,323 |
| `bedroom-compact-multi-opening` | 床 243,624；床头柜 10,598；衣柜 232,432 |

### 3.2 双候选 20 次完整重复性基准

- 输出：`apps/api/runs/render-001-furniture-authority-full-benchmark-1/`；
- 168/168 计划运行成功，其中 160/160 formal run `ok=true`；
- 8 个候选×夹具组合全部 `repeatability_ok=true`，`residual_ok=true`，峰值 RSS 无缺失；
- semantic、instance、protect mask 逐字节 hash 全部一致，PBR 最低 SSIM=1.0，depth/normal 最大绝对差均为 0；
- warm P95：Blender 9.61–26.57 秒，Three.js 3.60–5.90 秒，均低于 30 秒门槛；
- RSS P95：Blender 773–849 MB，Three.js 290–293 MB，均低于 4 GiB 门槛。

此前 `apps/api/runs/render-001-furniture-authority-formal-1/` 的 8/8 正确性复验只使用 `repeats=1`，因此通用汇总按规则给出 `repeatability_ok=false`。该临时结果已由本节 fresh 20 次完整基准取代，不再作为最终机械结论。

## 4. 自动验证

- `apps/api/.venv/bin/pytest -q apps/api/tests/scripts/renderer_spike`：72 passed；
- `apps/api/.venv/bin/pytest -q apps/api/tests/domains/scene_compiler apps/api/tests/domains/scenes`：80 passed；
- `apps/api/.venv/bin/ruff check apps/api/scripts/renderer_spike apps/api/tests/scripts/renderer_spike`：PASS；
- `npm --workspace packages/renderer-spike-three test`：1 passed；
- `npm --workspace packages/renderer-spike-three run typecheck`：PASS。

## 5. 人工盲评

1. 评分员只查看 `gallery/S01.png` 至 `gallery/S08.png`，不得读取 `reveal-key.json`；
2. 两名评分员分别在复制出的评分表中填写结构观感、材质可信度、灯光、曝光和整体可交付性 1–5 分；
3. 任一维度平均分低于 3.0，或总平均分低于 3.5，候选 PBR 人工门槛失败；
4. 单项分差超过 1 分时由第三人仲裁；
5. 完成评分后再揭盲，并更新选型报告、任务计划和总体计划。

本节机械证据只证明家具存在、矩阵一致、摆放关系和朝向通过；PBR 人工门槛的最终结论以[揭盲汇总](render-001-furniture-authority-blind-scores.md)为准。

## 6. 当前评审状态

- 用户已确认已展示的 Blender 卧室与客厅样例没有问题；
- 8 张匿名面板 AI 预检未再发现衣柜缺失、床组错位或沙发朝向错误，但该预检不是两名独立人工评分员，不能替代 §5 的人工硬门槛；
- 两名评分员现已完成正式评分，评分锁定后完成揭盲：Blender 总分 4.40、最低维度 3.25，人工门槛 PASS；Three.js 总分 2.20，人工门槛 FAIL。
