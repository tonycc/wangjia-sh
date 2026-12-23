# @tonycc/plan-editor-vue

户型编辑器的 Vue 组件，由仓库内的前端应用以源码方式引用，不对外发布。组件不发请求、不读路由，读取、保存和刷新家具目录都由使用方完成。

## 使用

使用方需要全局注册 Element Plus，并提供组件引用的 CSS 变量（`--color-*`、`--font-size-*`、`--radius-*` 等，管理端的取值见 `apps/admin-web/src/styles.css`）。

```vue
<PlanEditor
  :draft="draft"
  :title="title"
  :catalog="catalog"
  :revision="revision"
  :saving="saving"
  :message="message"
  block-invalid-save
  @save="save"
  @refresh-catalog="loadCatalog"
/>
```

- 不传 `title` 时显示方案名，用户可以直接修改
- 在组件外改动 `draft` 后把 `revision` 加 1，画布随之刷新
- `saveText` 修改保存按钮的文字；插槽 `leading`（工具栏最左侧）和 `status`（标题之后）用来放返回按钮和保存状态
- `message` 每次传新对象，相同文字也会重新显示
- `change` 在拖动过程中会连续触发，自动保存时请合并
- 收到 `refreshCatalog` 后重新获取目录并更新 `catalog`；10 秒内没有更新，3D 会先用通用模型

3D 中的颜色可用 `--plan-scene-highlight`（选中和放置）、`--plan-scene-outline`（选中框）、`--plan-scene-invalid`（不能放置）修改。

窗口宽度小于 768px 时，侧栏改为画布下方的抽屉；触屏上先点选再拖动，双指缩放。两者由组件自行处理，使用方不用设置。

只展示 3D 时，从 `@tonycc/plan-editor-vue/showcase` 引用 `PlanScene3D` 并加上 `showcase`：画布透明、不响应操作，也不自动重画，由使用方在 `ready` 事件中取得镜头和渲染器后控制。

## 校验

```sh
npm --workspace packages/plan-editor-vue run typecheck
npm --workspace packages/plan-editor-vue run test
```
