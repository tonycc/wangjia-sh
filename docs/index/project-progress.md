# 项目当前状态

更新日期：2026-12-05

本文档只描述当前代码和当前待办。已退出方案、逐任务过程和历史验证记录通过 Git 历史
追溯，不再在此维护。平台仓库 `wangjia-sh` 持续通过 PR 合入 `main`（`@tonycc/api-client`
当前版本 `0.50.0`），CI 验证与手动生产部署已解耦。

## 1. 当前产品范围

项目由以下运行组件组成：

- 微信小程序（独立仓库 `wangjia-sh-app`）：用户登录、户型搜索与导入、本机方案编辑
  （2D/3D）、逐房间效果图、结果查看和咨询线索。
- FastAPI API：身份、租户、户型导入、运营户型布局、方案出图、渲染、质量报告、设计资产、材料、工作流审核、智能算量与客服工单。
- Celery worker：AI 渲染、质量评测、任务收敛、通知和导出。
- 独立 `model-derivation` Worker（CPU-only 固定 Blender 镜像）：消费 FBX/OBJ/ZIP
  上传后的派生任务，离线生成设计模型各类交付产物。
- Vue 管理端：业务运营、运营户型布局、渲染管理、设计资产、IAM、材料与供应商、工作流审核、智能算量与客服工单。
- PostgreSQL、Redis 和 S3 兼容对象存储；当前生产架构使用私有 MinIO。

SKU、价格和库存不进入当前设计资产与方案出图主链。设计资产当前服务于渲染控制
（控制网格与外观图）和管理端审核；小程序编辑器使用仓库内参数化家具，不消费派生模型。

## 2. 当前用户主流程

当前小程序主流程（户型编辑器重构 + 方案出图，本地完成、未发布）为：

1. 微信登录与手机号授权。
2. 搜索并选择酷家乐户型，导入结构快照。
3. 确认空间名称，进入编辑器：自动布置家具，可在 2D 调整、3D 逐房间漫游。
4. 方案只保存在手机本机（2026-10-10 取消云端同步，2026-10-12 删除云端方案接口）。
5. 选择风格，进入结果页：每个房间显示服务端自动取景的视角缩略图，可「换个角度」。
6. 逐房间提交效果图任务（每房间扣 1 次额度），轮询进度，失败免费重试。

方案文档是布局唯一事实：出图请求携带文档，服务端按编辑器家具摆位冻结 SceneSpec，
不再求解布局，也不允许图片生成反向修改墙体、门窗或家具位置。

## 3. 当前渲染架构

当前唯一在线渲染链为：

`方案文档 → 冻结 SceneSpecV2（逐房间）→ 白模 + 语义 + 深度 / 法线 / 轮廓控制图 + 风格图（+ 资产外观图）→ 多图 AI 主渲染 → 质量闸 → selected`

其中：

- 入口为 `POST /api/v1/plan-render-jobs`（建单）与 `POST /api/v1/plan-render-cameras`
  （机位预览与换角度候选）；不传机位时服务端自动取景。
- 家具按标准类别绑定设计资产的 `ai_control` 网格；比例变形过大的资产不绑定。厨房
  橱柜、水槽、灶台与冰箱不绑定资产，控制图按占地拉伸为长方体。资产外观图只采用
  派生器 v6 及以后产出的版本，只约束外形，颜色材质以风格为准。
- 法线控制图统一朝向相机。
- Q0/Q1 固定执行；Q2/Q3 默认 `shadow`；普通业务 recovery 默认 `off`。
- 输入无效、角色缺失、画幅不一致或对象不可读时在付费调用前失败。

PBR、Blender 渲染、Liblib、旧 Refiner、单图协议、服务端布局求解、整户建单与
prepare 绑定链均已退出当前运行架构。

## 4. 当前数据与资产架构

- 户型与结构快照、SceneSpec 和渲染资产保存到后端数据库；用户方案只在小程序本机保存，
  出图任务记录提交时的方案文档与哈希。
- 渲染图片、上传源文件和派生交付产物保存到 S3 兼容对象存储，通过受控签名 URL 访问；
  数据库 manifest 只存 `storage://` 内部句柄，签名 URL 在 API 出参边界动态翻译。
- 设计资产元数据位于 `design_assets`、`design_asset_versions`、
  `design_asset_lods`、`design_asset_reviews` 和 `design_asset_artifacts`。
- 设计模型以 FBX/OBJ/ZIP 单源上传，由 `model-derivation` Worker 派生 `canonical`、
  `preview_lod1`、`preview_lod2`、`ai_control` 和 `appearance_ref`
  （不生成 `preview_lod0` / `plan_2d`）。`canonical` 只作内部母版。派生器当前为 v8
  （v6 修正三角朝向、v7 修正拐角法线、v8 保留 FBX 根节点变换并兼容反斜杠贴图路径）；存量资产用
  `apps/api/scripts/rederive_design_assets.py` 原地重新派生（生产待部署后执行）。
- 一个可发布设计资产需要 `canonical`（内部）、`preview_lod1`、`preview_lod2`、完整尺寸、
  来源及质量审核。
- 质量审核通过后自动发布；已发布资产须先下线（retire）后方可删除。
- Alembic 历史迁移是生产数据库升级链的一部分，必须保留，不能按“历史文件”删除。

## 5. 当前管理端

已落地的主要模块包括：

- 统一身份、角色、权限、预设角色授权编辑、成员删除、按顶级导航模块授权及审计。
- 用户、线索、渲染任务、风格模板（含分表面材质/灯光表单与冻结快照提示词预览）和运行时配置。
- 运营户型布局（`/supply/admin/plan-layouts`，共享 `packages/plan-editor` 内核与 `ops_plan_layouts` 种子）。
- 供应链与材料库：供应商目录与使用分析、设计供应商独立角色及项目/算量数据隔离、表格与 ZIP 批量导入、主图补齐、价格/有效期及过期产品全链路禁用、图片视图与规格摘要。
- 工作流审核模块：通用串行审批流、按批次提审与部分审核通过、已上架产品供应商只读、无审批流免审、默认流程与供应商独立审批流程、节点指定审批人、流程图内嵌节点配置与独立审批流程列表页。
- 智能算量与 SU 算量插件对接（含设计供应商全库物料查询、型号透出与同步记录详情）。
- 租户客服工单（`support` 独立导航模块）。
- 设计资产列表、详情、新建、源文件上传触发自动派生、派生证据、质量审核、自动发布、
  下线和删除。
- access token 过期后使用 refresh token 自动续期并重试原请求。

设计资产运营管理阶段 A 闭环已落地；模型输入与派生规则见设计模型自动派生优化设计。

## 6. 当前环境

- 环境只区分 `local` 和 `production`。
- 本地 API 默认端口为 `8001`，管理端默认端口为 `5173`。
- `MockKujialeAdapter` 仅用于自动化测试和本地演示；业务环境可使用
  `RealKujialeAdapter`。
- 小程序 trial/release API 地址为 `https://gzzyai.com`。
- 生产部署保留不可变镜像、显式 Alembic migration、PostgreSQL/Redis/MinIO 持久卷和
  人工回滚边界。

## 7. 当前待办

1. C 端方案出图上线前准备：生产环境按派生器 v8 重派存量设计资产；补充冰箱、储物柜等缺失资产并清理尺寸异常或整套场景资产；跨仓真机走查。
2. 远期未启动规划：设计模型派生 M5（FBX/OBJ 之外的其他源格式）；供应链 Phase 3 Analytics（待规格冻结）。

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

- 规格与计划索引：[规格与计划索引](../design/specs/README.md)
- 户型编辑器：[户型编辑器重构设计](../design/specs/2026-10-05-floorplan-editor-rebuild-design.md)
- 渲染主链与方案出图：[AI 唯一生产渲染链](../design/specs/2026-07-24-ai-only-production-rendering-design.md)
- 工作流审核：[工作流审核模块设计](../design/specs/2026-12-01-workflow-approval-design.md)
- 设计资产：[设计资产运营管理设计](../design/specs/2026-08-02-design-asset-operations-management-design.md)、[设计模型自动派生优化设计](../design/specs/2026-08-14-design-model-derivation-optimization-design.md)
- 本地开发：[本地开发 runbook](../development/runbooks/local-development.md)
- 生产部署：[腾讯云轻量应用服务器部署 runbook](../release/runbooks/tencent-lighthouse-production-deployment.md)
- 小程序对接：[微信小程序对接说明](../development/api-integration/miniapp-integration.md)
- SU 插件对接：[SU 算量插件对接说明](../development/api-integration/su-plugin-integration.md)
