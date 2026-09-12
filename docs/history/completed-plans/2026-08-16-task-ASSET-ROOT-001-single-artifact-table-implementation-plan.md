# 设计资产单产物表根治plans（废弃 design_asset_lods，编译器直认 artifacts）

- 任务编号：ASSET-ROOT-001
- 日期：2026-08-16
- 状态：全部完成（P1–P5 已落地并通过全量回归；P4b 小程序仓库升级 0.3.0 为跨仓库联调，单列跟踪）
- 类型：架构重构（含 DB migration 与 API 契约 major 变更）

> 本文档已经两轮评审（v1→v2 见 §10；v2→v3 修订见 §11），第二轮发现的「profile 升级黑屏」消歧缺陷与「编译缓存滞后」第二成因已修订。**未经确认前不改动任何代码。** 评审通过后按 P1→P5 逐个落地，每步验证后再推进。

## 1. 来源背景（为什么有这个方案）

### 1.1 直接导火索：一次线上数据不一致

2026-08-16，小程序通过接口拉取资产 `9b79862b-f199-457b-9889-0f2268272a5b`（单人床）时，**只拿到 3D（preview/render GLB），拿不到 `plan_2d`/`preview_lod2`**。排查结论：

- 派生产物表 `design_asset_artifacts` 里 `plan_2d`、`preview_lod2` **都已派生出来**（管理端预览可见，因管理端读 artifacts）。
- 但 catalog 表 `design_asset_lods` 里**只有 `preview`/`render` 两行**，缺 `plan_2d`/`preview_lod2`（场景编译只读 lods）。
- 根因：这两个资产是在「`_sync_catalog_lods` 增加 `plan_2d`/`preview_lod2` 映射」**之前**派生的，旧任务的投影没有覆盖新 purpose，需手工回填。
- 更隐蔽的是：即便回填后，已编译的 `compiled_scene_artifacts` 缓存（按 `(snapshot_id, artifact_kind, compiler_version)` 命中即复用）仍返回旧 manifest，需手动失效。

**这次问题不是逻辑 bug，而是「双表 + 隐式自动投影」架构的固有脆弱点**：投影映射一变，存量就脱节，且无自动补偿机制。

### 1.2 双表的历史成因（为什么是现状）

`design_asset_lods` 与 `design_asset_artifacts` **不是同一时刻、同一意图设计的，而是两个时期需求各自生长的产物**：

| 维度 | `design_asset_lods`（catalog 时代，先有） | `design_asset_artifacts`（派生时代，后加） |
| --- | --- | --- |
| 诞生背景 | 早期「资产管理 + 手工运营」：运营手工上传各档 LOD，catalog 记录「当前生效哪份」 | 后期引入 FBX/OBJ 自动派生（ASSET-MODEL-003）：需记录一次任务实际产出的文件、质量度量、血缘、派生配置 |
| 语义 | **当前态**：唯一键 `(tenant, asset, purpose, content_version)`，可 upsert 覆盖 | **事实日志**：唯一键 `(tenant, derivation_job_id, purpose, variant)`，不可变、只增 |
| purpose 词汇 | `preview` / `render` / `plan_2d` / `preview_lod2`（catalog/编译视角） | `canonical` / `preview_lod1` / `preview_lod2` / `plan_2d` / `ai_control` / `appearance_ref`（派生器视角） |
| 读者 | 激活闸（旧路径）、场景编译器 `load_ready_design_assets` | 激活闸（`_readiness`，新路径）、管理端资产预览/审计 |

**接缝**：两张表词汇、粒度、读者都不同，于是有 `_sync_catalog_lods` 这层「投影器」把派生事实翻译成 catalog 当前态。本次 bug 正出生在这条接缝上。

### 1.3 双表的两个真实设计债

1. **双命名**：`canonical`↔`render`、`preview_lod1`↔`preview` 纯属历史遗留，无存在必要，只增加翻译成本与出错面。
2. **隐式自动投影**：`_sync_catalog_lods` 是「魔法接缝」，改映射就要回填存量，且与编译缓存叠加后问题更隐蔽。

### 1.4 从「止血」到「根治」的决策过程

讨论中依次评估过四条路径：

1. **一次性回填脚本**（已执行，解决当下数据）——治标。
2. **`resync_catalog_lods` 批量重投影**（已实现 service 层）——仍是「事后补投影」，没消除接缝。
3. **审核节点投影**（审核通过才同步 lods）——把自动投影的触发点从「派生完」挪到「审核过」，消除「派生即生效」的魔法，但**没有消除双表分裂与双命名**。
4. **根治（本方案）**——废弃 `design_asset_lods`，让编译器与激活闸**同读 `design_asset_artifacts`**，统一命名，从结构上消除双表、双命名、投影接缝。

用户决策：采用根治方案，且要求**先把plans写清楚（含本背景）再动手**。

### 1.5 根治成立的前提（已与用户确认）

- **不存在「不走派生、运营直接登记外部链接」的 LOD**：所有 C 端资产都必须走派生（FBX/OBJ→GLB）。这是 `design_asset_lods` 能彻底废弃的关键前提——`artifacts` 表只装派生产物，装不下任意外部 URI。
- 现有 `service.add_design_asset_lod`（接受外部 `data.uri`）与 `operations.upload_lod`（运营手工上传文件）这两条「非派生写入 lods」的路径，随本方案**一并废弃**。

## 2. 目标与非目标

### 目标

- 单一产物事实源：`design_asset_artifacts` 成为唯一产物表。
- 统一命名：编译器/激活闸/契约统一使用派生词汇 `canonical`（渲染级）、`preview_lod1`（标准预览）、`preview_lod2`（轻量预览）、`plan_2d`（2D 俯视）；废弃 `render`/`preview` 别名。
- 生效控制收敛（精确表述）：C 端生效 = 资产 `ACTIVE`（人工审核闸，落在 version/asset 状态）+ 对应 `artifact` 行存在且 `quality_status=passed`（派生自动质检，非人审）。**人审闸只体现在 ACTIVE；artifacts 不可变、派生即置 passed，产物层不再叠加人审**（删除 `review()` 对 lods 的 quality_status 写入后，语义如此）。不再经过 lods 投影。
- 删除 `design_asset_lods` 表及其全部读写代码、上传接口、种子逻辑。

### 非目标

- 不改变派生转换器（converter）本身的产物种类、质量校验逻辑。
- 不改变派生任务的 Celery worker 触发/执行流程。
- 不引入「人工逐条挑选 artifact 生效」的管理端 UI（如后续有此诉求，另立任务评估）。
- 编译缓存的**命中判定逻辑**在 P5 修复（加 bindings 漂移校验），但**缓存表结构不改**（复用现有 `asset_bindings_hash` 列比对，无需加列/改键）。

## 3. 关键技术事实（实施依据）

### 3.1 字段覆盖：artifacts 可完整替代 lods 作为编译数据源

编译器 `_ready_lod` 从 lods 读取的字段，artifacts 均有对应：

| 编译器需要（`ReadyLod`） | lods 字段 | artifacts 对应 |
| --- | --- | --- |
| `id` | `id` | `id` |
| `purpose` | `purpose` | `purpose`（新命名） |
| `uri` | `uri`（`storage://...`） | `f"storage://{object_path}"` 推导 |
| `content_hash` | `content_hash` | `content_hash` |
| `content_version` | `content_version` | 经 `design_asset_version_id` 关联 version 的 `content_version` |
| `format` | `format` | `format` |
| `byte_size` | `byte_size` | `byte_size` |

结论：**无字段缺口**，编译器可直接改读 artifacts。

### 3.2 命名映射（统一前后）

| 语义 | 旧（lods / 契约兼容字段） | 新（artifacts，统一后） |
| --- | --- | --- |
| 渲染级主模型 | `render` | `canonical` |
| 标准移动预览 | `preview`（契约里 ≡ `preview_lod1`） | `preview_lod1` |
| 轻量移动预览 | `preview_lod2` | `preview_lod2`（不变） |
| 2D 俯视贴图 | `plan_2d` | `plan_2d`（不变） |

manifest `furniture_bindings[]` 现有字段：`preview_lod`（≡lod1，兼容字段）、`render_lod`（≡canonical）、`preview_lod1`、`preview_lod2`、`plan_2d`。统一后建议**保留 `preview_lod1`/`preview_lod2`/`plan_2d`，将 `preview_lod`/`render_lod` 标记废弃**（见 §6 契约策略）。

### 3.3 lods 全部读写方（废弃影响面）

代码真实读写方（不含文档/生成产物）：

- `scene_compiler/catalog.py` — 编译器读取（核心，**直读 lods**）。
- `design_assets/service.py` — **隐藏读取方**：`list_active_design_assets`（编译器入口 `catalog.load_ready_design_assets` 的上游）经 `_is_resolver_ready_design` → `design_asset_integrity_issue` 间接用 lods 闸资产；另有 `add_design_asset_lod`（外部 URI 登记）。这意味着编译链路读 lods 有**两处**（catalog.py 直读 + service.py 经 integrity 间读），切换必须同批，见 §4 缺陷修订。
- `design_assets/operations.py` — 激活展示、`_lods`、`upload_lod`、缺失用途展示、**`review()` 的 lods 循环置 quality_status**（见缺陷修订）。
- `design_assets/integrity.py` — `lods_by_purpose`（编译完整性闸，被 service.py 与编译入口共用）。
- `design_assets/schemas.py` — `DesignAssetLodCreate` / `DesignAssetLodView`。
- `design_assets/__init__.py` — 导出 `DesignAssetLod`。
- `design_assets/seed.py` + `scripts/promote_seed_furniture_assets.py` — 种子造 lods（外部 URI，`content_hash=None`，**无对应 artifact**）。
- `design_assets/derivation_service.py` — `_sync_catalog_lods` / `resync_catalog_lods`（待删）。
- `apps/admin-web` — LOD 上传/展示 UI、`../development/api-integration/client.ts` 类型、`scripts/validate-ui-contract.mjs`。
- DB：`db/models.py`（若 lods 在此有映射）、migrations（`260718_design_asset_catalog`、`260802_design_asset_ops`、`260803_reconcile_design_asset_active_state` 等历史建表/引用 lods 的迁移）。
- 测试：`test_derivation_service`、`test_catalog`、`test_structure_layout`、`test_seed`、`db/test_models` 等。

> **T6 利好证据**：`apps/admin-web/scripts/validate-ui-contract.mjs` 已把 `uploadDesignAssetLod` 列入 forbidden、且要求出现 `preview_lod1`——说明管理端 UI 契约本就在朝「废弃上传 + 统一新命名」方向演进，T6 的管理端改造与现有契约校验一致，非逆势。

## 4. 实施任务分解

> 依赖顺序即实施顺序。**注意：经评审，T1+T2+T4 必须同批实施**（见下方说明），不可拆分独立验证。

### 关键依赖修订（评审缺陷 2 + 中等问题 3）

编译链路读 lods 有**两处**：`catalog.py` 直读（原 T1）+ `service.py` 经 `design_asset_integrity_issue` 间接闸（原 T2）。`catalog.load_ready_design_assets` 的上游 `service.list_active_design_assets` 内部就经 `_is_resolver_ready_design` → `integrity` 用 lods 闸资产。因此**只切 catalog.py 而不切 integrity/service，资产仍被 lods 闸住，编译切换无法独立验证**。同时种子（原 T4）若不提前改造，编译器切换后本地/联调环境样本资产全 unresolved（空窗）。

**故 T1/T2/T4 合并为同一批「编译读侧切换」（下称 P1），一次实施、一次验证、一次回滚。** 原「每个任务独立验证」的前提对这三者不成立，已修正。

### P1：编译读侧切换（T1+T2+T4 同批）

- 文件：`scene_compiler/catalog.py`、`scene_compiler/assets.py`、`design_assets/integrity.py`、`design_assets/service.py`、`design_assets/operations.py`、`design_assets/seed.py`、`scripts/promote_seed_furniture_assets.py`
- 内容：
  - **编译器数据源切换**：`load_ready_design_assets` 改为按 `design_asset_version_id` 关联当前 `content_version`，从 `design_asset_artifacts` 挑 `quality_status=passed` 且未删除的 `canonical`/`preview_lod1`/`preview_lod2`/`plan_2d`。
  - **多 profile/多任务消歧（评审缺陷 1，必须实现）**：artifacts 唯一键按 `derivation_job_id`，而 job 唯一键含 `profile_hash`——**派生配置升级后同一版本可合法产生第二套 passed artifacts**（同 version+同 purpose 多行）。
    - **重要修正（v3，评审缺陷）**：下发/编译路径**不得硬过滤当前 profile**。若硬过滤 `profile_hash == derivation_profile_hash()`，派生配置一升级，所有存量已激活资产的旧 profile 产物会被全部过滤 → C 端家具瞬间全 unresolved（与 §1.1「存量全灭」同坑）。激活闸 `_readiness` 过滤当前 profile 是对的（闸**新激活**）；但**下发路径要宽容**。
    - 编译器/下发消歧规则（写死，v3 定稿修正顺序）：
      1. 取该资产 **active version** 下 `status` 为成功（`awaiting_review`/`completed`）的任务；若其中存在 **当前 profile** 的成功任务，**只在该集合内挑**；否则回退到全部成功任务（宽容兜底，保证 profile 升级不黑屏）；
      2. 在候选集合中按 `finished_at` 取**最新**；
      3. 仍并列时按 artifact `id` 排序取首（保证确定性）。
    - 说明：正常时间线（profile 只前进）下与「最新优先」行为一致；分歧只在 **profile 回滚**场景——此时「当前 profile 优先」正确（回滚后旧 profile 任务更旧，若按「最新优先」会继续下发被回滚掉的产物，违背回滚意图）。
    - 效果：与现状（lods 不记 profile、升级后旧产物继续下发）行为等价，且消歧确定、回滚安全。
    - 消歧逻辑抽为共享 helper（编译器与 integrity 共用，避免两处各写一份再分裂）。
  - **注意职责分离**：「激活闸严格（当前 profile）」与「下发路径宽容（最新成功任务）」是两套不同口径——`_readiness`（operations，闸新激活）维持现状不动；上述消歧仅用于 P1 的编译/下发读侧。
  - **integrity/service 同切**：`integrity.lods_by_purpose` 改查 artifacts（复用上述消歧 helper）；`service._is_resolver_ready_design`/`_assert_design_asset_activatable` 经 integrity 走到 artifacts；删 `service.add_design_asset_lod`；删 `operations.upload_lod` **方法本体**（v3 小问题：本体归属此处，路由层删除在 P2）。
  - **`review()` 的 lods 写入删除（评审中等问题 1）**：`operations.review()` 当前循环把该版本所有 lods 置 `quality_status=decision`（`operations.py:782-784`）。废弃 lods 后此循环删除；**人审结论只落在 `version.quality_status` / 后续 `asset` 状态上**（artifacts 不可变、派生即 `passed`，不再在产物层叠加人审）。`operations._lods`、`missing_purposes` 展示改为读 artifacts。
  - **种子改造**：`seed.py` 不再造外部 URI lods（种子行本就无对应 artifact）；如需本地样本，改为造 artifacts 或走派生。
  - 完整性闸：资产 ready 需 `canonical` + `preview_lod1`（替代原 `render`+`preview`）；`preview_lod2`/`plan_2d` 维持可选下发。
  - `ReadyDesignAsset.preview_lod` ← `preview_lod1`，`render_lod` ← `canonical`（保持 `ReadyDesignAsset` 字段名不变，仅改数据源与 purpose 映射）。
- 验证：`test_catalog.py`/`test_seed.py` 改为 seed artifacts 断言；`scene_compiler` + `design_assets` 全套测试通过；**新增用例锁定多 profile 消歧**（同 version 两套不同 profile 的 passed artifacts，编译器挑当前 profile 最新任务）。
- 回滚：整批 revert，恢复 lods 读取。

**P1 实施记录（2026-08-16 完成）**：

- 新增 `apps/../development/api-integration/app/domains/design_assets/active_artifacts.py`：`resolve_active_artifacts()` 统一消歧（当前 profile 优先 → finished_at 最新 → id 排序；无当前 profile 回退全部成功任务），供 catalog/integrity 共用。
- `integrity.py`：删除 `lods_by_purpose`，完整性闸改读 artifacts（canonical + preview_lod1）。
- `service.py`：删除 `add_design_asset_lod`；`_is_resolver_ready_design`/`_assert_design_asset_activatable` 经 integrity 走到 artifacts。
- `operations.py`：删除 `upload_lod` 方法本体与路由 `upload_design_asset_lod`；删除 `review()` 的 lods quality_status 循环；`_version_view` 的 lods 列表改由 artifacts 构造；`missing_purposes`/`_activation_issue` 改读 artifacts；新增 `ARTIFACT_PURPOSES` 常量集替代 `LOD_PURPOSES` 做激活/missing 检查；删除 `_lods` 方法与资产删除时的 lods 级联。
- `seed.py`：停止创建 `DesignAssetLod`；seed 资产仅保留 DesignAsset + Version，作为本地 draft 样本。
- `scripts/promote_seed_furniture_assets.py`：整体废弃并删除（依赖 lods 写入）。
- 测试：`tests/domains/design_assets/_ready_asset.py` 新增共享 helper；`test_catalog.py` 改为 artifacts 断言并新增多 profile 消歧用例；`test_seed.py` 去除 lods 断言并改为验证「无 artifacts 的 active seed 资产不进 resolver」；`test_structure_layout.py` 改用 helper；`test_design_asset_operations_routes.py` 改为直接 seed artifacts 驱动激活。
- 验证：`uv run pytest` 全量 2353 passed；`ruff check app scripts` 通过。

### P2：删除派生投影与 catalog LOD 写入路径（原 T3）

- 文件：`design_assets/derivation_service.py`、`design_assets/schemas.py`、`design_assets/router.py`、`design_assets/__init__.py`
- 内容：删 `_sync_catalog_lods`、`resync_catalog_lods`、`_CATALOG_LOD_SOURCES`；删 `schemas.DesignAssetLodCreate`、`__init__` 的 `DesignAssetLod` 导出。
- **`DesignAssetLodView` 保留到 P4**（实施修正）：该 schema 是 `DesignAssetVersionView.lods` 响应字段的类型，P1 已把 `lods` 内容改为从 artifacts 映射，但字段本身仍是现行契约；从响应删除属 P4 的契约 major 变更，故 P2 不删 `DesignAssetLodView`。
- 前置：P1 已切走所有 lods 读方。
- 验证：派生 worker 测试通过；相关路由测试移除/更新；全仓库无 `DesignAssetLod` 代码引用（除 models 定义与 migration 历史，表本身 P3 删）。

**P2 实施记录（已完成）**：
- `derivation_service.py`：删 `_sync_catalog_lods`、`resync_catalog_lods`、`_CATALOG_LOD_SOURCES`，及 `_finalize` 中的同步调用；删因此不再被引用的 `DerivationJobNotFoundError`/`DerivationJobNotTerminalError` 与 `DesignAssetLod` 导入。
- `schemas.py`：删 `DesignAssetLodCreate`（手工上传请求体，已随 P1 路由删除失去引用）。
- `__init__.py`：移除 `DesignAssetLod` 导出。
- 测试：`test_derivation_service.py` 删 `test_run_syncs_preview_and_render_catalog_lods`、`test_resync_catalog_lods_backfills_and_is_idempotent`、`test_resync_catalog_lods_rejects_non_terminal_job` 三个投影用例，替换为 `test_run_writes_artifacts_without_catalog_lod_projection`（断言派生只写 artifacts、不产生任何 catalog LOD 投影行）；端到端用例 docstring 去除对 `_sync_catalog_lods` 的引用。
- 说明：`upload_design_asset_lod` 路由已于 P1 删除；`DesignAssetLodView` 按上条保留到 P4；`DesignAssetLod` model 保留到 P3 删表。
- 验证：`uv run ruff check app tests` 通过；`uv run pytest` 全量 2352 passed（净减 1：删 3 个投影用例、新增 1 个 artifacts 用例）。

### P3：DB migration 废弃 lods 表（原 T5）

- 文件：`db/migrations/versions/<new>_drop_design_asset_lods.py`、`db/models.py`（如有映射）
- 内容：
  - **数据处置**：现有派生投影的 lods 行（含 2026-08-16 回填的 4 行）其源 artifacts 已存在 → 无需迁移。**种子行豁免（评审中等问题 2）**：seed 造的外部 URI lods（`content_hash=None`）永远没有对应 artifact，属预期无源、随表弃——核验查询需写明「豁免种子行」，只核验「派生来源的 lods 行均有对应 artifact」。
  - **分两阶段**（开放问题 1 已定为两阶段）：先 `2608xx_deprecate`（保留表、代码不再引用）→ 观察一个发布周期无引用 → 再 `2608xx_drop`。
- 前置：P2 已删所有代码引用。
- 验证：`alembic upgrade head` 通过；`db/test_models` 通过。

**P3 实施记录（第一阶段 deprecate 已完成，第二阶段 drop 待一个发布周期后）**：
- 新增 migration `260816_retire_design_lods`（no-op，仅登记废弃与数据处置说明；物理表保留一个发布周期）。注：revision ID 须 ≤32 字符（`alembic_version.version_num` 为 varchar(32)），故用短名。
- 删除 `design_assets/models.py` 的 `DesignAssetLod` 类与 `db/models.py` 的对应 re-export —— 代码层面再无任何 `design_asset_lods` 引用（编译读侧/激活闸/运维视图在 P1 已改读 artifacts）。
- `test_derivation_service.py` 的投影断言改为 `assert "design_asset_lods" not in Base.metadata.tables`。
- 验证：`ruff check app tests` 通过；`pytest tests/domains/design_assets tests/domains/scene_compiler tests/domains/floorplans` 72 passed；`alembic upgrade head` 通过（head=`260816_retire_design_lods`）。
- 待办：第二阶段 `2608xx_drop` 按计划在观察一个发布周期无引用后另行落地（配合 P4「彻底改干净、不留历史包袱」定案，drop 时无需保留 seed 豁免查询，直接整表删除）。

### P4：契约 major 变更与管理端改造（原 T6）

- 文件：`packages/api-client`、`apps/admin-web`、`docs/development/api-integration/miniapp-integration.md`
- 内容：
  - 删除 `DesignAssetLodView`/上传接口契约；manifest binding 以 `preview_lod1`/`preview_lod2`/`plan_2d` 为准。
  - **deprecated 字段的 purpose 值（评审缺陷 3，写死）**：保留的兼容字段 `preview_lod`/`render_lod` 内的 `LodBinding.purpose` 值**继续填旧值 `"preview"`/`"render"`**，**不改**为新词汇。理由：改值本身属破坏性枚举变更（AGENTS.md §8），与「deprecated 字段先保留、语义不变」承诺冲突；新字段 `preview_lod1`/`preview_lod2`/`plan_2d` 的 purpose 用新词汇。两套词汇在兼容字段与新字段间并存一个 major 周期，待物理移除兼容字段时统一（下一个 major）。
  - 契约包版本 **0.2.0 → 0.3.0**（0.x 阶段 minor 即 breaking，npm semver 惯例；`1.0.0` 留到小程序正式上线、对外承诺契约稳定时）。
  - 管理端 LOD 上传/展示 UI 下线，改为 artifacts 展示（与 `validate-ui-contract.mjs` 现有 forbidden/require 一致）。
- 验证：OpenAPI 导出、`api-client` 重生成、漂移检查、`admin-web` typecheck + `validate:ui`。

**P4 实施记录（已完成）**：
- 后端契约：删 `DesignAssetVersionView.lods` 响应字段与 `schemas.DesignAssetLodView`；`operations._version_view` 移除 `lods` 构造（ artifacts 展示已在 `artifacts` 字段）。
- seed 彻底移除（Q3 定案）：删 `seed.py`、`scripts/seed_design_assets.py`、`test_seed.py`；删 integrity 的 `matches_seed_identity`/`is_seed_lifecycle_draft`/`is_original_seed_state`；删 constants 的 `SEED_CONTENT_VERSION`/`SEED_SOURCE_REGISTRY`/`FURNITURE_MODEL_BASE_URL`。
- 管理端（Q4 定案）：`detail.vue` 移除「历史交付文件」LOD 折叠区、`legacyPurposeLabel` 及全部 `lod-*` CSS；artifacts 表格（既有）即为只读展示。同步 `validate-ui-contract.mjs`：移除 `required` 中的「历史交付文件」（与计划「forbidden/require 一致」对齐）。
- 契约包 0.2.0 → 0.3.0：OpenAPI 导出、`api-client` 重生成（openapi.json / schema.d.ts 已无 `lods`/`DesignAssetLodView`）。
- 验证：`ruff check app tests scripts` 通过；受影响后端域 119 passed；`api-client` typecheck 通过；`check:openapi-drift` 通过；`admin-web` typecheck 通过；`validate:ui` 通过。
- 兼容说明：manifest binding 的 `preview_lod`/`render_lod` deprecated 别名**仍保留**（`purpose` 填旧值 `"preview"`/`"render"`），物理移除排下一个 major；本次删的是运维视图的 `lods` 字段（管理端契约），非小程序 manifest。

### P5：编译缓存滞后修复 + 失效与回归（原 T7，v3 扩范围）

- 背景（v3 新增，原事故第二成因）：`_get_artifact` 命中判定只按 `(tenant, snapshot_id, kind, compiler_version)`，**不重算 `asset_bindings_hash`**——目录/资产状态变化（如运营激活某资产）后，已编译快照永远返回旧 manifest（如该家具仍 unresolved）。本次事故中「回填后仍需手动删缓存」即此因。本方案不只递增版本做一次性失效，而是**结构性修复**。
- 内容：
  - **缓存命中加 bindings 漂移校验**：`_get_artifact` 命中后，用当前 `ready_assets` 重算该快照的 `asset_bindings_hash`，与缓存行比对；**漂移则视为未命中、重编译**（而非返回旧 manifest）。代价：每次命中多一次目录查询 + 一次 hash 计算，可接受（预览/编译本就非高频路径）。
    - 实现要点：重算需复现编译时的 binding 生成输入（同 `resolve_furniture_bindings` 口径），抽取为可复用函数；`compile_input_hash` 已含 `asset_bindings_hash`，直接比对缓存行的 `asset_bindings_hash` 即可，无需改缓存表结构。
  - `COMPILER_VERSION` 递增（v8→v9），令历史缓存在新版本下整体重编译出统一命名结构。
  - 全量回归 + 端到端验证真实资产三产物下发。
- 验证：`uv run pytest`、`ruff`、`alembic upgrade head`、OpenAPI 链路、端到端编译验证；**新增用例：资产激活状态变化后，同一快照再次请求返回重编译的新 manifest（不再 stuck 旧 binding）**。

**P5 实施记录（已完成）**：
- 缓存命中加 bindings 漂移校验：新增 `SceneCompilerService._get_fresh_artifact`（命中后 `load_spec` + `load_ready_design_assets` + 重算 `asset_bindings_hash` 与缓存行比对），两个主缓存命中入口（`ensure_preview_artifact`、`ensure_room_preview_artifact`）改用它；`_compile_for_snapshot` 内 IntegrityError 竞态兜底保留原样（同事务并发，不重复重算）。
- 复用口径抽取：`compiler.py` 新增 `compute_furniture_bindings_hash(spec, ready_assets=...)`，与 `compile_preview_scene` 共用 `resolve_furniture_bindings`+`compile_bindings_hash`，保证漂移校验与编译口径一致。
- **关键缺陷修复（实施中发现）**：唯一约束 `uq_...(tenant,snapshot,kind,compiler_version)` 导致漂移后重编译的新行撞旧行 → IntegrityError → 落入竞态兜底返回旧 manifest。已在漂移分支删除过期行（`delete`+`flush`）再重编译。
- `COMPILER_VERSION` v8→v9：历史缓存整体失效，重编译出统一命名结构。
- 新增回归用例 `test_room_preview_recompiles_when_catalog_changes`：空目录编译（binding unresolved）→ 上线匹配 slot 的 storage 资产 → 二次请求 `reused=False`、新 artifact_id、`asset_bindings_hash` 变化、binding 变 `resolved`。
- 验证：`ruff check app tests scripts` 通过；scene_compiler/design_assets/floorplans + 相关路由 122 passed；**全量回归 2344 passed / 0 failed**。

## 5. 验证方式

- `cd apps/api && uv run pytest`（全量，重点 design_assets / scene_compiler / floorplans / db）
- `cd apps/api && uv run ruff check .`
- `cd apps/api && uv run alembic upgrade head`
- OpenAPI 导出 + `npm --workspace packages/api-client run generate && npm run check:openapi-drift`
- `npm run typecheck:admin`
- 端到端：派生一个资产 → 审核激活 → preview-artifact 返回统一命名的三产物签名 URL。

## 6. 契约与兼容策略

- **破坏性变更清单**：删除 `POST .../lods/{purpose}` 上传接口；删除 `DesignAssetLodView`；manifest binding 的 `preview_lod`/`render_lod` 进入废弃流程。
- **版本策略**：契约包 **0.2.0 → 0.3.0**（0.x 阶段按 npm semver 惯例，minor 即 breaking；`1.0.0` 留到小程序正式上线、对外承诺契约稳定时再用）。小程序侧固定精确版本，需协调升级窗口；`preview_lod`/`render_lod` 在 0.3.0 内先保留为 deprecated 别名，物理移除再排后续版本。
- **兼容窗口**：发布前平台维持线上当前版与待发布版向后兼容，待小程序升级后再移除废弃字段。

## 7. 回滚与风险

| 风险 | 影响 | 缓解 / 回滚 |
| --- | --- | --- |
| drop `design_asset_lods` 不可逆 | 误删无源数据 | P3 核验「派生来源 lods 行均有对应 artifact」（**豁免种子行**，种子外部 URI 行无源属预期）；分两阶段（先 deprecate 观察，再 drop）；drop 前备份表 |
| 契约 major 破坏小程序 | C 端拉取失败 | 保留 deprecated 字段一个周期；协调升级窗口；发布走受保护环境审批 |
| 编译器切换数据源漏 purpose | 资产变 unresolved | P1 用测试锁定「ready 需 canonical+preview_lod1」；端到端验证 |
| **多 profile 多任务挑错产物** | 编译器挑到旧 profile 产物 | P1 消歧规则写死（**当前 profile 优先（无则回退全部成功任务）→ finished_at 最新 → id 排序**；下发路径不硬过滤 profile 到「无则空」，避免升级黑屏），共享 helper + 专项测试 |
| **派生 profile 升级黑屏**（v3 修复） | 下发硬过滤当前 profile → 升级后存量全 unresolved | P1 消歧：下发按「最新成功任务」不限 profile；仅激活闸 `_readiness` 用当前 profile |
| **编译缓存返回旧 manifest**（v3 纳入） | 资产激活/目录变化后快照 stuck 旧 binding | P5 命中时重算 `asset_bindings_hash` 比对，漂移即重编译；另递增 `COMPILER_VERSION` 强制全量重编译 |
| 种子/外部 URI 资产无法编译 | 本地样本失效 | P1 同批改造种子；确认无生产外部 URI 资产（前提 §1.5） |

## 8. 开放问题（全部已定案）

1. ~~`design_asset_lods` 分两阶段还是单次 drop~~ → **已定：两阶段**（先 deprecate 观察一发布周期，再 drop）。
2. ~~契约版本号~~ → **已定：0.2.0 → 0.3.0**（0.x 阶段 minor 即 breaking；`1.0.0` 留到小程序正式上线、对外承诺契约稳定时）。
3. ~~种子样本是否保留~~ → **已定（2026-08-16，按「彻底改干净、不留历史包袱」）：彻底移除**。seed 外部 URI 样本在纯 artifacts 下发下永远无源、无法激活，属死数据；integrity 的 seed 特判（`is_seed_lifecycle_draft`/`matches_seed_identity`/`is_original_seed_state`）正是历史包袱本体。删除 `seed.py`、`scripts/seed_design_assets.py`、integrity seed 函数与相关测试；drop 阶段整表删 `design_asset_lods`，无需 seed 豁免查询。需要样本时走真实派生（`_ready_asset.py` 为范式）。
4. ~~管理端是否保留 artifacts 只读页~~ → **已定（2026-08-16）：保留 artifacts 只读展示，下线 LOD 概念**。派生-审核工作流需要看到版本的 artifacts 清单与质检状态，否则运营审核黑盒；管理端把原「LOD 列表」展示改为读 `DesignAssetVersionView.artifacts`（换数据源，非新功能），LOD 上传/展示 UI 随 `lods` 响应字段一并删除。

## 9. 与既有文档的关系

- 本方案取代并超越 `2026-08-16-miniapp-design-asset-delivery-implementation-plan.md` 中「`_sync_catalog_lods` 投影」的过渡设计；该计划中已实现的 manifest 三产物字段（`preview_lod1`/`preview_lod2`/`plan_2d`）在统一命名后**继续沿用**，无需回退。
- `2026-08-16-task-ASSET-MODEL-B-derived-preview-lod-implementation-plan.md` 中「派生同步 preview/render LOD 以同时满足两闸」的描述，在本方案落地后失效（两闸同读 artifacts，无需同步）。

## 10. 修订记录（v1 → v2，评审后）

| # | 级别 | 缺陷 | 修订 |
| --- | --- | --- | --- |
| 1 | 重要 | 多任务/多 profile 歧义未处理：profile 升级后同 version+purpose 可有多套 passed artifacts，编译器读方需消歧 | P1 补消歧规则（当前 profile → 最新任务 → id 排序），抽共享 helper + 专项测试 |
| 2 | 重要 | T1/T2 非独立可验证：编译链路读 lods 有 catalog.py 直读 + service.py 经 integrity 间读两处 | T1+T2+T4 合并为 P1 同批实施；§4 开头补依赖说明 |
| 3 | 重要 | §6 deprecated 字段的 `purpose` 填值未写死（改不改值都各有利弊） | P4 写死：兼容字段 purpose 续填旧值 `preview`/`render`，新字段用新词汇，并存一个周期 |
| 4 | 中等 | `review()` 的 lods quality_status 写入未点名；「生效控制」表述易误读为产物层有人审闸 | P1 明确删除 `review()` 的 lods 循环（`operations.py:782-784`）；§2 改写精确（人审闸只在 ACTIVE） |
| 5 | 中等 | P3 核验查询会被种子行卡住（种子外部 URI 无对应 artifact） | P3 核验写明豁免种子行 |
| 6 | 中等 | 任务顺序：种子改造若不提前，编译切换后样本资产空窗 | 种子改造并入 P1 同批 |
| 7 | 小 | §3.3 漏 `service.py` 隐藏读取方、`__init__.py`、`validate-ui-contract.mjs` | §3.3 补全；补 T6 利好证据（validate 脚本已 forbid 上传、要求 preview_lod1） |
| 8 | 评审定案 | 开放问题 1（两阶段）、2（0.3.0） | §8 标记已定案，§6/§7 同步 |

## 11. 修订记录（v2 → v3，第二轮评审后）

第二轮评审结论：v1 的 8 项修订全部到位、引用核实无误（`service.py` 隐藏读取方调用链、`operations.py:782-784` review 循环、`validate-ui-contract.mjs` T6 证据均准确）。但发现 **1 个 v2 新引入的重要缺陷** + **1 个原事故第二成因未解决**。

| # | 级别 | 缺陷 | 修订 |
| --- | --- | --- | --- |
| 1 | **重要（v2 新引入）** | P1 消歧规则第 1 步「硬过滤当前 profile_hash」会造成**派生 profile 升级 = 全目录黑屏**：升级后存量已激活资产的旧 profile 产物被全过滤 → C 端瞬间 unresolved。现状 lods 不记 profile、对升级免疫；此规则反而更脆弱，且与 §1.1「存量全灭」同坑 | 消歧规则改为「**激活闸严格、下发路径宽容**」：下发取该资产 active version 最近一次成功任务的 artifacts（**不限 profile**），新旧并存时优先当前 profile，并列按 id 排序。仅 `_readiness`（闸新激活）维持当前 profile 口径 |
| 2 | **重要（原事故第二成因）** | 编译缓存滞后：`_get_artifact` 命中判定只按 `(tenant, snapshot_id, kind, compiler_version)`，**不重算 `asset_bindings_hash`**。资产激活/目录变化后，已编译快照永远返回旧 manifest。原方案只在 P5 递增版本做一次性失效，未结构性解决，同类事故会复发 | **纳入范围（非残留）**：P5 扩为「命中时重算当前 ready_assets 的 `asset_bindings_hash` 与缓存行比对，漂移即重编译」。复用现有 `asset_bindings_hash` 列，不改缓存表结构。§2 非目标同步修正；§7 风险表新增两行 |
| 3 | 小 | `operations.upload_lod` **方法本体**删除未明确归属 | P1 点名本体（路由层删除仍在 P2） |
| 4 | 小 | §3.3 migration 清单漏 `260803_reconcile_design_asset_active_state` | §3.3 列全 |
| 5 | 小（v3 定稿前最后一处） | 消歧规则 1、2 顺序自相矛盾：规则 1 已唯一选出任务，规则 2 不可达；且「最新优先」在 **profile 回滚**场景会继续下发被回滚掉的产物 | §4 P1 与 §7 风险表统一改为「**当前 profile 优先（无则回退全部成功任务）→ finished_at 最新 → id 排序**」，正常时间线行为不变、回滚场景正确 |

**彻底性结论（诚实口径）**：成因 1（双表+隐式投影）彻底解决；成因 2（编译缓存对目录变化不敏感）经本次 v3 修订**纳入 P5 结构性修复**，不再记为残留。两成因均在本方案范围内根治。
