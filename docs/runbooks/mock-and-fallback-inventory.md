# Mock 与 fallback 清单

本项目当前只维护 `local` 和 `production` 两类环境口径。mock 与 fallback 的总体策略是: 本地开发和验收可以保留必要的模拟能力，生产环境必须显式使用真实供应商、真实队列和真实对象存储，不能依赖本地 mock 或临时 token fallback。

## 配置边界

后端通过 `AI_INTERIOR_ENVIRONMENT` 区分环境:

- `local`: 默认值，允许 mock、inline 队列、本地对象存储和管理端 token fallback，用于本机开发、演示和人工验收。
- `production`: 生产口径，启动时拒绝本地 mock/fallback 配置；管理端配置中心也拒绝把生产环境的渲染、AI 供应商或酷家乐配置切回 mock。

生产环境必须满足:

```sh
AI_INTERIOR_ENVIRONMENT=production
AI_INTERIOR_WECHAT_MOCK_MODE=false
AI_INTERIOR_KUJIALE_MODE=real
AI_INTERIOR_AI_RENDERER_MODE=openai
AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND=celery
AI_INTERIOR_OBJECT_STORAGE_BACKEND=s3
AI_INTERIOR_ADMIN_API_TOKEN=
```

其中 `AI_INTERIOR_ADMIN_API_TOKEN` 仅作为本地临时 fallback，不允许生产启用。

## 当前清单

| 模块 | 位置 | 当前状态 | 处理策略 |
| --- | --- | --- | --- |
| 酷家乐 mock adapter | `apps/api/app/integrations/kujiale/mock.py`、`apps/api/app/integrations/kujiale/mock_meshes.json` | 本地户型确认页和渲染链路仍依赖 | 保留 local；production 禁止 `KUJIALE_MODE=mock` |
| 酷家乐 real mode | `apps/api/app/domains/floorplans/router.py` | 配置入口已预留，但真实 adapter 尚未接入完整链路 | 上线前必须补齐真实 API adapter |
| AI 渲染 mock adapter | `apps/api/app/integrations/ai_render/mock.py` | 本地渲染闭环仍依赖 | 保留 local；production 禁止 `AI_RENDERER_MODE=mock` |
| 微信 mock 登录 | `apps/api/app/domains/users/router.py`、`apps/api/app/integrations/wechat/client.py` | 本地小程序验收仍依赖 | 保留 local；production 禁止 `WECHAT_MOCK_MODE=true` |
| 渲染队列 `noop` / `inline` | `apps/api/app/domains/rendering/service.py`、`apps/api/app/workers/tasks.py` | 本地轻量模式和测试仍依赖 | 保留 local；production 只能使用 `celery` |
| 本地对象存储 | `apps/api/app/core/storage.py` | 本地预览与 mock 结果仍依赖 | 保留 local；production 只能使用 `s3` |
| 管理端 token fallback | `apps/api/app/domains/admin/auth.py`、`apps/api/app/core/security.py` | 本地调试和历史测试仍可用 | 保留 local；production 禁止配置 `ADMIN_API_TOKEN` |
| token fallback 审计占位用户 | `apps/api/app/domains/admin/audit.py` | 只服务 token fallback 的审计链路 | 随 token fallback 本地保留；production 不应触发 |
| 小程序结果页 fallback 图片 | `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts` | 防御后端返回 `mock://` 或非 http 资源 | 保留为本地/异常兜底；production 应由后端返回真实 http(s) 资源 |
| 配置中心供应商连接测试占位 | `apps/api/app/domains/admin/config_service.py` | 当前只校验密钥是否配置，不发起真实外部请求 | 保留为 MVP 占位；上线前可升级为真实探活 |

## 可删除与不可删除

当前阶段不建议删除 local 仍依赖的 mock，否则会破坏本地验收、小程序户型确认页和管理端渲染演示。可以优先删除的只有已经完全没有调用路径、也不参与本地闭环的历史样例或临时文件。

下一步生产化优先级:

1. 接入真实酷家乐 adapter，并替换渲染链路中仍直接构造 `MockKujialeAdapter` 的代码。
2. 完成生产微信登录配置和发布验证，确保小程序不使用 mock 登录。
3. 将供应商连接测试从“配置完整性检查”升级为真实探活。
4. 当真实链路稳定后，再评估是否压缩 mock 到独立测试夹具或 fixture。
