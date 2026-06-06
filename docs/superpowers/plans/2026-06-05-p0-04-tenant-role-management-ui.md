# P0-04 租户角色管理 UI 实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`(推荐)或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox(`- [ ]`)跟踪状态。

状态: 未开始

**目标:** 在 supply-web 入口内提供租户管理员可用的角色与成员授权页面,让 Phase 1 开始前可以在租户内创建材料管理员、算量员等业务角色并绑定给成员。

**架构:** UI 只面向 tenant scope subject;页面能力由 `tenant:role:manage` 与 `tenant:member:manage` 控制。前端做防提权提示,后端仍以 p0-02 API 为准执行最终校验。

**技术栈:** Vue 3、TypeScript、Vite、Pinia、Vue Router、现有 API client、vue-tsc。

**上游依据:** [主 spec §9.2 Phase 0](../specs/2026-06-05-supply-chain-extension-design.md#92-phase-0iam--租户--权限基础1-2-周)、[主 spec §10.6.2](../specs/2026-06-05-supply-chain-extension-design.md#1062-v30-简化模型对-phase-0-plan-的影响)、[L3 ref §2.14 p0-04 退出](../specs/2026-06-05-supply-chain-extension-l3-reference.md#214-phase-0-退出-checklist)。

---

## 范围

- 新增 `RoleManagement.vue`:列出、创建、编辑、删除本租户自定义 role。
- Role 表单支持 permission 多选,只显示 tenant 业务权限与允许下放的租户权限。
- 前端提示并阻止明显防提权权限点:`platform:*`、`tenant:role:manage`、`tenant:member:manage`、`tenant:invite`。
- 新增 `MemberRoles.vue`:列出本租户成员、当前 role,并整体覆盖式绑定 role。
- 支持后端错误展示:`PERMISSION_PROMOTION_DENIED`、`SYSTEM_ROLE_IMMUTABLE`、`CROSS_TENANT_ROLE`、`LAST_TENANT_ADMIN_REQUIRED`。
- 将页面接入 supply-web 菜单和路由权限。
- 手工验证零权限新成员、最后一个 tenant-admin 保护、Phase 1 业务角色创建准备。

## 不做

- 不实现后端 role/membership API;这些属于 p0-02。
- 不创建系统业务角色 seed;业务角色在 UI 内由租户管理员创建。
- 不实现邀请新成员流程;本期只管理已有 membership 的 role 绑定。
- 不实现平台级用户管理。

## 预计涉及文件

- `apps/admin-web/src/api/identity.ts`
- `apps/admin-web/src/router.ts`
- `apps/admin-web/src/layouts/SupplyLayout.vue`
- `apps/admin-web/src/views/tenant-admin/RoleManagement.vue`
- `apps/admin-web/src/views/tenant-admin/MemberRoles.vue`
- `apps/admin-web/src/components/identity/PermissionPicker.vue`
- `apps/admin-web/src/components/identity/RoleFormDialog.vue`
- 如已有 UI contract 测试:`apps/admin-web/scripts/validate-ui-contract.mjs`

## 页面行为

- `RoleManagement.vue`
  - 列表显示 role 名称、code、permission 数量、是否 system、自建/系统标识、更新时间。
  - `is_system=true` role 只读,删除/编辑入口禁用并显示原因。
  - 新建/编辑自建 role 时,code 在创建后不可改或按后端约束处理。
  - permission 多选按领域分组:material、quote、analytics、tenant 管理类。
  - 防提权权限点不可选;如后端返回拒绝,显示错误码对应中文提示。
- `MemberRoles.vue`
  - 列表显示成员、状态、当前 roles、最后活跃时间或最近登录时间。
  - 绑定 role 使用整体覆盖式提交,提交前提示会替换原有 role 集合。
  - 最后一个 tenant-admin 被移除时,展示 `LAST_TENANT_ADMIN_REQUIRED`。
- 菜单接入
  - 拥有 `tenant:role:manage` 显示角色管理。
  - 拥有 `tenant:member:manage` 显示成员授权。
  - 两者都无则不显示租户管理菜单。

## 实施步骤

- [ ] 1. 确认 p0-03 的 supply router、identity store、菜单过滤已可用,并复用其权限判断。
- [ ] 2. 扩展 `api/identity.ts`,封装 tenant roles、permissions、memberships、membership-role 覆盖式绑定接口。
- [ ] 3. 实现 permission 展示模型,明确哪些权限可下放,哪些权限属于防提权黑名单。
- [ ] 4. 实现 `RoleManagement.vue` 列表、新建、编辑、删除流程,覆盖 loading、empty、error、success 状态。
- [ ] 5. 实现 `PermissionPicker.vue` 与 `RoleFormDialog.vue`,确保长权限点名称不会撑破布局。
- [ ] 6. 实现 `MemberRoles.vue` 成员列表与 role 覆盖式绑定,覆盖最后一个 tenant-admin 错误展示。
- [ ] 7. 接入 supply-web 菜单与路由 guard,保证无权限用户无法看到或访问页面。
- [ ] 8. 手工创建 Phase 1 需要的业务角色样例:材料管理员、算量员、分析查看员,并绑定给测试成员。
- [ ] 9. 验证零权限新成员:未绑定 role 的成员登录后不显示业务菜单,被绑定 role 后 refresh/me 生效。
- [ ] 10. 补前端 typecheck、UI contract 和可用的组件/e2e 测试。

## 验证方式

- [ ] `npm --workspace apps/admin-web run typecheck`
- [ ] `npm --workspace apps/admin-web run validate:ui`
- [ ] 手工验证 role 创建/编辑/删除、permission 多选、防提权错误、成员 role 覆盖式绑定、最后 tenant-admin 保护。
- [ ] 手工验证用 UI 创建 Phase 1 业务角色并绑定成员后,该成员菜单按 permission 正确变化。

## 退出条件

- [ ] tenant-admin 可列出、创建、编辑、删除本租户自定义 role。
- [ ] permission 多选可用,并能展示防提权前端提示与后端错误。
- [ ] tenant-admin 可查看本租户成员并整体覆盖式绑定 role。
- [ ] `409 LAST_TENANT_ADMIN_REQUIRED` 在 UI 中可理解地展示。
- [ ] 零权限新成员场景通过:空菜单 + 联系本租户管理员提示。
- [ ] 前端 typecheck 通过;UI contract 检查通过。
