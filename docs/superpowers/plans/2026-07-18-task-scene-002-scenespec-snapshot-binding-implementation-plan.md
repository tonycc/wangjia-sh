# SCENE-002 SceneSpecSnapshot 持久化与渲染场景冻结绑定实施计划

- 日期：2026-07-18
- 任务编号：SCENE-002
- 任务名称：SceneSpecSnapshot 持久化与渲染场景冻结绑定
- 状态：已完成
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 前置任务：[SCENE-001 SceneSpecV1 契约与影子 Builder](2026-07-18-task-scene-001-scenespec-v1-shadow-builder-implementation-plan.md)

## 1. 任务目标

在保持现有微信小程序请求、外部 API 响应、配额、幂等、任务状态、场景租约和正式 AI 渲染行为不变的前提下，为每个 `RenderScene` 构建并持久化不可变 `SceneSpecSnapshot`。

渲染任务创建事务必须同时冻结当前结构、逐空间家具布局、用户家具覆盖版本、风格配置和机位；事务提交后再修改家具覆盖、风格模板或请求外部状态，不得改变已绑定快照。该快照先作为旁路权威输入保存，当前 worker 在本任务中仍沿用旧主链，后续 `COMPILER-001` 再切换消费方。

## 2. 本次范围

### 包含

- 新增 `SceneSpecSnapshot` SQLAlchemy model 与 Alembic migration；
- `RenderScene.scene_spec_snapshot_id` 可空唯一外键（历史行兼容）；
- `SceneSpecSnapshotService`：create / get / load（读取重验 content hash）；
- `freeze_job_scenes`：创建任务时逐场景装配并绑定快照；
- 接入 `RenderJobService.create_render_job`（扣配额与 outbox 之前）；
- 领域与集成测试（绑定、机位来源、风格后改不漂移、幂等、历史 NULL、房间严格匹配、旧槽位兼容、冻结失败回滚）。

### 不包含

- 切换 `RenderPipeline` / worker 消费 SceneSpecSnapshot；
- 向外部 API / OpenAPI 暴露快照正文或内部外键；
- 小程序读取 SceneSpec；
- GLB 编译、PBR 渲染、GPU 或渲染器选型；
- 资产目录解析（家具保持 unresolved）；
- 变更配额规则、状态机或资产选择行为。

## 3. 架构决议：按 RenderScene 逐空间绑定

```text
RenderJob
└── RenderScene（每个目标空间/视角一条）
    └── scene_spec_snapshot_id → SceneSpecSnapshot（一个 SceneSpecV1）
```

- 一个新建 `RenderScene` 必须绑定一个快照；
- 历史 `RenderScene` 允许 `scene_spec_snapshot_id = NULL`；
- 不向外部 API 暴露快照正文或内部外键；
- 多空间任务通过场景快照集合完成整单冻结。

## 4. 计划涉及文件

预计新增：

```text
apps/api/app/db/migrations/versions/260718_scene_spec_snapshots.py
apps/api/app/domains/scenes/service.py
apps/api/app/domains/scenes/freezing.py
apps/api/tests/domains/scenes/test_scene_spec_snapshot_service.py
apps/api/tests/domains/scenes/test_scene_spec_freezing.py
```

预计修改：

```text
apps/api/app/db/models.py
apps/api/app/domains/scenes/__init__.py
apps/api/app/domains/scenes/validation.py
apps/api/app/domains/rendering/service.py
apps/api/app/domains/rendering/router.py
apps/api/app/domains/rendering/perspective.py
apps/api/app/domains/rendering/pipeline.py
apps/api/app/domains/rendering/control_maps.py
apps/api/tests/db/test_models.py
apps/api/tests/domains/test_control_maps.py
```

预计只读复用：

```text
apps/api/app/domains/scenes/builder.py
apps/api/app/domains/scenes/canonical.py
apps/api/app/domains/scenes/schemas.py
apps/api/app/domains/rendering/furniture_layout.py
apps/api/app/domains/rendering/structure_validation.py
```

## 5. 数据模型

### SceneSpecSnapshot（insert-only）

- `id`、`tenant_id`
- `structure_snapshot_id`、`target_room_id`
- `schema_version`、`canonical_rules_version`
- `content_hash`、`canonical_json`
- `revision`、`created_at`
- 无 `updated_at`（不可变）
- 索引：`(tenant_id, content_hash)`

### RenderScene

- `scene_spec_snapshot_id`：可空 FK → `scene_spec_snapshots.id`
- 唯一约束：`uq_render_scenes_scene_spec_snapshot_id`（一场景一快照）

## 6. 冻结流程

在 `create_render_job` 事务内、扣配额与写 outbox 之前：

1. 解析 `StructureSnapshot` → `SpatialModel`，计算 `layout_structure_hash`；
2. 加载用户 `FurnitureLayoutOverride`（hash 不匹配则忽略）；
3. 对每个 `RenderScene`：
   - **按 `structure_room_id` 精确匹配房间**（冻结路径内查找，不用共享 `select_target_room` 回退）；
   - `solve_room_layout`（含 fixed_items）；
   - 将 `user_override_slot_ids` **收敛为布局中仍存在的槽位**（兼容已退出 catalog 的旧 slot）；
   - `build_scene_spec` → `SceneSpecSnapshotService.create` → 绑定外键；
4. 任一场景失败 → `SceneSpecFreezeError`，创建事务显式 rollback；
5. 成功后扣配额、写 outbox、commit。

路由仅将 `CLIENT_SCENE_SPEC_FREEZE_CODES` 中可归因于输入的冻结错误映射为 HTTP 422；`scene_spec_build_failed` 等服务端故障返回 HTTP 500 并记录结构化日志。

## 7. 开发步骤

- [x] 步骤 1：先补失败测试，覆盖快照 model、canonical 文本、hash 重验、租户隔离和不可变语义。
- [x] 步骤 2：新增 SQLAlchemy model 和 Alembic migration，包含历史行兼容、索引、唯一约束和 downgrade。
- [x] 步骤 3：实现 `SceneSpecSnapshotService` 的 create/get/load，读取时重建并完整校验 SceneSpec。
- [x] 步骤 4：实现逐 RenderScene 的冻结装配服务，复用结构 hash、布局求解、用户覆盖 revision、风格和机位语义。
- [x] 步骤 5：将冻结流程接入 `RenderJobService.create_render_job` 的现有事务，在扣配额和 outbox 前完成全部快照；失败显式 rollback。
- [x] 步骤 6：补齐多空间一场景一快照、风格后改不漂移、不同机位、幂等不重复、历史 NULL、房间严格匹配、旧槽位兼容和冻结回滚测试。
- [x] 步骤 7：验证现有 API 响应与 worker 主链不变；OpenAPI 不得产生漂移。
- [x] 步骤 8：运行 migration、pytest、ruff、OpenAPI drift 和差异检查。
- [x] 步骤 9：验证全部通过后同步更新本计划、总体迁移计划和主实施计划状态。

## 8. 测试与验证

至少执行：

```sh
cd apps/api && uv run pytest -q \
  tests/domains/scenes \
  tests/domains/test_control_maps.py \
  tests/domains/test_render_job_creation.py \
  tests/api/test_render_job_routes.py \
  tests/workers/test_render_pipeline.py \
  tests/db/test_models.py

cd apps/api && uv run ruff check \
  app/db/models.py app/domains/scenes \
  app/domains/rendering/service.py app/domains/rendering/router.py \
  app/domains/rendering/control_maps.py app/domains/rendering/perspective.py \
  tests/domains/scenes tests/domains/test_control_maps.py

cd apps/api && uv run alembic upgrade head
npm run check:openapi-drift
git diff --check
```

必要断言：

- 新建任务每个 `RenderScene` 绑定有效快照，且 `target_room_id == structure_room_id`；
- `structure_room_id` 未命中时冻结失败，不回退到唯一房间；
- 覆盖中含已退出 catalog 的旧 slot 时创建任务成功，旧 slot 不进入 SceneSpec；
- 冻结失败后即使调用方再 `commit()`，也不残留 job / scene / quota / snapshot；
- 风格模板事后修改不改变已绑定 canonical JSON / content_hash；
- 幂等创建不重复写快照；历史 `scene_spec_snapshot_id = NULL` 仍可读；
- OpenAPI 无漂移；worker 主链行为无回归。

验证记录（2026-07-18，含审核修复后）：

- pytest：`153 passed`（scenes + control_maps + render job creation/routes + pipeline + models）
- ruff：`All checks passed!`
- OpenAPI drift / `git diff --check`：通过

## 9. 上下游影响

### 上游

- SCENE-001 Builder / canonical / validation；
- `SpatialModelBuilder`、`solve_room_layout`、家具覆盖、风格模板、场景相机参数。

### 下游

- `COMPILER-001` 将消费 `RenderScene.scene_spec_snapshot_id`；
- ASSET-001 为 unresolved 家具补 `asset_id`；
- 影子渲染与质检按同一 content hash 对账。

### 不触达

- 微信小程序请求/响应字段；
- 正式 AI 渲染主链选图逻辑；
- 管理端资产与 StyleKit UI。

## 10. 风险与处理

| 风险 | 处理 |
| --- | --- |
| 单房回退导致 `structure_room_id` 与快照房间不一致 | 冻结路径内精确 ID 查找；共享 `select_target_room` 保持 worker 原回退语义 |
| 冻结异常一律 422 伪装服务端故障 | 仅 `CLIENT_SCENE_SPEC_FREEZE_CODES` → 422；`scene_spec_build_failed` → 500 + 日志 |
| 布局保存残留旧 slot → Builder `unknown_override_slot_ids` → 创建失败 | 冻结时只保留布局中仍存在的 override slot，不让旧 slot 进入 Builder |
| 冻结失败后调用方 catch 再 commit 写出残缺任务 | `create_render_job` 对创建事务显式 `rollback()` |
| 历史任务无快照外键 | 列可空；NULL 兼容测试 |
| 迁移失败或重复绑定 | Alembic downgrade；一场景一快照唯一约束 |
| 计划正文被压缩丢失 | 本文件恢复完整章节（不以“见历史版本”代替） |

## 11. 完成定义

- [x] 全部开发步骤完成并真实更新状态；
- [x] model 与 migration 同步，Alembic upgrade 通过；
- [x] 新任务逐 RenderScene 绑定有效不可变快照；
- [x] 房间严格匹配、旧槽位兼容、冻结失败回滚测试通过；
- [x] 快照加载重验、租户隔离、幂等和历史 NULL 兼容测试通过；
- [x] 现有 API、配额、outbox、状态机、worker 和历史任务行为无回归；
- [x] OpenAPI drift、受影响 pytest、ruff 与 `git diff --check` 通过；
- [x] 总体迁移计划和主实施计划同步标记 SCENE-002 已完成，并指定下一项任务；
- [x] 本任务级计划包含涉及文件、冻结流程、上下游与风险处理完整章节；
- [x] 交付说明记录关键文件、迁移风险、验证命令和遗留问题。
