# 项目进度

## 当前口径

本项目当前 MVP 已形成微信小程序、FastAPI API、Celery worker、对象存储和 Vue 管理端的本地验收闭环。运行时只保留酷家乐临时样本数据；除酷家乐真实 API 尚未接入外，微信登录、手机号授权、渲染队列、AI 渲染、对象存储和管理端认证均按真实依赖路径运行。

## 已完成范围

- 小程序 C 端主流程: 微信快捷登录、手机号授权、户型搜索与确认、2D/3D 户型结构查看、风格选择、户型布局确认、创建渲染任务、等待页、结果页、咨询提交。
- 后端主链路: 用户身份、手机号绑定、每日额度、户型快照、结构快照、渲染任务状态机、Celery 入队、AI 渲染、对象存储、线索归档。
- 管理端: 账号密码登录、角色权限、审计记录、Dashboard、用户、线索、渲染任务、风格模板、免费额度、渲染策略、运营开关、AI 供应商配置、酷家乐接入配置。
- 环境收口: 只维护 `local` 和 `production` 两类环境口径，本地启动默认使用 API 端口 `8001`。
- 运行时替身收口: 已删除微信登录替身、手动手机号绑定、固定 admin token 兜底、AI 渲染替身、本地文件存储暴露、轻量渲染队列和小程序结果页静态兜底图。

## 当前保留项

- `apps/api/app/integrations/kujiale/mock.py`: 酷家乐临时样本 adapter。
- `apps/api/app/integrations/kujiale/mock_meshes.json`: 酷家乐临时样本 mesh 数据。

保留原因: 酷家乐真实 API 还没有正式对接。真实 adapter 完成并通过小程序户型确认、3D 结构展示、渲染任务创建和管理端任务详情验收后，再删除上述两项。

## 最近完整验证

最近一次完整验证在 2026-05-25 执行，范围包括:

- `uv run ruff check app tests`
- `uv run pytest -q`
- `npm --workspace packages/api-client run typecheck`
- `npm --workspace apps/admin-web run validate:ui`
- `npm --workspace apps/admin-web run typecheck`
- `npm --workspace apps/admin-web run lint`
- `npm --workspace apps/admin-web run build`
- `npm --workspace apps/wechat-miniapp run typecheck`
- `npm --workspace apps/wechat-miniapp run lint`
- `npm run check:openapi-drift`
- `scripts/start-local.sh --check`
- `git diff --check`

## 下一步

1. 接入真实酷家乐 adapter，替换当前临时样本数据源。
2. 准备生产环境密钥、对象存储、Redis、Celery worker 和管理端账号配置。
3. 按发布清单执行小程序真机验收、管理端验收和生产发布前检查。
