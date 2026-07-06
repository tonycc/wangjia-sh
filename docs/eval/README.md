# AI 渲染评测框架（OPT1-9 / 方案 S4）

控制信号忠实度的可复现评测。框架与工具在本仓，**正式基线的采集与跑批是运营动作**
（需真实酷家乐凭据选型 + 真实模型调用）。

## 组成

- `apps/api/scripts/eval_lib.py` — 核心库（夹具加载、匹配集推导、打分表、汇总统计、批跑）
- `apps/api/scripts/build_eval_fixture.py` — 夹具采集（真实酷家乐 → 脱敏 JSON）
- `apps/api/scripts/run_eval.py` — 跑批（进程内直跑渲染管线 → run.json + 打分 CSV）
- `apps/api/scripts/score_eval.py` — 汇总（填好的 CSV → 指标 markdown）
- `apps/api/eval/fixtures/` — 结构夹具（脱敏 JSON，正式基线夹具入库）

## 夹具分层矩阵（10~20 个，房间类型 × 结构复杂度）

| layout | 目标数量 | 说明 |
|--------|---------|------|
| convex | 4~6 | 规则凸多边形房（客厅/卧室/厨房/卫生间） |
| l_shape | 3~4 | L 形（客餐一体、带凹口） |
| u_shape | 2~3 | U 形 / 带内凹 |
| complex | 2~3 | 多开口、异形、贴墙机位边界情形 |

每夹具标 `strata.layout` 与 `rooms_summary`。脱敏是结构性的：夹具只含
`rooms/walls/openings/elements` 四个几何字段，`plan_id`/城市/小区名等身份信息
**不进 schema**（`assert_fixture_desensitized` 采集期即断言）。

### 采集来源：DB 缓存（推荐，无需凭据）

`kujiale_structures` 缓存表已有真实户型结构，直接建脱敏夹具，无需酷家乐凭据：

```sh
uv run python scripts/build_eval_fixture.py --list   # 枚举缓存(房间数/凹形房间数/开口数,分层提示)
uv run python scripts/build_eval_fixture.py --from-cache --plan-id <id> --alias cache-l-3r-01 --layout l_shape
```

分层 layout 由 concave 房间数提示（0→convex、1~2→l_shape、3~4→u_shape、5+→complex，人工可按平面图微调）。
**当前起步集**（从缓存建，含真实户型）：`cache-l-3r-01`(3室) / `cache-l-8r-02`(8室) /
`cache-u-7r-03`(7室) / `cache-u-9r-04`(9室) / `cache-x-11r-05`(11室) + 合成 `sample-convex-01`（凸形基准，框架自测）。
可按需增删；scoring 成本 = 夹具×房间×重复,人工评分前酌情裁剪。

## 指标口径

- **匹配集 = 控制图中机位可见开口**（单机位只见约 2~3 面墙，不得按房间全量开口算召回）。
  纯几何推导：确定性相机（OPT1-12）+ 投影 + 最小投影宽度阈值（画布长边 2%）。
- 逐开口：召回率 / 误生成率 / 方位正确率 / 归一化位置误差（误生成同限可见视野）。
- 逐房间通过率（门槛口径）：控制图内开口全召回且方位正确。
- 另记：比例忠实、美观度、成功率、P95 时长、单图成本（后三项由 RenderAttempt 自动汇出）。
- 家具逐件指标（类别数量 / 占位 IoU / 朝向）在打分表预留列，**L3 起启用**。

## 统计规程（S4）

- 每场景每配置**重复 ≥3 次**（`--repeats`，写入 run.json）。
- 记录模型版本 / 参数 / 种子（适配器现无 seed，字段留空，随 OPT1-11 能力发现接入）。
- 原始产出（控制图 / 生成图）与评分明细留档于 run 目录；产物 git-ignore，不入库。
- 客观项**双评分员**（`scorer_a` / `scorer_b`）+ 分歧仲裁（`*_final` 列）；`score_eval`
  列出待仲裁分歧行。
- 配置间比较附重复间波动范围。

## 冻结清单（正式 L1 基线前置，逐项打勾）

- [ ] 相机：OPT1-12 内点保证 + 确定性取位（代码版本即冻结）
- [ ] 模型与参数：AiModelConfig 快照（协议 / 模型 / image_size）记入 run.json
- [ ] prompt：commit hash 记入 run.json（`git_commit`）
- [ ] 输出尺寸：`--width/--height` 固定
- [ ] 匹配集阈值：`MIN_OPENING_WIDTH_FRAC` 记入 run.json

冻结后跑 `--tier full` = 正式 L1 基线，作为 OPT1-10（语义图）/ OPT1-11（编辑模式）
单变量 AB 的对照组。

## 用法

```sh
# 采集夹具（运营，需凭据）
uv run python scripts/build_eval_fixture.py --plan-id <id> --alias lshape-3br-01 --layout l_shape

# 冒烟（框架自测，fake 渲染器，无需凭据）
uv run python scripts/run_eval.py --tier smoke --renderer fake --label selftest --out runs/selftest

# 正式基线（运营，真实模型）——--use-default-model 读系统已配置的租户默认模型
uv run python scripts/run_eval.py --tier full --renderer real --use-default-model --label L1-baseline --out runs/L1
# 或显式指定模型：--provider openai --protocol openai_images --endpoint <url> --model <id> --api-key <key> --size 1280x1280

# 人工填 runs/L1/scores-openings.csv 与 scores-scenes.csv 后汇总
uv run python scripts/score_eval.py --run runs/L1 --out docs/eval/results/L1-baseline.md
```

跑批产物目录（`runs/`、`--out`）已 git-ignore；仅汇总 markdown 入 `docs/eval/results/`。
