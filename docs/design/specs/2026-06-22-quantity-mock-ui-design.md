# 智能算量 Mock 数据与紧凑列表设计

**日期：** 2026-06-22
**状态：** 已落地（mock 数据访问层与紧凑列表已实现，见 `apps/admin-web/src/quantity/`）
**范围：** `apps/admin-web` 的智能算量数据访问层、内置验收样例与列表页视觉一致性；不修改后端 API、数据库结构或 OpenAPI 契约。

## 1. 背景与目标

智能算量列表当前直接请求后端 API。没有 SU 同步数据时列表为空；管理端代理复用旧 API 进程时会显示 `Not Found`。同时，列表使用原生表格和页面私有字号，未遵循材料管理等页面的紧凑工作台样式。

本次改为与项目管理一致的 repository + mock 方案。前端在本期不依赖智能算量 API 即可完整验收列表、详情和主要业务交互；后续对接真实 API 时只替换统一 repository 出口。

## 2. 数据访问架构

```text
Quantity 页面组件
        ↓
Quantity Store
        ↓
QuantityRepository（统一出口）
        ├─ MockQuantityRepository（本期默认）
        └─ ApiQuantityRepository（后续实现）
```

- 页面和 store 不直接引用 mock 数组或 API 方法。
- `src/quantity/quantity.types.ts` 定义算量单、详情、筛选、SKU 候选、导出、失败项和 repository 方法签名，长期保留。
- `src/quantity/mockQuantityRepository.ts` 保存内置样例、内存状态与完整交互实现。
- `src/quantity/quantityRepository.ts` 是唯一的数据访问出口，本期导出 mock 实现。
- 现有 `src/../development/api-integration/quantity.ts` 保留作为未来 `ApiQuantityRepository` 的底层调用，不再由页面和 store 直接依赖。
- 未来真实 API 接入时新增 `apiQuantityRepository.ts`，实现同一接口，并只修改统一出口。

## 3. 内置样例与交互

默认提供两张可验收算量单：

| 项目 | 数据覆盖 |
|---|---|
| 云栖样板间 | 两个模型/运营版本、组件树、面级明细、已匹配与待匹配部品、材料汇总、版本差异、含价与不含价导出记录 |
| 望江府全屋改造 | 第二个项目、不同同步状态、可重试同步失败记录 |

mock 必须支持并在当前会话内保存以下动作：

- 按项目名称、编号和状态筛选列表；
- 查看详情、组件筛选部品和面级明细；
- 搜索 SKU 候选并匹配 SKU；更新数量和备注；
- 创建/复制运营版本，并返回可比较的版本差异；
- 创建 Excel/PDF、详细/简版、含价/不含价导出记录；
- 查看并重试同步失败项。

刷新页面后恢复内置样例，所有 mock 写操作不伪装为服务端已持久化。

## 4. 价格权限

mock repository 返回完整业务状态，但 Store 沿用现有字段裁剪逻辑：无 `quantity:price:read` 时不向页面暴露单价、小计、总价、价格表或含价对比字段。

无价格读取权限时：

- 不显示含价导出选项；
- 只能看到自己创建的不含价导出记录；
- 版本对比不显示价格变化。

## 5. 列表视觉规则

列表页必须复用[管理端 Web 全局设计规范](./2026-06-28-admin-list-page-style-spec.md)中的列表页章节：

- 使用 `.ops-page`、`.content-panel`、`.filter-bar`、`.data-table` 和全局字号 token；
- 使用 `el-input`、`el-select`、`el-button`、`el-table size="small"` 与 `el-tag size="small"`，不再使用原生 input、select、table；
- 页面标题使用 `.page-title`（20px），面板标题使用 `.panel-title`（14px），表头使用 11px token，表格行保持紧凑；
- 加载和错误状态使用 Element Plus 的 `v-loading` 与 `el-alert`，不直接渲染裸文本错误；
- 空状态仅在 mock 列表经筛选后无结果时显示，默认样例列表必须有数据。

## 6. 测试与验收

先写失败测试，再实现：

- mock repository：默认样例、筛选、SKU 匹配、部品更新、运营版本创建、导出和失败重试；
- Quantity Store：通过统一 repository 加载样例并保持价格脱敏；
- QuantityList：使用紧凑 Element Plus 表格、默认展示样例、筛选无结果显示空状态，不显示 API 的 `Not Found`。

验证命令：

```sh
npm --workspace apps/admin-web run test
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
npm --workspace apps/admin-web run build
```

验收标准：启动管理端且不启动 API 时，智能算量列表仍展示两条内置数据；完成主要交互后刷新页面恢复样例；视觉密度与材料管理列表一致。
