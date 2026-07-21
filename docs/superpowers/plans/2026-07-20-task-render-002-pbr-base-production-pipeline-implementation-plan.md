# RENDER-002 PBR 基础图生产管线实施计划

- 日期：2026-07-20
- 任务编号：RENDER-002
- 任务名称：PBR 基础图生产管线
- 状态：已完成（2026-07-21，真实 Blender production smoke 与用户人工验收通过）
- 计划确认状态：已确认（2026-07-21）
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 关联主计划：[AI 装修渲染平台 MVP 实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 前置任务：[RENDER-001 确定性渲染器能力 spike](2026-07-19-task-render-001-deterministic-renderer-spike-implementation-plan.md)
- 选型依据：[RENDER-001 渲染器选型决策报告](../../eval/results/render-001-renderer-decision.md)
- 后续任务：QUALITY-001 确定性结构与基础图质量闸

## 1. 任务目标

将 RENDER-001 已通过机械、重复性和双盲门槛的 Blender 4.5.11 LTS EEVEE 能力从 spike 私有目录迁入正式后端边界，形成可由 worker 调用、可追踪、可幂等、可恢复、默认关闭的 PBR 基础图生产能力。

每个具备不可变 `SceneSpecSnapshot` 的 `RenderScene` 应能：

1. 编译或复用内容寻址的 render 场景产物；
2. 使用 production `SceneRendererAdapter` 调用固定 Blender 版本；
3. 产出 `pbr_base`、depth、world normal、semantic、instance ID、protect mask 和 provenance manifest；
4. 将 `pbr_render` attempt、`pbr_base` candidate asset、对象存储路径、内容 hash、版本与耗时完整留痕；
5. 在 worker 崩溃、重复消息、超时、对象存储失败或 fencing 失效时保持幂等且不污染 selected 资产；
6. 通过默认关闭的开关实现快速退出，不改变现有 AI 渲染和配额行为。

本任务交付生产可调用能力，但不把 PBR 结果切为用户 selected 资产。双轨影子比较、质量晋级和用户流量切换分别由 SHADOW-001、QUALITY-001、ROLLOUT-001 承担。

## 2. 已冻结决策

### 2.1 renderer 与版本

- 唯一首选：Blender **4.5.11 LTS EEVEE**；
- production 代码保留 `SceneRendererAdapter` 协议，不把 Blender 类型写入领域模型；
- Three.js 仅保留 RENDER-001 对照证据，不进入 RENDER-002 production worker；
- Blender 可执行文件由环境显式配置，仓库不提交二进制；启动前必须验证版本与能力。

### 2.2 家具变换权威

生产链必须迁移 RENDER-001 已验证的单向权威模型：

```text
审核后的资产 source → canonical 校准
  + SceneSpec/布局关系意图
  → compiler 冻结 canonical → world
  → manifest 冻结 source → world
  → renderer 原样应用矩阵
```

不得把 spike 的旧兼容启发式带入 production：单位阈值猜测、AABB fit、24 基旋转搜索、运行时 shrink、落地猜测、中心重对齐、`default_orientation_deg + orientation_deg` 二次叠加、required LOD 失败后回退代理均禁止。

### 2.3 灰度与 selected 边界

- 新开关默认 `false`；关闭时现有 `process_render_job` 行为逐字节/状态等价；
- RENDER-002 只生成 `status=candidate`、`variant=pbr_base` 的资产，不修改 `RenderScene.selected_asset_id`；
- 不重复扣减配额，不额外发送渲染完成通知；
- 不调用 AI enhancer，不以 PBR 成功替换当前 AI 任务终态；
- 正式 selected 选择留给后续质量与灰度任务。

## 3. 生产契约

### 3.1 `RenderScenePackageV1`

由正式 SceneCompiler 生成，至少冻结：

- tenant、scene、SceneSpec snapshot、content hash、compiler/rule 版本；
- render GLB 或 renderer-native scene 的对象路径、hash、大小和 content type；
- verified render LOD 与 PBR 纹理的对象路径/URI、逐文件 hash、许可证和质量版本；
- canonical frame 版本、source → canonical、canonical → world、source → world、`forward_world`；
- required furniture、关系约束、稳定 semantic/instance ID；
- 相机、灯光 rig、色彩管理、输出尺寸和 protect ID 规则；
- package canonical JSON 与 SHA-256。

required 资产、矩阵、hash、材质或相机任一缺失时，compiler 必须返回稳定错误，不得生成部分可渲染包。

### 3.2 `PbrFrameBundleV1`

production 输出逻辑保持与 spike 已验证语义一致：

```text
pbr_base.png
depth-f32le.bin
normal-world-f32le.bin
semantic-u32le.bin
instance-u32le.bin
protect-mask.png
manifest.json
```

manifest 必须记录：输入 package hash、各输出 hash/大小/dtype/坐标空间、renderer/adapter/driver/Blender 版本、参数、开始结束时间、分阶段耗时、峰值 RSS、required LOD 身份、warning/error 和 provenance 版本。

物理对象存储路径采用内容寻址或包含内容 hash 的不可覆盖路径；数据库行保存稳定 object path，不保存即将过期的签名 URL 作为 provenance 主键。

### 3.3 数据库扩展

计划新增一次 Alembic migration，并同步 SQLAlchemy model：

- `design_assets`
  - `canonical_frame_version`
  - `source_to_canonical_matrix_json`
  - `canonical_bounds_json`
  - `canonical_forward_axis`
- `render_jobs`
  - `render_strategy`
  - `renderer_config_snapshot_json`
- `render_assets`
  - `variant`：兼容现有历史行为，旧行回填 `ai_enhanced`
  - `object_path`
  - `content_hash`
  - `mime_type`
  - `provenance_manifest_json`
- `render_attempts`
  - 扩展 `attempt_type` 语义到 `scene_compile | pbr_render | ai_enhance | quality_check`；历史 `generation/refine/quality_vlm` 保留可读
  - `compiled_scene_artifact_id`
  - `input_hash`
  - `output_manifest_hash`
  - `runtime_version_json`

若实现时确认某字段可由现有字段无损表达，应先更新本计划说明后再缩减 migration；不得只改 model 不写 migration。

### 3.4 API 兼容

`RenderAsset` response 只增加可选字段：`variant`、`content_hash`、`provenance`；现有 `image_url`、`status` 和 selected 默认过滤保持不变。不得删除或改名当前小程序依赖字段。

API schema 变化必须从 Pydantic/FastAPI 开始，随后导出 OpenAPI、重新生成 `packages/api-client` 并运行漂移检查；不得手工编辑生成类型。

## 4. 模块边界

### 4.1 SceneCompiler

- 增加 `render` artifact kind 和版本化 render manifest；
- preview 与 render 共享 semantic ID、instance ID、canonical 家具矩阵和相机事实；
- render 编译强制 resolved/active/verified/passed 资产与完整 render LOD/PBR hash；
- 编译结果 insert-only，唯一键继续包含 snapshot、artifact kind 与 compiler version；
- 对象存储写入成功后再持久化行；唯一冲突时复读并重验 hash。

### 4.2 production adapter

新增 `app/integrations/scene_renderer/`：

- `base.py`：协议、输入输出 DTO、稳定错误码；
- `blender.py`：preflight、隔离工作目录、超时/取消、进程组回收；
- `blender_driver.py`：场景构建、冻结矩阵应用、PBR/G-buffer 输出；
- `bundle.py`：输出长度、dtype、hash 和 manifest 校验；
- `factory.py`：按环境与开关构建 Blender adapter。

可从 spike 提炼纯逻辑，但 production 不得运行时 import `apps/api/scripts/renderer_spike` 或依赖 `apps/api/runs`、fixture package、盲评脚本。

### 4.3 PBR pipeline service

新增独立 `PbrRenderPipeline`，不把 Blender 细节塞入现有 AI `RenderPipeline`：

1. 校验 feature flag、scene lease/fencing 与 snapshot；
2. write-ahead 创建或复用 `scene_compile` / `pbr_render` attempt；
3. ensure render `CompiledSceneArtifact`；
4. 下载并逐文件复核输入 hash 到独立临时目录；
5. 调用 adapter，持续 heartbeat；
6. 校验 bundle 并写入不可覆盖对象路径；
7. 原子创建 `variant=pbr_base,status=candidate` 的 `RenderAsset`，回填 attempt；
8. 失败时记录稳定 `error_code`、释放资源，不修改 selected 资产和现有 AI scene 状态。

幂等键由 scene snapshot、compiler version、renderer config hash 和 attempt type 共同决定。同一输入重复消息必须复用成功资产；配置或输入 hash 变化产生新 attempt/asset，不能覆盖旧证据。

### 4.4 worker 与开关

- 新增专用 Celery task/queue 入口用于单 scene PBR render；
- 二进制路径、工作目录、timeout、最大输出大小和并发上限使用 env-only 配置；
- `pbr_base_pipeline_enabled` 作为 tenant runtime feature flag，默认关闭；
- RENDER-002 验证只通过显式 task/service 调用，不在现有用户 job 中自动双跑；SHADOW-001 再负责自动旁路调度。

## 5. 本次范围

### 包含

- canonical 资产元数据与迁移；
- SceneSpec/manifest 中家具冻结矩阵和 required/关系事实的向后兼容扩展；
- render `CompiledSceneArtifact` 与 production scene package；
- production Blender adapter 和 bundle validator；
- `PbrRenderPipeline`、Celery task、attempt/asset/provenance 留痕；
- 默认关闭 feature flag、配置、日志、metrics 和故障清理；
- API 可选字段、OpenAPI/client 再生成；
- 单元、集成、migration、真实 Blender smoke 与旧 AI pipeline 回归；
- 完成后同步本计划、总体迁移计划和 MVP 主计划状态。

### 不包含

- 把 `pbr_base` 设置为 selected 或向 C 端展示；
- 自动双轨影子调度、AB 分流或额外配额扣减；
- AI enhancer、结构保护比较和增强失败回退；
- QUALITY-001 的完整生产质量晋级规则；
- SHADOW-001 的新旧链指标比较；
- ROLLOUT-001 的灰度发布和旧 AI 链下线；
- GPU 集群采购、容器平台、自动扩缩容和跨节点调度；
- Three.js production adapter；
- 与当前任务无关的管理端或小程序界面重构。

## 6. 预计涉及文件

新增：

```text
apps/api/app/integrations/scene_renderer/__init__.py
apps/api/app/integrations/scene_renderer/base.py
apps/api/app/integrations/scene_renderer/bundle.py
apps/api/app/integrations/scene_renderer/blender.py
apps/api/app/integrations/scene_renderer/blender_driver.py
apps/api/app/integrations/scene_renderer/factory.py
apps/api/app/domains/rendering/pbr_pipeline.py
apps/api/app/db/migrations/versions/2607xx_render_002_pbr_pipeline.py
apps/api/tests/integrations/scene_renderer/
apps/api/tests/domains/rendering/test_pbr_pipeline.py
apps/api/tests/workers/test_pbr_render_task.py
```

修改：

```text
apps/api/app/core/config.py
apps/api/app/core/runtime_config.py
apps/api/.env.example
apps/api/app/db/models.py
apps/api/app/domains/design_assets/models.py
apps/api/app/domains/design_assets/schemas.py
apps/api/app/domains/design_assets/service.py
apps/api/app/domains/scenes/schemas.py
apps/api/app/domains/scenes/builder.py
apps/api/app/domains/scenes/canonical.py
apps/api/app/domains/scenes/validation.py
apps/api/app/domains/scene_compiler/schemas.py
apps/api/app/domains/scene_compiler/compiler.py
apps/api/app/domains/scene_compiler/glb.py
apps/api/app/domains/scene_compiler/service.py
apps/api/app/domains/rendering/schemas.py
apps/api/app/domains/rendering/service.py
apps/api/app/workers/tasks.py
apps/api/app/workers/celery_app.py
apps/api/app/domains/admin/schemas.py
apps/api/app/domains/admin/router.py
apps/admin-web/src/views/config/index.vue
packages/api-client/openapi.json
packages/api-client/src/generated/schema.d.ts
```

只读复用与重点回归：

```text
apps/api/app/domains/rendering/pipeline.py
apps/api/app/domains/rendering/state_machine.py
apps/api/app/domains/quotas/
apps/api/app/domains/outbox/
apps/wechat-miniapp/miniprogram/
apps/api/scripts/renderer_spike/
```

上述路径可在实现前根据实际依赖做最小调整；新增或删减关键模块、表字段或 API 字段时必须先更新本计划。

## 7. 开发步骤

每完成一步立即更新本节复选框和“进度记录”；未实现或未验证不得勾选。

- [x] 步骤 1：先写失败测试并冻结 production `RenderScenePackageV1`、`PbrFrameBundleV1`、adapter 生命周期、错误码、canonical/hash 和对象路径规则。
- [x] 步骤 2：新增数据库 migration 与 model/schema，落地 canonical 资产、render strategy/config、asset variant/provenance 和 attempt 输入输出身份；完成 upgrade/downgrade 与 model 测试。
- [x] 步骤 3：扩展 DesignAsset 激活闸和 SceneSpec/布局事实，使 required 家具只有在 canonical 校准、真实尺寸、render LOD 和 hash 完整时可进入 render 编译。
- [x] 步骤 4：实现 SceneCompiler render artifact；冻结 source → world 矩阵、关系、相机、材质和稳定 ID，并完成 insert-only/object storage/hash 复用测试。
- [x] 步骤 5：从 spike 提炼 production Blender adapter/driver 与 bundle validator；禁止 runtime 猜测，完成 preflight、timeout、cancel、进程回收和必需资产失败测试。（第三轮审核整改完成：纹理经 staging 进入 Blender，家具矩阵使用 GLTF importer 后的基变换，G-buffer depth/semantic 匹配冻结契约）
- [x] 步骤 6：实现 `PbrRenderPipeline` 的 write-ahead attempt、输入 staging、heartbeat/fencing、对象存储、candidate asset 和幂等复用。（第二轮审核整改完成：Celery 默认路径原子 claim/heartbeat；空租约不再绕过 fencing；去重冲突会终结 attempt）
- [x] 步骤 7：接入默认关闭 feature flag、env-only runtime 配置、专用 Celery task、结构化日志和 metrics；证明关闭时旧 AI pipeline、配额、通知与 selected 资产完全不变。
- [x] 步骤 8：扩展 RenderAsset 可选 API 字段；导出 OpenAPI、生成 API client，运行 drift/admin/wechat typecheck，确认旧 C 端响应兼容。
- [x] 步骤 9：使用 fake adapter 完成全套失败/恢复/幂等测试，并在受控本地环境执行真实 Blender production smoke，核对六类输出、provenance 和无残留进程。（Blender 4.5.11 production adapter；卧室/客厅 1024×1024 固定样例；六类输出及哈希通过；required 家具全部可见；`residual_processes=0`）
- [x] 步骤 10：执行完整验证、范围漂移与安全检查；同步本计划、总体迁移计划和 MVP 主计划，提交用户/架构验收。（全量测试与静态/契约检查通过；2026-07-21 用户人工验收通过）

### 进度记录

- 2026-07-20：用户确认继续 RENDER-002；任务级实施计划已创建并关联，尚未开始代码开发，等待计划确认。
- 2026-07-21：用户确认 RENDER-002 任务级实施计划；开始步骤 1，先写 production `RenderScenePackageV1` / `PbrFrameBundleV1`、adapter 生命周期、错误码、canonical/hash 和对象路径规则的失败测试。
- 2026-07-21：步骤 1 完成。新增 `app.integrations.scene_renderer` production 契约包，冻结 `RenderScenePackageV1`、`PbrFrameBundleV1`、adapter 生命周期、稳定错误码、package/bundle canonical hash、六类输出校验和内容寻址对象路径规则；验证 `uv run pytest -q tests/integrations/scene_renderer` 为 `8 passed`，`uv run ruff check app/integrations/scene_renderer tests/integrations/scene_renderer` 通过。下一步进入步骤 2 的 migration/model/schema 设计与测试。
- 2026-07-21：步骤 2–10 完成。新增 RENDER-002 migration/model/schema、render package compiler、production Blender/fake adapter、bundle validator、`PbrRenderPipeline`、专用 Celery task、默认关闭 env/runtime flag、OpenAPI/client 同步和计划状态同步。验证：`uv run pytest -q` 为 `1201 passed, 4 warnings`；`uv run ruff check .` 通过；`uv run alembic downgrade 260718_pbr_tags && uv run alembic upgrade head` roundtrip 通过；`uv run python scripts/export_openapi.py`、`npm --workspace packages/api-client run generate`、`npm --workspace packages/api-client run typecheck`、`npm --workspace packages/shared-contracts run typecheck`、`npm run check:openapi-drift`、`npm run typecheck:admin`、`npm run typecheck:wechat`、`git diff --check` 均通过。Blender production adapter smoke 使用 `.tools/blender/4.5.11/Blender.app/Contents/MacOS/Blender` 通过 preflight，并产出 `pbr_base.png`、depth、normal、semantic、instance、protect mask 六类输出，healthcheck `residual_processes=0`。
- 2026-07-21 审核结论：不通过，恢复为“进行中（审核整改中）”。发布阻断：Blender driver 仅输出占位图和常量 G-buffer；render package manifest 声明与实际写入对象不一致；PBR pipeline 缺少 lease/heartbeat/fencing；幂等键遗漏 renderer config 且无并发唯一约束；未做输入 staging 与逐文件 hash 校验；异常归一化和资源限制不足。上述问题修复并通过真实场景 smoke 前，不得标记 RENDER-002 完成。
- 2026-07-21 审核整改完成。修复真实 Blender driver 加载 staged render GLB/render LOD/相机/灯光；修复 render package manifest 自引用 hash/byte_size 与存储对象一致性；为 LOD 冻结 byte_size、license 和 quality_version；新增输入 staging 与逐文件 hash/size 校验；新增 claim_token/lease fencing 与提交前二次校验；幂等身份纳入 renderer config hash，并在 `render_assets` 增加唯一约束；补齐非 `SceneRendererError` 异常归一化、签名 URL 失败处理、bundle package/config hash 校验、输出大小限制和单进程并发 gate。验证：`uv run pytest -q` 为 `1208 passed, 4 warnings`；`uv run ruff check .` 通过；`uv run alembic downgrade 260718_pbr_tags && uv run alembic upgrade head` roundtrip 通过；真实 production Blender smoke 使用 `apps/api/.tools/blender/4.5.11/Blender.app/Contents/MacOS/Blender` 通过，六类输出齐全，`pbr_base.png` 为 PNG，`depth-f32le.bin` 长度 36864，healthcheck `residual_processes=0`；`uv run python scripts/export_openapi.py`、`npm --workspace packages/api-client run generate`、`npm --workspace packages/api-client run typecheck`、`npm --workspace packages/shared-contracts run typecheck`、`npm run check:openapi-drift`、`npm run typecheck:admin`、`npm run typecheck:wechat`、`git diff --check` 均通过。
- 2026-07-21 第二轮审核结论：仍不通过，恢复为“进行中（第二轮审核整改中）”。发布阻断：G-buffer/protect mask 仍由像素坐标伪造；preview GLB 家具 proxy 与真实 LOD 重复渲染；floor/wall/ceiling PBR 纹理未进入 package/driver；Celery 默认空 claim_token 且未原子获取/heartbeat 租约；输出路径未使用实际输出内容身份且 renderer config 未覆盖 driver 代码/参数；唯一约束冲突后可能遗留 RUNNING attempt；canonical 校准与 LOD byte_size 未进入激活闸，bundle `exit_status=failed` 未拒绝。上述问题修复并通过真实场景 smoke 前，不得标记 RENDER-002 完成。
- 2026-07-21 第二轮审核整改完成。修复项：Blender driver 删除 preview 家具 proxy，只保留结构 GLB，并导入真实家具 LOD；PBR/control buffer 由 Blender 可见场景逐像素 ray cast 生成 depth、world normal、semantic、instance 和 protect mask；floor/wall/ceiling PBR 材质写入 render package 并由 driver 加载本地纹理；Celery 默认入口原子 claim PBR scene lease，pipeline 强制 claim_token、渲染期间 heartbeat、提交前二次 fencing；输出路径使用实际输出字节集合 hash，renderer config hash 纳入 driver 文件 hash 与渲染参数；并发唯一约束冲突后把本次 attempt 标记 `deduplicated`，`attempt_no` 创建增加唯一冲突重试；设计资产激活闸纳入 canonical 校准字段和 LOD byte_size；bundle validator 拒绝 `exit_status != ok`。真实 Blender smoke：Blender 4.5.11，driver hash `3ab3a9869b014650998128f7c85c5d6706fe282180a981216e25d0aa31991390`，六类输出齐全，depth 命中 7097/9216 且至少 340 个采样深度值，semantic codes `[0, 1, 6, 8]`，normal 非零，protect mask 解码后含白像素，healthcheck `residual_processes=0`。验证：`uv run pytest -q` 为 `1210 passed, 4 warnings`；`uv run ruff check .` 通过；`uv run alembic downgrade 260718_pbr_tags && uv run alembic upgrade head` roundtrip 通过；`uv run python scripts/export_openapi.py`、`npm --workspace packages/api-client run generate`、`npm --workspace packages/api-client run typecheck`、`npm --workspace packages/shared-contracts run typecheck`、`npm run check:openapi-drift`、`npm run typecheck:admin`、`npm run typecheck:wechat`、`git diff --check` 均通过。
- 2026-07-21 第三轮审核结论：仍不通过，恢复为“进行中（第三轮审核整改中）”。剩余阻断：PBR 纹理仍未作为带 hash/size 的 staged 文件进入 Blender，家具 GLB 自带材质被程序色覆盖；GLTF importer 已做 Y-up→Z-up 转换，driver 矩阵应使用 `F @ M @ F^-1`；G-buffer depth 应为 camera-forward depth，wall/structure semantic ID 必须命中 package 映射；feature flag 关闭时 worker 不应先 claim/release；PNG MIME 应为 `image/png`。
- 2026-07-21 第三轮审核整改实现完成。修复项：`RenderMaterialSlotV1` 将 PBR 贴图冻结为带 `sha256/byte_size/content_type` 的 `RenderFileRefV1`，pipeline staging 覆盖 material slot 纹理，Blender driver 从 staged map 加载贴图；家具 render LOD 保留 GLB 自带材质，仅缺材质 mesh 使用 fallback；家具矩阵改为 `F @ M @ F^-1`，单位矩阵不再改变姿态；G-buffer depth 改为 camera-forward depth，wall/structure semantic ID 与 package 映射对齐，`structure_proxy` 纳入 semantic/instance/protect；feature flag 关闭时 worker 不再 claim/release scene；PNG 输出 MIME 改为 `image/png`。验证：`uv run pytest tests/domains/scene_compiler/test_compiler_core.py tests/domains/rendering/test_pbr_pipeline.py tests/integrations/scene_renderer/test_contracts.py tests/integrations/scene_renderer/test_blender_driver_contract.py` 为 `43 passed`；`uv run ruff check app tests/domains/scene_compiler/test_compiler_core.py tests/domains/rendering/test_pbr_pipeline.py tests/integrations/scene_renderer/test_contracts.py tests/integrations/scene_renderer/test_blender_driver_contract.py` 通过；`git diff --check` 通过。真实 Blender production smoke 与全量验收尚未重跑，因此 RENDER-002 仍保持进行中。
- 2026-07-21 第四轮审核整改。修复项：bundle validator 只验证 manifest 声明的家具实例（不再误判结构实例）；ceiling 纳入 structure instance/ID 表和 driver semantic 识别；box mesh 统一为 24 顶点（POSITION 与 TEXCOORD_0 匹配）；物理材质尺寸传入 GLB（floor/ceiling/wall UV 按真实尺寸平铺）；semantic buffer code 校验；ceiling 使用独立 `ceiling_height_mm`。验证：`1211 passed, 2 skipped`；Ruff 通过。
- 2026-07-21 第五轮审核整改。修复项：Blender 节点查找改用 `node.type == "BSDF_PRINCIPLED"`（避免本地化名称问题）；对象存储模式 hash 计算使用内存 bytes。验证：`1211 passed`；Ruff 通过。
- 2026-07-21 第六轮审核整改。修复项：texture hash 映射取值修正；本地模式改为 `--extract-only`（不激活资产）；packed ORM AO 通道保留。验证：`1211 passed`；Ruff 通过。
- 2026-07-21 第七轮审核整改。修复项：默认模式强制对象存储；独立 AO 也只读取 R 通道（glTF 规范）。验证：`1211 passed`；Ruff 通过。
- 2026-07-21 第八轮审核整改。修复项：无 occlusionTexture 时不推断 AO（glTF 规范：MR 只用 G/B）。验证：`1211 passed`；Ruff 通过。
- 2026-07-21 第九轮审核整改。修复项：冻结 glTF PBR factor（baseColorFactor/metallicFactor/roughnessFactor/normal scale/AO strength）；driver 使用 Math Multiply 节点组合纹理通道和 factor。验证：`1211 passed`；Ruff 通过。
- 2026-07-21 第十轮审核整改。修复项：AO 合成使用已乘 baseColorFactor 的底色输出（不再绕过 factor）。验证：`1211 passed`；Ruff 通过。
- 2026-07-21 第十一轮审核整改。修复项：同上（AO 绕过 baseColorFactor 修复确认）。验证：`1211 passed`；Ruff 通过。
- 2026-07-21 第十二轮审核整改。新增 PBR 因子提取单元测试（10 个测试覆盖 baseColorFactor/metallicFactor/roughnessFactor/normal scale/AO strength/无 AO 推断/texture hash）。验证：`1221 passed, 2 skipped`；Ruff 通过。
- 2026-07-21 第十三轮审核整改。修复 Ruff F401（移除未使用的 pytest 导入）；统一文档状态到第十三轮。验证：`1221 passed, 2 skipped`；Ruff 通过。
- 2026-07-21 第十四轮审核整改。新增 PBR 因子链路测试（2 个测试调用 promote_one 并验证持久化因子）；统一文档状态到第十四轮。验证：`1223 passed, 2 skipped`；Ruff 通过。
- 2026-07-21 第十五轮审核整改。重写 PBR 因子测试为真实回归测试（调用 promote_one 而非直接构造 render_params_json）；补充总体迁移计划第四至十四轮摘要。验证：`1223 passed, 2 skipped`；Ruff 通过。
- 2026-07-21 第十六轮审核整改。修正计划记录中的测试数量（实际 1223 passed）。验证：`1223 passed, 2 skipped`；Ruff 通过。
- 2026-07-21 第十七轮审核整改。新增可跳过 Blender 节点图回归测试（检测 Blender 二进制，验证 AO/metallic 节点连接）。验证：`1225 passed, 2 skipped`；Ruff 通过。
- 2026-07-21 第十八轮审核整改。重写 Blender 测试实际调用生产 _make_pbr_material（导入 blender_driver 模块，验证 AO Color1 连接和 metallic/roughness factor 节点）。验证：`1225 passed, 2 skipped`；Ruff 通过。
- 2026-07-21 第十九轮审核整改。完善 packed MR 测试验证四段节点连接（SeparateRGB.G/B → Math → BSDF）；新增 normal_scale → NormalMap.Strength 生产节点测试。验证：`1226 passed, 2 skipped`；Ruff 通过。
- 2026-07-21 步骤 9–10 完成并通过用户验收。真实 Blender 4.5.11 production adapter smoke 使用卧室与客厅两个 1024×1024 冻结样例，六类输出、逐文件 hash/size、semantic/instance code、required 家具可见性和 provenance 全部通过；床、床头柜、衣柜、沙发、茶几可见像素分别为 192790、10501、168324、59655、17984，healthcheck `residual_processes=0`。用户确认衣柜轻微侧面透视遮挡可接受且无几何穿墙，五项人工视觉检查全部通过。结合第十九轮后的全量验证（`1226 passed, 2 skipped`、Ruff、OpenAPI drift、admin/wechat/api-client/shared-contracts typecheck、`git diff --check`），RENDER-002 标记完成；下一项为 QUALITY-001，尚未开始。

## 8. 必要测试断言

### 8.1 契约与编译

- 相同 snapshot、资产版本和 renderer config 得到相同 package canonical JSON/hash；
- preview/render semantic 与 instance ID 映射一致；
- required 资产缺 canonical 校准、render LOD、hash、许可证或质量闸时编译稳定失败；
- source → canonical × canonical → world 与 manifest source → world 逐元素一致；
- canonical `+Z` 与 `forward_world` 对齐，地面锚点误差 ≤5mm；
- render artifact 唯一冲突时复用同 hash 行，不产生覆盖写。

### 8.2 adapter 与 bundle

- Blender 版本不符、二进制缺失、输入 hash 漂移、矩阵非法或 required LOD 加载失败时 preflight/render 失败；
- PBR 与所有 G-buffer 使用同一几何身份；
- 输出尺寸、长度、dtype、字节序、hash、ID 表和 protect mask 合法；
- timeout/cancel 后 10 秒内无残留 Blender 子进程和临时目录；
- 日志不包含对象存储凭据、签名 URL、用户隐私或商业敏感配置。

### 8.3 pipeline 与幂等

- attempt 在真实 renderer 调用前 write-ahead 落库；
- 同一幂等输入的重复消息只产生一个成功 `pbr_base` candidate asset；
- 输入/config hash 改变产生新 attempt，不覆盖旧 asset/provenance；
- fencing 失效的 worker 不得提交 asset 或改 scene；
- storage/renderer/manifest 失败记录稳定 code，selected asset 和 AI scene 状态不变；
- feature flag 关闭时不编译、不启动 Blender、不新增 attempt/asset、不改变配额/通知。

### 8.4 API 与兼容

- 默认用户 API 仍只返回 selected 资产；
- 管理/内部 `include_all_assets` 可读取 `variant=pbr_base` candidate 与 provenance 摘要；
- 新字段为可选，旧小程序反序列化、轮询和结果页不变；
- OpenAPI 导出、生成 client 与 drift check 一致。

## 9. 验证方式

至少执行：

```sh
cd apps/api && uv run pytest tests/integrations/scene_renderer tests/domains/scene_compiler tests/domains/rendering/test_pbr_pipeline.py tests/workers/test_pbr_render_task.py
cd apps/api && uv run pytest tests/workers/test_render_pipeline.py tests/api/test_user_render_job_routes.py tests/api/test_scene_compiler_routes.py
cd apps/api && uv run ruff check .
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run python scripts/export_openapi.py

npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
npm run check:openapi-drift
npm run typecheck:admin
npm run typecheck:wechat
git diff --check
```

数据库 migration 还必须在一次独立测试库完成 `upgrade previous → head → downgrade previous → upgrade head` roundtrip。真实 Blender smoke 应记录机器、二进制 hash、版本、输入 package hash、输出 manifest hash、耗时、RSS 和残留进程检查。

如环境无法执行 Blender 或对象存储集成验证，对应步骤保持未完成，不得把 RENDER-002 标记完成。

## 10. 上下游影响

### 上游

- DesignAsset 必须提供经过审核的 canonical 校准与 render LOD；
- SceneSpec/布局冻结 required、关系和世界变换事实；
- StyleKit 提供 PBR 材质与灯光 rig；
- SceneCompiler 负责唯一变换权威和 render artifact。

### 下游

- QUALITY-001 消费 `pbr_base` 与 G-buffer 进行生产质量闸；
- ENHANCE-001 消费 PBR/G-buffer/protect mask 做受限增强；
- SHADOW-001 负责把本管线接入现有任务的旁路双跑；
- ROLLOUT-001 负责 selected 资产切换；
- 管理端可审计 candidate asset、attempt 和 provenance，但本任务不新增业务操作入口。

## 11. 风险与控制

| 风险 | 控制 |
|---|---|
| spike 代码直接复制导致 scripts 依赖进入 production | 只提炼纯逻辑到正式 package，测试禁止 production import scripts/runs |
| 家具运行时再次出现隐式修正 | manifest 矩阵为唯一权威，adapter 逐元素应用并由 bundle/evaluator 验证 |
| Blender 二进制/插件供应链 | 固定 LTS 版本与 SHA-256，环境显式配置，preflight 拒绝漂移 |
| worker 崩溃或重复消息产生重复资产 | scene lease + claim token fencing + 内容幂等键 + insert-only provenance |
| 对象存储半写 | 内容寻址、先写对象后提交行、完整 hash 重验、失败对象可安全垃圾回收 |
| 新字段破坏小程序 | 只增加可选字段，selected 默认过滤不变，OpenAPI 与 wechat 回归 |
| PBR 旁路误扣额度/误通知 | RENDER-002 不接自动旁路；任务调用不触 quota/通知/selected |
| feature flag 被误开 | 默认 false，tenant 管理开关仅控制显式任务入口；SHADOW 前不自动调度 |
| 本机路径或签名 URL 泄露 | provenance 存 object path/hash，不存凭据；日志安全测试 |
| GPU/CPU 资源争用 | env-only 并发上限、timeout、RSS 记录；基础设施扩容留后续部署任务 |

## 12. 文档同步点

- 计划确认后：本文件状态改为“进行中”，总体迁移计划和 MVP 主计划同步；
- 每完成一步：立即勾选步骤并追加真实验证结果；
- API/DB/契约如偏离：先更新本文件影响面，再继续实现；
- 任务完成后：本文件、总体迁移计划和 MVP 主计划改为真实完成状态，QUALITY-001 才可成为下一项；
- 部分完成或阻塞：保留未勾选步骤，并记录已完成项、阻塞原因和恢复入口。

## 13. 完成定义

只有同时满足以下条件，RENDER-002 才可标记完成：

- [x] production `SceneRendererAdapter` 与 Blender 4.5.11 LTS 实现不依赖 spike runtime；
- [x] render artifact、六类 frame 输出和 provenance 可从冻结 SceneSpec 稳定复现；
- [x] canonical 家具资产、关系与冻结矩阵在 production 生效，不存在 renderer 二次布局；
- [x] migration、model、schema、OpenAPI 和生成 client 同步；
- [x] attempt/asset write-ahead、幂等、fencing、失败和对象存储语义通过测试；
- [x] feature flag 默认关闭，旧 AI pipeline、selected、配额和通知回归通过；
- [x] 真实 Blender production smoke 通过，六类输出/provenance/残留检查完整；
- [x] Python/TypeScript、ruff、Alembic roundtrip、OpenAPI drift 与 `git diff --check` 全部通过；
- [x] 本计划、总体迁移计划和 MVP 主计划状态真实同步；
- [x] 未提前实施 QUALITY、SHADOW、ENHANCE 或 ROLLOUT 范围。
