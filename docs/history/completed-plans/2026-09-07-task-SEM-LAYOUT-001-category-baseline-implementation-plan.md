# SEM-LAYOUT-001 存量盘点与统一类别注册表plans

状态: 已完成

任务编号: SEM-LAYOUT-001

前置任务: 无

依据: [优化方案](../specs/2026-09-07-semantic-layout-category-optimization-design.md) §2–5、§9；[总plans](2026-09-07-semantic-layout-category-optimization-implementation-plan.md)。

## 1. 目标

形成可复查的代码/数据基线、唯一标准类别目录、空间/功能区与独立规则参数矩阵和错误匹配样例。空间是独立上下文，不生成“房间 × 物品”交叉分类。此任务不切换 matcher，不改管理端功能，不执行业务数据写入。

## 2. 涉及文件和模块

- `apps/../development/api-integration/app/domains/design_assets/semantic_categories.py`、`models.py`、`operations.py`。
- `apps/../development/api-integration/app/domains/scene_compiler/assets.py`、`catalog.py`、`binding_context.py`、`model_aware_layout.py`。
- `apps/../development/api-integration/app/domains/rendering/furniture_layout.py`、`furniture_model_dimensions.py`。
- `apps/../development/api-integration/app/domains/rendering/control_maps.py`、`apps/../development/api-integration/app/domains/scenes/schemas.py`、`apps/../development/api-integration/app/domains/styles/style_kit.py` 中房间/功能区来源及空间策略（只读盘点）。
- 拟新增 `apps/../development/api-integration/app/domains/design_assets/category_registry.py`（唯一标准类别纯数据定义，替代初版独立类型注册表设计），相关测试放既有 domain 测试目录。
- 拟新增 `apps/../development/api-integration/scripts/audit_semantic_layout_categories.py`，默认只读并可指定租户/数据库环境。
- `packages/api-client/package.json`、独立小程序的契约消费入口（只读核对）。
- 盘点结论追加到本任务“执行记录”，规模较大的脱敏矩阵放 `docs/../design/specs/` 并从主方案引用。

## 3. 开发步骤

- [x] 1. 复核 git 改动、当前 schema/compiler/solver/recipe/api-client 版本和可访问环境；为无法访问的线上或小程序状态标注未知。
- [x] 2. 实现只读盘点：类别/别名冲突、无映射资产、产物可用性、StyleKit/覆盖引用和旧快照；增加房间类型/显示名冲突、zone/锚点来源、模型空间适用证据和未知条件统计。报告不输出隐私或签名 URL。
- [x] 3. 对照 40 个标准编码冻结 required_category、规则/类别参数、推荐空间/功能区与用途优先级、硬安装条件和未支持原因；冻结规范空间词表、精确旧值别名、冲突优先级及未知处理，区分软偏好与硬约束。形成候选评分优先级/权重的基线，children_bed、armchair 保留编码，不创建空间专属物品类别。
- [x] 4. 编写唯一类别注册表及 code/规则引用/房间目录覆盖校验，验证内置种子、同码 layout_category 和旧 layout_categories 列表可由同一目录派生。区分自定义映射与规则复用，不建第二套枚举；标签变化不进入行为身份。
  - [x] 冻结方案 §3.5–3.6 的只读推荐来源：空间 / 功能区稳定编码和标签、明确配对的关联、来源 / 状态 / 版本及未知处理。区分真实配对与独立集合，不能将两组标签擅自做笛卡尔积；原型示例不直接成为生产枚举或参数。
  - [x] 明确启用 / 历史 / 未关联类别在完整目录中的可见与可选策略，以及无推荐数据时的查找回退；过滤只影响发现，不改变资产适用条件。
- [x] 5. 建立书桌/书架/设备无候选、餐桌跨类别候选、书架映射餐边柜及“含厅即客厅”的复现；补同类跨空间、复合 zone 和未知条件夹具，记录现状及 002/004 目标，不提交故意失败的测试。
- [x] 6. 形成逐项迁移清单：补映射、code/alias 冲突、dining 单桌/整组、空间信息歧义、模型适用证据和安装条件不足；不得自动修数据或把未知写成普遍适用。
- [x] 7. 完成验证并同步本任务、总计划、MVP 和主方案中的参数/目录结论。

## 4. 验证

后端工作目录为 `apps/api`：

```sh
uv run pytest tests/domains/design_assets/test_semantic_categories.py tests/domains/scene_compiler/test_catalog_aliases.py tests/domains/scene_compiler/test_assets.py
uv run ruff check .
```

新增注册表和脚本测试一起运行，覆盖重复 code/alias、标准类别和规则引用、所有 FURNITURE_CATALOG 项以及脱敏数据库夹具；空库、软删记录和跨租户隔离已列入脚本 SQL 过滤边界，待接入可访问数据库后执行实际盘点验证。增加 A15/A16 的定义级验证，确认兼容投影只来自一个目录、共用规则不合并类别。只读检查前后比对行数/版本，重复执行报告一致。可访问环境缺失时用脱敏夹具验证工具，不能写成已完成线上盘点。

新增 A17–A20 的基线/合同检查：中英文房间值和歧义、room_id/zone 稳定身份、空间偏好缺省为中性、必要条件未知、空间版本变化需失效。此阶段定义规范化入口及字段矩阵，运行时 `scene_compiler/spatial_context.py` 由 002 实现，不提前标记全链路验收通过。

补充 A21–A25 的定义级基线：同一目录同时支撑类别选择与推荐展示；查找空间 / 功能区 / 关键词不属于资产数据或运行时上下文，禁止为此新增持久字段、租户规则覆盖或前端生产策略表。

## 5. 上下游与退出条件

输出供 002 匹配、003 迁移、004 安装规则、005 桌椅组使用。纯类别注册表不导入数据库/编译器/求解器，避免 assets/catalog/rendering 的循环依赖；数据库业务覆盖暂不切换，规则实现仍归 rendering。参数复用现有基线，不为了通过样例放宽全局尺寸和时间限制。

退出条件：类别、空间偏好/硬条件和规则参数矩阵完整，空间来源/未知处理及字段边界清楚，注册表校验及只读脚本测试通过。未获得的环境证据转列 006 准入项，不标记为零问题。

## 6. 执行记录

已完成本地基线：新增纯数据类别注册表、空间/功能区词表、规则与硬条件矩阵、兼容投影校验、只读盘点脚本、错误匹配基线和迁移检查清单。盘点覆盖当前家具目录、类别冲突、资产尺寸/派生产物、StyleKit、布局历史和空间适用未知证据；元数据报告重复执行结果一致。

执行结果：注册表与盘点测试 7/7 通过；既有类别/目录/资产回归测试 16/16 通过，共 23 项通过；全量 `uv run ruff check .` 和 `git diff --check` 通过。生产匹配、数据迁移、API/client、管理端和跨仓/真机验收尚未切换，线上数据库与独立小程序仓库的运行状态仍属于后续准入项。

详细基线：[SEM-LAYOUT-001 类别与空间基线盘点](../specs/2026-09-07-semantic-layout-category-baseline.md)。
