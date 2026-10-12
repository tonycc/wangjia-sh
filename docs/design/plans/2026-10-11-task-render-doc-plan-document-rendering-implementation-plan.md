# 户型方案效果图生成实施计划（RENDER-DOC）

- 日期：2026-10-11
- 版本：v1.2
- 状态：已确认（2026-10-11）；000～003、005 代码已完成，待用户本机运行平台测试、导出契约并真实出图（见 §11）
- 范围：平台 `wangjia-sh`（API、契约包）+ 小程序 `wangjia-sh-app`（户型编辑器之后的生成入口）
- 前置：[户型编辑器重构设计](../specs/2026-10-05-floorplan-editor-rebuild-design.md) §13.5 二期边界；[AI 唯一生产渲染链设计](../specs/2026-07-24-ai-only-production-rendering-design.md)

## 1. 目标与已确认要求

用户在小程序完成户型编辑、选好风格后，**按房间逐个**生成装修效果图。2026-10-11 用户确认：

1. 效果图中的家具布局必须与户型编辑器中的布局一致；在此前提下追求最好效果。
2. 机位由系统按房间**自动取景**，用户对每个房间单独点击生成。2026-10-12 调整：提供「换个角度」，用户可在服务端给出的至多 4 个候选机位中挑选（§5.4），仍不提供自由手动取景。
3. 先出实施计划，确认后开工；后端测试允许安装依赖运行（见 §8 的环境限制）。

不在本期：自由手动取景（拖动站位、调俯仰与视场）、整户一键生成、云端方案同步（2026-10-10 已取消）、多楼层户型。

## 2. 现状

| 部分 | 现状 |
| --- | --- |
| 渲染 worker | 保留完整：`RenderPipeline` 消费冻结的 SceneSpec v2，按 v7 几何配方栅格化 whitebox（纯结构）+ semantic（家具落位轮廓，semantic-palette-v2）+ 风格参考 + 可选家具外观参考，调用通义万相/百炼 edit 模型，再经质量闸、局部修复和有限重试，写 candidate/selected 资产 |
| 任务读取/重试/配额返还 | 保留：`GET /render-jobs/{id}`、场景重试、配额返还、用户任务列表 |
| 任务创建 | **已删除**（编辑器重构 M3）：`POST /render-jobs`、prepare 绑定、`scenes/builder_v2.py`、`scenes/freezing.py`、`scene_compiler` 全部移除，Git 历史 `1888c831^` 可查 |
| 方案文档 | 只在小程序本机保存，平台没有该方案的副本 |
| 小程序 | 风格页"保存风格并停留"；`render-wait`、`render-result` 页仍读取旧任务结构 |
| 家具类别 | 小程序目录（如 `bed`、`dining-set`、`kitchen-cabinet`、`rug`）与平台 semantic 调色板（`_FURNITURE_STYLE_V2`，按中文名映射）尚未建立正式映射 |

## 3. 方案选型

| 方案 | 做法 | 布局一致 | 效果与质量保障 | 工作量 |
| --- | --- | --- | --- | --- |
| A 客户端出控制图 | 小程序在机位渲染白模/语义图上传，平台直接调模型 | 一致（同一 3D 场景） | 无法复用 semantic 质量闸、局部修复与已调优的控制配方；需另写一套质检 | 中 |
| **B 服务端由方案文档构建 SceneSpec（推荐）** | 小程序提交方案文档 + 房间 + 机位 + 风格；平台把文档**原样**转换为 SceneSpec v2（不重新求解布局），冻结后交给现有 worker | 一致：SceneSpec 家具实例逐件来自文档，位置、朝向、尺寸、类别不变 | 复用全部已调优能力：v7 控制图配方、风格参考、外观参考、semantic 质量闸、局部修复、重试与配额 | 较大，但都在既有模式内 |

推荐 B：用户要求"布局一致 + 效果最好"，B 同时满足——布局来自文档，不经服务端求解；控制图、质检和修复沿用已验证的生产链。A 的布局同样一致，但放弃了质量闸和修复，效果上限更低。

## 4. 总体流程

```
编辑器 → 下一步 → 选风格 → 开始渲染 → 渲染页（复用结果页，底部房间条）
  └ 用户点某房间「生成」
      小程序：计算该房间自动机位 → 提交 {方案文档, 房间, 机位, 风格}
      平台：校验文档 → 文档转 SceneSpec v2 → 冻结（风格/外观参考/提示词/尺寸合同）→ 扣配额 → 建任务与场景 → 投递
      worker：现有 RenderPipeline（控制图 → AI → 质量闸 → 修复/重试）
  └ 渲染页在该房间大图区轮询任务状态，完成后就地显示效果图
```

## 5. 关键设计

### 5.1 提交接口（契约包 0.24.0，已实现待验证）

`POST /api/v1/plan-render-jobs`（与已删除的旧 `POST /render-jobs` 区分），要求微信用户登录，支持 `Idempotency-Key`。

| 字段 | 说明 |
| --- | --- |
| `plan_id` | 酷家乐户型 ID，须与文档 `source.kujialePlanId` 一致 |
| `document` | 完整方案文档（复用 `PlanDocument` schema，上限 1 MB） |
| `room_id` | 目标房间（文档内房间 ID） |
| `style_template_id` | 已选风格 |
| `camera` | 可选：`{eye:{x,y}, target:{x,y}, eye_height_mm, target_height_mm, fov_horizontal_deg}`，文档世界毫米；缺省由服务端自动取景（§5.4） |

响应：沿用 `RenderJob`（唯一场景），`RenderScene` 新增可选 `plan_room_id`，并可经现有 `GET /users/me/render-jobs/space-summary` 恢复各房间最新任务。错误 `detail` 为 `{code, message}`：

| HTTP | code |
| --- | --- |
| 400 | `plan_mismatch` |
| 404 | `structure_snapshot_not_found`、`style_template_unavailable` |
| 409 | `room_render_in_progress`；额度用完沿用文字提示 |
| 422 | `document_room_missing`、`document_room_unrenderable`、`structure_room_missing`、`input_camera_invalid`、`no_safe_camera`、`recovery_config_invalid` |
| 503 | `ai_model_not_configured` |
| 500 | `scene_spec_build_failed`（内部细节只进日志） |

服务端冻结：文档原文与 SHA-256 写入 `render_jobs.plan_document_json / plan_document_sha256`（迁移 `261011_plan_render_jobs`），房间写入 `render_scenes.plan_room_id`；SceneSpec 在建单事务内冻结，重试复用。

### 5.2 结构与家具冻结（`scenes/document_layout.py`、`plan_scene_builder.py`、`plan_assets.py`、`document_freezing.py`）

2026-10-11 用户决定：不复用已退役代码（旧构建器、旧冻结、旧资产匹配），这些环节全部新写；渲染 worker、控制图、Prompt、质量闸、SceneSpec 校验与存储等在线代码照常复用。

- 结构层沿用服务端结构快照（`document.source.structureSnapshotId`），不从文档重建；文档坐标与快照同为世界毫米。文档房间按锚点落在哪个快照房间内对应，附属飘窗、封闭凹位、待确认房间不出图。
- 设计层：中心落在目标房间内的文档家具原样转为 `FurnitureLayout`（`slot_id = 结构房间ID:文档家具ID`，正面朝向 = 编辑器 rotation + 90°），来源标为 `user_override`；不求解。
- 资产绑定（`plan_assets.py`）：按标准类别为每件家具挑已上架、完整性合格、带 `ai_control` 网格的设计资产——绑定当前风格的优先，其次通用资产（只绑其他风格的不选）；声明适用当前房型的优先；再按宽深高相对误差最小；code 兜底。冻结 `ai_control` 与正面 `appearance_ref` 各一份；挑不到资产的家具走地面足迹。
- 组装（`plan_scene_builder.py`）：直接产出 SceneSpec V2，不经 V1 中间层；Prompt、可见开口、家具屏幕位置与控制图使用同一冻结相机（含水平视场）。
- 已知限制：用户在编辑器里改过墙体时，锚点对应可能失配，需在评测中确认是否要改为文档结构建模。

### 5.3 家具类别映射（`document_layout.CATEGORY_MAPPINGS`）

名称优先取语义色板已有词，避免多个未知类别都落到与床同色的通用紫色：

| 小程序类别 | 渲染名称 / 标准类别 |
| --- | --- |
| bed / kids-bed | 床 bed / 儿童床 children_bed |
| nightstand / wardrobe | 床头柜 nightstand / 衣柜 wardrobe |
| dresser / desk | 书桌 dresser / 书桌 desk |
| sofa / coffee-table / side-table | 沙发 sofa / 茶几 coffee_table / 茶几 side_table |
| tv-cabinet | 电视柜 tv_stand |
| lounge-chair / chair | 座椅 lounge_chair / 座椅 chair |
| dining-set / dining-table | 餐桌（单根组合成员 dining_set / dining_table） |
| sideboard / bookshelf / coat-rack | 餐边柜 / 书架 / 挂衣架 |
| shoe-cabinet / storage-cabinet | 鞋柜 / 储物柜 |
| kitchen-cabinet / stove / sink / refrigerator | 橱柜 / 灶台 cooktop / 水槽 kitchen_sink / 冰箱（通用色） |
| washbasin / vanity / toilet / shower | 洗手台 / 洗手台 vanity / 马桶 / 淋浴 |
| washing-machine | 洗衣机（通用色） |
| rug | 不进控制图 |

未登记类别跳过并记入布局 `skipped_reasons`，不阻断建单。

### 5.4 自动取景（服务端 `plan_camera.py`，2026-10-11 调整）

缺省机位由服务端计算：按房型取核心家具（客厅：沙发、电视柜、茶几；卧室：床、床头柜；卫生间：洁具；厨房：橱柜、灶台、水槽等），注视点为核心家具外接矩形中心；在房间内网格取候选站位，按核心家具落入水平视场的比例、其余家具可见比例、站位距离评分，且不从床头/沙发靠背一侧拍；取最高分且通过统一机位校验的站位。另外还按主体家具在画面中的横向大小、视场内可见地面面积和床/沙发正面偏好评分。眼高 1350 mm、注视高 750 mm（略俯视）、水平视场 68°，竖幅 3:4（以 `plan_camera.py` 常量为准）。首轮验证中「沿长边看走廊、天花占比过大」的问题由此修正。小程序不计算机位。

机位预览与「换个角度」（2026-10-12）：`POST /api/v1/plan-render-cameras`（契约 0.25.0 起）按方案文档逐房间返回自动取景机位，不建单、不扣额，小程序据此在本机绘制视角缩略图；0.26.0 新增 `candidate_count`（1–4），按得分顺序取通过校验且与已选候选站位相距 ≥1.5 m 或视线朝向相差 ≥45° 的机位，第一个即自动取景结果，眼高、注视高度与视场角不变。用户选中非推荐候选后，小程序将其作为 `/plan-render-jobs` 的 `camera` 提交（`selection_mode=user`）；选推荐视角时不传，仍由服务端自动取景。换角度后不走沿用原机位的免费重试，按新任务扣 1 次。

小房间兜底（2026-10-12）：样例户型的卫生间（约 1.6 m 宽）在上述约束下无站位、返回 `no_safe_camera`。标准约束无结果或候选不足时，再按兜底约束搜索：站位离注视点 ≥0.6 m、离墙 ≥150 mm、网格步长 ≥100 mm、视场 74°，并把每件核心家具中心也作为注视点；遮挡校验不放宽。标准约束已有结果时自动取景结果不变。仍取不到时，小程序大图区说明原因并隐藏渲染按钮。

### 5.5 小程序入口（2026-10-11 调整：复用结果页）

- 流程：编辑器「下一步」→ 风格页 →「开始渲染」→ 渲染页。风格页按钮由「保存风格」改为「开始渲染」，保存所选风格后进入渲染页。
- 渲染页**复用现有结果页** `pages/render-result`，新增方案模式（`?mode=plan`）：
  - 房间来自本机方案文档，排序为客餐厅、卧室、书房、厨房、卫生间、阳台，其余按原顺序；不列附属飘窗和封闭凹位。
  - 大图区显示当前房间：未生成时为出图视角预览与「生成××效果图」按钮，可「换个角度」挑选候选机位；生成中以视角图为底就地显示估算进度；完成后显示效果图，保留收藏、长按保存；已出图房间可换个角度重新生成。「我的户型图」按本机方案绘制整户平面并高亮当前房间。
  - 底部房间条切换房间；缩略图未出图时为所选出图视角（取不到机位时为房间名首字），出图后为效果图。
  - 原有任务模式（`?jobId=`，任务中心进入）不变。
- 现有等待页 `pages/render-wait` 是整个任务一个进度、完成后跳转结果页的全屏页，适合整户一次生成；逐房间生成改为在渲染页大图区就地显示进度，**新流程不经过等待页**，等待页保留给任务中心查看旧任务。
- 点击生成：提交本房间（机位由服务端自动取景）→ 大图区轮询该房间任务状态；失败时显示原因，「重试」走现有免费重试，重试用完时确认后新建任务（扣 1 次）。
- 已出图房间可「重新生成」（确认后扣 1 次），以最近一次任务为当前展示；进入页面时用空间汇总接口恢复各房间最近任务。

### 5.6 配额与计费

一个房间一次生成 = 一个场景 = 1 次配额，沿用现有每日免费额度与失败返还规则。

## 6. 任务拆分与里程碑

| 任务 | 内容 | 仓库 | 依赖 |
| --- | --- | --- | --- |
| RENDER-DOC-000 可行性验证 | 用 3 套样例（含本次测试户型 3FO3U9AHQJ17）离线构建 SceneSpec，走现有 pipeline 本地出图，人工确认布局一致 | 平台 | 本地已配置默认 AI 模型与存储 |
| RENDER-DOC-001 构建器与类别映射 | `document_builder`、`document_layout` 映射表、单元测试（已完成，待本机运行） | 平台 | 000 |
| RENDER-DOC-002 冻结与提交接口 | 移植冻结逻辑（去求解）、`POST /plan-render-jobs`、幂等、配额、投递、API 测试、迁移（已完成，待本机运行） | 平台 | 001 |
| RENDER-DOC-003 契约包 0.24.0 | 版本号与 README 已改；OpenAPI 导出、类型生成、漂移检查、打包 tgz 待本机执行 | 平台 → 小程序 | 002 |
| RENDER-DOC-004 自动取景 | 改为服务端取景（§5.4），按 000/006 评测结果再调 | 平台 | 000 |
| RENDER-DOC-005 渲染页接入 | 风格页「开始渲染」、结果页方案模式、提交、按房间轮询、就地进度与结果、失败重试、测试（已完成，待接入 0.24.0 后复查类型） | 小程序 | 003 |
| RENDER-DOC-006 质量评估与调参 | 评测集（≥10 套户型 × 主要房间），指标：布局一致率、交付成功率、平均耗时；按结果调 Prompt/机位 | 两仓 | 005 |
| RENDER-DOC-007 联调与交接 | 开发者工具全链路、管理端渲染任务详情可查、发布检查清单 | 两仓 | 006 |

## 7. 验收标准

- 布局一致：评测集中 ≥ 90% 的结果通过现有 semantic 质量闸，人工抽检核心家具（床、沙发、餐桌、衣柜、洁具）位置与朝向与编辑器一致。
- 交付：单房间生成成功率 ≥ 95%（含自动重试），P50 耗时 ≤ 90 秒。
- 可复现：同一冻结任务重试使用同一份文档与 SceneSpec。
- 两仓测试、类型检查、lint、OpenAPI 漂移检查全部通过。

## 8. 验证环境限制

本次会话的两个执行环境都无法访问 PyPI（网络策略拒绝），无法安装平台 Python 依赖。因此：

- 平台代码由我编写，单元测试与 API 测试由用户在本机运行：`cd apps/api && uv run pytest tests/domains/<相关文件> tests/api/<相关文件>`、`uv run ruff check .`、`uv run alembic upgrade head`、`uv run python scripts/export_openapi.py`；我会在每个任务末尾列出具体命令。
- 小程序侧测试、类型检查、lint 与开发者工具验证由我完成。
- RENDER-DOC-000 需要真实模型调用，由用户在本机执行我准备的脚本。

## 9. 风险

| 风险 | 应对 |
| --- | --- |
| 文档与旧 SceneSpec 字段语义不完全对应（门窗标高、柱梁、开放空间） | 000 先用真实样例走通；构建器逐字段测试 |
| 新类别（冰箱、洗衣机、休闲椅等）没有调色板色与外观参考 | 新增调色板色；外观参考缺失时仅用 semantic 轮廓，不阻断 |
| 自动机位不佳导致构图差 | 打分可回归；006 评测后调整；已提供「换个角度」候选挑选，评测时一并统计用户选中候选的排名分布 |
| 后端测试只能由用户执行，反馈慢 | 每个任务控制在可独立验证的粒度，命令列清 |
| 提交文档较大 | 只构建目标房间及可见相邻区域；限 512 KB |

## 10. 确认记录

2026-10-11 用户确认：

1. 采用方案 B：服务端由方案文档构建 SceneSpec，复用现有渲染 worker。
2. 一个房间一次生成扣 1 次配额。
3. 按原计划执行 RENDER-DOC-000（真实调用模型出图验证），不跳过。

4. 本地已配置默认 AI 模型、公共读对象存储与数据库，可直接执行 RENDER-DOC-000 出图。

## 11. 进度记录

### 2026-10-11 小程序入口先行（RENDER-DOC-005 部分）

- 风格页：按钮改为「开始渲染」，保存风格后进入 `pages/render-result/index?mode=plan`；返回风格页时沿用上次确认的风格；风格封面加载失败（如签名过期）回退本地示意图。
- 渲染页：结果页新增方案模式，按本机方案列出房间并显示待生成占位与单房间生成按钮；提交接口未上线前，按钮只提示「效果图生成服务接入中」。
- 验证：小程序全量测试 486 通过，类型检查、lint、UI 契约通过；微信开发者工具中走通编辑器 → 风格页 → 渲染页，房间切换与提示正常。
- 未完成：平台提交接口（002）、契约包（003）、自动取景（004）未开工；上述小程序改动尚未提交。

### 2026-10-11 RENDER-DOC-000 验证脚本就绪（待用户本机执行）

实现要点（与 §5 草案的差异以本节为准，001 起按验证结果回写 §5）：

- 结构层不从文档重建：按 `document.source.structureSnapshotId` 读取服务端结构快照，沿用 `SpatialModelBuilder`；文档坐标与快照同为世界毫米，无需变换。文档房间按锚点落在哪个快照房间内对应（取面积最小者）；附属飘窗、封闭凹位、待确认房间不出图。用户若改过墙体，此对应方式会失效，留到 001 处理。
- 设计层：`scenes/document_layout.py` 把中心落在目标房间内的文档家具原样转为 `FurnitureLayout`（`slot_id = 结构房间ID:文档家具ID`，正面朝向 = 编辑器 rotation + 90°，单测核对足迹与编辑器 `box` 完全重合）。不求解、不做资产绑定，全部按 semantic 足迹出控制图；家具来源标为 `user_override`。
- 类别映射优先用语义色板已有名称，避免多个未知类别都落到与床同色的通用紫色：梳妆台→书桌、休闲椅→座椅、边几→茶几、浴室柜→洗手台；冰箱、洗衣机暂用通用色。餐桌椅组按「完整桌椅模型」单根成员（`dining_set`）冻结，不拆椅。地毯不进控制图。
- 机位：验证阶段由服务端 `camera_for_room` 自动取景（避开家具与结构件，从离房间最深处最远的一侧取景），眼高 1400 mm、目标高 1100 mm、水平视场 70°。若效果可接受，001 可考虑改为服务端取景，小程序不再计算机位。
- 移植 1888c831 删除前的 `scenes/builder.py`、`builder_v2.py` 为 `document_builder.py`、`document_builder_v2.py`（仅把 `furniture_layout` 导入改为 `layout_model`），连同测试（`test_document_builder*.py`）与夹具；新增 `scenes/document_freezing.py`（旧冻结逻辑去掉求解与 prepare）和 `tests/domains/scenes/test_document_scene.py`。
- 验证脚本 `apps/api/scripts/render_doc_spike.py`：`rooms` 列出房间与家具，`freeze` 只冻结并打印家具、机位与 Prompt（回滚不落库），`render` 建单后同步执行 worker 渲染链（不经队列、不扣配额），结果与签名链接写入 `apps/api/runs/render-doc/<job_id>.json`。
- 样例：`apps/api/runs/render-doc/plan-AHQJ17.json`（保利·天汇 3FO3U9AHQJ17，按当前编辑器默认布局生成 31 件家具）。另两套样例取用户本机缓存中带家具的方案文档。
- 本机执行命令（`apps/api` 下）：
  1. `uv run pytest tests/domains/scenes -q && uv run ruff check app/domains/scenes scripts/render_doc_spike.py tests/domains/scenes`
  2. `uv run python scripts/render_doc_spike.py rooms --document runs/render-doc/plan-AHQJ17.json`
  3. `uv run python scripts/render_doc_spike.py freeze --document runs/render-doc/plan-AHQJ17.json --room room-142`
  4. `uv run python scripts/render_doc_spike.py render --document runs/render-doc/plan-AHQJ17.json --room room-142`（再依次跑主卧 room-141、厨房 room-147、卫生间 room-140）

### 2026-10-11 RENDER-DOC-001～003、005 代码完成（待本机验证）

- 平台：`POST /api/v1/plan-render-jobs`（`rendering/plan_render.py`、路由、请求 schema）、迁移 `261011_plan_render_jobs`、`RenderScene.plan_room_id`；API 测试 `tests/api/test_plan_render_job_routes.py` 覆盖建单冻结、幂等重放、同房间进行中 409、错误码与不扣额。契约包版本号升至 0.24.0 并补 README，`openapi.json` 与生成类型须在本机导出生成。
- 小程序：结果页方案模式接入提交、按房间轮询、失败免费重试（重试用完时确认后再新建）、已出图房间「重新生成」需确认扣额；进入页面时用空间汇总恢复各房间最新任务。纯逻辑在 `pages/render-result/plan-rooms.ts`。UI 契约原禁止结果页调用 `retryRenderScene`，按本计划放开（旧整户建单仍禁止）。
- 验证：小程序 490 个测试、lint、UI 契约通过；类型检查仅剩 0.24.0 契约未接入导致的 3 处缺类型，接入新 tgz 后复查。平台测试与真实出图待用户本机执行。

### 2026-10-11 首轮真实出图结论与调整

- 首轮 4 个房间（同一风格「轻奢」）：主卧效果好、布局一致，生成 50 s；卫生间整体好，但马桶位置被画成淋浴；客餐厅失败——家具只有地面色框没有体积，模型画成彩色平台且色框颜色串到家具，机位沿长边拍走廊、天花过多；厨房未产出结果（原因待查）。
- 调整：按用户决定新写构建器、资产绑定与自动取景（见 §5.2、§5.4），删除恢复的旧构建器与测试；验证脚本 `freeze` 模式在本地输出语义预览图（含真实网格），不调模型即可检查机位和家具体积。
- 契约 0.24.0 已由用户导出并打包；小程序已切换到 0.24.0，类型检查、lint、UI 契约、490 个测试通过。

### 2026-10-11 第二轮真实出图（新构建器 + 资产绑定 + 新取景）

- 4 个房间均一次生成成功，单次 50–160 s（主卧一次供应商耗时 124 s，其余 29–39 s）。
- 布局一致性明显改善：客餐厅从电视一侧正面拍沙发与茶几，主卧对角拍床、床头柜、衣柜与窗，厨房 L 形橱柜、水槽、灶台、冰箱与窗位置都对，卫生间马桶与洗手台位置正确。
- 新问题：现有设计资产的外观参考图贴图错乱（沙发、床、餐椅、休闲椅是碎片状黑白花纹，淋浴只拍到一条玻璃边），模型照抄成彩色碎花沙发和床品；卫生间洁具被画成粉色（语义色串色）。
- 处理：`plan_assets.FREEZE_APPEARANCE_REFS` 默认关闭，只冻结控制网格，材质交给风格决定；资产外观图需在资产派生链路修复后再开启（另立任务）。卫生间串色待下一轮观察。

### 2026-10-11 第三轮真实出图（关闭资产外观图）

- 4 个房间一次成功，40–86 s。卫生间、主卧效果好且布局一致（卫生间不再串粉色）。
- 客餐厅布局对，但沙发靛紫、茶几青绿、边几黄绿、柜体玫红——语义标注色串成材质色；厨房水槽、灶台没有资产只有地面轮廓，被画成地面水池和地面炉架，冰箱（通用紫色轮廓）被画成紫色柜门。
- 处理：资产绑定增加外形相近类别兜底（水槽/灶台→橱柜，冰箱/餐边柜→储物柜，边几→茶几，只借网格体积）；冰箱给出 `refrigerator` 类别；Prompt 末尾追加方案出图约束（标注色不得出现在材质上、水槽灶台嵌在台面）。

### 2026-10-11 第四轮（客餐厅、厨房复测）——RENDER-DOC-000 结论

- 客餐厅：标注色串色消失，沙发、茶几、边几、电视墙均为风格材质，布局与编辑器一致；电视屏上出现无意义数字（小瑕疵）。
- 厨房：水槽、灶台借橱柜网格后都落在台面上，L 形橱柜体积正确；模型多画了一个水槽和一个灶台；冰箱因本机没有储物柜资产仍为平面轮廓，未画出。
- 结论：方案文档 → 单房间出图链路可行，四类房间布局一致、一次成功、单次 40–90 s。遗留：资产外观图贴图错乱（资产派生链路，另立任务）、缺冰箱/储物柜/餐边柜资产、厨房台面器具重复、偶发屏幕文字。
