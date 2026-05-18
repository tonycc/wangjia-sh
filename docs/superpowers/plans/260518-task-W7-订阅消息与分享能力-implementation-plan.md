# 任务 W7: 订阅消息与分享能力实施计划

状态: 已完成

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为微信端补齐渲染完成订阅提醒和结果页分享入口，让用户离开等待页后仍可收到完成提醒，并能安全分享小程序首页入口。

**Architecture:** 后端新增微信订阅消息发送边界和配置项，worker 在渲染任务进入 `SUCCEEDED` 或 `PARTIAL_READY` 后读取任务用户 openid 并尝试发送完成提醒；微信实际授权状态由微信接口校验，后端不新增授权表。小程序在创建渲染任务成功后请求订阅消息授权，失败或拒绝不阻断主流程；结果页实现微信分享能力，分享路径只指向首页，不携带内部任务 ID、用户 ID 或接口路径。

**Tech Stack:** FastAPI/Pydantic settings、SQLAlchemy 查询、Celery worker、httpx、pytest、微信原生小程序 TypeScript/WXML/WXSS、`wx.requestSubscribeMessage`、`onShareAppMessage`。

---

## 涉及文件或模块

- 修改: `.env.example`
- 修改: `apps/api/app/core/config.py`
- 新增: `apps/api/app/integrations/wechat/subscribe_message.py`
- 修改: `apps/api/app/domains/rendering/service.py`
- 修改: `apps/api/app/workers/tasks.py`
- 新增: `apps/api/tests/integrations/test_wechat_subscribe_message.py`
- 修改: `apps/api/tests/workers/test_mock_render_pipeline.py`
- 修改: `apps/wechat-miniapp/miniprogram/config/env.ts`
- 新增: `apps/wechat-miniapp/miniprogram/services/subscribe-message.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/style-select/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxss`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`
- 修改: `docs/project-progress.md`

## 上下游影响

- 上游依赖: W1 微信登录 openid、W2 小程序环境配置、W4 任务中心、W5 结果页状态和图片预览、W6 咨询成功页。
- 下游影响: W8 发布检查会覆盖订阅模板 ID 配置、分享路径和真实微信开发者工具验收。
- API 契约影响: 无 HTTP API request/response 变更，不导出 OpenAPI，不生成 API client。
- 数据库影响: 无数据库结构变更，不新增 Alembic migration；本任务不持久化订阅授权状态。
- 安全影响: 不提交真实模板 ID；分享路径不携带 `jobId`、`user_id`、openid、session token、接口路径或供应商内部信息。

## 开发步骤

- [x] **步骤 1: 记录基线并确认本地敏感配置不入提交**

  运行:

  ```sh
  git status -sb
  cd apps/api
  uv run pytest tests/workers/test_mock_render_pipeline.py -v
  uv run ruff check app tests
  cd ../..
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期:

  - 当前 worker、小程序校验和空白检查通过。
  - `apps/wechat-miniapp/project.config.json` 仍为本地 AppID 配置改动，不纳入 W7 提交。

- [x] **步骤 2: 增加后端订阅消息红灯测试**

  新增 `apps/api/tests/integrations/test_wechat_subscribe_message.py`:

  - `test_mock_subscribe_message_client_records_render_done_message()` 验证 mock client 记录 openid、模板 ID、页面路径和任务状态。
  - `test_wechat_subscribe_message_client_requires_credentials()` 验证真实 client 缺少 AppID/AppSecret 时抛出 `WechatSubscribeMessageError`，不访问真实微信网络。

  修改 `apps/api/tests/workers/test_mock_render_pipeline.py`:

  - 新增 `test_process_render_job_sends_subscribe_message_when_job_succeeds()`。
  - monkeypatch worker 的订阅消息 client 为本地 recorder。
  - 设置 `wechat_subscribe_message_enabled=True` 和 `wechat_subscribe_template_render_done="template-render-done"`。
  - eager 模式执行 `process_render_job.delay(job_id)` 后断言仅发送一次消息，openid 来自任务用户，状态为 `SUCCEEDED`。
  - 新增 `test_process_render_job_skips_subscribe_message_when_disabled()`，禁用配置时不发送。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/integrations/test_wechat_subscribe_message.py -v
  uv run pytest tests/workers/test_mock_render_pipeline.py::test_process_render_job_sends_subscribe_message_when_job_succeeds -v
  ```

  预期: 失败，原因是订阅消息 client、配置项和 worker 通知逻辑尚不存在。

- [x] **步骤 3: 实现后端订阅消息发送边界**

  修改 `apps/api/app/core/config.py`:

  - 新增 `wechat_subscribe_template_render_done: str | None = None`。
  - 新增 `wechat_subscribe_message_enabled: bool = False`。

  修改 `.env.example`:

  - 新增 `AI_INTERIOR_WECHAT_SUBSCRIBE_MESSAGE_ENABLED=false`。
  - 新增 `AI_INTERIOR_WECHAT_SUBSCRIBE_TEMPLATE_RENDER_DONE=`。

  新增 `apps/api/app/integrations/wechat/subscribe_message.py`:

  - `RenderDoneSubscribeMessage` dataclass，字段包含 `openid`、`template_id`、`page`、`status`、`completed_scene_count`。
  - `WechatSubscribeMessageError`。
  - `WechatSubscribeMessageClient.send_render_done(message)`，使用微信 access token 和 `cgi-bin/message/subscribe/send` 发送订阅消息。
  - `MockWechatSubscribeMessageClient.send_render_done(message)`，只把消息写入 `sent_messages`，不访问网络。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/integrations/test_wechat_subscribe_message.py -v
  ```

  预期: 通过。

- [x] **步骤 4: worker 在渲染完成后发送提醒**

  修改 `apps/api/app/domains/rendering/service.py`:

  - 新增 `RenderDoneNotificationContext` dataclass。
  - 新增 `get_render_done_notification_context(db_session, job_id)`，查询任务、用户和场景，只有 `SUCCEEDED`、`PARTIAL_READY` 返回上下文。

  修改 `apps/api/app/workers/tasks.py`:

  - 新增 `build_subscribe_message_client(settings)`，配置启用且模板存在时创建真实 client，否则返回 `None`。
  - `process_render_job()` 在 `RenderPipeline.run(job_id)` 成功后读取通知上下文。
  - 如果上下文存在且 client 存在，调用 `send_render_done()`。
  - 订阅发送异常只记录日志，不把渲染任务标记为失败。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/workers/test_mock_render_pipeline.py -v
  uv run ruff check app tests
  ```

  预期: 通过。

- [x] **步骤 5: 更新小程序订阅与分享契约形成红灯**

  修改 `apps/wechat-miniapp/scripts/validate-project-config.mjs`:

  - 检查 `config/env.ts` 包含 `subscribeMessageEnabled` 和 `subscribeMessageTemplateRenderDone`。
  - 检查 `services/subscribe-message.ts` 存在。

  修改 `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`:

  - 检查 `style-select/index.ts` 包含 `requestRenderDoneSubscription` 和 `wx.requestSubscribeMessage` 的间接封装调用。
  - 检查 `render-result/index.ts` 包含 `onShareAppMessage`，且分享函数返回路径不包含 `jobId`、`user_id`、`openid`、`session_token`。
  - 检查 `render-result/index.wxml` 包含 `open-type="share"` 和 `分享效果图`。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  ```

  预期: 失败，原因是订阅 helper、环境字段和分享入口尚未实现。

- [x] **步骤 6: 小程序创建任务后请求订阅授权**

  修改 `apps/wechat-miniapp/miniprogram/config/env.ts`:

  - 新增 `subscribeMessageEnabled: false`。
  - 新增 `subscribeMessageTemplateRenderDone: ""`。

  新增 `apps/wechat-miniapp/miniprogram/services/subscribe-message.ts`:

  - 导出 `requestRenderDoneSubscription(): Promise<void>`。
  - 当配置未启用、模板 ID 为空或 `wx.requestSubscribeMessage` 不存在时直接返回。
  - 调用 `wx.requestSubscribeMessage({ tmplIds: [env.subscribeMessageTemplateRenderDone] })`。
  - 用户拒绝、接口失败或模板未配置都不抛出到业务流程。

  修改 `apps/wechat-miniapp/miniprogram/pages/style-select/index.ts`:

  - 创建渲染任务成功后调用 `await requestRenderDoneSubscription()`。
  - 不因用户拒绝授权而阻断跳转等待页。

  修改 `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`:

  - `handleRegenerate()` 创建新任务成功后同样调用 `await requestRenderDoneSubscription()`。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  ```

  预期: 通过。

- [x] **步骤 7: 结果页增加安全分享入口**

  修改 `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`:

  - 新增 `onShareAppMessage()`。
  - 返回标题 `我刚生成了家的装修效果图`。
  - 分享路径固定为 `/pages/plan-search/index`。
  - 分享图使用首张结果图，没有结果图时使用 `/assets/images/interior-modern.jpg`。

  修改 `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxml`:

  - 增加 `open-type="share"` 的 `分享效果图` 按钮。

  修改 `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxss`:

  - 如需要，增加分享按钮布局样式。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 通过。

- [x] **步骤 8: 验证 W7 全链路**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/integrations/test_wechat_subscribe_message.py -v
  uv run pytest tests/workers/test_mock_render_pipeline.py -v
  uv run ruff check app tests
  cd ../..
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
  - 将 `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md` 中 W7 状态改为 `已完成`，W8 标记为 `未开始（下一项）`。
  - 在 `docs/project-progress.md` 记录 W7 完成内容和验证结果。

## 验证方式

- 后端订阅消息集成测试: `cd apps/api && uv run pytest tests/integrations/test_wechat_subscribe_message.py -v`
- 后端 worker 流水线测试: `cd apps/api && uv run pytest tests/workers/test_mock_render_pipeline.py -v`
- 后端 lint: `cd apps/api && uv run ruff check app tests`
- 小程序项目配置校验: `npm --prefix apps/wechat-miniapp run validate:project`
- 小程序 UI 契约校验: `npm --prefix apps/wechat-miniapp run validate:ui`
- 小程序 TypeScript: `npm --prefix apps/wechat-miniapp run typecheck`
- 小程序 lint: `npm --prefix apps/wechat-miniapp run lint`
- 空白检查: `git diff --check`

## 风险与约束

- 不提交真实订阅模板 ID、AppSecret 或任何密钥。
- 本任务不持久化订阅授权状态，微信是否允许发送由微信接口根据用户授权结果判断；发送失败只记录日志，不影响渲染任务成功状态。
- 分享路径固定到首页，不携带内部任务标识，避免泄露 `jobId`、用户信息或接口路径。
- 后端订阅消息测试只使用 mock 或缺凭证校验，不访问真实微信网络。
- `apps/wechat-miniapp/project.config.json` 为本地微信开发者工具配置，不纳入 W7 提交。
