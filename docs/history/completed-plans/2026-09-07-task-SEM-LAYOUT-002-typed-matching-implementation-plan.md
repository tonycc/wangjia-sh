# SEM-LAYOUT-002 统一类别与匹配规则贯通plans

状态: 已完成

任务编号: SEM-LAYOUT-002

前置任务: SEM-LAYOUT-001 已完成

依据: [优化方案](../specs/2026-09-07-semantic-layout-category-optimization-design.md) §3、§5、§8；[总plans](2026-09-07-semantic-layout-category-optimization-implementation-plan.md)。

## 1. 目标

使家具 slot 使用唯一标准类别目录中的 `required_category`，统一解析资产标准类别，以类别/形态/尺寸门禁限制候选。消除显示名称、role、StyleKit 和共用规则扩大类别范围的旁路，贯通现有绑定和冻结流程；不新增与 semantic_category 平行维护的类型体系。

加入一次规范化、跨入口共享的空间上下文：类别/安装/几何硬约束先筛选，空间用途/尺寸/风格在合格候选中排序；未知偏好不阻断通用候选，未知必要条件不放行。有效空间与模型证据参与快照/缓存身份，不修改租户/风格共享上下文来容纳单房间数据。

## 2. 涉及文件和模块

- `apps/../development/api-integration/app/domains/design_assets/category_registry.py`（拟由 001 新增），以及该域的 `semantic_categories.py`、`schemas.py`、`router.py` 与类别解析 / 查询入口。
- `apps/../development/api-integration/app/domains/scene_compiler/assets.py`、`catalog.py`、`binding_context.py`、`model_aware_layout.py`、`schemas.py`、`compiler.py`、`service.py`。
- 拟新增 `apps/../development/api-integration/app/domains/scene_compiler/spatial_context.py`，复用现有空间/结构来源，提供规范化上下文与有效内容身份。
- `apps/../development/api-integration/app/domains/rendering/furniture_layout.py`、`binding_preparation.py` 及其调用入口。
- `apps/../development/api-integration/app/domains/scenes/schemas.py`、`schemas_v2.py`、`freezing.py` 与 builder/canonical/snapshot 代码。
- `apps/../development/api-integration/app/domains/floorplans/schemas.py`、`service.py` 以及布局覆盖模型/接口。
- `apps/../development/api-integration/app/domains/styles/style_kit.py` 及 StyleKit 保存校验。
- 后端相关 tests；`packages/api-client/`、`packages/shared-contracts/`、管理端契约类型消费者。

## 3. 开发步骤

- [x] 1. 冻结 required_category 与空间上下文 DTO 矩阵：slot 需求使用标准类别，资产保留原 semantic_category；上下文固定 `room_id`、`room_type_code`、可空 `zone_id/zone_type_code`、条件来源/状态/版本，并以独立 hash 归属布局项、SceneSpec 和 prepare 快照。旧 `room_type` 保留，未知空间不虚构默认值。
- [x] 2. 实现标准类别自身解析、自定义一步映射及统一 spatial_context 入口，复用精确空间别名与现有 zone 来源。typed slot、模型感知布局、StyleKit、prepare/冻结/manifest 使用同一规范结果；显示名和选中模型不回写类别/空间身份。
  - [x] 实现方案 §3.6 的只读目录推荐投影：类别 API 从注册表生成结构化 room/zone、来源、状态和版本；旧响应字段保留，未映射类别返回空推荐而非“全空间适用”。
  - [x] 保留类别查询权限、启用状态与租户隔离；录入查找值未进入资产写入 DTO、metadata、实际 room_id/zone_id 或 prepare/resolver/hash，未新增表或迁移。
- [x] 3. 默认同类别匹配，显式 asset_id 通过同类别硬门禁；空间/风格只参与合格候选排序，保留模型尺寸反馈和几何复验，取消 typed 路径跨类别回退。完整安装证据与设备几何规则按 004 继续收敛。
- [x] 4. StyleKit 使用精确空间词表，删除“含厅即客厅”分支，餐厅/客厅/客餐厅分别处理；自定义映射只接受标准类别，无映射不凭名称自动匹配。
- [x] 5. typed 路径不消费 label、name、role 推断类别；别名只用于输入归一化和历史 raw code 转换。历史布局仅在边界补齐 required_category，名称驱动的完整几何分支留给 004。
- [x] 6. 类别映射、空间类型/zone、条件来源/版本和上下文 hash 已纳入 resolver/compile/layout/SceneSpec/prepare 身份；prepare 签发与消费复核有效上下文，旧快照字段缺失保持读取兼容，共享 context 不原地修改。
- [x] 7. 增加 required_category 缺失/未知、asset category mismatch、no candidate 等诊断码；软偏好未知保持中性，必要条件默认 unknown 不伪造已满足。
- [x] 8. 已导出 OpenAPI、通过脚本生成 api-client，完成后端/共享契约/管理端类型验证并同步版本 `@tonycc/api-client@0.12.0`。

## 4. 验证

```sh
cd apps/api
uv run pytest tests/domains/scene_compiler tests/domains/scenes tests/domains/rendering/test_binding_preparation.py tests/../development/api-integration/test_prepare_render_routes.py tests/../development/api-integration/test_scene_compiler_routes.py
uv run ruff check .
```

随后执行总计划 §5 的契约生成与检查命令。覆盖 A01–A05、A09–A11、A15/A16 中本任务涉及的匹配和冻结部分：无风格和默认 StyleKit 都不得跨类别选模；类别 label 修改前后资产/几何/行为身份一致；required_category 贯穿请求链，自定义原 code 保留且一步解析。加入共用规则不合并候选、兼容列表同源、未知/无映射拒绝用例。家具显示名称变化的几何不变和完整安装门禁由 004 补齐，不提前标记全部验收通过。不能只验证 category_map 的字面内容。

补充 A17–A20 的解析、排序与冻结测试：餐厅不走客厅分支；有稳定空间类型时显示名不影响结果；同一 desk 跨空间不改类别；无空间标签取中性，必要条件未知不放行；空间/zone/证据变化使旧确认失效且缓存不串用。功能区几何与完整摆放由 004/005 验收。

所有 public schema 变更从后端生成，禁止直接编辑 `src/generated/*`。如改变数据库持久字段，同时补 model/migration 并在隔离 PostgreSQL 验证升级，不能仅改 Pydantic。

补充 A24/A25 的后端合同测试及类别 API 测试：只读推荐来自唯一策略源；旧客户端可忽略新增展示信息；推荐缺失不伪造全空间适用，目录权限与租户隔离不退化。资产写入字段按已定义 DTO 白名单处理，查找状态不落库、不改变绑定 / 渲染身份。A21–A23 的浏览器交互由 003 验证。

## 5. 影响与退出条件

正常新输出必须含明确的标准类别需求；历史读取仅在旧版本边界转换，不能永久维持运行时名称猜测。保留现有 semantic_category、layout_category 字段名及其管理入口，不为合并概念直接删列。当前有些槽位将从“错误匹配”变为 unresolved，属于预期纠正，应报告覆盖差异，由 003 补类别和经审核的自定义映射。

此任务交付候选后端与契约；小程序消费和正式发布统一由 006 验收。退出条件是本仓全链路测试通过、契约变更及旧读兼容清楚，不宣称远端/真机已经完成。

## 6. 契约与执行记录

已完成：新增统一空间上下文与 typed matching，贯通 layout/model-aware/compiler/prepare/冻结/manifest；新增只读推荐投影；未修改数据库迁移，未连接业务数据库，完整安装证据与桌椅组合按 004/005 执行。

验证记录：

- `uv run pytest tests/domains/scene_compiler tests/domains/scenes tests/domains/rendering/test_binding_preparation.py tests/../development/api-integration/test_prepare_render_routes.py tests/../development/api-integration/test_scene_compiler_routes.py`：164 项通过。
- `uv run pytest tests/domains/design_assets/test_semantic_categories.py tests/../development/api-integration/test_design_asset_operations_routes.py`：10 项通过。
- `uv run ruff check .`、定向 `ruff format --check`：通过。
- `npm --workspace packages/api-client run typecheck`、`npm --workspace packages/shared-contracts run typecheck`、`npm run check:openapi-drift`、`npm --workspace packages/api-client run check:contents`、`npm run typecheck:admin`：通过。
