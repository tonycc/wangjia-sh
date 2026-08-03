# 待处理问题清单

> 建立日期：2026-07-17。来源：基于 `main`（`2ab2dfe`）对「户型布局 → 效果图渲染」链路的重新梳理。
> 本文档跟踪已识别但未处理的代码级遗留问题，按优先级分组；每项注明现状、位置和建议方向。
> 修复某项后请同步更新本文档状态；里程碑级待办（酷家乐真实 adapter、Dashboard 趋势图、生产准备）见 [项目进度](project-progress.md) 的「已知待办」。

## 待处理（建议优先）

### 2. 微信订阅消息未生效

- **现状**：三环境订阅消息 template id 均为空串，前端 `requestRenderDoneSubscription` 实际不发起 `wx.requestSubscribeMessage`；后端 worker 的发送逻辑同样依赖未开启的服务端配置。渲染进度完全靠 3s 轮询。
- **位置**：`apps/wechat-miniapp/miniprogram/config/env.ts:24,35,46`、`apps/wechat-miniapp/miniprogram/services/subscribe-message.ts`、`apps/api/app/workers/tasks.py:171-196`
- **建议方向**：二选一——申请订阅消息模板并配置三环境 template id + 服务端开关，打通渲染完成通知；或确认不要该能力后移除前后端死代码。
