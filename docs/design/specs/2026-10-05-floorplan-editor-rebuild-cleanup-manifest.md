# 户型编辑器重构清理清单

- 状态：**M3 本地实施与验证完成；两仓已提交并合并本地 main（2026-10-09），未推送、未发布，生产迁移另行确认。合并保护记录见主方案 §13.1.7。**
- 配套设计：[户型编辑器重构设计](2026-10-05-floorplan-editor-rebuild-design.md) §12
- 快照基准：平台仓库 HEAD `837a38a5b0197441e910dbaf5411b977bb93e41a`；小程序仓库 HEAD `a53904a198908885a4e62b62dba9da8a12cc2242`

## 0. 使用规则

1. 本清单逐项列出两仓未提交文件和已提交代码的处理方式。清单外的文件一律不动。
2. 处理方式：
   - **带入新分支**：M0 复制到新分支工作区，经确认后提交；原工作区中的副本保持原样，直到第 9 节第 7 步；
   - **留在原工作区**：与本方案无关，不提交、不清理；
   - **恢复**：已跟踪文件丢弃未提交改动，恢复为快照基准版本；
   - **删除**：删除未跟踪的文件或目录；
   - **删除（已提交）**：在新分支上用 Git 删除，可从历史恢复；
   - **改写**：保留文件，移除对待删模块和接口的依赖。
3. 第 2、3 节在 M3 执行。执行前重新列出两仓未提交文件，与第 1–3 节逐项比对，任何差异都停止并单独确认；随后按第 9 节备份并完成恢复演练。
4. 第 4、5 节在 M3 于新分支执行。执行前重新做依赖分析，与本清单比对，差异在评审中说明。分析范围包括平台 `apps/api`、`apps/admin-web`、`packages`、`scripts` 和小程序仓库，检索对象包括：模块引用；ORM 字段名和表名；Celery 任务名和定时配置；接口路径；接口响应字段的读取与展示。
5. 第 6 节的迁移在生产库执行前单独确认。

## 1. 保留项

### 1.1 平台仓库

| 路径 | 状态 | 处理 |
| --- | --- | --- |
| `docs/design/specs/2026-10-05-floorplan-editor-rebuild-design.md` | 未跟踪 | 带入新分支 |
| `docs/design/specs/2026-10-05-floorplan-editor-rebuild-cleanup-manifest.md` | 未跟踪 | 带入新分支 |
| `docs/design/specs/README.md` | 已修改 | 带入新分支；M3 删除已取代条目 |
| `scripts/start-local.sh` | 已修改 | 留在原工作区（本地启动脚本，与本方案无关） |
| `apps/api/tests/scripts/test_start_local_storage.py` | 未跟踪 | 留在原工作区（上一项的测试） |
| `0` | 未跟踪 | 留在原工作区（审核期间新增发现，归属待确认；不带入新分支、不提交、不清理） |

### 1.2 小程序仓库

全部带入新分支。SVG 由生成脚本产出，脚本与 SVG 必须一起保留。

已修改的家具 SVG（24 个）：

- `miniprogram/pkg-design/assets/furniture-cad/bed.svg`
- `miniprogram/pkg-design/assets/furniture-cad/bookshelf.svg`
- `miniprogram/pkg-design/assets/furniture-cad/chair.svg`
- `miniprogram/pkg-design/assets/furniture-cad/coat-rack.svg`
- `miniprogram/pkg-design/assets/furniture-cad/coffee-table.svg`
- `miniprogram/pkg-design/assets/furniture-cad/desk.svg`
- `miniprogram/pkg-design/assets/furniture-cad/dining-table.svg`
- `miniprogram/pkg-design/assets/furniture-cad/kids-bed.svg`
- `miniprogram/pkg-design/assets/furniture-cad/kitchen-cabinet.svg`
- `miniprogram/pkg-design/assets/furniture-cad/lounge-chair.svg`
- `miniprogram/pkg-design/assets/furniture-cad/nightstand.svg`
- `miniprogram/pkg-design/assets/furniture-cad/shoe-cabinet.svg`
- `miniprogram/pkg-design/assets/furniture-cad/shower.svg`
- `miniprogram/pkg-design/assets/furniture-cad/sideboard.svg`
- `miniprogram/pkg-design/assets/furniture-cad/sink.svg`
- `miniprogram/pkg-design/assets/furniture-cad/sofa.svg`
- `miniprogram/pkg-design/assets/furniture-cad/storage-cabinet.svg`
- `miniprogram/pkg-design/assets/furniture-cad/stove.svg`
- `miniprogram/pkg-design/assets/furniture-cad/toilet.svg`
- `miniprogram/pkg-design/assets/furniture-cad/tv-cabinet.svg`
- `miniprogram/pkg-design/assets/furniture-cad/vanity.svg`
- `miniprogram/pkg-design/assets/furniture-cad/wardrobe.svg`
- `miniprogram/pkg-design/assets/furniture-cad/washbasin.svg`
- `miniprogram/pkg-design/assets/furniture-cad/washing-machine.svg`

未跟踪的家具 SVG（2 个）：

- `miniprogram/pkg-design/assets/furniture-cad/dining-set.svg`
- `miniprogram/pkg-design/assets/furniture-cad/refrigerator.svg`

已修改的生成脚本（1 个）：

- `scripts/generate-furniture-cad-icons.mjs`

### 1.3 说明

已提交的 UI 校验脚本会检查部分 SVG 的具体内容（床头边界、沙发比例、餐桌整组比例）。M0 带入新素材后，在新分支同步调整这些检查，保证 UI 校验通过；工作区中依赖旧图标资产模块的校验改动不带入。

M0 基线检查另发现两项必要适配，均仅在新分支执行：`apps/api/tests/deployment/test_production_scripts.py` 对一条过长断言作等价换行以通过 Ruff；`docs/design/specs/README.md` 将两份未带入的旧布局文档链接改成文字记录，原工作区文件仍按第 2 节留到 M3 处理。执行状态和验证结果见主方案 §13.1.1。

## 2. 待丢弃：平台仓库未提交改动

### 2.1 已跟踪文件（恢复，52 个）

源码（20 个）：

- `apps/api/app/domains/design_assets/category_registry.py`
- `apps/api/app/domains/floorplans/schemas.py`
- `apps/api/app/domains/floorplans/service.py`
- `apps/api/app/domains/rendering/binding_preparation.py`
- `apps/api/app/domains/rendering/cp_sat_layout.py`
- `apps/api/app/domains/rendering/furniture_layout.py`
- `apps/api/app/domains/rendering/router.py`
- `apps/api/app/domains/rendering/schemas.py`
- `apps/api/app/domains/scene_compiler/assets.py`
- `apps/api/app/domains/scene_compiler/canonical.py`
- `apps/api/app/domains/scene_compiler/compiler.py`
- `apps/api/app/domains/scene_compiler/dining_runtime.py`
- `apps/api/app/domains/scene_compiler/model_aware_layout.py`
- `apps/api/app/domains/scene_compiler/schemas.py`
- `apps/api/app/domains/scene_compiler/service.py`
- `apps/api/app/domains/scenes/builder.py`
- `apps/api/app/domains/scenes/canonical.py`
- `apps/api/app/domains/scenes/freezing.py`
- `apps/api/app/domains/scenes/rehydration.py`
- `apps/api/app/domains/scenes/schemas.py`

测试（24 个）：

- `apps/api/tests/api/test_prepare_render_routes.py`
- `apps/api/tests/domains/design_assets/test_category_registry.py`
- `apps/api/tests/domains/floorplans/test_dining_override_binding_persistence.py`
- `apps/api/tests/domains/floorplans/test_ordinary_override_binding_persistence.py`
- `apps/api/tests/domains/floorplans/test_structure_layout.py`
- `apps/api/tests/domains/rendering/test_binding_preparation.py`
- `apps/api/tests/domains/rendering/test_cp_sat_layout.py`
- `apps/api/tests/domains/rendering/test_dining_set_placement.py`
- `apps/api/tests/domains/scene_compiler/test_assets.py`
- `apps/api/tests/domains/scene_compiler/test_dining_model_alternatives.py`
- `apps/api/tests/domains/scene_compiler/test_room_preview.py`
- `apps/api/tests/domains/scenes/golden/l_room_current.canonical.json`
- `apps/api/tests/domains/scenes/golden/l_room_current.content_hash.txt`
- `apps/api/tests/domains/scenes/golden/rect_room_current.canonical.json`
- `apps/api/tests/domains/scenes/golden/rect_room_current.content_hash.txt`
- `apps/api/tests/domains/scenes/regen_golden.py`
- `apps/api/tests/domains/scenes/test_device_generation_freezing.py`
- `apps/api/tests/domains/scenes/test_dining_generation_freezing.py`
- `apps/api/tests/domains/scenes/test_scene_spec_freezing.py`
- `apps/api/tests/domains/scenes/test_supplemental_generation_freezing.py`
- `apps/api/tests/domains/test_furniture_layout.py`
- `apps/api/tests/integration/test_semantic_layout_cross_repo.py`
- `apps/api/tests/scripts/test_audit_semantic_layout_categories.py`
- `apps/api/tests/scripts/test_semantic_category_postgres_acceptance.py`

文档（2 个）：

- `docs/design/plans/2026-09-07-semantic-layout-category-optimization-implementation-plan.md`
- `docs/design/specs/2026-09-07-semantic-layout-category-optimization-design.md`

契约与锁文件（6 个，M1 从后端 schema 重新生成）：

- `package-lock.json`
- `packages/api-client/README.md`
- `packages/api-client/openapi.json`
- `packages/api-client/package-lock.json`
- `packages/api-client/package.json`
- `packages/api-client/src/generated/schema.d.ts`

### 2.2 未跟踪文件（删除，42 项）

源码与迁移（12 个）：

- `apps/api/app/db/migrations/versions/260928_refrigerator.py`
- `apps/api/app/domains/floorplans/layout_diagnostics.py`
- `apps/api/app/domains/rendering/bedroom_candidates.py`
- `apps/api/app/domains/rendering/functional_budget.py`
- `apps/api/app/domains/rendering/functional_program.py`
- `apps/api/app/domains/rendering/functional_snapshot.py`
- `apps/api/app/domains/rendering/kitchen_layout.py`
- `apps/api/app/domains/rendering/living_zones.py`
- `apps/api/app/domains/rendering/module_chains.py`
- `apps/api/app/domains/rendering/nominal_dining.py`
- `apps/api/app/domains/rendering/storage_layout.py`
- `apps/api/app/domains/scene_compiler/spatial_layout.py`

脚本（2 个）：

- `apps/api/scripts/capture_functional_layout_baseline.py`
- `apps/api/scripts/evaluate_functional_layout.py`

测试与夹具（22 项）：

- `apps/api/tests/domains/design_assets/test_refrigerator_migration.py`
- `apps/api/tests/domains/floorplans/test_layout_diagnostics.py`
- `apps/api/tests/domains/floorplans/test_module_override_persistence.py`
- `apps/api/tests/domains/rendering/test_connectivity_conflict_learning.py`
- `apps/api/tests/domains/rendering/test_functional_bedroom.py`
- `apps/api/tests/domains/rendering/test_functional_device_adaptation.py`
- `apps/api/tests/domains/rendering/test_functional_house_budget.py`
- `apps/api/tests/domains/rendering/test_functional_kitchen.py`
- `apps/api/tests/domains/rendering/test_functional_layout.py`
- `apps/api/tests/domains/rendering/test_functional_living_zones.py`
- `apps/api/tests/domains/rendering/test_functional_program.py`
- `apps/api/tests/domains/rendering/test_functional_refrigerator.py`
- `apps/api/tests/domains/rendering/test_functional_search_budget.py`
- `apps/api/tests/domains/rendering/test_functional_snapshot.py`
- `apps/api/tests/domains/rendering/test_functional_storage.py`
- `apps/api/tests/domains/rendering/test_layout_review_regressions.py`
- `apps/api/tests/domains/rendering/test_layout_stability.py`
- `apps/api/tests/domains/scene_compiler/test_spatial_layout.py`
- `apps/api/tests/domains/scenes/test_functional_freezing.py`
- `apps/api/tests/domains/scenes/test_functional_pose_precision.py`
- `apps/api/tests/domains/scenes/test_module_identity_chain.py`
- `apps/api/tests/fixtures/functional_layout/`（目录）

文档（6 项）：

- `docs/design/specs/2026-09-23-floorplan-layout-quality-optimization-design.md`
- `docs/design/specs/2026-09-28-floorplan-functional-layout-refactor-design.md`
- `docs/design/specs/assets/2026-09-23-floorplan-layout-quality/`（目录）
- `docs/design/specs/assets/2026-09-28-floorplan-functional-layout/`（目录）
- `docs/history/reports/2026-09-27-floorplan-layout-stability-audit.md`
- `docs/history/reports/assets/`（目录，内含 2026-09-27-layout-stability 和 2026-09-28-fixed-furniture-svg 两个子目录）

## 3. 待丢弃：小程序仓库未提交改动

### 3.1 已跟踪文件的修改（恢复，20 个）

- `docs/local-development.md`
- `miniprogram/pkg-design/components/plan-viewer-2d/index.ts`
- `miniprogram/pkg-design/components/plan-viewer-2d/index.wxml`
- `miniprogram/pkg-design/components/plan-viewer-2d/index.wxss`
- `miniprogram/pkg-design/layout-confirm/index.ts`
- `miniprogram/pkg-design/layout-confirm/index.wxml`
- `miniprogram/pkg-design/layout-confirm/index.wxss`
- `miniprogram/pkg-design/lib/floorplan/basic-plan-policy.ts`
- `miniprogram/pkg-design/lib/floorplan/furniture-edit.ts`
- `miniprogram/pkg-design/lib/floorplan/furniture-icons.ts`
- `miniprogram/pkg-design/lib/floorplan/plan-view.ts`
- `miniprogram/services/api.ts`
- `package.json`
- `package-lock.json`
- `scripts/validate-ui-contract.mjs`
- `tests/api-errors.test.ts`
- `tests/basic-plan-policy.test.ts`
- `tests/plan-view-furniture.test.ts`
- `tests/render-flow-concurrency.test.ts`
- `tests/semantic-layout-http.test.ts`

### 3.2 已跟踪文件的删除（恢复文件，5 个）

- `miniprogram/pkg-design/lib/floorplan/basic-plan-icons.ts`
- `miniprogram/pkg-design/lib/floorplan/furniture-display-scale.ts`
- `miniprogram/pkg-design/lib/floorplan/parametric-furniture-icons.ts`
- `tests/furniture-display-scale.test.ts`
- `tests/parametric-furniture-icons.test.ts`

这些文件随后在第 5 节随 lib/floorplan 目录和对应测试一起删除；先恢复是为了让原工作区回到与快照基准一致的状态。

### 3.3 未跟踪文件（删除，13 个）

- `miniprogram/assets/icons/canvas-rotate.svg`
- `miniprogram/pkg-design/lib/floorplan/furniture-icon-assets.ts`
- `miniprogram/pkg-design/lib/floorplan/layout-quality.ts`
- `scripts/build-furniture-icon-assets.mjs`
- `tests/fixtures/module-chain-edit-v1.json`
- `tests/furniture-group-edit.test.ts`
- `tests/furniture-icon-fallback.test.ts`
- `tests/furniture-module-edit.test.ts`
- `tests/furniture-symbols.test.ts`
- `tests/layout-quality.test.ts`
- `tests/raw-assets.d.ts`
- `vendor/tonycc-api-client-0.19.0.tgz`
- `vendor/tonycc-api-client-0.20.0.tgz`

## 4. 平台仓库已提交代码（M3，新分支）

### 4.1 删除（已提交）的源码

- `apps/api/app/domains/scene_compiler/`（整个目录）
- `apps/api/app/domains/rendering/furniture_layout.py`（先按 4.3 抽出渲染依赖）
- `apps/api/app/domains/rendering/placement_rules.py`（先按 4.3 抽出渲染依赖）
- `apps/api/app/domains/rendering/cp_sat_layout.py`
- `apps/api/app/domains/rendering/dining_seating.py`
- `apps/api/app/domains/rendering/dining_groups.py`
- `apps/api/app/domains/rendering/dining_generation.py`
- `apps/api/app/domains/rendering/device_generation.py`
- `apps/api/app/domains/rendering/supplemental_generation.py`
- `apps/api/app/domains/rendering/furniture_model_dimensions.py`
- `apps/api/app/domains/rendering/placement_snapshot.py`
- `apps/api/app/domains/rendering/binding_preparation.py`
- `apps/api/app/domains/floorplans/wall_editing.py`
- `apps/api/app/domains/scenes/freezing.py`
- `apps/api/app/domains/scenes/builder.py`
- `apps/api/app/domains/scenes/builder_v2.py`
- `apps/api/app/domains/scenes/preview_contract.py`（只被 scene_compiler 领域使用）
- `apps/api/scripts/audit_semantic_layout_categories.py`

### 4.2 改写的源码（29 个）

| 路径 | 改写内容 |
| --- | --- |
| `apps/api/app/main.py` | 移除 scene_compiler 路由挂载 |
| `apps/api/app/db/models.py` | 移除 FurnitureLayoutOverride、RenderBindingPreparationSnapshot 及 scene_compiler 模型引用；StructureSnapshot 移除改墙字段、约束、索引和自引用关系；User 移除对应反向关系 |
| `apps/api/app/workers/celery_app.py` | 删除定时配置中投递 `app.workers.tasks.cleanup_binding_preparation_snapshots` 的条目 |
| `apps/api/app/workers/tasks.py` | 删除准备快照清理任务及相关调用 |
| `apps/api/app/domains/floorplans/service.py` | 删除改墙、布局、布局版本逻辑和对改墙谱系字段的读写；保留户型检索、快照创建、结构快照读取和 M1 新增的方案逻辑 |
| `apps/api/app/domains/plan_documents/service.py` | M1 新增的首次保存仍读取 `created_by_user_id`；须与第 6 节迁移前置检查同步切换，禁止直接移除检查并保留私有派生快照 |
| `apps/api/app/domains/floorplans/router.py` | 删除改墙、布局、布局版本接口 |
| `apps/api/app/domains/floorplans/schemas.py` | 删除上述接口的模型（含其中的 SofaGeometry 字段）和结构快照响应中的改墙谱系字段；`DiningIdentityFields`、`validate_dining_members` 迁到 `apps/api/app/domains/scenes/schemas.py` |
| `apps/api/app/domains/rendering/service.py` | 删除 prepare 与创建渲染任务；删除派生快照归属检查、查询条件和任务详情转换中对改墙谱系字段的读取；保留读取、重试、额度回退和列表 |
| `apps/api/app/domains/rendering/router.py` | 删除 prepare 与创建渲染任务接口 |
| `apps/api/app/domains/rendering/schemas.py` | 删除上述接口的模型，以及任务详情中结构快照的改墙谱系字段 |
| `apps/api/app/domains/rendering/sofa_geometry.py` | 保留 SofaGeometry 数据结构和轮廓计算；删除只服务冻结与绑定的 `snapshot_sofa_geometry`、`validate_sofa_source_records` |
| `apps/api/app/domains/scenes/__init__.py` | 删除 build_scene_spec_v2 与冻结相关导出 |
| `apps/api/app/domains/scenes/schemas.py` | 接收迁入的 `DiningIdentityFields`、`validate_dining_members`；SofaGeometry 字段保持不变 |
| `apps/api/app/domains/scenes/validation.py` | 改用 4.3 的放置契约模块 |
| `apps/api/app/domains/rendering/perspective.py` | 改用 4.3 的放置契约模块与布局数据模块 |
| `apps/api/app/domains/rendering/placement_sources.py` | 改用 4.3 的放置契约模块与布局数据模块 |
| `apps/api/app/domains/rendering/config_freeze.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/rendering/control_bundle.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/rendering/instance_map.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/rendering/pipeline.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/rendering/prompt.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/rendering/prompt_preview.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/rendering/quality_rules/q0_input.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/rendering/semantic_expectation.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/rendering/semantic_map.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/rendering/viewport_contract.py` | 改从布局数据模块导入 |
| `apps/api/app/domains/scenes/rehydration.py` | 改从布局数据模块导入 |
| `apps/api/app/workers/quality_tasks.py` | 改从布局数据模块导入 |

另新增一个删表删字段的迁移，见第 6 节。

### 4.3 新增的抽取模块

- `apps/api/app/domains/rendering/layout_model.py`：`FurnitureLayout`、`FurnitureItem`、`layout_structure_hash`、`item_polygon`（原 `_item_polygon`）、`layout_to_prompt_text`，以及 `config_freeze` 仍需的版本标识（M3 按实际引用确定保留或移除）。
- `apps/api/app/domains/rendering/placement_contract.py`：渲染侧仍使用的 `vertical_interval_mm`、`PlacementEvidence`、`PlacementResolutionError`、`validate_resolved_placement`、`allows_support_contact`。
- 两个模块只承载数据结构和渲染需要的函数，不包含布局求解逻辑，各自不超过约 400 行。

### 4.4 删除（已提交）的测试（31 项）

- `apps/api/tests/api/test_prepare_render_routes.py`
- `apps/api/tests/api/test_scene_compiler_routes.py`
- `apps/api/tests/db/test_preview_computation_cache_migration.py`
- `apps/api/tests/db/test_structure_snapshot_lineage_migration.py`
- `apps/api/tests/domains/floorplans/test_dining_override_binding_persistence.py`
- `apps/api/tests/domains/floorplans/test_dining_overrides.py`
- `apps/api/tests/domains/floorplans/test_ordinary_override_binding_persistence.py`
- `apps/api/tests/domains/floorplans/test_structure_layout.py`
- `apps/api/tests/domains/floorplans/test_wall_editing.py`
- `apps/api/tests/domains/rendering/test_binding_preparation.py`
- `apps/api/tests/domains/rendering/test_cp_sat_layout.py`
- `apps/api/tests/domains/rendering/test_dining_groups.py`
- `apps/api/tests/domains/rendering/test_dining_layout.py`
- `apps/api/tests/domains/rendering/test_dining_seating.py`
- `apps/api/tests/domains/rendering/test_dining_set_placement.py`
- `apps/api/tests/domains/rendering/test_furniture_model_dimensions.py`
- `apps/api/tests/domains/rendering/test_placement_rules.py`
- `apps/api/tests/domains/rendering/test_placement_snapshot.py`
- `apps/api/tests/domains/rendering/test_supplemental_generation.py`
- `apps/api/tests/domains/scene_compiler/`（整个目录）
- `apps/api/tests/domains/scenes/regen_golden.py`
- `apps/api/tests/domains/scenes/test_device_generation_freezing.py`
- `apps/api/tests/domains/scenes/test_dining_generation_freezing.py`
- `apps/api/tests/domains/scenes/test_dining_identity_chain.py`
- `apps/api/tests/domains/scenes/test_installation_pose_chain.py`
- `apps/api/tests/domains/scenes/test_scene_spec_builder.py`
- `apps/api/tests/domains/scenes/test_scene_spec_freezing.py`
- `apps/api/tests/domains/scenes/test_supplemental_generation_freezing.py`
- `apps/api/tests/domains/test_furniture_layout.py`
- `apps/api/tests/domains/test_render_job_creation.py`
- `apps/api/tests/scripts/test_audit_semantic_layout_categories.py`

### 4.5 改写的测试与脚本（28 项）

被保留功能的测试改用 `apps/api/tests/domains/scenes/golden/` 下冻结的 SceneSpec v2 样本作为夹具，不再经由已删除的构建与冻结路径生成。2026-10-08 复核发现既有 `*_current.canonical.json` 仍是旧版契约，不能直接充当 V2；现已补充 `rect_room_v2.scene.json`、`l_room_v2.scene.json` 及各自的内容哈希，后续迁移测试使用这两份静态输入。新增 `tests/domains/rendering/test_layout_model.py` 验证抽取模块独立导入、冻结回放、方向轴及支撑接触。`apps/api/tests/db/test_models.py` 删除对改墙谱系字段、约束和索引的断言；`apps/api/tests/domains/rendering/test_sofa_and_rug.py` 只保留 L 形沙发轮廓凹口和实例图凹口两类用例，删除依赖求解和保存校验的用例。

- `apps/api/tests/db/test_models.py`
- `apps/api/tests/domains/rendering/test_sofa_and_rug.py`
- `apps/api/tests/api/test_openapi_contract.py`
- `apps/api/tests/api/test_floorplan_routes.py`
- `apps/api/tests/api/test_render_job_routes.py`
- `apps/api/tests/api/test_user_render_job_routes.py`
- `apps/api/tests/api/test_platform_style_cover_routes.py`
- `apps/api/tests/deployment/test_production_compose.py`
- `apps/api/tests/domains/design_assets/test_category_registry.py`
- `apps/api/tests/domains/design_assets/test_derivation_service.py`
- `apps/api/tests/domains/floorplans/test_room_surface_rendering.py`
- `apps/api/tests/domains/floorplans/test_room_surfaces.py`
- `apps/api/tests/domains/rendering/test_control_bundle_provenance.py`
- `apps/api/tests/domains/rendering/test_frozen_view_projection.py`
- `apps/api/tests/domains/rendering/test_pipeline_frozen_input.py`
- `apps/api/tests/domains/rendering/test_placement_sources.py`
- `apps/api/tests/domains/rendering/test_quality_q0.py`
- `apps/api/tests/domains/rendering/test_render_input_consistency.py`
- `apps/api/tests/domains/scenes/conftest.py`
- `apps/api/tests/domains/scenes/test_scene_spec_canonical.py`
- `apps/api/tests/domains/scenes/test_scene_spec_snapshot_service.py`
- `apps/api/tests/domains/scenes/test_scene_spec_v2.py`
- `apps/api/tests/domains/scenes/test_scene_spec_validation.py`
- `apps/api/tests/domains/test_semantic_map.py`
- `apps/api/tests/eval/test_eval_corpus.py`
- `apps/api/tests/helpers/rendering.py`
- `apps/api/tests/integration/test_semantic_layout_cross_repo.py`
- `apps/api/scripts/eval_lib.py`

### 4.6 只改导入的测试（9 个）

- `apps/api/tests/domains/rendering/test_appearance_ref.py`
- `apps/api/tests/domains/rendering/test_camera_wall_obstacles.py`
- `apps/api/tests/domains/rendering/test_control_bundle.py`
- `apps/api/tests/domains/rendering/test_glb_rasterizer.py`
- `apps/api/tests/domains/rendering/test_instance_map.py`
- `apps/api/tests/domains/rendering/test_semantic_expectation.py`
- `apps/api/tests/domains/rendering/test_viewport_contract.py`
- `apps/api/tests/domains/test_perspective.py`
- `apps/api/tests/domains/test_render_prompt.py`

### 4.7 管理端改写（3 个）

渲染任务详情页目前展示结构快照的"用户派生快照 / 原始快照"、修订号、来源快照和改墙操作数，这些字段随第 6 节删除。

- `apps/admin-web/src/views/render-jobs/detail.vue`：删除改墙谱系的展示。
- `apps/admin-web/src/views/render-jobs/detail.test.ts`：删除对应的测试数据和断言。
- `apps/admin-web/scripts/validate-ui-contract.mjs`：删除对这些字段的检查。

## 5. 小程序仓库已提交代码（M3，新分支）

### 5.1 删除（已提交）

页面、组件、库与素材：

- `miniprogram/pkg-design/floorplan-confirm/`（4 个文件）
- `miniprogram/pkg-design/layout-confirm/`（4 个文件）
- `miniprogram/pkg-design/render-space/`（4 个文件）
- `miniprogram/pkg-design/components/camera-control-surface/`（4 个文件）
- `miniprogram/pkg-design/components/plan-viewer-2d/`（4 个文件）
- `miniprogram/pkg-design/components/structure-viewer-3d/`（4 个文件）
- `miniprogram/pkg-design/lib/floorplan/`（20 个文件）
- `miniprogram/pkg-design/lib/gltf/`（8 个文件）
- `miniprogram/pkg-design/lib/render-space/`（3 个文件）
- `miniprogram/pkg-design/assets/icons/camera-person.png`
- `miniprogram/pkg-design/assets/icons/camera-person.svg`

测试（44 个，均在 `tests/` 下）：

`basic-plan-policy`、`camera-composition-regression`、`camera-control-surface`、`camera-controls`、`camera-navigation`、`camera-scene-calibration`、`camera-storage`、`floor-material`、`furniture-display-scale`、`furniture-edit`、`furniture-load-progress`、`furniture-model-yaw`、`geometry`、`layout-api`、`layout-asset-bindings`、`layout-preview-lifecycle`、`layout-preview`、`layout-render-entry`、`model-byte-cache`、`opening-normalization`、`parametric-furniture-icons`、`plan-view-door`、`plan-view-furniture`、`plan-view-wall`、`prepare-create-render`、`preview-artifact-furniture`、`preview-source-cache`、`promise-timeout`、`render-flow-concurrency`、`render-space-camera-obstacles`、`render-space-handoff`、`render-space-loading-regression`、`render-space-loading-state`、`render-space-priority`、`render-space-startup`、`render-space-thumbnail`、`result-eligible`、`semantic-layout-contract`、`semantic-layout-http`、`sofa-geometry`、`structure-viewer-loading`、`three-scene-ceiling`、`three-scene-door`、`wall-editing`（文件名均为"名称.test.ts"）。

### 5.2 改写

- `miniprogram/app.json`：`pkg-design` 页面登记改为 `plan-editor/index`（“我的方案”页面已取消，不登记）。
- `miniprogram/services/api.ts`：删除接口函数 `getWallEditCapabilities`、`applyWallEdits`、`getStructureLayout`、`getStructureLayoutVersion`、`saveLayoutOverride`、`prepareRenderBindings`、`createRenderJob`，错误辅助 `isLayoutSolverError`、`getWallEditErrorCode`，以及只服务旧流程的本地存储辅助 `saveSelectedStructureSnapshot`、`getSelectedStructureSnapshot`、`clearSelectedStructureSnapshot`、`saveSelectedRoomNameOverrides`、`getSelectedRoomNameOverrides` 和其中带改墙谱系字段的本地快照类型（保留页面均未使用这些辅助函数）。
- `miniprogram/pages/plan-search/index.ts`：选中户型后进入 `plan-editor`（M1 已改）。
- `miniprogram/pages/style-select/index.ts`：删除跳转 `layout-confirm` 的逻辑。
- `miniprogram/pages/render-result/index.ts`：删除跳转 `render-space` 的入口。
- `miniprogram/pages/profile/`：保持 M2 已取消“我的方案”入口的范围，不重新添加。
- `scripts/validate-project-config.mjs`、`scripts/validate-ui-contract.mjs`：删除旧页面和组件的检查，补充新页面检查。
- `scripts/check-ai-render-retired-paths.mjs`：把旧布局、改墙、prepare、预览产物接口路径加入退役路径扫描，只增加扫描项，不增加例外。
- `tests/api-errors.test.ts`：删除 `isLayoutSolverError` 相关用例。
- `package.json`、`package-lock.json`：符号生成改为新的 SVG 转矢量路径流程；契约包升级到 0.22.0。
- `docs/local-development.md`：更新本地开发说明。

### 5.3 保留

- 主包页面：首页、协议、手机号绑定、户型检索、个人中心、风格选择、渲染等待、渲染结果、任务列表、任务详情，以及供应链、智能家居、商品、留资等页面。
- `miniprogram/pkg-design/vendor/threejs.ts`、`miniprogram/pkg-design/vendor/threejs-miniprogram.min.js`。
- `miniprogram/pkg-design/assets/textures/floor-oak-natural.jpg`、`miniprogram/pkg-design/assets/textures/floor-porcelain-natural.jpg`（新地面材料复用）。
- `miniprogram/pkg-design/assets/furniture-cad/`（第 1.2 节的素材）。

## 6. 数据库（M3 新迁移）

- 删除表：`furniture_layout_overrides`、`compiled_scene_artifacts`、`preview_computation_cache`、`render_binding_preparation_snapshots`。
- `structure_snapshots` 删除字段 `source_structure_snapshot_id`、`created_by_user_id`、`edit_revision`、`edit_request_id`、`edit_operations`；删除唯一约束 `uq_structure_snapshots_user_edit_request`，以及索引 `ix_structure_snapshots_source_structure_snapshot_id`、`ix_structure_snapshots_created_by_user_id`。
- 删除归属字段前必须检查现存快照：存在非空 `created_by_user_id` / `source_structure_snapshot_id`、非零 `edit_revision` 或改墙请求/操作记录时，迁移须在任何破坏性操作之前失败。不能把旧私有派生快照自动变为公共酷家乐快照，也不在迁移中自动删除或改写关联的方案、任务。此检查落实主设计 D7 的“无旧数据迁移”前提；若实际数据库不满足前提，先另行确认数据处置。
- 降级迁移只恢复结构，不恢复数据。生产库执行前单独确认。

## 7. 文档

### 7.1 删除

见 2.2 节文档部分（未提交，随清理删除）。

### 7.2 归档（M3，`git mv`）

- `docs/design/specs/2026-07-28-floorplan-wall-editing-design.md` → `docs/history/superseded-specs/`
- `docs/design/specs/2026-08-23-style-binding-context-propagation-design.md` → `docs/history/superseded-specs/`
- `docs/design/plans/2026-07-28-task-W9.6-floorplan-wall-editing-implementation-plan.md` → `docs/history/completed-plans/`

`docs/history/superseded-specs/` 为新增目录，存放被取代的规格。

### 7.3 标注部分取代（保留原文，M3 在文首加说明）

- `docs/design/specs/2026-09-07-semantic-layout-category-optimization-design.md`
- `docs/design/plans/2026-09-07-semantic-layout-category-optimization-implementation-plan.md`
- `docs/design/specs/2026-08-03-render-space-user-camera-design.md`
- `docs/design/plans/2026-08-23-style-binding-cover-remediation-rollout-plan.md`（#5 部分）

### 7.4 更新

- `docs/design/specs/README.md`：M3 删除已取代条目，更新归档链接。
- 小程序仓库 `docs/design/final-ui/`：沿用 M2 编辑器设计稿；“我的方案”、改墙、导出与手动测量均已取消，不新增相应设计稿或入口。

## 8. 契约

- M1：平台新增方案接口，`packages/api-client` 升到 0.21.0；小程序新增 `vendor/tonycc-api-client-0.21.0.tgz` 并精确引用。
- M3：小程序先停止调用旧接口，平台再删除旧接口并升到 0.22.0，小程序随后升级。0.22.0 同时从结构快照和渲染任务响应中删除改墙谱系字段，管理端在同一次平台发布中完成第 4.7 节的改写。
- 未发布的本地候选 0.19.0、0.20.0 随第 2、3 节丢弃，版本号不复用。

## 9. M3 执行步骤

1. 两仓分别列出未提交文件，与第 1–3 节逐项比对；不一致即停止。
2. 在两仓之外建立备份目录，生成：第 2.1、3.1、3.2 节文件的二进制补丁；第 2.2、3.3 节文件的压缩包；全部文件的 SHA-256 校验值；当时的未提交文件列表和 HEAD。
3. 恢复演练：从快照基准 HEAD 导出临时目录，应用补丁并解包，逐文件核对哈希与原工作区一致。
4. 执行丢弃：第 2.1、3.1、3.2 节恢复为快照基准版本；第 2.2、3.3 节删除；第 1 节保留项不动。
5. 复核原工作区只剩第 1 节保留项的改动。
6. 在新分支执行第 4–7 节，并运行设计 §13.4 的全部验证命令。
7. 合并新分支后、原工作区切换到合并结果前：确认"带入新分支"的保留项与新分支内容一致，再在原工作区恢复或删除这些副本，然后切换。"留在原工作区"的文件始终不动。
8. 生产库迁移单独确认后执行。
9. 备份保留到 M4 验收通过并经确认后再删除。

## 10. M3 执行记录（2026-10-08）

本轮按用户“继续下一步”进入 M3；M2 本地交付基线为平台 `7855e2fdf6c710aed866f81b933d99b04ee624ee`、小程序 `915789914f99f66541726de04c51afa09f62c262`。未推送、未发布、未执行数据库迁移。

### 10.1 原工作区清理完成

- 两仓 HEAD 与第 0 节基准一致，`git status --porcelain -z --untracked-files=all` 与第 1–3 节逐项匹配，无清单外改动。第 2.2 节目录中额外存在一个已忽略的 Python 缓存文件，也一并纳入备份与哈希，未将其误报成 Git 差异。
- 备份位置：`/Users/max/.codex/backups/floorplan-editor-m3-20261008/`，权限 0700。每仓保存 `tracked.patch`、`index.patch`、`untracked.tar.gz`、`inventory.json`、`restore-result.json` 和 `cleanup-result.json`；根目录保存执行脚本与校验清单。备份保留到 M4 通过并经用户确认后再删除。
- 恢复演练从各自基准 HEAD 导出临时目录、校验并应用二进制补丁、解压未跟踪文件，平台 **105** 个、小程序 **38** 个文件的存在性/内容哈希全部一致。
- 仅恢复第 2.1/3.1/3.2 节合计 **77** 个跟踪文件，删除第 2.2/3.3 节展开后的 **66** 个文件。执行前再次校验状态和原文件哈希；执行后只剩第 1 节保留项：平台 **6** 项、小程序 **27** 项。保留文件内容哈希一致；`0` 仅检查路径状态，未读取。
- “带入新分支”的原工作区副本仍保留；没有执行第 9.7 步的合并后副本处理，也未合并或切换原工作区。

### 10.2 渲染合同拆分完成，整链删除待继续

- 新增 `layout_model.py` 与 `placement_contract.py`，保留布局数据、轮廓、提示词、历史版本及安装校验；保留的渲染消费者已改从新模块导入。逐个对比抽取前后的 AST，**16** 个类/函数语义相同。
- 旧 `furniture_layout.py` / `placement_rules.py` 暂时导入同一份类型和函数，保持尚未移除链路可运行；这只是 M3 分步施工状态，不是最终兼容承诺。后续按第 4.1 节删除它们。
- 新增静态 V2 冻结夹具及 5 项回归（含两份样本参数化），不在新回归运行时调用构建器或求解器。既有旧版 golden 未改写。
- 验证：几何/安装/冻结输入与 V2 测试 **61 通过**；新增合同回归、控制图、安装来源、冻结投影、输入一致性、Q0、提示词与透视相关测试 **268 通过**，合计 **329 通过**。抽取过程引起的导入排序已修复。
- 依赖复核补录：M1 方案服务的快照归属读取、V2 静态夹具缺口；清单同步删除“我的方案”等已取消范围的旧表述。数据库前置保护写入第 6 节，代码和迁移尚未实施。
- 尚未完成：小程序旧页面/调用删除、后端旧 API/构建器/求解器/编译器删除、管理端字段移除、迁移与隔离 PostgreSQL 验证、契约 0.22.0、旧文档归档及 §13.4 全量检查。**M3 仍在实施中，不能据本轮回归标为验收完成。**


### 10.3 M3 本地清理与验证完成

本节取代 §10.2 的施工中状态；依据用户“继续，完成 M3”执行，M2 布局规则及已批准性能基线未改动。

- 后端按 §4.1 删除整条旧链路：旧布局/改墙/prepare/建单/预览 API、求解器、场景编译器和构建/冻结入口；清单路径逐项复核均不存在。渲染读取、历史任务重试与额度退回、控制图、质检、SceneSpec V2 读取及重建保留。`DiningIdentityFields` 与成员校验移入 scenes，沙发几何保留冻结形状合同。
- 小程序删除旧三页、三组件和旧库/测试；风格页进入新编辑器，结果页移除跳转旧渲染页面的“重新生成”。主入口、移动/替换/旋转、云端文档与固定 SVG 的 M2 实现保持不变。
- ORM 删除四张旧表及结构谱系关系；Celery 旧缓存清理任务和配置删除。迁移 `261008_retire_layout` 在 PostgreSQL 锁定结构表后，先拒绝私有归属、派生来源、非零修订及任何改墙记录，再执行删表/删列。启动先检查旧列，未迁移时拒绝启动，避免删权限检查后直接暴露旧私有快照。降级仅恢复结构，不恢复旧数据。
- 管理端任务详情、测试和 UI 校验移除谱系展示。OpenAPI 从后端导出，类型通过生成脚本产生；契约为 **0.22.0**，小程序精确引用对应本地 tgz，包内 OpenAPI/类型与平台逐字节一致。旧客户端不能混用；发布须遵循 §8 顺序。
- §7 的两份规格和一份计划完成归档，四份文档标注部分取代；索引和主计划引用同步修正。

**依赖分析补录（清单外必要连带调整）**：

| 影响面 | 处理与理由 |
| --- | --- |
| `packages/shared-contracts/src/wall-editing.ts`、`scripts/check-openapi-drift.mjs` | 删除无消费者的改墙常量；原漂移检查只核对已删除的改墙枚举，改为实际后端 OpenAPI 与文件深比较、重新生成临时类型并逐字节比较；不跳过漂移检查 |
| `apps/api/pyproject.toml`、`uv.lock` | 删除只服务旧求解器的 OR-Tools 及其独占传递依赖；其余版本不变 |
| 额外退役测试 | 删除 `test_living_group_layout.py`、`test_living_space_adaptation.py`、`test_dining_candidate_review.py`、`test_service_freeze_config.py` 和旧跨仓布局集成用例；它们只验证已退役的生成/建单行为。小程序额外删除 `structure-flow-storage.test.ts`，其全部对象已退役 |
| 保留 API/worker/存储/质检测试 | 历史任务改为直接播种 ORM 和静态冻结场景；保留读取鉴权、重试、费用退回、渲染、质检与哈希校验。删除旧构建器专用断言，冻结数据损坏、几何和排序哈希回归仍保留 |
| `tests/helpers/frozen_scene.py` 及 golden | 矩形/L 形、5 种顶面和 3 种投影场景使用静态 V2 数据；从 M2 提交一次性导出，不在测试运行时求解或绑定。旧版 golden 文件未改写 |
| `scripts/eval_lib.py` 与 sample-convex-01 | 离线评测读取 `frozen_scene_specs`，不再 prepare；缺失、结构/相机陈旧或同任务配方不一致时在模型调用前拒绝。样例补齐冻结输入，旧几何 corpus 须补充冻结输入后才能重新渲染；文档已说明 |
| 退役扫描 | 两仓运行时调用和生成契约新增旧页面、布局、改墙、prepare、预览路径扫描；平台生产代码另扫描旧模块导入。历史说明/反例测试不作为运行时调用扫描对象，既有例外表未新增条目。隔离负例证明后端旧导入和小程序旧调用均会非零退出 |

**验证结果**：

| 检查 | 结果 |
| --- | --- |
| 后端完整回归 | `uv run pytest -q -n 4`：**2582 通过、5 跳过**。跳过是既有语义类别历史迁移的显式 PostgreSQL 验收（要求独立库及历史 revision），不是 M3 失败；未冒用主库或当前 M3 库 |
| 最后评测输入保护 | 全量回归后补充 3 个缺失/陈旧输入负例；受影响 `test_eval_lib.py` **22 通过**；Ruff 全仓通过 |
| 数据库 | 新迁移/启动保护 **7 项通过**；独立临时 PostgreSQL 17 空库完整升级至 `261008_retire_layout`，降至 `261007_plan_documents` 后再次升级通过。系统主数据库未读取或修改 |
| 契约 | OpenAPI 导出、类型生成、API client/shared-contracts typecheck、真实后端/类型漂移检查、包内容检查及 0.22.0 tgz 字节一致性通过 |
| 管理端 | typecheck、lint、UI 契约通过；**37 个文件、172 项测试通过** |
| 小程序 | typecheck、lint、项目配置、UI 契约、退役扫描通过；**34 个文件、307 项测试通过**；微信 npm 打包准备通过 |
| 安全与原工作区 | 两仓退役扫描、Git 空白检查通过；原仓仍分别只有 **6 / 27** 项保留改动。M3 全部变更位于原隔离分支，未合并、未切换原仓 |

**交付边界**：M3 的本地实现与检查完成；改动未提交、未推送、未发布。未进行生产迁移；旧库若含私有/改墙快照会被迁移明确阻断，须另行确认处置。下一阶段为 M4 验收；真机性能和发布状态不由上述单测替代。备份继续保留至 M4 通过并明确确认删除。
