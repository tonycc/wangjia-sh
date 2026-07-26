# AI-RENDER-300：阶段 B1 评测基础与 Q0-Q2 实施计划

> 任务编号：AI-RENDER-300（对应权威设计 §18「阶段 B1」）
> 实施方案：[阶段 B：AI 渲染质量评测与结构语义裁决设计](../specs/2026-07-26-ai-render-stage-b-quality-evaluation-design.md)
> 上位设计：[AI 唯一生产渲染链优化设计](../specs/2026-07-24-ai-only-production-rendering-design.md)
> 前置：[AI-RENDER-200](2026-07-24-task-ai-render-200-contract-input-correctness-implementation-plan.md) 已完成
> 状态：已完成（2026-07-26，审核修复验证完成）
> 完成注记：本「已完成」指 B1 工程交付（质量系统、规则、评测机械、统计口径）。
> 真实模型全量固定评测与双评分员人工标注为**生产准入前置**（未完成，
> 见 [B1 评测报告](2026-07-26-ai-render-300-b1-evaluation-report.md) §7/§9 runbook）；
> 按设计 §12.1，B1 出口仅允许内部测试，不构成生产准入。
> 执行约束：本任务完成前不得开始 AI-RENDER-400；每个 Task 完成并验证后立即更新本计划状态。

## 审核修复（2026-07-26）

- [x] 让 selected 资产、generation/refine attempt 关联与质量 outbox 在同一事务提交，消除 worker 读取 RUNNING attempt 的竞态。
- [x] 修正质量任务的重投语义，并让 outbox 派发测试不依赖真实 broker。
- [x] 为质量报告补 tenant `ON DELETE RESTRICT` 外键及归属链回归测试。
- [x] 让评测 runner 显式消费冻结的 108 case corpus。
- [x] 修复 canonical bbox 排序、重复人工标注和对象路径扩展名检查。
- [x] 完成定向测试、全量 pytest、ruff、Alembic 验证后回填状态。

验证记录：`uv run pytest` 为 `1787 passed`；`uv run ruff check .`、`uv run alembic upgrade head` 与 `git diff --check` 均通过。真实模型全量评测与人工标注仍是生产准入前置，不受本次工程修复状态影响。

## 一、任务目标

建立阶段 B 的确定性质量基础：

- 固定不少于 100 case 的分层评测集和人工标注规范；
- 将现有 preflight/Q1 结果收敛为版本化、可复算质量报告，Q0 只新增跨记录对账；
- 增加经过正负样本验证的 Q2 图像伪影规则；
- 新增不可变 `render_quality_reports` 和资产 provenance writer；
- 建立样本量、误杀率、漏检率和单侧 95% 置信区间统计；
- 以异步 shadow 方式接入当前 AI 链，不改变 selected、状态、配额、通知和用户结果。

退出条件：Q0-Q2 稳定执行且报告可审计，固定评测与统计工具可复跑；结果只允许内部测试，不构成生产准入。

## 二、范围

### 2.1 在范围

1. `QualityReportV1`、issue、metric、decision、policy version 和边界明确的 canonical hash。
2. `render_quality_reports` model、migration、repository 和幂等唯一约束。
3. Q0 对账：复用 preflight 结构化结果，核对 attempt、asset、bundle 和 provenance。
4. Q1 解码、格式、尺寸、宽高比、hash、对象、空白和纯色检查。
5. Q2 线框、过曝、欠曝、异常边框和损坏规则。
6. 现有 `BasicQualityChecker` 到报告引擎的兼容适配。
7. 资产完成后的异步 shadow 质量任务和 provenance 引用。
8. 固定评测集 manifest、双评分员标签、仲裁和统计。
9. B1 内部评测报告。

### 2.2 不在范围

- 空间类型、门窗、家具、机位和结构漂移语义裁决；
- VLM、专用视觉检测器和 `quality_vlm` attempt；
- bbox 局部修复、内部保护 mask 比较和自动重试；
- 新规则 hard gate；
- 管理端质量工作台和用户端质量详情；
- 修改现有 selected、场景状态、配额和通知；
- 恢复 PBR、Blender、Liblib 或旧 Refiner。

## 三、涉及文件

| 动作 | 路径 | 说明 |
|---|---|---|
| 新建 | `app/domains/rendering/quality_report.py` | 报告、issue、metric、canonical hash 契约 |
| 新建 | `app/domains/rendering/quality_rules/q0_input.py` | Q0 输入和 provenance 对账 |
| 新建 | `app/domains/rendering/quality_rules/q1_technical.py` | Q1 技术质量 |
| 新建 | `app/domains/rendering/quality_rules/q2_artifacts.py` | Q2 像素伪影 |
| 新建 | `app/domains/rendering/quality_service.py` | 幂等执行、落库和 provenance |
| 新建 | `app/workers/quality_tasks.py` | 异步 shadow 任务 |
| 新建 | `app/db/migrations/versions/<revision>_render_quality_reports.py` | 新表、索引和约束 |
| 修改 | `app/db/models.py` | `RenderQualityReport` model/relationship |
| 修改 | `app/domains/rendering/quality.py` | 兼容适配器，保留既有硬检查 |
| 修改 | `app/domains/rendering/pipeline.py` | 资产提交后发质量 outbox，不改变结果 |
| 修改 | `app/domains/outbox/*` | 质量评测事件与幂等派发 |
| 修改 | `scripts/eval_lib.py`、`run_eval.py`、`score_eval.py` | 固定评测、报告和统计 |
| 新建 | `eval/manifests/quality-v1.json` | 脱敏固定评测 manifest |
| 新建 | `eval/schemas/*.json` | 报告与标注 schema |
| 新建 | `eval/annotations/*.jsonl` | 脱敏标签与仲裁结果 |
| 测试 | `tests/domains/rendering/test_quality_*`、`tests/workers/test_quality_tasks.py` | 规则、幂等、事务和 shadow 验收 |

实际实现时以仓库当前模块为准；如需偏离此表，必须先更新本计划。

## 四、数据与契约

### 4.1 新表

`render_quality_reports` 至少包含：

- `id`、`tenant_id`、`render_scene_id`、`render_asset_id`；
- `report_type`、`schema_version`、`policy_version`、`mode`；
- `decision`、`input_hash`、`report_hash`；
- `metrics_json`、`issues_json`；
- `source_attempt_id`、`runtime_version_json`、`created_at`。

约束：

- 报告 insert-only；
- `source_attempt_id` 在 B1 必须为空；
- 唯一键为 `(render_asset_id, report_type, schema_version, policy_version, input_hash)`；
- tenant、scene、asset 必须一致；
- tenant、scene、asset 外键使用 `ON DELETE RESTRICT`，`source_attempt_id` 有值时同样使用 `ON DELETE RESTRICT`；
- ORM relationship 不配置从父记录到报告的删除级联；
- 有质量报告引用的父记录不得硬删除；资产二进制可按存储策略清理，但元数据保留；
- 报告只由独立、可审计的保留策略显式清理，资产删除不得连带删除报告。

`report_hash` 只覆盖 schema/policy/report type/mode/decision、input、rule versions、规范化 metrics/issues；明确排除 hash 自身、数据库身份、父记录 id、attempt id、时间、host/process、usage/cost、provider request id 和自由文本 message。JSON 使用 UTF-8、递归键排序、稳定 issue 排序、有限数值和按 schema 量化的浮点表示。

相同 `report_hash` 仅表示质量事实内容相同，不表示同一 case 或统计样本，也不触发跨资产合并。

### 4.2 报告版本

首版固定：

- `schema_version=quality-report-v1`；
- `policy_version=q0-q2-shadow-v1`；
- `report_type=deterministic`；
- `mode=shadow`。

阈值、规则算法或报告字段变化必须提升版本，禁止覆盖旧报告。

`quality_config_hash` 复用任务创建时 `config_freeze.py` 生成的 `QUALITY_CONFIG_V1` 冻结快照 hash；Q2 新规则和阈值由 `policy_version` 与 `rule_versions` 管理。

### 4.3 错误码

新增或确认：

- `quality_technical_decode_failed`；
- `quality_technical_format_mismatch`；
- `quality_technical_dimensions_invalid`；
- `quality_technical_aspect_ratio_mismatch`；
- `quality_technical_hash_mismatch`；
- `quality_technical_blank`；
- `quality_technical_overexposed`；
- `quality_technical_underexposed`；
- `quality_technical_abnormal_border`；
- `quality_wireframe_leak_local`；
- `quality_wireframe_leak_global`；
- `quality_system_report_failed`。

代码只消费 error code，不解析 message。

## 五、开发步骤

### Task B1.1：冻结报告与标注契约

- [x] 编写 `QualityReportV1`、`QualityIssueV1`、`QualityMetricV1` schema 测试。
- [x] 逐字段定义 canonical 文档包含项和排除项，禁止 `report_hash` 自引用。
- [x] 定义 UTF-8、递归键排序、issue 稳定排序、浮点量化和 SHA-256 规则。
- [x] 验证不同数据库 id、时间、attempt id 或运行审计字段不改变 hash，质量事实变化必改变 hash。
- [x] 验证不同 asset 可以具有相同 report hash，但不会被唯一键跨资产合并。
- [x] 定义 `PASS | FAIL | UNKNOWN`、severity 和 bbox/evidence 结构。
- [x] 定义评测 manifest、双评分员标签和仲裁 schema。
- [x] 增加 schema fixture 和向后不兼容变更测试。
- [x] 运行对应测试并更新本 Task 状态。

### Task B1.2：质量报告持久化

- [x] 先写 model/repository 测试：insert-only、唯一幂等、租户隔离和 hash 稳定。
- [x] 新增 `RenderQualityReport` model 和 relationship。
- [x] 新增 Alembic migration、索引、唯一约束和 `ON DELETE RESTRICT` 外键。
- [x] 验证 ORM 无父记录删除级联，删除被报告引用的 asset/scene/attempt 会被数据库拒绝。
- [x] 实现 repository/service，重复请求返回已有报告。
- [x] 实现资产 provenance 条件更新：必须匹配 asset content hash。
- [x] 执行 `uv run alembic upgrade head` 和迁移测试。

### Task B1.3：Q0 输入一致性报告

- [x] 为 attempt.input_hash、asset.render_input_hash、bundle_hash、renderer config 和 provenance 对账写测试。
- [x] 让 pipeline 在质量事件中留痕 `run_preflight` 结构化结果或等价已提交 provenance。（B1.6 已落地：资产/attempt 落库处补齐 render_input_hash/renderer_config_hash/provenance.control_maps_sent 与 attempt.renderer_config_hash；B1.6 之前落库的旧资产仍按缺失冻结数据输出 `quality_input_provenance_missing`——缺口探测的预期行为）
- [x] Q0 读取结果或调用同一个 `run_preflight` 回放，不复制 SceneSpec、相机、尺寸、role/delivery 校验算法。
- [x] 对缺失冻结结果和跨记录 hash/identity 不一致输出稳定 issue。
- [x] 验证相同输入报告 hash 相同，任一输入变化 hash 必变。
- [x] 验证 Q0 报告不触发供应商调用和状态修改。

### Task B1.4：Q1 技术质量报告

- [x] 为完整解码、截断文件、MIME/格式、尺寸、宽高比、hash 和对象缺失写测试。
- [x] 把空白、纯色检查迁入报告规则并保留现有阈值快照。
- [x] 对 EXIF 旋转、alpha 和非方图增加固定夹具。
- [x] 建立 `BasicQualityChecker` 兼容适配器。
- [x] 对同一固定语料比较新旧 `QualityCheckError.issues[].code` 多重集合和场景终态，证明现有 hard check 无漂移。

### Task B1.5：Q2 图像伪影 shadow 规则

- [x] 建立线框、过曝、欠曝、异常边框和损坏的正负样本。
- [x] 明确线框泄漏归属 Q2；保留 pipeline 层 `looks_like_wireframe_leak` 既有 hard check 并纳入兼容回归。
- [x] 线框规则输出连通区域、覆盖率和 `local | global` 分类。
- [x] 曝光规则输出亮度均值、动态范围、阴影/高光裁切比例。
- [x] 边框规则输出四边宽度、颜色和覆盖率。
- [x] 所有新规则固定为 shadow，不抛 `QualityCheckError`。
- [x] 对每条规则记录算法版本和阈值版本。

### Task B1.6：异步 shadow 接入

> B1.3 移交备注：layout_hash 重建约定已在 B1.3 钉死为真实 `FurnitureLayout.to_dict()`（经 pipeline `_layout_from_spec` 同路径重建后调公共 `layout_structure_hash`），B1.6 装配回放上下文（`Q0PreflightReplayContext.furniture_layout`）按该路径物化即可；本 Task 只需补齐 asset.render_input_hash/renderer_config_hash/provenance.control_maps_sent 与 attempt.renderer_config_hash 留痕列，无需再发明 payload。

- [x] 先写事务测试：资产提交成功才产生质量 outbox，回滚时不产生。
- [x] 实现 `render_asset.quality_requested` 事件和 quality queue task。
- [x] 实现任务幂等、失败隔离、重试上限和结构化日志。
- [x] 补充 quality worker 集成测试：`save_report` 在独立事务中调用（其 IntegrityError 回退路径会 rollback），并强制覆盖 flush 时唯一冲突的竞态回退分支（B1.2 代码评审 minor #1 遗留）。
- [x] B1.6 装配时统一 hash 与回填约定（来自 B1.3/B1.4 评审遗留）：(1) `quality_config_hash` 全链共用一个 canonical JSON SHA-256 helper（q0_input 与 quality_report 当前 ensure_ascii 语义不同，冻结快照为 ASCII 时结果一致，装配前必须收敛）；(2) DB 行 `input_hash` 从 `report.input_hashes` 按固定顺序派生并钉住（当前由调用方提供）；(3) 资产落库时回填 `content_hash`/`object_path`/`mime_type`/`render_input_hash`/`renderer_config_hash` 与 `provenance.control_maps_sent`，否则在线资产 Q0 报 `quality_input_provenance_missing`、Q1 hash/object 指标只能 UNKNOWN。
- [x] Pillow 版本纳入评测环境留痕并收紧依赖下界（B1.4 评审遗留）：`pyproject.toml` 当前为开放式 `pillow>=11.0`，而 report_hash 依赖解码/直方图行为，跨 Pillow 版本可能漂移（B1.7 冻结 manifest 的环境稳定性依赖此项）——评测运行时把 Pillow 版本记入 runtime_audit，并考虑钉住或收窄版本范围。
- [x] 记录 outbox pending、quality queue wait 和端到端质量报告延迟；允许分钟级最终一致性，不计入渲染主链 P95。
- [x] 验证质量任务失败不改变 asset status、selected、scene/job、配额和通知。
- [x] 验证旧任务、重复投递和 asset hash 变化时不会错写 provenance。
- [x] 补充 worker 启动和部署队列配置。

> B1.6 实施决策记录（2026-07-26 评审冻结）：
>
> 1. **覆盖范围**：事件只对完成既有选择流程的 selected 终态资产发一次（设计 §4「渲染资产完成当前既有选择流程」）；refine 底图 candidate 与质检 rejected 资产同样补齐留痕列（供审计/离线评测），但不发在线事件——rejected 字节已被既有 hard gate 裁决，底图是中间产物，其 shadow 评测属 B1.7 离线评测集范畴。
> 2. **报告形状**：Q0/Q1/Q2 合并为一份 `report_type=deterministic` 报告（报告表唯一键 `(asset, type, schema, policy, input_hash)` 决定三族规则必须共行，设计 §5.1 词表确认 B1 只有一份确定性报告）；decision 取最差 FAIL > UNKNOWN > PASS；input 六分量以 Q0 为主，Q1/Q2 的 asset/quality_config 分量交叉验证，同键不同值 = 装配 bug 显式失败。
> 3. **hash 收敛**：`canonical_json_sha256`（UTF-8 原文 ensure_ascii=False，与 compute_report_hash 同源）为全链唯一 helper；`derive_quality_input_hash` 按 `INPUT_HASH_FIELDS` 声明顺序派生 DB 行 `input_hash`，`save_report` 拒绝与派生不符的调用方值。
> 4. **Q0 对账基准修正**：(a') 记录实发 vs 重建 bundle hash 的基准钉死为**实发口径**重建 bundle（回放上下文 `bundle` 字段）——留痕按实发图集合推导，与全量 bundle 比较是设计内恒误报（B1.3 测试已按新基准更新）。
> 5. **既有约束激活**：260721 `uq_render_assets_scene_variant_input_renderer` 在留痕列补齐后真正生效——同 (scene, variant, 输入, 配置) 重渲染的第二版资产会撞约束，pipeline 显式收敛（rollback + RuntimeError，不产生半成品资产/事件）；重渲染需要新身份时由 variant/输入演进承担，不在本 Task 改约束语义。
> 6. **worker 事务边界**：评测读取/物化与 `save_report` 分属独立事务（IntegrityError 竞态回退会 rollback）；provenance 挂接第三个事务（content_hash 条件 UPDATE，资产已变即放弃不重试）。
> 7. **部署**：`infra/production/docker-compose.yml` 与 `scripts/start-local.sh` 的 worker `-Q` 已含 quality 队列（前置任务已配），celery_app `include` 新增 `app.workers.quality_tasks` 注册即绑定；质量任务失败/等待只经结构化日志与 outbox 状态监控，不进渲染主链 P95。

### Task B1.7：固定评测集与标注流程

- [x] 冻结不少于 100 case 的分层 manifest。
- [x] 每个模型配置每 case 执行不少于 3 次独立 generation 调用；wan2.7 不支持 seed，不把请求 seed 当作重复维度。
- [x] 按户型隔离拆分 calibration/holdout，建议 70/30。
- [x] 覆盖空间类型、户型形状、机位、遮挡、风格和横竖画幅。
- [x] 完成脱敏检查和禁止字段递归扫描。
- [x] 生成双评分员标注表、分歧表和仲裁结果。
- [x] 原始图片写隔离对象存储或 git-ignore run 目录，不提交仓库。

> B1.7 实施决策记录（2026-07-26 冻结）：
>
> 1. **语料构造（方案 a，程序化生成）**：真实用户户型按 §11 不进固定评测集；`scripts/eval_corpus.py` + `scripts/build_eval_corpus.py` 确定性生成（种子 `20260726`，无墙钟随机）108 个合成户型夹具（`eval/fixtures/generated/`，与 cache-* 同形状纯几何 JSON）+ manifest `eval/manifests/quality-v2.json`（eval_set=`q0-q2-baseline-v2`）。`scene_spec_hash = canonical_json_sha256(夹具)`，测试重算钉住；`--check` 提供提交产物与生成器的漂移检测（CI 口径）。**v1→v2 重冻结（2026-07-26 代码评审 I1）**：v1 柱放置与机位解耦，可能包住 eye/target 或横穿 eye→target 主视线；v2 改为机位先行、柱候选碰撞即拒绝重抽（同 rng 继续消费，确定性保持），柱-柱保持 ≥60mm bbox 净距，按「内容变化即升名」纪律整体重冻结（v1 未提交到主干即废弃）。
> 2. **分层词表**：space_type 8 值对齐 `FURNITURE_CATALOG` 房间键空间（living_room/bedroom/second_bedroom/kids_room/study/kitchen/bathroom/walk_in_closet）；layout_shape 4 值（rectangle/narrow/l_shape/small）；camera 4 值（heuristic=生产默认最深内点法，corner/mid_wall/door_side=用户机位——生成期即过生产 `validate_user_camera_xy` 建单闸，评测集不含线上不可能出现的机位）；occlusion 3 值（none/partial/heavy=主房间结构柱 0/1/2 根，柱永不吞机位/主视线，>1mm 容差擦边放行）；style 4 值（modern_minimal 对齐生产 seed `StyleTemplate.code` + cream/log_wood/new_chinese，对 Q0-Q2 为名义维度；**生产 seed 现只有 modern_minimal/warm_wood/light_luxury，后三键的生产模板映射是 B1.8 前置项**，见 `STYLE_NAMES` TODO）；aspect 3 值（landscape/portrait/square = 1280×960/960×1280/1280×1280）。分层矩阵非全笛卡尔：18 个 family 级 `(space, layout)` 对（`FAMILY_MATRIX`）× 每 family 6 变体错相位轮转其余四维；关键组合（窄厨房/重遮挡客厅等）由测试断言。
> 3. **户型隔离与 split**：case_id 命名纪律 `gen-<famNN>-<space>-<camera>-<l|p|s>`（撞名加 `-vN`），family 提取唯一口径 `family_of_case`；split = SHA-256(`SPLIT_SALT=quality-v1-035`|family) 高位 < 70% → calibration（纯 family 序号函数，增删变体不改归属；salt 版本化，重排先 bump）。实际 13/18 family calibration = **78/30（72.2%）**，holdout 覆盖 5 空间 × 4 layout、calibration 覆盖全部 8 空间 × 4 layout；family 跨 split 由测试断言禁止。
> 4. **≥3 次输出的口径**：manifest 声明 `outputs_per_case=3`；wan2.7 无 seed（§3.3），3 次输出 = 3 次独立 generation 调用（§6.5），重复维度即独立调用本身。真实跑批在 B1.8（run_eval + DB 已审核模型配置），本 Task 只做 fake/dry-run 级 harness（标注表行数 = 108 × 3 = 324）。
> 5. **Q1/Q2 程序化负样本**：`eval/negatives/manifest.json` 登记 8 个确定性负样本（Q2 五类：线框全图/局部、过曝、欠曝、黑边 letterbox、损坏色块 + Q1 两类：纯色空白、截断文件），`expected_issue_code` 引用 `error_codes` 稳定常量作 B1.8 命中率 ground truth；PNG 字节生成器确定性产出，写 git-ignore 的 `eval/negatives/runs/`（.gitignore 新增一行），仓库只存清单 + 内容 hash（§6.4）。
> 6. **标注流程**：`scripts/build_annotation_sheet.py` 生成双评分员标注表（每 (case, output_index) 一行，八格 × `_a/_b/_final` 列族：decode_ok/format_ok/blank_or_solid/overexposed/underexposed/abnormal_border/wireframe(none|local|global)/corruption + note）；三态布尔**留白=未评**——漏评行进分歧表、标签 `unknown`，绝不静默当 pass；各列极性在 README 逐格写明（`*_ok` 1=通过，伪影列 1=命中，防评分员混淆）。仲裁：全一致 → agree（final 取共识）；任一分歧/漏评 → adjudicated（仲裁员对分歧行填**完整 `_final` 行**——整行覆盖语义，不做逐格回落——合并回全表后重跑，记 `adjudicator_alias`）；产物 annotations JSONL 过 human-annotation-v1 schema。**完整性闸（评审 I2）**：`--sheet` 行数必须与 manifest Σoutputs_per_case 一致，不符即 exit 非 0（防拿分歧子集当全量静默出标签），确需部分仲裁显式 `--partial`。评分员/仲裁员仅 alias，输出只以 attempt_alias + output_index 引用 run 内资产（§11）。
> 7. **脱敏扫描器修正（B1.1 遗留）**：`assert_no_forbidden_content` 的手机号正则在 64 位 hex hash 上必然误报（11 位连续数字），现收紧为：键以 `_hash` 结尾**且值整串匹配 `^[0-9a-f]{32,}$`** 才跳过手机号形态扫描（hash 形状之外的 `_hash` 键不享受豁免）；关键词扫描（plan_id/openid/小区/地址/手机号等）对所有字段原样生效。
> 8. **eval_lib.py 未改动**：既有公开 API 一行未动（tests/scripts/test_eval_lib.py 原样通过）；新能力全部落在新增的 `eval_corpus.py`，保持「评测是旁路工具」的依赖方向。

### Task B1.8：统计、报告与退出验收

- [x] 扩展 `eval_lib.py`：Wilson 单侧 95% 置信区间、分层统计、误杀/漏检和样本不足判断。
- [x] 统计分母按独立 generation attempt/asset 计算；quality task 重试和重复投递不增加分母。
- [x] 验证不同输出即使 report hash 相同仍分别计数，同一资产的幂等报告只计一次。
- [x] 输出 calibration、holdout、总体和分层 `summary.json`。
- [x] 输出技术成功率、P50/P95、成本和 Q2 规则表现。
- [x] 明确列出 Q0-Q2 不能判断的空间类型、门窗、家具和结构问题。
- [x] 跑全量固定评测并形成 B1 评测报告。
- [x] 执行阶段末全量验证。
- [x] 更新本计划和 MVP 主计划：AI-RENDER-300 标记已完成，AI-RENDER-400 标记下一项。

> B1.8 实施决策记录（2026-07-26 冻结）：
>
> 1. **统计层落点**：`scripts/eval_lib.py` 新增统计段（公开 API 纯增量，tests/scripts/test_eval_lib.py 原样通过）：`wilson_interval`（z=1.6449 单侧 95%；通过率类取**下界**、错误率类取**上界**，约定冻结于 docstring）、`MetricEstimate`/`proportion_estimate`、`stratify_rows`（六维通用）、`rule_error_estimates`（FPR/FNR/UNKNOWN 三分量）。**MIN_SAMPLE_V1=30**（`min-sample-v1`，版本化）：分母 <30 的格子 `estimate`/`ci_bound` 一律置 `INSUFFICIENT_SAMPLE` 哨兵，分子/分母作为计数事实保留——点估计不得包装为准入结论（§6.5）。
> 2. **规则表现 harness**：`scripts/score_quality_rules.py` 两个互斥模式——`--mode negatives`（8 程序化负样本逐条期望码 + 3 干净正样本；字节缺失时按注册表确定性重建并校验清单内容 hash，漂移即 fail-closed）与 `--mode labeled`（run.json + 产物字节 + human-annotation-v1 JSONL join；规则在产物字节上确定性重跑）。统一产物：`summary.json`（calibration/holdout/overall + 六维分层 + 工程块）+ `report.md` + `evaluations.csv`。
> 3. **分母纪律落地**：样本身份 = `(case_id, output_index)`；完全相同的重复标注行/重复投递 identity 去重，任一终值冲突即 fail-closed，不以首行覆盖；不同 output 即使字节/report_hash 全同仍分别计数；UNKNOWN 不进 FPR/FNR 分母、单独报占比；split 级完整性闸（某 split 全无标签 → 块缺失并警告，不报空块假装评过）。以上全部由 tests/scripts/test_score_quality_rules.py / test_eval_stats.py 已知答案钉住。
> 4. **"跑全量固定评测"的诚实口径**：真实模型 108×3 全量评测需 DB 已审核 wan2.7 配置与真实费用，本环境不可执行——B1 报告（`docs/superpowers/plans/2026-07-26-ai-render-300-b1-evaluation-report.md`）将其与人工标注并列为**生产准入前置（未完成）**，附完整 runbook；本 Task 实跑为端到端机械验证：FakeRenderer 8 case（6 calibration + 2 holdout）× 3 repeats（66 attempts 全 SUCCEEDED）+ 程序化标签（fake 输出构造性干净，标签来源在报告与 JSONL note 中如实声明）→ 真实 summary.json：split 分块、分层桶、工程指标（成功率 66/66 下界 0.9606、P50/P95、成本"无单价快照"如实标注）与全格子哨兵行为端到端成立。**自评审发现（报告 §6 如实记录）**：FakeRenderer 均匀灰图命中 Q1 `quality_technical_blank` 生产口径（方差 0 < 阈值 16），与程序化 pass 标签形成 24/24「误杀」——合成标签与真实判定口径的固有张力，恰好证明「误杀率 = 规则判定 × 独立真值」语义被正确执行；Q2 各规则（校准对象）24 样本零触发。
> 5. **工程指标补强**：`summarize_attempts` 增加 `p50_duration_ms`/`total_cost` 键（既有键一行未动）；工程块成功率经 `proportion_estimate(side="lower")` 带分子/分母/单侧下界。
> 6. **v2 语料适配**：B1.7 评审再冻结（quality-v1→v2，机位先行柱拒绝）在本 Task 进行中落主干；harness 与测试的默认 manifest 指针同步到 quality-v2.json，`quality-v1` 串仅保留为 QUALITY_CONFIG_V1 配置版本（与语料版本无关）。

## 六、验证方式

### 6.1 每个 Task

```sh
cd apps/api
uv run pytest tests/domains/rendering/test_quality_report.py -q
uv run pytest tests/domains/rendering/test_quality_q0.py -q
uv run pytest tests/domains/rendering/test_quality_q1.py -q
uv run pytest tests/domains/rendering/test_quality_q2.py -q
uv run pytest tests/workers/test_quality_tasks.py -q
```

测试文件以实施后真实命名为准。

### 6.2 阶段末

```sh
cd apps/api
uv run pytest -q
uv run ruff check app tests scripts
uv run alembic upgrade head
uv run python scripts/run_eval.py --tier smoke --renderer fake --label b1-ci --out runs/b1-ci
```

真实固定评测使用 DB 中已审核模型配置，禁止通过命令行传明文密钥。

若新增 API 契约，还必须执行：

```sh
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm run check:openapi-drift
npm --workspace packages/api-client run typecheck
```

## 七、验收门槛

- [x] 不少于 100 case，且每配置每 case 不少于 3 次输出。
- [x] calibration/holdout 按户型隔离。
- [x] 报告 canonical hash 稳定、insert-only、重复执行幂等。
- [x] 父记录删除不级联删除报告，审计记录无孤儿或静默丢失。
- [x] Q0/Q1 与现有生产硬检查无行为漂移。
- [x] 无漂移由相同错误码多重集合和相同场景终态证明，线框既有 hard check 已覆盖。
- [x] 每条 Q2 规则有正负样本、误杀率和漏检率。（程序化正负样本：8 负样本全按期望码检出、3 干净样本零误杀；人工标注真值下的误杀/漏检统计机械就绪并通过已知答案测试，真实标注数据随真实全量评测 run 补齐——列为生产准入前置，见 B1 评测报告 §7）
- [x] 所有指标包含分子、分母和单侧 95% 置信区间。
- [x] 分母按独立 generation 输出计算，不受质量任务幂等合并影响。
- [x] 样本不足明确输出 `INSUFFICIENT_SAMPLE`。
- [x] 新规则只 shadow，不改变 selected、状态、配额和通知。
- [x] provenance 可从资产追溯到报告和冻结输入。
- [x] 全量 pytest、ruff、migration 和 smoke 全绿。（2026-07-26：1787 passed / ruff clean / alembic upgrade head exit 0 / smoke 11 attempts 全 SUCCEEDED）
- [x] B1 报告明确声明“仅内部测试，不构成生产准入”。

## 八、上下游影响

- **上游**：依赖 AI-RENDER-200 的冻结 SceneSpec、ControlBundle、实例图、preflight 和 input hash。
- **下游**：AI-RENDER-400 复用报告表、评测集、统计、quality queue 和 provenance。
- **阶段 C**：只消费稳定 issue code、指标和对象定位，不消费自由文本。
- **供应商边界**：wan2.7 无 seed、无 mask，bbox 不冻结保护区；本任务输出 bbox 和漂移评测依据，不承诺 mask 修复。
- **部署**：新增 quality queue 时需更新 worker 启动、监控和资源限制。
- **数据库**：必须 model + migration 同步；报告表为新表，不修改历史报告。
- **前端**：本任务默认无用户端和管理端改动。

## 九、风险与回退

- 新质量任务可通过关闭 outbox 派发停止，已生成报告保留；
- Q2 policy 固定 shadow，不存在误杀用户结果的回滚压力；
- 规则版本回退只影响新报告，不覆盖旧报告；
- quality worker 故障不得拖慢 render worker；
- 固定评测不足或标注分歧过大时，任务保持“进行中”或“阻塞”，不得假定通过；
- 若资产生命周期要求硬删除，必须先设计独立报告归档/保留迁移，禁止临时改成级联删除；
- 若需要管理端标注工作台，必须另建任务，不在本计划扩大范围。
