# 效果图页面用户自主相机设计

状态: 当前已实施方案

## 1. 方案定位

效果图页面使用唯一的 3D 空间预览。用户在目标空间中移动和旋转相机，确认当前画面后
提交完整相机参数。系统不再生成“最佳视角”、不展示视角缩略图，也不保留 2D 机位选择
页面或双轨开关。

该页面的职责是冻结用户真实看到的构图。户型结构、家具布局、控制图和最终 AI 请求必须
消费同一份相机合同，避免预览与出图使用不同机位。

## 2. 当前交互

- 页面加载目标空间的 3D 结构和家具布局。
- 初始相机只用于进入空间，不参与自动评分，也不代表系统推荐。
- 用户可前后左右移动并水平旋转。
- 移动过程中实时限制越墙、进入家具、无效视线和不合法高度。
- 用户点击生成时，提交当前相机的平面位置、朝向、眼高、注视高度和水平 FOV。
- 页面不显示“系统最佳视角”、预设机位缩略图或 2D 视野扇形。

## 3. 相机合同

每个选中空间必须提交一份完整相机，至少包含：

- `eye_x_mm`、`eye_y_mm`
- `target_x_mm`、`target_y_mm`
- `eye_height_mm`
- `target_height_mm`
- `fov_horizontal_deg`

服务端固定 near/far、目标画幅和 resize recipe。客户端不能覆盖这些生产参数。

服务端在扣额度和入队前执行最终校验：

- eye 和 target 必须是有限数值并位于目标房间内。
- eye 到 target 的平面距离不得小于 300mm。
- 完整视线不得穿出凹多边形房间。
- eye 不得位于家具或结构障碍物内。
- `eye_height_mm` 范围为 1200–2300mm。
- `target_height_mm` 范围为 300–1800mm，且不得高于 eye。
- `fov_horizontal_deg` 范围为 50–74°。

任何非法相机直接返回 422，不生成替代机位、不扣额度。

## 4. 冻结与渲染

- 新任务逐空间冻结 `CameraViewportContractV2`。
- SceneSpec、whitebox、semantic、instance、可见门窗集合和 Prompt 使用同一冻结相机。
- 控制图与供应商输出使用合同声明的同一宽高比，不允许供应商默认方图覆盖。
- 任务详情展示冻结相机和相机 hash，便于对账预览、控制图和最终结果。
- 缺少相机、相机合同不一致或当前 worker 不支持冻结版本时，在供应商调用前失败。

## 5. 已退出内容

以下内容不属于当前方案，不保留运行入口：

- 2D 户型平面机位选择页。
- `render-space-plan` 页面。
- `render_space_plan_enabled` 双轨开关。
- 系统最佳视角生成、评分原因和评分指标。
- 视角缩略图与本地多机位缓存。
- 缺少相机时由后端静默派生机位。

历史设计和实施过程通过 Git 历史追溯，不作为当前开发入口。

## 6. 当前代码入口

- 小程序页面：`apps/wechat-miniapp/miniprogram/pages/render-space/`
- 3D 预览组件：`apps/wechat-miniapp/miniprogram/components/structure-viewer-3d/`
- 相机导航：`apps/wechat-miniapp/miniprogram/lib/floorplan/camera-navigation.ts`
- 后端请求：`apps/../development/api-integration/app/domains/rendering/schemas.py`
- 相机合同：`apps/../development/api-integration/app/domains/rendering/viewport_contract.py`
- 建单与冻结：`apps/../development/api-integration/app/domains/rendering/service.py`、`apps/../development/api-integration/app/domains/scenes/freezing.py`
- 控制输入校验：`apps/../development/api-integration/app/domains/rendering/preflight.py`

## 7. 验收要求

- 小程序只存在一个效果图视角入口。
- 页面不出现系统最佳视角、视角预设或 2D 机位选择文案。
- 非法移动在前端被限制，非法提交在后端被拒绝。
- 冻结 SceneSpec 中的完整相机与用户提交逐项一致。
- 三类控制图与预览使用同一相机和画幅。
- OpenAPI、后端测试、小程序测试、类型检查和 UI 契约验证通过。
