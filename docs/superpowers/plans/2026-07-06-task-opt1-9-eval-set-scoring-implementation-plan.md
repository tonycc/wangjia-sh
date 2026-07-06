# 任务级实施计划：OPT1-9 评测集与打分流程

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——框架就绪,全量 827 tests passed + ruff 干净;正式基线待夹具采集 + 冻结清单执行(运营动作)
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：方案 S4（评测协议）；M1b 第二项——本任务交付**框架与夹具工具**，正式 L1 基线在冻结配置后作为运营动作产出（相机已由 OPT1-12 定死）
- 非目标：正式基线的实际跑批与打分（需真实酷家乐凭据选取户型 + 真实模型调用，运营动作）；家具逐件指标（L3 起启用，表模板预留列即可）；VLM 自动打分（OPT3-1）

## 现状事实（已核对代码）

- **匹配集的原料全部就位**：`camera_for_room` 确定性取位（OPT1-12）、`project_point` 投影、`openings_for_room` 贴边归属（OPT1-3）——"控制图内可见开口"可纯几何推导，无需人工圈定。
- **参数/耗时/成本数据源就位**（OPT1-13）：RenderAttempt 有 model_protocol/model_name/model_params_json/prompt/control_image_hash/duration_ms/usage_json/unit_price_snapshot_json——评测记录直接查表。
- **pipeline 可进程内直跑**：测试已大量以"sqlite 文件库 + 直造 job/scene + RenderPipeline(db_session, renderer, storage)"方式运行完整渲染链；pipeline 对 storage 只调 `put_bytes`——本地目录写入器实现面极小。
- **结构快照即夹具形态**：StructureSnapshot 的 rooms/walls/openings/element_mesh_summary 四个 JSON 字段就是 SpatialModelBuilder 的输入（`structure_snapshot_source`），纯几何无 PII；身份信息（plan_id/城市/小区名）在 FloorPlanSnapshot 侧,夹具不带即天然脱敏。
- **真实户型获取链路就位**（OPT1-8）：`build_kujiale_adapter(cfg)` real 模式 + `get_structure_mesh(plan_id)` 可拉真实结构;凭据经 runtime config。
- `apps/api/scripts/` 现状：平铺单文件（export_openapi.py）;`docs/eval/` 未建;.gitignore 无评测条目（产物图片不可入库,需新增忽略）。
- OPT1-3 遗留接口：`prompt.build(visible_opening_ids=...)` 参数已预留,阶段计划注明可见性计算归 OPT1-10——本任务在**脚本层**实现匹配集推导,不动 domain（见 B 偏离记录）。

## 设计定案

### A. 夹具体系（`apps/api/eval/fixtures/*.json` + 采集脚本）

- 夹具 schema：`{alias, strata: {layout: convex|l_shape|u_shape|complex, rooms_summary}, rooms, walls, openings, elements, meta: {pulled_at, source: "kujiale_real"|"sample"}}`——四个几何字段与 StructureSnapshot 同形,直接喂 `SpatialModelBuilder`。**不含 plan_id/城市/小区名**（脱敏 = 结构性不带,非事后擦除）;alias 形如 `lshape-3br-01`。
- 采集脚本 `scripts/build_eval_fixture.py --plan-id <id> --alias <alias> --layout <l_shape>`：经 real adapter 拉 `get_structure_mesh` → 剥离身份字段 → 落 fixtures/。凭据取 runtime config(与生产同链路);无凭据时报错退出。
- 分层矩阵与覆盖目标（10~20 个,房间类型 × 结构复杂度）写入 `docs/eval/README.md`;**采集本身是运营动作**（需人工在酷家乐选型),本任务交付工具 + 一个 mock 结构转换的 `sample-*.json`（标记 `source: "sample"`,仅供框架自测,不入正式基线）。
- 正式基线夹具就位后提交 git（纯文本 JSON,量小）。

### B. 匹配集 = 控制图可见开口（脚本层几何推导,偏离记录）

- `scripts/eval_lib.py`（跑批/打分共享库,平铺惯例内的单模块）：`visible_openings(spatial_model, room, width, height) -> list[VisibleOpening]`——复用 domain 公开函数：`camera_for_room` 同参取相机 → 开口矩形角点 `project_point` → 端点均可投影、中点在画幅内、**投影宽度 ≥ 画布长边 2%**（四轮最小阈值,常量入库并写进 run 元数据）→ 计入匹配集。产出逐开口：id/kind/归一化中点位置 (x,y)∈[0,1]/所在墙方位（以相机 forward 为基准的 left|right|front 象限）。
- **偏离记录**：阶段计划把可见性计算归 OPT1-10（prompt 接线用）。本任务的匹配集推导放**脚本层**不动 domain——评测框架零生产代码变更;OPT1-10 接线 prompt 时将此函数上移 domain 并让 eval_lib 改引,成本一次搬移。
- 确定性链条：夹具固定 + 相机确定（OPT1-12）+ 阈值常量 → 同夹具恒同匹配集,双评分员无"该数哪几个开口"的分歧面。

### C. 跑批 runner（`scripts/run_eval.py`,进程内直跑管线）

- 形态：`uv run python scripts/run_eval.py --tier smoke|full --label L1-baseline --out <dir>`。sqlite 文件库按 run 新建 → 逐夹具造 StructureSnapshot/job/scene（每房间一场景）→ `RenderPipeline(db_session, renderer, storage=本地目录写入器)` 直跑 → 从 RenderAttempt/RenderAsset 汇出 `run.json`。
- 渲染器：默认从 env 构建真实适配器（协议/model/key/size 显式 CLI/env 传入,不碰生产 DB）;`--renderer fake` 输出确定性占位图——CI 与框架自测用,正式跑批用真实模型。**quality_checker 不挂**——评测要模型原始产出,质检拦截会遮蔽待评样本（记录决策）。
- 档位：smoke = 2 夹具 × 1 次（管线通、产物齐的冒烟）;full = 全夹具 × **每场景每配置 ≥3 次重复**（S4 规程,重复次数入 run.json）。
- run 元数据（冻结审计）：git commit、渲染配置快照（协议/模型/参数/尺寸/prompt 版本即 commit）、匹配集阈值、重复次数、每 attempt 的 duration/usage/单价快照。产物目录（控制图/生成图/run.json）**git-ignore**（新增 `.gitignore` 条目）;仅打分表与汇总入库 docs/eval/。

### D. 打分表与汇总（人工客观项 + 自动工程项）

- runner 同步产出 `scores-<run>.csv`：每 (场景 × 重复 × 可见开口) 一行,预填 opening id/kind/期望方位/期望归一化位置,评分列留白——`scorer_a/b` 各填：是否召回、方位正确、观察归一化位置（两位小数,缺失记 miss）;场景级行填误生成开口数（限可见视野同口径）、比例忠实 (1-5)、美观度 (1-5)。**双评分员 + final 仲裁列**（S4）。
- 家具逐件指标列（类别数量/占位 IoU/朝向）在模板中**预留但标注 L3 启用**,本阶段不填。
- 汇总脚本 `scripts/score_eval.py`：读填好的 CSV + run.json → 逐开口召回率/误生成率/方位正确率/归一化位置误差(|期望-观察|均值)、**逐房间通过率**（门槛口径：控制图内开口全召回且方位正确）、成功率/P95 时长/单图成本（attempt 数据）、各指标附重复间波动范围（min/max/均值）;评分员分歧行显式列出待仲裁。输出 `docs/eval/results/<run-label>.md`。
- 配置间比较（L1 vs L2 的 AB）= 两份 run 汇总并排,单变量差异由 run 元数据比对显示——OPT1-10/11 直接复用。

### E. 统计规程与冻结清单（`docs/eval/README.md`）

- S4 规程全文落地：重复 ≥3、记录模型版本/参数/种子（适配器现无 seed,字段留空并注明 OPT1-11 能力发现后接）、原始产出与评分明细留档路径约定、双评分与仲裁流程、比较附波动。
- **配置冻结清单**（正式 L1 基线前置,逐项打勾）：相机（OPT1-12 已定,代码版本即冻结）/ 模型与参数（AiModelConfig 快照）/ prompt（commit hash）/ 输出尺寸 / 匹配集阈值。冻结后跑 full 档 = 正式 L1 基线,是 OPT1-10/11 AB 的对照组。

### F. 范围定级

- 不动任何生产代码（domain/API/worker 零变更）——评测框架是旁路工具。
- 召回/方位/位置由人工打分（对照控制图与生成图）,自动化止于匹配集推导与工程项统计;VLM 自动打分留 OPT3-1。
- 夹具采集的酷家乐真实调用不进 CI;CI 只跑 fake renderer 的框架自测。

## 涉及文件

- 新增 `apps/api/scripts/eval_lib.py`（夹具加载/匹配集推导/打分表生成/汇总计算——可测函数集中于此）
- 新增 `apps/api/scripts/run_eval.py`、`apps/api/scripts/score_eval.py`、`apps/api/scripts/build_eval_fixture.py`（薄 CLI 壳）
- 新增 `apps/api/eval/fixtures/sample-convex-01.json`（mock 转换样例,标记 sample）
- 新增 `docs/eval/README.md`（分层矩阵/规程/冻结清单）、`docs/eval/results/`（占位）
- `.gitignore`（评测产物目录）
- 测试：新增 `tests/scripts/test_eval_lib.py`（可见性阈值/方位象限/位置归一化/夹具加载脱敏断言/通过率与波动计算）＋ runner fake 冒烟（tmp_path 端到端：跑 sample 夹具 → run.json/scores.csv 产出且行数 = 场景×重复×可见开口）

## 开发步骤

- [x] 1. eval_lib：夹具 schema/加载 + `visible_openings`（复用 camera_for_room/project_point/openings_for_room）；单测——far 墙开口匹配、阈值 0.9 全滤、方位屏幕相对、归一化位置、确定性。
- [x] 2. build_eval_fixture.py + sample 夹具（roomContour LS2 + 远墙开口,过确定相机可见）；单测——脱敏结构性断言（识别 plan_id/城市字段则报错）。
- [x] 3. run_eval.py + `run_eval_batch`（eval_lib 内,可测）：sqlite StaticPool 直跑管线 + FakeRenderer + LocalDirStorage + run.json/CSV；冒烟测试（tmp_path,行数 = 房间×重复 / 开口×重复,PNG 落盘）。
- [x] 4. score_eval.py + 汇总函数：召回/方位/位置误差/逐房间通过率/波动范围/attempt 工程项/分歧行；单测各指标数值。
- [x] 5. docs/eval/README.md（矩阵/规程/冻结清单）+ .gitignore（runs/ 忽略）+ results/.gitkeep。
- [x] 6. 全量 827 passed + ruff 干净;CLI 端到端跑通（smoke 出 run.json/CSV/assets,score 出 markdown）。
- 实现记录：(a) sample 夹具的开口须置于**远墙**——确定相机 eye 落在角落,近/侧墙开口投影到画幅边缘被剔除,非 bug 而是匹配集如实反映"单机位不见近墙"。(b) 方位是**屏幕相对**（相机 forward 象限）而非世界墙面:物理左墙开口未必投影到画幅左侧,测试锚定 sample 实测值（w1=left,d1=front）。(c) run_eval_batch 按 (夹具,重复) 分 job——重试语义下 SUCCEEDED 场景不重跑,重复须分 job。(d) quality_checker 不挂,评测取模型原始产出。

## 验证方式

```sh
cd apps/api && uv run pytest tests/scripts/test_eval_lib.py -q
cd apps/api && uv run python scripts/run_eval.py --tier smoke --renderer fake --label framework-selftest --out /tmp/eval-selftest
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 6（评测与数据）：S4 全要素落地——分层夹具/逐开口指标限可见匹配集/最小投影阈值/重复 ≥3/双评分仲裁/波动范围/RenderAttempt 数据源/冒烟与全量两档;匹配集纯几何推导消除评分员分歧面。✓
- 维度 7（阶段依赖）：正式基线在冻结清单执行后产出（OPT1-12 前置已满足）;可见性计算的 domain 上移与 prompt 接线归 OPT1-10;seed 记录随 OPT1-11;VLM 打分随 OPT3-1;AB 比较机制为 OPT1-10/11 现成复用。✓
- 维度 8（安全与留存）：夹具结构性脱敏（身份字段不进 schema）;评测产物含真实模型产图,git-ignore 不入库;原始留痕在本地 run 目录,与 docs/eval 的汇总分离。✓
- 维度 9（一致性）：与阶段计划条目逐句对齐（夹具分层/逐开口口径/可见匹配集/阈值/规程/两档/执行顺序）;一处偏离记录（匹配集推导先落脚本层,不抢 OPT1-10 的 domain 接线）;"正式基线 = 运营动作"的定级与四轮"先建框架与夹具"一致。✓
- 维度 1/2/3/4/5：不涉计费/schema/并发/外部协议/API 契约（零生产代码变更）。N/A
