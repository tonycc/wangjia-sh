# ASSET-MODEL-001 派生产物配置契约plans

状态: 已完成（2026-08-14）

对应规格:

- [设计模型自动派生优化设计](../specs/2026-08-14-design-model-derivation-optimization-design.md)

## 1. 任务目标

完成设计模型自动派生优化的 M0 基础：将 FBX 源输入、`canonical`、`plan_2d`、
`preview_lod1`、`preview_lod2`、`ai_control` 和 `appearance_ref` 的用途、容量、移动端
可见性与就绪维度固化为版本化、机器可读的后端契约。

本任务只建立后续源直传、转换 Worker 和小程序 manifest 的共同基线，不在尚未存在转换器时
切换当前上传流程，也不将旧 `preview/render` 数据自动解释为新产物。

## 2. 涉及文件或模块

- `apps/../development/api-integration/app/domains/design_assets/`：配置策略、Pydantic 响应和只读 API。
- `apps/../development/api-integration/tests/domains/design_assets/`、`apps/../development/api-integration/tests/../development/api-integration/`：策略和路由测试。
- `packages/api-client/`：OpenAPI 导出和生成类型。
- `docs/design/specs/`：权威优化规格和索引。
- `docs/design/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`：主计划状态。

## 3. 开发步骤

- [x] 盘点旧 `plan_2d/preview/render`、MinIO 主存储和三文件上传与新决策的冲突。
- [x] 编写权威优化规格，冻结 FBX 优先、无 `preview_lod0`、COS 自动入库和小程序双 LOD。
- [x] 新增版本化 Artifact Profile 策略，单点定义格式、大小、三角面、贴图、材质、Draw Call、可见性和就绪维度。
- [x] 新增带 `design_asset:read` 权限的只读配置 API，并保证动态资产 ID 路由不会吞掉静态路径。
- [x] 增加单元与 API 测试，钉住“不存在 `preview_lod0/preview/render`”和各用途硬预算。
- [x] 导出 OpenAPI、重新生成 `packages/api-client`，执行后端、契约和类型验证。
- [x] 将任务状态、验证结果和下一项 M1 前置条件同步回主计划与本计划。

## 4. 验证方式

```sh
cd apps/api && uv run pytest tests/domains/design_assets tests/../development/api-integration/test_design_asset_operations_routes.py
cd apps/api && uv run ruff check app/domains/design_assets tests/domains/design_assets tests/../development/api-integration/test_design_asset_operations_routes.py
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm run check:openapi-drift
npm --workspace packages/api-client run typecheck
git diff --check
```

## 5. 上下游影响

- 上游：M1 的源文件 upload-intent 和加工任务只能引用该 profile version，不能复制阈值。
- 下游：M2 Worker 的派生 manifest、M3 小程序资产清单和 M4 AI 控制 provenance 使用同一 purpose。
- 兼容性：本任务新增只读 API，不删除现有上传接口；旧 purpose 的正式退出在 M2/M3
  产物与交付链切换时处理。
- 独立小程序仓库：本任务不修改 `wangjia-sh-app`，M3 通过新版本 API 契约接入。

## 6. 完成与验证记录

完成内容：

- 新增 `design-model-derivation-v1` 机器契约和稳定 SHA-256。
- 新增 `GET /../development/api-integration/v1/admin/design-assets/derivation-profile`，要求 `design_asset:read` 和
  `render` 模块权限。
- 契约明确只有源 FBX/OBJ/ZIP 可以外部上传；所有 Artifact 均为系统派生且私有存储。
- 契约钉住 `canonical/plan_2d/preview_lod1/preview_lod2/ai_control/appearance_ref`，明确
  排除 `preview_lod0/preview/render`。

验证结果（2026-08-14）：

- `cd apps/api && uv run pytest tests/domains/design_assets tests/../development/api-integration/test_design_asset_operations_routes.py`：`15 passed`。
- `cd apps/api && uv run ruff check app/domains/design_assets tests/domains/design_assets tests/../development/api-integration/test_design_asset_operations_routes.py`：通过。
- `cd apps/api && uv run python scripts/export_openapi.py`：通过。
- `npm --workspace packages/api-client run generate`：通过。
- `npm run check:openapi-drift`：通过。
- `npm --workspace packages/api-client run typecheck`：通过。
- `npm run typecheck:admin`：通过。
- `git diff --check`：通过。

M1 已于 2026-08-14 完成源文件直传、Artifact/DerivationJob 数据结构和管理端单文件上传
流程；下一阶段为 M2 FBX/OBJ 自动派生。
