# COMPILER-001 SceneCompiler 契约与 preview 场景实施计划

- 日期：2026-07-18
- 任务编号：COMPILER-001
- 任务名称：SceneCompiler 契约与 preview 场景
- 状态：已完成
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 前置任务：[SCENE-002 SceneSpecSnapshot 持久化与渲染场景冻结绑定](2026-07-18-task-scene-002-scenespec-snapshot-binding-implementation-plan.md)、[ASSET-001 设计资产与 PBR 材质领域骨架](2026-07-18-task-asset-001-design-asset-pbr-material-domain-implementation-plan.md)、[STYLE-001 StyleTemplate 向 StyleKit 演进](2026-07-18-task-style-001-stylekit-evolution-implementation-plan.md)
- 后续任务：RENDER-001 确定性渲染器能力 spike

## 1. 任务目标

建立可替换渲染器之前的确定性场景编译边界：只消费已冻结、重新校验通过的 `SceneSpecSnapshot`，在当前租户已激活的设计资产目录内解析家具和 PBR 材质，输出稳定的 preview GLB、不可变 manifest 与完整 provenance，并由微信小程序在现有逐空间出图过程中执行不展示的影子下载、解析和语义对账。

本任务完成后，同一 SceneSpec、同一 compiler 版本和同一首次冻结的资产绑定必须得到逐字节一致的 GLB 与 manifest hash；墙体洞口必须由确定性实体几何表达；小程序能够对墙、门窗、家具、资产绑定和相机报告一致/不一致，但当前 Three.js 预览仍是用户可见权威路径，当前 AI worker、selected 效果图、配额和任务状态完全不变。

## 2. 当前现状与约束

- `SceneSpecSnapshot` 已按 `RenderScene` 冻结结构、目标空间布局、StyleKit 和机位，且读取时会重新校验 canonical JSON 与 content hash。
- `SceneSpecV1.design.furniture_instances` 已预留 `asset_id` / `resolution_status`，当前快照默认保持 `unresolved`；STYLE-001 已明确具体租户资产由后续 compiler 解析。
- `DesignAssetCatalogService` 只向权威 resolver 暴露 `active + verified license + passed quality + 完整尺寸 + preview/render LOD hash/URI` 的资产；当前 11 个 COS seed 默认是 `draft/unverified/pending`，不得绕过激活闸进入新权威路径。
- StyleKit 已冻结逻辑材质 selector、客厅/卧室家具集合和灯光 rig，但不保存租户资产主键；compiler 不得运行时回读可变 `StyleTemplate`。
- 小程序当前直接从 `StructureSnapshot` 构建 Three.js 墙、洞口和家具体块，并通过名称关键词和硬编码 COS 文件映射加载部分家具 GLB；该路径继续负责用户可见预览，不能在本任务中切换或删除。
- 小程序已有轻量 GLB 解析和二进制下载能力，但没有服务端场景 manifest、语义节点检查和资产版本对账。
- 后端当前没有 glTF/网格依赖。首版应使用 Python 标准库实现受控的 GLB 2.0 writer，避免在 renderer 选型前引入重型三维依赖。
- 对外 API 变更必须从后端 schema/route 开始，经 OpenAPI 导出与生成脚本更新 client；不得手改生成文件。

## 3. 架构决议

### 3.1 编译输入与确定性边界

SceneCompiler 的逻辑输入由以下三部分组成：

1. 经 `SceneSpecSnapshotService.load_spec` 重验的不可变 `SceneSpecV1`；
2. 固定的 `compiler_version`、几何规则版本、资产匹配规则版本和 GLB writer 版本；
3. 首次编译时在当前租户目录内得到并立即冻结进 manifest 的资产绑定集合。

`compile_input_hash` 必须覆盖 SceneSpec content hash、全部规则版本和 canonical 资产绑定。相同 `SceneSpecSnapshot + artifact_kind + compiler_version` 只允许持久化一份成功产物；已存在时直接复用，后续目录变更不得重绑旧产物。升级规则时必须递增 compiler 版本，不能覆盖旧 artifact。

编译核心保持纯函数，不读数据库、当前时间、随机数、网络或对象存储。数据库 resolver、对象存储和 API 组装位于核心之外。

### 3.2 preview 场景采用 GLB + manifest 组合契约

COMPILER-001 的 preview 场景由两部分组成：

- `preview.glb`：自包含的结构几何、真实洞口、门窗轻量表达、每件家具的确定性占位代理和 SceneSpec 相机；
- `preview-manifest.json`：保存语义 ID、世界毫米变换、资产/PBR 绑定、preview LOD URI 与 hash、GLB hash、SceneSpec hash、compiler/rule 版本、警告和未解析原因。

首版不在服务端下载或合并远程家具 GLB。已解析家具由 manifest 引用已审核的 preview LOD，小程序或后续 renderer adapter 按 manifest 加载；GLB 内的代理节点保证即使资产缺失也可对账和回退。该组合契约避免编写不完整的通用 glTF 合并器，同时使硬编码 COS 映射退出新权威路径。

所有未解析家具必须保留原 `slot_id`、尺寸和变换，manifest 显式标记 `unresolved` 与稳定原因码；不得把占位代理描述成真实商品或已解析设计资产。

### 3.3 坐标、几何与门窗开洞

- SceneSpec 毫米坐标在 writer 边界统一换算为 glTF 米；轴保持 X=平面东、Y=向上、Z=平面北，不使用小程序旧预览的居中、缩放和 Z 反向作为权威坐标。
- 房间、墙、洞口、结构件和家具按稳定语义 ID 排序；多段墙按源墙 ID 与段序生成稳定节点名和 `extras`。
- 目标房间地面使用确定性耳切三角化，拒绝自交、退化或无法三角化的多边形，不静默改用包围盒。
- 墙体使用可复用单位盒网格和确定性节点变换。洞口先投影到所属直墙的局部轴，按水平端点和竖向 sill/head 切分实体矩形；被任一洞口覆盖的单元不生成墙体，从而形成真实体积空洞。门窗框/玻璃是洞口内的独立非承重节点，不能用其填回墙体。
- `host_ids` 优先；缺失时只允许在冻结几何内按固定容差选择唯一最近墙。无唯一宿主、越界、重叠冲突或非有限数据必须产生稳定错误/警告，不依赖遍历偶然顺序。
- 首版支持直线墙和代表性客厅/卧室多边形；曲墙、缺乏可靠竖向事实的复杂梁洞等必须明确标为 `unsupported` 或使用 manifest 中可审计的代理规则，不能伪装成完整结构支持。
- GLB 写入 glTF camera；水平 FOV 根据冻结输出宽高比确定性换算为 vertical FOV，near/far 与 eye/target/up 均来自 SceneSpec。

### 3.4 资产与材质解析

资产解析顺序固定如下：

1. SceneSpec 已有 `asset_id` 时，只按当前租户和该精确 ID 解析；不可用时不得改绑同名资产；
2. 未绑定时，根据冻结家具名称、角色、目标房间和冻结 StyleKit 家具 selector 得到版本化语义类别候选；
3. 只在 `DesignAssetCatalogService` 返回的 production-ready 资产中匹配，按精确类别、尺寸适配误差、`code`、`id` 稳定排序；
4. 冻结 DesignAsset ID/code/content version、真实尺寸、默认朝向、preview/render LOD ID/URI/content hash 和解析规则版本；
5. 无合格候选时生成占位绑定和稳定原因码，绝不回退到 draft seed 或小程序硬编码 COS URL。

语义别名必须显式版本化，例如 `coffee_table ↔ table`、`wardrobe ↔ closet`；不能依赖模糊数据库查询或当前行顺序。家具实例位置、朝向和目标占位尺寸来自 SceneSpec；实际资产默认朝向和统一缩放单独记录，preview 与后续 render 必须复用同一绑定和变换。

冻结 StyleKit 的地/墙/顶 selector 同样尝试解析当前租户 production-ready `PbrMaterialAsset`。缺失时 GLB 仅使用明确标记的中性程序材质，manifest 保留 `unresolved`，不冒充供应链物料或真实 PBR 资产。

### 3.5 不可变产物与存储

新增 insert-only `CompiledSceneArtifact`，至少保存：

- tenant、SceneSpecSnapshot 外键、artifact kind、compiler version；
- SceneSpec hash、资产绑定集合 hash、compile input hash；
- GLB 对象路径、SHA-256、字节数和 MIME；
- manifest 对象路径、canonical JSON、SHA-256；
- 创建时间。

表级唯一约束锁定 `scene_spec_snapshot_id + artifact_kind + compiler_version`。对象路径由 tenant/snapshot、compiler version 和内容 hash 确定性构造；并发请求只能落一条 DB 记录，重复写相同内容路径可安全重入。manifest 不保存短期签名 URL，API 响应时才生成。

存储写失败、唯一冲突或 DB 提交失败不得改变 RenderJob/RenderScene 状态、selected 资产、配额账本或当前 AI 出图结果。确定性对象可能在 DB 失败时成为可回收孤儿，本任务记录该回滚风险，不在请求失败时执行宽泛删除。

### 3.6 API、影子加载与权限

新增幂等端点：

```text
PUT /api/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact
```

端点只允许当前消费者用户访问自己租户、自己 RenderJob 下的场景；必须验证场景归属和 SceneSpec 绑定，防止只凭 `scene_id` 越权。响应返回 artifact/provenance、短期 GLB URL和类型化 manifest。该端点不扣额度、不创建 RenderAttempt、不推进状态机，也不等待或影响 AI worker。

新增租户级 `scene_compiler_preview_shadow_enabled`，默认关闭，纳入现有 feature-flags 配置与管理端同页开关，不新增菜单/路由。关闭时端点隐藏为 404；现有 AI 和小程序预览无需发布即可回退。

小程序在 `createRenderJob` 成功后，以 fire-and-forget 方式请求单场景 preview artifact，并完成：

- 下载实际 GLB，校验 header/version/声明长度并解析 JSON chunk；
- 校验 GLB `asset.extras`、语义节点与 API manifest/SceneSpec hash 一致；
- 将 manifest 的墙、洞口、家具位置/尺寸/朝向和相机，与当前 `ThreeSceneData`、布局家具和提交机位按固定容差对账；
- 将 production-ready 资产 code 与当前硬编码模型文件映射仅作迁移差异报告；新权威结果不得反向读取硬编码映射；
- 输出不含用户隐私和签名 URL的结构化 console 结果。

影子流程不向 Three.js 可见 scene 添加节点，不改变 WXML、按钮、页面入口、缩略图或效果图展示。任意编译、下载、解析或对账失败只记录日志，现有轮询和出图继续执行。

### 3.7 回滚边界

- 运行时回滚：关闭 `scene_compiler_preview_shadow_enabled`，端点停止编译；当前预览和 AI 主链不变。
- 代码回滚：移除小程序 fire-and-forget 调用即可；无用户数据或任务状态依赖 artifact。
- 数据库回滚：migration 仅删除新 artifact 表，不改 SceneSpecSnapshot、RenderScene、DesignAsset、StyleTemplate 或 RenderAsset。
- 对象存储：数据库回滚不主动批量删除已生成对象；按 `compiled-scenes/` 独立前缀后续回收，避免误删现有控制图和效果图。

## 4. 本次范围

### 包含

- SceneCompiler preview manifest、资产绑定和错误/警告 Pydantic 契约；
- canonical manifest、compile input hash、GLB content hash 与规则版本；
- 客厅/卧室所需的确定性资产/PBR resolver；
- 直墙、真实门窗洞口、房间地面、结构代理、家具代理和相机 GLB 2.0 writer；
- `CompiledSceneArtifact` model、migration、insert-only service 和对象存储；
- 带消费者鉴权的幂等 preview artifact API；
- 租户级默认关闭 feature flag 和现有管理端配置页开关；
- OpenAPI 导出、生成 client 与受影响前端类型同步；
- 小程序 GLB 轻量检查、manifest 对账和 `render-space` 非阻塞影子接入；
- 代表性客厅/卧室、门、窗、L 形房间、已解析/未解析家具的金标准夹具。

### 不包含

- 切换用户可见 Three.js 预览或删除现有 `furniture-models.ts` 硬编码映射；
- 新增微信小程序页面、按钮、菜单、开发入口或可见调试 UI；
- 服务端下载、解析、转码或合并第三方家具 GLB；
- 生成 render GLB、PBR 基础图、depth/normal/semantic/instance ID/protect mask；
- 选择 Blender、Three.js headless、托管渲染服务或新增 GPU 基础设施；
- 修改当前 AI prompt/control-map/双模型 worker、RenderAttempt 或 RenderAsset selected 逻辑；
- 扣除额外配额、发送微信通知或改变失败重试语义；
- 扩展完整 CAD 曲墙、楼板布尔、复杂梁洞与全品类资产覆盖。

## 5. 预计涉及文件

预计新增：

```text
apps/api/app/domains/scene_compiler/__init__.py
apps/api/app/domains/scene_compiler/schemas.py
apps/api/app/domains/scene_compiler/canonical.py
apps/api/app/domains/scene_compiler/assets.py
apps/api/app/domains/scene_compiler/geometry.py
apps/api/app/domains/scene_compiler/glb.py
apps/api/app/domains/scene_compiler/compiler.py
apps/api/app/domains/scene_compiler/service.py
apps/api/app/domains/scene_compiler/router.py
apps/api/app/db/migrations/versions/260718_compiled_scene_artifact.py
apps/api/tests/domains/scene_compiler/
apps/api/tests/api/test_scene_compiler_routes.py
apps/wechat-miniapp/miniprogram/lib/gltf/compiled-preview.ts
apps/wechat-miniapp/tests/compiled-preview.test.ts
```

预计修改：

```text
apps/api/app/db/models.py
apps/api/app/main.py
apps/api/app/core/config.py
apps/api/app/core/runtime_config.py
apps/api/app/domains/admin/schemas.py
apps/api/app/domains/admin/router.py
apps/api/app/domains/design_assets/service.py
apps/api/.env.example
apps/api/tests/db/test_models.py
apps/api/tests/domains/design_assets/test_service.py
apps/api/tests/api/test_admin_config_routes.py
apps/admin-web/src/api/client.ts
apps/admin-web/src/views/config/index.vue
apps/wechat-miniapp/package.json
apps/wechat-miniapp/miniprogram/services/api.ts
apps/wechat-miniapp/miniprogram/lib/floorplan/three-scene.ts
apps/wechat-miniapp/miniprogram/pages/render-space/index.ts
package-lock.json
packages/api-client/openapi.json
packages/api-client/src/generated/schema.d.ts
docs/superpowers/plans/2026-07-18-scene-first-rendering-migration-implementation-plan.md
docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md
```

只读回归：

```text
apps/api/app/domains/scenes/
apps/api/app/domains/rendering/pipeline.py
apps/api/app/workers/tasks.py
apps/wechat-miniapp/miniprogram/components/structure-viewer-3d/
apps/wechat-miniapp/miniprogram/lib/gltf/furniture-models.ts
```

实际开发如需偏离上述文件边界，必须先更新本计划再继续。

## 6. 开发步骤

- [x] 步骤 1：先补失败测试，冻结 preview manifest、资产绑定、错误码、规则版本、canonical/hash 和 GLB 2.0 最小契约。
- [x] 步骤 2：实现租户隔离的 DesignAsset/PBR resolver；覆盖精确 ID、StyleKit/名称语义、别名、尺寸排序、LOD 版本冻结、draft/跨租户拒绝和明确 unresolved。
- [x] 步骤 3：实现确定性二维几何预处理；覆盖多段直墙、洞口宿主解析、投影裁剪、实体单元切分、L 形房间三角化和非法几何拒绝。
- [x] 步骤 4：使用标准库实现 GLB writer；写入稳定 mesh/node/material/camera、语义 `name/extras`、真实墙洞、家具代理和可复算 content hash。
- [x] 步骤 5：实现纯 SceneCompiler；证明输入集合乱序、重复运行和不同进程下 GLB bytes、manifest canonical JSON、hash 完全一致。
- [x] 步骤 6：新增 `CompiledSceneArtifact` model/migration 和 insert-only service；实现确定性对象路径、并发幂等、完整性重验和签名 URL 组装。
- [x] 步骤 7：新增默认关闭的租户级 feature flag、现有管理端开关和带所有权校验的 preview artifact API；证明关闭、越权、存储失败和编译失败均不影响主链。
- [x] 步骤 8：导出 OpenAPI、重新生成 `packages/api-client`，同步管理端/小程序调用类型，运行漂移检查。
- [x] 步骤 9：实现小程序 GLB 下载/检查和 manifest 对账；复用工作区已有版本的 Vitest 作为小程序直接开发依赖并新增 test script，在 `render-space` 创建任务成功后非阻塞触发，不改任何可见 WXML/入口，影子失败不打断轮询。
- [x] 步骤 10：对代表性客厅、卧室固定夹具完成后端金标准和小程序审计测试；记录墙、门窗、家具、相机与资产映射差异。
- [x] 步骤 11：执行受影响 pytest、ruff、Alembic 一次性库 roundtrip、OpenAPI/client、管理端和微信小程序全套验证，以及开发者工具/真机影子日志检查。
  - 自动化已通过：受影响 pytest **185 passed**；ruff / wechat vitest **10 passed** / typecheck·lint / `validate:ui`；管理端 typecheck·lint；OpenAPI/api-client/shared-contracts 与契约检查通过（`scene-compiler-v6` / `scene-asset-match-v6`）；`git diff --check` 通过；Alembic 单一 head `260718_pbr_tags`。
  - 代码复审（2026-07-19）：通过；上轮 4 项均已正确修复，无新增代码问题。
  - `validate:project`：已按方案 A 从 `app.json` 移除 `model-spike`/`model-orient` 正式注册（页面源码保留供本地调试），命令通过。
  - PostgreSQL migration roundtrip（一次性库 `ai_interior_compiler001_mig`）：`upgrade head` → `downgrade 260718_style_kit` → `upgrade head` 通过，最终 `260718_pbr_tags (head)`，库已 DROP。
  - 开发者工具影子（2026-07-19）：开 flag 有 `compiled_preview_shadow_audit`；关 flag 返回 404 且静默（无失败 toast、无成功审计、出图轮询正常）；洞口高度双源差已用 `OPENING_HEIGHT_EPS_MM=150` 消化。
  - 人工验收（2026-07-19，用户确认）：开发者工具及真机影子、结构化 `compiled_preview_shadow_audit` 日志、feature flag 关闭回退三项验证均已完成；UI、轮询与正式出图无变化。
- [x] 步骤 12：全部验证通过后同步本任务、总体迁移计划和 MVP 主计划状态，并指定 RENDER-001 为下一项。

## 7. 必要测试断言

### 后端契约与几何

- 相同 SceneSpec/资产绑定/规则版本重复编译，GLB bytes、GLB SHA-256、manifest canonical JSON、manifest SHA-256 和 compile input hash 完全一致；
- 房间、墙、洞口、结构件、家具输入顺序变化不影响产物；多边形点序只在几何语义允许时归一，不错误翻转洞口或相机；
- GLB header、chunk 对齐、bufferView/accessor 范围、索引和 MIME 合法，节点名/extras 可从小程序轻量解析器读取；
- 门窗开口体积内没有墙体实体单元；门窗框/玻璃节点不计为墙体，重叠/越界开口行为稳定；
- L 形房间地面无越界三角形；自交/退化房间显式失败，不退化为矩形地板；
- 相机 eye/target/up、horizontal→vertical FOV、near/far 和毫米→米转换与 SceneSpec 一致；
- 未支持曲墙/复杂结构产生稳定 `unsupported_*` 结果，不能静默输出看似成功的错误几何。

### 资产、持久化与 API

- 精确 `asset_id` 不可用时不改绑；未绑定家具按版本化语义规则稳定选取 production-ready 资产；
- draft/unverified/pending、软删除、错误租户、缺尺寸、缺 render LOD、错误 hash 的资产均不能进入 resolved manifest；
- 当前 draft COS seed 只能成为 `unresolved`，不会因小程序旧硬编码映射被权威 resolver 采用；
- manifest 冻结 DesignAsset/PBR/LOD ID、version、hash、URI、尺寸和朝向；目录事后变化不改变已存在 artifact；
- 同一 snapshot/compiler 并发请求只保留一条 artifact；读取时重算 manifest/GLB 元数据并拒绝 DB/对象漂移；
- API 严格校验 user、tenant、job、scene 四级归属；关闭 flag 返回 404；签名 URL 不进入 canonical manifest 或日志；
- API 调用前后配额 ledger、RenderJob/RenderScene status、retry_count、RenderAttempt 和 selected RenderAsset 不变；
- storage/DB/编译失败不会令正式 render job 失败，也不会触发额外 outbox 或微信消息。

### 小程序影子对账

- 只在任务创建成功后 fire-and-forget；请求/下载/解析/对账任一步失败时仍立即开始原有 `pollSpace`；
- GLB header、JSON chunk 和 source hash 不一致会记录明确审计失败，不把异常对象加入可见 Three.js scene；
- 墙/洞口 ID 与尺寸、家具 slot/位置/尺寸/朝向、相机 eye/target/FOV 按固定毫米/角度容差对账；
- resolved manifest 使用目录 preview LOD，旧硬编码文件只用于差异报告；unresolved 不伪装为通过；
- 日志不包含 session token、用户身份、完整签名 URL或 StyleKit prompt 商业内容；
- 未新增 WXML 可见元素、页面路由或小程序入口，现有 3D/效果图展示快照不变。

## 8. 验证方式

至少执行：

```sh
cd apps/api && uv run pytest -q \
  tests/domains/scene_compiler \
  tests/domains/design_assets \
  tests/domains/scenes \
  tests/api/test_scene_compiler_routes.py \
  tests/api/test_admin_config_routes.py \
  tests/api/test_render_job_routes.py \
  tests/workers/test_render_pipeline.py \
  tests/db/test_models.py

cd apps/api && uv run ruff check \
  app/domains/scene_compiler app/domains/design_assets app/domains/scenes \
  app/db/models.py app/core/config.py app/core/runtime_config.py \
  tests/domains/scene_compiler tests/api/test_scene_compiler_routes.py

# 在一次性数据库验证，不使用共享开发库
# CREATE DATABASE ai_interior_compiler001_mig
AI_INTERIOR_DATABASE_URL=postgresql+psycopg://.../ai_interior_compiler001_mig \
  uv run alembic upgrade head
AI_INTERIOR_DATABASE_URL=... \
  uv run alembic downgrade 260718_style_kit
AI_INTERIOR_DATABASE_URL=... \
  uv run alembic upgrade head
# 通过后 DROP DATABASE

cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm run check:openapi-drift
npm run typecheck:admin
npm run lint:admin
npm run typecheck:wechat
npm run lint:wechat
npm --workspace apps/wechat-miniapp run test
npm --workspace apps/wechat-miniapp run validate:project
npm --workspace apps/wechat-miniapp run validate:ui
git diff --check
```

人工验证：

- 在微信开发者工具及至少一台真机启用 `scene_compiler_preview_shadow_enabled`；分别提交代表性客厅、卧室，确认原有预览、渲染中状态和最终效果图无变化；
- 检查结构化审计日志，确认 GLB 下载成功，墙、门窗、家具和相机结果可定位到语义 ID；
- 关闭 feature flag 后重试，确认不再生成 artifact，原有出图仍正常；
- 如真机或对象存储环境不可用，本步骤不得标记完成，任务状态保持进行中并记录阻塞原因。

## 9. 上下游影响

### 上游

- SCENE-002 提供不可变 SceneSpecSnapshot 与 RenderScene 绑定；
- ASSET-001 提供租户资产、LOD、许可证、质量和版本闸；
- STYLE-001 提供冻结 StyleKit selector、PBR 逻辑槽位和灯光 rig；
- 当前小程序 StructureSnapshot、布局和用户提交机位仅用于影子对账基准。

### 下游

- RENDER-001 直接消费本任务的 manifest、资产绑定和坐标契约比较 renderer adapter；
- RENDER-002 在相同 compiler/provenance 基础上扩展 render 场景与 G-buffer；
- QUALITY-001 复用 SceneSpec/manifest/GLB hash、洞口和实例 ID 对账；
- SHADOW-001 扩展当前本地审计为服务端新旧链评测和指标留痕；
- ROLLOUT-001 通过同一 feature flag/产物边界逐步切换可见预览或 selected 资产。

### 不触达

- 当前 AI renderer adapter、prompt、control map 和精修链；
- RenderJob/RenderScene 状态机、租约、配额和重试；
- 当前用户可见小程序路由、按钮和 Three.js 模型选择；
- 微信消息通知；
- 供应链 MaterialSku、报价/算量和商品事实。

## 10. 风险与处理

| 风险 | 处理 |
| --- | --- |
| 为了生成单文件 GLB 提前实现通用远程 glTF 合并器，范围和安全风险失控 | 首版输出结构/代理 GLB + 外部资产 manifest；不下载第三方模型，后续由 renderer adapter 评测合并形态 |
| SceneSpec 未预绑定资产，目录变化导致旧任务漂移 | 首次 compiler 解析后 insert-only 冻结 binding；同 snapshot/compiler 只允许一个 artifact，后续直接复用 |
| draft COS seed 被误当成生产资产 | resolver 只消费共用 integrity 通过的 active 资产；无合格资产明确占位，不回退硬编码 URL |
| 门窗仍只是线或贴片，无法约束后续渲染 | 墙体按开口投影和竖向区间切实体单元；测试直接断言开口体积无墙几何 |
| 小程序权威坐标与 glTF 坐标变换分叉 | manifest 保留世界毫米；writer 只在单一边界换算为米；审计不使用可见预览的居中/缩放坐标 |
| 同步编译拖慢或打断创建任务 | 编译端点在任务创建成功后由小程序非阻塞调用；失败不影响 poll/worker/状态机 |
| 小程序缺少自动化测试入口，纯对账逻辑只能靠人工回归 | 将工作区已使用的 Vitest 以同版本声明为小程序直接 devDependency，不新增运行时依赖；覆盖 GLB 解析和对账纯函数 |
| 影子能力意外进入用户界面 | 不改 WXML/路由/页面入口，不向可见 scene 加节点；只输出脱敏 console 审计 |
| 对象写成功、DB 写失败产生孤儿 | 使用独立、确定性前缀，允许幂等覆盖；不在失败路径执行危险批量删除，后续按 DB 引用回收 |
| 复杂曲墙/梁洞超出首版能力却被错误视为通过 | 明确支持矩阵和稳定 unsupported 结果；代表性客厅/卧室作为本任务退出门槛，其余不伪装支持 |
| feature flag 关闭仍影响正式链 | 端点关闭返回 404，worker/配额/selected 资产没有依赖；管理端同页开关可快速回退 |

## 11. 完成定义

- [x] SceneCompiler/manifest/GLB 规则版本和 canonical/hash 契约完成；
- [x] 代表性客厅、卧室可生成逐字节稳定的 preview GLB 与 manifest；
- [x] 直墙门窗通过真实实体开洞测试，非法/未支持结构不会静默成功；
- [x] production-ready 家具/PBR 解析可追溯，draft/跨租户/缺失资产明确占位；
- [x] `CompiledSceneArtifact` model/migration/service 完成并通过一次性数据库 roundtrip；
- [x] preview artifact API 通过鉴权、租户隔离、幂等、故障隔离和 feature flag 测试；
- [x] OpenAPI/client 生成与漂移检查通过，未手改生成产物；
- [x] 小程序完成非阻塞 GLB 影子加载和墙/门窗/家具/相机对账，未新增可见入口；
- [x] 正式 AI worker、配额、任务状态、selected 资产和微信消息行为无回归；
- [x] pytest、ruff、admin/wechat typecheck/lint/validate、`git diff --check` 和真机影子检查全部通过；
- [x] 总体迁移计划、MVP 主计划和本任务状态真实同步，并指定 RENDER-001 为下一项。
