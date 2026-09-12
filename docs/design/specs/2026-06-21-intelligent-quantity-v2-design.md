# 智能算量 v2 设计

**日期：** 2026-06-21
**状态：** 已确认，待plans
**范围：** 以智能算量 v2 替代现有报价管理与 SU v1 推送协议；涉及 SU 插件协议、后端领域/数据库/API、生成的 API client 和管理端。
**plans：** 智能算量 v2 plans

## 1. 目标与决策

智能算量用于承接设计师在 SketchUp（SU）中通过插件同步的模型算量数据。设计师在平台中按组件为部品匹配材料库 SKU；运营人员复核、调整、查看冻结价格与方案总价，并管理模型与运营版本。

本设计采用以下已确认决策：

- 智能算量是管理端一级业务模块，与业务管理、项目管理和材料管理平级。
- 采用新的 `quantity` 领域；删除旧 `quote` 领域及“报价管理”产品语义。
- 采用干净切换：系统未上线且无历史数据，不做旧表迁移、旧 API 兼容或双协议支持。
- SU 插件升级为 v2 协议，上传组件树、面级明细和部品清单。
- 每次 SU 同步产生只读模型版本；运营修改形成独立运营版本。
- 价格按运营版本冻结；设计师不可通过页面、API 或导出获得价格信息。

## 2. 产品信息架构

```text
智能算量
├─ 算量单列表
├─ 算量单详情
│  ├─ 项目概况
│  ├─ 模型版本与运营版本选择
│  ├─ 组件树
│  ├─ 部品清单与 SKU 匹配
│  ├─ 材料汇总
│  ├─ 面级明细
│  ├─ 版本对比
│  └─ 导出记录
└─ 同步异常与重试
```

### 2.1 算量单列表

展示项目编号、项目名称、当前模型版本、当前运营版本、同步状态、未匹配数量、创建/更新时间和关联方案。支持按项目、状态、创建时间和关联方案筛选。

### 2.2 算量单详情

- 项目概况：项目、户型、面积、楼栋、空间范围和模型基础信息。
- 组件树：按模型层级定位组件，展示组件编码、类型、数量来源与匹配状态。
- 部品清单：展示部品名称、规格、数量、单位、空间归属和匹配 SKU；支持匹配、替换、数量与备注调整。
- 材料汇总：按已匹配 SKU 汇总用量；运营人员可见品牌、单价、小计和总价，设计师仅见不含价格的用量。
- 面级明细：展示每个组件面的面积、周长、材质标签、空间和计算来源。
- 版本对比：展示模型/运营版本间组件、面、部品、数量、SKU、单价和总价的新增、删除与变更。

## 3. 角色与权限

| 权限 | 设计师 | 运营人员 | 说明 |
|---|---:|---:|---|
| `quantity:ingest` | SU 插件 | - | 提交 v2 模型算量数据、发起同步重试 |
| `quantity:read` | 是 | 是 | 查看不含价格的算量数据、版本和匹配状态 |
| `quantity:write` | 是 | 是 | 匹配 SKU、调整数量与备注，创建运营版本 |
| `quantity:price:read` | 否 | 是 | 获取单价、小计、总价和含价导出 |
| `quantity:export` | 仅不含价 | 含价/不含价 | 发起对应权限范围内的导出 |

`quantity:price:read` 必须在后端响应 schema、聚合计算和导出任务中实施字段级脱敏；管理端隐藏价格只是第二层保护，不能作为唯一控制点。

## 4. 数据模型与版本规则

### 4.1 核心实体

| 实体 | 职责 |
|---|---|
| `QuantitySheet` | 项目下的算量单入口，关联项目与当前版本 |
| `QuantityModelVersion` | 一次 SU v2 同步的只读模型快照与同步状态 |
| `QuantityComponent` | 模型中的树形组件，保留稳定组件编码、父级和计算来源 |
| `QuantityFace` | 组件下的面级明细，保留面积/周长/材质标签/空间归属 |
| `QuantityPart` | 可计价部品清单，记录规格、数量、单位与来源组件/面 |
| `QuantityOperationVersion` | 基于一个模型版本的可编辑运营快照与发布状态 |
| `QuantityMaterialSnapshot` | 运营版本内的 SKU、品牌、单价、用量、小计和价格表快照 |
| `QuantityExport` | 含价或不含价的异步导出记录 |
| `QuantitySyncFailure` | 同步失败原因、原始请求摘要、重试记录 |

所有实体均按 tenant 隔离，并保留创建/修改人和审计事件。

### 4.2 双层版本

- SU 每次成功同步为同一算量单创建一个新的模型版本，模型版本不可编辑。
- 每个模型版本至少有一个运营版本。设计师和运营人员对 SKU、数量、备注的保存写入运营版本，不覆盖模型原始数据。
- 已发布或已导出的运营版本不可修改；继续调整时复制创建新运营版本。
- 新模型版本自动继承前一版本中相同“组件编码 + 面/部品编码 + 材料标签”的 SKU 匹配；不能确定对应关系的项标记为待匹配。
- 历史模型版本与运营版本永久保留，可任意选择两版进行对比。

### 4.3 价格快照

- 物料匹配或显式重新计价时，写入 SKU 编号、名称、品牌、价格表、单价、用量与小计快照。
- 材料库调价不影响已经保存的运营版本与其方案总价。
- 需要使用最新价格时，基于当前版本创建新的运营版本并执行重新计价。

## 5. SU v2 同步协议

SU 插件仅使用 `/../development/api-integration/v1/su/quantities`，并在 payload 中声明 `protocol_version=2`。一次请求包含：

- 项目编号、模型唯一标识、模型版本标识、设计师和同步时间；
- 户型/面积/楼栋/空间范围等模型元数据；
- 带稳定编码和父子关系的组件树；
- 每个组件下带稳定编码的面级明细与计算来源；
- 每个组件或面产生的部品清单、规格、数量、单位、材料标签与空间归属；
- 插件版本、SU 版本与协议版本。

服务端以租户、项目编号、模型唯一标识、模型版本标识和幂等键判定重复同步。成功后创建模型版本和初始运营版本；失败时写入失败记录，返回可读错误码并支持重试。组件编码或层级不合法、面级数据缺失、单位不支持、重复版本和无权限均必须拒绝写入。

## 6. API 与管理端

管理端使用 `/supply/quantities` 路由：

- `GET /../development/api-integration/v1/supply/quantities`：算量单列表和筛选。
- `GET /../development/api-integration/v1/supply/quantities/{id}`：按权限返回算量单、版本、树、部品、汇总和价格字段。
- `POST /../development/api-integration/v1/supply/quantities/{id}/operation-versions`：创建/复制运营版本。
- `PATCH /../development/api-integration/v1/supply/quantities/{id}/operation-versions/{version_id}/parts/{part_id}`：匹配 SKU、调整数量与备注。
- `GET /../development/api-integration/v1/supply/quantities/{id}/compare`：返回两个模型/运营版本差异。
- `POST /../development/api-integration/v1/supply/quantities/{id}/exports`：按权限生成含价或不含价 Excel/PDF。
- `POST /../development/api-integration/v1/supply/quantities/{id}/sync-retries`：记录并发起同步重试。

API response 不得向无 `quantity:price:read` 的 subject 返回单价、小计、总价、价格表或任何可反推价格的汇总字段。OpenAPI 导出、`packages/api-client` 生成类型、管理端调用和 SU 插件契约必须同步更新。

## 7. 干净切换范围

本次切换删除以下旧内容，不保留桥接：

- `quote` 后端领域、旧 models/schemas/services/routers/tests/export worker；
- 历史 SU quote 推送入口与历史 supply quote API；
- `QuoteProject`、`QuoteImport`、`QuoteScene`、`BomItem`、`QuoteExport` 与对应旧表；新增 migration 负责删除旧表并创建智能算量新表；
- 管理端“报价管理”菜单、路由、页面、store、API 封装、UI 验证；
- `quote:*` 权限、旧 OpenAPI 契约、旧 API client 生成类型和相关文档。

材料库、项目管理、身份租户和现有基础设施保留。系统没有历史业务数据，因此不编写业务数据迁移或旧协议兼容代码；已提交的 Alembic 历史脚本仅保留迁移链完整性，不再对应任何运行时领域代码。

## 8. 验收与测试

- SU v2 的幂等同步、组件树/面级/部品持久化、失败记录和重试。
- 模型版本创建、运营版本复制、SKU 匹配继承、版本对比与价格冻结。
- 设计师价格脱敏、运营人员含价读取与含价/不含价导出。
- 跨租户隔离、组件编码冲突、非法层级、停用 SKU、价格缺失和并发版本写入。
- 后端 pytest/ruff/Alembic upgrade；OpenAPI 导出、API client 生成、契约漂移检查；管理端 typecheck/lint/UI 验证与目标页面验收。
