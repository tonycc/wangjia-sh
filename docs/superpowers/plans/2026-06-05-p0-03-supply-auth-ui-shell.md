# P0-03 供应链认证 UI 外壳实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`(推荐)或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox(`- [ ]`)跟踪状态。

状态: 已完成

**目标:** 在 `apps/admin-web` 工程内建立 supply-web 入口的认证外壳:登录、租户选择、入口选择、token refresh、当前身份 store、我的会话页、基于 permission 的菜单过滤和零权限提示。

**架构:** 同一 SPA 工程可承载 platform-admin-web 与 supply-web 两类入口,但 supply 业务用户的认证语义固定使用 `client_id='supply-web'`、tenant scope token 与 `meta.permission` 菜单过滤。平台入口继续使用 platform scope。

**技术栈:** Vue 3、TypeScript、Vite、Pinia、Vue Router、现有 API client、vue-tsc。

**上游依据:** [主 spec §6](../specs/2026-06-05-supply-chain-extension-design.md)、[主 spec §9.2 Phase 0](../specs/2026-06-05-supply-chain-extension-design.md#92-phase-0iam--租户--权限基础1-2-周)、[L3 ref §2.14](../specs/2026-06-05-supply-chain-extension-l3-reference.md#214-phase-0-退出-checklist)。

---

## 范围

- 新增 supply-web 登录页:`Login.vue`、`TenantSelect.vue`、`EntrySelect.vue`。
- 新增/扩展 `stores/auth.ts`:access token、refresh token、401 自动 refresh、失败回登录页、logout。
- 新增 `stores/identity.ts`:subject、tenant、membership、roles、permissions、module access、当前 entry。
- 新增 `api/identity.ts` 与 auth API 调用封装。
- 新增 `MySessions.vue`:查看和吊销自己的 session。
- 新增 supply 路由壳与菜单过滤:根据 `route.meta.permission` 与 `identity.permissions` 决定可见菜单和访问。
- 实现零权限新成员体验:空业务菜单 + "请联系本租户管理员授予权限"提示。
- 补齐 SU 插件鉴权 smoke 的前端可验证入口或说明,确保 supply-web 与 SU plugin client 语义不混淆。

## 不做

- 不实现后端 auth/identity API;这些属于 p0-02。
- 不实现租户 role/member 管理页面;这些属于 p0-04。
- 不实现材料、报价、分析业务页面。
- 不把 supply 业务用户伪装成 platform-admin-web client。

## 预计涉及文件

- `apps/admin-web/src/api/auth.ts`
- `apps/admin-web/src/api/identity.ts`
- `apps/admin-web/src/stores/auth.ts`
- `apps/admin-web/src/stores/identity.ts`
- `apps/admin-web/src/router.ts`
- `apps/admin-web/src/layouts/SupplyLayout.vue`
- `apps/admin-web/src/views/auth/Login.vue`
- `apps/admin-web/src/views/auth/TenantSelect.vue`
- `apps/admin-web/src/views/auth/EntrySelect.vue`
- `apps/admin-web/src/views/identity/MySessions.vue`
- `apps/admin-web/src/views/supply/SupplyHome.vue`
- 如已有 UI contract 测试:`apps/admin-web/scripts/validate-ui-contract.mjs`

## 路由与入口约定

- `/login`:统一登录页,提交时携带目标入口;供应链入口使用 `client_id='supply-web'`。
- `/select-tenant`:多 membership 用户选择租户后调用 `/auth/select-tenant`。
- `/select-entry`:同时具备 platform 与 tenant 身份时选择 platform/supply 入口。
- `/supply`:供应链业务入口壳,只接受 tenant scope token。
- `/supply/sessions`:我的会话页。
- `/platform`:平台管理入口,只接受 platform scope token。

## 实施步骤

- [x] 1. 阅读现有 `apps/admin-web` router、API client、Pinia store、登录/权限实现,确认当前平台入口不被破坏。
- [x] 2. 新增 auth/identity API 封装,覆盖 p0-02 定义的 login、refresh、select-tenant、logout、switch-entry、me、my sessions。
- [x] 3. 实现 `stores/auth.ts`:token 持久化、refresh 队列、401 拦截、logout 清理、refresh 失败回登录页。
- [x] 4. 实现 `stores/identity.ts`:加载 `/identity/me`,标准化 subject、tenant、membership、roles、permissions、entry。
- [x] 5. 实现 Login/TenantSelect/EntrySelect 三个页面,覆盖单 membership、多 membership、无 membership、模块禁用、入口切换失败提示。
- [x] 6. 实现 `SupplyLayout.vue` 与 supply 路由壳,并在路由 guard 中校验 tenant scope 与 `client_id='supply-web'`。
- [x] 7. 实现菜单过滤:只显示当前用户拥有 `route.meta.permission` 的业务菜单;没有权限时显示零权限提示。
- [x] 8. 实现 `MySessions.vue`:列出当前用户 session,支持吊销非当前 session;吊销当前 session 后触发 logout。
- [x] 9. 补充前端类型检查与 UI contract 检查;若已有 e2e 框架,补登录/租户选择/零权限场景。
- [x] 10. 与 p0-02 后端联调,确认 401 refresh、403 错误码、模块禁用、入口切换体验均符合 spec。

## 验证方式

- [x] `npm --workspace apps/admin-web run typecheck`
- [x] `npm --workspace apps/admin-web run validate:ui`
- [x] 如后端可用,手工验证 supply-web 登录、租户选择、入口选择、我的会话、自吊销、零权限提示。
- [x] 如已有 e2e 工具,补跑登录和路由权限相关 e2e。

## 退出条件

- [x] `Login.vue` / `TenantSelect.vue` / `EntrySelect.vue` 可完成 supply-web 登录闭环。
- [x] 401 自动 refresh 成功;refresh 失败时清理状态并回登录页。
- [x] `stores/identity.ts` 持有 subject、tenant、membership、roles、permissions。
- [x] `MySessions.vue` 可查看和吊销自己的 session;自吊销当前 session 触发登出。
- [x] 菜单按 `meta.permission` 过滤。
- [x] 零权限新成员只看到空菜单与联系租户管理员提示。
- [x] 前端 typecheck 通过;UI contract 检查通过。
