# SCENE-001 SceneSpecV1 契约与影子 Builder 实施计划

- 日期：2026-07-18
- 任务编号：SCENE-001
- 任务名称：SceneSpecV1 契约与影子 Builder
- 状态：已完成
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)

## 1. 任务目标

在不修改数据库、不变更外部 API、不调整微信小程序、不切换正式渲染行为的前提下，建立版本化 `SceneSpecV1` 领域契约和纯函数 Builder。

Builder 从当前已有的结构、布局、风格和机位数据生成稳定 SceneSpec，明确事实、规则推断、系统默认和用户确认来源，并提供 canonical JSON 与 `content_hash`，为下一任务持久化和 RenderJob 冻结绑定提供唯一输入。

## 2. 本次范围

### 包含

- 新建 `apps/api/app/domains/scenes/`；
- Pydantic `SceneSpecV1` 及子契约；
- 当前 `SpatialModel`、`FurnitureLayout`、风格配置和相机到 SceneSpec 的 Builder；
- 默认值、来源、置信度和规则版本；
- canonical JSON 与 SHA-256 content hash；
- 坐标、家具变换、相机和确定性金标准测试；
- 领域错误和校验结果；
- 必要的中文模块说明与规格一致性注释。

### 不包含

- SQLAlchemy model 或 Alembic migration；
- SceneSpecSnapshot 持久化；
- RenderJob 新字段；
- 新增或修改外部 API；
- OpenAPI 和生成 client 变更；
- 小程序读取 SceneSpec；
- GLB 编译、PBR 渲染、GPU 或渲染器选型；
- AI 主链、配额、状态机和资产选择行为变更。

## 3. 计划涉及文件

预计新增：

```text
apps/api/app/domains/scenes/__init__.py
apps/api/app/domains/scenes/schemas.py
apps/api/app/domains/scenes/builder.py
apps/api/app/domains/scenes/canonical.py
apps/api/app/domains/scenes/validation.py
apps/api/tests/domains/scenes/test_scene_spec_builder.py
apps/api/tests/domains/scenes/test_scene_spec_canonical.py
apps/api/tests/domains/scenes/test_scene_spec_validation.py
```

预计只读复用：

```text
apps/api/app/domains/rendering/control_maps.py
apps/api/app/domains/rendering/furniture_layout.py
apps/api/app/domains/rendering/perspective.py
apps/api/app/domains/rendering/structure_validation.py
apps/api/app/db/models.py
apps/api/tests/helpers/
```

如实现发现必须修改预计只读文件，应先更新本任务计划，说明原因后再继续。

## 4. SceneSpecV1 最小契约

### 4.1 Metadata

- `schema_version = 1`；
- `structure_snapshot_id`；
- `structure_hash`；
- `layout_revision`；
- `style_template_id/code` 与配置版本表达；
- `content_hash` 由 canonical payload 计算，不参与自身 hash；
- 构建规则版本集合。

### 4.2 StructureLayer

- 单位和坐标轴声明；
- 目标房间；
- 墙、开口、结构构件；
- 层高、墙高、门窗竖向范围；
- 原始值或推断值的来源元数据。

本任务不要求重建完整三维 mesh，但契约必须足以支持后续 SceneCompiler 确定性构造。

### 4.3 DesignLayer

- 家具稳定 `slot_id`；
- 名称、角色、局部与世界坐标；
- 宽、深、高、朝向；
- 当前没有资产目录时 `asset_id` 允许为空，并记录 unresolved 状态；
- 风格关键词只作为迁移期设计输入，不能伪装成结构化材质资产；
- 布局 schema/catalog/ruleset/revision 全部冻结。

### 4.4 PresentationLayer

- 世界平面 `eye/target`；
- 默认眼高、目标高度、FOV、near/far、输出比例；
- 用户覆盖与系统默认来源；
- 本任务复用当前相机语义，不改变正式渲染的高度/FOV。

### 4.5 Assumptions

统一值包装至少包含：

```json
{
  "value": 2800,
  "source": "system_default",
  "confidence": 0.6,
  "user_confirmed": false,
  "rule_version": "scene-defaults-v1"
}
```

来源枚举至少包括：

- `source_snapshot`；
- `layout_solver`；
- `user_override`；
- `style_template`；
- `system_default`；
- `derived_geometry`。

## 5. Canonical 与确定性规则

- 使用明确的字段排除规则生成 hash payload；
- 映射键稳定排序；
- 集合语义数组按稳定 ID 排序；
- 多边形和曲线点顺序保留几何语义，不擅自全量排序；
- 浮点数使用契约统一精度，禁止 Python 平台差异导致 hash 漂移；
- `created_at`、日志信息和 `content_hash` 自身不得进入 hash；
- hash 算法固定为 SHA-256，并在 metadata 声明；
- Builder 不读取当前时间、随机数、数据库或外部服务。

## 6. 开发步骤

- [x] 步骤 1：建立失败测试，覆盖最小 SceneSpec、来源元数据、坐标语义和 hash 确定性。
- [x] 步骤 2：定义 `schemas.py`，完成 SceneSpecV1、结构层、设计层、展示层和 assumption 契约。
- [x] 步骤 3：实现 `canonical.py`，完成稳定 JSON 和 SHA-256 content hash。
- [x] 步骤 4：实现 `builder.py`，从 SpatialModel、FurnitureLayout、风格和机位构建 SceneSpec。
- [x] 步骤 5：实现 `validation.py`，校验结构 ID、有限坐标、正尺寸、布局结构 hash、家具稳定 ID、相机合法性和来源完整性。
- [x] 步骤 6：增加金标准夹具，覆盖矩形房间、L 形房间、门窗、家具用户覆盖和默认机位。
- [x] 步骤 7：验证与当前小程序约定的毫米坐标、家具朝向和相机 eye/target 语义一致；本任务以测试表达，不修改小程序。
- [x] 步骤 8：运行受影响 pytest、ruff 和 `git diff --check`，记录结果。
- [x] 步骤 9：验证通过后更新本计划、总体迁移计划和主实施计划状态。

## 7. 测试与验证

至少执行：

```sh
cd apps/api && uv run pytest -q \
  tests/domains/scenes \
  tests/domains/test_control_maps.py \
  tests/domains/test_furniture_layout.py \
  tests/domains/test_perspective.py

cd apps/api && uv run ruff check \
  app/domains/scenes \
  tests/domains/scenes

git diff --check
```

验证记录（2026-07-18）：

- pytest（scenes 域）：`45 passed`；连带 control_maps/furniture_layout/perspective：`110 passed`。
- 覆盖：half-away-from-zero 量化、canonical/rule_versions、重复表达一致性、未知 override slot、开口上沿相对墙高、相机 up 与视线非平行等。
- ruff：`All checks passed!`
- `git diff --check`：通过（主计划末尾多余空行已去掉）。

必要断言：

- 同一输入连续构建得到相同 canonical JSON 和 hash；
- 输入数组顺序变化但业务集合相同时 hash 不变；
- 多边形点顺序等几何语义变化时 hash 改变；
- 家具位置、朝向、revision 或用户覆盖变化时 hash 改变；
- 相机变化时 hash 改变；
- 默认值与原始值具有不同来源表达；
- 非有限坐标、非正尺寸、结构 hash 不匹配和非法相机被明确拒绝；
- Builder 不修改传入 SpatialModel/FurnitureLayout。

## 8. 上下游影响

### 上游

- `SpatialModelBuilder` 继续负责解析原始结构；
- 家具布局求解器继续负责确定性布局；
- 当前风格模板仅作为过渡输入；
- 当前场景相机语义保持不变。

### 下游

- SCENE-002 将 SceneSpec 持久化并让 RenderJob 冻结绑定；
- ASSET-001 为 unresolved 家具补 `asset_id`；
- COMPILER-001 消费 SceneSpec 生成 preview/render 场景；
- RENDER-002、QUALITY-001 和 ENHANCE-001 使用相同 content hash 对账。

## 9. 风险与处理

- 当前 `SpatialModel` 只表达二维开口线段：SceneSpec 显式保存推断的竖向范围和来源，不伪装成原始事实。
- 当前风格只有 prompt 配置：设计层保留迁移字段并标记来源，不提前设计虚假的 PBR 资产引用。
- 前后端坐标存在实现差异风险：以毫米世界坐标和显式轴定义收敛，通过夹具测试而不是复用屏幕坐标。
- hash 规则后续变更风险：`schema_version` 和 canonical 规则版本同时冻结，不在 V1 中静默改变。

## 10. 完成定义

- [x] 所有开发步骤完成；
- [x] 受影响测试和 ruff 通过；
- [x] `git diff --check` 通过；
- [x] 未修改数据库、API、小程序和正式渲染行为；
- [x] 总体迁移计划中 SCENE-001 更新为已完成；
- [x] SCENE-002 标记为未开始（下一项）；
- [x] 交付说明记录完成内容、关键文件、验证命令和遗留问题。
