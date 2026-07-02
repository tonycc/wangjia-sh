# AI 装修渲染平台

本仓库用于构建微信小程序、Vue 管理端和 FastAPI 后端组成的 AI 装修渲染平台，并已在 MVP 基础上完成供应链能力扩展（Phase 0-2）。当前链路包含微信登录、手机号授权、渲染队列、AI 渲染、对象存储、管理端认证、材料库管理、报价项目管理、SU 插件推送、BoM 映射与 Excel/PDF 异步导出。

## 文档入口

- [本地开发运行手册](docs/runbooks/local-development.md)
- [MVP 演示脚本](docs/runbooks/mvp-demo-script.md)
- [MVP 验收指导文档](docs/runbooks/mvp-acceptance-guide.md)
- [OpenAPI 与 API Client 说明](docs/api/openapi-notes.md)
- [MVP 主实施计划](docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- [Superpowers 规格文档索引](docs/superpowers/specs/README.md)
- [供应链能力扩展设计文档](docs/superpowers/specs/2026-06-05-supply-chain-extension-design.md)
- [供应链能力扩展 L3 Reference](docs/superpowers/specs/2026-06-05-supply-chain-extension-l3-reference.md)
- [供应链 P0-01 身份基础实施计划](docs/superpowers/plans/2026-06-05-p0-01-identity-foundation.md)
- [供应链 P0-02 认证 Token 与权限实施计划](docs/superpowers/plans/2026-06-05-p0-02-auth-token-permission.md)
- [供应链 P0-03 供应链认证 UI 外壳实施计划](docs/superpowers/plans/2026-06-05-p0-03-supply-auth-ui-shell.md)
- [供应链 P0-04 租户角色管理 UI 实施计划](docs/superpowers/plans/2026-06-05-p0-04-tenant-role-management-ui.md)
- [供应链 P1-01 材料域后端骨架](docs/superpowers/plans/2026-06-05-p1-01-material-domain.md)
- [供应链 P1-02 材料库 supply-web UI](docs/superpowers/plans/2026-06-05-p1-02-material-supply-ui.md)
- [供应链 P2-01 Quote 域骨架](docs/superpowers/plans/2026-06-05-p2-01-quote-domain-skeleton.md)
- [供应链 P2-02 SU 推送接入](docs/superpowers/plans/2026-06-05-p2-02-su-ingestion.md)
- [供应链 P2-03 报价 supply-web UI](docs/superpowers/plans/2026-06-05-p2-03-quote-supply-ui-bom.md)
- [供应链 P2-04 材料映射与导出](docs/superpowers/plans/2026-06-05-p2-04-material-mapping-export.md)
- [本地开发环境（WeasyPrint/PDF 导出依赖）](docs/setup/local.md)
- [生产服务器首次部署](docs/runbooks/production-bootstrap.md)
- [生产发布与回滚](docs/runbooks/production-release.md)
- [生产备份与恢复](docs/runbooks/production-backup-restore.md)
- [生产监控与安全](docs/runbooks/production-monitoring-security.md)
- [单机 A 方案向托管 B 方案演进](docs/runbooks/production-a-to-b-migration.md)

## 目录结构

```text
apps/
  api/              FastAPI 后端服务
  admin-web/        Vue 3 管理端
  wechat-miniapp/   微信原生小程序
packages/
  api-client/       OpenAPI 导出与生成的 TypeScript 类型
  shared-contracts/ 前后端共享契约与漂移检查
infra/docker/       本地开发依赖服务
infra/production/   生产部署包、脚本、Nginx 与 systemd 工件
docs/               产品、架构、计划和原型文档
```

## 本地开发

首次安装前端依赖：

```sh
npm install
```

一键启动本地 Docker 依赖、MinIO、数据库迁移、API、worker 和管理端：

```sh
npm run start:local
```

微信小程序开发请用微信开发者工具打开 `apps/wechat-miniapp`。

只检查启动脚本环境，不启动服务：

```sh
npm run start:local -- --check
```

运行后端测试：

```sh
cd apps/api
uv run pytest tests
uv run ruff check app tests
```

常用前端与契约检查：

```sh
npm run typecheck:admin
npm run typecheck:wechat
npm run lint:admin
npm run lint:wechat
npm run check:openapi-drift
```

API 契约变更后导出 OpenAPI 并重新生成 API client：

```sh
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
```

## 供应链 E2E 验证

启动全部本地服务后，按以下步骤端到端验证报价链路：

### 前置条件

WeasyPrint PDF 导出需要系统库（详见 [本地环境](docs/setup/local.md)）：

```sh
brew install pango cairo gdk-pixbuf libffi font-noto-sans-cjk-sc
```

### 1. 准备测试租户与角色

管理端首次启动时会自动 seed 默认租户、`supply` 模块、材料库与 Quote 权限。用本地管理员账号登录 `http://localhost:5173/login`，为测试成员授予 `quote:read`、`quote:write`、`quote:export`、`quote:ingest` 和 `material:read`、`material:write` 权限。

### 2. 创建材料与价格

在管理端 `材料库` 创建品类、品牌、产品和 SKU，然后创建一条 `published` 状态的价格表并添加 SKU 定价。映射和导出依赖有效的当前价。

### 3. 模拟 SU 插件推送

生成 `client_id='su-plugin'` 的 JWT（需在 seed 或配置中添加 `su-plugin` AppClient 并授予 `quote:ingest`），调用：

```sh
curl -X POST http://localhost:8000/api/v1/su/quotes \
  -H "Authorization: Bearer <su-plugin-token>" \
  -H "Content-Type: application/json" \
  -d '{
    "idempotency_key": "e2e-test-001",
    "protocol_version": "v1",
    "project": {
      "code": "E2E-001",
      "name": "端到端测试项目",
      "client_name": "测试客户",
      "address": "上海市"
    },
    "plugin_meta": { "su_version": "2024", "plugin_version": "1.0" },
    "scenes": [{
      "code": "living",
      "name": "客厅",
      "area_m2": "35.2",
      "sort_order": 1,
      "bom": [
        { "surface": "floor", "material_tag": "瓷砖-800x800", "quantity": "35.2", "unit": "m2" },
        { "surface": "wall", "material_tag": "乳胶漆-米白", "quantity": "78.5", "unit": "m2" }
      ]
    }]
  }'
```

返回 `quote_id` 和 `import_id` 即为成功；同 `idempotency_key` 重复调用应返回相同结果。

### 4. 查看报价与编辑 BoM

以供应链用户登录管理端 `http://localhost:5173`，进入 `报价管理` → 点击项目进入详情。确认场景树、BoM 行、场景合计与项目合计正确展示。

在 BoM 表中点击 `编辑`，修改某个 BoM 行的数量或备注，确认保存后 subtotal 自动重算。

### 5. SKU 映射

在 BoM 行中点击 `映射`，搜索已在步骤 2 创建的 SKU，选择后保存。确认映射后 BoM 行显示 SKU 编码、名称、品牌和单价快照，场景合计与项目合计更新。

### 6. Excel/PDF 导出

在报价详情页点击 `导出`，选择格式（Excel/PDF）与模板（详细/汇总/简版），提交后等待导出完成。前端每 2 秒轮询状态，完成后展示下载链接。确认下载文件内容包含项目信息、BoM 明细和金额汇总。

PDF 导出要求系统 WeasyPrint 依赖已安装（见前置条件）；未安装时导出任务将标记 `failed`。

### 7. 成员 SU 会话管理

以租户管理员进入 `成员会话` 页面，可查看成员的 web/SU 会话列表并吊销 SU 会话。

## 项目进度

Phase 0（IAM/RBAC）、Phase 1（材料库）和 Phase 2（报价域、SU 推送、BoM 编辑、SKU 映射、Excel/PDF 导出）均已完成。后续 Phase 3 计划内容见 [设计文档 §9.5](docs/superpowers/specs/2026-06-05-supply-chain-extension-design.md#95-phase-3-待定方向)。

供应链扩展的执行基线为 [设计文档](docs/superpowers/specs/2026-06-05-supply-chain-extension-design.md) 与 [L3 Reference](docs/superpowers/specs/2026-06-05-supply-chain-extension-l3-reference.md)，各 Phase 实施计划见上方文档入口。供应链 IAM 采用干净切换策略，不为旧 `admin_users/admin_sessions` 保留兼容桥接。

常用验证：

```sh
cd apps/api && uv run pytest tests && uv run ruff check app tests
npm --workspace apps/admin-web run typecheck
npm --workspace apps/wechat-miniapp run typecheck
git diff --check
```

## 执行约束

开发任务必须遵循 [AGENTS.md](AGENTS.md)。中大型任务、里程碑任务或用户明确要求规划时，以对应实施计划为准逐项推进；小范围功能、样式、文案或缺陷修复可直接实现并验证。
