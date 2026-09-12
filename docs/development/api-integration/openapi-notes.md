# OpenAPI 与 API Client 说明

## 1. 契约来源

FastAPI 暴露的 OpenAPI schema 是接口 request、response、枚举和状态字段的唯一来源。

生成产物:

```text
packages/api-client/openapi.json
packages/api-client/src/generated/schema.d.ts
```

不得手工修改 `packages/api-client/src/generated/*`。

## 2. 导出 OpenAPI

在仓库根目录运行:

```sh
cd apps/api
uv run python scripts/export_openapi.py
```

该命令会把当前 FastAPI schema 写入:

```text
packages/api-client/openapi.json
```

## 3. 生成 TypeScript 类型

回到仓库根目录运行:

```sh
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
```

如果生成结果与预期不一致，必须修正 FastAPI/Pydantic schema 或路由响应模型，不得直接改生成文件绕过问题。

## 4. 当前 MVP 重点接口

用户与额度:

- `POST /../development/api-integration/v1/auth/wechat-login`
- `POST /../development/api-integration/v1/users/me/phone/wechat`
- `GET /../development/api-integration/v1/quotas/me/today`
- `GET /../development/api-integration/v1/admin/users`

户型:

- `GET /../development/api-integration/v1/floorplans/search`
- `POST /../development/api-integration/v1/floorplans/{plan_id}/snapshots`

风格:

- `GET /../development/api-integration/v1/style-templates`
- `PATCH /../development/api-integration/v1/admin/style-templates/{template_id}`

渲染:

- `POST /../development/api-integration/v1/render-jobs`
- `GET /../development/api-integration/v1/render-jobs/{job_id}`
- `GET /../development/api-integration/v1/admin/render-jobs`

线索:

- `POST /../development/api-integration/v1/leads`
- `GET /../development/api-integration/v1/admin/leads`

运维:

- `GET /healthz`
- `GET /internal/metrics`

## 5. 接口变更检查清单

修改 API request、response、枚举或状态机时，必须同步检查:

- 后端 Pydantic schema
- FastAPI 路由响应模型
- OpenAPI 导出结果
- `packages/api-client` 生成结果
- 管理端调用代码
- 微信小程序调用代码
- 相关测试

破坏性变更包括删除字段、修改字段名、修改字段类型、修改枚举值和修改状态流转。破坏性变更必须先更新plans或任务级计划，再开发。

## 6. 验证命令

```sh
cd apps/api
uv run pytest tests/../development/api-integration/test_openapi_contract.py
cd ../..
npm --workspace packages/api-client run typecheck
```

## 7. 对接指南

面向外部消费方的对接文档：

- 微信小程序：[miniapp-integration.md](miniapp-integration.md)
- SU 算量插件：[su-plugin-integration.md](su-plugin-integration.md)
