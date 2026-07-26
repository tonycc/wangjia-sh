# AI-RENDER-500 C2：恢复决策持久化与候选生命周期实施计划

状态: 已完成（2026-07-26）

父任务：[AI-RENDER-500 阶段 C 实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

详细设计：[阶段 C：针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md)

## 1. 目标

建立不可变恢复决策证据、候选资产生命周期与候选质量评测入口。该任务只提供持久化和评测能力，不调用 repair 供应商，不改变 `off` 或 `plan_only` 的自动 selected 行为。

## 2. 涉及模块

- `apps/api/app/domains/rendering/models.py`
- `apps/api/alembic/versions/`
- `apps/api/app/domains/rendering/recovery_service.py`（新增）
- `apps/api/app/domains/rendering/quality_service.py`
- `apps/api/app/domains/rendering/pipeline.py`
- `apps/api/app/domains/rendering/quality_rules/`
- `apps/api/tests/domains/rendering/`

## 3. 开发步骤

- [x] 新增恢复决策和决策-质量报告关联 model、migration、FK/唯一约束及 `ON DELETE RESTRICT`。
- [x] 实现 insert-only repository/service、幂等写入与租户归属校验。
- [x] 新增 `ai_primary`、`ai_repaired` 候选 variant，并保留旧 selected 的兼容读取。
- [x] 抽取候选评测入口，让指定候选可运行既有 Q0-Q2/Q3 质量评测但不自动 selected。
- [x] 候选报告继续复用既有 input hash、provenance 和重复任务幂等约束。
- [x] 更新测试、父计划和主计划状态；本任务不新增 API surface。

## 4. 验证

```sh
cd apps/api
uv run alembic upgrade head
uv run pytest tests/domains/rendering -k "candidate or recovery_decision or quality_persistence or render_asset"
uv run pytest
uv run ruff check .
```

## 5. 完成条件

- [x] 决策审计记录不可更新、不可因资产删除而级联删除，重复输入幂等。
- [x] candidate 可被评测，且 `off/plan_only` 不自动切换 selected。
- [x] migration、model 与测试一致，租户隔离和 FK 行为得到验证。
- [x] 父计划、MVP 主计划、规格索引和本任务状态已同步。

## 6. 验证记录

- `uv run alembic upgrade head` 通过。
- C2 聚焦回归：`51 passed`；质量持久化：`30 passed`。
- 后端全量：`1899 passed`；`uv run ruff check .` 通过。
