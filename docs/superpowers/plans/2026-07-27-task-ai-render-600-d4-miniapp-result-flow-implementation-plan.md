# AI-RENDER-600 D4 小程序结果流程收口实施计划

状态: 已完成（2026-07-27）

任务编号：AI-RENDER-600 / D4

任务名称：小程序真实成功、失败与重新生成流程收口

上位计划：[AI-RENDER-600 阶段 D AI 唯一在线链切换实施计划](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

清理清单：[AI-RENDER-600 阶段 D 清理清单](2026-07-27-task-ai-render-600-cleanup-checklist.md)

## 1. 目标与边界

本任务完成 D4 剩余的小程序收口：用户界面只能展示唯一 `selected` 资产；失败状态按稳定错误码分组展示可操作文案；结果页“重新生成”明确返回逐空间页，由用户确认后创建新的渲染动作。

本任务不修改后端 API、数据库、OpenAPI 或生成 client，不执行真实图片生成，不调整阶段 C 质量策略，也不提前实施 D5。

## 2. 涉及文件或模块

- `apps/wechat-miniapp/miniprogram/models/render.ts`
- `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- `apps/wechat-miniapp/miniprogram/pages/render-space/index.ts`
- `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
- `apps/wechat-miniapp/miniprogram/pages/task-detail/index.ts`
- `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- `apps/wechat-miniapp/tests/`
- AI-RENDER-600 阶段计划、清理清单、MVP 主计划、规格索引和项目进度

## 3. 实施步骤

- [x] 核对结果页、等待页、逐空间页的资产选择、失败提示和重新生成调用路径。
- [x] 创建本任务级实施计划并挂接上位 D4 任务。
- [x] 在共享渲染模型中统一 `selected` 资产读取与稳定失败码文案。
- [x] 结果页和逐空间页移除 candidate/rejected 资产展示兜底。
- [x] 等待页和任务详情接入稳定失败分类，停止直接展示后端自由文本。
- [x] 为结果页“重新生成”增加新动作确认，并保持返回逐空间显式创建流程。
- [x] 增加 selected-only、失败分类和重新生成边界的自动化回归。
- [x] 删除已随 D1 退役实现失效的 `compiled-preview` 孤立测试，恢复小程序全套测试入口。
- [x] 完成小程序 typecheck、lint、test、project/UI validation 和契约漂移验证。
- [x] 同步 D4、清理清单、MVP 主计划、规格索引和项目进度状态。

## 4. 验证方式

```sh
npm --workspace apps/wechat-miniapp run test
npm run typecheck:wechat
npm run lint:wechat
npm --workspace apps/wechat-miniapp run validate:project
npm --workspace apps/wechat-miniapp run validate:ui
npm run check:openapi-drift
git diff --check
```

## 5. 上下游影响

- 上游继续使用现有 `RenderJob`、`RenderScene.failure_code` 和唯一 `selected` 契约，不新增接口字段。
- 下游 D5 可在小程序已无旧资产降级语义的前提下执行全仓静态退出断言。
- D6-A 将复用本任务的结果展示、失败分类和新动作回归；D6-B 真实演练仍受专用内部租户与人工确认约束。

## 6. 完成条件

1. 小程序任何结果展示入口都不会把 candidate/rejected 当作终图。
2. input、capability、provider、quality、storage/asset、database/system、deadline/expired 和无可交付候选均有稳定用户文案。
3. 结果页“重新生成”不直接重试旧场景、不直接创建任务；用户确认后返回逐空间页，通过既有配额、幂等和质量链创建新动作。
4. 全部验证通过，相关计划和进度文档反映真实状态。

## 7. 验证结果

- 小程序 Vitest：`1` 个测试文件、`12` 个用例通过。
- 小程序 TypeScript typecheck、ESLint、项目配置校验和 UI 契约校验通过。
- shared-contracts OpenAPI drift check 通过，本任务未修改 API 契约。
- `git diff --check` 通过。
