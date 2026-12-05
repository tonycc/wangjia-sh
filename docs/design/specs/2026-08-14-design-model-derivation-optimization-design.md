# 设计模型自动派生优化设计

状态: 已确认（M0–M4 已完成；M5 未开始）

设计编号: ASSET-MODEL-001

关联规格:

- [设计资产运营管理设计](./2026-08-02-design-asset-operations-management-design.md)
- [AI 唯一生产渲染链优化设计](./2026-07-24-ai-only-production-rendering-design.md)
- 效果图页面用户自主相机设计

## 1. 决策摘要

设计模型从“三个交付文件分别上传”切换为“一个源资产包上传，系统自动派生用途产物”。

本设计对原 `ASSET-OPS-001` 中的模型输入、交付文件分类、加工流程、对象存储和小程序
交付规则具有更高优先级；原规格中的资产身份、版本、租户隔离、审核、生命周期和审计规则
继续有效。

核心决策如下：

1. 运营人员只上传一个源资产包，自动派生阶段支持 Binary FBX 和 OBJ；其他源格式最后实现。
2. 不再生产或维护 `preview_lod0` 单品近看模型。
3. 原含义模糊的 `preview` 拆为 `preview_lod1` 和 `preview_lod2`。
4. 原含义模糊的 `render` 退出当前契约，AI 侧改为 `ai_control` 和
   `appearance_ref` 两类产物。
5. 生产环境以腾讯云 COS 为权威对象存储；转换 Worker 自动上传派生产物，数据库不保存
   文件字节或短时签名 URL。
6. 小程序只加载 `preview_lod1` 和 `preview_lod2`；源文件、标准化主模型和
   AI 控制模型保持私有，不进入小程序下载链路。布局页 2D 使用固定品类图标，**不再派生
   `plan_2d`**。存量 `plan_2d` 仍可被 layout/manifest 只读下发。
7. 移动展示就绪与 AI 控制就绪分开计算，不再用一个“渲染模型是否存在”同时代表两类能力。

## 2. 目标与非目标

### 2.1 目标

- 建立 FBX/OBJ 源资产到标准化主模型、移动预览、2D 平面图和 AI 控制证据的可重复派生链。
- 派生产物使用不可变对象键、内容哈希、工具链版本和完整血缘。
- 为微信小程序提供有明确体积、面数、贴图和 Draw Call 上限的移动交付配置。
- 由服务端根据 `ai_control` 和冻结相机生成深度、法线、轮廓、实例及语义控制图。
- 由多角度 `appearance_ref` 表达颜色、材质和造型，避免将大 GLB 直接作为图像模型输入。
- 转换失败可诊断、可重试、可审计，不阻塞当前已发布版本继续服务。

### 2.2 非目标

- 本阶段不提供浏览器内网格、UV 或材质编辑器。
- 不恢复 Blender/PBR 在线生产渲染链。
- 不要求微信小程序加载 `canonical` 或 `ai_control`。
- 不在当前阶段支持 SKP、STEP、3DS 等其他源格式。
- 不把自动派生等同于自动发布；质量闸和人工审核仍然独立存在。

## 3. 总体架构

```text
FBX/OBJ/ZIP 源资产包
    -> 安全检查与解包
    -> Canonical 标准化主模型
       -> preview_lod1
       -> preview_lod2
       -> ai_control
       -> appearance_ref[1..4]

preview_lod1 + preview_lod2 -> 小程序资产清单 -> XRFrame
ai_control + 冻结相机 -> depth/normal/silhouette/instance/semantic -> AI 主渲染
appearance_ref + 风格参考 + 结构化描述 -----------------------------> AI 主渲染
```

源资产和所有派生产物属于同一个 `DesignAssetVersion`。任何源内容、转换策略或人工修正发生
变化时都创建新版本，禁止覆盖已发布版本的对象路径。

## 4. 源资产契约

自动派生输入只接受：

- 单个 Binary `.fbx`；
- 单个 `.obj`，用于只要求几何信息或 OBJ 已不依赖外部材质文件的场景；或
- 一个 `.zip`，其中恰好包含一个 `.fbx` 或 `.obj` 主模型，并可包含 OBJ 引用的 `.mtl`
  与本地贴图。ZIP 同时包含 FBX 和 OBJ 或包含多个主模型时拒绝处理。

限制与校验：

- 源包硬上限 200 MiB，具体环境可以配置得更低，不允许配置得更高后绕过审计。
- ZIP 禁止绝对路径、`..` 路径穿越、符号链接、大小写冲突和异常压缩比，只展开主模型及
  白名单内的 MTL/贴图依赖。
- FBX 只接受 Binary FBX；ASCII FBX 在上传完成复核阶段返回稳定错误码，并提示重新导出
  Binary FBX 或改用 OBJ。
- FBX/OBJ 都只接受静态家具网格；骨骼、动画、脚本和外部网络资源不进入派生结果。
- OBJ 必须至少包含有效顶点和面；`mtllib`、MTL 贴图引用必须是安全相对路径。需要保留
  OBJ 材质和贴图时必须上传 ZIP，且被引用文件必须全部位于源包内。
- OBJ 不携带平台可依赖的单位与轴元数据，输入固定按 `1 unit = 1 m`、`Y-up`、`-Z` 前方解释；
  导出前必须在建模工具中应用变换。转换结果统一写为平台的米制 `Y-up`、`+Z` 前方。
- OBJ/MTL 内的依赖路径与 ZIP 条目必须大小写精确匹配，保证 Linux Worker 与本地校验一致。
- 不接受 HTTP、内网地址、`file://`、宿主机绝对路径或跨目录依赖。
- Worker 解析后确定单位、坐标轴、地面、原点、正面方向、包围盒和材质子集。
- 标准坐标固定为米制 `Y-up`、`+Z` 正面和底面中心原点；GLB、manifest、数据库包围盒及
  场景编译器使用同一坐标，Blender 内部 `Z-up` 不得泄漏到领域契约。
- 原始源包永久保持不可变，重新处理不修改原对象。

其他源格式只有在 FBX/OBJ 固定样本集、真实批处理和小程序真机指标稳定后才进入plans。

## 5. 派生产物配置

所有大小均为产品工程预算，不代表微信平台硬限制。

| purpose | 格式 | 目标大小 | 硬上限 | 主要约束 | 消费方 |
| --- | --- | ---: | ---: | --- | --- |
| `canonical` | GLB | 20 MiB | 50 MiB | 标准单位、原点、朝向、PBR 子集 | 派生 Worker，私有 |
| `preview_lod1` | GLB | 2 MiB | 3 MiB | 目标 30k、最多 50k 三角面；贴图最长边 1024 | 小程序当前关注对象 |
| `preview_lod2` | GLB | 800 KiB | 1 MiB | 目标 10k、最多 15k 三角面；贴图最长边 512 | 小程序铺场、远景 |
| `ai_control` | GLB | 1 MiB | 2 MiB | 最多 50k 三角面；不携带外观贴图 | 服务端控制图生成 |
| `appearance_ref` | WebP | 400 KiB/张 | 800 KiB/张 | 1–4 张、固定相机与中性背景 | AI 外观参考、商品图片 |

补充限制：

- `preview_lod1` 最多 8 个材质、20 个 Draw Call。
- `preview_lod2` 最多 4 个材质、10 个 Draw Call。
- `ai_control` 不以照片级材质为目标，只保留尺寸、轮廓、遮挡和可选语义部件。
- GLB 必须自包含，不允许外链纹理或二进制缓冲。
- 压缩扩展只有在冻结的小程序渲染栈和最低基础库版本通过真机验证后才能进入发布白名单。
- 当前契约明确不存在 `preview_lod0`、`preview`、`render` 和新建 `plan_2d`。存量 `plan_2d`
  仅只读保留，新派生任务不再生成。

## 6. 就绪状态与发布闸

版本分别计算以下就绪状态：

- `catalog_ready`：源资产、`canonical`、尺寸、坐标和派生血缘完整。
- `mobile_ready`：`preview_lod1`、`preview_lod2` 全部通过自动检查。
- `ai_ready`：`ai_control` 和至少一张 `appearance_ref` 通过自动检查。
- `publish_ready`：整体质量审核通过、`catalog_ready` 与 `mobile_ready` 为真。

资产进入移动端目录不强制要求 `ai_ready`，AI 控制链只选择 `ai_ready` 资产。这样移动展示和
AI 输入故障可以独立处置，不再由一个 `render` 文件耦合两个消费端。

## 7. COS 存储与发布

生产环境使用腾讯云 COS 作为权威副本，应用层继续通过 S3 兼容 `Storage` 抽象访问，领域代码
不得硬编码 COS SDK、Bucket 或地域。

建议至少按可见性隔离两个 Bucket；小规模部署也可以先用一个 Bucket 的独立前缀：

```text
design-asset-master-private/
  design-assets/{tenant_id}/{asset_id}/{version_id}/source/{sha256}.{ext}
  design-assets/{tenant_id}/{asset_id}/{version_id}/canonical/{sha256}.glb
  design-assets/{tenant_id}/{asset_id}/{version_id}/ai-control/{sha256}.glb
  design-assets/{tenant_id}/{asset_id}/{version_id}/manifests/{sha256}.json

design-asset-delivery-private/
  design-assets/{tenant_id}/{asset_id}/{version_id}/plan-2d/{sha256}.webp
  design-assets/{tenant_id}/{asset_id}/{version_id}/preview-lod1/{sha256}.glb
  design-assets/{tenant_id}/{asset_id}/{version_id}/preview-lod2/{sha256}.glb
  design-assets/{tenant_id}/{asset_id}/{version_id}/appearance-ref/{view}/{sha256}.webp
```

处理顺序：

1. 管理端从版本化受控目录选择语义类别，只提交名称与类别；后端自动生成不可变资产编码，
   新建表单不接收长宽高。
2. 管理端申请源文件上传意图并通过短期凭证直传 COS 暂存对象。
3. 完成接口执行 HEAD、大小、内容类型和内容哈希复核，再创建源版本和加工任务。
4. Worker 下载到一次性工作目录，标准化源模型，从规范包围盒自动计算长宽高并生成全部产物。
5. Worker 计算 SHA-256、指标和工具链版本，自动上传到不可变 COS 对象键。
6. 所有必需对象上传并复核成功后，在数据库事务中登记 Artifact、派生尺寸和 manifest。
7. 质量闸与人工审核通过后，原子切换 `active_version_id`。
8. Worker 清理本地临时目录；失败任务不得留下可被发布的不完整版本。

短时签名 URL 只在请求时生成，不持久化到数据库。若交付域名经过 CDN，则使用 CDN 自身的
鉴权规则，不把 COS 预签名参数直接复用为 CDN 鉴权。

浏览器直传还要求对象存储 CORS 白名单允许可信管理端 Origin 发起 `PUT`，并允许
`Content-Type`、`x-amz-meta-upload-intent-id` 请求头；不得用 `*` 放开生产管理端来源。
本地 MinIO 由启动脚本按 API CORS 白名单配置，生产 COS 由部署环境显式配置并验收。

### 7.1 腾讯云运行边界

模型派生必须能在腾讯云 Linux 服务器上以无 GPU 模式运行。转换服务使用独立 Git SHA 镜像、
独立 `model-derivation` 队列和单并发 Celery Worker，不把 Blender 安装进 API 镜像。Worker
应限制 CPU、内存、PID、任务超时和预取数，临时目录不得挂持久卷或使用无上限 `tmpfs`；
Blender 子进程超时或触发 cgroup 上限时只失败当前任务，并保留稳定错误码。

生产启动前必须检查宿主机 CPU 架构、核数、内存和磁盘。采用 Blender 官方 Linux x64 包时，
只允许在 `x86_64/amd64` 实例运行；ARM 实例必须使用经过同一固定样本集验证的原生镜像，禁止
在生产通过 QEMU 模拟。单机资源不足时，Worker 可迁移到同地域独立 CVM，继续使用同一
数据库、Redis、COS 对象键和任务契约，API、小程序及管理端无需切换接口。

当前生产 Compose 中的 MinIO 可以继续承载其他历史对象；设计模型源和派生产物通过独立、
显式的 S3 兼容配置连接 COS，使用 virtual-hosted addressing、最小权限 CAM 和受限 CORS，
不得为了启用 M2 隐式改变其他业务对象的存储后端。

## 8. 加工任务与血缘

加工任务固定为版本级状态机：

```text
queued -> inspecting -> normalizing -> deriving -> validating -> awaiting_review
   \-----------------------------------------------------------> failed
```

每个 Artifact 至少记录：

- `purpose`、`variant`、格式、MIME、COS 对象键。
- SHA-256、字节数、三角面、顶点、材质、Draw Call、贴图边长和解码纹理内存。
- `derived_from_artifact_id` 或源版本 ID。
- importer、转换器、优化器和策略版本。
- 自动检查状态与稳定错误码。

相同源哈希、配置版本和工具链版本必须得到同一幂等任务身份。失败重试不得重复创建有效
Artifact；配置或工具链发生变化时必须创建新的派生批次。

## 9. 小程序加载

小程序通过版本化 API 契约获取场景资产清单，不自行拼接 COS 对象键。清单至少包含：

- `asset_id`、`asset_version_id`、实例 ID。
- `preview_lod1`、`preview_lod2` 的短时 HTTPS URL、SHA-256 和字节数。
- 位置、旋转、缩放、包围盒、锚点和正面方向。

加载策略：

1. 首屏 2D 使用固定品类俯视图标或色块，不依赖派生产物 `plan_2d`。
2. 当前视野内家具优先加载 `preview_lod2`。
3. 被选中或进入近距离阈值的实例升级为 `preview_lod1`。
4. 同一 Artifact 在场景内只下载一次，多次摆放使用实例化节点。
5. 离开视野或页面后降级 LOD 或释放 GPU 资源。
6. URL 过期时重新请求资产清单；下载失败时保留 2D/SVG 降级，不显示空白家具。

首屏场景模型总下载量目标不超过 8 MiB，硬上限 10–12 MiB。该指标必须在独立小程序仓库
`tonycc/wangjia-sh-app` 通过固定低端设备和真实网络条件验证。

## 10. AI 渲染边界

`ai_control` 不作为大文件直接提交给当前图像模型。服务端使用冻结相机把它确定性栅格化为
深度、法线、轮廓、实例和语义控制图，再与 `appearance_ref`、风格参考和结构化 Prompt
一起进入 AI 主渲染。

在当前 AI 控制链真正消费 `ai_control` 前，`ai_ready` 只用于资产能力标识，不得在 provenance
中声称模型已参与在线生成。未来供应商支持原生 3D 输入时，应新增独立适配器和真实能力验证，
不得改变既有 Artifact 的语义。

## 11. 数据与 API 目标模型

目标对象：

- `DesignAsset`：稳定业务身份。
- `DesignAssetVersion`：不可变源版本和当前发布指针。
- `DesignAssetArtifact`：按 purpose/variant 记录具体产物，取代含义过窄的
  `DesignAssetLod`。
- `DesignAssetDerivationJob`：加工状态、幂等身份、失败原因和结果 manifest。
- `DesignAssetValidationReport`：自动检查事实。
- `DesignAssetReview`：不可覆盖的人工审核证据。

目标 API 分为：

- 版本化语义类别目录，以及自动生成编码、不接收手工尺寸的资产创建入口。
- 资产和版本 CRUD。
- 源文件 upload-intent / upload-completion。
- 派生任务创建、重试、取消和查询。
- Artifact 管理端预览 URL。
- 小程序场景资产 manifest。
- 审核、发布、退役和阻断。

## 12. 迁移策略

系统采用显式迁移，不让旧字段静默改变含义：

- 旧 `preview` 只读标记为 legacy，不直接宣称满足 `preview_lod1` 或 `preview_lod2` 预算。
- 旧 `render` 只读标记为 legacy，不自动重命名为 `ai_control`。
- 旧资产重新进入发布流程时，必须从源文件执行新派生链并形成新内容版本。
- 迁移期间 resolver 可以读取已冻结历史版本，但新版本只允许新 purpose。
- 新小程序契约发布后，平台 API 对当前线上和待发布小程序版本维持明确的兼容窗口。

## 13. 分阶段实施

### M0：派生产物配置契约

- 固化 purpose、格式、体积、网格、贴图、可见性和就绪维度。
- 暴露只读机器契约并增加回归测试。
- 明确不存在 `preview_lod0`，`render` 不再进入新契约。

退出条件：后端、计划和 OpenAPI 使用同一份版本化配置；后续 Worker 不再复制阈值。

### M1：源文件直传与加工任务

- [x] 实现 COS/S3 兼容 upload-intent / completion。
- [x] 新增 Artifact、DerivationJob 和 ValidationReport 数据结构。
- [x] 管理端改为只上传一个 FBX/OBJ/ZIP，并展示任务状态。

退出条件已满足：源包不经过 FastAPI 大文件转发，完成接口流式复核源内容，任务可幂等创建
和查询；实际转换由 M2 Worker 实现。

### M2：FBX/OBJ 自动派生

- 独立容器 Worker 完成解析、标准化和 `canonical`。
- 自动生成双预览 LOD、`ai_control` 和外观参考图。不再生成 `plan_2d`。
- 自动上传 COS、生成 manifest 并执行容量/格式门禁。

退出条件：固定 FBX/OBJ 样本集可重复派生，失败可诊断、可重试、无本地持久副本。

### M3：管理审核与小程序交付

- 管理端展示派生证据、双 LOD 和就绪状态。
- 平台发布版本化小程序 manifest API。
- 独立小程序仓库接入 XRFrame 双 LOD、缓存、实例化和降级。

退出条件：真机首屏、峰值内存、切换 LOD 和失败降级达到验收预算。

进展记录（2026-08-16）：服务端交付链路已打通——派生成功时将 `preview_lod1`/`canonical`
产物桥接为场景编译目录识别的 `preview`/`render` LOD，消除"管理端可激活但场景编译过滤"
的两闸不一致；场景编译出参把 LOD 的 `storage://` 内部句柄翻译为限时签名 URL（库内 canonical
manifest 保持 `storage://`，hash 语义不变），C 端可直接加载。已验证派生 → 激活 → 进目录 →
签名 URL 可下载 GLB 全链路。2026-08-20 小程序真机加载 **人工验收通过**；版本化清单维持
scene_compiler preview-artifact 出参，不另开独立 manifest 端点。
2026-08-21：C 端出参不再签发 `canonical`。目录与响应里的兼容字段 `render_lod` 改为与
`preview_lod1` 同源；存量 compiled manifest 仍可能把 `render_lod` 存成 canonical 句柄，
翻译边界会改写成 preview LOD，库内 JSON 与 hash 不变。
实施细节见 路线 B 任务级plans。

### M4：AI 控制接入

- 服务端从 `ai_control` 生成与冻结相机同源的控制图。
- 加入外观参考图和完整 provenance。
- 通过固定评测后再允许 `ai_ready` 资产进入在线链。

退出条件：在线证据能够证明具体 Artifact 真实参与控制图和 AI 输入。

进展记录（2026-08-19）：AI 控制接入已落地，在线链按冻结的 `control_renderer_version`
区分行为：

- `control-renderer-v6`：`glb_rasterizer` 把 `ai_control` 按冻结摆放变换到世界坐标，
  与房间外壳共用相机投影和 z-buffer，替代原 2D footprint 填充语义图家具层；解析失败时
  回退 footprint，不中断渲染主链。`appearance_ref` 进入 ControlBundle，主推家具逐张直投，
  次要家具确定性拼成 contact sheet；投递前校验冻结快照中的内容 hash。
- `control-renderer-v7`（M4-7）：在 `appearance_ref` 之前额外装配由 `ai_control` 生成的
  depth、normal、silhouette 控制图。
- provenance 以实发 ControlMapAsset 生成 `control_maps_sent`，逐张记录 role 与内容 hash，
  可追溯具体 Artifact 是否参与控制图与 AI 输入；`control-renderer-v5` 及更早的冻结任务
  保持原行为，不声称消费 `ai_control`。

新任务先在微信真机验收后默认切到 v6，2026-08-19 同样经真机验收后默认切到 v7。2026-08-20
曾加入外观保真度评测 runner，但离线评测框架已于 2026-10-12 随废弃代码清理删除；当前
`ai_ready` 仍只按 `ai_control` 与 `appearance_ref` 产物是否齐全计算，没有独立的自动评测闸，
在线准入依赖冻结渲染器版本与人工真机验收。

派生器版本演进与存量重派（口径见 `apps/api/app/domains/design_assets/converter_version.py`）：

- `fbx-obj-derivation-v6`（2026-10-11）：翻转反绕朝内三角面并同步拐角法线，消除外观图碎片花纹；作为在线冻结 `appearance_ref` 的最低版本门槛（`ORIENTATION_FIX_GENERATION = 6`）。
- `fbx-obj-derivation-v7`（2026-10-12）：修整跨硬边平滑的拐角法线，消除柜门等平板表面大块斜向明暗。
- `fbx-obj-derivation-v8`（2026-11-18，当前默认 `CURRENT_GENERATION = 8`）：保留 FBX 根空节点旋转与缩放，并兼容 Windows 反斜杠贴图路径。
- 存量资产通过 `apps/api/scripts/rederive_design_assets.py` 原地重新派生（删旧产物记录并重排派生任务，不新建资产版本）。

### M5：其他源格式

- 基于真实业务优先级逐个增加 importer。
- 每种格式独立冻结样本、错误码和回归集。

退出条件：新增格式不改变 canonical 和下游 Artifact 契约。

## 14. 验收指标

- 正常生产流程只有一个外部上传项：FBX/OBJ/ZIP 源资产包。
- 新版本不存在 `preview_lod0`、`preview` 或 `render` purpose。
- 所有派生产物自动写入 COS，不依赖 Worker 本地持久文件。
- `preview_lod1`、`preview_lod2` 和场景总量全部通过硬预算。
- 小程序重复家具只下载一次 Artifact，失败时有 2D/SVG 降级。
- 源、canonical、AI 控制和待审核对象没有永久公开 URL。
- 资产、版本、Artifact、任务、质量报告和发布结果可以通过哈希完整追溯。
- 未实际消费 `ai_control` 时，系统不声称其辅助了在线 AI 渲染。
