# 任务 O9 质量检查最小闭环 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:test-driven-development and superpowers:verification-before-completion. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 增加最小 `QualityChecker` 边界，让渲染流水线能拦截空图、尺寸异常、不可访问 URL 和成功场景缺失资产的问题。

**Architecture:** 新增领域内质量检查模块，定义 `QualityCheckError`、`QualityIssue` 和 `BasicQualityChecker`。`RenderPipeline` 在写入 `RenderAsset` 前检查供应商结果和待保存资产，写入后检查成功场景是否都有资产；不通过的场景转为 `FAILED`，由现有汇总逻辑得到 `FAILED` 或 `PARTIAL_READY`。本任务不新增数据库字段、不改 OpenAPI、不改前端。

**Tech Stack:** Python dataclasses、SQLAlchemy model、pytest、Ruff、现有渲染状态机。

**状态:** 已完成

---

## 1. 文件范围

- 新增: `apps/api/app/domains/rendering/quality.py`
- 修改: `apps/api/app/domains/rendering/pipeline.py`
- 修改: `apps/api/app/workers/tasks.py`
- 新增: `apps/api/tests/domains/test_render_quality.py`
- 修改: `apps/api/tests/workers/test_mock_render_pipeline.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260518-task-O9-质量检查最小闭环-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写 QualityChecker 红测**

  新增 `apps/api/tests/domains/test_render_quality.py`，断言:

  - `BasicQualityChecker.check_render_result()` 拒绝空 `image_bytes`。
  - `BasicQualityChecker.check_render_result()` 拒绝低于最小宽高的结果。
  - `BasicQualityChecker.check_asset()` 在 `require_public_url=True` 时拒绝非 `http/https` URL。
  - `BasicQualityChecker.check_job()` 拒绝已成功但没有资产的场景。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_render_quality.py -v
  ```

  预期: 先失败，因为质量检查模块尚不存在。

  结果: 已完成。红测确认失败，`app.domains.rendering.quality` 尚不存在。

- [x] **步骤 2: 写 pipeline 质量拦截红测**

  修改 `apps/api/tests/workers/test_mock_render_pipeline.py`，新增测试:

  - renderer 返回 64x64 结果时，带 `BasicQualityChecker(min_width=512, min_height=512)` 的 pipeline 将场景标为 `FAILED`，不写入资产。
  - renderer 返回空 URL 且无 bytes 时，pipeline 将场景标为 `FAILED`。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/workers/test_mock_render_pipeline.py::test_render_pipeline_marks_scene_failed_when_quality_rejects_invalid_dimensions tests/workers/test_mock_render_pipeline.py::test_render_pipeline_marks_scene_failed_when_quality_rejects_missing_image_data -v
  ```

  预期: 先失败，因为 pipeline 尚未接收或调用质量检查器。

  结果: 已完成。红测确认失败，pipeline 测试同样因 `app.domains.rendering.quality` 缺失而无法收集。

- [x] **步骤 3: 实现 QualityChecker 并接入 pipeline**

  - 新增 `QualityIssue` dataclass，字段为 `scene_id`、`code`、`message`。
  - 新增 `QualityCheckError`，保存 `issues` 并把错误信息合并为可读字符串。
  - 新增 `BasicQualityChecker`，默认 `min_width=256`、`min_height=256`、`require_public_url=True`。
  - `RenderPipeline.__init__()` 增加可选 `quality_checker`。
  - pipeline 在创建资产前调用 `check_render_result()` 和 `check_asset()`，失败时把当前 scene 标为 `FAILED`。
  - pipeline 在场景循环后调用 `check_job()`，捕获成功场景缺失资产。

  结果: 已完成。`BasicQualityChecker` 已覆盖空图、尺寸异常、非公开 URL 和成功场景缺失资产；pipeline 已在写入资产前执行质量检查，并把不合格场景标记为 `FAILED`。

- [x] **步骤 4: worker 启用质量检查**

  - `worker_tasks.build_quality_checker(settings)` 返回 `BasicQualityChecker()`。
  - `process_render_job()` 创建 `RenderPipeline` 时传入质量检查器。
  - 保持现有 mock worker 测试通过，因为 worker 使用 local storage 后资产 URL 为 `/local-storage` 公共 URL。

  结果: 已完成。worker 已默认启用 `BasicQualityChecker()`。

- [x] **步骤 5: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_render_quality.py tests/workers/test_mock_render_pipeline.py -v
  uv run ruff check app/domains/rendering/quality.py app/domains/rendering/pipeline.py app/workers/tasks.py tests/domains/test_render_quality.py tests/workers/test_mock_render_pipeline.py
  cd ../..
  git diff --check
  ```

  验证结果（2026-05-18）:

  - `uv run pytest tests/domains/test_render_quality.py tests/workers/test_mock_render_pipeline.py -v`: 通过，`16 passed`。
  - `uv run ruff check app/domains/rendering/quality.py app/domains/rendering/pipeline.py app/workers/tasks.py tests/domains/test_render_quality.py tests/workers/test_mock_render_pipeline.py`: 通过。
  - `git diff --check`: 通过。

- [x] **步骤 6: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260518-task-O9-质量检查最小闭环-implementation-plan.md`

  将 O9 标记为 `已完成`，并将 O10 标记为 `未开始（下一项）`。

  更新结果（2026-05-18）:

  - 主实施计划已记录 O9 完成状态和 O10 下一项状态。
  - 后 MVP 系统优化总计划已记录 O9 完成状态和验证结果。
  - 本任务级计划已记录所有步骤完成和验证结果。
