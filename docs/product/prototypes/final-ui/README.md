# C 端小程序最终 UI 设计稿

本目录沉淀当前已确认的 C 端微信小程序高保真 UI 设计稿，后续小程序开发以这里的设计稿和任务 16 实施计划为准。

## 当前基准

- 设计稿: [wechat-miniapp-final-ui.png](wechat-miniapp-final-ui.png)
- 对应任务: [260514-task-16-微信小程序高保真UI落地-implementation-plan.md](../../../superpowers/plans/260514-task-16-微信小程序高保真UI落地-implementation-plan.md)

## 页面流程

```text
登录首页 -> 绑定手机号 -> 选择户型 -> 选择风格 -> AI 渲染中 -> 渲染结果 -> 提交咨询
```

## 关键约束

- 不再维护 `docs/product/prototypes/html/` 静态 HTML 原型。
- 不再保留独立“确认户型”页面，确认动作合并到“选择户型”页底部按钮。
- 小程序页面不得展示第三方户型库品牌名、Logo、密钥、接口路径、`AppKey`、`planId` 或技术状态文案。
- 页面落地时必须保持设计稿中的手机页面比例和图片比例，不得横向压缩或拉伸。
