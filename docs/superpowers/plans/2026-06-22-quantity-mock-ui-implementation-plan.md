# 智能算量 Mock 数据与紧凑列表实施计划

> **供 agent 执行：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 逐任务执行；所有步骤使用复选框实时记录状态。

**任务编号：** quantity-mock-ui
**目标：** 让智能算量使用可替换的 mock repository 提供完整验收数据，并将列表页改为与管理端一致的紧凑工作台风格。
**架构：** Store 仅依赖 `QuantityRepository`。默认统一出口指向内存 mock；mock 覆盖列表、详情、SKU 搜索与各项写操作。列表页使用现有 Element Plus 与全局样式 token，不再依赖原生表格或 API 错误文本。
**技术栈：** Vue 3、TypeScript、Pinia、Element Plus、Vitest、Vue Test Utils。
**设计依据：** [智能算量 Mock 数据与紧凑列表设计](../specs/2026-06-22-quantity-mock-ui-design.md)

---

## 文件结构与职责

### 新增

- `apps/admin-web/src/quantity/quantity.types.ts`：前端算量数据、SKU 候选与 repository 接口。
- `apps/admin-web/src/quantity/mockQuantityRepository.ts`：两张内置算量单及内存交互实现。
- `apps/admin-web/src/quantity/quantityRepository.ts`：默认 mock 统一出口。
- `apps/admin-web/src/quantity/mockQuantityRepository.test.ts`：mock 筛选、编辑、导出与重试行为测试。
- `apps/admin-web/src/views/quantity/QuantityList.test.ts`：列表紧凑 UI 与 mock 展示测试。

### 修改

- `apps/admin-web/src/stores/quantity.ts`：改为调用 repository，并提供 mock SKU 搜索。
- `apps/admin-web/src/stores/quantity.test.ts`：从 API mock 改为 repository 行为测试。
- `apps/admin-web/src/views/quantity/QuantityList.vue`：改用 `ops-page`、Element Plus 筛选栏与紧凑表格。
- `apps/admin-web/src/views/quantity/QuantityDetail.vue`：使用共享前端 Quantity 类型。
- `apps/admin-web/src/views/quantity/SkuMappingDialog.vue`：从 material API 改为 Quantity Store 的 SKU 候选搜索。
- `apps/admin-web/scripts/validate-ui-contract.mjs`：断言列表使用 `el-table`、`data-table` 和 mock 数据入口。
- `docs/superpowers/plans/2026-06-21-task-quantity-v2-intelligent-quantity-implementation-plan.md`：记录本任务级计划与 mock 验收前置。

## 任务 1：建立智能算量 mock repository

**状态：** 已完成

- [x] **步骤 1：写失败 repository 测试**：创建 `mockQuantityRepository.test.ts`，使用独立 repository 实例验证默认返回两张算量单、按 `keyword/status` 筛选、匹配 SKU 后详情更新、创建导出记录及重试失败项后 `retriable=false`。

```ts
const repository = createMockQuantityRepository();
expect((await repository.listSheets()).items).toHaveLength(2);
expect((await repository.listSheets({ keyword: "云栖" })).items[0].project_code).toBe("XM-20260618-001");
await repository.updatePart("quantity-sheet-001", "operation-v2", "part-paint", { sku_id: "sku-paint-white" });
expect((await repository.getSheet("quantity-sheet-001")).parts.find((part) => part.id === "part-paint")?.mapped_sku_name).toBe("净味墙面漆·暖白");
```

- [x] **步骤 2：运行失败测试**：执行 `npm --workspace apps/admin-web run test -- src/quantity/mockQuantityRepository.test.ts`，预期因 `createMockQuantityRepository` 模块不存在失败。

- [x] **步骤 3：定义类型与接口**：新增 `quantity.types.ts`，从生成 schema 导出 `QuantitySheet*`、`QuantityPart`、`QuantityFace`、`QuantityComparison`、`QuantityExport`、`QuantitySyncFailure` 类型，并定义：

```ts
export interface QuantityRepository {
  listSheets(filters?: QuantityListFilters): Promise<QuantitySheetListResponse>;
  getSheet(sheetId: string): Promise<QuantitySheetDetail>;
  createOperationVersion(sheetId: string, input: OperationVersionInput): Promise<QuantityOperationVersion>;
  updatePart(sheetId: string, operationVersionId: string, partId: string, input: PartUpdateInput): Promise<QuantityPart>;
  compareOperations(sheetId: string, leftId: string, rightId: string): Promise<QuantityComparison>;
  listExports(sheetId: string): Promise<QuantityExport[]>;
  createExport(sheetId: string, input: ExportInput): Promise<QuantityExport>;
  listSyncFailures(sheetId: string): Promise<QuantitySyncFailure[]>;
  retryFailure(sheetId: string, failureId: string): Promise<Record<string, string>>;
  searchSkus(keyword?: string): Promise<QuantitySkuCandidate[]>;
}
```

- [x] **步骤 4：实现内存 mock**：新增 `mockQuantityRepository.ts`，以工厂函数克隆两张样例算量单与 SKU 候选；所有写操作只修改工厂闭包内状态。`updatePart` 按 `sku_id` 写回 SKU 名称、单价、小计，`createOperationVersion` 克隆当前运营版本，`compareOperations` 返回预置或计算出的差异，`createExport` 插入 `pending` 记录，`retryFailure` 关闭对应失败项的可重试标记。

- [x] **步骤 5：创建统一出口**：新增 `quantityRepository.ts`：

```ts
import { createMockQuantityRepository } from "./mockQuantityRepository";
export const quantityRepository = createMockQuantityRepository();
```

- [x] **步骤 6：运行通过测试**：执行 `npm --workspace apps/admin-web run test -- src/quantity/mockQuantityRepository.test.ts`，预期全部通过。

- [x] **步骤 7：提交**：

```sh
git add apps/admin-web/src/quantity
git commit -m "Add quantity mock repository"
```

## 任务 2：让 Store 与详情交互使用统一出口

**状态：** 未开始（下一项）

- [ ] **步骤 1：写失败 Store 测试**：替换 `stores/quantity.test.ts` 中 API 函数 mock，mock `quantityRepository`，断言 `loadSheets`、`loadDetail`、`savePart`、`requestExport` 与 `retryFailure` 均调用 repository；继续断言无价格权限时 Store 去除 `unit_price`、`subtotal`、`price_list_name` 与 `total_amount`。

```ts
await store.loadDetail("quantity-sheet-001", false);
expect(quantityRepository.getSheet).toHaveBeenCalledWith("quantity-sheet-001");
expect(store.currentSheet?.total_amount).toBeUndefined();
```

- [ ] **步骤 2：运行失败测试**：执行 `npm --workspace apps/admin-web run test -- src/stores/quantity.test.ts`，预期因 Store 尚直接调用 API 而失败。

- [ ] **步骤 3：改造 Store**：把 `stores/quantity.ts` 的 API imports 替换为 `quantityRepository` 和 `quantity.types.ts`；保持现有 public action 名称与价格裁剪逻辑不变；新增 `searchSkus(keyword)`，返回 `quantityRepository.searchSkus(keyword)`。

- [ ] **步骤 4：改造详情类型与映射弹窗**：在 `QuantityDetail.vue` 从 `quantity.types.ts` 导入 `QuantityPart`；在 `SkuMappingDialog.vue` 调用 `useQuantityStore().searchSkus(keyword)`，使用 `QuantitySkuCandidate` 渲染编号、名称、品牌和规格，删除 `searchMaterials` 与 `MaterialSearchItem` 依赖。

- [ ] **步骤 5：运行通过测试**：执行 `npm --workspace apps/admin-web run test -- src/stores/quantity.test.ts src/views/quantity/PartTable.test.ts`，预期全部通过。

- [ ] **步骤 6：提交**：

```sh
git add apps/admin-web/src/stores/quantity.ts apps/admin-web/src/stores/quantity.test.ts apps/admin-web/src/views/quantity/QuantityDetail.vue apps/admin-web/src/views/quantity/SkuMappingDialog.vue
git commit -m "Use quantity repository in admin flows"
```

## 任务 3：改造紧凑列表与 UI 验收

**状态：** 未开始

- [ ] **步骤 1：写失败列表组件测试**：新增 `QuantityList.test.ts`，挂载 Pinia Store 后断言默认显示“云栖样板间”和“望江府全屋改造”、含 `.data-table`、搜索“没有匹配”后显示空状态、页面文本中不出现 `Not Found`。

```ts
expect(wrapper.find(".data-table").exists()).toBe(true);
expect(wrapper.text()).toContain("云栖样板间");
await wrapper.get("input").setValue("没有匹配");
await wrapper.get("button").trigger("click");
expect(wrapper.text()).toContain("暂无算量单");
```

- [ ] **步骤 2：运行失败测试**：执行 `npm --workspace apps/admin-web run test -- src/views/quantity/QuantityList.test.ts`，预期因原生表格和 API 依赖不满足断言而失败。

- [ ] **步骤 3：实现紧凑列表**：将 `QuantityList.vue` 外层改为 `ops-page`；使用 `.page-title` 和 `.page-subtitle`；筛选栏使用 `el-input`、`el-select`、`el-button`；数据区使用 `el-table size="small" class="data-table"`、`el-tag size="small"`、`v-loading` 与 `el-alert`。项目编号使用 `code-text`，详情操作继续跳转原路由。

- [ ] **步骤 4：更新 UI 合约**：在 `validate-ui-contract.mjs` 断言 `QuantityList.vue` 包含 `el-table`、`data-table`、`el-alert` 和 `quantityRepository` 入口，且不包含原生 `<table`。

- [ ] **步骤 5：运行通过测试**：执行 `npm --workspace apps/admin-web run test -- src/views/quantity/QuantityList.test.ts`，预期全部通过。

- [ ] **步骤 6：完成前验证**：依次执行：

```sh
npm --workspace apps/admin-web run test
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
npm --workspace apps/admin-web run build
git diff --check
```

- [ ] **步骤 7：提交**：

```sh
git add apps/admin-web/src/views/quantity/QuantityList.vue apps/admin-web/src/views/quantity/QuantityList.test.ts apps/admin-web/scripts/validate-ui-contract.mjs
git commit -m "Polish quantity mock list UI"
```
