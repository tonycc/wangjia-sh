# 任务 O11 shared-contracts 漂移检查 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:test-driven-development and superpowers:verification-before-completion. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 增加 shared-contracts 与 OpenAPI 的枚举漂移检查，避免前端业务常量和后端 API 契约悄悄分叉。

**Architecture:** 后端先把固定风格 code 暴露为 Pydantic/OpenAPI `StyleCode` enum，让 `StyleTemplate.code` 不再只是普通 string。`packages/shared-contracts` 新增 Node 检查脚本，使用 TypeScript compiler API 读取 `STYLE_CODES` 字符串字面量数组，并断言这些值是 OpenAPI 中 `StyleCode` enum 的子集。该检查通过 package script 和 root script 暴露，供本地和 CI 调用。

**Tech Stack:** Python `StrEnum`、Pydantic v2、FastAPI OpenAPI、Node.js、TypeScript compiler API、npm scripts、pytest。

**状态:** 已完成

---

## 1. 文件范围

- 修改: `apps/api/app/domains/styles/schemas.py`
- 修改: `apps/api/tests/api/test_openapi_contract.py`
- 修改: `packages/api-client/openapi.json`
- 修改: `packages/api-client/src/generated/schema.d.ts`
- 新增: `packages/shared-contracts/scripts/check-openapi-drift.mjs`
- 修改: `packages/shared-contracts/package.json`
- 修改: `package.json`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260519-task-O11-shared-contracts漂移检查-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写 OpenAPI StyleCode enum 红测**

  修改 `apps/api/tests/api/test_openapi_contract.py`，断言:

  ```python
  style_code_schema = schema["components"]["schemas"]["StyleCode"]
  assert style_code_schema["enum"] == ["modern_minimal", "warm_wood", "light_luxury"]
  assert schema["components"]["schemas"]["StyleTemplate"]["properties"]["code"]["$ref"] == "#/components/schemas/StyleCode"
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_openapi_contract.py::test_openapi_exposes_style_code_enum -v
  ```

  预期: 先失败，因为 OpenAPI 尚未暴露 `StyleCode` enum。

  结果: 已完成。红测确认失败，OpenAPI `components.schemas.StyleCode` 尚不存在。

- [x] **步骤 2: 写 shared-contracts 漂移检查红测**

  在 package scripts 中规划 `check:openapi-drift`，先运行:

  ```sh
  npm --prefix packages/shared-contracts run check:openapi-drift
  ```

  预期: 先失败，因为脚本尚不存在。

  结果: 已完成。红测确认失败，`packages/shared-contracts` 尚未定义 `check:openapi-drift` script。

- [x] **步骤 3: 实现后端 StyleCode enum 并导出 OpenAPI**

  - 在 `apps/api/app/domains/styles/schemas.py` 新增 `StyleCode(StrEnum)`，值为 `modern_minimal`、`warm_wood`、`light_luxury`。
  - 将 `StyleTemplate.code` 类型改为 `StyleCode`。
  - 执行 `uv run python scripts/export_openapi.py`。
  - 执行 `npm run generate` 生成 API client。

  结果: 已完成。后端已新增 `StyleCode` enum，`StyleTemplate.code` 已引用该 enum，OpenAPI 和 API client 已重新生成。

- [x] **步骤 4: 实现 shared-contracts 漂移检查脚本**

  - 新增 `packages/shared-contracts/scripts/check-openapi-drift.mjs`。
  - 使用 `typescript` compiler API 读取 `src/style-codes.ts` 中 `STYLE_CODES` 的字符串字面量。
  - 读取 `../api-client/openapi.json` 中 `components.schemas.StyleCode.enum`。
  - 断言 `STYLE_CODES` 是 `StyleCode` enum 的子集；发现缺失值时输出明确错误并退出 1。
  - `packages/shared-contracts/package.json` 增加 `check:openapi-drift`。
  - 根 `package.json` 增加 `check:openapi-drift`，转调 shared-contracts package script。

  结果: 已完成。漂移检查脚本已使用 TypeScript compiler API 读取 `STYLE_CODES`，并断言其为 OpenAPI `StyleCode` enum 的子集；package 和 root script 均已通过。

- [x] **步骤 5: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_openapi_contract.py tests/domains/test_style_templates.py tests/api/test_style_template_routes.py -v
  uv run ruff check app/domains/styles/schemas.py tests/api/test_openapi_contract.py
  cd ../..
  npm --prefix packages/shared-contracts run check:openapi-drift
  npm --prefix packages/shared-contracts run typecheck
  npm --prefix packages/api-client run typecheck
  git diff --check
  ```

  验证结果（2026-05-19）:

  - `uv run pytest tests/api/test_openapi_contract.py tests/domains/test_style_templates.py tests/api/test_style_template_routes.py -v`: 通过，`15 passed`。
  - `uv run ruff check app/domains/styles/schemas.py tests/api/test_openapi_contract.py`: 通过。
  - `npm --prefix packages/shared-contracts run check:openapi-drift`: 通过。
  - `npm --prefix packages/shared-contracts run typecheck`: 通过。
  - `npm --prefix packages/api-client run typecheck`: 通过。
  - `git diff --check`: 通过。

- [x] **步骤 6: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260519-task-O11-shared-contracts漂移检查-implementation-plan.md`

  将 O11 标记为 `已完成`，并将 O12 标记为 `未开始（下一项）`。

  更新结果（2026-05-19）:

  - 主实施计划已记录 O11 完成状态和 O12 下一项状态。
  - 后 MVP 系统优化总计划已记录 O11 完成状态和验证结果。
  - 本任务级计划已记录所有步骤完成和验证结果。
