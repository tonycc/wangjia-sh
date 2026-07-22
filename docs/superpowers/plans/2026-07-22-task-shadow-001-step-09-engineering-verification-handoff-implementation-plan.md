# SHADOW-001 步骤 9 工程验证与上线前烟测移交实施计划

- 日期：2026-07-22
- 任务编号：SHADOW-001 / 步骤 9
- 任务名称：工程验证与上线前单租户回归烟测移交
- 状态：已完成
- 所属任务：[SHADOW-001 新旧链双轨影子评测实施计划](2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md)

## 1. 目标

完成 SHADOW-001 已实现工程代码的自动化验证和文档同步。用户已将统计型影子批次与人工盲评移出本次范围，改为上线前单租户回归烟测；本步骤不得生成虚构评测数据、不得形成准入结论，也不得解锁 ROLLOUT-001。

## 2. 涉及范围

- `apps/api/`：pytest、ruff、Alembic migration；
- `apps/admin-web/`、`apps/wechat-miniapp/`、`packages/api-client/`、`packages/shared-contracts/`：类型、契约与 UI 项目校验；
- SHADOW-001 主计划、总体迁移计划、MVP 主计划与规格索引：真实状态同步。

## 3. 执行步骤

- [x] 审核当前变更与既有验证记录，确定工程验证命令。
- [x] 执行后端测试、静态检查和 Alembic 迁移验证；ruff 与 Alembic upgrade 通过。全量 pytest 为 `1472 passed, 9 skipped, 10 failed`；失败为既有 AI 模型日志断言 1 项和 worktree 缺少渲染夹具资产 9 项，SHADOW 域全部通过。
- [x] 执行 OpenAPI/client、共享契约、管理端与微信小程序验证，并执行 `git diff --check`；全部通过。
- [x] 同步各层计划和规格索引，明确“工程实现完成、上线前仅做默认关闭的单租户回归烟测”的边界；统计型影子评测与准入结论已移出本次范围。

## 4. 验证方式

```sh
cd apps/api && uv run pytest
cd apps/api && uv run ruff check .
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
npm run check:openapi-drift
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
npm run typecheck:wechat
npm run lint:wechat
npm --workspace apps/wechat-miniapp run validate:project
npm --workspace apps/wechat-miniapp run validate:ui
git diff --check
```

## 5. 后续真实验收边界

微信开发者工具验收仅需使用默认租户完成一个客厅和一个卧室的正常正式 AI 流程。全程保持 PBR/shadow flag 关闭，核验用户可见结果、配额、selected 资产和通知正常，并确认没有 shadow run/case、PBR candidate 或 `shadow-pbr` 消费。不得输出任何影子评测或准入结论。
