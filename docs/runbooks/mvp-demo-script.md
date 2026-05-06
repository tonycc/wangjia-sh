# MVP 演示脚本

本脚本用于演示模拟端到端闭环:

```text
模拟登录 -> 绑定手机号 -> 搜索户型 -> 选择风格 -> 创建渲染任务 -> 等待模拟结果 -> 提交线索 -> 管理端查看线索
```

## 1. 演示前准备

打开三个终端。

终端 A 启动 API:

```sh
cd apps/api
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

终端 B 启动管理端:

```sh
npm run dev:admin
```

终端 C 保留给本地渲染流水线命令。

用微信开发者工具打开:

```text
apps/wechat-miniapp
```

## 2. 小程序主流程

1. 进入小程序首页，点击“模拟微信登录”。
2. 在手机号绑定页使用默认手机号或输入 `13800000000`，点击完成绑定。
3. 在户型搜索页保留默认城市和小区，点击搜索户型。
4. 选择任意户型进入风格选择页。
5. 选择一个风格模板，点击开始生成。
6. 小程序进入等待页，并显示渲染任务 ID。

## 3. 触发模拟渲染结果

当前 MVP 的 worker 和渲染流水线已实现；API 本地创建任务仍保留 Noop 队列边界。如果等待页没有自动进入结果态，复制等待页 URL 中的 `jobId`，在终端 C 执行:

```sh
cd apps/api
uv run python -c "from app.core.config import get_settings; from app.core.storage import build_storage; from app.db.session import SessionLocal; from app.domains.rendering.pipeline import RenderPipeline; from app.integrations.ai_render.mock import MockAiRenderAdapter; session = SessionLocal(); RenderPipeline(db_session=session, renderer=MockAiRenderAdapter(), storage=build_storage(get_settings())).run('<替换为 jobId>'); session.close()"
```

回到小程序等待页点击立即刷新，或等待下一次轮询。任务状态应进入 `SUCCEEDED` 或 `PARTIAL_READY`，随后跳转结果页。

## 4. 提交咨询线索

1. 在结果页点击“预约装修咨询”。
2. 在咨询页填写联系人、手机号、城市和备注。
3. 点击提交咨询。
4. 页面显示线索 ID。

## 5. 管理端查看线索

打开:

```text
http://localhost:5173/
```

进入“线索管理”，点击刷新。应能看到刚提交的线索，包括:

- 线索 ID
- 用户 ID
- 脱敏手机号
- 联系人
- 城市
- 关联渲染任务
- 风格模板
- 线索状态

进入“渲染任务”后可查看任务详情、场景状态和渲染资产地址。

## 6. API 级快速演示

如不使用小程序，也可以用 API 验证核心链路。以下命令需要手动把上一步返回的 ID 填入下一步。

模拟登录:

```sh
curl -X POST http://127.0.0.1:8000/api/v1/auth/mock-wechat-login \
  -H 'content-type: application/json' \
  -d '{"openid":"mock-demo-openid-001"}'
```

绑定手机号:

```sh
curl -X POST http://127.0.0.1:8000/api/v1/users/me/phone \
  -H 'content-type: application/json' \
  -H 'X-Mock-User-Id: <替换为 user_id>' \
  -d '{"phone":"13800000000"}'
```

搜索户型:

```sh
curl 'http://127.0.0.1:8000/api/v1/floorplans/search?city=深圳&community=阳光花园'
```

创建渲染任务:

```sh
curl -X POST http://127.0.0.1:8000/api/v1/render-jobs \
  -H 'content-type: application/json' \
  -H 'X-Mock-User-Id: <替换为 user_id>' \
  -d '{"plan_id":"kjl-sz-sunshine-a2","style_template_id":"style-modern-minimal"}'
```

提交线索:

```sh
curl -X POST http://127.0.0.1:8000/api/v1/render-jobs/<替换为 job_id>/leads \
  -H 'content-type: application/json' \
  -H 'X-Mock-User-Id: <替换为 user_id>' \
  -d '{"phone":"13800000000","contact_name":"王先生","city":"深圳","note":"希望周末联系"}'
```
