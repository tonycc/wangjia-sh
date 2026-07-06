# 任务级实施计划：OPT1-8 render-job 服务接入真实酷家乐适配器

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——全量 776 tests passed + ruff 干净
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：优化方案 §2 问题 #8（rendering/admin/worker 三处硬编码 `MockKujialeAdapter()`，render-job 兜底建快照在生产必然走 mock——冷 plan_id 要么 KeyError 要么拿到假结构数据）

## 现状事实（已核对代码）

- **三处硬编码 mock**：`rendering/router.py:40`（get_render_job_service）、`admin/router.py:68`（_get_render_service）、`workers/tasks.py:163`（expire_stale_render_jobs）。
- **一处正确实现**：`floorplans/router.py:42-55` 的 `get_kujiale_adapter` 按 `get_effective_config(db).kujiale_mode` 分流 mock/real，real 缺密钥抛 HTTPException 503、未知模式 501——这是要抽取的构建逻辑，但 HTTPException 是 FastAPI 语义，不能进 worker。
- **runtime config 管理完整 kujiale 组**（runtime_config.py:32-37）：mode + app_key/app_secret（secret 加密存储）+ appuid，`RealKujialeAdapter.from_settings(cfg)` 直接吃 `get_effective_config` 的合并结果——floorplans 路由已在用此模式。
- **admin PATCH 的 `kujiale_mode: str | None` 未校验**（admin/schemas.py:67）——任意字符串可存入 AdminConfig，未知模式是真实可能。
- **adapter 的真实使用面很窄**：RenderJobService 只在 `_resolve_snapshots` 无可复用快照时调 `create_snapshots`（冷 plan_id 兜底路径）；list/get/retry 及 expire/reclaim beat 从不触碰 adapter。`RealKujialeAdapter.__init__` 会建 httpx.Client。
- **KujialeAdapter 是 6 方法 Protocol**（base.py）：search_floorplans/get_floorplan/get_structure_mesh/list_areas/search_communities/create_design；仓库跑 ruff + pytest，无 mypy——`__getattr__` 委托可行。
- 测试基线：`tests/integrations/test_ai_render_factory.py` 是工厂测试的现成范式；`get_kujiale_adapter` 的 503/501 分支目前**无测试覆盖**；无任何测试断言这三处 service 的 adapter 类型（全文 grep 无 `get_kujiale_adapter` 引用于 tests）。

## 设计定案

### A. 共享工厂 `app/integrations/kujiale/factory.py`（新增，镜像 ai_render/factory.py 惯例）

- `KujialeConfigurationError(Exception)`，带 `reason: str`（`missing_credentials` | `unsupported_mode`）——纯域错误，不 import FastAPI。
- `build_kujiale_adapter(cfg) -> KujialeAdapter`：mock → `MockKujialeAdapter()`；real → 校验 app_key/app_secret 后 `RealKujialeAdapter.from_settings(cfg)`；其他 → `unsupported_mode`。cfg 为 `get_effective_config` 结果（Settings 形状）。
- `LazyKujialeAdapter`：包一个 `Callable[[], KujialeAdapter]`，首次属性访问（`__getattr__`）才构建并缓存、之后复用；显式 `close()` 覆写——未构建时 no-op（避免"为了 close 反而构建出 httpx.Client"）、已构建则委托。

### B. 懒构建是三处替换的关键（而非直接搬 eager 工厂）

三处硬编码点的 adapter 只在冷 plan_id 兜底时被真正调用；若 eager 构建：
- real 模式缺密钥时，**所有** render 端点（list/get/retry）与 expire beat 都会在依赖构建期炸掉——错配的爆炸半径远超实际使用面；
- 配置正确时也为不需要 adapter 的请求白建 httpx.Client。

定案：三处统一为 `cfg = get_effective_config(db)` → `LazyKujialeAdapter(lambda: build_kujiale_adapter(cfg))`（cfg 先解析再入闭包，不捕获 session）。错配只在真正触发 kujiale 调用的路径上暴露。

### C. 各站点接线

- **floorplans/router `get_kujiale_adapter`**：改为薄包装——`build_kujiale_adapter(get_effective_config(db))`，捕获 `KujialeConfigurationError` 映射 `missing_credentials` → 503"酷家乐服务未配置"、`unsupported_mode` → 501。**保持 eager**（搜索/快照端点必然用 adapter，快速失败正确）。对外行为不变。
- **rendering/router `get_render_job_service`**：lazy 替换；create 端点补 `KujialeConfigurationError` → 503 处理（**行为变化记录**：real 模式错配下冷 plan_id 创建从"静默走 mock 拿假数据"变为 503 显式报错——这正是本任务修的 bug；配置正常的 real 模式则真正调通真实 API）。
- **admin/router `_get_render_service`**：lazy 替换，无需错误映射（dashboard/列表/详情不触 adapter）。
- **workers/tasks `expire_stale_render_jobs`**：lazy 替换——beat 任务在任何 kujiale 错配下照常运行（expire/reclaim 不触 adapter，lazy 永不构建）。
- **admin/schemas `kujiale_mode`**：`str | None` → `Literal["mock", "real"] | None`（422 挡住未知模式入口；工厂仍防御存量脏数据/直改 DB）。

### D. 范围定级

- 只抽 **adapter 工厂**，不抽整个 FloorPlanService/RenderJobService 构建器（三处的 QuotaService/queue 组装重复是另一回事，stage plan 未列，不扩散）。
- worker 处 FloorPlanService 不传 storage 的既有差异保持原样（expire 不建快照，无行为影响；发现记录在案）。
- RealKujialeAdapter 的 httpx.Client 无 close 生命周期是全站点既有缺口（floorplans 路由同样每请求新建不关），不在本任务修；LazyKujialeAdapter 的 close() 语义已为将来接入留好。

## 涉及文件

- 新增 `app/integrations/kujiale/factory.py`（错误类型 + eager 工厂 + lazy 包装）
- `app/domains/floorplans/router.py`（get_kujiale_adapter 改薄包装）
- `app/domains/rendering/router.py`（lazy 替换 + create 端点 503 映射）
- `app/domains/admin/router.py`（lazy 替换）、`app/domains/admin/schemas.py`（Literal 校验）
- `app/workers/tasks.py`（lazy 替换）
- 测试：新增 `tests/integrations/test_kujiale_factory.py`；`tests/domains/`（floorplans 依赖 503/501、rendering 依赖 lazy 断言）；`tests/workers/test_render_pipeline.py`（错配下 expire beat 不炸）

## 开发步骤

- [x] 1. factory.py + 单测（7 个）：mock → Mock 实例；real+密钥 → Real 实例（from_settings 接线）；real 缺密钥 → error(missing_credentials)；未知模式 → error(unsupported_mode)；lazy——构建计数 0 直到首次方法调用、构建一次后复用、未构建 close() no-op 不触发构建、已构建 close() 委托。
- [x] 2. floorplans 路由薄包装 + 补依赖测试：mock 配置 → MockKujialeAdapter；real 缺密钥 → HTTPException 503；未知模式 → 501（monkeypatch get_effective_config 直接测映射,比 AdminConfig 脏值 + 缓存更确定）。行为与现状逐条对齐。
- [x] 3. 三处 lazy 替换 + rendering create 端点 503 映射；用例：`get_render_job_service` 返回的 floorplan_service.adapter 为 LazyKujialeAdapter（real 缺密钥下依赖构建不抛）；expire_stale_render_jobs 在 real 缺密钥配置下正常跑完（lazy 保护 beat）。
- [x] 4. admin schema Literal + 用例（PATCH 未知模式 → 422；合法模式 → 200）。
- [x] 5. 全量 776 passed + ruff 干净。

## 验证方式

```sh
cd apps/api && uv run pytest tests/integrations/test_kujiale_factory.py tests/domains/ tests/workers/test_render_pipeline.py -q
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 4（外部集成）：核心目标——render-job 兜底建快照的隐式 mock 耦合消除；real 模式凭 runtime config（含加密密钥）构建，与 floorplans 域同源同工厂；错配从静默假数据变为显式 503。✓
- 维度 3（状态机与并发）：expire beat 在任何 kujiale 错配下不受影响（lazy 永不构建）——beat 韧性不因本次接线倒退。✓
- 维度 5（API 与前端）：floorplans 依赖对外行为逐条保持（503/501）；rendering create 新增 503 分支已记录（此前该场景返回的是 mock 假数据或 500 KeyError，无正确性可保）；admin PATCH 未知模式 422 为收紧性变化。✓
- 维度 7（阶段依赖）：OPT2-x 若引入更多 kujiale 调用点（如结构刷新），统一走本工厂；FloorPlanService 构建器级去重留待有第四个复制点时再议（YAGNI，记录在案）。✓
- 维度 9（一致性）：与阶段计划 OPT1-8 条目逐句对齐（"复用/抽取 get_kujiale_adapter 的构建逻辑到共享工厂"）；lazy 包装为本计划新增决策，理由（使用面窄 + beat 韧性 + 爆炸半径）已记录。✓
- 维度 1/2/6/8：不涉计费、无 schema/migration（admin 请求模型校验非存储变更）、不涉评测；密钥仍走 secret_crypto 解密路径不落日志。N/A
