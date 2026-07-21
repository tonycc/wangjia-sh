# ASSET-001 设计资产与 PBR 材质领域骨架实施计划

- 日期：2026-07-18
- 任务编号：ASSET-001
- 任务名称：设计资产与 PBR 材质领域骨架
- 状态：已完成
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 前置任务：[SCENE-001 SceneSpecV1 契约与影子 Builder](2026-07-18-task-scene-001-scenespec-v1-shadow-builder-implementation-plan.md)
- 关联任务：[SCENE-002 SceneSpecSnapshot 持久化与渲染场景冻结绑定](2026-07-18-task-scene-002-scenespec-snapshot-binding-implementation-plan.md)

## 1. 任务目标

建立与现有 `RenderAsset`、供应链 `MaterialSku` 解耦的设计资产目录骨架，为后续 StyleKit、SceneCompiler 和 PBR 渲染器提供稳定的资产身份、版本、LOD、许可证和质量状态。

本任务只建立后端领域模型、内部服务、迁移与种子数据，不让当前 SceneSpec 自动解析资产，不切换微信小程序或 worker 的消费路径，不新增对外管理 API。

## 2. 架构决议（摘要）

- 四表拆分：`DesignAsset` / `DesignAssetLod` / `PbrMaterialAsset` / `MaterialAssetBinding`
- 种子仅 draft/unverified/pending；不下载 COS；不伪造尺寸/hash/许可证
- `MaterialAssetBinding` 只连接 PBR↔SKU
- 稳定 seed ID 含 `tenant_id`
- 处理任何 existing 记录前先校验 seed 身份（registry/ID/URI/kind/version）；不匹配则跳过并报告（含未删除的手工同 code 行），不得挂 COS preview LOD
- 软删除仅恢复仍为 draft/unverified/pending 的 seed 行；已晋升（如 active）的 seed 行不碰 LOD，避免复活人工删除的 preview 绕过下架
- PBR 与 DesignAsset 均要求非空 `content_version`
- 激活仅允许 `draft|active`；blocked/retired 禁止
- content hash / texture_set_hash 必须为 64 位 SHA-256 hex；LOD uri 非空
- 激活闸与 resolver 共用 `integrity.py`（尺寸、许可证来源、LOD、PBR 物理尺寸等）

## 3. 计划涉及文件

```text
apps/api/app/domains/design_assets/
apps/api/app/db/migrations/versions/260718_design_asset_catalog.py
apps/api/scripts/seed_design_assets.py
apps/api/tests/domains/design_assets/
apps/api/app/db/models.py
apps/api/tests/db/test_models.py
```

## 4. 开发步骤

- [x] 步骤 1：失败测试冻结表/约束/metadata 要求
- [x] 步骤 2：models + Alembic（`down_revision = 260718_scene_spec`）
- [x] 步骤 3：catalog service（租户隔离、激活闸、绑定）
- [x] 步骤 4：11 GLB draft seed + CLI
- [x] 步骤 5：幂等、软删除恢复、跨租户、非法激活、resolver LOD 测试
- [x] 步骤 6：确认未改 OpenAPI / 小程序 / worker / SceneSpec
- [x] 步骤 7：pytest、ruff、一次性 DB downgrade/upgrade、OpenAPI drift、`git diff --check`
- [x] 步骤 8：同步计划状态，指定 STYLE-001 为下一项
- [x] 步骤 9：三次审核修复——active 资产不复活软删 preview LOD；未删除手工同 code 跳过并报告；验证计数同步

## 5. 测试与验证

```sh
cd apps/api && .venv/bin/pytest -q \
  tests/domains/design_assets \
  tests/domains/material/test_material_models.py \
  tests/db/test_models.py
# → 62 passed（含三次审核修复：active LOD 不复活、live manual 跳过）

cd apps/api && .venv/bin/ruff check app/domains/design_assets tests/domains/design_assets
# → All checks passed!

# 一次性数据库（非共享开发库）:
# CREATE DATABASE ai_interior_asset001_mig
AI_INTERIOR_DATABASE_URL=postgresql+psycopg://.../ai_interior_asset001_mig \
  uv run alembic upgrade head
AI_INTERIOR_DATABASE_URL=... \
  uv run alembic downgrade 260718_scene_spec
AI_INTERIOR_DATABASE_URL=... \
  uv run alembic upgrade head
# → 通过后 DROP DATABASE

npm run check:openapi-drift  # passed
git diff --check             # passed
```

## 6. 完成定义

- [x] 四表 model 与 migration 一致
- [x] 激活闸拒绝 blocked/retired、非法 hash/空 URI
- [x] resolver 校验当前 LOD 有效性
- [x] 多租户 seed 无主键冲突；仅 draft seed 生命周期可恢复资产/LOD
- [x] 已晋升 seed 资产的软删 preview LOD 不会被 seed 复活
- [x] 未删除的手工同 code 资产不会被 seed 挂 preview LOD（`skipped_non_seed`）
- [x] 一次性 DB downgrade/upgrade 验证通过
- [x] 未修改外部 API、小程序、正式 worker
- [x] 计划状态真实同步（验证 62 passed），下一项 STYLE-001
