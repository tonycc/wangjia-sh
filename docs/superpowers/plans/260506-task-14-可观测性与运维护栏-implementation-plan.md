# 任务 14 可观测性与运维护栏实施计划

> **给 agentic workers 的要求:** 必需子技能: 使用 `superpowers:executing-plans` 按步骤执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 添加 MVP 可观测性基础能力，让 API 请求和 worker 渲染阶段都带有追踪 ID、结构化日志和基础运行指标。

**架构:** `app/core/logging.py` 提供 trace context 和 JSON 结构化事件日志；`app/core/metrics.py` 提供进程内计数器和指标快照。FastAPI middleware 负责读取或生成 `X-Trace-Id`、写回响应头、记录 HTTP 请求日志和计数；worker 任务记录渲染任务开始、结束和失败事件。

**技术栈:** FastAPI middleware、Python logging、contextvars、pytest、TestClient。

---

## 影响范围

- 新增: `apps/api/app/core/logging.py`
- 新增: `apps/api/app/core/metrics.py`
- 新增: `apps/api/tests/core/test_trace_id.py`
- 修改: `apps/api/app/main.py`
- 修改: `apps/api/app/workers/tasks.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`

## 上下游影响

- 不修改业务 API request / response schema，除响应 header 增加 `X-Trace-Id`。
- 指标使用进程内 MVP 计数器，不引入 Prometheus 依赖。
- worker 日志只记录阶段事件和错误码，不记录密钥、手机号或外部原始响应。

## 执行步骤

- [x] **步骤 1: 编写 trace、日志和指标测试**

新增 `apps/api/tests/core/test_trace_id.py`，验证:

- 请求带 `X-Trace-Id` 时响应原样返回
- 请求不带 `X-Trace-Id` 时响应生成新的 UUID
- `GET /internal/metrics` 返回健康状态、uptime、HTTP 请求计数和 worker 计数
- `log_event` 输出 JSON，包含 `trace_id`、`render_job_id`、`user_id`、`event`、`duration_ms`、`error_code`
- worker 任务记录开始和结束事件，并带相同 `render_job_id`

- [x] **步骤 2: 实现结构化日志和 trace context**

创建 `apps/api/app/core/logging.py`，实现:

- `new_trace_id`
- `bind_trace_id`
- `reset_trace_id`
- `trace_context`
- `get_current_trace_id`
- `log_event`

- [x] **步骤 3: 实现基础指标模块**

创建 `apps/api/app/core/metrics.py`，实现 HTTP 请求计数、worker 任务计数、启动时间和 `get_metrics_snapshot`。

- [x] **步骤 4: 接入 FastAPI middleware 和指标接口**

修改 `apps/api/app/main.py`，添加 trace middleware、HTTP 请求结构化日志和 `GET /internal/metrics`。

- [x] **步骤 5: 接入 worker 阶段日志**

修改 `apps/api/app/workers/tasks.py`，记录 `worker.render_job.start`、`worker.render_job.finish` 和 `worker.render_job.failed`，并更新 worker 指标。

- [x] **步骤 6: 执行验证并更新主计划状态**

运行:

```sh
uv run pytest tests/core/test_trace_id.py
uv run pytest tests
uv run ruff check app tests
git diff --check
```

验证通过后，将主实施计划任务 14 状态改为 `已完成`，勾选主任务步骤 1-4，并同步勾选本任务级计划已完成步骤。已执行本步骤列出的全部验证命令，结果均返回 0。
