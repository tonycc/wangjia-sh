# 待处理问题清单

> 建立日期：2026-07-17。来源：基于 `main`（`2ab2dfe`）对「户型布局 → 效果图渲染」链路的重新梳理。
> 本文档跟踪已识别但未处理的代码级遗留问题，按优先级分组；每项注明现状、位置和建议方向。
> 修复某项后请同步更新本文档状态；里程碑级待办（酷家乐真实 adapter、Dashboard 趋势图、生产准备）见 [项目进度](project-progress.md) 的「已知待办」。

## 待处理（建议优先）

### 1. render-result「重新生成」与主流程不同构

- **现状**：主流程已改为 render-space 逐空间渲染（`structure_room_ids` + `room_cameras`），但 render-result 的「重新生成」仍创建旧式整户 job，且不带 `room_name_overrides`（用户改过的房间名丢失）。同时 UI 写死 `REGEN_COST = 2`，与后端每任务实际只扣 1 次额度不符。
- **位置**：`apps/wechat-miniapp/miniprogram/pages/render-result/index.ts:27`（`REGEN_COST`）、`index.ts:272-278`（`handleRegenerate`）
- **建议方向**：二选一——重新生成改走逐空间契约（带 overrides 与机位），与主流程同构；或下线该入口，引导用户回 render-space。额度文案同步修正。

### 2. 渲染重试 / 配额冲正无 HTTP 入口

- **现状**：`retry_failed_scene`（含 `scene_max_retries=3` 上限）与 `reverse_for_render_job`（按 `failure_origin` 归因收窄，user 责任不退）在 service 层有完整实现和测试，但全 `app/` 无任何路由调用。失败任务的用户扣费无法返还，运维侧也只能直接操作库。管理端仅有 `render_retry_enabled` 配置位（`admin/router.py:445-469`）。
- **位置**：`apps/api/app/domains/rendering/service.py`、`apps/api/app/domains/quotas/service.py:114-123`
- **建议方向**：管理端渲染任务详情加「重试场景 / 冲正额度」运维操作（挂 admin 路由）；或 C 端失败任务提供「重新渲染该空间」入口走 retry 路径。

### 3. 微信订阅消息未生效

- **现状**：三环境订阅消息 template id 均为空串，前端 `requestRenderDoneSubscription` 实际不发起 `wx.requestSubscribeMessage`；后端 worker 的发送逻辑同样依赖未开启的服务端配置。渲染进度完全靠 3s 轮询。
- **位置**：`apps/wechat-miniapp/miniprogram/config/env.ts:24,35,46`、`apps/wechat-miniapp/miniprogram/services/subscribe-message.ts`、`apps/api/app/workers/tasks.py:171-196`
- **建议方向**：二选一——申请订阅消息模板并配置三环境 template id + 服务端开关，打通渲染完成通知；或确认不要该能力后移除前后端死代码。

### 4. `validate:project` 在 main 上持续失败（工具页未登记）

- **现状**：`app.json` 注册了 `pages/model-spike`、`pages/model-orient` 两个开发/标定工具页，但 `validate-project-config.mjs` 的 `expectedPages`/`protectedPages` 硬编码清单未包含它们，导致 `npm run validate:project` 在干净 main 上即失败（2026-07-17 核实，与业务改动无关），发布前校验命令集因此不完整。
- **位置**：`apps/wechat-miniapp/scripts/validate-project-config.mjs:27-66`、`apps/wechat-miniapp/miniprogram/app.json`
- **建议方向**：二选一——两个工具页登记进校验清单（可单列 devPages 类别，不受受保护页约束）；或从 `app.json` 移除注册（需要标定时本地临时加回），保持发布包干净。倾向后者：spike 工具不应进生产包。

## 待处理（低优先 / 可择机清理）

### 5. 户型快照无去重，数据膨胀

- **现状**：`create_snapshots` 不做幂等去重，floorplan-confirm、layout-confirm、render-space 每次进入都会新建一份户型+结构快照行。同一 plan 多次往返会累积多份快照（渲染任务总是复用最新一份，功能正确，但产生数据垃圾；旧快照上的布局覆盖因绑定 snapshot_id 自然失效，属设计使然）。
- **位置**：`apps/api/app/domains/floorplans/service.py`（`create_snapshots`）
- **建议方向**：快照按 (tenant, user, plan_id) 幂等复用，或加定期清理任务回收无渲染任务引用的旧快照。

### 6. `furniture_plan.py` 已无生产调用方

- **现状**：landmark catalog 文本模块原服务于 AI 彩平图提示词；彩平图退役后全仓无生产调用方（渲染提示词已由 `furniture_layout.layout_to_prompt_text` 取代），仅剩 `tests/domains/test_furniture_plan.py` 引用，属事实死代码。
- **位置**：`apps/api/app/domains/rendering/furniture_plan.py`、`apps/api/tests/domains/test_furniture_plan.py`
- **建议方向**：删除模块与测试（参照彩平图下线做法）；如认为 landmark 规则未来可能复用，可保留但需在模块头注明现状。

### 7. layout-confirm「商品」面板为纯前端演示数据

- **现状**：商品分类与商品列表硬编码在页面内，选择只弹 toast，不进任何请求，不影响渲染结果。属产品占位，需产品决策去留。
- **位置**：`apps/wechat-miniapp/miniprogram/pages/layout-confirm/index.ts:653-698`
- **建议方向**：接入真实商品/供应链数据，或从工具栏移除入口。

## 已解决（存档）

| 问题 | 解决方式 | 日期 |
|---|---|---|
| AI 彩平图与渲染管线脱钩、每次进页真实推理出图 | 整体退役：后端端点/service/schemas 删除（`8befb71`），layout-confirm 改纯前端几何 2D + 3D 娃娃屋（`4582b67` → `88bfe0e`） | 2026-07-10 |
| layout-edit 独立编辑页与主流程割裂 | 页面删除，家具编辑并入 layout-confirm 原位拖拽 + 松手自动保存（`96d4559`） | 2026-07（main） |
