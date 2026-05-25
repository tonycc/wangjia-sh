# Mock 与 fallback 清单

当前运行时只保留酷家乐 mock。原因是酷家乐真实 API 尚未正式对接，小程序确认户型和渲染链路仍需要 `MockKujialeAdapter` 提供户型与 mesh 数据。

## 保留项

| 模块 | 位置 | 状态 |
| --- | --- | --- |
| 酷家乐 mock adapter | `apps/api/app/integrations/kujiale/mock.py` | 保留，直到真实酷家乐 adapter 完成 |
| 酷家乐 mock mesh 数据 | `apps/api/app/integrations/kujiale/mock_meshes.json` | 保留，作为当前户型结构数据源 |

## 已移除项

- 微信 mock 登录和手动手机号绑定接口。
- 管理端固定 token fallback。
- AI 渲染 mock adapter。
- `noop` / `inline` 渲染队列。
- API 本地文件存储和 `/local-storage` 暴露路径。
- 小程序结果页的静态 fallback 图片。

## 当前运行要求

- 用户登录必须走 `POST /api/v1/auth/wechat-login`。
- 手机号绑定必须走 `POST /api/v1/users/me/phone/wechat`。
- 管理端必须使用账号密码登录并换取 admin session。
- 渲染任务必须进入 Celery 队列。
- 渲染 worker 必须配置 OpenAI 兼容供应商密钥。
- 对象存储必须使用 S3 兼容后端。

测试代码中允许使用 fake client 或 fixture 隔离外部网络，但应用运行时代码不再返回“看起来成功”的非酷家乐 mock 结果。

## 后续删除条件

当真实酷家乐 adapter 接入并通过小程序户型确认、3D 结构展示、渲染任务创建和管理端任务详情验收后，再删除 `apps/api/app/integrations/kujiale/mock.py` 与 `mock_meshes.json`。
