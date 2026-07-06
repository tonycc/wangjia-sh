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

## Smoke 真实跑（花全量前的最小验证）

正式全量 AB 前，先用 smoke（2 夹具 × 1 重复 ≈ 11 场景/臂）花几次真实调用确认：真实模型可用 +
内插后的语义控制图在真实户型上产出正常。

**预检**（免费）：确认默认模型可用——`verification_status` 若为 failed，先在管理端重测连接，
否则 smoke 会满盘失败场景（key/endpoint 可能过期）。

```sh
# L2(semantic,新路径,先验这条)与 L1(lineart,现状对照)
uv run python scripts/run_eval.py --tier smoke --renderer real --use-default-model --control-style semantic --label L2-smoke --out runs/L2-smoke
uv run python scripts/run_eval.py --tier smoke --renderer real --use-default-model --control-style lineart  --label L1-smoke --out runs/L1-smoke
```

**产物**（`runs/L2-smoke/assets/render-jobs/<job>/`）：
- `control-maps/<scene>/1.png` —— 发给模型的控制图（先看这个：真实户型的门窗是否清晰显示，即内插修复是否生效）
- `scenes/<scene>/1.png` —— 模型产出的效果图

**该看什么**（人工，对照控制图与产出图）：
1. 控制图：真实房间是否显示门窗色块（不再是空壳）——内插修复的验证。
2. 产出图：房间结构/墙体是否保持；门窗位置是否与控制图对应；`run.json` 的 attempts 是否 SUCCEEDED（非满盘 failed）。
3. L2 vs L1：semantic 臂是否比 lineart 更好地保持结构/门窗——AB 的核心问题的初步观感。

产出正常 → 上全量 AB（`--tier full`，其余同）+ 人工评分 + `score_eval`。满盘失败或结构错乱 → 先查模型/控制图，勿贸然上全量。

> **供应商限流**：全量 234 次背靠背调用会撞 RPM/日配额（曾致 L1 全败、L2 仅 22/117）。
> `--sleep 3` 拉开调用间隔、`--retries` 退避重试；`--repeats 1` 减半调用量。失败原因见
> `run.json` 的 `scene_failures[].failure_reason`（含供应商原始错误，如 "...status 429"）。

## VLM 自动打分（OPT3-1）

人工打分 94 个开口 × 双评分员工时巨大;视觉模型可自动填观测列。**但 VLM 评判有偏差,须先校准**:

```sh
# 1. 人工手评一小批(~10 场景)填 scores-openings.csv 的 recalled_a/orientation_ok_a 列

# 2. 对同一 run 跑 VLM 打分(视觉模型须 OpenAI 兼容;dashscope 的 qwen-vl-max 可用同一 key)
uv run python scripts/score_eval_vlm.py --run runs/L2 --out runs/L2 \
    --vlm-endpoint https://dashscope.aliyuncs.com/compatible-mode/v1 \
    --vlm-model qwen-vl-max --vlm-api-key <key>

# 3. 校准:比对人工 *_a 与 VLM *_final 的一致率
uv run python scripts/score_eval_vlm.py --calibrate \
    --human runs/L2/scores-openings.csv --vlm runs/L2/scores-openings-vlm.csv
```

召回/方位一致率高（建议 ≥0.8）→ 信 VLM 打全批,`score_eval.py` 换用 `-vlm.csv` 汇总;
一致率低 → 不可用,回退人工或调判定 prompt。VLM 只填召回/方位/误生成/忠实/美观,精确位置误差
列留空(视觉模型给不准坐标)。wan2.7 只能生成不能评判,需另配视觉模型。
