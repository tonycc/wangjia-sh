# 管理端本地验收清单

本清单用于 Web 管理端本地人工验收和发布前自查。执行前请先阅读 [本地开发环境](local-development.md)，并确认所有真实密钥只保存在本地 `apps/../development/api-integration/.env`、当前 shell 环境变量或管理端配置中心，不写入仓库、截图、录屏或报告。

## 1. 验收准备

- [ ] 在仓库根目录安装依赖:

```sh
npm install
```

- [ ] 启动本地服务:

```sh
npm run start:local
```

- [ ] 在另一个终端启动管理端开发服务器:

```sh
npm run dev:admin
```

- [ ] 首次启动确认固定 Blender 镜像构建成功，`model-derivation-worker` 健康；上传 FBX/OBJ/ZIP
  后任务不应长期停留在 `queued`。

- [ ] 如果使用本地 MinIO，确认启动脚本已自动启动；也可显式使用:

```sh
scripts/start-local.sh --with-minio
```

- [ ] 如果使用外部 S3 兼容对象存储，使用:

```sh
scripts/start-local.sh --no-minio
```

- [ ] 打开管理端:

```text
http://localhost:5173/
```

- [ ] 打开 API 文档，确认后端可访问:

```text
http://127.0.0.1:8001/docs
```

- [ ] 确认当前验收使用脱敏测试数据，不包含真实手机号、真实用户身份信息、真实供应商密钥或商业敏感信息。

## 2. 登录与权限

- [ ] 未登录访问 `/` 会跳转到 `/login`。
- [ ] 登录页展示用户名、密码和登录按钮。
- [ ] 使用本地管理员账号密码登录成功后进入 Dashboard。
- [ ] 登录失败时页面展示错误提示，不泄露后端堆栈或 token。
- [ ] 刷新页面后登录态仍可用。
- [ ] 清除浏览器 localStorage 后再次访问受保护页面会回到登录页。
- [ ] 非配置管理员账号不能执行配置写操作；管理端不再支持固定 token 兜底。

## 3. Dashboard

- [ ] Dashboard 可正常加载运营概览。
- [ ] 今日任务、转化线索、接口健康等指标展示清晰，无加载失败。
- [ ] 最近渲染任务列表展示任务状态、创建时间和结果入口。
- [ ] 最近咨询线索列表展示跟进状态；独立咨询允许无关联任务。
- [ ] 点击最近任务或最近线索可进入对应详情页。
- [ ] 空数据场景展示可理解的空状态，不出现页面报错。

## 4. 渲染任务列表与详情

- [ ] 渲染任务列表可按任务状态筛选。
- [ ] 列表展示创建时间、更新时间、耗时、失败摘要和结果入口。
- [ ] 点击「查看详情」进入任务详情页。
- [ ] 任务详情展示任务排查信息、状态时间线和操作边界。
- [ ] 任务详情展示户型结构预览，包括空间、墙体、门窗和结构件摘要。
- [ ] 中间产物入口可打开本地或对象存储产物，失败时提示明确。
- [ ] 渲染结果预览可展示成功或部分成功图片。
- [ ] 失败场景重试按钮只在允许重试的失败场景出现。
- [ ] 触发重试后状态更新符合预期，并产生可追踪的审计记录。
- [ ] 任务详情不展示用户敏感明文、内部密钥或完整外部凭证。

## 5. 线索列表与详情

- [ ] 线索列表可正常加载。
- [ ] 列表展示手机号脱敏、跟进状态、关联任务和创建时间。
- [ ] 可按跟进状态筛选线索。
- [ ] 点击线索进入详情页。
- [ ] 详情页展示线索基础信息、关联渲染任务和跟进备注。
- [ ] 修改跟进状态和备注后保存成功。
- [ ] 保存失败时页面提示明确，不丢失正在编辑的备注。
- [ ] 线索详情中的手机号保持脱敏，不展示真实完整手机号。
- [ ] 线索跟进保存后产生可追踪的审计记录。

## 6. 用户列表与详情

- [ ] 用户列表可正常加载。
- [ ] 列表展示 openid 摘要、手机号脱敏、绑定状态和剩余额度。
- [ ] 可从列表进入用户详情页。
- [ ] 用户详情展示绑定状态、今日额度、最近渲染任务和最近咨询线索。
- [ ] 用户详情中的手机号保持脱敏。
- [ ] 返回列表后筛选和分页状态符合预期。
- [ ] 空任务或空线索用户展示空状态，不出现页面报错。

## 7. 风格模板

- [ ] 风格模板列表可正常加载默认模板。
- [ ] 每个模板展示名称、描述、启用状态和 Prompt 摘要。
- [ ] 修改模板名称或描述后可保存。
- [ ] 切换启用状态后可保存，并影响小程序可选模板列表。
- [ ] 保存后有明确的操作反馈。
- [ ] 保存失败时页面提示明确。
- [ ] Prompt 摘要不泄露供应商密钥或内部配置。
- [ ] 风格模板修改后产生可追踪的审计记录。

## 8. 配置中心

### 8.1 免费额度

- [ ] 免费额度配置页可正常加载。
- [ ] 每日免费渲染次数展示当前值。
- [ ] 修改额度后有二次确认。
- [ ] 保存成功后刷新页面仍展示新值。
- [ ] 非法值或超出范围的值会被前端或后端拒绝。
- [ ] 保存后产生配置变更审计记录。

### 8.2 渲染策略

- [ ] 渲染策略配置页可正常加载。
- [ ] 任务队列后端展示 `celery`。
- [ ] AI 渲染模式展示 `openai`。
- [ ] 任务过期时间和过期检查间隔展示当前值。
- [ ] 修改配置后有二次确认。
- [ ] 保存成功后刷新页面仍展示新值。
- [ ] 未配置真实 AI 供应商密钥时，测试连接或任务执行会返回明确失败。
- [ ] 保存后产生配置变更审计记录。

### 8.3 运营开关

- [ ] 运营开关配置页可正常加载。
- [ ] 咨询线索入口开关可保存。
- [ ] 失败场景重试开关可保存。
- [ ] 微信订阅消息开关可保存。
- [ ] 保存成功后刷新页面仍展示新值。
- [ ] 开关变化对小程序真实登录主链路表现符合预期。
- [ ] 保存后产生配置变更审计记录。

### 8.4 AI 供应商

- [ ] AI 供应商配置页可正常加载。
- [ ] 页面展示当前 AI 渲染模式和密钥配置状态。
- [ ] API Key 输入框仅用于重置，不回显已有密钥明文。
- [ ] openai 模式必须先在本地 `apps/../development/api-integration/.env`、当前 shell 环境变量或配置中心录入测试密钥。
- [ ] 真实密钥保存后页面只展示已配置状态，不展示密钥明文。
- [ ] 点击测试连接后展示成功或失败结果。
- [ ] 保存和测试连接均产生供应商配置审计记录，审计元数据只记录密钥配置状态。

### 8.5 酷家乐接入

- [ ] 酷家乐接入配置页可正常加载。
- [ ] 页面展示当前酷家乐模式和 App Key / App Secret 配置状态。
- [ ] App Key 和 App Secret 输入框仅用于重置，不回显已有密钥明文。
- [ ] 临时样本模式测试连接可通过或返回明确说明。
- [ ] real 模式必须先通过配置中心录入测试配置。
- [ ] 真实配置保存后页面只展示已配置状态，不展示明文。
- [ ] 点击测试连接后展示成功或失败结果。
- [ ] 保存和测试连接均产生供应商配置审计记录，审计元数据只记录密钥配置状态。

## 9. 审计记录

当前管理端没有独立审计记录页面。本地验收通过数据库记录核对写操作是否落审计表。

- [ ] 执行一次配置中心保存操作。
- [ ] 执行一次供应商测试连接操作。
- [ ] 执行一次线索跟进保存操作。
- [ ] 使用 PostgreSQL 查询最近审计记录:

```sh
docker compose -f infra/docker/docker-compose.local.yml exec postgres psql -U ai_interior -d ai_interior -c "select action, target_type, target_id, created_at from admin_audit_events order by created_at desc limit 10;"
```

- [ ] 审计记录包含操作类型、目标类型、目标 ID 和创建时间。
- [ ] 审计记录不包含真实密钥、完整手机号或供应商明文凭证。

## 10. 小程序主链路闭环

- [ ] 用微信开发者工具打开小程序独立仓库 `wangjia-sh-app` 的本地 clone。
- [ ] 确认小程序微信登录可进入主流程。
- [ ] 选择户型后可进入风格选择。
- [ ] 选择风格后可创建渲染任务。
- [ ] 渲染任务经 Celery worker 和 AI 供应商处理后可进入结果页。
- [ ] 结果页可提交咨询线索。
- [ ] 提交后管理端 Dashboard 指标更新或最近线索可见。
- [ ] 管理端渲染任务列表可看到该任务。
- [ ] 管理端线索列表可看到该线索。
- [ ] 管理端用户详情可看到关联任务和关联线索。
- [ ] 全链路页面不展示真实手机号、真实 openid、session token、供应商密钥或内部接口路径。

## 11. 自动验证命令

在仓库根目录执行:

```sh
npm --prefix apps/admin-web run validate:ui
npm --prefix apps/admin-web run typecheck
npm --prefix apps/admin-web run lint
npm --prefix apps/admin-web run build
git diff --check
```

小程序验证在独立仓库 `wangjia-sh-app` 根目录执行，命令见该仓库
`docs/wechat-miniapp-release-checklist.md`。

后端 API 和管理端契约相关验证:

```sh
cd apps/api
uv run pytest tests/../development/api-integration/test_admin_auth_routes.py -v
uv run pytest tests/../development/api-integration/test_admin_config_routes.py -v
uv run pytest tests/../development/api-integration/test_admin_dashboard_routes.py -v
uv run pytest tests/../development/api-integration/test_admin_provider_config_routes.py -v
uv run pytest tests/../development/api-integration/test_lead_routes.py -v
uv run pytest tests/../development/api-integration/test_render_job_routes.py -v
uv run pytest tests/../development/api-integration/test_scene_retry_routes.py -v
uv run pytest tests/../development/api-integration/test_style_template_routes.py -v
uv run pytest tests/../development/api-integration/test_user_quota_routes.py -v
uv run pytest tests/../development/api-integration/test_openapi_contract.py -v
uv run ruff check app tests
cd ../..
npm --prefix packages/api-client run typecheck
```

若某条命令因本机依赖缺失无法执行，应在验收报告中记录命令、失败原因和后续补验负责人。

## 12. 发布前确认

- [ ] `docs/development/runbooks/local-development.md` 的环境变量说明与本次验收环境一致。
- [ ] 本清单已逐项勾选或记录未通过原因。
- [ ] 验收截图或录屏已脱敏。
- [ ] 验收报告不包含真实密钥、真实手机号或商业敏感信息。
- [ ] 已记录自动验证命令结果。
- [ ] 已记录人工本地验收遗留问题和发布阻塞项。
