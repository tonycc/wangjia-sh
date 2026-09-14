# 渲染效果真实感与构图优化实施计划

- 日期：2026-09-14
- 版本：v1
- 状态：实施中；RENDER-VIS-000–003 已完成代码与本地验证，004 已完成第一版，005 已完成离线契约与校准工具并待扩充真实样例，006 已完成代码实现，007 未开始。

配套方案：[渲染效果真实感与构图优化方案](../specs/2026-09-14-render-visual-quality-optimization-design.md)。

平台入口：[MVP 总计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)。

## 1. 执行方式与完成口径

本文是后续逐项实施的唯一进度入口，不再为每个小任务新建计划。用户后续指定任务编号或授权连续实施时，按依赖执行实现、相关验证和本次引起的失败修复；初次编制仅完成文档，后续实施进度以 §2、§3 和 §7 的勾选及记录为准。

实施前检查两仓 HEAD、AGENTS.md 与已有改动，保留无关工作。每个任务完成后更新本表、任务检查项与 §7 记录，不将代码完成写成线上验收通过，不重复运行无变化且已通过的检查。

本计划保持布局、家具尺寸、用户相机、3:4 画幅合同和现有计费语义；新增质量项先离线/不阻断记录，Q2/Q3 默认 shadow、recovery 默认 off。生产硬闸、自动修复与额外付费调用不因本计划存在而自动开启。

## 2. 任务顺序与依赖

| 任务 | 对应问题 | 交付 | 依赖 | 实施状态 | 验收状态 |
| --- | --- | --- | --- | --- | --- |
| RENDER-VIS-000 | 全部 | 场景与配置基线、复现资料、验证矩阵 | 无 | 已完成 | 本地基线已记录；原图因果回放待补证 |
| RENDER-VIS-001 | V1 | 窗外/玻璃专项提示词与反例回归 | 000 的代码和规则基线 | 已完成 | 自动回归通过；真实效果待 007 |
| RENDER-VIS-002 | V2 | 分表面材质意图编译、优先级与冻结 | 000 的配置基线 | 已完成 | 自动回归通过；真实效果待 007 |
| RENDER-VIS-003 | V3 | 结构化灯光与开口上下文编译 | 002 的共用编译/冻结口径 | 已完成 | 自动回归通过；真实效果待 007 |
| RENDER-VIS-004 | V4 | 构图软评价、可选相机建议与交互回归 | 000；可与 001–003 并行 | 第一版已完成 | 自动回归通过；开发者工具/真机待 007 |
| RENDER-VIS-005 | V5 | 分项视觉评价、离线校准和报告契约 | 000；评价口径与 001–004 一致 | 进行中 | 契约、首张人工标注、校准清单和汇总工具通过；4 类保护样例待补 |
| RENDER-VIS-006 | V6 | 运营表单、校验、提示词预览和差异 | 002、003 的字段与编译契约 | 已完成 | 自动检查通过；浏览器人工验收待 007 |
| RENDER-VIS-007 | 全部 | 跨仓对照、真实链路验收、发布交接 | 001–006 | 未开始 | 未验证 |

推荐先完成 001–003，再完成 004；005 的样例整理可提前并行，006 在字段口径稳定后实施。000 若无法关联原图任务，只将“原图因果回放”标为待补证，不阻塞基于脱敏样例的实现和测试。

## 3. 逐项实施清单

### 3.1 RENDER-VIS-000：建立基线与验收资料

输入：方案 §2 的 `VIS-SAMPLE-001`、两仓当前代码、可访问的任务详情。

- [x] 记录后端/小程序 SHA、实际环境、模板和模型配置身份；默认配置与任务实际配置分开记录。
- [x] 尝试关联样例的 job/scene/attempt，收集冻结 SceneSpec、相机、布局 hash、风格与参考图 revision、实发 prompt/parameters/image roles、原始效果图和质量报告。
- [x] 复用已有调用留痕和受控对象存储；脱敏记录不包含密钥、私人 URL 签名或用户身份信息。
- [x] 无法取得原始任务时如实留空，选取可复现的狭长开放客餐厅作为新基线，不声称重现了本图全部成因。
- [x] 按 §5 建立正反例矩阵；确定本轮比较的变量、观察维度与证据存放位置。
- [x] 盘点新契约需求与存量模板未知字段；无必要不新增 API、表或依赖。

本轮基线：后端实施前 HEAD 为 `fd49d85`，小程序实施前 HEAD 为 `28f73f0`；验证环境为本地自动化。用户附件仅含效果图，没有 job/scene/attempt 或环境标识，因此任务实际模型、参数、冻结 SceneSpec、参考图 revision 与实发调用均记为未知，不能据截图反推。原图保存在 `docs/design/specs/assets/2026-09-14-render-visual-quality/living-dining-current.png`；代码回归使用后端门窗/StyleKit 固定输入与小程序 `realCameraRooms` 场景夹具。实施前默认 Prompt 为 v13，当前新任务规则为 v14；没有修改数据库结构、供应商参数或生产质量模式。

退出条件：每个后续任务有可执行样例、代码入口和验收口径；原图缺失资料有明确记录，不以截图推定真实模型参数。

### 3.2 RENDER-VIS-001：窗外与玻璃约束

关键文件：`rendering/prompt.py`、`rendering/semantic_map.py`；若需要新增投影数据，检查 `control_bundle.py` 与相应 hash 契约。

- [x] 在现有窗锚定后补充占位色隔离、玻璃透射/反射和低细节外景规则，保持现有窗位置、墙面和框架保护。
- [x] 区分可见窗、画外窗、无窗；保留不同风格、磨砂玻璃和夜景的合法表现，不全局强制蓝天或新增开口。
- [x] 首版保持 semantic 色板不变；未修改图例、语义版本或控制包 hash。
- [x] 升级提示词规则版本并验证冻结/实发留痕；多个任务同批修改模板时在集成阶段统一确定版本，避免各自覆盖。
- [x] 添加有窗/无窗/侧墙窗的语义回归，验证颜色隔离与窗身份保护同时存在，且适配器处理后约束仍被发送。

退出条件：新任务生成正确规则，旧冻结任务输入不变；真实对照中窗自然度与结构保持情况留到 007 验证，不以提示词字符串测试代替画面验收。

### 3.3 RENDER-VIS-002：分表面材质意图

关键文件：`styles/style_kit.py`、`styles/schemas.py`、`scenes/builder_v2.py`、`scenes/freezing.py`、`rendering/prompt.py`。

- [x] 建立单点材质意图编译逻辑，将冻结的 floor/wall/ceiling 标签分配到相应表面；区分标签偏好与真实材质绑定。
- [x] 定义优先级：结构和家具保护不变；表面明确配置优先于全局材质词与风格图；家具参考仅影响对应家具。
- [x] 实现缺失、部分配置、冲突和无 StyleKit 模板的行为：Prompt 字段可部分缺失，StyleKit 有值时按既有严格契约校验，无值时沿用旧 Prompt，冲突由接口和管理端提示。
- [x] 复用现有字段；本轮未增加纹理尺度或对比度字段。
- [x] 将有效规则的身份纳入新任务冻结与 hash；不在 worker 重试时读取运营最新配置重新拼接。
- [x] 覆盖“地面微水泥、天花白色简洁”、明确指定特殊顶面、木地板与石材等样例，验证表面约束不串用、家具外观不被覆盖。
- [x] 评估公开 API、OpenAPI、client 和管理端的实际影响；按 §4 更新必要契约。

退出条件：配置到提示词的表面对应关系可追溯；更新运营配置不会改变排队或重试中的冻结任务；未绑定资产不被描述为已选实物材质。

### 3.4 RENDER-VIS-003：灯光与开口上下文

关键文件：复用 002 的编译入口、`rendering/prompt.py`、场景开口和可见性计算入口。

- [x] 将 `lighting_rig` 的色温、强度和布光意图编译为自然语言约束；与 `lighting` 风格文案的冲突处理明确。
- [x] 结合完整房间开口和当前可见性，区分画外采光与无窗场景。
- [x] 增加柔和接触阴影、暗部细节、亮部层次要求；无太阳数据时不伪造精确光照角度。
- [x] 灯光意图明确不新增可见灯具、不改变几何；强度只编译为视觉描述，未写入供应商 CFG、denoise 或其他参数。
- [x] 覆盖自然光、暖光、画外窗、无窗、深色材质和未配置 lighting_rig 的样例。
- [x] 同步冻结、提示词版本、实际参数核对和对应回归。

退出条件：光照描述可由冻结配置和场景解释，缺少配置仍有明确兼容行为；自然度改善待 007 的真实图像对照确认。

### 3.5 RENDER-VIS-004：构图软评价与可选建议

仓库：`wangjia-sh-app`。关键入口为 `camera-navigation.ts`、`lib/render-space/index.ts`、`render-space/index.ts` 和 3D 组件。先读独立仓库 AGENTS.md 与受影响页面设计基线。

- [x] 保留现有主体分组、可见性、边距、遮挡评分；扩展顶地面投影面积、次要家具裁切和前景干扰指标。
- [ ] 有可靠客餐功能区时评估“客厅主体/客餐整体”；否则沿用当前主体策略，避免名称猜测导致错误分组。
- [x] 将“安全可用”与“构图达标”分开；所有候选不达标时返回明确诊断，不静默标为优质。
- [x] 用户停下摇杆/旋转后节流计算建议；展示一条相关提示，允许忽略，主动应用后只更新预览，不自动渲染。
- [x] 防止旧建议在用户再次移动、换房、页面卸载后覆盖新相机；相机缓存键和冻结输入保持一致。
- [x] 保留摇杆、人像视角调整、360° 预览和现有结果切换；不恢复独立机位页、缩略图任务入口或后端自动选机位。
- [x] 验证预览、提交、冻结和控制图使用同一相机与 3:4 合同，不靠改家具尺寸或 AI 补画解决裁切。
- [x] 更新现有用户相机规格中的过时路径和初始评分描述，并明确新增建议的作用域。

第一版继续使用现有可靠主家具分组，并把画面内的重要次要家具裁切作为独立诊断；当前小程序数据没有稳定的客餐功能区标识，因此未用房间名称猜测双区分组，上述客餐整体增强保留为后续项。

退出条件：安全规则不放宽，用户能拒绝建议；无有效建议也可继续合法操作；自动回归通过，开发者工具和真机交互及耗时记录留到 007。

### 3.6 RENDER-VIS-005：分项视觉评价

关键文件：`rendering/visual_quality.py`、`rendering/visual_quality_calibration.py`、`eval/manifests/render-visual-quality-calibration-v1.json`、对应 JSON Schema 与汇总脚本；当前保持离线，不修改在线质量状态机。

- [x] 建立窗区自然度、分表面一致性、构图、光照的离线评价记录，记录图像 hash、规则/模型版本、区域、置信度和人工复核。
- [x] 区分“输入构图不好”与“模型偏离输入”，不把遵守用户相机的成图误判为结构漂移。
- [x] 保留已有 Q3 `aesthetic_score`；新增细项采用独立版本化评价契约，不向严格 v1 报告原地加字段或改旧 hash。
- [x] 确定性指标验证同输入同结果；模型观察保存原始响应并可重解析，不承诺再次调用得到相同评分。
- [x] 建立 `visual-quality-calibration-manifest-v1` 清单和 `visual-quality-calibration-summary-v1` 汇总，逐项输出场景覆盖、误报、漏检、UNKNOWN 和是否具备阈值校准条件。
- [ ] 覆盖真实蓝天、磨砂窗、微水泥特写、深色风格、用户故意裁切和低置信度等反例，记录漏检与误报。
- [ ] 首版结果用于离线比较；如本任务接入在线记录，只采用 shadow，不改变 selected、状态、配额、通知或 recovery。
- [ ] 在线持久化若涉及新 schema/存储字段，先补设计、版本读取与 migration；新增付费调用必须纳入既有预算、deadline、能力声明和调用留痕。

退出条件：问题有分项证据，原报告仍能读取和回放，评价失败不影响主结果交付；不将经验阈值或少量样例包装为生产硬闸准入。

### 3.7 RENDER-VIS-006：运营配置、预览与核对

关键文件：`apps/admin-web/src/views/platform/StyleTemplates.vue`、后端 `styles/schemas.py` 与 service、生产提示词编译入口；复用现有任务详情调用数据展示。

- [x] 在现有风格编辑页表单化实际消费的字段，材质按地/墙/顶配置，光照按结构化字段编辑；不新增独立配置中心。
- [x] 对未知键和冲突配置给出明确反馈；存量读取保留原字段，新写入经过类型和消费校验，不静默保存无效字段。
- [x] 配置保存回读能显示 revision/hash 或可核对的变更身份，并提示仅对新任务生效。
- [x] 支持无上下文风格片段预览和指定冻结 SceneSpec 的完整候选提示词预览；保存前后使用同一场景比较，并返回 scene/camera hash 供核对。
- [x] 预览不扣额度、不调用供应商、不创建任务或业务快照；最终实际效果仍由任务实发记录核对。
- [x] 保持平台/租户权限和参考资产管理能力；按管理端规范检查表单状态、错误提示和可访问性。
- [x] 如需新预览 API，明确输入上下文、权限、只读副作用边界，再生成契约；不得在前端复制生产拼词逻辑。

退出条件：运营能知道每个字段如何生效、何时生效；未知键不再无声失效；旧配置仍可查看，修改不会影响已冻结任务。

### 3.8 RENDER-VIS-007：联合验收与发布交接

- [ ] 完成 §5 场景矩阵；逐项记录改善、不变或退化，附输入和输出引用，不只选择最好看的结果。
- [ ] 材质/光照/窗规则比较固定布局、相机、风格参考与模型；构图比较只改变相机及由它派生的控制图。
- [ ] 真实模型的随机性如实记录；模型支持且已验证时才使用 seed，不把未知参数当复现保证。
- [ ] 验证门窗、家具数量/尺寸/位置、布局 hash 与用户机位保持，未因美观优化产生新增壁炉、灯具或家具。
- [ ] 在开发者工具和真机检查摇杆、人像调整、建议可拒绝、连续操作、换房和预览/结果切换；记录建议计算的实际耗时，不写未经测量的性能结论。
- [ ] 按实际改动验证契约、历史冻结任务、配置保存后新任务生效、质量 shadow 失败隔离与回退。
- [ ] 先部署能读取新旧快照的执行端，再启用新任务规则；回退版本必须仍能处理在途快照，否则先停止启用新规则并等待在途任务收敛，不直接用旧 worker 消费不支持的新快照。
- [ ] 汇总代码、配置/规则版本、验证结果、真实生成成本与耗时、遗留项及回退方案。
- [ ] 按届时用户授权分别执行提交、推送、CI 和部署，并逐项记录证据；上传体验版不等于真机验收或正式发布。

退出条件：001–006 的实现状态与实际验证一致，退化和未知项可追踪；没有真实供应商或真机证据时保留“待验收”，不能把本地测试通过作为全部完成。

## 4. 跨仓、版本与兼容清单

| 变化 | 必须同步的影响面 |
| --- | --- |
| 提示词或表现规则 | 模板/规则版本与 hash、新任务冻结、旧任务回放、实发请求留痕；不按最新配置重组旧任务 |
| StyleKit / SceneSpec 字段 | Pydantic、schema 版本、canonical/hash、缺失策略、旧版本读取、冻结/回放测试 |
| 管理端或公开 API | schema、response model、OpenAPI 导出、api-client 生成、漂移检查、管理端类型检查；检查小程序是否消费 |
| 小程序消费契约 | 精确版本包；核对现有版本差异，不直接判为破坏性漂移，不复制平台源码或手改生成类型 |
| 质量报告 | 新版本或独立补充契约、解析器、golden/hash、存储身份、旧报告读取；不将美观分抵消结构失败 |
| 数据库结构 | model、migration、已有数据处理、升级测试和回滚风险；无结构变化不新增迁移 |
| 新依赖或模型调用 | 明确必要性；写入包管理；真实能力、成本、deadline 和 usage 纳入冻结与验证 |

代码基线记录：当前 SceneSpec schema 为 4，提示词模板已由 v13 升至 v14；后端 api-client 为 0.18.0，小程序使用精确本地包 0.17.0。本轮新增平台端预览契约未被小程序消费，因此不升级小程序契约包。

## 5. 场景矩阵与验收记录

| 场景 | 验证重点 | 应保留的反例或保护项 |
| --- | --- | --- |
| 狭长开放客餐厅 | 窗外、顶面、餐区裁切与主体关系 | 不移桌椅、不扩大房间，不将所有边缘裁切判为错误 |
| 普通客厅与卧室 | 材质分面、家具外观保持 | 地面微水泥不泛化至天花；特殊顶面配置仍有效 |
| 侧窗、画外窗、无窗房间 | 开口身份、采光描述 | 不新增窗、不将侧窗摊到正面、不误删真实窗 |
| 磨砂窗、蓝天或夜景 | 占位色检测误报 | 自然青蓝、低细节玻璃不自动等同占位色 |
| 暖光和深色风格 | 暗部层次、风格一致 | 不强制提亮为白色空间，不将黑色材质认定损坏 |
| 手动俯视、主动近景裁切 | 建议可忽略、相机保真 | 不强制重构图，预览和冻结相机一致 |
| 无/部分 StyleKit、未知运营键 | 缺失策略、保存提示 | 存量配置可读，不静默删除字段或失效 |
| 配置修改、排队、重试 | 冻结与版本隔离 | 旧任务输入不变，新任务才使用新配置 |
| 连续摇杆、人像调整、换房 | 建议过期处理、性能 | 不覆盖新操作、不丢控件、不增加自动付费调用 |

每次真实比较记录：样例/任务 ID、环境和 SHA、配置/参考资产身份、布局与相机 hash、输入/输出图 hash、唯一改变量、各项观察、结构保护结果、成本/耗时和结论。定向验收不强制扩大付费样本量；申请硬闸准入时另按现有阶段 B/C 标准执行。

## 6. 按影响范围选择验证命令

以下是后续实施命令，不表示本次已经执行。新增测试加入对应分组；首次执行前确认文件仍存在。纯文档修改只检查结构、链接、任务编号和 diff，不跑业务全量测试。

### 6.1 后端

工作目录：`wangjia-sh/apps/api`。

```sh
# 001–003：输入、风格与冻结
uv run pytest tests/domains/test_render_prompt.py tests/domains/styles/test_style_kit.py tests/domains/scenes/test_scene_spec_v2.py tests/domains/scenes/test_scene_spec_freezing.py tests/domains/rendering/test_pipeline_frozen_input.py
# 001：语义窗与实际投递
uv run pytest tests/domains/test_semantic_map_window_palette.py tests/domains/rendering/test_control_bundle.py tests/integrations/test_ali_multimodal_render.py
# 005：报告、模式与质量失败隔离
uv run pytest tests/domains/rendering/test_quality_q2.py tests/domains/rendering/test_quality_report.py tests/domains/rendering/test_quality_hash.py tests/domains/rendering/test_semantic_quality.py tests/domains/rendering/test_quality_gate.py tests/domains/rendering/test_pipeline_quality_gate.py tests/workers/test_quality_tasks.py
# 005：新增离线视觉质量校准矩阵
uv run pytest tests/domains/rendering/test_visual_quality.py tests/domains/rendering/test_visual_quality_calibration.py
uv run python scripts/score_visual_quality_calibration.py
# 006：配置读写与权限
uv run pytest tests/api/test_style_template_routes.py tests/domains/test_style_templates.py
uv run ruff check .
```

若修改质量模型调用、持久化或恢复预算，追加 `tests/integrations/quality_vlm`、`tests/domains/rendering/test_quality_persistence.py`、`tests/domains/rendering/test_pipeline_recovery_budget.py` 的受影响测试。

### 6.2 管理端

工作目录：`wangjia-sh`。对 006 运行下列检查，并补充实际修改的表单/预览行为测试。

```sh
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
```

### 6.3 小程序

工作目录：独立仓库 `wangjia-sh-app`。

```sh
npm test -- tests/camera-composition-regression.test.ts tests/camera-controls.test.ts tests/camera-control-surface.test.ts tests/render-space-camera-obstacles.test.ts tests/render-flow-concurrency.test.ts
npm run typecheck
npm run lint
npm run validate:project
npm run validate:ui
```

受影响定向回归用于开发迭代，任务交付按小程序 AGENTS.md 执行 `npm test`。若新增交互，自动测试不替代开发者工具与真机验收。

### 6.4 有契约或数据库变化时

```sh
# 工作目录：wangjia-sh/apps/api
uv run python scripts/export_openapi.py
# 仅数据库结构变化时执行
uv run alembic upgrade head
```

```sh
# 工作目录：wangjia-sh
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
npm run check:openapi-drift
```

再检查管理端和小程序的实际消费；需要新契约包时按既有发布/精确包更新流程处理，不手改 `packages/api-client/src/generated/*`。

## 7. 进度与交付记录

| 日期 | 项目 | 实际完成 | 验证与限制 |
| --- | --- | --- | --- |
| 2026-09-14 | 文档基线 | 整理优化方案、任务依赖和验收清单；保存用户评审附件；接入规格索引、MVP 总计划和相机规格补充说明 | 代码缺口和附图 Q2 检查来自本次会话核查；原图任务未关联；功能实施、真实对照、提交、推送和部署均未由本文完成 |
| 2026-09-14 | RENDER-VIS-000–003 | 记录两仓基线；Prompt 升至 v14；新增窗占位色隔离、玻璃/外景规则、画外窗语义、StyleKit 分表面材质与结构化灯光同源编译；SceneSpec 使用冻结 StyleKit | 本轮后端定向回归合计 267 项通过，Ruff 全量通过；原图无任务标识，未执行真实供应商对照 |
| 2026-09-14 | RENDER-VIS-004 | 小程序新增构图软评价与 500ms 节流建议；区分安全和构图，支持忽略/主动应用；旧建议按相机、房间、家具轮次失效；保留摇杆、人像视角和唯一相机提交 | 小程序 49 个测试文件通过、1 个跳过，共 538 项通过、1 项跳过；typecheck、lint、project/UI 校验通过；开发者工具和真机待 007 |
| 2026-09-14 | RENDER-VIS-005 | 新增 `visual-quality-observation-v1` 独立离线契约及 JSON Schema，分离输入构图与相机遵从，模型观察强制记录 attempt/raw response hash；用户附图建立首张脱敏人工标注，无相机证据时明确记 UNKNOWN | 契约 6 项测试通过并包含在后端定向验证；蓝天/磨砂窗/深色等样例矩阵、阈值校准和在线持久化尚未完成 |
| 2026-09-14 | RENDER-VIS-006 | 平台风格页改为实际字段表单，展示 revision/hash、未知字段和冲突；新增同源只读风格片段预览与保存前后比较；实际完整提示词继续在任务详情实发记录核对 | 平台 API 测试、OpenAPI 导出/生成/漂移、api-client typecheck、管理端 37 个测试文件 161 项、typecheck/lint/UI 契约通过；指定冻结场景的完整候选预览和浏览器人工验收未完成 |
| 2026-09-14 | RENDER-VIS-005 续 | 新增版本化校准清单与汇总契约、可重复解析器和离线评分脚本；当前真实附图覆盖青色窗缺陷、微水泥表面、次要区域裁切和低置信度证据 | 汇总明确 `threshold_calibration_ready=false`；自然蓝天、磨砂窗、深色风格和用户主动裁切保护样例仍缺失，不启用阈值或在线闸 |
| 2026-09-14 | RENDER-VIS-006 续 | 新增指定 SceneSpec 快照的完整候选提示词预览；结构、家具、开口、用户相机和控制图配方取冻结快照，仅替换候选风格；返回 scene/camera hash，任务详情可复制 SceneSpec JSON。平台预览只消费操作员主动提供的快照内容，不凭 `platform:style:manage` 跨租户读取快照 | 后端受影响链路 274 项通过，Ruff 全量通过；OpenAPI 导出/生成/漂移、api-client typecheck、管理端 37 个测试文件 161 项、typecheck/lint/UI 校验和生产构建通过；本地 8001/5173 服务未运行，浏览器人工验收留到 007 |

后续任务使用以下格式追加记录，并同步 §2 的状态：

```text
任务编号：
日期 / 仓库 / 分支与 SHA：
实际修改与关键文件：
配置 / 规则 / 契约版本：
已执行验证与结果：
未执行验证及原因：
真实任务 / 输入输出证据：
提交 / 推送 / CI / 部署 / 真机状态：
遗留问题与下一步：
```

发布前分别记录后端规则回退、运营模板回退和小程序建议入口回退方式。任何回退不得改写已有任务快照、历史报告或用户已保存的布局。
