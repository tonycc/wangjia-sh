# Admin Web UI 重构设计文档

**日期**：2026-06-11
**状态**：approved
**范围**：admin-web 全局框架 + 6 个运营管理页面 + 登录页

---

## 1. 背景与目标

### 1.1 问题

当前 admin-web 存在两个核心体验问题：

1. **配色过时** — 绿灰色系（`#f4f6f1` 背景、`#17251d` 侧边栏、`#1f6f52` 强调色）视觉陈旧，不符合现代 SaaS 产品审美
2. **信息密度低** — 17 个扁平菜单项无分组、Dashboard 8 张指标卡无趋势、表格列数过多但有效信息不足

### 1.2 目标

- 建立 Light Neutral 设计语言（白底 + 灰色背景 + 蓝色主色），对标 Linear / Vercel Dashboard 风格
- 保留 Element Plus 组件库，通过 CSS 变量覆盖完成主题切换
- 提升信息密度：精简导航分组、指标卡带趋势、表格列合并

### 1.3 用户

内部运营人员，日常场景：查看渲染数据、管理线索、配置系统参数。

### 1.4 改造范围

| 模块 | 涉及文件 |
|------|----------|
| 全局样式 | `src/styles.css` |
| 布局 | `src/layouts/SupplyLayout.vue` |
| 登录 | `src/views/auth/Login.vue` |
| Dashboard | `src/views/dashboard/index.vue` |
| 渲染任务 | `src/views/render-jobs/index.vue` |
| 线索管理 | `src/views/leads/index.vue` |
| 用户管理 | `src/views/users/index.vue` |
| 风格模板 | `src/views/style-templates/index.vue` |
| 运营配置 | `src/views/config/*.vue` |

---

## 2. 设计令牌（Design Tokens）

### 2.1 色彩系统

基于 Tailwind Gray 色阶，替换原有绿灰色系。

**灰度色阶：**

| 用途 | CSS 变量 | 值 |
|------|----------|-----|
| 基底白 | `--color-bg-base` | `#FFFFFF` |
| 页面背景 | `--color-bg-page` | `#F9FAFB` |
| 微灰背景 | `--color-bg-subtle` | `#F3F4F6` |
| 边框 | `--color-border` | `#E5E7EB` |
| 强边框 | `--color-border-strong` | `#D1D5DB` |
| 弱文字 | `--color-text-muted` | `#9CA3AF` |
| 辅助文字 | `--color-text-secondary` | `#6B7280` |
| 正文 | `--color-text-primary` | `#374151` |
| 标题 | `--color-text-heading` | `#111827` |

**功能色：**

| 用途 | CSS 变量 | 值 |
|------|----------|-----|
| 主色 | `--color-primary` | `#2563EB` |
| 主色浅底 | `--color-primary-light` | `#EFF6FF` |
| 成功 | `--color-success` | `#10B981` |
| 警告 | `--color-warning` | `#F59E0B` |
| 危险 | `--color-danger` | `#EF4444` |

### 2.2 排版

| 用途 | CSS 变量 | 值 |
|------|----------|-----|
| 页面标题 | `--font-size-heading` | 20px / 700 |
| 卡片标题 | `--font-size-title` | 14px / 600 |
| 正文 | `--font-size-body` | 13px / 400 |
| 辅助文字 | `--font-size-caption` | 12px / 400 |
| 标签 | `--font-size-badge` | 11px / 500 |
| 数据数值 | `--font-size-metric` | 28px / 700 |

字体栈：`-apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', sans-serif`

数值使用 `font-variant-numeric: tabular-nums` 保持列对齐。

### 2.3 间距与圆角

| 变量 | 值 | 用途 |
|------|-----|------|
| `--spacing-page` | 24px 28px | 页面内容区 padding |
| `--spacing-card` | 16px | 卡片内 padding |
| `--spacing-section` | 20px | 区块间距 |
| `--radius-card` | 10px | 卡片、面板 |
| `--radius-button` | 8px | 按钮 |
| `--radius-tag` | 6px | 标签、徽章 |

### 2.4 Element Plus 主题覆盖

通过 `:root {}` 级 CSS 变量覆盖，无需 SCSS 编译。

| Element Plus 变量 | 原值 | 新值 | 效果 |
|-------------------|------|------|------|
| `--el-color-primary` | #409EFF | #2563EB | 主色改为沉稳蓝 |
| `--el-border-radius-base` | 4px | 8px | 更圆润 |
| `--el-border-color` | #DCDFE6 | #E5E7EB | 统一灰度 |
| `--el-fill-color-light` | #F5F7FA | #F9FAFB | 背景融入 |
| `--el-text-color-regular` | #606266 | #374151 | 正文更深 |
| `--el-text-color-secondary` | #909399 | #6B7280 | 辅助统一 |
| `--el-font-size-base` | 14px | 13px | 更紧凑 |
| `--el-component-size` | 32px | 34px | 控件略高 |

---

## 3. 全局布局

### 3.1 结构

```
┌─────────────────────────────────────────┐
│ Sidebar (240px, fixed)  │  Main Area    │
│ ┌─────────────────────┐ │ ┌───────────┐ │
│ │ Logo Area           │ │ │ Header    │ │
│ ├─────────────────────┤ │ │ (sticky)  │ │
│ │ Nav Groups          │ │ ├───────────┤ │
│ │ (collapsible)       │ │ │ Content   │ │
│ │                     │ │ │ (#F9FAFB) │ │
│ │                     │ │ │           │ │
│ ├─────────────────────┤ │ │           │ │
│ │ User Area           │ │ │           │ │
│ └─────────────────────┘ │ └───────────┘ │
└─────────────────────────────────────────┘
```

- **侧边栏**：240px 固定宽度，白色背景，右侧 1px `--color-border` 分隔
- **内容区**：弹性宽度，`--color-bg-page` 灰色背景
- **Header**：白色背景，sticky 定位，包含页面标题 + 面包屑 + 操作按钮

### 3.2 侧边栏导航分组

从 17 个扁平菜单重组为 3 个逻辑分组，每组可折叠：

**运营管理**（默认展开）
- 运营概览
- 渲染任务 — 需要 `admin:read`
- 线索管理 — 需要 `admin:leads:write`
- 用户管理 — 需要 `admin:read`

**模板 & 配置**
- 风格模板 — 需要 `admin:config:write`
- 运营配置 — 需要 `admin:config:write`

**供应链**（现有供应链菜单项保持不变）
- 材料管理、报价管理、订单管理、供应商等

### 3.3 侧边栏组件细节

- **Logo 区**：32px 黑色圆角方块 icon + "WANGJIA AI" 文字
- **分组标签**：11px 大写灰色字母，0.5px letter-spacing
- **菜单项**：13px，左侧 18px icon，6px 圆角，hover 灰底，active 蓝底（`--color-primary-light`）+ 蓝色文字
- **用户区**：底部固定，显示头像（首字圆形）+ 姓名 + 角色

### 3.4 Header

- 左侧：页面标题（20px 700）+ 描述文字（12px 灰色）
- 右侧：操作按钮组（主按钮黑底白字，次按钮白底灰边）

---

## 4. 页面设计

### 4.1 Dashboard（运营概览）

**布局结构：**
1. 核心指标区 — 4 列 grid
2. 图表区 — 2:1 grid（趋势图 + 状态分布）
3. 快览表区 — 1:1 grid（最近渲染 + 最近线索）

**核心指标卡（4 张）：**

| 指标 | 数据源 |
|------|--------|
| 今日渲染 | `dashboard.render_jobs_today` |
| 渲染成功率 | `dashboard.success_rate` |
| 新增线索 | `dashboard.leads_today` |
| 活跃用户 | `dashboard.active_users` |

每张卡片包含：标签、数值（28px 700）、环比变化（绿色↑ / 红色↓ / 灰色—）、右下角 sparkline 迷你折线图。

原版 8 张指标卡精简为 4 张。剩余指标（总渲染数、总用户、总模板、总线索）信息价值低，去掉。

**图表区：**
- **渲染趋势柱状图**（2/3 宽度）：ECharts 柱状图，蓝色=成功，黄色=失败，支持 7天/30天 Tab 切换
- **任务状态分布环形图**（1/3 宽度）：ECharts 环形图，中心显示总数

ECharts 已在 `package.json` 依赖中但未使用，新版正式启用。

**数据源说明：** 当前 `getAdminDashboardSummary()` API 只返回汇总数值，不含每日趋势。图表和 sparkline 需要后端扩展返回 `daily_trend: { date, success_count, failed_count }[]` 字段。若 API 扩展未就绪，sparkline 和柱状图先用占位空状态，环形图可用现有状态计数数据。

**快览表（2 张）：**
- **最近渲染任务**：5 行，列 = ID / 状态 / 用户 / 耗时 / 时间（相对时间），右上角"查看全部"跳转
- **最近线索**：5 行，列 = 手机 / 状态 / 风格 / 时间，右上角"查看全部"跳转

### 4.2 渲染任务列表

**筛选体系：**
1. **状态 Tab 栏**（顶部）：全部 / 排队中 / 渲染中 / 已完成 / 失败，每项带计数徽章
2. **筛选条**：搜索框（手机/ID）+ 风格下拉 + 仅失败开关

替代原版的状态下拉框 + 失败 checkbox，状态分布一目了然。

**表格列（7 列，原 11 列）：**

| 列 | 说明 |
|----|------|
| ID | `#xxxx` monospace |
| 状态 | 彩色圆点 + 文字标签 |
| 用户 | 手机号 + 用户 ID 双行展示 |
| 风格 | 风格模板名称 |
| 场景 | 场景总数 + 失败数（红色，仅失败时显示） |
| 时间 | 耗时 + 创建时间双行展示 |
| 操作 | 已完成→查看结果；失败→重试+详情 |

**精简策略：**
- 用户列：手机 + ID 合并为双行，省 1 列
- 时间列：created_at + updated_at + duration 合并为双行，省 2 列
- 失败摘要：移入详情页，省 1 列

**分页**：底部分页控件，显示"第 1-20 / 共 N 条" + 页码。

### 4.3 线索管理

**筛选体系：**
1. **状态 Tab 栏**：全部 / 新线索 / 待跟进 / 已转化 / 已关闭，带计数
2. **筛选条**：手机号搜索 + 风格下拉

**表格列（6 列，原 8 列）：**

| 列 | 说明 |
|----|------|
| 手机号 | 脱敏显示 `138****2091` |
| 状态 | 彩色标签 |
| 风格偏好 | 风格模板名称（直接展示，无需额外 API） |
| 渲染次数 | 该用户的渲染使用次数 |
| 来源 | 小程序/其他 |
| 创建时间 | 相对时间 |

**分页**：同渲染任务。

### 4.4 用户管理

**筛选**：搜索框（ID / OpenID / 手机号），无 Tab 栏。

**表格列（6 列，不变）：**

| 列 | 说明 |
|----|------|
| 用户 ID | 缩写 `usr_a8f3…d21e` monospace |
| OpenID | 缩写，hover 显示完整，点击复制 |
| 手机号 | 脱敏，未绑定显示 `—` |
| 渲染次数 | 总使用次数 |
| 最近活跃 | 相对时间（替代 updated_at 时间戳） |
| 注册时间 | 绝对日期 `YYYY-MM-DD` |

### 4.5 风格模板

**展示形式**：从表格改为 3 列卡片网格。

每张卡片：
- **缩略图区**：140px 高度，渐变色背景（后续可替换为实际预览图）
- **右上角徽章**：已启用（绿色）/ 已禁用（灰色）
- **信息区**：模板名称 + 使用次数 + 场景数
- **操作区**：编辑 / 预览（已启用）或 编辑 / 启用（已禁用）

末尾显示虚线占位卡片"+ 新建模板"。

**筛选条**：名称搜索 + 状态下拉（全部/已启用/已禁用）。

### 4.6 运营配置

**布局**：左侧子导航（200px）+ 右侧表单面板，替代原版 5 个独立页面 + 顶部导航按钮切换。

**子导航项：**
1. 用量配额
2. AI 供应商
3. 渲染参数
4. 通知设置
5. 小程序配置

**表单面板**：
- 区块标题 + 描述
- 配置行：标签 + 提示文字（左）+ 输入控件 + 单位（右）
- 底部操作栏：重置 + 保存按钮

修改前弹出确认对话框（保留原有 `ElMessageBox.confirm` 行为）。

### 4.7 登录页

结构不变，配色更新：
- 页面背景：`#f4f6f1` → `#F9FAFB`
- Logo 方块：`#17251d` → `#111827`
- 卡片边框：`#dde5d9` → `#E5E7EB`
- 标题色：`#202722` → `#111827`
- 副标题色：`#667166` → `#9CA3AF`
- 按钮：Element Plus primary（跟随 `--el-color-primary` 覆盖）

---

## 5. 通用组件规范

### 5.1 状态标签（Tag）

所有页面统一使用带圆点的彩色标签：

| 状态 | 背景 | 文字 | 圆点 |
|------|------|------|------|
| 成功/已完成/已转化 | `#DCFCE7` | `#15803D` | `#16A34A` |
| 进行中/渲染中 | `#DBEAFE` | `#1D4ED8` | `#2563EB` |
| 新线索 | `#EDE9FE` | `#6D28D9` | `#7C3AED` |
| 待跟进/排队中 | `#FEF3C7` | `#92400E` | `#F59E0B` |
| 失败 | `#FEE2E2` | `#B91C1C` | `#DC2626` |
| 已关闭/已禁用 | `#F3F4F6` | `#6B7280` | `#9CA3AF` |

### 5.2 表格

- 表头：11px 大写灰色，`#F9FAFB` 背景
- 行高：`padding: 12px 16px`
- 行 hover：`#F9FAFB`
- 行分隔：`#F3F4F6` 1px
- Monospace 字段（ID、OpenID）：`'SF Mono', 'Menlo', monospace`，12px，`#6B7280`

### 5.3 筛选条

- 白色背景卡片，`--color-border` 边框，`--radius-card` 圆角
- 内部元素水平排列，`|` 竖线分隔不同筛选组
- 搜索框 focus 时蓝色边框 + 浅蓝外发光

### 5.4 分页

- 底部白色区域，上边框分隔
- 左侧：总数文字
- 右侧：页码按钮组，当前页黑底白字

### 5.5 按钮

- 主按钮：`#111827` 背景 + 白色文字，8px 圆角
- 次按钮：白色背景 + `#D1D5DB` 边框 + `#374151` 文字
- 危险按钮：红色文字 + 红色浅边框

---

## 6. 实现策略

### 6.1 CSS 变量优先

所有颜色、字号、间距、圆角通过 CSS 变量定义在 `styles.css` 的 `:root` 中。页面组件引用变量而非硬编码值，实现主题一致性和后续可调。

### 6.2 Element Plus 覆盖方式

在 `styles.css` 中通过 `:root` 覆盖 Element Plus 的 CSS 变量（见 §2.4），无需 SCSS 编译或 unplugin-element-plus 配置变更。

### 6.3 ECharts 集成

Dashboard 页引入 ECharts 按需导入：
- 柱状图：`BarChart` + `GridComponent` + `TooltipComponent`
- 环形图：`PieChart` + `LegendComponent`

使用 `echarts/core` 按需注册，避免全量引入。

### 6.4 不涉及的变更

- 路由结构不变
- 权限模型不变
- Pinia stores 不变
- 仅涉及 template + style 层，script 逻辑变动仅限 Dashboard 新增 ECharts 初始化

### 6.5 API 扩展（可选）

Dashboard 图表需要后端在 `getAdminDashboardSummary()` 响应中新增 `daily_trend` 字段（近 N 天每日成功/失败计数）。此为后端独立工作项，不阻塞前端 UI 重构——前端先做好图表骨架，数据就绪后接入。

---

## 7. 验收标准

1. 所有页面配色从绿灰色系切换为 Light Neutral 灰白蓝色系
2. 侧边栏从 17 个扁平项重组为 3 个分组，可折叠
3. Dashboard 显示 4 张带 sparkline 的指标卡 + 渲染趋势柱状图 + 状态分布环形图
4. 渲染任务和线索管理使用状态 Tab + 筛选条组合筛选
5. 风格模板从表格改为卡片网格展示
6. 运营配置从多页面切换改为子导航 + 面板布局
7. 所有状态标签统一使用圆点 + 彩色底样式
8. Element Plus 组件跟随新主题（无视觉割裂）
