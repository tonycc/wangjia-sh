# 设计效果页加载修复交付说明

日期：2026-09-10。对应小程序契约包：`@tonycc/api-client` 0.15.0。本次为用户授权的前后端加载缺陷修复，未改变渲染计费、额度或任务状态含义。

## 后端行为

布局确认后的首次预览原来重复逐房求解、构建 SceneSpec，历史恢复还需列表和多份详情请求。本次增加轻量版本读取、内容寻址的计算缓存和空间任务汇总，让小程序并行复核并复用已完成的工作。

- `GET /../development/api-integration/v1/structure-snapshots/{id}/layout-version`：验证快照归属，返回结构、编辑、布局及完整依赖版本，不运行布局求解器。
- 布局和预览兼容新增 `dependency_hash`；依赖包含用户、租户、快照、覆盖、模型版本/元数据、规则上下文和部署代码。预览可传 `expected_dependency_hash`，不一致时求解前返回 409。
- `preview_computation_cache`：保存求解结果或产物指针，不保存签名 URL、凭据。相同输入复用；不同输入分键，坏求解缓存可重建。进程锁配合 PostgreSQL 事务级 advisory lock 去除重复计算。
- 保存覆盖与对应求解缓存使用同一业务事务，失败同时回滚。普通读取使用独立缓存事务，不提交调用方业务写入；免费预览的嵌套求解共用缓存会话，缓存统一在事务结束时落盘，避免 SQLite 冷预览写锁冲突。
- `GET /../development/api-integration/v1/users/me/render-jobs/space-summary`：按当前用户、快照和风格返回每房最新场景，单独返回所有进行中任务 ID。即使旧活动任务被新终态覆盖，也不能绕过前端提交互斥。空场景历史和较旧房间不受原来 24 条列表上限影响。
- 原免费预览仍不创建 RenderJob、不扣额度、不调用 AI；产物完整性检查和签名 URL 输出维持现有规则。

## 验证与边界

实际仓库的布局/预览和相关 API 最终扩展回归：428 项通过、6 项既有餐组失败、1 项跳过；最终缓存事务调整的相关 43 项检查通过。独立 PostgreSQL 的 5 项缓存和迁移测试通过，包含四进程去重、失败回滚、迁移往返及重复升级。

新增真实 HTTP 断言通过普通家具、壁灯、吊柜、地毯、左右 L 沙发 6 类场景，验证冷预览、版本复核零求解、保存后读取/预览不重复求解、预览命中不重复编译、过期版本拒绝以及任务汇总。测试通过环境变量显式指定小程序仓库，生产代码未引入跨仓源码依赖。Redis、存储、队列为边界替身，未调用真实模型供应商。

已知基线失败：`test_dining_model_alternatives.py` 和 `test_dining_override_asset_readback.py` 合计 6 项失败，餐组 HTTP 场景在布局家具为空处失败；均在未修改的原仓库复现。本次保留这些失败，不将其计入通过结果。微信真机首帧、弱网和内存占用仍待实测。

OpenAPI 已从后端重新导出并生成类型；API-client、共享契约、管理端 typecheck 与契约漂移检查通过，后端 Ruff 通过。小程序 342 项单测及项目要求的检查通过。

复验命令（在 `apps/api` 下运行）：

```sh
uv run pytest tests/domains/scene_compiler tests/domains/floorplans tests/../development/api-integration/test_render_space_task_summary_routes.py tests/../development/api-integration/test_user_render_job_routes.py tests/../development/api-integration/test_render_job_routes.py tests/../development/api-integration/test_scene_compiler_routes.py tests/../development/api-integration/test_prepare_render_routes.py tests/db/test_preview_computation_cache_migration.py -q
SEM_LAYOUT_MINIAPP_ROOT=/绝对路径/wangjia-sh-app uv run pytest tests/integration/test_semantic_layout_cross_repo.py -q
uv run ruff check .
```

跨仓测试使用临时 SQLite 数据库和随机本机端口，默认跳过，必须显式指定小程序路径；上述第一、二条当前分别包含已说明的餐组基线失败。

## 部署与回退

先执行 `alembic upgrade head`，新增迁移 `260910_preview_compute_cache`（前序 `260909_wall_cabinet_rug`），再部署后端，最后发布消费 0.15.0 的小程序。旧客户端不需要新字段；新小程序在轻量/汇总接口 404 时兼容旧 API。

回退应用版本不会破坏业务数据；缓存是可重建派生数据。若需回退迁移，应先停止使用新缓存表的服务版本，再回退该迁移；只删除新增缓存表，不修改已有布局、渲染任务和产物。缓存按内容版本失效，当前未自动删除旧版本条目，容量维护应按环境数据量执行。

本记录覆盖本地代码与隔离测试，不代表已推送或部署到业务环境。
