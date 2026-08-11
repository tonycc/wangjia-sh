# C 端小程序最终 UI 设计稿

本目录沉淀 C 端微信小程序高保真 UI 设计稿。页面清单以小程序独立仓库
`wangjia-sh-app` 的 `miniprogram/app.json` 注册表为准。

> 注意：当前 PNG 设计稿仅覆盖早期页面（选择户型、选择风格、AI 渲染中、渲染结果等），
> 不包含户型确认（floorplan-confirm）、布局确认（layout-confirm）、逐空间渲染
> （render-space）等现行主链路页面，**仅作历史视觉风格参考**；交互流程与页面结构以
> 发布手册和当前页面代码为准，后续设计更新需替换或补充设计稿。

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

- 不再维护 `docs/product/prototypes/html/` 静态 HTML 原型。
- 小程序页面不得展示第三方户型库品牌名、Logo、密钥、接口路径、`AppKey`、`planId` 或技术状态文案。
- 页面落地时必须保持设计稿中的手机页面比例和图片比例，不得横向压缩或拉伸。
