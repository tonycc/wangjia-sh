# 任务 O6 本地存储静态访问统一 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** FastAPI 提供受控的本地对象存储访问路由，让 `LocalStorage` 返回的 URL 在开发态可直接被前端访问。

**Architecture:** 保持 `Storage` 抽象和 `LocalStorage` URL 生成方式不变，新增一个只服务 `object_storage_backend=local` 的 `/local-storage/{object_path:path}` 路由。路由使用现有 `normalize_storage_path()` 拒绝绝对路径和 `..`，并将文件解析限制在 `object_storage_local_root` 内；不存在、目录或非 local 后端均返回 404。

**Tech Stack:** FastAPI、Starlette `FileResponse`、pytest、LocalStorage。

**状态:** 已完成

---

## 1. 文件范围

- 新增: `apps/api/app/core/storage_router.py`
- 修改: `apps/api/app/main.py`
- 修改: `apps/api/tests/core/test_storage.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260518-task-O6-本地存储静态访问统一-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写本地文件访问红测**

  修改 `apps/api/tests/core/test_storage.py`，新增测试:

  ```python
  def test_local_storage_route_serves_files_from_configured_root(tmp_path) -> None:
      stored = LocalStorage(
          root=tmp_path,
          public_base_url="http://testserver/local-storage",
      ).put_bytes("renders/scene.jpg", "image/jpeg", b"fake-image")
      app.dependency_overrides[get_settings] = lambda: Settings(
          object_storage_backend="local",
          object_storage_local_root=str(tmp_path),
          object_storage_public_base_url="http://testserver/local-storage",
      )
      try:
          response = TestClient(app).get(stored.url.removeprefix("http://testserver"))
      finally:
          app.dependency_overrides.clear()

      assert response.status_code == 200
      assert response.content == b"fake-image"
      assert response.headers["content-type"] == "image/jpeg"
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/core/test_storage.py::test_local_storage_route_serves_files_from_configured_root -v
  ```

  预期: 先失败，因为 `/local-storage/...` 路由尚不存在。

  结果: 已完成。红测确认失败，`/local-storage/renders/scene.jpg` 返回 `404`。

- [x] **步骤 2: 写路径安全红测**

  修改 `apps/api/tests/core/test_storage.py`，新增测试:

  ```python
  def test_local_storage_route_rejects_missing_and_unsafe_paths(tmp_path) -> None:
      app.dependency_overrides[get_settings] = lambda: Settings(
          object_storage_backend="local",
          object_storage_local_root=str(tmp_path),
      )
      try:
          client = TestClient(app)
          missing_response = client.get("/local-storage/not-found.jpg")
          unsafe_response = client.get("/local-storage/../secret.txt")
      finally:
          app.dependency_overrides.clear()

      assert missing_response.status_code == 404
      assert unsafe_response.status_code == 404
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/core/test_storage.py::test_local_storage_route_rejects_missing_and_unsafe_paths -v
  ```

  预期: 先失败，因为路由尚不存在。

  结果: 已完成。缺失、不安全和非 local 场景当前均返回 `404`；该测试作为实现路由后的安全回归约束。

- [x] **步骤 3: 实现受控本地存储路由**

  新增 `apps/api/app/core/storage_router.py`:

  - `router = APIRouter(tags=["storage"])`
  - `GET /local-storage/{object_path:path}`
  - 非 local 后端返回 404。
  - 使用 `normalize_storage_path(object_path)` 校验路径。
  - 使用 `Path(settings.object_storage_local_root).resolve()` 作为根目录。
  - 解析目标路径后确认仍在根目录内。
  - 目标不存在或不是文件时返回 404。
  - 使用 `FileResponse(target)` 返回文件。

  修改 `apps/api/app/main.py` 引入并 include 该 router。

  结果: 已完成。已新增 `storage_router.py` 并接入 `create_app()`，目标测试已通过。

- [x] **步骤 4: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/core/test_storage.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/core/storage.py app/core/storage_local.py app/core/storage_router.py app/main.py tests/core/test_storage.py
  cd ../..
  git diff --check
  ```

  验证结果（2026-05-18）:

  - `uv run pytest tests/core/test_storage.py tests/api/test_openapi_contract.py -v`: 通过，`11 passed`。
  - `uv run ruff check app/core/storage.py app/core/storage_local.py app/core/storage_router.py app/main.py tests/core/test_storage.py`: 通过。
  - `git diff --check`: 通过。

- [x] **步骤 5: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260518-task-O6-本地存储静态访问统一-implementation-plan.md`

  将 O6 标记为 `已完成`，并将 O7 标记为 `未开始（下一项）`。

  更新结果（2026-05-18）:

  - 主实施计划已记录 O6 完成状态和 O7 下一项状态。
  - 后 MVP 系统优化总计划已记录 O6 完成状态和验证结果。
  - 本任务级计划已记录所有步骤完成和验证结果。
