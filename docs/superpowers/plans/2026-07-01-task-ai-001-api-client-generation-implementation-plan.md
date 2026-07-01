# AI-001 Task 8 OpenAPI 与 API Client 实施计划

**对应主计划任务:** `AI-001 / Task 8: 导出 OpenAPI 并生成 API client`

**状态:** 进行中

## 涉及文件

- `packages/api-client/openapi.json`
- `packages/api-client/src/generated/schema.d.ts`
- `apps/admin-web/src/api/client.ts`
- `apps/admin-web/src/api/client.test.ts`

## 开发步骤

- [x] 为 admin client 新接口补充失败测试，覆盖 AI 模型 presets、CRUD、连接测试、实际生成测试与设默认接口路径。
- [x] 运行 `apps/admin-web/src/api/client.test.ts`，确认当前 client 仍缺少 `ai-models` 封装而按计划红灯。
- [x] 执行 OpenAPI 导出与 `packages/api-client` 类型生成，确认 `openapi.json` 包含 `/api/v1/admin/ai-models*` 且不再包含旧 `/api/v1/admin/config/ai-providers*`。
- [x] 更新 `apps/admin-web/src/api/client.ts` 到新的 `ai-models` 契约，并移除旧 `ai-providers` client 封装。
- [x] 运行 admin client 测试、OpenAPI drift 检查和 `packages/api-client` typecheck，确认生成类型与前端封装一致。

## 验证方式

- `npm --workspace apps/admin-web run test -- src/api/client.test.ts`
- `cd apps/api && uv run python scripts/export_openapi.py`
- `npm --workspace packages/api-client run generate`
- `npm run check:openapi-drift`
- `npm --workspace packages/api-client run typecheck`

## 上下游影响

- `packages/api-client` 的生成产物会更新，属于 Task 8 允许的生成类修改。
- 管理端 `client.ts` 将正式切断旧 `ai-providers` 契约，为 Task 9 的 AI 模型配置页面提供 API 封装。
- 若 OpenAPI 仍暴露旧 `ai-providers` 路由，需先回到 Task 6/7 检查是否有遗留 router 注册问题。
