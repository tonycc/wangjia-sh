# Admin Web UI 重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

状态: 已完成

**Goal:** Complete the admin-web UI redesign by wiring up missing routes, adding dashboard sparklines, and doing visual verification.

**Architecture:** The Vue components and CSS design tokens are already implemented across 8 prior commits. The remaining work is: (1) adding 8 missing routes to router.ts so the sidebar navigation actually works, (2) adding sparkline mini-charts to dashboard metric cards, (3) committing existing fixes, and (4) visual verification in the browser.

**Tech Stack:** Vue 3, Vue Router 4, Element Plus 2.8, ECharts 5, TypeScript

---

### Current State

The following commits already implement 95% of the redesign:

| Commit | What it did |
|--------|-------------|
| `db99706` | Sidebar → 3 collapsible nav groups, white theme |
| `5b5de84` | Chevron, permissions, focus styles, a11y |
| `34e3bf6` | Login page → Light Neutral colors |
| `052ab8f` | Dashboard → ECharts charts + 4 metric cards |
| `d04f7e1` | Leads → status tab bar |
| `33f87d8` | Users → copy-to-clipboard, relative time |
| `bf575e4` | Style templates → card grid |
| `f528bde` | Config → unified subnav layout |

**Remaining gaps:**
1. **Router:** Only `admin/config` route exists. Dashboard, render-jobs, leads, users, style-templates routes are missing — sidebar links are dead.
2. **Dashboard sparklines:** Spec §4.1 calls for SVG sparklines in metric cards; not implemented.
3. **Uncommitted fixes:** `SupplyLayout.vue` has a v-for/v-if template fix; `Login.vue` has a clientId default fix. Both need committing.
4. **Route meta.title:** Layout header renders `route.meta.title` but no routes set it.

### File Map

| File | Action |
|------|--------|
| `apps/admin-web/src/router.ts` | Modify: add 8 admin child routes with meta.title |
| `apps/admin-web/src/views/dashboard/index.vue` | Modify: add sparkline SVGs to metric cards |
| `apps/admin-web/src/layouts/SupplyLayout.vue` | Already modified (uncommitted), commit as-is |
| `apps/admin-web/src/views/auth/Login.vue` | Already modified (uncommitted), commit as-is |

---

### Task 1: Commit existing uncommitted fixes

**Files:**
- Commit: `apps/admin-web/src/layouts/SupplyLayout.vue`
- Commit: `apps/admin-web/src/views/auth/Login.vue`

- [x] **Step 1: Review and commit the two pending fixes**

The SupplyLayout change fixes v-for/v-if ordering (wraps in `<template v-for>`). The Login change fixes `clientId` default to `supply-web`.

```bash
git add apps/admin-web/src/layouts/SupplyLayout.vue apps/admin-web/src/views/auth/Login.vue
git commit -m "fix: template v-for ordering and login clientId default"
```

---

### Task 2: Add missing admin routes to router.ts

**Files:**
- Modify: `apps/admin-web/src/router.ts`

- [x] **Step 1: Add all admin child routes**

Add these routes inside the `/supply` children array, before the existing `admin/config` route (before the line `path: "admin/config"`). Each route includes `meta.title` for the sticky header and `meta.permission` matching the sidebar's permission checks.

```typescript
        {
          path: "admin",
          component: () => import("./views/dashboard/index.vue"),
          meta: { title: "运营概览", permission: "admin:read" },
        },
        {
          path: "admin/render-jobs",
          component: () => import("./views/render-jobs/index.vue"),
          meta: { title: "渲染任务", permission: "admin:read" },
        },
        {
          path: "admin/render-jobs/:id",
          component: () => import("./views/render-jobs/detail.vue"),
          meta: { title: "任务详情", permission: "admin:read" },
        },
        {
          path: "admin/leads",
          component: () => import("./views/leads/index.vue"),
          meta: { title: "线索管理", permission: "admin:leads:write" },
        },
        {
          path: "admin/leads/:id",
          component: () => import("./views/leads/detail.vue"),
          meta: { title: "线索详情", permission: "admin:leads:write" },
        },
        {
          path: "admin/users",
          component: () => import("./views/users/index.vue"),
          meta: { title: "用户管理", permission: "admin:read" },
        },
        {
          path: "admin/users/:id",
          component: () => import("./views/users/detail.vue"),
          meta: { title: "用户详情", permission: "admin:read" },
        },
        {
          path: "admin/style-templates",
          component: () => import("./views/style-templates/index.vue"),
          meta: { title: "风格模板", permission: "admin:config:write" },
        },
```

Also update the existing `admin/config` route to add `meta.title` and fix its permission to `admin:config:write` per spec §3.2:

```typescript
        {
          path: "admin/config",
          component: () => import("./views/config/index.vue"),
          meta: { title: "运营配置", permission: "admin:config:write" },
        },
```

- [x] **Step 2: Run type check**

```bash
cd apps/admin-web && npx vue-tsc --noEmit 2>&1 | head -30
```

Expected: no type errors related to router changes.

- [x] **Step 3: Commit**

```bash
git add apps/admin-web/src/router.ts
git commit -m "feat: add admin page routes with meta.title for all 6 operations pages"
```

---

### Task 3: Add sparkline SVGs to dashboard metric cards

**Files:**
- Modify: `apps/admin-web/src/views/dashboard/index.vue`

- [x] **Step 1: Add buildSparkline helper function**

Add this function in the `<script setup>` section, near the other formatting helpers:

```typescript
function buildSparkline(values: number[] | undefined): string | null {
  if (!values || values.length < 2) return null;
  const max = Math.max(...values);
  const min = Math.min(...values);
  const range = max - min || 1;
  const stepX = 64 / (values.length - 1);
  return values
    .map((v, i) => `${i * stepX},${28 - ((v - min) / range) * 24 - 2}`)
    .join(" ");
}
```

- [x] **Step 2: Update metrics computed to include sparkline data**

Replace the `metrics` computed with:

```typescript
const metrics = computed(() => {
  const s = summary.value;
  const trend = (s as any)?.daily_trend as { date: string; success_count: number; failed_count: number }[] | undefined;
  return [
    {
      label: "今日渲染",
      value: s?.task_counts ? Object.values(s.task_counts).reduce((a: number, b: number) => a + b, 0) : 0,
      change: "较昨日", trend: "up",
      sparkline: buildSparkline(trend?.map((d) => d.success_count + d.failed_count)),
      sparkColor: "#2563EB",
    },
    {
      label: "渲染成功率",
      value: formatPercent(s),
      change: "近7日", trend: "up",
      sparkline: buildSparkline(trend?.map((d) => {
        const total = d.success_count + d.failed_count;
        return total > 0 ? d.success_count / total : 0;
      })),
      sparkColor: "#10B981",
    },
    {
      label: "新增线索",
      value: s?.lead_counts?.total ?? 0,
      change: "今日", trend: "up",
      sparkline: null,
      sparkColor: "#2563EB",
    },
    {
      label: "活跃用户",
      value: summary.value ? 1 : 0,
      change: "今日", trend: "—",
      sparkline: null,
      sparkColor: "#9CA3AF",
    },
  ];
});
```

- [x] **Step 3: Update metric card template with sparkline and footer**

Replace the metric-grid template block with:

```html
    <div class="metric-grid">
      <div v-for="metric in metrics" :key="metric.label" class="metric-card">
        <div class="metric-label">{{ metric.label }}</div>
        <div class="metric-value">{{ metric.value }}</div>
        <div class="metric-footer">
          <span class="metric-delta" :class="metric.trend">
            <span v-if="metric.trend === 'up'">&#8593;</span>
            <span v-else-if="metric.trend === 'down'">&#8595;</span>
            <span v-else>&#8212;</span>
            {{ metric.change }}
          </span>
        </div>
        <svg v-if="metric.sparkline" class="metric-spark" viewBox="0 0 64 28">
          <polyline
            :points="metric.sparkline"
            fill="none"
            :stroke="metric.sparkColor"
            stroke-width="1.5"
            stroke-linecap="round"
          />
        </svg>
      </div>
    </div>
```

- [x] **Step 4: Update scoped CSS for sparklines**

Replace the `.metric-change` CSS block with:

```css
.metric-card { position: relative; }

.metric-footer {
  margin-top: 8px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.metric-delta {
  font-size: 12px;
  color: #9CA3AF;
}
.metric-delta.up { color: #10B981; }
.metric-delta.down { color: #EF4444; }

.metric-spark {
  position: absolute;
  right: 16px;
  bottom: 16px;
  width: 64px;
  height: 28px;
}
```

- [x] **Step 5: Commit**

```bash
git add apps/admin-web/src/views/dashboard/index.vue
git commit -m "feat: add sparkline mini-charts to dashboard metric cards"
```

---

### Task 4: Visual verification

- [x] **Step 1: Start dev server**

```bash
cd apps/admin-web && npm run dev
```

- [x] **Step 2: Verify all pages load**

Open browser and check each route:
- `/login` — Light Neutral colors, #F9FAFB background, #111827 logo
- `/supply/admin` — Dashboard with 4 metric cards (sparklines appear when trend data exists), 2:1 chart grid, 2 quick-view tables
- `/supply/admin/render-jobs` — Status tabs with counts, filter bar, 7-column table
- `/supply/admin/leads` — Status tabs, filter bar, 6-column table
- `/supply/admin/users` — Search bar, OpenID click-to-copy, relative time
- `/supply/admin/style-templates` — 3-column card grid with thumbnails, enable/disable badges
- `/supply/admin/config` — Left subnav (5 items) + right panel form layout

- [x] **Step 3: Verify sidebar navigation**

Click each item in the sidebar and confirm:
- Active item highlights with blue background (`#EFF6FF`)
- Header title updates via `meta.title`
- Permission-gated items are hidden for non-admin users
- Group collapse/expand with chevron animation works

- [x] **Step 4: Verify Element Plus theme consistency**

Confirm Element Plus components follow the new theme:
- Buttons use `#2563EB` primary color
- Inputs have `8px` border-radius
- Text uses `13px` base font size
- Borders are `#E5E7EB`
