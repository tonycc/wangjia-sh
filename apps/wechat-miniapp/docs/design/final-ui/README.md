# C 端小程序最终 UI 设计稿

本目录沉淀 C 端微信小程序高保真 UI 设计稿。页面清单以 `miniprogram/app.json`
注册表为准。

> 迁移状态（WX-REPO-001）：权威切换（任务 6）公告前，平台仓库 `wangjia-sh` 的
> `docs/product/prototypes/final-ui/` 仍是设计基线入口，本目录为迁移候选副本。
>
> 注意：当前 PNG 设计稿仅覆盖早期页面，不包含 floorplan-confirm、layout-confirm、
> render-space 等现行主链路页面，**仅作历史视觉风格参考**；交互流程与页面结构以
> 发布手册和当前页面代码为准。

## 当前基准

- 设计稿（历史视觉风格参考）: [wechat-miniapp-final-ui.png](wechat-miniapp-final-ui.png)

## 页面流程

```text
登录首页 -> 绑定手机号 -> 户型搜索（plan-search）-> 户型确认（floorplan-confirm）
-> 风格选择（style-select）-> 布局确认（layout-confirm）
-> 逐空间渲染（render-space，页内出图）-> 分享 -> 提交咨询 -> 咨询成功
```

渲染等待页（render-wait）与渲染结果页（render-result）已退出主流程，
仍服务任务中心恢复、任务详情与重新生成入口。

## 关键约束

- 平台仓库的静态 HTML 原型（`docs/product/prototypes/html/`）已不再维护。
- 小程序页面不得展示第三方户型库品牌名、Logo、密钥、接口路径、`AppKey`、`planId` 或技术状态文案。
- 页面落地时必须保持设计稿中的手机页面比例和图片比例，不得横向压缩或拉伸。
