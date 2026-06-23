# 智能算量只读详情与操作页导航实施计划

> **供 agent 执行：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 逐任务执行；所有步骤使用复选框实时记录状态。

**任务编号：** quantity-operation-navigation
**目标：** 将智能算量详情收敛为只读审阅页，并在列表操作列提供物料匹配、版本管理、导出管理与同步异常的独立工作流入口。
**架构：** 路由为五种页面分别绑定懒加载组件，所有页面要求 `quantity:read`。现有 Pinia store 和可替换 `quantityRepository` 继续作为唯一数据入口；各操作页只组合已有业务组件及各自的最小交互状态。
**技术栈：** Vue 3、TypeScript、Vue Router、Pinia、Element Plus、Vitest、Vue Test Utils。
**设计依据：** [智能算量只读详情与操作页导航设计](../specs/2026-06-23-quantity-readonly-detail-operation-navigation-design.md)

---

### 任务 1：列表操作入口、路由与只读详情

**状态：** 已完成

**文件：**
- 修改：`apps/admin-web/src/router.ts`
- 修改：`apps/admin-web/src/views/quantity/QuantityList.vue`
- 修改：`apps/admin-web/src/views/quantity/QuantityList.test.ts`
- 修改：`apps/admin-web/src/views/quantity/QuantityDetail.vue`
- 新增：`apps/admin-web/src/views/quantity/QuantityDetail.test.ts`

- [x] **步骤 1：为列表入口和只读边界编写失败测试。**

```ts
expect(wrapper.get('[data-action="material-matching"]').exists()).toBe(true);
await wrapper.get('[data-action="material-matching"]').trigger('click');
expect(push).toHaveBeenCalledWith('/supply/quantities/quantity-sheet-001/material-matching');
expect(wrapper.text()).not.toContain('复制运营版本');
expect(wrapper.text()).not.toContain('查看差异');
```

- [x] **步骤 2：运行定向测试并确认失败。**

```sh
npm --workspace apps/admin-web run test -- QuantityList.test.ts QuantityDetail.test.ts
```

预期：列表缺少四个入口，且详情页仍包含写操作控件。

- [x] **步骤 3：新增精确的子路由与列表操作列。**

```ts
{ path: "quantities/:id/material-matching", component: () => import("./views/quantity/QuantityMaterialMatching.vue"), props: route => ({ sheetId: route.params.id }), meta: { title: "物料匹配", permission: "quantity:read" } }
```

在列表末列放置 `查看详情`、`物料匹配`、`版本管理`、`导出管理`、`同步异常` 五个 `el-button link`，四个工作流入口的 `data-action` 分别为 `material-matching`、`versions`、`exports`、`sync-failures`；操作列 `min-width="320"`，按钮容器可换行。

- [x] **步骤 4：移除详情页的所有写入和工作流组件。**

详情仅加载算量单、渲染项目/版本摘要、`MaterialSummary`、`FaceTable` 和价格授权者可读的总价；不再导入 `PartTable`、`SkuMappingDialog`、`ExportDialog`、`SyncFailurePanel` 或 `VersionCompare`。

- [x] **步骤 5：运行定向测试并确认通过。**

```sh
npm --workspace apps/admin-web run test -- QuantityList.test.ts QuantityDetail.test.ts
```

预期：所有断言通过。

- [x] **步骤 6：提交本任务。**

```sh
git add apps/admin-web/src/router.ts apps/admin-web/src/views/quantity/QuantityList.vue apps/admin-web/src/views/quantity/QuantityList.test.ts apps/admin-web/src/views/quantity/QuantityDetail.vue apps/admin-web/src/views/quantity/QuantityDetail.test.ts
git commit -m "Separate quantity list actions from detail"
```

### 任务 2：实现四个独立操作页面

**状态：** 已完成

**文件：**
- 新增：`apps/admin-web/src/views/quantity/QuantityMaterialMatching.vue`
- 新增：`apps/admin-web/src/views/quantity/QuantityVersionManagement.vue`
- 新增：`apps/admin-web/src/views/quantity/QuantityExportManagement.vue`
- 新增：`apps/admin-web/src/views/quantity/QuantitySyncFailures.vue`
- 新增：`apps/admin-web/src/views/quantity/QuantityOperationPages.test.ts`

- [x] **步骤 1：编写四页的失败测试。**

```ts
expect(wrapper.text()).toContain('返回详情');
expect(wrapper.findComponent(PartTable).exists()).toBe(true);
expect(wrapper.findComponent(SkuMappingDialog).exists()).toBe(true);
```

同一测试文件还应验证版本管理页存在 `VersionCompare`，导出管理页存在 `ExportDialog`，同步异常页存在 `SyncFailurePanel`；四页均以 `quantity-sheet-001` 加载同一份 mock 数据。

- [x] **步骤 2：运行测试并确认新页面模块尚不存在。**

```sh
npm --workspace apps/admin-web run test -- QuantityOperationPages.test.ts
```

预期：FAIL，原因是待创建的页面组件无法导入。

- [x] **步骤 3：实现物料匹配页。**

页面加载 `store.loadDetail(sheetId, canReadPrices)` 和 `store.loadSupplementary(sheetId)`，使用 `ComponentTree` 筛选 `PartTable`，保留 `SkuMappingDialog` 与 `store.savePart`；仅 `quantity:write` 用户可保存或匹配。

- [x] **步骤 4：实现版本、导出和同步异常页。**

版本页使用 `createOperationVersion`、`loadComparison` 和 `VersionCompare`；导出页使用 `ExportDialog` 与 `requestExport`；异常页使用 `SyncFailurePanel` 与 `retryFailure`。每页顶部均提供 `router.push('/supply/quantities')` 与 `router.push('/supply/quantities/' + sheetId)`。

- [x] **步骤 5：运行页面测试并确认通过。**

```sh
npm --workspace apps/admin-web run test -- QuantityOperationPages.test.ts
```

预期：四页均能加载同一 mock 算量单，且操作组件位置正确。

- [x] **步骤 6：提交本任务。**

```sh
git add apps/admin-web/src/views/quantity/QuantityMaterialMatching.vue apps/admin-web/src/views/quantity/QuantityVersionManagement.vue apps/admin-web/src/views/quantity/QuantityExportManagement.vue apps/admin-web/src/views/quantity/QuantitySyncFailures.vue apps/admin-web/src/views/quantity/QuantityOperationPages.test.ts
git commit -m "Add dedicated quantity operation pages"
```

### 任务 3：更新 UI 合约并完成回归验证

**状态：** 已完成

**文件：**
- 修改：`apps/admin-web/scripts/validate-ui-contract.mjs`
- 修改：`docs/superpowers/plans/2026-06-21-task-quantity-v2-intelligent-quantity-implementation-plan.md`
- 修改：本计划文件

- [x] **步骤 1：扩展 UI 合约的失败断言。**

```js
assertIncludes(quantityList, 'data-action="material-matching"');
assertExcludes(quantityDetail, 'SkuMappingDialog');
assertIncludes(materialMatching, 'PartTable');
```

该脚本还需验证列表其余三个操作 `data-action`、详情不含 `ExportDialog` / `SyncFailurePanel` / `VersionCompare`，以及新页面分别使用正确业务组件。

- [x] **步骤 2：运行 UI 合约并确认在实现前失败。**

```sh
npm --workspace apps/admin-web run validate:ui
```

预期：未满足的新入口或页面组件会触发断言。

- [x] **步骤 3：实现合约断言并运行全量前端验证。**

```sh
npm --workspace apps/admin-web run test
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
npm --workspace apps/admin-web run build
git diff --check
```

预期：全部命令退出码为 0。

- [x] **步骤 4：实时更新计划状态并提交。**

将本计划的已完成步骤标为 `[x]`，并将主计划任务 9 保持为“进行中”，新增本计划链接；只暂存本任务涉及文件。

```sh
git add apps/admin-web/scripts/validate-ui-contract.mjs docs/superpowers/plans/2026-06-23-quantity-readonly-detail-operation-navigation-implementation-plan.md docs/superpowers/plans/2026-06-21-task-quantity-v2-intelligent-quantity-implementation-plan.md
git commit -m "Verify quantity operation navigation"
```
