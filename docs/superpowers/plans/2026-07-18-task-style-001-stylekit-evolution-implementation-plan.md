# STYLE-001 StyleTemplate 向 StyleKit 演进实施计划

- 日期：2026-07-18
- 任务编号：STYLE-001
- 任务名称：StyleTemplate 向 StyleKit 演进
- 状态：已完成
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 前置任务：[ASSET-001 设计资产与 PBR 材质领域骨架](2026-07-18-task-asset-001-design-asset-pbr-material-domain-implementation-plan.md)
- 后续任务：COMPILER-001 SceneCompiler 契约与 preview 场景

## 1. 任务目标

在不替换现有 `StyleTemplate` 身份、不破坏 `RenderJob.style_template_id`、咨询线索外键、微信小程序风格列表和旧 AI 渲染 prompt 消费路径的前提下，将当前仅以 `prompt_config` 表达的风格模板演进为可校验、可版本化、可冻结的结构化 StyleKit。

StyleKit 必须覆盖地、墙、顶材质槽位，按房间类型组织的家具集合，灯光 rig，软装与装饰规则，以及可选 AI 增强配置。新建渲染任务冻结 SceneSpec 时应同时冻结 StyleKit 版本、内容 hash 和结构化配置；后续修改风格模板不得改变既有 `SceneSpecSnapshot`。

本任务完成后，COMPILER-001 可以只消费 SceneSpec 中冻结的 StyleKit，不在编译时读取可变 `StyleTemplate`；当前正式 worker 仍沿用旧 `prompt_config` 和 AI 渲染主链。

## 2. 当前现状与约束

- `style_templates` 是现有风格选择身份，`RenderJob`、`ConsultLead` 和外部 API 均直接引用它，不能在本任务中删除、重命名或切换外键。
- 现有三个默认模板由 `app/domains/styles/seed.py` 幂等创建，管理端可修改名称、启用状态和 `prompt_config`。
- `SceneSpecV1` 当前只冻结 `style_keywords`、`style_prompt_config` 和其短 hash；尚无明确的结构化 StyleKit 字段。
- `SceneSpecSnapshot` 是不可变数据，历史 canonical JSON 和 content hash 必须继续可加载、可重验。
- ASSET-001 的 `DesignAsset` / `PbrMaterialAsset` 是租户范围资产；全局 StyleKit 不得直接绑定某个租户的数据库资产 ID。
- 当前小程序、外部 API 和正式 AI worker 均不得因本任务改变行为。

## 3. 架构决议

### 3.1 单一风格身份，增量演进

保留 `StyleTemplate` 作为用户选择和兼容 API 的稳定身份，在同一行新增 StyleKit 版本化字段，不建立一套与 `StyleTemplate` 平行且可能漂移的第二套风格身份：

- `style_kit_schema_version`：结构契约版本，首版固定为 `1`；
- `style_kit_revision`：内容修订号，从 `1` 开始单调递增；
- `style_kit_config`：经 Pydantic 严格校验后的结构化 JSON；
- `style_kit_content_hash`：StyleKit canonical JSON 的 SHA-256。

`code`、`name`、`description`、`enabled` 和现有 `prompt_config` 继续保持原语义。修改名称、描述或启用状态不改变 StyleKit revision；修改旧 `prompt_config` 时，在同一事务中同步生成新的 StyleKit revision，使旧 AI 配置与新架构的可选增强配置不分叉。

### 3.2 StyleKitConfigV1 结构

新增内部严格契约 `StyleKitConfigV1`，`extra="forbid"`，至少包含：

```text
StyleKitConfigV1
├── schema_version = 1
├── material_slots
│   ├── floor
│   ├── wall
│   └── ceiling
├── furniture_sets_by_room
├── lighting_rig
├── decoration_rules
└── ai_enhancement（可选）
```

- 材质与家具规则保存语义类别、角色、标签和回退策略，不保存租户资产主键；具体 `PbrMaterialAsset` / `DesignAsset` 解析由后续 compiler 在租户目录内完成。
- 家具集合按标准房间类型组织，首版至少覆盖 `living_room` 与 `bedroom`；未知房间类型允许明确回退为空集合，不伪造资产。
- 灯光 rig 使用确定的灯光类型、色温、强度和相对布置规则；所有数值必须有限且在契约范围内。
- 装饰规则只描述非结构装饰，不得包含修改墙、门、窗或主要家具轮廓的规则。
- AI 增强默认可关闭，保留旧 prompt 配置的兼容快照，但不得成为结构事实来源。

### 3.3 Canonical 与版本语义

- StyleKit canonical JSON 使用稳定键序、稳定集合顺序和有限数值校验；hash 为小写 64 位 SHA-256。
- 相同结构化输入必须得到相同 canonical JSON 和 hash。
- StyleKit 内容变化必须递增 `style_kit_revision` 并更新 hash；只改展示字段不递增。
- 从数据库读取 StyleKit 时必须重新校验 Pydantic 契约和 hash，校验失败不得进入新 SceneSpec。

### 3.4 SceneSpec 冻结兼容

在 `DesignLayer` 增加可选 `style_kit` 快照，在 metadata 增加可选 StyleKit revision/hash。新建且可解析 StyleKit 的任务写入这些字段；历史模板或历史快照仍允许字段缺失。

为避免新增可选字段使历史 `SceneSpecV1` canonical JSON 出现额外 `null` 并改变既有 hash，canonical 层必须只在新字段为 `None` 时省略这些新增键，并使用现有 golden fixture 明确证明旧 canonical 字节和 hash 不变。不得通过重写历史快照或放宽 hash 重验绕过兼容问题。

### 3.5 兼容与回滚边界

- `GET/PATCH /api/v1/style-templates` 的路径、请求和响应字段保持不变；本任务不产生 OpenAPI 漂移。
- 微信小程序继续读取原有 `StyleTemplate` 投影。
- 正式 worker 继续读取 `StyleTemplate.prompt_config`，不切换 SceneSpec/StyleKit 消费路径。
- 新 StyleKit 冻结只服务后续确定性编译旁路，不改变当前 selected 资产、配额、状态机或计费。
- 数据库回滚只移除新增 StyleKit 列；原 `StyleTemplate` 数据和现有外键完整保留。

## 4. 本次范围

### 包含

- StyleKitConfigV1 的 Pydantic 契约、canonical/hash 和完整性校验；
- `StyleTemplate` 的 StyleKit 版本、配置与 hash 字段及 Alembic migration；
- 三个默认风格的结构化 StyleKit V1 manifest；
- 对已有默认模板的安全补齐：保留管理端改名、启停和旧 prompt 修改，不覆盖已存在的 StyleKit；
- StyleKit 读取/更新服务，以及旧 `prompt_config` 更新时的原子 revision 同步；
- 新任务冻结时将验证后的 StyleKit 写入 SceneSpecSnapshot；
- 历史 SceneSpec canonical/hash、旧 API、旧 worker 和旧模板读取兼容测试。

### 不包含

- 新增或修改小程序、管理端 StyleKit 编辑 UI；
- 对外暴露 StyleKit 管理 API 或修改生成的 API client；
- 将逻辑材质/家具规则解析为具体租户资产 ID；
- 修改家具布局算法、SceneCompiler、PBR renderer 或 AI enhancer；
- 切换正式 worker、selected 资产或计费策略；
- 建立完整的风格版本历史表或发布审批工作流。

## 5. 预计涉及文件

预计新增：

```text
apps/api/app/db/migrations/versions/260718_style_kit.py
apps/api/app/domains/styles/style_kit.py
apps/api/tests/domains/styles/test_style_kit.py
```

预计修改：

```text
apps/api/app/db/models.py
apps/api/app/domains/styles/schemas.py
apps/api/app/domains/styles/seed.py
apps/api/app/domains/styles/service.py
apps/api/app/domains/scenes/schemas.py
apps/api/app/domains/scenes/builder.py
apps/api/app/domains/scenes/canonical.py
apps/api/app/domains/scenes/freezing.py
apps/api/tests/db/test_models.py
apps/api/tests/domains/test_style_templates.py
apps/api/tests/domains/scenes/test_scene_spec_builder.py
apps/api/tests/domains/scenes/test_scene_spec_canonical.py
apps/api/tests/domains/scenes/test_scene_spec_freezing.py
apps/api/tests/domains/scenes/test_scene_spec_snapshot_service.py
```

只读回归：

```text
apps/api/app/domains/styles/router.py
apps/api/app/domains/rendering/service.py
apps/api/app/domains/rendering/pipeline.py
apps/api/tests/api/test_style_template_routes.py
apps/api/tests/api/test_render_job_routes.py
apps/api/tests/workers/test_render_pipeline.py
packages/api-client/
```

## 6. 开发步骤

- [x] 步骤 1：先补失败测试，冻结 StyleKitConfigV1 结构、非法数值/未知字段拒绝、canonical/hash 确定性和三个默认 manifest。
- [x] 步骤 2：新增 `StyleTemplate` StyleKit 列和 Alembic migration，验证 model/metadata/migration 一致、upgrade/downgrade 不影响旧字段与外键。
- [x] 步骤 3：实现 StyleKit canonical、hash、读取完整性校验和更新 revision 规则。
- [x] 步骤 4：扩展默认模板 seed；只为缺失 StyleKit 的默认模板补齐结构化配置，保留已有名称、启用状态和当前 `prompt_config`。
- [x] 步骤 5：扩展 `StyleTemplateService`；旧 `prompt_config` 更新与 StyleKit AI 配置、revision、hash 在同一事务中同步，失败完整回滚。
- [x] 步骤 6：以可选字段扩展 SceneSpec StyleKit 快照，并保证旧 golden canonical JSON、content hash 和历史 Snapshot 加载结果逐字节不变。
- [x] 步骤 7：在 `freeze_job_scenes` 中解析并冻结当前 StyleKit；验证风格事后修改不改变既有快照，新任务获得新 revision/hash。
- [x] 步骤 8：验证现有 StyleTemplate API、OpenAPI、微信小程序契约和正式 worker 行为无变化。
- [x] 步骤 9：运行受影响 pytest、ruff、Alembic upgrade/downgrade、OpenAPI drift 和 `git diff --check`。
- [x] 步骤 10：全部验证通过后同步本任务、总体迁移计划和 MVP 主计划状态，并指定 COMPILER-001 为下一项。

## 7. 必要测试断言

- 三个默认 StyleTemplate 均具有合法 StyleKit V1、revision `1` 和可重算的 SHA-256；
- seed 重跑不改管理端名称、启停和已有 StyleKit，不无条件重置 revision；
- 已修改旧 `prompt_config` 但尚无 StyleKit 的历史行，补齐时以当前 prompt 作为 AI 兼容配置；
- 旧 `prompt_config` 更新成功时 StyleKit revision/hash 同步变化，任一校验失败时两边均不落库；
- 材质/家具规则只含逻辑 selector，不引用其他租户的资产 ID；
- 相同 StyleKit 输入 canonical/hash 一致，非有限数值、非法枚举、未知字段和 hash 漂移被拒绝；
- 新任务 SceneSpecSnapshot 包含 StyleKit revision/hash/config；风格后改不影响旧快照；
- 无 StyleKit 的历史模板仍可按旧路径创建任务，字段保持缺失而不是伪造配置；
- STYLE-001 前生成的 golden canonical JSON 和 hash 不变，历史 snapshot 仍可加载并通过重验；
- 风格列表与更新 API 的响应结构不变，OpenAPI drift 为零；
- 正式 worker 仍使用旧 prompt 主链，任务状态、配额、outbox 和 selected 资产行为无回归。

## 8. 验证方式

至少执行：

```sh
cd apps/api && uv run pytest -q \
  tests/domains/styles \
  tests/domains/test_style_templates.py \
  tests/domains/scenes \
  tests/domains/test_render_job_creation.py \
  tests/api/test_style_template_routes.py \
  tests/api/test_render_job_routes.py \
  tests/workers/test_render_pipeline.py \
  tests/db/test_models.py
# → 171 passed（含四项审核修复）

cd apps/api && uv run ruff check \
  app/db/models.py app/domains/styles app/domains/scenes \
  tests/domains/styles tests/domains/test_style_templates.py \
  tests/domains/scenes tests/db/test_models.py
# → All checks passed!

# 在一次性数据库验证，不使用共享开发库
# CREATE DATABASE ai_interior_style001_mig
AI_INTERIOR_DATABASE_URL=postgresql+psycopg://.../ai_interior_style001_mig \
  uv run alembic upgrade head
AI_INTERIOR_DATABASE_URL=... \
  uv run alembic downgrade 260718_design_asset
AI_INTERIOR_DATABASE_URL=... \
  uv run alembic upgrade head
# → 实库 roundtrip 通过后 DROP DATABASE

npm run check:openapi-drift  # passed
npm run typecheck:wechat     # passed
git diff --check             # passed
```

如果 StyleTemplate 响应模型或路由意外发生变化，必须先修正后端实现并重新导出 OpenAPI；不得手工修改 `packages/api-client/src/generated/*`。

## 9. 上下游影响

### 上游

- 现有三个默认 StyleTemplate 及管理端 `prompt_config` 编辑；
- ASSET-001 提供的 DesignAsset/PbrMaterialAsset 语义和版本闸；
- SCENE-001/002 的 SceneSpec canonical、快照与冻结流程。

### 下游

- COMPILER-001 从 SceneSpec 中读取已冻结 StyleKit 逻辑 selector，再按租户解析资产；
- RENDER-001/002 使用灯光 rig、材质参数和可选增强配置；
- 后续管理端可在独立任务中增加 StyleKit 编辑与发布能力。

### 不触达

- 微信小程序页面与请求字段；
- 当前 AI renderer adapter 的 prompt 组装；
- 供应链 MaterialSku 事实模型；
- 现有 DesignAsset/PbrMaterialAsset 内容与 seed；
- 正式流量切换和渲染器部署。

## 10. 风险与处理

| 风险 | 处理 |
| --- | --- |
| 另建 StyleKit 身份导致 RenderJob、Lead 和 API 双轨漂移 | 保留 StyleTemplate 唯一身份，在原行增量增加 StyleKit 内容与版本 |
| 全局风格直接引用租户资产造成越权或不可解析 | StyleKit 只保存逻辑 selector；具体资产解析延后到 compiler 并强制 tenant scope |
| 新可选字段改变历史 SceneSpec hash | canonical 对新增空字段执行显式省略；以旧 golden 和历史 snapshot 重验测试锁定 |
| seed 覆盖管理端自定义 prompt 或已发布 StyleKit | 只补缺失 StyleKit；从当前 prompt 派生兼容配置；已有 kit 不覆盖 |
| 旧 prompt 与新 AI 增强配置分叉 | 更新服务在同一事务中同步两者并递增 revision/hash |
| 在 STYLE-001 提前切换正式渲染主链 | 仅冻结旁路数据；worker、selected 资产和计费保持不变 |
| migration 回滚损坏旧风格选择 | 只删除新增可空列，保留 style_templates、RenderJob/Lead 外键和旧 prompt |

## 11. 完成定义

- [x] StyleKitConfigV1、canonical/hash 和完整性校验完成；
- [x] `StyleTemplate` model 与 migration 同步；一次性库 `upgrade head → downgrade 260718_design_asset → upgrade head` 实库通过；
- [x] 三个默认模板安全补齐结构化 StyleKit，幂等且不覆盖已有编辑；
- [x] 旧 prompt 更新与 StyleKit revision/hash 原子同步，且保留 `ai_enhancement.enabled` / 空 `{}` prompt；
- [x] SceneSpec 校验 StyleKit 完整性（配置/revision/hash 三者齐全且可重算）；
- [x] 新任务冻结有效 StyleKit，历史模板和历史 SceneSpec 保持兼容；
- [x] 旧 canonical golden/hash 逐字节不变；
- [x] 外部 API、OpenAPI、小程序与正式 worker 行为无变化；
- [x] 受影响 pytest（171）、ruff、OpenAPI drift、微信 typecheck 和 `git diff --check` 全部通过；
- [x] 总体迁移计划和 MVP 主计划真实同步，并指定 COMPILER-001 为下一项。
