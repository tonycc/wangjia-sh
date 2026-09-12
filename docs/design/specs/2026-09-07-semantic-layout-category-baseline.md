# SEM-LAYOUT-001 类别与空间基线盘点

日期：2026-09-07

状态：已完成本地代码/脱敏夹具基线；实际业务数据库、线上资产和小程序运行环境未接入，未知项保留为准入条件。

关联方案：[统一物品类别与布局规则优化方案](2026-09-07-semantic-layout-category-optimization-design.md)

关联计划：[SEM-LAYOUT-001 存量盘点与统一类别注册表plans](../plans/2026-09-07-task-SEM-LAYOUT-001-category-baseline-implementation-plan.md)

## 1. 盘点产物

本次新增：

- [唯一类别注册表](../../../apps/../development/api-integration/app/domains/design_assets/category_registry.py)：40 个稳定类别编码、基础摆放规则复用名、安装形态、推荐空间/功能区、硬条件、历史/待证据状态和旧家具名称映射。
- [只读盘点脚本](../../../apps/../development/api-integration/scripts/audit_semantic_layout_categories.py)：输出类别冲突、资产覆盖、派生产物、StyleKit 引用、布局历史版本、空间来源和未知证据统计；默认不写数据库、不读取对象内容、不输出资产名称、对象路径或签名 URL。
- [注册表与盘点测试](../../../apps/../development/api-integration/tests/domains/design_assets/test_category_registry.py)、[脚本测试](../../../apps/../development/api-integration/tests/scripts/test_audit_semantic_layout_categories.py)：覆盖唯一性、兼容投影、当前家具目录覆盖和脱敏数据库夹具。

盘点命令：

```sh
cd apps/api
uv run python scripts/audit_semantic_layout_categories.py --metadata-only
uv run python scripts/audit_semantic_layout_categories.py --tenant-id <tenant-id>
```

`--tenant-id` 需要可访问的数据库环境；失败只返回不可用状态，不执行回写。`--fail-on-error` 仅对报告中的 error 级发现返回退出码 2。

## 2. 当前来源与边界

| 维度 | 当前来源 | 观察到的状态 | 后续任务 |
| --- | --- | --- | --- |
| 类别目录/旧投影 | `design_assets.semantic_categories`、旧迁移 `260821_semantic_categories` | 13 个旧 `layout_category` 和全局种子仍是生产来源；本任务不改旧迁移 | 003 |
| 房间类型 | `furniture_layout._normalize_room_key`、`scene_compiler.assets._categories_for_instance`、控制图房间选择 | 中文显示名、英文片段和兼容 heuristic 混用；规范化入口未统一 | 002 |
| 功能区 | `furniture_layout._slot_zone` | 现有 `living/dining/sleeping/kitchen/bath/general` 是粗粒度内部值，不等于标准 zone 词表 | 002 |
| 模型空间适用 | `DesignAsset` 及其派生产物 | 没有结构化空间适用、安装证据或 zone 适用字段；包围盒/锚点不能单独证明安装条件 | 004 |
| StyleKit 候选 | `scene_compiler.assets`、`scene_compiler.catalog` | 房间族、类别别名、名称提示和 role 仍参与旧候选路径；不在 001 切换 | 002 |
| 历史布局/绑定 | `FurnitureLayoutOverride`、prepare/scene 快照 | 可盘点 solver/schema/rules 版本和 resolver hash；历史快照不得被迁移回写 | 002、003、006 |

已明确的房间冲突基线：

- `餐厅` 在家具目录中是餐厅，但资产匹配路径会因“厅”片段使用 `living_room` 兼容键。
- `客餐厅` 在布局目录有独立分支，旧资产匹配仍可能只看到 `living_room`，无法表达会客区和就餐区用途差异。
- 空房间或未知值在不同入口可能退回 `general`、无 StyleKit 规则或其他启发式结果；未知不等于满足空间硬条件。

## 3. 统一目录基线

注册表冻结 39 个目标条目加 1 个历史 `dining` 条目，共 40 个编码。`dining_set` 只表示已确认的完整组合资产，不要求运营新增组合模型；`dining_table` 与 `dining_chair` 的成员求解留给 005。

当前状态计数：

- `legacy_supported`：10 个，表示已有目录/规则路径可观察到，不表示新 matcher 已切换。
- `pending_evidence`：29 个，表示目录编码和候选策略已建立，但仍需真实模型形态、尺寸、安装或环境证据。
- `historical_only`：1 个，即历史 `dining`，不能直接推断为单桌或完整桌椅组。

类别的 `recommended_contexts` 是软推荐，具体关联以结构化 room type + zone 记录；`required_conditions` 是硬条件清单。推荐缺失时保持中性，硬条件未知时保持 unresolved/不可自动适用，不能因风格或空间高分绕过。

当前 `FURNITURE_CATALOG` 的 15 个房间键、23 个不同家具名称均已映射到注册表编码；盘点报告的 `unmapped_names` 为空。这个结果只证明代码目录覆盖，不证明数据库资产、模型内容或真实设备已经覆盖。

兼容投影仍显式保留旧 13 项（含历史 `dining`、`vanity` 等现有值），并由注册表校验编码存在且不重复。数据库盘点还会将待播种标准目录的 code/alias 与租户现有值逐项比较；冲突必须在迁移前人工审核。`semantic_category`、`layout_category`、旧种子和旧 API 不在本任务删除或重命名。

## 4. 规则参数与错误样例

当前布局实现观察到的几何参数单位为毫米，代表既有实现基线，不是本任务新增放宽：墙边间隙 50、门前净空 900、卧室入门转向净空 650、客餐厅分区最小距离 2500、餐桌实体净空 700、餐桌使用净空 450、衣柜前净空 500、厨房前净空 400、卫生间前净空 650、厨具最小间距 450。任务 004 才会将类别/空间/安装形态与这些规则建立同源参数合同。

需要保留并在后续任务修复的可复现基线：

| 样例 | 当前证据 | 目标 |
| --- | --- | --- |
| 通用 `table` 跨类别回退 | 现有目录别名加载器允许 `coffee_table`/`dining` 看到 `table`，回归测试已固定旧行为 | 002 删除未登记的跨类型候选旁路 |
| “含厅即客厅” | `scene_compiler.assets` 用 room type 文本包含“厅”进入 `living_room` | 002 统一规范化，餐厅不进入客厅策略 |
| StyleKit 不能表达独立 zone 用途 | 旧路径主要读取 `living_room`/`bedroom` 房间族键 | 002 引入结构化空间/功能区上下文 |
| 历史 `dining` 二义性 | 旧类别可能表示单桌或完整餐桌椅，现有资产字段不足以可靠区分 | 005 以证据迁移，未知保持历史并报告 |

本次未提交故意失败测试，也未修改生产 matcher；错误样例以报告和现有测试证据记录。

## 5. 迁移检查清单

后续 003/006 必须逐项形成 dry-run、apply、回滚和实际环境证据：

- [ ] 盘点全局/租户类别、软删/启停、code/alias 冲突；冲突批次拒绝 apply，不以排序覆盖租户值。
- [ ] 盘点资产引用、active version、真实尺寸、通过的派生产物、StyleKit、布局覆盖和历史快照；无映射类别不按名称静默合并。
- [ ] 为已确认的自定义映射保留原 `semantic_category`，只生成一次标准类别解析；未确认的 code/alias、形态和安装证据进入人工审核。
- [ ] 新内置种子必须使用新 Alembic migration，保留旧迁移 `260821_semantic_categories`，执行前有旧值校验、事务边界、版本记录和幂等 dry-run。
- [ ] 不改写已存在的 prepare、scene spec、layout override 和冻结任务；新空间/规则身份变化要通过版本和失效策略处理。
- [ ] 未获得的线上数据库、小程序契约消费、真实模型内容、远端发布和真机行为转入 006 准入项，不把本地测试通过标记为已验收。

## 6. 结果边界

本基线只完成代码来源复核、纯数据注册表、旧目录投影校验、脱敏/夹具盘点和迁移清单。没有生产类别播种、业务数据迁移、API/client 变更、管理端页面变更、匹配器切换或跨仓发布。
