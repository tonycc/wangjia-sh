# 任务 O14 真实 AI 渲染端到端验收 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:test-driven-development and superpowers:verification-before-completion. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 使用当前已配置的 Token Plan 图片生成能力，跑通从 API 创建渲染任务、inline worker 调真实 AI 出图、控制图和场景图写入 local storage、用户/管理端查询结果的端到端验收闭环。

**Architecture:** 新增一个显式运行的本地验收脚本，不放进普通 pytest 默认集合，避免 CI 或日常测试误触发真实供应商费用。脚本使用 FastAPI `TestClient`、临时 SQLite、临时 local storage、mock 酷家乐户型、真实 Token Plan renderer 和 inline queue。脚本通过 API 登录、创建任务、查询任务、查询管理端任务和访问 local storage 静态路由验证结果。

**Tech Stack:** FastAPI TestClient、SQLAlchemy SQLite、local storage、Token Plan 图片 adapter、pytest/Ruff、Markdown。

**状态:** 已完成

---

## 1. 文件范围

- 新增: `apps/api/scripts/live_render_e2e_smoke.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 新增: `docs/superpowers/plans/260520-task-O14-真实AI渲染端到端验收-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 创建任务级计划并关联主计划**

  - 在主 MVP 实施计划和后 MVP 优化计划中新增 O14。
  - 标记 O14 为 `进行中`。
  - 关联本任务级实施计划。

  结果: 已完成。主 MVP 实施计划和后 MVP 优化计划均已新增 O14，并关联本任务级计划。

- [x] **步骤 2: 新增显式 live smoke 脚本**

  - 脚本检查 `AI_INTERIOR_OPENAI_API_KEY` 是否可读取。
  - 使用临时 SQLite 和临时 local storage。
  - 通过 `/api/v1/auth/mock-wechat-login` 获取 session。
  - 通过 `/api/v1/render-jobs` 创建任务，使用 inline queue 触发真实渲染。
  - 通过用户详情接口和管理端列表接口复核任务状态。
  - 验证两张场景资产、三张控制图资产存在且可访问。
  - 输出脱敏 JSON 摘要，不输出密钥。

  结果: 已完成。新增 `apps/api/scripts/live_render_e2e_smoke.py`，脚本不输出密钥，普通 pytest 不会自动触发真实供应商调用。

- [x] **步骤 3: 执行真实端到端验收**

  执行:

  ```sh
  cd apps/api
  uv run python scripts/live_render_e2e_smoke.py
  ```

  成功口径:

  - render job 状态为 `SUCCEEDED`。
  - `completed_scene_count == 2`。
  - 每个 scene 有资产，资产尺寸为 `1024x1024`。
  - local storage 中至少存在 2 张 scene 图片和 3 张 control map。
  - 用户详情接口和管理端列表接口均可查询到该任务。

  验证结果（2026-05-20）:

  - `job_id`: `53a0a8cb-7c47-4951-92b8-09039da9c1e4`
  - `status`: `SUCCEEDED`
  - `completed_scene_count`: `2`
  - `failed_scene_count`: `0`
  - `scene_asset_count`: `2`
  - `control_map_count`: `3`
  - `scene_dimensions`: `1024x1024`
  - `scene_file_sizes`: `1247978`, `1225006`
  - `control_map_file_sizes`: `2059`, `2786`, `2050`
  - `storage_root`: `/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o14-live-smoke-d1ksnu4_`
  - `admin_visible`: `true`

- [x] **步骤 4: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run ruff check scripts/live_render_e2e_smoke.py
  cd ../..
  git diff --check
  ```

  结果: 已完成。Ruff、脚本编译检查和 `git diff --check` 均已通过。

- [x] **步骤 5: 更新计划状态**

  - 验证通过后将 O14 更新为 `已完成`。
  - 在主 MVP 实施计划和后 MVP 优化计划中记录验收摘要。

  结果: 已完成。主 MVP 实施计划、后 MVP 优化计划和本任务级计划均已同步 O14 完成状态。

## 3. 交付说明

- 已交付显式真实端到端验收脚本 `apps/api/scripts/live_render_e2e_smoke.py`。
- 已完成一次真实 Token Plan 端到端验收，覆盖 API 登录、创建渲染任务、inline worker 真实出图、local storage 资产落盘、用户详情查询和管理端列表查询。
- 脚本输出只包含验收摘要，不输出密钥或敏感配置。
