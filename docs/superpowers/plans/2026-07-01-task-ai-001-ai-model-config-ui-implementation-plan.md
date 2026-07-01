# AI-001 Task 9 AI 模型配置页面实施计划

**对应主计划任务:** `AI-001 / Task 9: 实现运营端 AI 模型配置页面`

**状态:** 进行中

## 涉及文件

- `apps/admin-web/src/views/config/AiModelConfig.vue`
- `apps/admin-web/src/views/config/AiModelDialog.vue`
- `apps/admin-web/src/views/config/ai-model-form.ts`
- `apps/admin-web/src/views/config/AiModelConfig.test.ts`
- `apps/admin-web/src/views/config/ai-model-form.test.ts`
- `apps/admin-web/src/views/config/index.vue`
- `apps/admin-web/scripts/validate-ui-contract.mjs`

## 开发步骤

- [x] 为 `ai-model-form.ts` 补纯函数失败测试，覆盖 Token Plan 预设、空 API Key 更新、创建参数生成与高级参数保留。
- [x] 为 `AiModelConfig.vue` 补页面失败测试与 UI 契约，覆盖无默认模型告警、打开添加弹窗、实际生成测试确认、默认按钮禁用和默认模型隐藏删除动作。
- [x] 运行 `npm --workspace apps/admin-web run test -- src/views/config/ai-model-form.test.ts src/views/config/AiModelConfig.test.ts && npm --workspace apps/admin-web run validate:ui`，确认当前组件与契约缺失时按计划红灯。
- [x] 实现 `ai-model-form.ts`、`AiModelDialog.vue` 与 `AiModelConfig.vue`，完成预设切换、弹窗编辑、状态动作、默认模型提示和统一错误提示。
- [x] 在 `config/index.vue` 替换旧 AI provider 表单为 `AiModelConfig`，并更新 `validate-ui-contract.mjs` 到新的 AI 模型关键字。
- [x] 运行页面测试、`typecheck:admin`、`lint` 与 `validate:ui`，确认 UI、类型与契约全部通过后同步主计划与本计划状态。

## 验证方式

- `npm --workspace apps/admin-web run test -- src/views/config/ai-model-form.test.ts src/views/config/AiModelConfig.test.ts`
- `npm run typecheck:admin`
- `npm --workspace apps/admin-web run lint`
- `npm --workspace apps/admin-web run validate:ui`

## 上下游影响

- 该任务直接消费 Task 8 新增的 `ai-models` client，不再允许页面依赖旧 `ai-providers` API。
- `config/index.vue` 的 AI 配置区将从单表单切换为列表 + 弹窗架构，需保持其它 quota / rendering / kujiale / wechat 配置区不受影响。
- `validate-ui-contract.mjs` 的 AI 配置要求会从旧 `testAdminAiProviderGenerationConfig` 切到新页面关键字，为后续 UI 回归提供约束。
