# 项目进度

> 更新日期：2026-06-19。本文档以代码仓库当前 `main` 实际落地为准；实施计划文档中的勾选状态可能滞后，不作为进度依据。

## 当前口径

本项目已形成微信小程序、FastAPI API、Celery worker、对象存储、Vue 管理端的本地验收闭环，并在 MVP 主链路之上完成了**供应链能力扩展 Phase 0–2**（IAM、物料域、报价/BOM/导出）、一轮**管理端 UI 重构**、**AI 渲染增强**（几何忠实渲染、彩平图布局预览、家具方案一致性），以及**运行时配置单一来源**收口。

运行时只保留酷家乐临时样本数据；除酷家乐真实 API 尚未接入外，微信登录、手机号授权、渲染队列、AI 渲染、对象存储和管理端认证均按真实依赖路径运行。

## 已完成范围

### MVP 主链路

- 小程序 C 端主流程：微信快捷登录、手机号授权、户型搜索与确认、2D/3D 户型结构查看、风格选择、户型布局确认、创建渲染任务、等待页、结果页、咨询提交。
- 后端主链路：用户身份、手机号绑定、每日额度、户型快照、结构快照、渲染任务状态机、Celery 入队、AI 渲染、对象存储、线索归档。
- MVP 管理端：账号密码登录、角色权限、审计记录、Dashboard、用户、线索、渲染任务、风格模板、免费额度、渲染策略、运营开关。

### 供应链能力扩展（Phase 0–2 已落地）

- **Phase 0 IAM 基础**：多租户身份、平台/租户登录分流、平台 token 显式绑定校验、认证 token 与权限、供应链认证 UI 外壳、租户角色管理 UI。
- **Phase 1 物料域**：物料品牌/分类/产品/SKU/价目表 模型与接口，管理端物料供应 UI。
- **Phase 2 报价域**：报价骨架、SU（标准单元）接入、报价 BOM 编辑 UI、物料映射与报价导出（Excel/PDF，经 `quote.export` Celery 任务异步生成并上传对象存储）。

### AI 渲染增强

- AI 渲染 mock 流（Phase A）与几何忠实渲染（Phase B）：透视、control map、房间维度提示词。
- 彩平图（户型布局）预览：后端着色服务、布局确认页、小程序 `floorplan-confirm` 接入；场景房间 ID 关联。
- 家具方案一致性：单一确定性、landmark 锚定的家具方案文本注入到彩平图与渲染两套提示词，使两视图一致（方案一）。

### 管理端与运行时配置

- 管理端 UI 重构：工作台风格、Dashboard 图表骨架、供应链与运营各视图统一。
- 运行时配置单一来源：AI 供应商、酷家乐、微信、万象等配置统一在管理端可视化维护；密钥 Fernet 加密落库、掩码展示、连通性测试；启动幂等种子捕获非默认 env 值；feature flag（如 `consult_lead_enabled`）。

### 环境与运行时收口

- 只维护 `local` 和 `production` 两类环境口径，本地启动默认使用 API 端口 `8001`。
- 已删除微信登录替身、手动手机号绑定、固定 admin token 兜底、AI 渲染替身、本地文件存储暴露、轻量渲染队列、小程序结果页静态兜底图，以及静态 HTML 原型（C 端以 `docs/product/prototypes/final-ui/` 设计稿为基准）。

## 当前保留项

- `apps/api/app/integrations/kujiale/mock.py`：酷家乐临时样本 adapter。
- `apps/api/app/integrations/kujiale/mock_meshes.json`：酷家乐临时样本 mesh 数据。

保留原因：酷家乐真实 API 还没有正式对接，小程序确认户型和渲染链路仍需要 `MockKujialeAdapter` 提供户型与 mesh 数据。真实 adapter 完成并通过小程序户型确认、3D 结构展示、渲染任务创建和管理端任务详情验收后，再删除上述两项。详见 [运行时替身清单](runbooks/runtime-substitutes.md)。

## 已知待办

1. **接入真实酷家乐 adapter**，替换当前临时样本数据源（核心阻塞，影响生产渲染真实户型）。
2. **管理端 Dashboard「渲染趋势」图后端数据缺失**：前端图表骨架已就绪并以 `daily_trend` 取数，但后端 `getAdminDashboardSummary()` 尚未返回该字段，趋势图当前恒显「暂无数据」、指标卡 sparkline 为空。需在 admin dashboard 响应中补 `daily_trend`（近 N 天成功/失败计数）并回填类型契约，去掉前端的 `as any` 兜底。
3. **生产环境准备**：密钥、对象存储、Redis、Celery worker、管理端账号配置，以及小程序真机验收和发布前检查。

## 最近验证

2026-06-19 在 `main` 实跑（部分）：

- `uv run pytest -q`（apps/api）：**737 passed**
- `npm run typecheck:admin`：通过
- `npm run check:openapi-drift`：通过

完整发布前验证的标准命令集另见 [本地开发 runbook](runbooks/local-development.md) 与 [MVP 验收指南](runbooks/mvp-acceptance-guide.md)，至少包括 `ruff check`、`validate:ui`、`lint:admin`、`build`、`typecheck:wechat`、`lint:wechat`、`scripts/start-local.sh --check`、`git diff --check`。

## 下一步

1. 接入真实酷家乐 adapter，替换当前临时样本数据源。
2. 补齐 Dashboard `daily_trend` 后端数据并打通趋势图。
3. 准备生产环境密钥、对象存储、Redis、Celery worker 和管理端账号配置。
4. 按发布清单执行小程序真机验收、管理端验收和生产发布前检查。
