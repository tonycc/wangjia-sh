# QUALITY-001 确定性结构与基础图质量闸实施计划

- 日期：2026-07-21
- 任务编号：QUALITY-001
- 任务名称：确定性结构与基础图质量闸
- 状态：已完成（2026-07-22，真实 Blender 与用户人工验收、全量回归及文档收口均通过）
- 计划确认状态：已确认
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 关联主计划：[AI 装修渲染平台 MVP 实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 前置任务：[RENDER-002 PBR 基础图生产管线](2026-07-20-task-render-002-pbr-base-production-pipeline-implementation-plan.md)
- 后续任务：SHADOW-001 新旧链双轨影子评测

## 1. 任务目标

在 RENDER-002 已能生成完整 PBR frame bundle 的基础上，建立 production 确定性质量闸，使每个 `pbr_base` candidate 在持久化前经过可复现、可解释、可审计的两阶段校验：

1. 渲染前校验冻结 `SceneSpecSnapshot`、编译 package、资产引用、相机与家具约束一致；
2. 渲染后校验 PBR 主图可解码、非空白、曝光可交付，G-buffer 与 package 中的结构事实一致；
3. 输出版本化 `QualityReport`，记录规则版本、阈值、输入 hash、指标、问题码和结论；
4. 只有质量闸通过时才允许创建 `status=candidate, variant=pbr_base` 的 `RenderAsset`；
5. 失败时留下独立 `quality_check` attempt，不创建候选资产、不改变 selected 资产、不影响旧 AI 主链；
6. 使用固定客厅/卧室结构夹具和真实 Blender smoke 证明基础图达到独立交付下限。

本任务只建立 PBR candidate 的准入资格，不把 PBR 结果设为 selected，不向用户展示，不启动双轨调度，也不修改配额和通知行为。

## 2. 第一性原则与已冻结边界

### 2.1 唯一事实源

- `SceneSpecSnapshot` 是结构、布局、风格和相机的唯一事实源；
- compiler 负责把事实编译成稳定 package，quality gate 不得创建第二套布局或相机算法；
- renderer 只执行 package 中冻结的几何、材质和矩阵，quality gate 只验证结果，不做自动修图或运行时纠偏；
- 机械规则和阈值必须有显式版本，相同输入、相同规则版本必须得到相同报告 hash 与结论。

### 2.2 失败优先于错误交付

- 缺失 required 资产、hash 不匹配、非法相机、结构采样失败、开口被错误填充、required 家具缺失、PNG/G-buffer 损坏均为 hard fail；
- 警告只能用于不影响结构事实和独立交付的可观察项，不得把 hard fail 降级为 warning；
- 质量失败不得创建 `RenderAsset`，不得复用先前不同质量规则版本下的成功资产；
- 质量失败不触发 AI 兜底、不改变现有 AI scene 状态；后续选择和回退由 SHADOW-001/ROLLOUT-001 负责。

### 2.3 不使用非确定性裁判

- production hard gate 不调用 VLM、生成模型或外部网络服务；
- 美观主观评分不作为本任务自动 hard gate；
- “独立交付下限”由可解码、尺寸、空白、曝光、结构、可见性和固定样例人工验收共同证明；
- VLM 或双盲评测如后续需要，只能作为 SHADOW-001 的补充证据。

### 2.4 版本与兼容策略

- 给 production render package 增加结构采样、开口投影和实例最低可见像素等质量期望时，必须提升 package schema 和 compiler/rule 版本；
- 不允许在同一 schema/compiler 版本下静默改变 canonical JSON 语义；
- 已有内容寻址 artifact 保持可读且不可覆盖，新版本生成新的 artifact/package hash；
- 本任务不改变外部 API；如实现中发现必须修改 API 或数据库结构，应先更新本计划并说明兼容性和迁移策略，再继续开发。

## 3. 质量契约

### 3.1 `RenderScenePackageV2` 质量期望

在现有 package 基础上增加由 compiler 确定性生成的期望数据：

- `sample_points`：稳定 sample ID、像素坐标、期望 depth、normal、semantic ID、instance ID 与容差；
- `opening_projections`：开口 ID、宿主墙、投影边界、期望可见/开口像素比例与容差；
- `visible_instance_min_pixels`：每个 required 家具实例的最低可见像素数；
- `quality_expectation_version`：声明生成上述期望的规则版本。

家具关系约束不属于本任务的 package 质量期望。`SceneSpec` 当前不输出 solver 的权威约束图，compiler 不得从最终位置反推 `back_to`、`beside`、`faces`、`in_front_of`、`clearance` 等关系作为自证；该能力须在后续独立任务中先扩展并冻结 solver 输出契约，再接入质量校验。

最低可见像素不能只使用全局常数。compiler 应基于相机投影、canonical bounds 和输出尺寸计算实例级下限，同时保留绝对噪声下限，避免“家具只剩十几个像素仍算存在”。

### 3.2 `QualityGateConfigV1`

版本化配置至少包含：

- PNG 最小/精确尺寸和允许色彩模式；
- 空白图灰度方差、最大单色占比；
- 曝光暗部/亮部裁切比例、亮度分位动态范围；
- depth/normal 合法范围与容差；
- semantic/instance 覆盖、未知 code、required 家具可见像素阈值；
- sample point depth/normal/ID 容差；
- opening projection 填充率与覆盖容差；
- protect mask 二值性、尺寸和规则版本；
- warning 与 hard fail 的稳定分类。

空白图初始基线复用现有 production `BasicQualityChecker` 的 `variance >= 16`、`single_color_ratio <= 0.92`。曝光与投影阈值必须先在已人工验收通过的 RENDER-002 固定样例上测量并记录，再冻结为 V1；不得仅为让失败样例通过而放宽阈值。若实测要求调整本计划中的规则，必须先同步计划后继续实现。

### 3.3 `PbrQualityReportV1`

报告至少记录：

- schema/rule/config 版本和 `quality_config_hash`；
- scene、snapshot、package、renderer config、bundle manifest hash；
- 每项检查的 `check_id`、状态、指标、阈值、问题码与对象 ID；
- 总结 `PASS | FAIL`、hard fail 数、warning 数；
- canonical JSON 和 SHA-256；生成耗时只记录到 attempt/log，不进入报告 hash；
- 不记录签名 URL、临时目录或机器绝对路径。

报告写入内容寻址对象路径，`RenderAsset.provenance_manifest_json` 只保存稳定 object path/hash/版本；签名 URL 仍只作为读取手段。

## 4. 两阶段质量闸

### 4.1 渲染前确定性校验

production gate 应组合现有校验能力，不复制领域算法：

1. 重新验证 snapshot canonical hash，并运行现有 `SceneSpec` 领域校验；
2. 验证 package 的 snapshot ID/hash、compile input hash、package hash 与 compiler/rule 版本；
3. 验证 GLB、required render LOD、PBR texture 的对象路径、大小、SHA-256、状态、许可证和质量版本；
4. 验证 semantic/instance ID 唯一映射、required 家具权威矩阵和 source → world 一致性；
5. 验证相机有限值、clip 范围、视线基向量和目标空间合法性；
6. 验证 required 家具权威变换、落地状态和 OBB/SAT 碰撞；家具关系、门区和最小通道约束由上游 solver 负责，不在本任务重复推导；
7. 验证 quality expectation 中的 sample point、opening projection 和实例阈值可计算且引用存在。

compiler 已经拒绝的结构或资产错误应保留原稳定错误码；quality gate 只增加跨 snapshot/package/输出阶段才能发现的错误，不建立另一套宽松解释。

### 4.2 渲染后 bundle 完整性校验

在对象存储写入与候选资产创建前，对内存中的 bundle 执行：

- 六类输出齐全、byte size、SHA-256、dtype、坐标空间与 manifest 一致；
- `pbr_base.png` 和 `protect-mask.png` 完整解码且尺寸精确匹配 manifest；
- depth/normal/semantic/instance buffer 长度正确，不含非法 NaN/Inf 或未知非零 code；
- depth 命中值位于相机 near/far 范围，miss value 与背景 ID 语义一致；
- 命中像素的 world normal 长度和背景 normal 符合契约；
- protect mask 只包含允许值，并与受保护 semantic 集合及膨胀规则对账；
- renderer/package/config hash、版本和 output object path 均一致。

### 4.3 图像独立交付校验

- 空 bytes、解码失败、尺寸错误直接失败；
- 灰度方差、最大单色占比用于识别空白/纯色输出；
- 亮度分位动态范围、暗部/亮部裁切比例用于识别全黑、全白和严重过曝/欠曝；
- 指标在固定色彩空间和固定缩放规则上计算，避免 Pillow/平台默认差异；
- 不把构图审美或风格偏好伪装成确定性结构规则。

### 4.4 结构与家具对账

- sample point 对账 depth、normal、semantic ID 和 instance ID；
- opening projection 对账门窗区域，防止洞口被墙体错误填充或投影漂移；
- required furniture 必须达到实例级最低可见像素，且 manifest 声明与 instance buffer 一致；
- 家具权威矩阵和关系在渲染前机械验证，renderer 不允许重新布局；
- 固定夹具必须覆盖矩形卧室、多开口紧凑卧室、矩形客厅和 L 形客厅。

## 5. Pipeline、幂等与审计语义

### 5.1 attempt 生命周期

- `pbr_render` attempt 继续记录 renderer 调用；
- renderer bundle 形成后，write-ahead 创建 `attempt_type=quality_check`；
- quality attempt 的 `input_hash` 使用 bundle manifest hash，`renderer_config_hash` 字段承载 `quality_config_hash`，`runtime_version_json` 记录 quality/compiler/renderer 版本；
- PASS 时将 quality report hash 写入 `output_manifest_hash`，创建 candidate asset 后回填 `asset_id`；
- FAIL 时记录稳定 `error_code` 与 report hash，不创建 candidate asset，并将对应 `pbr_render` attempt 终结为失败或质量拒绝状态，禁止留下“成功但无可复用资产”的歧义；
- 同一 scene、bundle hash、quality config hash 的重复消息复用成功结果，不重复生成资产；规则版本变化必须重新质检。

现有 `RenderAttempt` 字段足以表达上述语义，因此计划不新增数据库字段。若实现验证发现无法无损表达，必须先更新本计划并新增 model + Alembic migration，不能只改 model。

### 5.2 持久化顺序

建议顺序：

```text
compile/package pre-gate
  → pbr_render write-ahead attempt
  → renderer 产出内存 bundle
  → quality_check write-ahead attempt
  → post-gate + canonical quality report
  → 始终写 quality report 到不可覆盖对象路径
  → PASS 时写 bundle 并原子创建 pbr_base candidate asset
  → 完成两个 attempt；FAIL 时不写 bundle、不创建 asset
```

任何 fencing 失效、对象存储失败、数据库唯一冲突或进程中断都必须复读并重验 hash，不得覆盖旧证据。临时目录、失败中间文件和残留 Blender 进程继续使用 RENDER-002 的清理边界。

### 5.3 日志与指标

结构化事件至少包含：

- `pbr.quality.started`、`pbr.quality.passed`、`pbr.quality.failed`；
- scene/snapshot/package/bundle/config/report hash；
- 规则版本、失败问题码、各阶段耗时；
- 不输出图像 bytes、签名 URL、绝对路径或租户敏感内容。

## 6. 本次范围

### 包含

- production render package 质量期望与显式版本升级；
- 确定性 pre-render/post-render quality gate；
- PBR 图像、G-buffer、protect mask、结构采样、开口投影和家具可见性校验；
- canonical quality report、内容寻址存储、`quality_check` attempt 和 provenance 关联；
- PBR pipeline 在创建 candidate asset 前的强制准入；
- 固定夹具、错误注入、幂等/中断/对象存储失败测试；
- 真实 Blender smoke、人工独立交付验收和全量回归；
- 完成后同步任务计划、总体迁移计划、MVP 主计划与规格索引状态。

### 不包含

- 把 `pbr_base` 设置为 selected 或向 C 端展示；
- 新旧链自动双轨调度、AB 分流、配额或通知变更；
- AI enhancer、AI 结构保护比较、VLM hard gate；
- SHADOW-001 的成功率/P95/成本对比和准入结论；
- ROLLOUT-001 的租户灰度、回退和旧链流量切换；
- 管理端或小程序质量报告 UI；
- 与质量闸无关的渲染器美术重做、资产库扩充或基础设施建设；
- **家具关系约束验证**（`back_to`、`beside`、`faces`、`in_front_of`、`clearance`、门区和通道）——`SceneSpec` 不输出 solver 约束图，从最终位置反推属于循环论证。2026-07-22 用户确认移出 QUALITY-001；后续须先扩展并冻结 solver 输出契约，再由独立任务实现。当前只保留权威变换、落地和 OBB/SAT 碰撞检测。

## 7. 预计涉及文件与模块

新增：

```text
apps/api/app/domains/rendering/pbr_quality.py
apps/api/tests/domains/rendering/test_pbr_quality.py
docs/eval/results/quality-001-fixed-fixture-verification.md
```

修改：

```text
apps/api/app/integrations/scene_renderer/base.py
apps/api/app/integrations/scene_renderer/bundle.py
apps/api/app/domains/scene_compiler/compiler.py
apps/api/app/domains/scene_compiler/schemas.py
apps/api/app/domains/rendering/pbr_pipeline.py
apps/api/app/core/config.py                         # 仅在阈值需要 env/runtime 配置时
apps/api/eval/renderer-fixtures/**                 # 通过生成脚本更新 package/hash
apps/api/scripts/build_renderer_fixtures.py
apps/api/tests/domains/rendering/test_pbr_pipeline.py
apps/api/tests/domains/scene_compiler/test_compiler_core.py
apps/api/tests/integrations/scene_renderer/test_contracts.py
apps/api/tests/scripts/renderer_spike/test_evaluator.py
docs/superpowers/plans/2026-07-18-scene-first-rendering-migration-implementation-plan.md
docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md
docs/superpowers/specs/README.md
```

从 spike 提炼算法时，production 不得运行时 import `apps/api/scripts/renderer_spike`。共享纯函数应迁入 production 领域模块，spike 测试可改为验证 production 实现，避免两套指标漂移。

## 8. 实施步骤

### 步骤 1：冻结契约、阈值和失败测试 ✅

- [x] 盘点现有 SceneSpec、compiler、bundle validator、BasicQualityChecker 与 spike evaluator 的可复用规则。
- [x] 冻结 package V2、quality config/report schema、canonical/hash 和稳定问题码。
- [x] 使用已验收固定样例测量曝光、动态范围、投影和家具可见性指标，记录 V1 阈值依据。
- [x] 先补 package hash/version、PNG/G-buffer、结构采样、开口、家具和 quality report 的失败测试。
- [x] 若契约或阈值偏离本计划，先更新本计划再进入实现。（2026-07-22 已同步家具关系校验范围变更）

### 步骤 2：实现 compiler 质量期望与 pre-render gate ✅

- [x] 由 compiler 确定性生成 sample points、opening projections 和实例最低可见像素。
- [x] 提升 package/compiler/rule 版本，确保旧 artifact 不被错误复用。（schema V2, compiler v7）
- [x] 组合现有 SceneSpec、资产和家具基础校验形成 pre-render gate。（覆盖权威变换、落地和 OBB/SAT 碰撞；家具关系约束已确认移出本任务）
- [x] 重建四个固定 fixture package，并复核 canonical/hash、相对 URI 和许可证清单。（package-v2.json 已落盘；stamped roundtrip + 物理完整性 + 相对 URI + 许可证审计通过）

### 步骤 3：实现 post-render gate 与质量报告 ✅

- [x] 提炼并实现 bundle、PNG、曝光、depth/normal、ID 和 protect mask 校验。
- [x] 实现 sample point、opening projection 和 required furniture 可见性对账。
- [x] 输出排序稳定的 `PbrQualityReportV1` canonical JSON 与 SHA-256。
- [x] 验证相同输入重复运行报告一致，不包含时间戳、绝对路径等非确定性字段；耗时只进入 attempt/log，不进入报告 hash。

### 步骤 4：接入 PBR pipeline 与审计留痕 ✅

- [x] 在 bundle 持久化和 candidate asset 创建前强制执行 quality gate。
- [x] 增加 write-ahead `quality_check` attempt、稳定失败状态和 report provenance。
- [x] 完成成功复用、质量失败、规则版本变化、唯一冲突、fencing 与对象存储失败语义。
- [x] 确认 feature flag 关闭时旧 AI 主链行为不变，且本任务不创建 selected 资产。

### 步骤 5：固定夹具与真实 Blender 验收 ✅

- [x] 四个固定夹具通过 production pre/post gate 和错误注入测试。（V2 编译、pre-render gate、post-render gate、hash 稳定性、stamped package roundtrip 审计均通过）
- [x] 对空白、过曝/欠曝、损坏 buffer、未知 code、家具像素不足、sample depth/normal/ID 错误、开口不可见、开口投影偏移、家具 forward 不一致、家具未落地、OBB/SAT 碰撞构造负例并确认稳定拒绝。（家具关系约束负例不在本任务范围，2026-07-22 用户确认）
- [x] 真实 Blender 4.5.11 LTS 重跑卧室、客厅各一个 1024 样例，验证六类输出、quality report、hash 链与残留进程；provenance/attempt 写入语义由 pipeline 集成测试对账。（2026-07-22 两个样例均 PASS）
- [x] 修复有条件验收发现的渲染基线问题：墙面改用语义类别正确的白色哑光乳胶漆 surface preset；compiler 将 StyleKit 灯光冻结到 package，Blender driver 严格执行 package 的环境光、灯具、曝光和 tone mapping；未放宽质量阈值。（2026-07-22 v4 卧室、客厅真实 Blender 均 PASS）
- [x] 生成审计友好的验收说明和最小必要图片，完成人工“基础图可独立交付”检查。（2026-07-22 用户确认 v4 卧室、客厅基础图最终验收通过）

### 步骤 6：全量验证与文档收口 ✅

- [x] 运行受影响 pytest、全量 pytest 与 Ruff。（受影响专项 137 passed；全量 1335 passed, 2 skipped；Ruff PASS）
- [x] 如涉及数据库结构，执行 Alembic upgrade/roundtrip；无结构变更时记录“不涉及 migration”。（不涉及数据库结构或 migration；Alembic 唯一 head 与当前数据库均为 `260721_render_002`）
- [x] 运行 OpenAPI 导出、client 生成、漂移检查、管理端/小程序 typecheck/lint/UI 契约检查，确认无外部契约漂移。（仅产生预期的 compiler 默认版本 v6→v7；生成 client、漂移检查、各 workspace typecheck/lint/UI 契约和测试全部通过）
- [x] 运行真实 Blender smoke、`git diff --check` 和依赖安全审计。（v4 卧室/客厅 PASS、无残留进程；diff check PASS；npm audit 无 high/critical，1 个既有 ECharts moderate 公告记录为非阻塞遗留风险）
- [x] 用户人工验收通过后，更新本计划、总体迁移计划、MVP 主计划和规格索引为已完成；指定 SHADOW-001 为下一项。

## 9. 验证矩阵

| 范围 | 验证 |
|---|---|
| package/报告契约 | Pydantic 正反例、canonical/hash 金标准、版本升级与旧 artifact 不复用 |
| pre-render gate | snapshot/package/hash、相机、资产、材质、权威矩阵、落地、OBB/SAT 碰撞和引用完整性 |
| PNG/PBR | 解码、精确尺寸、空白、单色、暗/亮裁切、动态范围、损坏输入 |
| G-buffer | 长度、dtype、NaN/Inf、near/far、normal、未知 code、背景一致性 |
| 结构对账 | sample point、opening projection、semantic/instance coverage、required 家具最低像素 |
| protect mask | 解码、尺寸、二值性、semantic 集合、膨胀规则版本 |
| pipeline | write-ahead attempt、PASS/FAIL、无失败资产、幂等、fencing、存储失败、唯一冲突 |
| 回归 | 旧 AI pipeline、feature flag 关闭、配额、通知、selected 资产不变 |
| 真实引擎 | Blender 版本、1024 输出、质量报告、provenance、无残留进程、人工验收 |
| 仓库 | 全量 pytest、ruff、OpenAPI drift、前端 typecheck/lint/UI 校验、diff check |

## 10. 完成标准

只有同时满足以下条件，QUALITY-001 才能标记为已完成：

- [x] production package 质量期望和 quality config/report 均有显式版本与 canonical hash；
- [x] pre-render 与 post-render hard gate 已接入 candidate asset 创建之前；
- [x] 任一 hard fail 都有稳定问题码、失败 report 和 `quality_check` attempt，且不创建候选资产；
- [x] 四个固定夹具全部通过，范围内关键负例全部被拒绝；家具关系约束验证已于 2026-07-22 经用户确认移出 QUALITY-001；
- [x] 至少卧室、客厅各一个真实 Blender 1024 样例通过并完成人工独立交付验收；
- [x] 旧 AI 主链、配额、通知和 selected 资产行为无变化；
- [x] 全量自动化与仓库检查通过；
- [x] 用户确认验收，相关计划和索引同步完成，SHADOW-001 被指定为下一项。

## 11. 当前进度

- [x] 用户/架构确认本实施计划。
- [x] 步骤 1：冻结契约、阈值和失败测试。（2026-07-21 完成）
- [x] 步骤 2：实现 compiler 质量期望与 pre-render gate。（2026-07-22 完成，含 fixture V2 落盘）
- [x] 步骤 3：实现 post-render gate 与质量报告。（2026-07-21 完成）
- [x] 步骤 4：接入 PBR pipeline 与审计留痕。（2026-07-21 完成）
- [x] 步骤 5：固定夹具与真实 Blender 验收。（自动化与真实 Blender 完成：v4 卧室/客厅 1024 均 PASS，六类输出、质量报告、hash 链和无残留进程已验证；墙面材质与室内亮度已修复，2026-07-22 用户最终人工验收通过）
- [x] 步骤 6：全量验证与文档收口。（1335 passed, 2 skipped；Ruff、Alembic、OpenAPI/client、admin/wechat、真实 Blender、diff check 与依赖审计完成）
