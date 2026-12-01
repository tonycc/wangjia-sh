# 管理端 Web 全局设计规范

- 日期：首次制定 2026-06-28；全局升级 2026-08-10
- 适用范围：`apps/admin-web` 下所有管理端页面、布局、组件和交互（包括平台管理、供应链管理、列表页、详情页、表单页、仪表盘和权限管理页）
- 规范级别：管理端新增页面和既有页面改造的默认强制规范；业务专项设计不得无说明地覆盖本规范
- 实现基准：`apps/admin-web/src/styles.css`、`apps/admin-web/src/layouts/SupplyLayout.vue`、`apps/admin-web/src/layouts/PlatformLayout.vue`，以及 `apps/admin-web/templates/`
- 列表页基准：项目列表、算量单列表、同步记录、线索管理、品牌管理、产品管理等已落地页面
- 历史路径：文件名保留 `admin-list-page-style-spec.md`，以兼容已有引用；文档标题和适用范围已升级为全局规范

本规范统一管理端的视觉、布局和交互语言。列表页的具体规则保留在“列表页规范”章节；其他页面应先遵循全局规则，再根据页面类型使用相应模式。若业务确需例外，应在对应产品设计文档中记录原因、影响范围和回收条件。

## 1. 规范定位与优先级

1. **本规范是管理端 UI 的默认基线**：新建或改造 `apps/admin-web` 页面时，先从本规范和现有全局组件开始设计。
2. **全局规则优先于页面局部实现**：页面 scoped 样式只补充语义差异，不得复制或覆盖全局 Token、布局和组件规则。
3. **业务专项设计可以细化，不能无声冲突**：专项文档需要明确引用本规范；如果存在例外，必须写明原因和验证方式。
4. **实现与文档保持同源**：`styles.css` 是颜色、字号、间距和圆角 Token 的实现来源；布局组件和模板是结构实现来源。
5. **C 端小程序单独管理**：微信小程序高保真基准维护在独立仓库 `wangjia-sh-app` 的 `docs/design/final-ui/`，不与本管理端规范混用。

## 2. 全局设计原则

1. **清晰优先**：页面标题、当前上下文、主要操作和状态反馈必须有明确层级。
2. **一致优先**：相同语义使用相同组件、文案、颜色和交互，不为单个页面发明平行样式。
3. **信息密度可控**：列表和运营工作台优先高效浏览，表单和详情页优先分组、留白与可扫描性。
4. **状态完整**：页面必须考虑加载、空数据、错误、成功、无权限和不可用状态。
5. **可恢复**：删除、撤销、提交等有风险操作需要确认；错误信息应告诉用户下一步如何处理。
6. **权限先于操作**：无权限的写操作不渲染；敏感字段按读取权限控制，不以“渲染后禁用”代替鉴权。

## 3. 页面结构与布局

### 3.1 应用壳层

- 供应链管理页面使用 `SupplyLayout`，采用左侧导航、顶部标题栏和右侧内容区。
- 平台管理页面使用 `PlatformLayout`，采用平台导航栏和内容区；如壳层未承载页面标题，页面内可以保留一个 `.page-title`，但不得重复显示同一标题。
- 路由必须配置 `meta.title`，标题应在壳层或页面中出现一次；返回入口使用路由的 `meta.backTo` 配置，不在页面中自行复制导航逻辑。
- 页面内容优先放在 `.ops-page`、`.platform-content` 等已有语义容器中；不要使用无语义的 `.container`、`.wrapper` 作为全局布局替代品。
- 页面区块之间使用 `gap` 和全局间距 Token，禁止为每个区块手写互相冲突的 `margin-bottom`。

### 3.2 通用内容区

- 白底业务区统一使用 `.content-panel`：边框、圆角、内边距和背景来自全局 Token。
- 面板标题使用 `.panel-title` 或 `.panel-heading`；页面级标题使用 `.page-title`，二者不能重复表达同一层级。
- 页面根部的错误/成功提示只出现一处，优先放在根容器顶部；面板内部不重复嵌套全局提示。
- 新增通用结构前，先检查 `styles.css` 是否已有对应类；只有页面语义确实不同才新增局部 class。

### 3.3 页面类型选择

| 页面类型 | 推荐结构 | 适用场景 |
| --- | --- | --- |
| 列表页 | `.ops-page` → 筛选区 → `.content-panel` 内容区 → 弹窗 | 项目、用户、角色、资产、记录 |
| 详情页 | `.ops-page` → 返回/上下文 → 分组面板 → 操作区 | 单条项目、算量单、资产详情 |
| 表单页 | `.ops-page` → 表单分组 → 固定操作区 | 创建或编辑复杂业务对象 |
| 仪表盘 | `.ops-page` → 指标卡 → 趋势/分组面板 → 明细 | 运营概览、统计分析 |
| 卡片/网格 | `.ops-page` → 筛选区 → 网格/卡片 → 空态 | 产品、资产、模板 |

## 4. 视觉基础与 Design Token

- 颜色、字号、字重、间距、圆角和 Element Plus 覆盖变量统一来自 `apps/admin-web/src/styles.css` 的 `:root`。
- 页面代码不得硬编码颜色、字号、圆角或间距；确有语义例外时，应先补充 Token，再在页面使用。
- 文本层级依次使用 `--color-text-heading`、`--color-text-primary`、`--color-text-secondary`、`--color-text-muted`；不要在页面内自行定义一套灰度。
- 交互色统一使用 `--color-primary`、`--color-success`、`--color-warning`、`--color-danger` 及其浅色背景。
- 默认字体、表单控件尺寸和 Element Plus 变量以 `styles.css` 为准，页面不得重新覆盖 `:root` 的 `--el-*` 变量。
- 图标统一使用 `@element-plus/icons-vue` 或现有图标组件，不引入新的图标包。

## 5. 通用页面模式

### 5.1 详情与仪表盘

- 详情页按业务语义拆分面板，每个面板只表达一个主题；字段使用标签、值、状态和必要的辅助说明组成。
- 详情页的主要操作放在页面或面板顶部，破坏性操作靠右并使用危险色和二次确认。
- 仪表盘指标使用 `.metric-grid` 和统一指标卡；指标卡必须有名称、数值、时间范围或口径说明，不能只展示孤立数字。
- 数据图表、趋势或统计异常必须同时提供文本说明或空态，避免只依赖颜色和图形传达信息。

### 5.2 表单与弹窗

- 表单统一使用 Element Plus `<el-form label-position="top">`，字段标签、必填标记、占位文案和字段提示保持一致。
- 标准新建/编辑弹窗宽度为 `480–560px`；权限树、批量字段或多列表单等复杂场景可使用 `680–960px`，并说明宽度原因。
- 弹窗标题必须说明动作和对象，例如“新建用户”“编辑角色”；footer 统一为“取消”在左、“创建/保存”在右。
- 表单错误放在表单顶部的 `<el-alert class="form-error">`，字段级校验紧邻字段；提交中按钮显示加载状态并防止重复提交。
- 清空可选字段必须通过显式 `null` 或等价契约传递，不能依赖 `undefined` 推断用户意图。
- 删除、撤销、移除成员等不可逆或高风险操作使用 `ElMessageBox.confirm`，并在失败时保留用户输入和错误上下文。

### 5.3 反馈、加载与空态

- 页面级反馈优先使用 `el-alert`；短暂成功提示可使用 Element Plus 消息组件，但不得使用原生 `alert`。
- 请求型内容必须有加载态；列表使用 `v-loading`，表单提交使用按钮 loading，避免页面无响应。
- 表格使用 `empty-text`；卡片、详情和仪表盘空数据使用 `<el-empty>`，并给出下一步操作或原因。
- 错误文案避免只显示技术异常，应说明失败对象、原因（可用时）和可执行的下一步。

### 5.4 可访问性与响应式

- 可点击行为使用 `<button>`、`<el-button>` 或链接，不用普通 `<div>` 模拟按钮；图标按钮必须有 `aria-label` 或可见文本。
- 颜色不能作为唯一状态表达方式；状态同时使用文字、图标或标签。
- 弹窗、抽屉、下拉菜单支持键盘关闭和焦点回收；表单字段必须有可关联的 label。
- 管理端以桌面工作台为主要场景，保持现有最小可用宽度；在较窄视口下通过横向滚动、降列或堆叠保证内容不被裁切。

## 6. 列表页规范

以下章节是全局规范中针对列表、表格和卡片网格页面的具体细则。

### 6.1 设计原则

1. **统一结构骨架**：所有列表页采用「页面根容器 → 筛选区 → 内容区（表格/网格）→ 弹窗」的统一层级，不再各自发明布局。
2. **优先复用全局类**：先使用 `styles.css` 提供的工具类与组件类（`.ops-page`、`.content-panel`、`.filter-bar`、`.panel-actions`、`.panel-toolbar`、`.data-table`、`.status-tag`、`.code-text`、`.muted` 等），仅在页面特有语义处补充 scoped 样式。
3. **只用 design token**：颜色、字号、圆角、间距必须引用 CSS 变量（`--color-*`、`--font-size-*`、`--radius-*`、`--spacing-*`），禁止在列表页内硬编码色值或字号。Element Plus 变量通过 `:root` 中的 `--el-*` 覆盖，不要在页面里再覆盖。
4. **标题由布局承载**：列表页不在页面内重复渲染 H1/H2 页面标题，页面标题统一由 `SupplyLayout` 顶栏 `route.meta.title` 承载（顶栏 `.header-title` 渲染 `route.meta.title`）。**每条列表页路由必须配置 `meta.title`**，否则顶栏页面名称为空。列表页内部仅可出现面板级标题（`.panel-title`），且面板标题不得与 `meta.title` 重复。
5. **最小可用闭环**：筛选 + 加载态 + 空态 + 错误提示 + 行操作必须成套出现，不允许只画表格而遗漏空态或加载态。

### 6.2 页面骨架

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
- **内容区域最大化**：列表页根容器、筛选区、内容面板和表格默认占满应用壳层提供的可用宽度（`width: 100%`），不得为了居中而额外设置与信息量无关的窄 `max-width`，避免大屏出现大块空白。
- 表格主数据列使用 `min-width` 或弹性列占满剩余空间；状态、版本和操作列保持合理固定宽度，只有总列宽确实超过视口时才产生横向滚动。
- 筛选控件保持紧凑并靠左排列，主操作按钮靠右；筛选区和内容区之间不插入无意义的空白容器或嵌套宽度限制。
- 提示（el-alert）只放一处：根容器顶部。表格 panel 内不再嵌套 `.table-error` 之类的二级 alert。
- 历史页面已使用的 `.project-list-page`、`.brand-page` 等自定义根 class，在迭代时可向 `.ops-page` 收敛；新增列表页一律直接用 `.ops-page`。

### 6.3 筛选区

筛选区是 `.content-panel.filter-panel`，内部支持两种形态，按业务需要选择或组合：

#### 6.3.1 工具条形态（`.filter-bar` / `.panel-actions`）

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

#### 6.3.2 状态 Tab 形态（`.status-tabs` + `.filter-row`）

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

`.status-tabs` / `.status-tab` / `.tab-count` 已上提为 `apps/admin-web/src/styles.css` 中的**全局类**，列表页直接引用即可，不得在页面 scoped 中重复定义或覆盖其色值、字号、圆角与间距。全局类的取值统一引用 §4 的 Design Token：默认/悬停/选中态文本色分别使用 `--color-text-secondary`、`--color-text-primary`、`--color-text-heading`，计数徽章使用 `--color-bg-subtle`、`--font-size-badge` 和 `--radius-card`。如确需调整状态 Tab 样式，先按 §4 规则补充或修改 Token，再在 `styles.css` 中更新全局类，不允许在单个页面内派生变体。

> 上提完成后，新列表页的 scoped 块通常为空或仅含页面特有单元格样式（见 §6.9）。

#### 6.3.3 Chip 分类形态

适用于多层级分类筛选（产品管理的「工程分类 / 材料类型」）。使用 `.filter-row`（`grid-template-columns: 92px 1fr`）+ `.filter-chip` 按钮，选中态 `.active`。该形态为产品页特有，其他列表页一般不使用。

#### 6.3.4 筛选区通用约定

- 筛选触发：输入框 `@keyup.enter` 与按钮都触发 `search`；`clearable` 时 `@clear="search"`。
- 状态 tab 切换默认只做前端二次过滤，不重新请求；keyword 搜索触发请求。
- `.filter-panel` 作为顶部条出现时，可使用 `styles.css` 中 `.content-panel:has(> .filter-bar)` 的负边距规则贴边，但不要在页面里再手写负边距。

### 6.4 内容区与表格

#### 6.4.1 表格容器

- 表格必须包裹在 `.content-panel` 内。
- 表格元素统一使用 Element Plus `<el-table class="data-table">`，禁止使用原生 `<table>`。
- 必须包含加载态与空态：`v-loading="store.listLoading"`、`empty-text="暂无XXX"`。**空态统一走 `empty-text`，不再在表格 panel 内并列外置 `<el-empty>`**（外置节点会让空态出现两套渲染路径）。卡片/网格场景才使用 `<el-empty>`。
- 列表数据量较大时加 `size="small"`（与算量单列表、同步记录一致）；信息密度低时可用默认尺寸。

#### 6.4.2 列定义约定

- **编号/编码列**：使用 `.code-text`（等宽字体、12px、次级色），如 `<span class="code-text">{{ row.code }}</span>`。
- **状态列**：优先使用 `.status-tag` + 状态修饰类（`.success` / `.processing` / `.new` / `.pending` / `.failed` / `.closed`）；需要更轻量时可用 `<el-tag size="small" disable-transitions>`，但同一页面内不要两种混用。
- **空值占位**：文本字段空值统一显示 `-`（半角连字符），时间/枚举空值显示 `—`（破折号）或具体语义文案如「未推送」「未生成」，不要出现空白单元格。
- **时间列**：统一格式化为 `YYYY-MM-DD HH:mm`（去 T 去 Z，切片到分钟），提供 `formatDateTime` 工具函数。
- **多信息单元格**：需要在一个单元格内堆叠多行信息时，使用 `.stack-cell`（`display:grid; gap:4px;`）或 `.project-cell`（`display:grid; gap:3px;`），不要用 `<br>`。
- **操作列**：放在最后一列，`fixed="right"`，宽度按按钮数量给（80–280px）。行内操作使用 `<el-button link type="primary" size="small">` 或 `<el-button text size="small">`；跳转类操作文案为「详情」「查看详情」，编辑类为「编辑」，删除类为「删除」并用 `type="danger"`。
- 涉及可被 UI 契约脚本校验的操作按钮，必须保留 `data-action="xxx"` 属性（如 `data-action="versions"`、`data-action="exports"`、`data-action="view-payload"`）。

#### 6.4.3 表头样式

表头样式由 `styles.css` 的 `.data-table .el-table__header th` 全局统一：次级色、`--font-size-badge`（11px）、全大写、字重 600、浅灰背景。页面不得覆盖表头样式。

#### 6.4.4 表格尾部

如需展示总条数，使用 `.table-footer` + `.footer-total`（右对齐或两端对齐，12px、`--color-text-muted`）。无分页时该尾部可选。

### 6.5 提示与反馈

- **错误提示**：统一放页面根容器顶部 `<el-alert type="error" show-icon>`，可关闭（`@close` 清空 store.error / errorMsg）。**不再在表格 panel 内嵌套 `.table-error` 二级 alert**——错误只放一处，避免双路径。
- **成功提示**：`<el-alert type="success" show-icon>`，与错误提示同位（根容器顶部），用于保存/更新后的会话级反馈。
- **加载态**：表格用 `v-loading`；筛选条/网格可用 `<section v-loading="...">`。
- **空态**：表格走 `empty-text`；网格/卡片场景使用 `<el-empty description="..." />`。
- 禁止使用 `alert`、`console.error` 或裸红字作为用户可见反馈。

### 6.6 新建/编辑弹窗

- 统一使用 `<el-dialog>`；标准弹窗宽度 480–560px，权限选择、多列表单等复杂场景可使用 680–960px，具体以信息密度和可滚动性为依据。
- 标题随状态切换：`:title="dialogIsEdit ? '编辑XXX' : '新建XXX'"`。
- 表单使用 `<el-form label-position="top">`，必填项加 `required` 标记。
- 字段提示用 `.field-hint`（`margin-top:6px; color:var(--color-text-muted); font-size:12px;`）。
- 表单错误用 `<el-alert class="form-error" type="error" :closable="false" show-icon />`，置于表单顶部。
- 弹窗 footer：`<el-button @click="dialogVisible = false">取消</el-button>` + `<el-button type="primary" @click="submit">{{ dialogIsEdit ? '保存' : '创建' }}</el-button>`。
- 删除操作走 `ElMessageBox.confirm` 二次确认，确认后调用 store 删除并捕获错误写入 `errorMsg`。

### 6.7 权限控制

- 写操作（新建/编辑/删除按钮）显隐由 `identity.hasPermission(...)` 控制，如 `v-if="canWrite"`。
- 列表中涉及价格等敏感字段的列，按 `canReadPrices` 等 computed 控制 `v-if`。
- 权限缺失时不渲染对应按钮，不要渲染后禁用。

### 6.8 卡片/网格列表变体

当列表以卡片网格呈现（如产品管理）时：

- 根容器仍为 `.ops-page` 派生（`.product-page` 等），`display:flex; flex-direction:column; gap:14–18px`。
- 网格使用 `display:grid; grid-template-columns:repeat(auto-fill, minmax(212px, 1fr)); gap:14px;`，按容器宽度自动增减列数，图片区域 4:3 且底部以细边框与正文区隔。
- 卡片使用 `.product-card` 风格：白底、1px 边框、`--radius-card`、hover 时 `border-color:var(--color-primary)` 与柔和阴影；正文区 `flex: 1`、底栏 `margin-top: auto` 保证同排卡片底栏严格对齐。
- 卡片内名称最多 2 行截断，编号用等宽小字（`.product-code`），标签用 `.product-tag`（`--color-primary` + `--color-primary-light`），超出 2 个时以 `+N` 徽标收敛；次要属性（品牌、型号、规格等）合并为一行 `·` 分隔摘要，超长省略，不逐项竖排。有价格时使用 `--color-danger` 加粗突出，空价格以 `--color-text-muted` 常规小字弱化展示。
- 点击卡片（支持 Enter/Space 键盘操作）进入详情；有主图时在图片右下角提供「查看大图」图标按钮触发预览；编辑、删除收进卡片底部的「更多」下拉菜单（删除项用 `--color-danger`），勾选框（带浅色底托保证深浅图对比度）与角标等卡片内控件需阻止冒泡，并遵循 §6.7 按写权限显隐。

### 6.9 样式作用域与命名

- 每个列表页使用 `<style scoped>`，根 class 以页面语义命名（`.quantity-list-page`、`.brand-page`），不使用 `.container`、`.wrapper` 等无语义名。若根容器无局部扩展，直接用 `.ops-page`，不要为命名而命名。
- scoped 样式只写页面特有部分；通用样式优先用 `styles.css` 全局类。
- **收敛项**：`.status-tabs` / `.status-tab` / `.tab-count` / `.filter-row` 等多页重复定义，应上提为 `styles.css` 全局类；上提后各列表页删除对应的 scoped 副本，新页面不再复制。
- 颜色、字号、圆角、间距一律引用 CSS 变量；唯一允许出现的裸色值是 `.status-tab` 系列中的 `#6B7280` / `#374151` / `#111827` / `#F3F4F6` 等中性灰（上提全局后即消除）。
- 不引入额外 UI 库或图标包；图标使用 `@element-plus/icons-vue`。

### 6.10 UI 契约校验

- 列表页如包含可被契约脚本校验的锚点（按钮文案、`data-action`、`class` 名），必须在 `apps/admin-web/scripts/validate-ui-contract.mjs` 中补齐 `required` 校验项。
- 列表页路由的 `meta.title` 必须纳入 `validate-ui-contract.mjs` 的 `src/router.ts` 校验块（以 `title: "XXX"` 形式），确保顶栏页面名称不会因漏配而丢失。
- 列表页禁止出现原生 `<table>`（契约脚本对部分页面已设 `forbidden: ["<table"]`，新页面同样遵守）。
- 新增列表页需运行 `npm --workspace apps/admin-web run validate:ui` 与 `npm run typecheck:admin`，必要时运行 `npm run lint:admin`。

### 6.11 列表页验收清单

新增/改动列表页时，按以下清单自检：

- [ ] 根容器直接用 `.ops-page`，未叠加仅重申 gap 的冗余根 class。
- [ ] 路由已配置 `meta.title`，顶栏显示页面名称；页内无与 `meta.title` 重复的页面级 H1/H2 标题（仅允许 `.panel-title` 面板标题）。
- [ ] 筛选区包裹在 `.content-panel` 内，形态符合 §6.3 之一，水平容器用 `.filter-bar`/`.panel-actions`（未用 `.filter-row` 别名）。
- [ ] 表格为 `<el-table class="data-table">`，含 `v-loading` 与 `empty-text` 空态（未外置 `<el-empty>`）。
- [ ] 编号列用 `.code-text`，状态列用 `.status-tag` 或统一 `el-tag`，空值有占位。
- [ ] 操作列 `fixed="right"`，按钮文案与 `data-action` 符合约定。
- [ ] 错误/成功提示只在根容器顶部用 `el-alert`，表格 panel 内无嵌套 alert。
- [ ] 新建/编辑弹窗遵循 §6.6 结构与 footer 约定。
- [ ] 写操作按钮按权限显隐。
- [ ] 全程使用 design token，无硬编码色值/字号；`.status-tabs` 等通用样式用全局类而非 scoped 副本。
- [ ] `validate:ui`、`typecheck:admin` 通过。

## 7. 全局规范落地与治理

- `apps/admin-web` 内新增或改造页面必须以本规范为评审基线；页面专项设计文档、实现说明和 PR 应引用本文件。
- 列表页优先复制 `apps/admin-web/templates/ListPage.template.vue`；详情、表单、仪表盘和权限页优先复用 `styles.css`、布局组件及 Element Plus 既有模式。
- 交付前至少运行 `npm run typecheck:admin`；涉及列表、路由、交互锚点或权限显隐时，追加 `npm --workspace apps/admin-web run validate:ui`，必要时运行 `npm run lint:admin`。
- 例外必须在专项设计文档中记录：适用页面、偏离规则、用户价值、验证方式和后续收敛计划；未记录的局部样式不视为规范扩展。
- 规范变更应同步检查 `styles.css`、布局组件、模板、UI 契约脚本和现有页面，避免只改文档而造成实现漂移。
- 其他独立管理端项目不能自动继承本仓库文件；接入时应在项目入口文档中引用本规范，并通过同等 Token、组件和验收检查保持一致。若跨项目长期复用，再抽取为共享设计 Token/组件包。
