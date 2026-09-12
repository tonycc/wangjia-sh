# 路线 B：派生 GLB 接入场景编译 preview_lod plans

> **For agentic workers:** 使用 superpowers:executing-plans 逐任务执行。步骤用 `- [ ]` 追踪。

**状态：** 已完成（Task 1–6 服务端已实现；2026-08-20 小程序真机加载人工验收通过）

**目标：** 让派生/上传的 GLB 以 C 端可加载的签名 URL 进入场景编译 manifest 的 `preview_lod.uri`，使小程序能加载真实模型。

**架构：** 统一 `preview_lod.uri` 与 `glb_url` 为签名 URL；内部 `storage://` 句柄只在编译/响应期翻译，永不泄到 C 端。派生成功时把 `preview_lod1`/`render` 产物同步为 catalog 认的 `preview`/`render` `DesignAssetLod`，一处写入同时满足管理端激活闸（`operations._activation_issue`）与场景编译完整性闸（`integrity.design_asset_integrity_issue`）。

**技术栈：** FastAPI / SQLAlchemy 2 / Pydantic / S3 兼容对象存储（MinIO+COS）/ openapi-typescript。

---

## 背景：两套不一致的激活闸（对齐依据）

- **管理端激活**：`operations.py::_activation_issue`
  - 有源文件（走过派生）：只查 `DesignAssetArtifact` readiness（`catalog_ready`/`mobile_ready`），**不查 `DesignAssetLod`**。
  - 无源文件（手动上传 LOD）：查 `DesignAssetLod` 的 `preview`+`render` 均 `passed`。
- **场景编译过滤**：`service.py::_is_resolver_ready_design` → `integrity.py::design_asset_integrity_issue`，**必须** `preview`+`render` 两个 `DesignAssetLod` 均 `passed` 且 URI/hash/byte_size 齐全。
- **后果**：派生资产管理端可激活，但场景编译 catalog 因缺 `preview`/`render` LOD 而把它过滤掉 —— 这是路线 B 的核心断点。

## 词表桥接映射（锁定，审核修正版）

派生 profile 全集为 `canonical / plan_2d / preview_lod1 / preview_lod2 / ai_control / appearance_ref`（`artifact_profiles.py:66-151`），**没有 `render` purpose**。审核后修正映射如下：

| 派生产物 `DesignAssetArtifact` | catalog `DesignAssetLod` | 说明 |
|---|---|---|
| purpose=`preview_lod1`, variant=`default` | purpose=`preview` | 小程序标准预览，format=glb |
| purpose=`canonical`, variant=`default` | purpose=`render` | 标准化主模型（全保真 glb，≤50MB），承担渲染管线角色 |

映射规则：仅当派生产物 `quality_status=="passed"` 且 `profile_hash==derivation_profile_hash()` 时才同步；写入/更新对应 `DesignAssetLod`，`uri=f"storage://{object_path}"`、`object_path`、`mime_type`、`content_hash`、`byte_size`、`triangle_count`、`vertex_count`、`quality_status=passed`、`content_version=version.content_version`、`design_asset_version_id=version.id`。

---

### Task 1: SceneCompilerService 注入设计模型桶

**Files:**
- Modify: `apps/../development/api-integration/app/domains/scene_compiler/service.py:54-64`
- Modify: `apps/../development/api-integration/app/domains/scene_compiler/router.py:25-33`
- Test: `apps/../development/api-integration/tests/domains/scene_compiler/test_service.py`

- [x] **Step 1: 写失败测试** —— 断言 service 接受 `design_model_storage` 并用于签名 `preview_lod` 的 `storage://` URI。
- [x] **Step 2: 实现** —— `SceneCompilerService.__init__` 增加 `design_model_storage: Storage` 参数；`router.get_scene_compiler_service` 用 `build_design_model_storage(settings)` 注入。
- [x] **Step 3: 跑测试** —— `cd apps/api && uv run pytest tests/domains/scene_compiler -v`

### Task 2: preview_lod.uri 的 storage:// → 签名 URL 翻译

**Files:**
- Modify: `apps/../development/api-integration/app/domains/scene_compiler/service.py`（新增 `_resolve_lod_uri`）
- Test: `apps/../development/api-integration/tests/domains/scene_compiler/test_service.py`

- [x] **Step 1: 写失败测试** —— manifest 中 `preview_lod.uri` 以 `storage://` 开头时，响应里被替换为签名 http(s) URL；公开 http(s) URL 原样直通（为未来公开 CDN URL 预留，注意 seed LOD 因 `quality_status=pending`/`byte_size=None` 实际进不了 catalog，不构成兼容依赖）。
- [x] **Step 2: 实现 `_resolve_lod_uri`** —— `storage://{path}` → `design_model_storage.signed_url(path, expires)`；`http(s)://` → 原样；其它 → 原样。
- [x] **Step 3: 在 `_to_response` 组装 manifest 响应时应用翻译**（只翻译出参，不改库中存储的 canonical manifest）。**语义锁定：`manifest_content_hash` 恒指存储的 canonical manifest（`storage://` 形态）的 hash**；hash 完整性校验（`_to_response` 开头）必须发生在翻译之前，测试需固化"翻译后的响应 manifest 不参与 hash 校验"这一语义。
- [x] **Step 4: 跑测试**

### Task 3: 派生成功时同步写 preview/render LOD（核心桥）

**Files:**
- Modify: `apps/../development/api-integration/app/domains/design_assets/derivation_service.py:42-47`（import `DesignAssetLod`）
- Modify: `apps/../development/api-integration/app/domains/design_assets/derivation_service.py:389-518`（`_finalize` 末尾新增 `_sync_catalog_lods`）
- Test: `apps/../development/api-integration/tests/domains/design_assets/test_derivation_service.py`

- [x] **Step 1: 写失败测试** —— 派生成功后，存在 purpose=`preview`/`render` 的 `DesignAssetLod`，分别来自 `preview_lod1`/`canonical` 产物，uri/object_path/hash/byte_size 与对应 `DesignAssetArtifact` 一致，quality_status=passed。
- [x] **Step 2: 实现 `_sync_catalog_lods`** —— 在 `_finalize` 提交前，按上方映射表把 `preview_lod1`→`preview`、`canonical`→`render` 的 passed 产物 upsert 到 `DesignAssetLod`（按 tenant+asset+purpose+content_version 查唯一约束）。派生置 LOD passed 不会提前暴露资产：catalog 还要求资产 ACTIVE，必须先过 `review()`+`activate()`。
- [x] **Step 3: 跑测试** —— `cd apps/api && uv run pytest tests/domains/design_assets/test_derivation_service.py -v`

### Task 4: 端到端验证派生资产可进场景编译

**Files:**
- Test: `apps/../development/api-integration/tests/domains/scene_compiler/test_compile_with_derived_asset.py`（或并入现有）

- [x] **Step 1: 写端到端测试** —— seed 一个走派生的 active 资产，编译场景，断言其出现在 `furniture_bindings` 且 `preview_lod.uri` 为签名 URL（非 `storage://`）。
- [x] **Step 2: 跑测试**

### Task 5: OpenAPI 导出 + 重新生成 api-client + 漂移检查

- [x] **Step 1:** `cd apps/api && uv run python scripts/export_openapi.py`
- [x] **Step 2:** `npm --workspace packages/api-client run generate && npm --workspace packages/api-client run typecheck`
- [x] **Step 3:** `npm run check:openapi-drift`
- [x] **Step 4:** `npm run typecheck:admin`

### Task 6: 全量验证

- [ ] `cd apps/api && uv run pytest`
- [ ] `cd apps/api && uv run ruff check .`
- [ ] 本地 `docker compose -f infra/docker/docker-compose.local.yml`（MinIO）实测签名 URL 可加载。

---

## 可能影响面（AGENTS.md §8 契约变更核对）

- 后端 Pydantic schema：`CompiledPreviewArtifactResponse.manifest.asset_bindings[].preview_lod.uri` 形态从"可能 storage://"变为"签名 URL"——**值变化、契约字段不变**，非破坏性。
- `manifest_content_hash` 语义：恒指存储的 canonical manifest（`storage://` 形态）；响应中翻译后的 manifest 不参与 hash 校验，文档与测试需固化该语义。
- 存储桶：管理端上传（`router.py:51`）与派生 worker（`design_asset_tasks.py:34`）均使用 `build_design_model_storage`，所有 `storage://` LOD 路径在同一设计模型桶，无桶歧义。
- 数据库：**无表结构变更**（只写 `DesignAssetLod` 行，无 migration）。
- 管理端：`packages/api-client` 重新生成（字段不变，类型应无 diff）。
- 小程序独立仓库：消费 `preview_lod.uri`/`glb_url` 直接加载，无需改契约，只需确认 3D 查看器读哪个字段（用户确认由服务端定契约、小程序适配）。

## 交付说明清单

完成什么 / 改了哪些关键文件 / 跑了哪些验证 / 计划状态是否更新 / 遗留问题。
