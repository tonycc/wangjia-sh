# Task 1 单租户上下文与多租户预留基线实施计划

**任务编号:** Task 1

**任务名称:** 单租户上下文与多租户预留基线

**状态:** 已完成

## 1. 目标

在不实现多租户管理界面的前提下，为后续新增配置、审计、线索跟进记录和异步任务提供稳定的默认租户上下文。当前阶段统一使用默认租户 `system_default`，避免后续表结构和服务逻辑锁死在无租户边界的实现上。

## 2. 涉及文件或模块

- Create: `apps/api/app/core/tenancy.py`
- Modify: `apps/api/app/core/security.py`
- Create: `apps/api/tests/core/test_tenancy.py`
- Create: `apps/api/tests/core/test_security.py`
- Modify: `docs/product/admin-web-product-solution.md`，仅在实现发现产品约束需要补充时修改
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 1.1: 写默认租户测试**

  创建 `apps/api/tests/core/test_tenancy.py`，验证 `DEFAULT_TENANT_ID`、`TenantContext` 和 `get_default_tenant_context()` 的稳定默认值。

- [x] **Step 1.2: 运行测试确认失败**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/core/test_tenancy.py -v
  ```

  预期：因 `app.core.tenancy` 尚不存在失败。

- [x] **Step 1.3: 实现默认租户上下文**

  创建 `apps/api/app/core/tenancy.py`，提供：

  - `DEFAULT_TENANT_ID = "system_default"`
  - `DEFAULT_TENANT_NAME = "系统默认租户"`
  - `TenantContext`
  - `get_default_tenant_context()`

- [x] **Step 1.4: 将管理端鉴权与租户上下文建立轻量连接**

  在 `apps/api/app/core/security.py` 中提供管理端默认租户依赖或上下文函数，并补充 `apps/api/tests/core/test_security.py`，验证管理端 token 校验后可以获得默认租户上下文。

- [x] **Step 1.5: 验证默认租户测试通过**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/core/test_tenancy.py tests/core/test_security.py -v
  uv run ruff check app/core/tenancy.py app/core/security.py tests/core/test_tenancy.py tests/core/test_security.py
  ```

- [x] **Step 1.6: 明确后续任务使用规则**

  在总实施计划中保持后续规则：新增表必须包含 `tenant_id` 字段，单租户阶段写入 `DEFAULT_TENANT_ID`；本任务不回填所有既有核心表，避免扩大数据库改造面。

- [x] **Step 1.7: 提交任务改动**

  提交信息建议：

  ```sh
  git commit -m "Add default tenant context baseline"
  ```

## 4. 验证方式

- `cd apps/api && uv run pytest tests/core/test_tenancy.py tests/core/test_security.py -v`
- `cd apps/api && uv run ruff check app/core/tenancy.py app/core/security.py tests/core/test_tenancy.py tests/core/test_security.py`
- `git diff --check`

## 5. 可能影响的上下游模块

- 后续线索跟进、配置中心、审计日志、worker 任务新增表时需要写入默认租户。
- 管理端鉴权正式化前，默认租户上下文只作为服务端内部边界，不从前端传入 `tenant_id`。
- 本任务不修改现有业务表结构，不新增 Alembic migration，不改变现有小程序和管理端 API 响应。
