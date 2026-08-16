# 项目当前状态

更新日期：2026-08-16

本文档只描述当前代码和当前待办。已退出方案、逐任务过程和历史验证记录通过 Git 历史
追溯，不再在此维护。

## 1. 当前产品范围

项目由以下运行组件组成：

- 微信小程序（独立仓库 `wangjia-sh-app`）：用户登录、户型搜索、结构确认、空间命名、
  家具布局、用户自主相机、渲染任务、结果查看和咨询线索。
- FastAPI API：身份、租户、户型、布局、渲染、质量报告、设计资产、材料和智能算量。
- Celery worker：AI 渲染、质量评测、任务收敛、通知和导出。
- 独立 `model-derivation` Worker（CPU-only 固定 Blender 镜像）：消费 FBX/OBJ/ZIP
  上传后的派生任务，离线生成设计模型各类交付产物。
- Vue 管理端：业务运营、渲染管理、设计资产、IAM、材料和智能算量。
- PostgreSQL、Redis 和 S3 兼容对象存储；当前生产架构使用私有 MinIO。

SKU、价格和库存不进入当前设计资产与户型布局主链。设计资产当前只服务于布局展示、
3D 预览和渲染控制。

## 2. 当前用户主流程

当前小程序主流程为：

1. 微信登录与手机号授权。
2. 搜索并选择酷家乐户型。
3. 确认户型结构和空间名称。
4. 生成并调整家具布局。
5. 选择风格。
6. 在 3D 空间中移动、旋转并提交完整相机。
7. 创建逐空间渲染任务。
8. 查看 AI 效果图、质量状态和失败重试入口。

布局确认页使用确定性几何快速形成可交互草稿，随后加载家具和材质形成彩平/3D 预览。
布局与渲染继续使用同一结构快照和家具几何，不允许图片生成反向修改墙体、门窗或家具
位置。

## 3. 当前渲染架构

当前唯一在线渲染链为：

`冻结 SceneSpec → whitebox + semantic + style_ref → 多图 AI 主渲染 → Q0/Q1 → selected`

其中：

- 当前冻结契约固定为 `SceneSpecV2`、`ControlBundleV2`、
  `semantic-palette-v2`、`semantic_footprint_v1`、`edit` 和
  `render-prompt-v8`；运行时不回放旧契约或旧控制图风格。
- `instance` 图只用于质量评测，不作为主模型输入。
- 用户提交的 `CameraViewportContractV2` 是预览、控制图和最终请求的相机真源。
- Q0/Q1 固定执行；Q2/Q3 默认 `shadow`。
- 普通业务 recovery 默认 `off`，不自动局部修复或全局重生成。
- 主模型成功且通过文件级校验后结果立即可见，shadow 报告不替换已展示结果。
- 输入无效、角色缺失、画幅不一致或对象不可读时在付费调用前失败。

PBR、Blender、PBR shadow、Liblib、旧 Refiner、单图协议、系统最佳视角和 2D 机位
双轨均已退出当前运行架构。

## 4. 当前数据与资产架构

- 户型、结构快照、布局 revision、SceneSpec 和渲染资产均保存到后端数据库。
- 渲染图片、上传源文件和派生交付产物保存到 S3 兼容对象存储，通过受控签名 URL 访问；
  数据库 manifest 只存 `storage://` 内部句柄，签名 URL 在 API 出参边界动态翻译。
- 设计资产元数据位于 `design_assets`、`design_asset_versions`、
  `design_asset_lods`、`design_asset_reviews` 和 `design_asset_artifacts`。
- 设计模型以 FBX/OBJ/ZIP 单源上传，由 `model-derivation` Worker 派生 `canonical`、
  `plan_2d`、`preview_lod1`、`preview_lod2`、`ai_control` 和 `appearance_ref`
  （不生成 `preview_lod0`）；派生成功将 `preview_lod1`/`canonical` 桥接为场景编译目录
  识别的 `preview`/`render` LOD。
- 一个可发布设计资产需要 `plan_2d`、`preview`、`render` 三类交付文件和完整尺寸、
  来源及质量审核。
- 质量审核通过后自动发布；已发布资产须先下线（retire）后方可删除。
- Alembic 历史迁移是生产数据库升级链的一部分，必须保留，不能按“历史文件”删除。

## 5. 当前管理端

已落地的主要模块包括：

- 统一身份、角色、权限和审计。
- 用户、线索、渲染任务、风格模板和运行时配置。
- 材料库与智能算量。
- 设计资产列表、详情、新建、源文件上传触发自动派生、派生证据、质量审核、自动发布、
  下线和删除。
- access token 过期后使用 refresh token 自动续期并重试原请求。

设计资产运营管理阶段 A 闭环已落地；模型输入与派生规则由 ASSET-MODEL 系列（M0–M3）
覆盖，派生 GLB 经场景编译签名 URL 下发的小程序交付服务端链路已打通，真机接入在
小程序独立仓库侧待实施。

## 6. 当前环境

- 环境只区分 `local` 和 `production`。
- 本地 API 默认端口为 `8001`，管理端默认端口为 `5173`。
- `MockKujialeAdapter` 仅用于自动化测试和本地演示；业务环境可使用
  `RealKujialeAdapter`。
- 小程序 trial/release API 地址为 `https://gzzyai.com`。
- 生产部署保留不可变镜像、显式 Alembic migration、PostgreSQL/Redis/MinIO 持久卷和
  人工回滚边界。

## 7. 当前待办

1. 完成 ASSET-MODEL-003 剩余验收：任务层显式重试与 attempt 证据/任务级清理、真实业务
   模型质量复核、真实腾讯云宿主机验收（含 COS/CORS/CAM 与故障隔离回滚）。
2. 小程序独立仓库接入 3D 查看器，消费 `preview_lod.uri`/`glb_url` 签名 URL 完成真机
   加载验收（ASSET-MODEL-004 / M3 退出条件）。
3. 使用新任务完成 AI-RENDER-620 R8 真实小程序、酷家乐、对象存储和供应商链路复测。
4. 完成户型墙体编辑设计中尚未实施的安全编辑能力。
5. 继续验证布局草稿到彩平预览的加载速度、家具素材质量和跨端一致性。
6. 配置微信订阅消息模板，或确认移除未启用的订阅通知能力。

## 8. 当前验证基线

发布/合并前按受影响范围执行以下验证（具体通过数以代码当前 `main` 实测为准）：

- 后端 pytest 全量、Ruff。
- 管理端 typecheck、ESLint、单元测试与 UI 契约校验。
- OpenAPI drift、`packages/api-client` 重生成与共享契约 typecheck。
- Alembic 单一 head 校验、空库与现有库升级。
- AI 退役路径静态扫描（阻止已删除渲染链回归）。
- 生产部署 smoke 与本地/生产 Compose 展开。
- `git diff --check`。

小程序已迁移至独立仓库 `wangjia-sh-app`，其测试、typecheck、lint 与发布校验在该
仓库执行，不再计入本仓库验证基线。

## 9. 权威入口

- 当前规格索引：[Superpowers 规格文档索引](superpowers/specs/README.md)
- 当前 AI 渲染架构：[AI 唯一生产渲染链](superpowers/specs/2026-07-24-ai-only-production-rendering-design.md)
- 当前相机方案：[效果图页面用户自主相机设计](superpowers/specs/2026-08-03-render-space-user-camera-design.md)
- 当前设计资产方案：[设计资产运营管理设计](superpowers/specs/2026-08-02-design-asset-operations-management-design.md)
- 当前模型派生方案：[设计模型自动派生优化设计](superpowers/specs/2026-08-14-design-model-derivation-optimization-design.md)
- 本地开发：[本地开发 runbook](runbooks/local-development.md)
- 生产部署：[腾讯云轻量应用服务器部署 runbook](runbooks/tencent-lighthouse-production-deployment.md)
- 小程序接口对接：[微信小程序接口对接文档](api/miniapp-integration.md)
- SU 插件接口对接：[SU 算量插件接口对接文档](api/su-plugin-integration.md)
