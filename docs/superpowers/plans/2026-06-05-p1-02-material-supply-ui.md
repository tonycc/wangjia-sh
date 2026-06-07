# P1-02 Material Supply UI 实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox（`- [ ]`）跟踪状态。

状态: 已完成

**目标:** 在 supply-web 内落地材料中心 UI，让具备权限的供应链用户可以浏览、搜索、维护材料、SKU 与价格表，完成 P1 Material 最小业务闭环。

**前置依赖:** P1-01 Material Domain 完成并通过 OpenAPI 导出、api-client 生成后，才可启动 P1-02。

**架构:** 基于 P0 的 `SupplyLayout`、router guard、`stores/auth.ts`、`stores/identity.ts` 扩展 Material 菜单、API 封装和 Pinia store。所有页面依赖 P1-01 后端接口与生成的 API client 类型，按 `meta.permission` 控制可见性和写操作。

**技术栈:** Vue 3、TypeScript、Vite、Pinia、Vue Router、Element Plus、现有 `apiRequest`、vue-tsc、eslint。

**上游依据:** [主 spec §8.2 Material 域](../specs/2026-06-05-supply-chain-extension-design.md#82-material-域)、[主 spec §9.3 Phase 1](../specs/2026-06-05-supply-chain-extension-design.md#93-phase-1material-域1-2-周)、[L3 ref §3.4-§3.6](../specs/2026-06-05-supply-chain-extension-l3-reference.md#34-前端路由代码示例)。

---

## 范围

- 新增 Material 菜单与路由：`/supply/materials/list`、`detail/:id`、`categories`、`brands`、`products`、`skus`、`price-lists`。
- 新增 Material API 封装与 Pinia store，支持类目树、列表搜索、详情、CRUD、价格表编辑/发布/归档。
- 实现 MT-01~MT-10、MT-12 的 supply-web 管理端 UI。
- 读页面需要 `material:read`；写入口需要 `material:write`；价格表写入口需要 `material:price:write`。
- 支持零权限/只读/写权限三类用户体验：无权限不显示菜单，只读隐藏写按钮，写权限显示表单。
- 大列表使用稳定分页和固定布局，不引入虚拟滚动依赖；若 500+ 行交互不流畅，再评估 `vue-virtual-scroller`。

## 不做

- 不实现批量导入。
- 不实现图片上传、品牌 Logo、3D 模型预览。
- 不实现调价审批流。
- 不实现 C 端材料浏览入口。
- 不实现 Quote SKU 映射 UI。

## 预计涉及文件

- `apps/admin-web/src/api/material.ts`
- `apps/admin-web/src/stores/material.ts`
- `apps/admin-web/src/router.ts`
- `apps/admin-web/src/layouts/SupplyLayout.vue`
- `apps/admin-web/src/views/material/MaterialList.vue`
- `apps/admin-web/src/views/material/MaterialDetail.vue`
- `apps/admin-web/src/views/material/CategoryTree.vue`
- `apps/admin-web/src/views/material/BrandList.vue`
- `apps/admin-web/src/views/material/ProductList.vue`
- `apps/admin-web/src/views/material/SkuList.vue`
- `apps/admin-web/src/views/material/PriceListEditor.vue`
- `apps/admin-web/src/components/material/CategoryFormDialog.vue`
- `apps/admin-web/src/components/material/BrandFormDialog.vue`
- `apps/admin-web/src/components/material/ProductFormDialog.vue`
- `apps/admin-web/src/components/material/SkuFormDialog.vue`
- `apps/admin-web/src/components/material/PriceListFormDialog.vue`
- `apps/admin-web/src/components/material/MaterialFilters.vue`
- `apps/admin-web/scripts/validate-ui-contract.mjs`

## 路由与菜单

| 路由 | 页面 | 权限 |
| --- | --- | --- |
| `/supply/materials/list` | 材料库搜索列表 | `material:read` |
| `/supply/materials/detail/:id` | SKU 详情 | `material:read` |
| `/supply/materials/categories` | 类目管理 | `material:write` |
| `/supply/materials/brands` | 品牌管理 | `material:write` |
| `/supply/materials/products` | 产品管理 | `material:write` |
| `/supply/materials/skus` | SKU 管理 | `material:write` |
| `/supply/materials/price-lists` | 价格表管理 | `material:price:write` |

Material 菜单父项在用户拥有任一 `material:*` 权限时显示；子项按各自 permission 过滤。

## 页面行为

- `MaterialList.vue`：关键词、类目、品牌、状态、价格区间筛选；分页；点击行进入详情；当前价为空时显示“暂无生效价”。
- `MaterialDetail.vue`：展示 SKU、产品、品牌、类目路径、规格、单位、状态、当前价和历史有效价；本期无图片时显示稳定占位。
- `CategoryTree.vue`：树形展示，支持新增同级/子级、编辑、软删、排序字段；删除失败显示 `MATERIAL_IN_USE` 或 `NOT_FOUND`。
- `BrandList.vue`：品牌列表、新增、编辑、软删；不展示 Logo 上传入口。
- `ProductList.vue`：产品列表、新增、编辑、上架/下架、软删；category/brand 使用下拉选择。
- `SkuList.vue`：SKU 列表、新增、编辑、下架/软删；product 使用下拉选择。
- `PriceListEditor.vue`：价格表列表、详情、创建 draft、编辑 draft items、publish、archive；非 draft 禁止编辑并展示原因。
- 所有写表单统一处理错误码：`CODE_EXISTS`、`NOT_FOUND`、`MATERIAL_IN_USE`、`INVALID_PRICE_LIST`、`PRICE_LIST_NOT_DRAFT`、`PERMISSION_DENIED`。

## 实施步骤

- [ ] 1. 确认 P1-01 API 已完成并重新生成 `packages/api-client/src/generated/schema.d.ts`。
- [ ] 2. 编写 `api/material.ts`，封装 Material 搜索、详情、类目/品牌/产品/SKU CRUD、价格表 CRUD/publish/archive。
- [ ] 3. 编写 `stores/material.ts`，包含 `categoryTree`、`brands`、`products`、`skus`、`searchResults`、`currentSku`、`priceLists`、loading/error 状态。
- [ ] 4. 扩展 `router.ts`，新增 Material 子路由与 `meta.permission`。
- [ ] 5. 扩展 `SupplyLayout.vue`，新增 Material 菜单父项与权限过滤。
- [ ] 6. 实现 `MaterialFilters.vue` 与 `MaterialList.vue`，完成 MT-01~MT-04。
- [ ] 7. 实现 `MaterialDetail.vue`，完成 MT-05；无图片时使用占位，不引入上传能力。
- [ ] 8. 实现 `CategoryTree.vue` + `CategoryFormDialog.vue`，完成 MT-06。
- [ ] 9. 实现 `BrandList.vue` + `BrandFormDialog.vue`，完成 MT-07（不含 Logo）。
- [ ] 10. 实现 `ProductList.vue` + `ProductFormDialog.vue`，完成 MT-08 与 MT-10。
- [ ] 11. 实现 `SkuList.vue` + `SkuFormDialog.vue`，完成 MT-09。
- [ ] 12. 实现 `PriceListEditor.vue` + `PriceListFormDialog.vue`，完成 MT-12。
- [ ] 13. 更新 `validate-ui-contract.mjs`，校验 Material 路由、关键按钮、空态和权限态存在。
- [ ] 14. 手工 E2E：用 tenant-admin 创建材料管理员 role，绑定测试用户，完成类目→品牌→产品→SKU→价格表→发布→搜索→详情。
- [ ] 15. 更新本 plan 状态与 checklist，提交 P1-02 完成基线。

## 验证方式

- [ ] `npm --workspace apps/admin-web run typecheck`
- [ ] `npm --workspace apps/admin-web run lint`
- [ ] `npm --workspace apps/admin-web run validate:ui`
- [ ] `npm --workspace packages/api-client run typecheck`
- [ ] 手工 E2E：材料库搜索、详情、类目 CRUD、品牌 CRUD、产品 CRUD/SKU CRUD、价格表创建/编辑/发布/归档。
- [ ] 手工权限验证：无 `material:read` 不显示 Material 菜单；只读用户看不到写按钮；无 `material:price:write` 看不到价格表写入口。
- [ ] `git diff --check`

## 退出条件

- [ ] 材料中心 UI 所有 P1 页面手工 E2E 通过。
- [ ] 算量员/管理员可在 supply-web 内搜索 SKU 并查看详情。
- [ ] tenant-admin 或材料管理员可完整创建类目树→品牌→产品→SKU→价格表→发布。
- [ ] 大列表分页稳定；500+ 行数据下交互无明显卡顿。
- [ ] 菜单与写按钮按 permission 正确过滤。
- [ ] 前端 typecheck、lint、UI contract、api-client typecheck 全部通过。
