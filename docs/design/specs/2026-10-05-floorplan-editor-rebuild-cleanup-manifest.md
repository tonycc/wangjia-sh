# 户型编辑器重构清理清单

- 状态：**待审（2026-10-05 工作区快照；2026-10-07 补录保留项）**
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

### 4.2 改写的源码（28 个）

| 路径 | 改写内容 |
| --- | --- |
| `apps/api/app/main.py` | 移除 scene_compiler 路由挂载 |
| `apps/api/app/db/models.py` | 移除 FurnitureLayoutOverride、RenderBindingPreparationSnapshot 及 scene_compiler 模型引用；StructureSnapshot 移除改墙字段、约束、索引和自引用关系；User 移除对应反向关系 |
| `apps/api/app/workers/celery_app.py` | 删除定时配置中投递 `app.workers.tasks.cleanup_binding_preparation_snapshots` 的条目 |
| `apps/api/app/workers/tasks.py` | 删除准备快照清理任务及相关调用 |
| `apps/api/app/domains/floorplans/service.py` | 删除改墙、布局、布局版本逻辑和对改墙谱系字段的读写；保留户型检索、快照创建、结构快照读取和 M1 新增的方案逻辑 |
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

被保留功能的测试改用 `apps/api/tests/domains/scenes/golden/` 下冻结的 SceneSpec v2 样本作为夹具，不再经由已删除的构建与冻结路径生成。`apps/api/tests/db/test_models.py` 删除对改墙谱系字段、约束和索引的断言；`apps/api/tests/domains/rendering/test_sofa_and_rug.py` 只保留 L 形沙发轮廓凹口和实例图凹口两类用例，删除依赖求解和保存校验的用例。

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

- `miniprogram/app.json`：`pkg-design` 页面登记改为 `plan-editor/index`、`my-plans/index`。
- `miniprogram/services/api.ts`：删除接口函数 `getWallEditCapabilities`、`applyWallEdits`、`getStructureLayout`、`getStructureLayoutVersion`、`saveLayoutOverride`、`prepareRenderBindings`、`createRenderJob`，错误辅助 `isLayoutSolverError`、`getWallEditErrorCode`，以及只服务旧流程的本地存储辅助 `saveSelectedStructureSnapshot`、`getSelectedStructureSnapshot`、`clearSelectedStructureSnapshot`、`saveSelectedRoomNameOverrides`、`getSelectedRoomNameOverrides` 和其中带改墙谱系字段的本地快照类型（保留页面均未使用这些辅助函数）。
- `miniprogram/pages/plan-search/index.ts`：选中户型后进入 `plan-editor`（M1 已改）。
- `miniprogram/pages/style-select/index.ts`：删除跳转 `layout-confirm` 的逻辑。
- `miniprogram/pages/render-result/index.ts`：删除跳转 `render-space` 的入口。
- `miniprogram/pages/profile/`：新增"我的方案"入口（M2 已加）。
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
- 小程序仓库 `docs/design/final-ui/`：M2 补充编辑器与"我的方案"页面设计稿。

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
