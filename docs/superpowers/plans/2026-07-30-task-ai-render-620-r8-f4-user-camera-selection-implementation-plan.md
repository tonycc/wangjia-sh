# AI-RENDER-620 R8-F4：用户自主选择渲染视角实施计划

状态: 已完成

任务编号：AI-RENDER-620-R8-F4

上级计划：[AI-RENDER-620 R8：真实流程端到端实测实施计划](2026-07-30-task-ai-render-620-r8-real-e2e-validation-implementation-plan.md)

## 1. 任务目标

将新渲染任务从“系统生成最佳视角”干净切换为“用户在3D空间中移动/旋转后提交当前
完整相机”。效果页不再展示视角缩略图或系统最佳视角文案；后端不再为户型布局和新任务
生成、评分或替换视角。

用户提交的相机必须在扣额度和入队前通过房间边界、视线、家具/结构净空、眼高、注视高度
和FOV校验，并以完整 CameraViewport 冻结。whitebox、semantic、instance、Prompt相关
可见性和主模型输入继续消费同一冻结相机。

本项目仍处于开发环境，本任务采用干净切换：不兼容旧视角任务、旧客户端和旧
ControlBundle相机重推方式。联调前可清空历史 RenderJob、SceneSpec、RenderAsset及
对应开发对象存储资产，代码中不得为历史视角数据保留双分支。

## 2. 影响模块

- 后端渲染请求与冻结：
  - `apps/api/app/domains/rendering/schemas.py`
  - `apps/api/app/domains/rendering/service.py`
  - `apps/api/app/domains/scenes/freezing.py`
  - `apps/api/app/domains/scenes/builder.py`
  - `apps/api/app/domains/rendering/viewport_contract.py`
  - `apps/api/app/domains/rendering/preflight.py`
- 删除系统视角生成：
  - `apps/api/app/domains/rendering/camera_composition.py`
  - `apps/api/app/domains/floorplans/service.py`
  - `apps/api/app/domains/floorplans/schemas.py`
  - 对应后端测试。
- 小程序自主选视角：
  - `apps/wechat-miniapp/miniprogram/pages/render-space/`
  - `apps/wechat-miniapp/miniprogram/components/structure-viewer-3d/`
  - `apps/wechat-miniapp/miniprogram/lib/render-space/`
  - `apps/wechat-miniapp/miniprogram/lib/floorplan/camera-navigation.ts`
  - `apps/wechat-miniapp/miniprogram/lib/floorplan/viewport-contract.ts`
  - 对应小程序测试和UI契约校验。
- 退役旧2D视角选版：
  - 删除 `apps/wechat-miniapp/miniprogram/pages/render-space-plan/`。
  - 删除 `render_space_plan_enabled` 后端、管理端和小程序双轨开关。
  - 所有效果图入口直接进入唯一的3D用户选视角页。
- API契约生成：
  - 后端OpenAPI导出。
  - `packages/api-client`重新生成。
  - 契约漂移检查和受影响前端typecheck。
- 计划与交付记录：
  - 本计划。
  - 上级R8计划。

## 3. 实施步骤

- [x] 审计系统视角生成、用户微调、请求归一化、SceneSpec冻结和旧任务回放路径。
- [x] 将 `RoomCameraOverride` 升级为完整用户相机输入；新任务逐房强制提交相机，
  在扣额度前完成几何与数值硬校验。
- [x] 将 CameraViewport 构建改为只冻结用户相机；SceneSpec presentation 使用同一
  eye/target height/FOV，不再从平面坐标重新推导；删除旧视角回放分支。
- [x] 从户型布局响应删除系统视角、评分原因和评分指标，删除后端
  `camera_composition` 及其新任务调用和测试。
- [x] 小程序删除系统最佳视角缩略图、文案和 `roomCameraPresets` 生成链；保留一个
  不参与评分的导航起始相机。
- [x] 删除旧 `render-space-plan` 页面和 `render_space_plan_enabled` 双轨配置，
  所有效果图入口统一进入用户自主选视角页。
- [x] 在3D效果页增加前后左右移动和水平旋转，移动过程实时按房间、视线和障碍物
  校验；渲染按钮提交当前完整相机。
- [x] 提供开发环境历史渲染数据清理脚本，目标和执行范围必须显式且不触碰用户、户型、
  风格模板等非渲染数据。
- [x] 更新OpenAPI与生成客户端，运行后端、小程序、契约和UI验证。
- [x] 更新本计划及R8上级计划的真实状态，记录未提交、未部署和未调用供应商的边界。

## 4. 契约与兼容策略

- 所有渲染任务为干净切换：选中的每个 `structure_room_id` 必须存在一份完整
  `room_cameras` 输入；缺失或非法直接返回422，不生成系统替代视角、不扣额度。
- `RoomCameraOverride` 沿用当前平面字段并新增：
  - `eye_height_mm`
  - `target_height_mm`
  - `fov_horizontal_deg`
- 服务端固定 near/far、画幅和resize recipe，客户端不能覆盖。
- 户型布局接口不再返回 `camera_viewport`、`camera_selection_reason_code`、
  `camera_composition_version`、`camera_composition_metrics`。
- 删除旧control renderer相机重推和“无viewport时派生相机”逻辑；数据库中遗留旧任务
  不保证可读、可重试或可执行，联调前通过显式脚本清理。
- 删除旧2D机位预设页及其运营开关，不保留可重新启用旧视角方案的隐藏入口。

## 5. 安全规则

- eye和target必须是有限数值并位于目标房间内。
- eye→target平面距离不得小于300mm，完整视线不得穿出凹多边形房间。
- eye不得落入家具或结构障碍物，保持现有净空校验。
- `eye_height_mm` 限制为1200–2300mm。
- `target_height_mm` 限制为300–1800mm，且不得高于eye。
- `fov_horizontal_deg` 限制为50–74°。
- 小程序只允许移动到通过同口径校验的位置；服务端校验是最终事实源。

## 6. 验证方式

- 后端：
  - 缺少逐房用户相机返回422且不扣额度。
  - 非法平面相机、眼高、注视高度或FOV返回422。
  - 冻结SceneSpec中的完整相机与请求逐项一致。
  - ControlBundle三类控制图继续消费冻结完整相机。
  - 不存在缺省派生相机或旧control renderer回放分支。
- 小程序：
  - 页面无“系统最佳视角”和视角缩略图。
  - 用户可前后左右移动并水平旋转。
  - 越墙、进入家具或无效视线会被前端拒绝。
  - 创建任务请求包含完整用户相机。
- 契约：
  - OpenAPI导出、api-client生成、drift检查、后端Ruff、受影响pytest、小程序
    typecheck/lint/test/validate均通过。

## 7. 上下游影响

- 管理端任务详情仍展示冻结相机，不新增运营配置。
- Q0/Q1/Q2/Q3继续以冻结相机和控制图为事实源；`camera_composition_match`表示
  AI结果是否保持用户选定构图，不依赖已删除的系统评分器。
- 本任务不调用AI供应商、不消耗渲染额度；真实体验版验证在代码提交、部署并取得
  新调用授权后另行执行。

## 8. 完成记录

- 后端只接受完整逐房用户相机，冻结层只生成 SceneSpec V2，worker 不再对缺失
  SceneSpec、旧相机合同或缺失 renderer config 的任务做运行时回退。
- 小程序唯一入口为3D用户选视角页，旧2D视角页、系统评分器、缩略图、平面机位标记层和
  双轨开关均已删除。
- 新增 `apps/api/scripts/clear_render_history.py`；默认只预览，必须显式确认才删除，且
  拒绝 production。已在本地开发数据库清理 4,039 行历史渲染数据并复核相关表全部为
  0；对象存储未删除。
- 最终全量验证通过：后端 Ruff 与 `2208 passed`；小程序 typecheck、lint、
  `52 passed`、项目/UI契约；管理端 typecheck、lint、`83 passed`、UI契约；
  api-client/shared-contracts typecheck 与 OpenAPI drift；Alembic 已在本地
  PostgreSQL 升级到 head。
- 评估跑批同步改为从夹具读取显式完整用户相机，并冻结 SceneSpec V2 与生产
  `960×1280` 尺寸合同，不再通过评估工具保留运行时相机/尺寸推导入口。
- 本轮未推送、未部署，且未调用AI供应商。
