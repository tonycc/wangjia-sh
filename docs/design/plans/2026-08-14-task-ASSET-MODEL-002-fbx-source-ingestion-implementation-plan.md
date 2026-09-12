# ASSET-MODEL-002 FBX/OBJ 源文件直传与加工任务plans

状态: 已完成（2026-08-14）

对应规格:

- [设计模型自动派生优化设计](../specs/2026-08-14-design-model-derivation-optimization-design.md)

前置任务:

- [ASSET-MODEL-001 派生产物配置契约](./2026-08-14-task-ASSET-MODEL-001-artifact-profile-contract-implementation-plan.md)（已完成）

## 1. 任务目标

完成设计模型自动派生优化的 M1：管理端只选择一个 Binary FBX、一个独立 OBJ，或包含一个
FBX/OBJ 主模型及其本地 MTL/贴图依赖的 ZIP，
通过短时预签名 PUT 直接上传到生产 COS / 本地 S3 兼容对象存储；后端完成接口流式复核
对象大小、真实 SHA-256、文件签名与 ZIP 安全规则，登记不可变源文件并幂等创建 `queued`
派生任务。

本任务建立 Artifact、DerivationJob 和 ValidationReport 数据基础，但不实现实际模型转换；
`queued` 任务由后续 M2 Worker 消费。

## 2. 涉及文件或模块

- `apps/../development/api-integration/app/core/storage.py`、`storage_s3.py`：预签名 PUT、HEAD、对象复制和暂存清理。
- `apps/../development/api-integration/app/domains/design_assets/`：源文件校验、上传意图、加工任务、Artifact 与报告模型/API。
- `apps/../development/api-integration/app/db/migrations/versions/260814_design_model_ingestion.py`：数据库迁移。
- `apps/../development/api-integration/tests/core/`、`tests/domains/design_assets/`、`tests/../development/api-integration/`：存储、校验、幂等和路由测试。
- `apps/admin-web/src/../development/api-integration/client.ts`、`views/design-assets/`：单文件上传和任务状态展示。
- `packages/api-client/`：OpenAPI 导出与生成类型。
- 规格索引和 MVP 主plans。

## 3. 数据与接口决策

新增数据结构：

- `design_asset_source_upload_intents`：一次性上传意图、暂存对象键、约束、过期和完成状态。
- `design_asset_derivation_jobs`：源哈希 + profile hash 唯一的版本级加工任务。
- `design_asset_artifacts`：M2 生成的不可变用途产物及指标。
- `design_asset_validation_reports`：版本/Artifact 自动检查事实与稳定问题列表。

版本记录补充源文件名、源格式和 MIME；现有 `source_object_path/source_content_hash/source_byte_size`
继续作为权威源对象元数据。

新增 API：

```http
POST /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}/source-upload-intents
POST /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}/source-upload-completions
GET  /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}/derivation-jobs
```

上传意图绑定租户、资产、草稿版本、文件名、MIME、字节数和幂等键；对象先进入唯一暂存键。
完成接口不信任浏览器哈希，必须从对象存储流式重算 SHA-256，校验后复制到内容哈希不可变键，
再删除精确暂存对象。短时 URL 和存储凭证不写数据库。

## 4. 开发步骤

- [x] 复核 M0 契约、现有 S3 Storage、设计资产 API、管理端三文件上传和 Alembic head。
- [x] 冻结 M1 数据模型、上传协议、流式校验、幂等和暂存对象处理边界。
- [x] 扩展 S3 兼容 Storage，支持预签名 PUT、HEAD、复制和精确删除，并增加核心测试。
- [x] 新增上传意图、Artifact、DerivationJob、ValidationReport models 与 Alembic migration。
- [x] 实现 FBX/OBJ/ZIP 源文件安全校验、上传意图、完成复核和任务幂等创建服务。
- [x] 暴露上传与任务查询 API，扩展资产详情的源文件和派生状态响应。
- [x] 管理端新建/详情切换为单个 FBX/OBJ/ZIP 直传，移除正常流程的三个交付文件选择器。
- [x] 导出 OpenAPI、生成 API client，并运行迁移、后端、管理端和契约验证。
- [x] 同步主计划、本计划状态、验证记录及 M2 前置条件。

## 5. 验证方式

```sh
cd apps/api && uv run pytest tests/core/test_storage.py tests/domains/design_assets tests/../development/api-integration/test_design_asset_operations_routes.py
cd apps/api && uv run ruff check app/core/storage.py app/core/storage_s3.py app/domains/design_assets tests/core/test_storage.py tests/domains/design_assets tests/../development/api-integration/test_design_asset_operations_routes.py
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm run check:openapi-drift
npm --workspace packages/api-client run typecheck
npm run typecheck:admin
npm --workspace apps/admin-web run lint
npm --workspace apps/admin-web run validate:ui
git diff --check
```

## 6. 上下游与兼容性

- M2 Worker 只消费 `queued` DerivationJob 和 M0 profile，不在本任务创建伪 Artifact。
- 旧 `DesignAssetLod` 和旧上传 API 暂保留为历史兼容面，但管理端正常入口不再使用；其删除与
  历史版本迁移放在 M2/M3 切换任务。
- 完成 M1 后，新建资产会停留在“源文件已入库、等待自动派生”，不能通过质量发布闸。
- 小程序独立仓库本任务无变更；小程序 manifest 与双 LOD 加载属于 M3。
- 生产 COS 通过现有 S3 兼容配置接入；领域代码不硬编码腾讯云密钥、Bucket 或域名。
- 浏览器直传要求 COS Bucket CORS 仅允许可信管理端 Origin、`PUT`、`Content-Type` 和
  `x-amz-meta-upload-intent-id`；本地启动脚本已为本地 MinIO 按 API CORS 白名单配置该规则，
  真实 COS 规则由部署环境在上线前配置并验收。

## 7. 完成与验证记录

完成内容：

- 管理端正常流程只选择一个 FBX/OBJ/ZIP；浏览器使用 15 分钟预签名 PUT 直传对象存储，文件字节
  不经过 FastAPI。
- 完成接口执行 HEAD、上传意图元数据、MIME、大小、流式 SHA-256、Binary FBX/OBJ 结构和
  ZIP 路径、主模型数量、依赖、压缩比及解压总量检查，再复制到内容哈希不可变对象键。
- 同文件重试复用有效意图；换文件会使旧意图失效；完成请求、源登记和 DerivationJob 创建
  均保持幂等，并通过版本行锁收敛同版本并发。
- 新增四张 M1 基础表和版本源元数据；源入库后只创建真实 `queued` 任务，不伪造 Artifact。
- 管理端列表和详情区分源模型、派生状态、`catalog_ready`、`mobile_ready`、`ai_ready`；旧
  `plan_2d/preview/render` 仅保留只读历史展示。

验证结果（2026-08-14）：

- 定向后端测试：`30 passed`；后端全量测试：`2279 passed`。
- `cd apps/api && uv run ruff check .`：通过。
- `cd apps/api && uv run alembic upgrade head`：成功升级至 `260814_design_model_ingestion`；
  只读 schema 复核确认四张新表和三个版本源字段均已落库。
- OpenAPI 导出、`packages/api-client` 生成、OpenAPI 漂移检查、API client 与
  `shared-contracts` typecheck：通过。
- 管理端全量测试：`124 passed`；typecheck、ESLint、UI 契约和生产构建：通过。
- `bash -n scripts/start-local.sh` 与 `git diff --check`：通过。
- 额外执行的仓库级 `alembic check` 仍报告任务开始前已存在的家具布局索引、酷家乐外键和
  渲染表字段漂移；输出未包含本任务新增表或字段。该既有漂移不在 ASSET-MODEL-002 范围内。

OBJ 增量验证（2026-08-15）：上传准入和完成复核已扩展至独立 OBJ 与 OBJ 依赖 ZIP，定向及
相关设计资产/Worker/部署回归共 `67 passed`；OpenAPI/client、管理端上传入口和当前规格已同步。

M2 前置条件已满足。下一阶段需要单独创建任务级计划，由转换 Worker 消费 `queued`
DerivationJob，真实生成、校验并上传 `canonical`、`plan_2d`、`preview_lod1`、
`preview_lod2`、`ai_control` 和 `appearance_ref`；在 M2 完成前，任务保持排队是预期行为。
