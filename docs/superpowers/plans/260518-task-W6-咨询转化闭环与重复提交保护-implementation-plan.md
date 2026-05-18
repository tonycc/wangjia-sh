# 任务 W6: 咨询转化闭环与重复提交保护实施计划

状态: 已完成

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 补齐咨询提交的幂等保护、绑定手机号默认填充和提交成功页，让用户重复点击或重复进入咨询页时不会产生重复线索。

**Architecture:** 后端继续以 FastAPI/Pydantic schema 作为 API 契约源，咨询提交接口在服务层按 `user_id + render_job_id` 查找已有线索，命中时返回同一条线索并标记 `duplicated: true`。小程序侧复用现有 session、任务和咨询提交服务，手机号绑定成功后将手机号写入本地 session，咨询页默认读取该手机号；提交成功后跳转独立成功页而不是在表单内展示完成态。

**Tech Stack:** FastAPI、Pydantic v2、SQLAlchemy、OpenAPI 生成 TypeScript 类型、微信原生小程序 TypeScript/WXML/WXSS、现有小程序验证脚本。

---

## 涉及文件或模块

- 修改: `apps/api/app/domains/leads/schemas.py`
- 修改: `apps/api/app/domains/leads/service.py`
- 修改: `apps/api/app/domains/leads/router.py`
- 修改: `apps/api/tests/api/test_lead_routes.py`
- 修改: `apps/api/tests/api/test_openapi_contract.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/session.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.wxss`
- 新增: `apps/wechat-miniapp/miniprogram/pages/lead-success/index.ts`
- 新增: `apps/wechat-miniapp/miniprogram/pages/lead-success/index.wxml`
- 新增: `apps/wechat-miniapp/miniprogram/pages/lead-success/index.wxss`
- 新增: `apps/wechat-miniapp/miniprogram/pages/lead-success/index.json`
- 修改: `apps/wechat-miniapp/miniprogram/app.json`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`
- 修改: `docs/project-progress.md`

## 上下游影响

- 上游依赖: W1 微信登录与手机号绑定、W2 session/路由守卫、W4 任务中心、W4.5 自定义底部导航、W5 结果页咨询入口。
- 下游影响: W7 分享与订阅消息会复用结果页和成功页入口；管理端线索列表继续读取 `ConsultLead`。
- API 契约影响: 咨询提交接口响应模型从 `ConsultLead` 调整为 `SubmitConsultLeadResponse`，新增 `duplicated: boolean`；管理端线索列表仍返回 `ConsultLead`。
- 数据库影响: 不修改数据库结构，不新增 Alembic migration；本任务先用服务层幂等查询满足 MVP 重复提交保护。
- 安全影响: 小程序成功页不展示内部线索 ID、任务 ID、用户 ID、openid、session token 或接口路径；默认手机号只来自本地已绑定 session，不使用固定测试手机号。

## 开发步骤

- [x] **步骤 1: 记录基线并确认本地敏感配置不入提交**

  运行:

  ```sh
  git status -sb
  cd apps/api
  uv run pytest tests/api/test_lead_routes.py -v
  uv run pytest tests/api/test_openapi_contract.py -v
  cd ../..
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期:

  - 当前咨询接口、小程序校验和空白检查通过。
  - `apps/wechat-miniapp/project.config.json` 仍为本地 AppID 配置改动，不纳入 W6 提交。

- [x] **步骤 2: 增加后端幂等提交红灯测试**

  修改 `apps/api/tests/api/test_lead_routes.py`:

  - 新增测试 `test_create_lead_route_is_idempotent_for_same_user_and_job()`。
  - 同一用户对同一渲染任务连续提交两次。
  - 第一次响应 `duplicated` 为 `false`。
  - 第二次响应 `duplicated` 为 `true`，且 `id` 与第一次一致。
  - 管理端线索列表中该任务只出现一条线索。

  修改 `apps/api/tests/api/test_openapi_contract.py`:

  - 咨询提交接口成功响应 schema 从 `ConsultLead` 更新为 `SubmitConsultLeadResponse`。
  - core response schema 检查增加 `SubmitConsultLeadResponse`。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_lead_routes.py::test_create_lead_route_is_idempotent_for_same_user_and_job -v
  uv run pytest tests/api/test_openapi_contract.py -v
  ```

  预期: 失败，原因是响应模型尚无 `duplicated`，重复提交仍会创建多条线索。

- [x] **步骤 3: 实现后端线索幂等提交**

  修改 `apps/api/app/domains/leads/schemas.py`:

  - 保留 `ConsultLead` 给管理端列表使用。
  - 新增 `SubmitConsultLeadResponse(ConsultLead)`，包含 `duplicated: bool = False`。

  修改 `apps/api/app/domains/leads/service.py`:

  - `create_lead()` 返回 `SubmitConsultLeadResponse`。
  - 校验任务归属后，先查询同一 `user_id + render_job_id` 是否已有线索。
  - 已存在时返回已有线索并设置 `duplicated=True`。
  - 不存在时创建新线索并设置 `duplicated=False`。

  修改 `apps/api/app/domains/leads/router.py`:

  - `POST /api/v1/render-jobs/{job_id}/leads` 的 `response_model` 改为 `SubmitConsultLeadResponse`。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_lead_routes.py -v
  uv run pytest tests/api/test_openapi_contract.py -v
  ```

  预期: 通过。

- [x] **步骤 4: 导出 OpenAPI 并生成 API client**

  运行:

  ```sh
  cd apps/api
  uv run python scripts/export_openapi.py
  cd ../../packages/api-client
  npm run generate
  npm run typecheck
  ```

  预期:

  - `packages/api-client/openapi.json` 包含 `SubmitConsultLeadResponse`。
  - `packages/api-client/src/generated/schema.d.ts` 包含 `SubmitConsultLeadResponse` 和 `duplicated` 字段。
  - 不手工修改 `packages/api-client/src/generated/*`。

- [x] **步骤 5: 更新小程序 UI 契约形成 W6 红灯**

  修改 `apps/wechat-miniapp/scripts/validate-project-config.mjs`:

  - 检查 `pages/lead-success/index` 已注册。

  修改 `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`:

  - `lead-submit` 必须包含绑定手机号提示、提交专属咨询和隐私说明。
  - `lead-submit` 不得包含固定测试手机号 `13800000000`。
  - `lead-success` 必须包含:
    - `咨询已提交`
    - `我们已收到您的咨询`
    - `预计联系时间`
    - `返回效果图`
    - `返回首页`
    - `<bottom-tab`

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  ```

  预期: 失败，原因是 `lead-success` 页面尚未创建，咨询页仍有固定测试手机号默认值。

- [x] **步骤 6: 小程序保存并读取已绑定手机号**

  修改 `apps/wechat-miniapp/miniprogram/services/session.ts`:

  - 本地存储 session 类型扩展 `phone?: string | null`。
  - 新增 `saveSessionPhone(phone: string | null): void`，在不改变登录态的前提下写入已绑定手机号。

  修改 `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.ts`:

  - `bindWechatPhone()` 和 `bindPhone()` 成功后读取响应 `phone`。
  - 调用 `saveSessionPhone(user.phone)` 后再进入首页。

  修改 `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.ts`:

  - 初始 `phone` 从固定 `13800000000` 改为空字符串。
  - `onLoad()` 从 `getSession()?.phone` 读取已绑定手机号并填入表单。
  - 如果用户修改手机号，继续执行 `^1\d{10}$` 校验。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  ```

  预期: 通过。

- [x] **步骤 7: 新增咨询提交成功页并调整提交跳转**

  新增 `apps/wechat-miniapp/miniprogram/pages/lead-success/*`:

  - `index.ts` 读取 `jobId` 和 `duplicated` 参数。
  - 提供 `handleBackToResult()`，跳转 `/pages/render-result/index?jobId=...`。
  - 提供 `handleBackHome()`，`wx.reLaunch({ url: "/pages/plan-search/index" })`。
  - 使用 `guardProtectedPage({ requirePhoneBound: true })`。

  修改 `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.ts`:

  - 提交成功后不再在当前页展示 `leadId`。
  - 跳转 `lead-success`，参数只包含 `jobId` 和 `duplicated`，不透出内部线索 ID。

  修改 `apps/wechat-miniapp/miniprogram/app.json`:

  - 注册 `pages/lead-success/index`。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  ```

  预期: 通过。

- [x] **步骤 8: 验证 W6 全链路**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_lead_routes.py -v
  uv run pytest tests/api/test_openapi_contract.py -v
  uv run ruff check app tests
  cd ../..
  npm --prefix packages/api-client run typecheck
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 全部通过。

- [x] **步骤 9: 更新计划和进度文档**

  验证通过后:

  - 将本计划状态改为 `已完成`。
  - 将 `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md` 中 W6 状态改为 `已完成`，W7 标记为 `未开始（下一项）`。
  - 在 `docs/project-progress.md` 记录 W6 完成内容和验证结果。

## 验证方式

- 后端咨询接口测试: `cd apps/api && uv run pytest tests/api/test_lead_routes.py -v`
- 后端 OpenAPI 契约测试: `cd apps/api && uv run pytest tests/api/test_openapi_contract.py -v`
- 后端 lint: `cd apps/api && uv run ruff check app tests`
- API client 类型检查: `npm --prefix packages/api-client run typecheck`
- 小程序项目配置校验: `npm --prefix apps/wechat-miniapp run validate:project`
- 小程序 UI 契约校验: `npm --prefix apps/wechat-miniapp run validate:ui`
- 小程序 TypeScript: `npm --prefix apps/wechat-miniapp run typecheck`
- 小程序 lint: `npm --prefix apps/wechat-miniapp run lint`
- 空白检查: `git diff --check`

## 风险与约束

- 本任务不新增数据库唯一约束；并发级重复保护留作后续数据库约束增强，本任务先保证同一用户重复提交的常规幂等行为。
- 不展示内部线索 ID、任务 ID、用户 ID、openid、session token 或接口路径。
- 不提交真实手机号、微信 AppID、AppSecret、订阅模板 ID 或任何密钥。
- `packages/api-client/src/generated/*` 只能由生成脚本更新，不手工修改。
- `apps/wechat-miniapp/project.config.json` 为本地微信开发者工具配置，不纳入 W6 提交。
