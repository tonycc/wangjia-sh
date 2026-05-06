# MVP 演示操作

操作前先按 [本地启动操作](local-development.md) 启动 API、管理端和微信小程序。

## 1. 小程序操作

1. 打开微信开发者工具中的小程序首页。
2. 点击“模拟微信登录”。
3. 在手机号绑定页输入或保留 `13800000000`，点击完成绑定。
4. 在户型搜索页保留默认城市和小区，点击搜索户型。
5. 选择任意户型。
6. 选择任意风格模板。
7. 点击开始生成。
8. 等待页出现后，记录页面里的 `jobId`。

## 2. 如果等待页没有出结果

当前本地 API 创建渲染任务时使用 Noop 队列边界。如果等待页没有自动进入结果页，用上一步记录的 `jobId` 手动触发一次模拟渲染。

另开一个终端运行:

```sh
cd apps/api
uv run python -c "from app.core.config import get_settings; from app.core.storage import build_storage; from app.db.session import SessionLocal; from app.domains.rendering.pipeline import RenderPipeline; from app.integrations.ai_render.mock import MockAiRenderAdapter; session = SessionLocal(); RenderPipeline(db_session=session, renderer=MockAiRenderAdapter(), storage=build_storage(get_settings())).run('<替换为 jobId>'); session.close()"
```

回到小程序等待页，点击刷新或等待下一次轮询。

## 3. 提交线索

1. 进入结果页后点击“预约装修咨询”。
2. 填写联系人、手机号、城市和备注。
3. 点击提交咨询。
4. 记录页面返回的线索 ID。

## 4. 管理端查看

打开:

```text
http://localhost:5173/
```

人工检查:

1. 进入“线索管理”，点击刷新。
2. 确认能看到刚提交的线索。
3. 进入“渲染任务”。
4. 打开刚才的渲染任务详情。
5. 确认能看到场景状态和渲染资产地址。

## 5. 本次演示通过标准

- 小程序可以完成登录、绑定手机号、搜索户型、选择风格、创建渲染任务。
- 小程序可以进入结果页。
- 小程序可以提交咨询线索。
- 管理端可以看到刚提交的线索。
- 管理端可以看到对应渲染任务详情。
