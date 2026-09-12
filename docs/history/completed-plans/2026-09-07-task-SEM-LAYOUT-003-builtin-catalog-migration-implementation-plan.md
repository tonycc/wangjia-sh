# SEM-LAYOUT-003 内置类别与存量迁移plans

状态: 已完成

任务编号: SEM-LAYOUT-003

前置任务: SEM-LAYOUT-002 已完成

依据: [优化方案](../specs/2026-09-07-semantic-layout-category-optimization-design.md) §3.4–3.6、§4、§5.2、§9；[总plans](2026-09-07-semantic-layout-category-optimization-implementation-plan.md)；[已确认页面设计（修订 3）](../../product/prototypes/2026-09-07-semantic-category-admin-review.md)。

## 1. 目标

播种经过 001 确认的唯一标准类别目录及旧字段兼容投影，并安全处理自定义类别映射、别名和资产引用。保留现有管理端页面与人工 CRUD，内置类别无需重复人工配置；不另播种一份布局类别目录。

类别数量不是资产覆盖率；迁移完成不等于每个类别已经有可布局模型。

空间偏好沿用系统默认、模型有证据时细化；不批量生成空间专属类别，不把缺少适用信息的模型标为全空间适用。保持普通运营录入流程不增加必填技术字段。

## 2. 涉及文件和模块

- `apps/../development/api-integration/app/domains/design_assets/semantic_categories.py`、`models.py`、`schemas.py`、`router.py` 及现有类别维护服务。
- `apps/../development/api-integration/app/domains/design_assets/category_registry.py`（拟由 001 新增），提供唯一标准编码及兼容投影的校验依据。
- `apps/../development/api-integration/app/db/migrations/versions/` 下新增迁移；保留 `260821_semantic_categories.py` 不变。
- 001 的类别盘点脚本；拟新增 `apps/../development/api-integration/scripts/migrate_semantic_layout_categories.py`，复用已有数据库会话和命令风格。
- `apps/admin-web/src/views/config/SemanticCategoryConfig.vue`、配置页入口，以及 `apps/admin-web/src/views/design-assets/index.vue` 和既有类别选择消费者：按确认设计局部调整，不重建应用壳层。资产详情仅统一类别显示；可选说明面板未自动纳入。
- `apps/admin-web/src/views/design-assets/semantic-category-labels.ts`、对应测试和 `apps/admin-web/src/../development/api-integration/client.test.ts`。
- design_assets、scene_compiler、类别 API、脚本及 migration 测试；公开 schema 确有变化时同步生成 client。

## 3. 开发步骤

- [x] 1. 整理 001 的旧值/新值清单，包含类别/别名/引用、房间类型歧义和模型空间适用证据来源；无法核实的记录保持未知。若需新增持久元数据字段，先记录 schema/model/migration、版本/默认值与恢复策略，再实施，不仅给 JSON 写入未定义键。
- [x] 2. 新增 Alembic 种子快照，校验其与唯一类别注册表一致；内置 layout_category 为系统生成的同码兼容值，旧 layout_categories 列表从同一目录派生，不另建配置源。升级前检测新全局 code 与租户 code/alias 的冲突，存在冲突则拒绝该批写入并报告，不依赖排序覆盖。
- [x] 3. 实现默认只读 dry-run、显式范围 apply、执行前旧值校验、事务边界、幂等重跑和结果报告；数据库连接与凭据沿用环境配置，报告不输出连接串或私密资产内容。
- [x] 4. 回填经确认的类别映射/引用，并按已定义版本合同接入模型用途偏好和安装限制证据；原 code、启停/软删状态与未知条件保留。空间偏好缺失采用中性或类别默认，不改写为全部适用，不从房间名称补设施；不合并 children_bed/armchair、不重写历史快照、不猜测 dining 形态。
- [x] 5. 生成逐项恢复清单并实现按预期新值校验后恢复；被新资产引用的内置行不得直接删除。验证执行中失败、用户随后编辑、部分完成后重跑的处理。
- [x] 6. 按确认设计完成管理端局部交互及测试夹具适配，保持现有字段名与人工能力：
  - [x] 6.1 统一标题、列、筛选、弹窗为“物品类别”，来源为系统内置 / 租户自定义；可选关联移入默认折叠的高级设置，折叠不清值，未关联提示始终可见，清空显式传 null。
  - [x] 6.2 消费 002 生成的只读推荐契约，展示多空间 / 功能区、来源及未知状态；不维护前端生产关系表，不增加用户自定义空间集合或规则覆盖表单。
  - [x] 6.3 新建资产增加默认全部、可跳过的空间 / 功能区查找控件，复用可搜索类别选择组件，支持名称 / 编码 / 别名。类别仍必填且只选一次。
  - [x] 6.4 切换条件保留已选类别、名称和文件；失效功能区仅回到全部。已选类别不匹配时固定展示并提示，查看全部清除空间 / 功能区 / 关键词而保留业务输入。关闭重开重置查找状态。
  - [x] 6.5 无结果提供恢复入口；未关联、无推荐及允许选择的历史类别在完整目录中可发现。推荐缺失 / 单独失败可回退已授权的完整目录，目录失败显示重试；遵循启停 / 权限 / 租户缓存隔离。
  - [x] 6.6 创建请求显式取既有业务字段，不提交三个查找值，不改 metadata / 实际空间 / 安装证据 / prepare；回归 CRUD、可空映射、引用保护和权限。
- [x] 7. 在修复并发、冻结快照、状态保留和自定义类别边界后，重新验证隔离 PostgreSQL 升级、重复执行、冲突拒绝、失败恢复、资产引用和目录返回；分开记录种子条目数、已审核资产数与未匹配原因。
- [x] 8. 完成后端、脚本、管理端及必要契约检查，同步总计划、MVP 入口和本任务状态。

## 4. 验证

```sh
cd apps/api
uv run pytest tests/domains/design_assets/test_semantic_categories.py tests/domains/scene_compiler/test_catalog_aliases.py tests/../development/api-integration/test_design_asset_operations_routes.py
uv run ruff check .
```

实施时补上新增脚本和迁移测试。仅在已经确认连接至隔离测试库后执行 `uv run alembic upgrade head`；真实存量迁移在 006 的环境准入后执行，不在本任务顺带执行生产 apply。

管理端先读取项目设计规范和现有页面基准，再执行 `npm run typecheck:admin`、`npm run lint:admin` 及受影响 Vitest。若触及页面代码，执行 `npm --workspace apps/admin-web run validate:ui`。公开契约变更按总计划 §5 重新生成并做漂移检查。

重点覆盖 A05、A12、A15，以及新增类别在严格匹配下的实际候选结果；校验同码兼容值、列表派生、原分类保留和自定义映射一步解析。不新增重复可编辑资产分类列，不删除旧列。SQLite 单测不能替代 PostgreSQL 迁移演练。

补充 A17/A19/A20 的数据边界：旧空间值只作可追踪转换、歧义/条件未知保留、空间偏好缺省不等于全部适用；模型证据修改有版本/摘要并触发相应 prepare 校验，已冻结任务仍可读取旧证据。元数据新增字段涉及公开契约时，按总计划完成生成与漂移检查。

新增 A21–A25 管理端用例：统一文案 / 高级关联、组合查找 / 直接搜索 / 查看全部、跨筛选保留、关闭重开、无结果和推荐缺失、权限 / 租户隔离。对同一类别与文件分别通过多种查找路径录入，断言业务请求相同且不包含查找字段；通过 API 验证持久数据与渲染身份未被筛选改变。执行实际组件 Vitest / UI 交互验证，不以静态原型测试替代。

## 5. 影响与退出条件

仅按确认设计调整类别和资产录入交互，不改变权限设计、不增加人工规则配置步骤。无映射类别失去基于名称的自动匹配能力是 002 的行为变更，必须有影响报告，不以“原功能保留”掩盖它。

退出条件：已冻结目录可以可靠播种；冲突不被覆盖；回填和恢复均有验证；管理端回归通过。不能识别的组合/安装形态移交 004/005，真实环境执行移交 006，并保持相应门禁未完成。

## 6. 执行记录

已完成。目标 migration revision 为 `260907_semcat_registry`，目录版本为 `semantic-layout-category-registry-v1`。已修复自定义类别优先级、apply/restore 版本保护、迁移内冻结种子、既有启停/软删状态保留和房间/功能区组合筛选，并完成回归验证。示例夹具均为隔离库脱敏数据，不代表线上盘点结果；未连接项目默认开发/业务数据库，未执行真实存量 apply。

验证记录：后端受影响回归 188 项通过；新增迁移/回填专项测试 9 项、管理端受影响 Vitest 21 项、typecheck、lint、UI 契约和 Python Ruff 通过。隔离 PostgreSQL 空库升级与重复执行通过，最终 revision 为 `260907_semcat_registry`；全局目录 40 条且 40 条为同码兼容投影；自定义 `storage` 保持版本不变，历史 `closet` 完成 `v1→v2` 回填并按 `v2→v3` 恢复。真实环境 apply 仍由 006 负责。
