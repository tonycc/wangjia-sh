# 管理端列表页样式规范

- 日期：2026-06-28
- 适用范围：`apps/admin-web` 下所有以「列表」为主要呈现形态的页面（项目列表、算量单列表、同步记录、线索管理、品牌管理、产品管理等）
- 基准来源：`apps/admin-web/src/styles.css`、`apps/admin-web/src/layouts/SupplyLayout.vue` 以及 `src/views/projects/ProjectList.vue`、`src/views/quantity/QuantityList.vue`、`src/views/quantity/QuantitySyncRecords.vue`、`src/views/leads/index.vue`、`src/views/material/BrandList.vue`、`src/views/material/ProductList.vue`

本规范以「项目列表页」等已落地页面为基准，提炼列表页统一结构与样式约定。新增列表页必须遵循本规范；既有列表页在迭代时也应向本规范对齐。

## 1. 设计原则

1. **统一结构骨架**：所有列表页采用「页面根容器 → 筛选区 → 内容区（表格/网格）→ 弹窗」的统一层级，不再各自发明布局。
2. **优先复用全局类**：先使用 `styles.css` 提供的工具类与组件类（`.ops-page`、`.content-panel`、`.filter-bar`、`.panel-actions`、`.panel-toolbar`、`.data-table`、`.status-tag`、`.code-text`、`.muted` 等），仅在页面特有语义处补充 scoped 样式。
3. **只用 design token**：颜色、字号、圆角、间距必须引用 CSS 变量（`--color-*`、`--font-size-*`、`--radius-*`、`--spacing-*`），禁止在列表页内硬编码色值或字号。Element Plus 变量通过 `:root` 中的 `--el-*` 覆盖，不要在页面里再覆盖。
4. **标题由布局承载**：列表页不在页面内重复渲染 H1/H2 页面标题，页面标题统一由 `SupplyLayout` 顶栏 `route.meta.title` 承载（顶栏 `.header-title` 渲染 `route.meta.title`）。**每条列表页路由必须配置 `meta.title`**，否则顶栏页面名称为空。列表页内部仅可出现面板级标题（`.panel-title`），且面板标题不得与 `meta.title` 重复。
5. **最小可用闭环**：筛选 + 加载态 + 空态 + 错误提示 + 行操作必须成套出现，不允许只画表格而遗漏空态或加载态。

## 2. 页面骨架

列表页根容器统一使用 `.ops-page`（已在 `styles.css` 定义：`display:flex; flex-direction:column; gap:var(--spacing-section)`）。**不再叠加仅用于重申 gap 的页面专属根 class**（如 `.quantity-list-page { gap: var(--spacing-section) }` 属冗余）。仅当页面确有局部样式扩展时，才附加一个语义 class，且不得重新定义布局或间距。

```vue
<template>
  <div class="ops-page">
    <!-- 1. 顶部提示（错误/成功），按需出现，统一放根容器顶部 -->
    <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />

    <!-- 2. 筛选区：包在 .content-panel 内 -->
    <section class="content-panel filter-panel">
      <!-- .status-tabs（全局类）和/或 .filter-bar -->
    </section>

    <!-- 3. 内容区：包在 .content-panel 内 -->
    <section class="content-panel">
      <el-table class="data-table" v-loading="loading" empty-text="暂无XXX" />
    </section>

    <!-- 4. 新建/编辑弹窗，按需出现 -->
    <el-dialog ... />
  </div>
</template>
```

约定：

- 根容器与内部 `.content-panel` 之间依靠 `.ops-page` 的 `gap` 形成节奏，不要再为每个 panel 手写 `margin-bottom`。
- 所有主要区块都包裹在 `.content-panel` 内（白底、1px 边框、`--radius-card` 圆角、`--spacing-card` 内边距），不要让裸表格或裸筛选条直接落在页面背景上。
- 提示（el-alert）只放一处：根容器顶部。表格 panel 内不再嵌套 `.table-error` 之类的二级 alert。
- 历史页面已使用的 `.project-list-page`、`.brand-page` 等自定义根 class，在迭代时可向 `.ops-page` 收敛；新增列表页一律直接用 `.ops-page`。

## 3. 筛选区

筛选区是 `.content-panel.filter-panel`，内部支持两种形态，按业务需要选择或组合：

### 3.1 工具条形态（`.filter-bar` / `.panel-actions`）

适用于以「关键词搜索 + 主操作按钮」为主的列表（项目列表、品牌管理）。水平容器只保留两个语义：

- `.filter-bar`：带筛选控件的横向容器，`display:flex; align-items:center; gap:10px`。
- `.panel-actions`：纯操作按钮、右对齐（`justify-content:flex-end`）的横向容器。
- **不再使用 `.filter-row` 作为水平容器别名**；既有的 `.filter-row` 在迭代时向 `.filter-bar` 收敛（状态 tab 下方的搜索条也用 `.filter-bar`）。

控件约定：

- 搜索输入：`<el-input clearable style="width: 220–300px" @keyup.enter="search" @clear="search" />`，宽度固定区间，不要撑满。
- 搜索/查询按钮：`<el-button type="primary">搜索</el-button>`（或「查询」）。
- 重置按钮：`<el-button @click="resetSearch">重置</el-button>`（可选）。
- 新建按钮：`<el-button type="primary" class="create-button" @click="openCreate">新建XXX</el-button>`，靠右（`margin-left:auto`）。
- 当筛选区只有主操作按钮、没有搜索框时，使用 `.panel-actions`。

### 3.2 状态 Tab 形态（`.status-tabs` + `.filter-row`）

适用于存在枚举状态维度的列表（算量单列表、同步记录、线索管理）。

```vue
<section class="content-panel filter-panel">
  <div class="status-tabs">
    <button
      v-for="tab in statusTabs"
      :key="tab.key"
      class="status-tab"
      :class="{ active: statusFilter === tab.key }"
      @click="statusFilter = tab.key"
    >
      {{ tab.label }}
      <span class="tab-count">{{ statusCount(tab.key) }}</span>
    </button>
  </div>
  <div class="filter-row">
    <el-input v-model="keyword" clearable placeholder="搜索……" style="width: 240px"
      @keyup.enter="search" @clear="search" />
    <el-button type="primary" @click="search">查询</el-button>
  </div>
</section>
```

`.status-tabs` / `.status-tab` / `.tab-count` 当前在多个页面以 scoped 方式重复定义，本规范将其收口为**全局类**（应上提到 `styles.css`，见 §9）。在完成上提前，新增页面复制下列统一写法，不要改色值或尺寸：

- `.status-tabs`：`display:flex; gap:0; border-bottom:1px solid var(--color-border);`
- `.status-tab`：`padding:8px 16px; border:none; background:none; font-size:13px; color:#6B7280; cursor:pointer; border-bottom:2px solid transparent; display:flex; align-items:center; gap:6px; transition:color .15s, border-color .15s;`
- `.status-tab:hover`：`color:#374151;`
- `.status-tab.active`：`color:#111827; border-bottom-color:#111827;`
- `.tab-count`：`font-size:11px; background:#F3F4F6; padding:1px 6px; border-radius:10px; color:#6B7280;`
- `.status-tab.active .tab-count`：`background:#111827; color:#fff;`

> 后续应将上述样式上提到 `styles.css` 作为全局类，消除每个列表页的重复 scoped 定义（见 §9）。上提完成后，新列表页的 scoped 块通常为空或仅含页面特有单元格样式。

### 3.3 Chip 分类形态

适用于多层级分类筛选（产品管理的「工程分类 / 材料类型」）。使用 `.filter-row`（`grid-template-columns: 92px 1fr`）+ `.filter-chip` 按钮，选中态 `.active`。该形态为产品页特有，其他列表页一般不使用。

### 3.4 筛选区通用约定

- 筛选触发：输入框 `@keyup.enter` 与按钮都触发 `search`；`clearable` 时 `@clear="search"`。
- 状态 tab 切换默认只做前端二次过滤，不重新请求；keyword 搜索触发请求。
- `.filter-panel` 作为顶部条出现时，可使用 `styles.css` 中 `.content-panel:has(> .filter-bar)` 的负边距规则贴边，但不要在页面里再手写负边距。

## 4. 内容区与表格

### 4.1 表格容器

- 表格必须包裹在 `.content-panel` 内。
- 表格元素统一使用 Element Plus `<el-table class="data-table">`，禁止使用原生 `<table>`。
- 必须包含加载态与空态：`v-loading="store.listLoading"`、`empty-text="暂无XXX"`。**空态统一走 `empty-text`，不再在表格 panel 内并列外置 `<el-empty>`**（外置节点会让空态出现两套渲染路径）。卡片/网格场景才使用 `<el-empty>`。
- 列表数据量较大时加 `size="small"`（与算量单列表、同步记录一致）；信息密度低时可用默认尺寸。

### 4.2 列定义约定

- **编号/编码列**：使用 `.code-text`（等宽字体、12px、次级色），如 `<span class="code-text">{{ row.code }}</span>`。
- **状态列**：优先使用 `.status-tag` + 状态修饰类（`.success` / `.processing` / `.new` / `.pending` / `.failed` / `.closed`）；需要更轻量时可用 `<el-tag size="small" disable-transitions>`，但同一页面内不要两种混用。
- **空值占位**：文本字段空值统一显示 `-`（半角连字符），时间/枚举空值显示 `—`（破折号）或具体语义文案如「未推送」「未生成」，不要出现空白单元格。
- **时间列**：统一格式化为 `YYYY-MM-DD HH:mm`（去 T 去 Z，切片到分钟），提供 `formatDateTime` 工具函数。
- **多信息单元格**：需要在一个单元格内堆叠多行信息时，使用 `.stack-cell`（`display:grid; gap:4px;`）或 `.project-cell`（`display:grid; gap:3px;`），不要用 `<br>`。
- **操作列**：放在最后一列，`fixed="right"`，宽度按按钮数量给（80–280px）。行内操作使用 `<el-button link type="primary" size="small">` 或 `<el-button text size="small">`；跳转类操作文案为「详情」「查看详情」，编辑类为「编辑」，删除类为「删除」并用 `type="danger"`。
- 涉及可被 UI 契约脚本校验的操作按钮，必须保留 `data-action="xxx"` 属性（如 `data-action="versions"`、`data-action="exports"`、`data-action="view-payload"`）。

### 4.3 表头样式

表头样式由 `styles.css` 的 `.data-table .el-table__header th` 全局统一：次级色、`--font-size-badge`（11px）、全大写、字重 600、浅灰背景。页面不得覆盖表头样式。

### 4.4 表格尾部

如需展示总条数，使用 `.table-footer` + `.footer-total`（右对齐或两端对齐，12px、`--color-text-muted`）。无分页时该尾部可选。

## 5. 提示与反馈

- **错误提示**：统一放页面根容器顶部 `<el-alert type="error" show-icon>`，可关闭（`@close` 清空 store.error / errorMsg）。**不再在表格 panel 内嵌套 `.table-error` 二级 alert**——错误只放一处，避免双路径。
- **成功提示**：`<el-alert type="success" show-icon>`，与错误提示同位（根容器顶部），用于保存/更新后的会话级反馈。
- **加载态**：表格用 `v-loading`；筛选条/网格可用 `<section v-loading="...">`。
- **空态**：表格走 `empty-text`；网格/卡片场景使用 `<el-empty description="..." />`。
- 禁止使用 `alert`、`console.error` 或裸红字作为用户可见反馈。

## 6. 新建/编辑弹窗

- 统一使用 `<el-dialog>`，宽度 480–560px。
- 标题随状态切换：`:title="dialogIsEdit ? '编辑XXX' : '新建XXX'"`。
- 表单使用 `<el-form label-position="top">`，必填项加 `required` 标记。
- 字段提示用 `.field-hint`（`margin-top:6px; color:var(--color-text-muted); font-size:12px;`）。
- 表单错误用 `<el-alert class="form-error" type="error" :closable="false" show-icon />`，置于表单顶部。
- 弹窗 footer：`<el-button @click="dialogVisible = false">取消</el-button>` + `<el-button type="primary" @click="submit">{{ dialogIsEdit ? '保存' : '创建' }}</el-button>`。
- 删除操作走 `ElMessageBox.confirm` 二次确认，确认后调用 store 删除并捕获错误写入 `errorMsg`。

## 7. 权限控制

- 写操作（新建/编辑/删除按钮）显隐由 `identity.hasPermission(...)` 控制，如 `v-if="canWrite"`。
- 列表中涉及价格等敏感字段的列，按 `canReadPrices` 等 computed 控制 `v-if`。
- 权限缺失时不渲染对应按钮，不要渲染后禁用。

## 8. 卡片/网格列表变体

当列表以卡片网格呈现（如产品管理）时：

- 根容器仍为 `.ops-page` 派生（`.product-page` 等），`display:flex; flex-direction:column; gap:14–18px`。
- 网格使用 `display:grid; grid-template-columns:repeat(4, minmax(220px, 1fr)); gap:18px;`，并在 `@media (max-width:1280px)` 降为 3 列。
- 卡片使用 `.product-card` 风格：白底、1px 边框、`--radius-card`、hover 时 `border-color:var(--color-primary)` 与柔和阴影。
- 卡片内编号用等宽小字（`.product-code`），标签用 `.product-tag`（`--color-primary` + `--color-primary-light`）。
- 卡片操作区放在底部，与网格列表的操作列保持一致的文案与颜色语义。

## 9. 样式作用域与命名

- 每个列表页使用 `<style scoped>`，根 class 以页面语义命名（`.quantity-list-page`、`.brand-page`），不使用 `.container`、`.wrapper` 等无语义名。若根容器无局部扩展，直接用 `.ops-page`，不要为命名而命名。
- scoped 样式只写页面特有部分；通用样式优先用 `styles.css` 全局类。
- **收敛项**：`.status-tabs` / `.status-tab` / `.tab-count` / `.filter-row` 等多页重复定义，应上提为 `styles.css` 全局类；上提后各列表页删除对应的 scoped 副本，新页面不再复制。
- 颜色、字号、圆角、间距一律引用 CSS 变量；唯一允许出现的裸色值是 `.status-tab` 系列中的 `#6B7280` / `#374151` / `#111827` / `#F3F4F6` 等中性灰（上提全局后即消除）。
- 不引入额外 UI 库或图标包；图标使用 `@element-plus/icons-vue`。

## 10. UI 契约校验

- 列表页如包含可被契约脚本校验的锚点（按钮文案、`data-action`、`class` 名），必须在 `apps/admin-web/scripts/validate-ui-contract.mjs` 中补齐 `required` 校验项。
- 列表页路由的 `meta.title` 必须纳入 `validate-ui-contract.mjs` 的 `src/router.ts` 校验块（以 `title: "XXX"` 形式），确保顶栏页面名称不会因漏配而丢失。
- 列表页禁止出现原生 `<table>`（契约脚本对部分页面已设 `forbidden: ["<table"]`，新页面同样遵守）。
- 新增列表页需运行 `npm --workspace apps/admin-web run validate:ui` 与 `npm run typecheck:admin`，必要时运行 `npm run lint:admin`。

## 11. 验收清单

新增/改动列表页时，按以下清单自检：

- [ ] 根容器直接用 `.ops-page`，未叠加仅重申 gap 的冗余根 class。
- [ ] 路由已配置 `meta.title`，顶栏显示页面名称；页内无与 `meta.title` 重复的页面级 H1/H2 标题（仅允许 `.panel-title` 面板标题）。
- [ ] 筛选区包裹在 `.content-panel` 内，形态符合 §3 之一，水平容器用 `.filter-bar`/`.panel-actions`（未用 `.filter-row` 别名）。
- [ ] 表格为 `<el-table class="data-table">`，含 `v-loading` 与 `empty-text` 空态（未外置 `<el-empty>`）。
- [ ] 编号列用 `.code-text`，状态列用 `.status-tag` 或统一 `el-tag`，空值有占位。
- [ ] 操作列 `fixed="right"`，按钮文案与 `data-action` 符合约定。
- [ ] 错误/成功提示只在根容器顶部用 `el-alert`，表格 panel 内无嵌套 alert。
- [ ] 新建/编辑弹窗遵循 §6 结构与 footer 约定。
- [ ] 写操作按钮按权限显隐。
- [ ] 全程使用 design token，无硬编码色值/字号；`.status-tabs` 等通用样式用全局类而非 scoped 副本。
- [ ] `validate:ui`、`typecheck:admin` 通过。
