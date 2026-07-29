# AI-RENDER-620 R3：统一相机与视口合同实施计划

状态: 已完成（工程实现；真实小程序/供应商流程实测归入 R8）

任务编号：AI-RENDER-620-R3

上级计划：[AI-RENDER-620 真实户型输入保真与三图风格控制整改实施计划](2026-07-29-task-ai-render-620-input-fidelity-style-ref-implementation-plan.md)

## 1. 本次目标

把用户在小程序中看到并确认的室内机位、FOV、近远裁剪面和像素画幅冻结为
`CameraViewportContractV2`，让小程序预览、whitebox、semantic、instance、Prompt
可见门窗和供应商输出使用同一合同，删除当前 3D 大图区、1.6:1 缩略图和供应商默认方图
三套互相独立的视口事实。

本步骤不修改 R4 的最佳视角评分权重，也不接入 R5 的 `style_ref`。

## 2. 当前审计结论

- 小程序 `structure-viewer-3d` 按大图区实际尺寸创建透视相机，但机位缩略图又固定中心
  裁成 `288:180`；最终结果用 `aspectFit` 放进另一尺寸的大图区。
- 建单请求只提交 `eye/target`，没有 `camera_preset_id`、相机 hash、FOV、near/far、
  viewport 版本或预览资产指纹。
- 后端已有 `SizeContract`，但新任务仍从模型参数 `image_size=2K` 推导方图；供应商
  adapter 继续读取自身 `size`，没有逐请求的冻结输出尺寸。
- SceneSpec V2 已冻结相机和尺寸，但两者尚未组成可由小程序、pipeline 和供应商共同
  核对的单一合同。

## 3. 冻结决策

- 合同版本：`camera-viewport-v2`。
- 新任务标准横向画幅：`1200×800`（3:2）；控制图逻辑画布、供应商输入和请求输出
  保持同一宽高比，不做中心裁剪。该尺寸处于阿里万相图像编辑官方允许的显式像素范围。
- 合同冻结 `eye/target/up`、水平 FOV、near/far、逻辑视口、供应商输入、请求输出、
  展示尺寸、唯一 resize/crop 策略、结构 hash、布局 revision、preset ID 和 camera hash。
- 进入效果图页时，布局接口下发每个房间的后端系统最佳合同；小程序以其为初始预览
  真源。用户微调仅允许改变 eye/target，其他视口字段保持后端合同值，并重新计算 hash。
- 建单时服务端按结构、布局和版本重建合同并校验客户端 hash；不接受只有松散 eye/target
  的新版本请求。历史请求仍走 V1 兼容路径。
- 小程序截图以合同画幅直接导出，不再二次中心裁切；截图内容 hash 与稳定预览资产 ID
  冻结进 SceneSpec/任务详情。R3 先冻结客户端预览内容指纹，不新增独立风格资产表。
- `AiRenderRequest` 显式携带请求输出尺寸；供应商 adapter 必须优先使用该冻结尺寸，
  不允许模型配置中的 `2K`/方图默认覆盖。

## 4. 实施步骤

- [x] 新增后端 `CameraViewportContractV2`、canonical hash、标准 3:2 SizeContract 和
  合同校验测试。
- [x] 扩展布局响应，按房间下发系统最佳视口合同；确保布局覆盖 revision 参与 hash。
- [x] 扩展 `RoomCameraOverride` 和 SceneSpec V2，冻结 preset/version/hash、预览资产
  ID/hash 与完整视口。
- [x] Pipeline、控制图、Prompt 可见门窗、instance/Q0 回放统一从合同读取相机和尺寸。
- [x] `AiRenderRequest` 与阿里多图 adapter 按合同显式传 `1200*800`，并校验供应商
  回传的尺寸元数据。
- [x] 小程序 3D/2D 效果图页消费后端合同，提交 preset/version/hash，移除缩略图
  中心裁切。
- [x] 导出 OpenAPI、重新生成 API client，完成后端与小程序契约更新。
- [x] 增加卧室、客餐厅、卫生间和窄长空间的合同/投影/画幅回归。
- [x] 执行相关 pytest、Ruff、小程序测试、typecheck、lint 和契约漂移检查。
- [x] 同步上级计划、主计划和项目进度状态。

## 5. 影响文件与模块

- 后端：`apps/api/app/domains/rendering/`、`apps/api/app/domains/scenes/`、
  `apps/api/app/domains/floorplans/`、`apps/api/app/integrations/ai_render/`。
- API 契约：`apps/api/app/domains/rendering/schemas.py`、OpenAPI 与
  `packages/api-client` 生成结果。
- 小程序：`apps/wechat-miniapp/miniprogram/lib/floorplan/`、
  `components/structure-viewer-3d/`、`pages/render-space*/`、`services/api.ts`。
- 测试：对应后端 domain/API/worker/adapter 测试及小程序 viewport 契约测试。

## 6. 验证与退出条件

- 同一 room + layout revision + viewport 合同在 Python/TypeScript 中得到相同 hash。
- 小程序预览导出、whitebox、semantic、instance 和供应商请求均为 3:2，且不发生未声明
  的 crop/stretch。
- 任务创建后修改模型默认 `image_size`、小程序容器尺寸或运行时 FOV 默认值，不改变
  已冻结任务。
- 任务详情可核对 preview、whitebox、semantic 和最终结果的相机 hash、像素尺寸与内容
  hash。
- 卧室、客餐厅、卫生间和窄长空间回归中，墙角、门窗、核心家具和画幅边界一致。

## 7. 完成记录

- 后端与 TypeScript 使用同一 canonical 测试向量，`camera_hash` 跨端一致。
- 新任务统一冻结 `1200×800`；运营模型 `image_size` 和自由参数 `size` 不再能覆盖
  任务视口，历史已冻结任务仍按各自快照回放。
- 小程序 3D 预览、预览截图和结果显示统一为 3:2；截图导出完整 canvas，结果图使用
  `aspectFit`，不再做隐藏中心裁剪。
- 验证：后端 R3 受影响回归 `162 passed`，worker 冻结/渲染/质量回放
  `111 passed`，小程序 `58 passed`；Ruff、小程序 typecheck/lint/project/UI、
  API client typecheck、OpenAPI drift 与 `git diff --check` 均通过。
- 供应商未被调用，本步骤未消耗付费生图额度。真实小程序、真实户型和真实供应商的
  最终视觉核对按总计划 R8 执行。
