# AI-RENDER-620：真实户型输入保真与三图风格控制整改实施计划

状态: 进行中（R8 本地真实流程缺陷修复，待新任务复测）

任务编号：AI-RENDER-620

来源问题：生产实测持续出现效果图与用户选定视角不一致、窗户被生成成门、凭空新增门、
家具占满画面、空间整体感不足，以及已选风格不能形成稳定视觉约束。

上游规格：[AI 唯一生产渲染链优化设计](../specs/2026-07-24-ai-only-production-rendering-design.md)

关联上线任务：[AI-RENDER-610 受控生产环境上线](2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)

关联质量任务：

- [阶段 B：AI 渲染质量评测与结构语义裁决设计](../specs/2026-07-26-ai-render-stage-b-quality-evaluation-design.md)
- [阶段 C：针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md)
- [AI-RENDER-600 D6-C 公开生产质量准入](2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md)

R0 基线记录：[AI-RENDER-620 R0 现状证据与文档真源基线记录](2026-07-29-ai-render-620-r0-baseline-record.md)

## 1. 目标与成功定义

本任务不以继续堆叠 Prompt 为主要修复手段，而是把“用户确认的真实户型、家具布局、
选定视角、输出画幅、风格参考”收敛为一份可冻结、可回放、可核对的输入事实，再将该
事实稳定地交给主渲染模型。

整改后的主链路目标为：

```text
真实酷家乐结构
  → 规范化 SceneSpec（墙/门/窗/开口/标高）
  → 冻结家具布局与 CameraViewport
  → 同源 whitebox + semantic + instance
  → 绑定经审核的 style_ref
  → capability/preflight
  → whitebox + semantic + style_ref 三图主渲染
  → 立即展示主结果
  → Q2/Q3 异步 shadow 质检与可观测性
```

成功必须同时满足：

- 效果图使用的空间结构、家具布局、机位和画幅能够追溯到用户当时确认的同一快照。
- `FloorWindow`、`BayWindow`、落地窗、飘窗、推拉门等供应商类型不会因大小写或命名
  变体被错误地归为普通家具/构件。
- 窗和门的二维跨度、所属墙面、窗台高度、窗顶高度来自真实结构，不再用整面墙或固定
  `0.9m～2.2m` 代替。
- 小程序视角预览、控制图和供应商输出使用同一画幅与投影契约；禁止各自二次裁剪。
- 核心家具优先完整入镜，同时保留连续墙、地、顶和空间纵深；不再把家具填满整个画面。
- 风格参考图作为第三张主模型输入，只控制材质、配色、灯光、软装和家具风格，不承担
  门窗、墙体、家具布局或相机事实。
- Q3 继续保持 `shadow`，恢复模式继续保持 `off`；无论 Q3 结论如何，供应商已成功返回
  的主结果都可以在小程序中看到。
- 供应商或确定性输入失败时，小程序仍展示已选机位预览/最近一次可用结果和重试入口，
  但不得把预览图伪装成已完成的 AI 效果图。

## 2. 当前审计结论

### 2.1 当前实际仍是双图输入

当前 `ControlBundle` 只构建 `whitebox + semantic`，`style_ref` 只有角色常量和文档口径，
没有真实资产绑定、冻结和投递；协议能力矩阵也只放行 `whitebox/semantic`。

因此当前风格主要依赖文字 Prompt。用户选中的风格模板不能形成稳定的图像级视觉约束。
目标规格中虽然已经定义三图输入，但代码尚未完成该闭环。

### 2.2 户型结构在进入控制图前已经可能失真

真实酷家乐适配器存在以下确定性问题：

- 类型分类依赖大小写敏感的精确字符串，`FloorWindow` 等真实类型可能落入普通元素。
- 开口关联 `wallId` 时，部分路径使用整面墙的点集代替开口自身 `segmentInfos`。
- 后端开口契约缺少真实竖向范围，窗和门仍存在固定标高回退。
- 宿主墙、开口跨度和真实 `curve3d.z` 没有形成统一的规范化结构契约。

这些问题发生在模型调用之前，Prompt 无法可靠补救。

### 2.3 用户预览与模型输入并非同一个像素视口

当前小程序主要提交数值型 `eye/target`；预览图、后端软光栅控制图和供应商输出可能分别
使用不同的画幅、FOV 和中心裁剪。结果是相同机位参数也可能得到不同的入镜范围。

当前缩略图接近 `1.6:1`，模型默认输出仍可能为方图。若不冻结同一尺寸契约，控制图中的
窗和家具可能在供应商输入或小程序显示时被二次裁剪。

### 2.4 现有控制强度和交付策略需要如实收口

- `AiRenderControlMap.strength` 当前没有被供应商适配器实际消费，不能宣称强度控制有效。
- 主结果先展示、Q2/Q3 异步 shadow 是当前产品决定。
- 现有真实校准中，Q3 与人工判断仍有较大偏差；全局重生成没有形成稳定收益。
- 因此本任务不得启用 Q3 `enforce`，不得启用自动全局重生成，也不得以 Q3 结果替换或
  隐藏用户已看到的主结果。

### 2.5 历史问题作为真实流程回归用例

已有记录显示：

- Q3 pilot 30 个输出中，严格 JSON 成功 20/30，Q3 `PASS` 4、`FAIL` 16、`UNKNOWN` 10；
  高频问题包括线框残留、空间类型不符、门窗缺失、家具缺失和严重结构漂移。
- 阶段 C 校准 39 个样本中，系统选择与人工一致 11/39；全局重生成 0/24 可直接交付。

这些历史问题用于选择真实流程实测场景和核对项。按用户 2026-07-29 的决定，本任务不再
建设双图/三图 A/B、固定样本规模、统计置信区间或独立质量准入门槛；功能开发完成后直接
用当前目标三图配方走真实小程序、真实酷家乐、真实后端和真实供应商全链路实测。

## 3. 本次冻结的架构决策

### 3.1 结构事实只有一个真源

新增版本化 `CanonicalOpeningV2`，至少包含：

- `kind`: `door | window | opening`。
- `subtype`: 落地窗、飘窗、推拉门等规范化子类型。
- `raw_type`: 供应商原始类型，仅用于追溯，不参与大小写敏感分支。
- `host_wall_ids`: 规范化宿主墙集合。
- `segment_xy`: 开口自身在宿主墙上的真实二维跨度。
- `bottom_z_m / top_z_m`: 来自 `curve3d`、墙体或显式结构字段的真实标高。
- `source_snapshot_hash / parser_version`: 原始结构快照和解析器版本指纹。

新任务只消费规范化结果。历史 `SceneSpec v1` 继续按原版本回放，不原地升级、不破坏旧
任务证据。

### 3.2 机位和画幅使用单一 `CameraViewportContractV2`

合同至少冻结：

- `eye / target / up`。
- 水平或垂直 FOV 及其换算口径。
- `near / far`。
- 原始视口宽高、供应商输入宽高、结果展示宽高。
- 唯一允许的 resize/crop 策略及版本。
- 相机、空间、布局和预览资产 hash。

小程序预览、whitebox、semantic、instance、质量期望和供应商输出都从该合同取值。
禁止在小程序组件、后端控制图和供应商适配器中分别维护默认画幅。

### 3.3 构图优先级以家具为先，但禁止家具封满画面

系统最佳视角的评分顺序固定为：

1. 核心家具完整入镜，床、沙发、餐桌等方向和主要关系清晰。
2. 房间整体边界、连续墙地顶和空间纵深。
3. 真实窗墙、窗帘和自然采光面。

卧室目标：

- 床完整入镜，建议占画面宽度约 45%～55%。
- 衣柜退居侧面或背景，不能在前景遮挡房间。
- 家具合计不得封满画面，尽量保留不少于约三分之一的连续墙面、地面、顶面和纵深。
- 小空间无法达到优选距离时进入可解释的安全机位，不允许眼位进入家具或墙体。

### 3.4 三张主模型输入的职责不可混用

固定顺序：

1. `whitebox`：空间体积、透视、遮挡、家具占位和方向。
2. `semantic`：墙、地、顶、门、窗和家具类别。
3. `style_ref`：材质、颜色、灯光、软装和家具审美。

Prompt 必须明确：

- 图 1、图 2 是结构事实，门窗、墙体、家具位置和机位不可由图 3 覆盖。
- 图 3 不得提供门、窗、房间形状、家具数量、家具位置或相机指令。
- 当前可见门为空时，明确禁止新增门扇、门框、门洞和通往其他空间的开口。
- 当前存在窗时，明确窗的所属墙面、画面方位和规范化子类型，禁止将窗改成门。

### 3.5 风格资产使用独立、版本化的业务实体

不复用 `DesignAsset.thumbnail_url` 充当风格参考图。三维设计资产与二维风格证据的完整性、
授权、房间适配和版本语义不同。

新增 `style_reference_assets`，建议字段：

- `id / tenant_id / style_template_id / room_family`。
- `object_path / content_hash / mime_type / width / height / byte_size`。
- `revision / status / quality_status`。
- `source_name / source_url / license_status / license_name`。
- `created_at / updated_at`。

每个 StyleTemplate 可按空间类别绑定 1～3 张经审核图片，但每次任务只冻结一张明确的
`style_ref`。更新资产生成新 revision，只影响新任务。

该设计包含数据库、管理 API、OpenAPI、管理端和冻结契约变更；实施前必须再次确认变更
范围，不能只在 Prompt 中写一个图片 URL 绕过审计。

### 3.6 可用性优先交付，但不得虚假承诺结构正确

按用户已确认的产品策略：

- Q3 始终 `shadow`，不拦截、不替换、不延迟主结果展示。
- recovery 保持 `off`，不自动局部修复或全局重生成。
- 供应商成功返回并通过文件级 Q0 校验后，主结果立即成为用户可见候选。
- Q2/Q3 结果异步写入报告和运营指标。
- 供应商技术失败时，小程序展示冻结机位预览或最近一次可用结果、明确状态和重试按钮；
  不显示空白页，也不把预览图标成最终 AI 效果图。
- 确定性输入无效时在付费调用前失败，不扣渲染额度；仍保留预览和可操作错误。

该策略保证“用户始终有画面可看”，但不等于“每张 AI 结果都已通过结构质量认证”。

## 4. 分步实施计划

实施时严格按 R0→R8 顺序推进。每轮只执行一个步骤，完成验证后再更新状态。

### R0：冻结现状证据与文档真源

状态: 已完成（2026-07-29；production 当次请求证据移交 R8 新建真实任务采集）

- [x] 冻结当前 Git SHA、本地模型配置、StyleTemplate、任务配置、失败任务和典型错误结果；
  production 当次配置与 job 快照在 R8 新建真实任务中采集。
- [x] 核对本地 842 个结构快照的分类后类型分布并确认原始类型留存缺口；真实
  `tp/type/windowType/doorType` 在 R8 使用可用凭证的新建任务中采集。
- [x] 将当前未提交的 `control_maps.py`、`prompt.py` 及相关测试 diff 逐项标记为
  `保留 | 改写 | 删除`，不覆盖现有工作区改动。
- [x] 核对主计划、Q3 准入记录、项目进度和当前生产实际，修正
  `GO/EXTEND/BLOCKED`、真实 adapter 状态及 ControlBundle 角色等冲突口径。
- [x] 冻结本任务基线：Q3=`shadow`、recovery=`off`、无自动重生成。
  代码默认与本地 `system_default` 已收口；R8 真实流程开始前再次复核 production 值。

退出条件：能从单个生产 job 追溯其结构快照、布局、机位、画幅、StyleTemplate、
ControlBundle、模型配置和最终资产；文档不再对当前能力作超前声明。

### R1：规范化酷家乐门窗与开口几何

状态: 已完成（2026-07-29）

- [x] 在真实适配器入口统一标准化 `tp/type/windowType/doorType`，保存原始类型。
- [x] 建立显式类型映射和未知类型失败/告警规则，覆盖大小写、前后缀和常见供应商变体。
- [x] 开口二维跨度只使用自身 `segmentInfos/curve`；不得在存在 `wallId` 时退化为整面墙。
- [x] 从 `wallId/hostId/segmentInfos.hosts` 规范化宿主墙，并校验开口确实落在墙段上。
- [x] 从 `curve3d.z`、显式标高和墙体高度解析 `bottom_z_m/top_z_m`；仅对明确无竖向数据
  的旧 fixture 使用版本化回退，并在 provenance 标记。
- [x] 增加 `FloorWindow`、`BayWindow`、普通窗、推拉门、多开口同墙、L 形房间、
  落地窗和未知类型脱敏 golden fixtures。
- [x] 生成 whitebox/semantic 视觉回归，确认门窗位置、宽度、高度和所属墙面一致。

完成记录：

- 真实与 Mock adapter 共用唯一类型归一化入口；规范化结果保留 `raw_type`、
  `opening_subtype`、`host_ids`、`plan_span`、`sill_mm/head_mm`。
- `SpatialModel`、SceneSpec V1、whitebox、semantic、透视可见性和小程序 2D/3D 预览
  均消费同一开口自身跨度和真实竖向范围；历史缺失数据继续使用原版本默认值。
- 未知类型进入普通构件并记录 `kujiale.structure.unknown_type`；已识别开口缺少自身
  几何时记录 `kujiale.structure.opening_geometry_missing`；宿主墙不匹配记录告警。
- 验证：后端相关链路 `249 passed`，Ruff 通过；小程序 `55 passed`，typecheck、lint
  通过。本步骤未调用 AI 供应商、未生成付费图片。

退出条件：真实类型不再落入家具/普通构件；门窗在 SceneSpec、控制图和小程序结构视图中
使用同一几何。

### R2：升级 SceneSpec 与冻结回放契约

状态: 已完成（2026-07-29）

- [x] 新增版本化 `CanonicalOpeningV2` 和 `SceneSpecV2`，保持 `SceneSpecV1` 原样回放。
- [x] 将结构解析器、布局 revision、相机合同、控制图配方、Prompt 模板版本和输出尺寸
  纳入冻结 hash。
- [x] Pipeline/worker 只消费任务创建时冻结的 SceneSpec、布局、机位和 StyleTemplate
  快照，不在重试时读取可变数据库模板。
- [x] 冻结 `prompt_template_version/hash`、`control_renderer_version`、
  `semantic_palette_version`、`furniture_control_style` 和 `size_contract_version`。
- [x] 为旧任务、新任务和重试任务增加回放测试，确保历史任务不会被新解析器或新风格资产
  静默升级。

完成记录：

- 新任务使用 `SceneSpecV2`，冻结规范化开口、结构/布局版本、控制图配方、尺寸契约、
  StyleTemplate 代码与名称以及最终 Prompt；历史或直接构造任务仍按 `SceneSpecV1`
  构建和读取，不做原地升级。
- Pipeline 的结构闸、统一 preflight、控制图、Prompt、候选回放和全局重生成均优先从
  V2 重建冻结结构；任务创建后修改 StyleTemplate、原始 StructureSnapshot 解析结果
  或运行时默认值不会改变已冻结请求。
- job 配方与 SceneSpec V2 的 `input_contract` 不一致，或当前 worker 不支持冻结的控制
  渲染版本时，以 `input_snapshot_invalid` 在供应商调用前失败，不静默降级。
- 验证：SceneSpec、建单冻结、pipeline/worker、快照完整性和 scene compiler 相关回归
  `187 passed`；最终核心冻结/回放复跑 `47 passed`；Ruff 与 `git diff --check` 通过。
  本步骤未调用 AI 供应商、未生成付费图片。

退出条件：相同输入 hash 必须生成相同控制输入；修改 StyleTemplate、默认机位或算法版本
不会改变已创建任务。

### R3：统一小程序预览、控制图和输出视口

状态: 已完成（2026-07-29；真实流程实测转 R8）

任务级实施计划：[AI-RENDER-620 R3 统一相机与视口合同实施计划](2026-07-29-task-ai-render-620-r3-camera-viewport-implementation-plan.md)

- [x] 新增 `CameraViewportContractV2`，由后端在进入渲染页时下发并作为单一画幅真源。
- [x] 小程序提交 `camera_preset_id + camera_hash + viewport_contract_version`，不只提交
  松散的 `eye/target`。
- [x] 冻结用户实际看到的预览资产 ID/hash，任务详情可对比预览、whitebox、semantic
  和最终结果。
- [x] 删除缩略图、控制图和结果图之间未经合同声明的中心裁剪。
- [x] 供应商请求必须显式使用与控制图相同宽高比；不允许由默认方图覆盖。
- [x] 使用同一 FOV、近远裁剪面、eye/target/up 和像素尺寸生成 whitebox、semantic、
  instance 和可见门窗集合。
- [x] 为卧室、客餐厅、卫生间和窄长空间建立跨端合同、投影和画幅回归；真实截图视觉
  核对归入 R8。

退出条件：同一任务的预览与控制图在墙角、门窗、核心家具和画幅边界上可像素级对账；
最终图的宽高比不再由供应商默认值决定。

### R4：调整最佳视角与家具体量构图

状态: 已完成（2026-07-29；真实流程实测转 R8）

任务级实施计划：[AI-RENDER-620 R4 家具优先且兼顾整体空间的最佳视角实施计划](2026-07-29-task-ai-render-620-r4-furniture-first-composition-implementation-plan.md)

- [x] 将机位评分改为“核心家具完整度 → 空间边界/纵深 → 真实窗墙”的明确权重顺序。
- [x] 为核心家具建立屏幕占比、完整入镜、遮挡和方向性评分。
- [x] 增加连续墙、地、顶的可见比例和相机到家具/墙体安全距离硬约束。
- [x] 对床、衣柜、沙发、餐桌、洗手台、马桶和淋浴分别设置可解释的构图代理。
- [x] 小房间无法满足优选阈值时生成带原因码的安全降级机位。
- [x] 用固定酷家乐结构 fixture 验证新机位不修改家具尺寸/布局、核心家具完整入镜且
  跨端 `camera_hash` 一致；真实小程序与供应商视觉核对归入 R8。

退出条件：核心家具仍是画面主体，但不再占满整个空间；系统最佳视角能同时表现家具关系
和房间整体感。

### R5：接入真实 `style_ref` 三图控制

状态: 已完成（2026-07-30；真实流程实测转 R8）

任务级实施计划：[AI-RENDER-620 R5 真实 style_ref 三图控制实施计划](2026-07-30-task-ai-render-620-r5-style-reference-control-implementation-plan.md)

- [x] 新增 `style_reference_assets` model、Alembic migration、repository、service 和测试。
- [x] 增加按 StyleTemplate/room family 管理、审核和停用风格图的管理 API 与管理端入口。
- [x] 冻结 `StyleReferenceSnapshotV1`，包含资产 ID、revision、hash、尺寸、授权状态和房间
  适配。
- [x] 升级 `ControlBundleV2`，纳入 `style_ref:model_input` 和
  `instance:quality_only`，并将 delivery、hash、顺序和实际有效参数纳入 bundle hash。
- [x] 按供应商既有多图协议完成三图顺序、图片上限、尺寸和编辑模式适配，并用 request
  fixture、mock 响应和单元测试验证实际发包内容。
- [x] 将 `style_ref` 能力绑定到新的三图配方和配置开关；真实供应商消费情况统一在 R8
  全链路实测中验证，不额外运行独立 A/B 或付费 Spike。
- [x] Prompt 固定三图职责，并增加“图 3 不得改变图 1/图 2 结构事实”的约束。
- [x] 风格资产缺失时按冻结配方显式选择 `dual_fallback` 或在付费前失败；不得在 worker
  中静默换图。

退出条件：任务详情能核对实际发送的三张图及顺序；更换风格只改变材料、配色、灯光和
软装倾向，不改变门窗、墙体、家具布局和相机。

### R6：收口供应商能力、强度和失败语义

状态: 已完成（2026-07-30）

任务级实施计划：[AI-RENDER-620 R6 供应商能力、强度和失败语义收口实施计划](2026-07-30-task-ai-render-620-r6-provider-capability-failure-semantics-implementation-plan.md)

- [x] 实测 `strength` 是否有供应商级参数映射；若没有，删除“强度已生效”的能力声明和
  运行时无效字段，若有则加入 request fixture 与响应证据。
- [x] 三图配方只允许经过实测的编辑模式；配置为参考/生成模式时 preflight 失败。
- [x] 在发起付费调用前校验角色、图片数、顺序、尺寸、hash、签名 URL 和对象可读性。
- [x] 对控制图签名失败、风格图缺失、结构未知类型、视口不一致分别使用稳定错误码。
- [x] 日志只记录资产 ID/hash 和错误码，不记录签名 URL、密钥或用户隐私。
- [x] 确认输入失败不扣额度，供应商已受理后的计费与补偿规则保持现有幂等语义。

退出条件：能力矩阵只声明真实验证过的功能；不存在“字段已传入但供应商适配器忽略”的
假控制。

### R7：可见结果、shadow 质检和运营可观测性

状态: 已完成（2026-07-30）

任务级实施计划：[AI-RENDER-620 R7 结果可见性、shadow 质检和运营可观测性实施计划](2026-07-30-task-ai-render-620-r7-result-visibility-observability-implementation-plan.md)

- [x] 保持 primary 成功后立即 selected，并向小程序返回；Q2/Q3 后完成不改变 selected。
- [x] 小程序区分 `AI 效果图`、`机位预览`、`最近一次结果` 和 `渲染失败`，均提供明确
  状态和可操作入口。
- [x] 暴露结构质量报告是否完成、主要 issue code 和人工复核状态，但不以 shadow 结果
  阻断用户查看。
- [x] 以现有 Q2/Q3 稳定 issue code 聚合窗变门、意外开口、视角漂移等已检测问题；
  未被当前规则识别的家具占满、空间类型错误和风格不符不伪造结论，留待 R8 真实结果
  人工核对。
- [x] 管理端支持按模型版本、输入配方、房间类型、酷家乐类型和 StyleTemplate 分层查看。
- [x] recovery 继续 `off`；本任务不启用局部修复、全局重生成或自动候选替换。

退出条件：用户不再遇到空白结果页；运营能回答“哪类户型、哪种模型、哪套三图配方最容易
出错”，且 shadow 报告不会改变用户已看到的结果。

### R8：真实流程端到端实测

状态: 进行中（本地真实流程缺陷修复，待新任务复测）

任务级实施计划：[AI-RENDER-620 R8 真实流程端到端实测实施计划](2026-07-30-task-ai-render-620-r8-real-e2e-validation-implementation-plan.md)

- [ ] R0-R7 的代码、迁移、契约和自动化验证全部完成后，部署同一候选 SHA 到体验版连接
  的真实后端环境。
- [ ] 从小程序选择真实酷家乐户型，完整执行“搜索户型 → 获取结构 → 确认空间/布局 →
  选择系统视角 → 选择风格 → 创建任务 → Worker 三图发包 → 对象存储 → 结果页展示”。
- [ ] 优先选取历史问题中有代表性的真实空间，覆盖普通窗或落地窗、门窗同墙、家具较多、
  小卧室、客餐厅和卫生间；不设置固定样本量和统计门槛。
- [ ] 对每次实测记录 job/scene/attempt ID、SceneSpec/CameraViewport/ControlBundle hash、
  三张实际输入图、供应商请求摘要、最终结果和 Q2/Q3 shadow 报告。
- [ ] 人工逐项核对视角、门窗类型和位置、核心家具、整体空间比例、风格一致性及小程序
  可见结果；不生成双图对照组，不计算 A/B 指标或置信区间。
- [ ] 发现问题后直接定位确定性输入、三图发包、供应商生成或前端展示环节，修复后用同一
  真实流程复测，直到本轮发现的问题关闭。
- [ ] 实测期间 Q3 仍为 `shadow`，recovery 仍为 `off`；任何改为 `enforce` 或
  recovery=`execute` 的决定必须另行设计并取得用户确认。

退出条件：目标三图功能在真实小程序、真实酷家乐、真实后端、真实对象存储和真实供应商
链路中完成至少一轮可追溯实测；本轮发现的问题已修复并复测。该结论是功能实测结论，
不是 A/B 或统计质量准入结论。

## 5. 主要影响文件

### 后端

- `apps/api/app/integrations/kujiale/real.py`
- `apps/api/app/domains/scenes/schemas.py`
- `apps/api/app/domains/scenes/freezing.py`
- `apps/api/app/domains/scenes/validation.py`
- `apps/api/app/domains/rendering/control_maps.py`
- `apps/api/app/domains/rendering/control_bundle.py`
- `apps/api/app/domains/rendering/perspective.py`
- `apps/api/app/domains/rendering/semantic_map.py`
- `apps/api/app/domains/rendering/size_contract.py`
- `apps/api/app/domains/rendering/prompt.py`
- `apps/api/app/domains/rendering/preflight.py`
- `apps/api/app/domains/rendering/pipeline.py`
- `apps/api/app/integrations/ai_render/base.py`
- `apps/api/app/integrations/ai_render/capabilities.py`
- `apps/api/app/integrations/ai_render/ali_multimodal.py`
- `apps/api/app/domains/styles/`
- `apps/api/app/db/models.py`
- `apps/api/app/db/migrations/versions/`

### 小程序与管理端

- `apps/wechat-miniapp/miniprogram/pages/render-space/`
- `apps/wechat-miniapp/miniprogram/components/structure-viewer-3d/`
- `apps/wechat-miniapp/miniprogram/services/api.ts`
- `apps/admin-web/src/views/`
- `apps/admin-web/src/api/client.ts`

### 契约、测试与文档

- `packages/api-client/openapi.json`
- `packages/api-client/src/generated/`
- `apps/api/tests/integrations/`
- `apps/api/tests/domains/`
- `apps/api/tests/workers/`
- `apps/wechat-miniapp/` 下受影响的 typecheck/UI contract 测试
- `docs/superpowers/specs/2026-07-24-ai-only-production-rendering-design.md`
- `docs/superpowers/specs/README.md`
- `docs/project-progress.md`（若当前实际文件存在）

实际实施前用 `rg --files` 重新核对精确文件，不假定上述路径均保持不变。

## 6. 数据、API 与兼容性影响

### 数据库

- 新增 `style_reference_assets`，必须同时提交 SQLAlchemy model、Alembic migration 和
  数据库测试。
- 不修改历史 `render_assets` 内容；新任务通过冻结快照引用风格资产版本。
- 风格资产只允许停用，不允许在已被任务引用后原地替换内容。

### API / OpenAPI

预计新增或变更：

- StyleTemplate 风格参考资产管理接口。
- 相机视口合同与冻结预览资产字段。
- Render job 输入 provenance/quality summary 的只读字段。

如发生契约变更，必须从 Pydantic schema 和 FastAPI 路由开始，导出 OpenAPI 后重新生成
API client；不得手工修改 `packages/api-client/src/generated/*`。

### 历史任务

- `SceneSpecV1`、`ControlBundleV1` 和既有双图任务按原快照回放。
- 新三图配方使用新 schema/version/hash，不对历史任务回填 style_ref。
- 配方回退通过新任务的 feature/config version 完成，不通过删除历史资产或修改旧记录完成。

## 7. 验证矩阵

### 后端与数据库

```sh
cd apps/api && uv run pytest tests/integrations tests/domains tests/workers
cd apps/api && uv run pytest
cd apps/api && uv run ruff check .
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run python scripts/export_openapi.py
```

### 契约与前端

```sh
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm run check:openapi-drift
npm run typecheck:wechat
npm run lint:wechat
npm run typecheck:admin
npm run lint:admin
```

涉及页面外观时追加：

```sh
npm --workspace apps/wechat-miniapp run validate:project
npm --workspace apps/wechat-miniapp run validate:ui
npm --workspace apps/admin-web run validate:ui
```

### 图像与真实链

- 对门窗几何、画幅和控制图执行视觉 golden 回归。
- 对同一任务核对 preview、whitebox、semantic、instance 和最终结果的像素边界。
- R8 真实流程实测会产生供应商费用与数据外发，执行前必须单独展示脱敏范围、预计调用数
  和成本上限，并取得明确授权。
- 本计划编写阶段不得调用生产供应商、不得部署、不得产生费用。

## 8. 停止线与回滚

出现以下任一情况立即停止本轮真实流程实测：

- 连续复现新增门窗、窗变门或严重结构漂移，且无法从冻结输入定位原因。
- style_ref 授权、hash 或对象存储可读性无法验证。
- 小程序预览与模型输入画幅仍不能对账。
- 额度、幂等、selected 或历史回放语义发生漂移。

回滚方式：

- 停止创建新的三图任务，关闭新配方开关或回退到上一稳定发布版本。
- 保留已生成任务、质量报告、attempt 和风格资产审计记录。
- Q3 始终保持 `shadow`，recovery 始终保持 `off`。
- 不恢复已退出的 PBR/Blender/旧 Refiner 链路。

## 9. 非本任务范围

- 不启用 Q3 `enforce`。
- 不启用 recovery `execute`、局部自动修复或全局自动重生成。
- 不承诺 AI 生成结果达到施工图级几何精度。
- 不切换新的主渲染供应商，除非 R8 真实流程证明当前供应商无法满足合同并另行确认。
- 不重构供应链、线索、报价、算量等无关业务域。
- 不把未经授权的网络图片作为生产风格参考资产。

## 10. 完成定义

只有 R0-R8 全部完成并通过验证后，本任务才可标记为“已完成”。代码完成但尚未走通真实
小程序、酷家乐、后端和供应商链路时，只能标记为“工程完成、真实流程未验证”。

最终交付必须包含：

- 规范化门窗和 SceneSpec/Viewport/ControlBundle 契约版本。
- 小程序预览与控制图同源证据。
- 三图供应商请求及 style_ref 资产 provenance。
- 后端、迁移、契约、小程序和管理端验证记录。
- 真实流程 job/scene/attempt、三张输入图、最终结果和问题复测记录。
- 实测停止线和发布版本回滚记录。
