# 待处理问题清单

> 建立日期：2026-07-17。来源：基于 `main`（`2ab2dfe`）对「户型布局 → 效果图渲染」链路的重新梳理。
> 本文档跟踪已识别但未处理的代码级遗留问题，按优先级分组；每项注明现状、位置和建议方向。
> 修复某项后请同步更新本文档状态；里程碑级待办（酷家乐真实 adapter、Dashboard 趋势图、生产准备）见 [项目进度](project-progress.md) 的「已知待办」。

## 待处理（建议优先）

### 2. 微信订阅消息未生效

- **现状**：三环境订阅消息 template id 均为空串，前端 `requestRenderDoneSubscription` 实际不发起 `wx.requestSubscribeMessage`；后端 worker 的发送逻辑同样依赖未开启的服务端配置。渲染进度完全靠 3s 轮询。
- **位置**：`apps/wechat-miniapp/miniprogram/config/env.ts:24,35,46`、`apps/wechat-miniapp/miniprogram/services/subscribe-message.ts`、`apps/api/app/workers/tasks.py:171-196`
- **建议方向**：二选一——申请订阅消息模板并配置三环境 template id + 服务端开关，打通渲染完成通知；或确认不要该能力后移除前后端死代码。

## 已解决（存档）

| 问题 | 解决方式 | 日期 |
|---|---|---|
| layout-confirm「商品」面板为纯前端演示数据 | 移除工具栏入口、演示面板、硬编码商品数据及配套样式；真实供应链商品能力不纳入当前渲染主链路 | 2026-07-18 |
| 文字版 `furniture_plan.py` 退役但仍承载几何布局目录 | 将生产使用的家具目录与房间归一化内聚到 `furniture_layout.py`，删除文字生成器及其专属测试 | 2026-07-18 |
| 户型快照无去重，同一 plan 多次往返持续创建重复行 | 创建前锁定酷家乐 plan；最新户型元数据与结构内容完全一致时幂等复用，仅结构变化时创建新版本 | 2026-07-18 |
| `validate:project` 因开发/标定工具页未纳入发布清单而失败 | 从生产 `app.json` 注销 `model-spike`、`model-orient`，保留工具源码供本地临时注册使用 | 2026-07-18 |
| 渲染预览快照与出图快照脱节；`room_name_overrides` 未进 create | create 绑定 `structure_snapshot_id`；render-space 复用 URL 快照 + GET structure；create 传房间名覆盖 | 2026-07-18 |
| 渲染重试 / 配额冲正无 HTTP 入口 | C 端：`POST .../scenes/{id}/retry`、`POST .../quota-reversal`；失败同机位优先 retry，否则冲正后新建 | 2026-07-18 |
| AI 彩平图与渲染管线脱钩、每次进页真实推理出图 | 整体退役：后端端点/service/schemas 删除（`8befb71`），layout-confirm 改纯前端几何 2D + 3D 娃娃屋（`4582b67` → `88bfe0e`） | 2026-07-10 |
| layout-edit 独立编辑页与主流程割裂 | 页面删除，家具编辑并入 layout-confirm 原位拖拽 + 松手自动保存（`96d4559`） | 2026-07（main） |
| render-result「重新生成」与主流程不同构（丢房间名覆盖、无 room_cameras、`REGEN_COST=2` 文案不符） | 重新生成改为恢复户型/风格上下文后导航 render-space（复用该任务 structure_snapshot），不再创建整户旧式任务；删除 `REGEN_COST` 及死样式 | 2026-07-17 |
| 效果图视角：偏航无界限，落点转出房间后后端静默回退启发式机位（预览≠出图） | `structure-viewer-3d` 新增 `interior-polygon` 属性与偏航钳制（落点旋转后不出房，越界二分回收），render-space 传入房间世界多边形 | 2026-07-17 |
| 效果图视角：微调后缩略图仍显示预设快照 | 微调松手后按当前机位重截选中缩略图（`refreshActiveThumb`） | 2026-07-17 |
| 效果图视角：机位为页面实例状态，重进丢失 | 机位按 plan 持久化到 wx.Storage，读取时按后端口径（eye/target 在房内、间距 ≥300mm）校验 | 2026-07-17 |
| 效果图视角：机位预设为空时静默退化为后端启发式 | 大图区显式提示「将以默认机位出图(预览仅供参考)」 | 2026-07-17 |
