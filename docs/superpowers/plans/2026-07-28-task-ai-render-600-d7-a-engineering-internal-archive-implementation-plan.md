# AI-RENDER-600 D7-A：工程链路与内部演练归档实施计划

状态: 已完成（2026-07-28；工程完成、内部演练完成、公开生产阻塞）

任务编号：AI-RENDER-600 D7-A

上位计划：[AI-RENDER-600 阶段 D AI 唯一在线链切换实施计划](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

前置任务：

- [D6-A 自动化工程验收](2026-07-28-task-ai-render-600-d6-a-automated-engineering-acceptance-implementation-plan.md)
- [D6-B 专用内部租户受控演练](2026-07-28-task-ai-render-600-d6-b-internal-controlled-drill-implementation-plan.md)

## 1. 目标与边界

归档 D1-D6-B 的代码清理、迁移、契约、自动化验收和专用内部租户真实演练证据，形成
“工程链路完成、内部演练完成、公开生产阻塞”的 D7-A 结论。

本任务只整理和校验已有证据，不运行新的 calibration、holdout、受限灰度或真实用户自动
交付，不修改渲染业务代码、数据库 schema、API 契约和质量策略。阶段 C 继续保持
`EXTEND`，D6-C/D7-B 仍是公开生产 `GO` 的后续任务。

## 2. 涉及文件

- 新增 `docs/runbooks/ai-render-d7a-engineering-internal-archive.md`
- 更新阶段 D 主计划、MVP 主计划和阶段 D 清理清单
- 更新 `docs/superpowers/specs/README.md`
- 更新 `docs/project-progress.md`

## 3. 实施步骤

- [x] 审计 D1-D6-B 任务状态、提交、迁移、验证和真实演练证据来源。
- [x] 创建本任务级实施计划并挂接阶段 D 主计划。
- [x] 编制 D7-A 归档记录：提交链、删除/改写范围、migration 和数据统计、验证矩阵、
  允许残留、回退记录及未执行项。
- [x] 对齐阶段 D 清理清单中已经完成但仍未勾选的历史任务；无法从证据确认的项目保持未完成。
- [x] 同步阶段 D 主计划、MVP 主计划、规格索引和项目进度为
  “工程完成、内部演练完成、公开生产阻塞”。
- [x] 校验 Markdown 标题、链接、状态、术语和 `git diff --check`。
- [x] 提交 D7-A 独立变更。

## 4. 证据来源

- D1-D3 清理与迁移提交：`1758a91`
- D4 小程序与契约收口提交：`6c0c914`
- D5 部署与静态退出提交：`a7808a2`
- D6-A 自动化工程验收提交：`904c3c0`
- D6-B 真实演练与最终结论提交：`581e4f4`
- D6-A、D6-B runbook 与阶段 C 准入记录
- 当前 migration head、已提交 OpenAPI hash 和静态退出扫描结果

## 5. 验证方式

```sh
npm run check:openapi-drift
npm run check:ai-render-retired-paths
cd apps/api
uv run alembic heads
cd ../..
git diff --check
```

文档审计还应确认：

- D7-A 没有被写成 AI-RENDER-600 或阶段 D 正式“已完成”。
- 阶段 C 仍为 `EXTEND`，D6-C/D7-B 和真实酷家乐 adapter 仍为公开生产阻塞项。
- D6-B 的 `INTERNAL_DRILL_PASS`、最终 `off` 和两例 Q3 false negative 同时保留。
- 未运行的新 calibration、holdout、灰度和真实用户自动交付均明确记录为未执行。

## 6. 上下游影响

- 上游：只引用 D1-D6-B 已冻结的提交、测试、迁移和演练证据，不改变其结论。
- 下游：D7-A 完成后，下一质量任务为 D6-C；正式 `GO` 后再执行 D7-B。
- 运维：回退仍仅允许 `execute -> plan_only -> off` 或发布版本回退，不恢复旧渲染链。
- 产品：内部链路可进入上线准备，但真实用户自动交付继续关闭。

## 7. 完成条件

1. D1-D6-B 的关键提交、范围、数据统计、验证结果和风险可从单一归档入口追溯。
2. 清理清单与真实完成状态一致，不提前勾选 D6-C/D7-B 或无证据项目。
3. 主计划、MVP、规格索引和项目进度使用一致的双状态口径。
4. 所有文档验证通过并形成独立提交。

## 8. 验证结果

- `npm run check:openapi-drift`：通过。
- `npm run check:ai-render-retired-paths`：通过，1051 个 Git 跟踪文件、16 条 allowlist。
- `uv run alembic heads`：仅 `260727_drop_legacy_protocols (head)`。
- D7-A 相关 Markdown 相对链接检查：通过。
- `git diff --check`：通过。
