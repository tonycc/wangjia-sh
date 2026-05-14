# 任务 13 存储抽象实施计划

> **给 agentic workers 的要求:** 必需子技能: 使用 `superpowers:executing-plans` 按步骤执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 添加对象存储抽象，并让酷家乐快照和模拟渲染产物通过统一存储接口落盘或上传。

**架构:** `app/core/storage.py` 定义 `Storage` 协议、`StorageObject` 和工厂函数；`storage_local.py` 实现本地文件存储；`storage_s3.py` 实现 S3 兼容客户端封装。领域服务只依赖 `Storage` 协议，默认本地存储目录使用 `/private/tmp/ai-interior-storage`，避免把运行产物写进仓库。

**技术栈:** Python 3.12、Pydantic Settings、SQLAlchemy、pytest、可选 boto3 S3 客户端。

---

## 影响范围

- 新增: `apps/api/app/core/storage.py`
- 新增: `apps/api/app/core/storage_local.py`
- 新增: `apps/api/app/core/storage_s3.py`
- 新增: `apps/api/tests/core/test_storage.py`
- 修改: `apps/api/app/core/config.py`
- 修改: `apps/api/app/domains/floorplans/router.py`
- 修改: `apps/api/app/domains/floorplans/service.py`
- 修改: `apps/api/app/domains/rendering/router.py`
- 修改: `apps/api/app/domains/rendering/pipeline.py`
- 修改: `apps/api/app/workers/tasks.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`

## 上下游影响

- 上游依赖任务 4 的酷家乐快照模型和任务 8 的模拟渲染流水线。
- 不修改数据库结构；继续复用 `raw_snapshot_url` 和 `render_assets.image_url` 字段。
- 不强制引入 boto3 依赖；`S3Storage` 支持注入 S3 client，未注入时才尝试动态导入 boto3，缺失时抛出明确错误。
- 现有未注入存储的领域测试保持 mock URL 行为，路由和 worker 使用配置工厂获得默认本地存储。

## 执行步骤

- [x] **步骤 1: 编写存储抽象测试**

新增 `apps/api/tests/core/test_storage.py`，覆盖:

- 本地 `put_json`、`put_bytes`、`signed_url`
- 本地存储拒绝绝对路径和 `..` 路径
- S3 适配器调用 `put_object` 和 `generate_presigned_url`
- `build_storage` 根据 settings 返回本地或 S3 存储
- `FloorPlanService` 通过存储保存酷家乐 raw 和 mesh JSON
- `RenderPipeline` 通过存储保存模拟渲染产物，并把 asset URL 指向存储对象

- [x] **步骤 2: 实现 core 存储接口与本地存储**

创建 `storage.py` 和 `storage_local.py`，实现:

- `put_json(path, data) -> StorageObject`
- `put_bytes(path, content_type, data) -> StorageObject`
- `signed_url(path, expires_seconds) -> str`
- 路径规范化和路径穿越防护

- [x] **步骤 3: 实现 S3 兼容存储和配置**

创建 `storage_s3.py`，并在 `Settings` 中补充:

- `object_storage_backend`
- `object_storage_local_root`
- `object_storage_public_base_url`
- `object_storage_endpoint_url`
- `object_storage_region`
- `object_storage_access_key_id`
- `object_storage_secret_access_key`

- [x] **步骤 4: 串联快照和渲染资产**

修改 `FloorPlanService` 和 `RenderPipeline` 支持可选 `Storage`。路由和 worker 通过 `build_storage(settings)` 注入默认存储；未注入时保留现有 mock URL 行为。

- [x] **步骤 5: 执行验证并更新主计划状态**

运行:

```sh
uv run pytest tests/core/test_storage.py
uv run pytest tests
uv run ruff check app tests
git diff --check
```

验证通过后，将主实施计划任务 13 状态改为 `已完成`，勾选主任务步骤 1-4，并同步勾选本任务级计划已完成步骤。已执行本步骤列出的全部验证命令，结果均返回 0。
