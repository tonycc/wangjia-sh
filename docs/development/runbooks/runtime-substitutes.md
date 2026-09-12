# 外部服务替身边界

生产业务链使用真实酷家乐适配器、真实 AI 模型和 S3 兼容对象存储。运行时代码不得返回
“看起来成功”的伪造渲染结果。

## 当前允许的替身

| 模块 | 位置 | 使用范围 |
| --- | --- | --- |
| 酷家乐 Mock adapter | `apps/../development/api-integration/app/integrations/kujiale/mock.py` | 自动化测试、本地演示 |
| 酷家乐 Mock mesh | `apps/../development/api-integration/app/integrations/kujiale/mock_meshes.json` | 自动化测试、本地演示 |
| 测试 fake client / fixture | `apps/../development/api-integration/tests/` | 单元与集成测试隔离外部网络 |

业务环境通过运行时配置选择 `RealKujialeAdapter`。Mock 不得被描述为生产唯一数据源，
也不得在真实适配器配置错误时静默兜底。

## 当前运行要求

- 用户登录走 `POST /../development/api-integration/v1/auth/wechat-login`。
- 手机号绑定走 `POST /../development/api-integration/v1/users/me/phone/wechat`。
- 管理端使用统一 Identity JWT 和 refresh token。
- 渲染任务进入 Celery 队列。
- 渲染 worker 使用已配置且通过能力预检的真实 AI 模型。
- 对象存储使用 S3 兼容后端；生产架构为私有 MinIO。
- 酷家乐真实模式配置缺失或调用失败时返回明确错误，不切换 Mock。

## 已退出内容

- 微信登录替身和手动手机号绑定接口。
- 管理端固定 token 兜底。
- AI 渲染替身 adapter。
- 轻量渲染队列。
- API 本地文件存储暴露路径。
- 小程序结果页静态兜底图。

上述退出项由静态扫描和回归测试保护；需要调查历史实现时使用 Git 历史。
