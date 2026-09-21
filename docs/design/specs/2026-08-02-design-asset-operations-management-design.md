# 设计资产运营管理设计

状态: 实施中（阶段 A 管理闭环；模型输入与派生规则已被 ASSET-MODEL-001 部分取代）

设计编号: ASSET-OPS-001

关联规格:

- [设计模型自动派生优化设计](./2026-08-14-design-model-derivation-optimization-design.md)
- [AI 唯一生产渲染链优化设计](./2026-07-24-ai-only-production-rendering-design.md)
- [管理端 Web 全局设计规范](./2026-06-28-admin-list-page-style-spec.md)

> 覆盖关系：本规格中的资产身份、版本、租户隔离、权限、审核、生命周期和审计规则继续
> 有效；模型输入、`plan_2d/preview/render` 三文件上传、加工流程、生产存储和小程序交付规则
> 以 ASSET-MODEL-001 为准。新版本不得继续把 `preview` 或 `render` 作为目标产物。

## 1. 背景

当前户型布局页已经形成“结构与本地占位图草稿 → 照片级俯视素材彩平定稿”的渐进式
展示，但 2D 家具图片仍由小程序按家具名称映射固定 URL，3D 家具则通过内部
`DesignAsset` 目录和场景编译器解析。两条链路尚未共享同一个运营资产身份。

后端已具备以下基础：

- `design_assets`：资产语义类别、尺寸、标准朝向和质量状态；来源信息作为运营登记元数据保留。
- `design_asset_lods`：同一资产的 `preview`、`render` 多用途文件和内容版本。
- 资产完整性校验和激活闸：只有质量、尺寸、标准坐标系和必需 LOD 完整的资产
  才能进入 resolver。
- 场景编译器：有精确 `asset_id` 时禁止静默换绑；无精确资产时按类别、角色和尺寸选择
  production-ready 候选。

现有能力仅作为内部服务存在，没有运营管理 API、管理页面、直接上传协议、2D 俯视用途
文件和可追踪的发布流程。素材扩展继续依赖代码和人工维护 URL，会导致 2D、鸟瞰和效果图
资产不一致，也无法稳定审核质量与版本。

## 2. 目标与非目标

### 2.1 目标

第一阶段建立租户内统一的家具设计资产运营能力：

- 运营人员通过管理端创建、筛选、查看、审核、发布、退役和阻断家具资产。
- 一个 `DesignAsset` 统一关联 `plan_2d`、`preview` 和 `render` 三类交付文件。
- 所有交付文件使用不可变内容版本和哈希，不覆盖线上历史文件。
- 上传源文件、审核预览和线上交付对象分层管理。
- 发布闸复用现有质量、尺寸和标准坐标系校验，并增加彩平俯视图校验。
- 为后续布局接口返回 `asset_id + plan_2d` 提供稳定资产目录。
- 小程序保留本地 SVG 降级，不因运营资产异常出现空白家具。

### 2.2 非目标

本设计不包含：

- 商品 SKU、品牌商品绑定、价格、库存、报价、采购和下单。
- 在浏览器中编辑网格、UV、PBR 材质或进行专业 3D 建模。
- 恢复已删除的 Blender/PBR 生产渲染链或在线回退入口。
- 要求 AI 效果图像素级复现某一真实商品；本期资产用于通用展示和结构语义控制。
- 平台级跨租户共享资产市场。第一阶段沿用现有 `tenant_id` 隔离。
- 供应商门户和供应商自行上传审批。

## 3. 核心不变量

1. 线上布局只选择当前租户内 `active` 且完整性校验通过的资产。
2. `asset_id + content_version` 唯一确定一次交付内容；已发布文件禁止原路径覆盖。
3. `plan_2d`、`preview`、`render` 必须来自同一 `DesignAsset` 和同一内容版本。
4. 资产发布与文件上传分离；上传成功不等于可用于线上布局。
5. 质量状态和生命周期状态相互独立，不用一个状态字段承载全部流程；授权/来源字段仅作历史兼容和运营登记，不参与审核或发布闸。
6. 源文件和待审核文件默认私有；只有通过发布闸的不可变交付文件可以进入小程序交付域。
7. 页面权限不能替代 API 权限；所有读写、审核和发布操作均由后端按租户和权限复核。
8. 资产加工任务不得运行在生产 AI 渲染 worker 中，也不得重新引入已退出的 PBR 在线链路。
9. 历史布局已冻结的 `asset_id + content_version` 不随资产退役或新版本发布而改变。
10. 本地 SVG 是最终降级保障，不由运营端删除或替换。

## 4. 资产模型

### 4.1 资产主记录

复用当前 `design_assets` 作为稳定的逻辑资产身份，第一阶段保留以下主记录字段语义：

- `code`：后端在创建时自动生成的租户内稳定业务编码，创建后不可修改。
- `name`：运营可读名称。
- `semantic_category`：从版本化受控目录中选择的稳定语义类别，例如 `sofa`、`bed`、
  `wardrobe`；新建与编辑接口拒绝自由文本类别。
- `asset_kind`：第一阶段只允许 `furniture`。
- `status`：逻辑资产生命周期。
- `active_version_id`：当前线上版本；首次发布前为空。

当前位于 `design_assets` 的内容版本、来源、质量、尺寸和规范坐标字段，在运营化目标模型中
属于版本快照。迁移期可保留主表旧列作为当前活跃版本的投影，但 resolver 与发布闸的
目标权威数据必须切换到版本记录，禁止双写后长期存在两套权威值。

增加资产与风格模板的多对多关联：

```text
design_asset_style_bindings
- id
- tenant_id
- design_asset_id
- style_template_id
- priority                 # 同类同尺寸候选中的风格优先级，数值越小越优先
- created_at / created_by
```

约束：

- `(tenant_id, design_asset_id, style_template_id)` 唯一。
- 未绑定任何风格的资产视为通用资产。
- 风格绑定只影响候选排序，不绕过类别、尺寸和质量过滤。

### 4.2 内容版本

新增 `design_asset_versions`，允许已发布版本持续服务时并行准备新版本：

```text
- id
- tenant_id
- design_asset_id
- content_version
- status                   # draft / active / retired / blocked
- legacy license_status / license_name / license_source_url  # 仅兼容旧数据和来源登记，不参与审核/发布
- quality_status
- width_mm / depth_mm / height_mm  # 由规范化模型包围盒自动派生，运营界面只读
- default_orientation_deg
- anchor_json / bounding_box_json
- canonical_frame_version
- source_to_canonical_matrix_json
- canonical_bounds_json / canonical_forward_axis
- source_uri / source_registry
- source_object_path
- source_content_hash / source_byte_size
- created_at / created_by / updated_at / updated_by
```

约束：

- `(tenant_id, design_asset_id, content_version)` 唯一。
- 同一逻辑资产最多一个 `active` 版本。
- `design_assets.active_version_id` 必须指向本资产的 `active` 版本。
- 新版本以 `draft` 并行上传和审核，不修改当前 `active` 版本。
- 发布新版本时在同一数据库事务内将旧版本改为 `retired`、新版本改为 `active` 并切换
  `active_version_id`。
- 历史版本和其交付对象只读保留，不因新版本发布删除。

### 4.3 交付文件

扩展 `design_asset_lods` 并增加 `design_asset_version_id` 外键，交付文件必须绑定具体版本：

| purpose | format | 用途 |
| --- | --- | --- |
| `plan_2d` | `png` / `webp` | 小程序彩平图透明俯视素材 |
| `preview` | `glb` | 小程序鸟瞰或管理端 3D 预览 |
| `render` | `glb` | 场景编译、控制图或 AI 渲染输入准备 |

增加适用于托管文件的元数据：

- `object_path`：对象存储内部路径；不在数据库保存短时签名 URL。
- `mime_type`。
- `pixel_width`、`pixel_height`：仅栅格用途填写。
- `content_hash`、`byte_size`：所有用途必填。
- `quality_status`：单文件质量状态。

保留 `content_version` 作为迁移期投影和可读身份，但目标关联以 `design_asset_version_id` 为权威。保留 `uri`
作为旧资产和外部只读来源的兼容字段。新上传资产以 `object_path` 为权威，API
按访问场景生成审核签名地址或发布 CDN 地址。

### 4.4 加工任务

新增 `design_asset_processing_jobs` 管理上传后的异步检查或外部加工：

```text
- id
- tenant_id
- design_asset_id
- design_asset_version_id
- content_version
- job_type                 # inspect / normalize / derive_plan_2d / package_lods
- status                   # queued / running / succeeded / failed / cancelled
- source_object_path
- result_manifest_json
- error_code / error_message
- idempotency_key
- started_at / finished_at
- created_at / created_by
```

第一阶段允许“运营上传已经加工好的三个交付文件”，不以自动建模为上线前置。后续自动加工
可以由独立 worker 或外部离线工具完成，只通过任务清单和对象存储与主系统交互。

### 4.5 审核证据

新增 `design_asset_reviews` 保留人工审核历史：

```text
- id
- tenant_id
- design_asset_id
- design_asset_version_id
- review_type              # quality
- decision                 # passed / failed
- note
- evidence_json
- policy_version
- reviewed_at / reviewed_by
```

版本记录上的 `quality_status` 是最新有效审核结果投影；历史 `license_status` 字段仅为兼容旧数据，
不再产生授权审核记录或参与发布闸。审核记录是不可覆盖的
历史证据。自动检查证据来自加工任务 manifest，人工审核只引用证据身份，不修改原始检查输出。

## 5. 生命周期与审核状态

### 5.1 生命周期

资产主记录沿用现有状态，不把文件加工和质量审核混入生命周期：

```text
draft ──发布闸通过──> active ──正常退出──> retired
  │                     │
  └────严重问题─────────┴──────────────> blocked
```

- `draft`：尚无已发布版本，不进入线上 resolver。
- `active`：`active_version_id` 指向已发布版本，可进入新布局资产匹配。
- `retired`：停止进入新布局；历史布局仍可读取冻结文件。
- `blocked`：严重质量或运营事故阻断；不得重新激活同一内容版本。

版本记录使用同一组值，但仅代表该版本的发布状态。一个 `active` 资产可同时存在一个线上
`active` 版本和多个待审 `draft` 版本。版本 `retired/blocked` 为终态；需要修复时创建新版本，
不直接改回 `active`。

首次发布将资产主记录从 `draft` 切换为 `active`。资产级退役会同时退役当前活跃版本并清空
`active_version_id`；资产级阻断会同时阻断当前活跃版本，但保留指针用于审计和历史冻结读取。
资产主记录的 `retired/blocked` 为终态；需要恢复运营时复制为新逻辑资产，不改写原资产审计历史。

### 5.2 质量审核

质量状态沿用：`pending / passed / failed`。

替换任何交付文件、尺寸、标准方向或源文件时必须在新 `draft` 版本中进行：

- `content_version` 必须变化。
- 整体 `quality_status` 重置为 `pending`。
- 受影响 LOD 的 `quality_status` 重置为 `pending`。
- 来源信息变化只更新版本登记信息，不触发额外审核类型。

### 5.3 发布闸

家具资产版本进入 `active` 必须同时满足：

- 整体质量状态为 `passed`。
- 宽、深、高均为有限正数。
- 源文件、内容版本和内容哈希完整。
- 标准坐标系、4×4 变换矩阵、规范包围盒和正面轴完整。
- 当前内容版本存在通过质量检查的 `plan_2d`、`preview`、`render`。
- 三个用途均有合法对象路径或受控外部 URI、SHA-256 和正数字节数。
- `plan_2d` 为透明 PNG/WebP，像素尺寸和透明边距通过检查。
- `preview`、`render` 为合法 GLB，尺寸与版本记录在容差范围内。

历史兼容策略：新增数据修复迁移会检查已有 `active` 资产的完整发布闸；缺少任一合格交付文件
或关键元数据的资产会回退为 `draft`，并清空活跃版本指针。完整资产保持 `active`。新内容版本
一律执行完整发布闸。

## 6. 运营端信息架构

在管理端“业务管理”下增加“设计资产”菜单，模块要求为 `render`。路由属于独立业务管理根节点，
不放入供应链 `/supply` 前缀。

路由：

- `/admin/design-assets`：设计资产列表。
- `/admin/design-assets/:id`：设计资产详情。

管理端可以先复用现有 `SupplyLayout` 的视觉骨架和导航组件，但 Vue Router 需新增与 `/supply`
平级的 `/admin` 父路由。不提供 `/supply/admin/design-assets` 别名或兼容入口，避免继续固化错误的模块归属。

新增租户权限：

- `design_asset:read`：查看列表、详情和审核预览。
- `design_asset:write`：创建草稿、编辑元数据、上传文件、发起加工任务。
- `design_asset:review`：维护质量审核结果。
- `design_asset:publish`：发布、退役和阻断。

系统 `ops-admin` 默认拥有四项权限。只读人员不得获得任何可生成上传凭证的 API 响应。

### 6.1 资产列表

列表遵循管理端 Web 全局设计规范中的列表页章节，使用：

```text
.ops-page
├── 根级错误/成功 el-alert
├── .content-panel.filter-panel
│   ├── 状态 tabs
│   └── 搜索、类别、风格、完整性和质量筛选
└── .content-panel
    └── el-table.data-table
```

默认列：

- 俯视缩略图。
- 名称、编码和语义类别。
- 尺寸。
- 适用风格。
- 文件完整性：2D、预览 3D、渲染 3D。
- 生命周期和质量状态。
- 当前内容版本。
- 更新时间。
- 操作：详情、复制新版本、发布/退役/阻断。

默认筛选：全部、草稿、已发布、已退役、已阻断，并显示各状态计数。支持筛选“缺 2D”、
“缺预览 3D”、“缺渲染 3D”和“发布闸未通过”。

列表中的资产名称作为模型预览入口，点击后在当前页弹出按需加载的 3D 模型预览；完整元数据、
派生任务和审核操作仍通过“查看详情”进入详情页。

### 6.2 资产详情

详情页使用五个面板或标签页：

1. **基础信息**：自动编码、名称、受控类别、派生尺寸、默认朝向、适用风格、来源；编码和尺寸只读。
2. **交付文件**：`plan_2d`、`preview`、`render` 的预览、版本、哈希、大小和质量状态。
3. **标准坐标**：包围盒、正面轴、锚点和标准化矩阵；只允许高级编辑权限修改。
4. **质量审核**：质量审核结果、自动检查项和人工审核备注；来源信息仅作登记展示。
5. **版本与审计**：内容版本、发布记录、操作人、时间和失败原因。

`plan_2d` 使用棋盘格透明背景预览；GLB 使用只读 3D 查看器。3D 查看器只负责查看，不提供
网格编辑功能。

### 6.3 新建与上传

新建窗口只收集名称、受控语义类别和一个 FBX/OBJ/ZIP 源模型；独立 OBJ 仅保证几何导入，
需要保留 MTL 与贴图时应上传包含一个 OBJ 主模型及其依赖的 ZIP：

1. 管理端从 `GET /../development/api-integration/v1/admin/design-assets/semantic-categories` 读取版本化类别目录，只允许
   选择目录内的规范 code，不提供自由创建选项。
2. 前端创建草稿时不提交 `code` 或长宽高；后端生成不可变编码，同时创建第一个 `draft`
   版本，初始尺寸为空。
3. 源模型直传完成后，独立派生 Worker 从规范包围盒自动写入长、宽、高，并生成 2D、
   小程序双 LOD 预览和 AI 控制产物，无需逐个外部上传派生文件。
4. 任一上传或派生步骤失败时保留草稿并进入详情页诊断或重试，不自动删除已创建的资产。

大文件不以 Base64 经过 FastAPI。管理端先申请短时上传凭证，直接上传对象存储，再调用
完成接口让后端执行 HEAD、哈希、类型和大小复核。上传未完成或完成复核失败时不得创建
LOD 记录。

### 6.4 审核与发布

- 自动检查逐项展示“通过、失败、待检查”，并提供稳定错误码。
- `design_asset:review` 只能提交质量审核；审核人不能修改原始检查证据。
- 质量审核通过后服务端立即同步执行完整发布闸，校验通过即自动切换为 `active`，不提供独立授权审核或手动发布前置步骤。
- 质量审核不通过或发布闸失败时保持 `draft`，列表显示稳定失败原因。
- 列表删除使用软删除；已发布资产必须先退役，删除后数据库记录和对象文件保留供审计及后续清理任务处理。
- 阻断操作必须填写原因并二次确认；退役操作说明只影响新布局。

## 7. 上传与存储设计

设计资产沿用当前生产对象存储架构：

- 生产环境：MinIO 是业务对象存储的权威副本，管理端通过后端上传接口写入 MinIO；不改变现有
  `http://minio:9000` 服务拓扑，也不在管理端暴露内部 MinIO 地址。
- 开发/测试环境：继续使用 MinIO，通过现有 S3 兼容 `Storage` 抽象与生产保持一致。
- API 和 worker 不保存本地持久副本，数据库不存储文件字节或短时签名 URL。
- 腾讯云 COS 继续作为异机备份目标；未来若迁移业务主存储到 COS，只切换 Storage 配置，不改变
  资产 API、对象 key 或数据库身份。

应用层仍只依赖 S3 兼容接口，不在 domain 代码中硬编码腾讯云 SDK 或 COS 域名。

### 7.1 对象路径

对象路径必须租户隔离且内容不可变：

```text
design-assets/{tenant_id}/{asset_id}/{content_version}/source/{filename}
design-assets/{tenant_id}/{asset_id}/{content_version}/plan_2d/{sha256}.webp
design-assets/{tenant_id}/{asset_id}/{content_version}/preview/{sha256}.glb
design-assets/{tenant_id}/{asset_id}/{content_version}/render/{sha256}.glb
design-assets/{tenant_id}/{asset_id}/{content_version}/manifests/{sha256}.json
```

禁止使用原始文件名作为唯一对象身份，禁止覆盖同路径对象。
托管源文件的 `source_uri` 使用 `storage://{object_path}` 规范值，不存储短时签名 URL。

### 7.2 可见性

- COS Bucket 默认私有；`source`、审核前 LOD 和任务 manifest 始终私有。
- 管理端预览：后端生成短时 COS 签名 GET URL。
- 小程序 `plan_2d` 和 `preview`：发布后通过 COS + CDN 的不可变内容路径交付；公开/私有策略由现有存储与访问控制配置决定，
  不再由授权审核状态决定。
- `render`：默认私有，只由后端场景编译或控制图准备流程读取。

### 7.3 文件限制

第一阶段默认限制：

- `plan_2d`：PNG/WebP，最大 8 MiB，边长 256–2048 px。
- `preview`：GLB，最大 15 MiB。
- `render`：GLB，最大 80 MiB。
- 源文件：允许 GLB/FBX/SKP/ZIP 白名单，最大值由环境配置，不写死在前端。

服务端以文件签名和实际内容为准，不只信任扩展名或浏览器声明的 MIME。

## 8. API 草案

所有接口要求租户 subject、`render` 模块和对应 `design_asset:*` 权限。

### 8.1 列表与详情

```http
GET /../development/api-integration/v1/admin/design-assets
GET /../development/api-integration/v1/admin/design-assets/{asset_id}
```

列表查询参数：

- `keyword`
- `semantic_category`
- `style_template_id`
- `status`
- `quality_status`
- `completeness`
- `page`、`page_size`

响应包含稳定派生字段：

列表的质量、完整性和尺寸字段默认投影当前活跃版本；尚未首次发布时投影最新创建的
`draft` 版本。响应必须同时返回被投影的 `version_id`，避免页面将草稿状态误认为线上状态。

```json
{
  "id": "asset-id",
  "code": "sofa-modern-01",
  "name": "现代布艺三人沙发",
  "semantic_category": "sofa",
  "active_content_version": null,
  "working_content_version": "v1",
  "projected_version_id": "version-id",
  "status": "draft",
  "quality_status": "pending",
  "layout_ready": false,
  "resolver_ready": false,
  "missing_purposes": ["plan_2d", "render"],
  "activation_issue": {
    "code": "lod_missing",
    "message": "passed render LOD required"
  }
}
```

### 8.2 创建和编辑

```http
GET   /../development/api-integration/v1/admin/design-assets/semantic-categories
POST  /../development/api-integration/v1/admin/design-assets
PATCH /../development/api-integration/v1/admin/design-assets/{asset_id}
POST  /../development/api-integration/v1/admin/design-assets/{asset_id}/versions
PATCH /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}
```

- 类别目录是创建与编辑的服务端权威输入；历史 `closet`、`bathroom`、`lamp` 仅在兼容层
  归一化，不作为管理端选项返回。
- 新建逻辑资产时由服务端生成编码并同时创建第一个 `draft` 版本；创建请求不接受编码或尺寸。
- 资产 `PATCH` 修改名称、适用空间、受控类别和风格绑定等主记录元数据；适用空间是独立的匹配范围，源模型派生完成后仍可调整，且不触发重新派生；已退役或已阻断资产不可修改适用空间（`room_scope_editable=false`，PATCH 返回 `DESIGN_ASSET_ROOM_SCOPE_LOCKED`）。
- 源模型入库并开始派生后，受控类别锁定，避免已生成布局和渲染引用因类别变化而失效。
- 常规尺寸和标准坐标由源模型派生服务写入。版本 `PATCH` 中的旧尺寸字段只作为历史兼容与
  运维修复入口保留，不在管理端新建流程暴露；修复正式交付内容时应重新派生新版本。
- 已发布资产需要变更交付内容时，通过 `/versions` 创建新内容版本；旧版本继续可读。
- 自动编码和租户不可修改。

### 8.3 上传

```http
POST /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}/upload-intents
POST /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}/upload-completions
```

上传意图请求：

```json
{
  "purpose": "plan_2d",
  "file_name": "sofa.webp",
  "mime_type": "image/webp",
  "byte_size": 438210,
  "content_hash": "sha256"
}
```

响应包含短时 PUT URL、必需请求头、对象路径和过期时间。完成请求携带同一上传意图 ID；
后端复核对象后创建或更新该 `draft` 版本 LOD。相同幂等键与相同内容返回原结果，不重复创建记录。

### 8.4 审核和生命周期

```http
POST /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}/quality-reviews
POST /../development/api-integration/v1/admin/design-assets/{asset_id}/retire
POST /../development/api-integration/v1/admin/design-assets/{asset_id}/block
DELETE /../development/api-integration/v1/admin/design-assets/{asset_id}
```

- 审核请求记录质量结论、备注、检查版本和审核人；质量通过后在同一事务内执行发布闸并自动激活。
- 如需兼容历史调用，`activate` 仅保留为幂等的后台补偿接口，不作为运营端流程入口。
- `retire`、`block` 要求原因；`block` 必须使用幂等键。
- 状态冲突返回 `409`，数据或文件不合格返回 `422`。

### 8.5 预览和任务

```http
GET  /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}/lods/{purpose}/preview-url
POST /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}/processing-jobs
GET  /../development/api-integration/v1/admin/design-assets/{asset_id}/versions/{version_id}/processing-jobs
```

预览 URL 短时有效且只允许读取当前租户对象。加工任务只接受白名单 `job_type`，同一资产、
内容版本和任务类型同时最多一个 `queued/running` 任务。

### 8.6 稳定错误码

| HTTP | 错误码 | 语义 |
| --- | --- | --- |
| 404 | `DESIGN_ASSET_NOT_FOUND` | 资产不存在或不属于当前租户 |
| 404 | `DESIGN_ASSET_VERSION_NOT_FOUND` | 内容版本不存在或租户/资产归属不匹配 |
| 409 | `DESIGN_ASSET_CODE_CONFLICT` | 租户内编码重复 |
| 409 | `ASSET_VERSION_NOT_DRAFT` | 对非草稿版本执行编辑或上传 |
| 409 | `ASSET_VERSION_CONFLICT` | 乐观并发令牌或版本号冲突 |
| 409 | `UPLOAD_INTENT_EXPIRED` | 上传意图已过期或已完成 |
| 409 | `PROCESSING_JOB_CONFLICT` | 已有相同活跃加工任务 |
| 422 | `UPLOAD_OBJECT_MISMATCH` | 对象大小、哈希、MIME 或目标键与意图不一致 |
| 422 | `ASSET_ACTIVATION_FAILED` | 发布闸失败，响应同时返回所有稳定检查项错误码 |

跨租户读取按 `404` 处理，不暴露资产是否存在。`ASSET_ACTIVATION_FAILED` 必须一次返回全部当前
问题，避免运营人员每修复一项才看到下一项。

## 9. 自动检查规则

### 9.1 `plan_2d`

- MIME、文件签名、像素尺寸和解码成功。
- 存在透明通道，主体非透明像素占比在合理区间。
- 主体没有触边，透明边距在约定范围内。
- 主体包围盒长宽比与 `width_mm/depth_mm` 在容差内。
- 图片不是明显透视视角；第一阶段自动检查只提供风险提示，人工审核最终裁定。
- 正面朝向与 `canonical_forward_axis` 约定一致。

### 9.2 GLB

- 容器可解析，禁止外链任意网络资源。
- 三角形、顶点、贴图尺寸和文件体积在用途阈值内。
- 规范包围盒与版本记录尺寸在容差内。
- 原点、地面高度、正面轴和单位符合标准坐标约定。
- `preview` 与 `render` 的外轮廓和尺寸身份一致。

## 10. 下游交付边界

资产运营管理上线后，布局链路的目标契约为：

```json
{
  "slot_id": "living-primary-1",
  "name": "沙发",
  "asset_id": "asset-sofa-modern-01",
  "asset_content_version": "v1",
  "resolution_status": "resolved",
  "plan_2d_url": "https://cdn/.../hash.webp"
}
```

匹配发生在几何布局求解之后：

```text
布局槽位类别、角色和尺寸
+ 风格模板
+ 当前租户 production-ready 资产
→ 确定性选择 asset_id
→ 2D 使用 plan_2d
→ 鸟瞰使用 preview
→ 场景编译/控制图准备使用 render
```

本设计不把资产匹配失败变成布局失败：

- 资产未解析时返回 `resolution_status=unresolved` 和稳定原因码。
- 小程序继续显示本地 SVG。
- 渲染链根据现有策略使用通用语义输入，不将缺失通用资产误报为 SKU 缺货。

小程序现有名称到图片 URL 的映射在接口稳定前保留；完成资产交付改造后，远程硬编码映射退出，
本地 SVG 映射永久保留为降级。

## 11. 并发、幂等与审计

- 创建资产支持 `Idempotency-Key`，相同键不同请求体返回 `409`。
- 上传意图一次性、短时有效，并绑定租户、资产、内容版本、用途、大小和哈希。
- 版本元数据更新采用乐观并发，旧 `expected_updated_at` 或并发令牌返回 `409`。
- 发布、退役、阻断和人工审核写入审计日志，至少记录前后状态、内容版本、操作人、原因和请求 ID。
- 文件上传、数据库 LOD 创建和状态发布不能假定跨系统事务；完成接口必须可幂等重放并能清理孤儿对象。
- 加工任务以 `(tenant_id, design_asset_id, content_version, job_type, idempotency_key)` 去重。

## 12. 安全要求

- 所有对象路径通过服务端生成并规范化，客户端不得提交任意存储路径。
- PUT 凭证限制 Content-Type、Content-Length、对象键和过期时间。
- 上传完成后执行文件签名检查、压缩包路径穿越检查和恶意内容扫描。
- GLB 不允许引用内网、回环、`file://` 或任意外部 URL。
- API 响应不暴露对象存储密钥、内部 endpoint 或永久私有 URL。
- 租户查询、预览、上传、审核和发布全部显式过滤 `tenant_id`。
- 质量被阻断时，立即停止该资产进入新布局；历史交付是否继续可见由运营策略决定。

## 13. 分阶段落地建议

### 阶段 A：管理闭环

- 增加独立内容版本、`plan_2d` purpose/format、托管对象元数据和风格绑定。
- 为每个现有 `DesignAsset` 回填一个版本记录，将现有 LOD 关联到该版本；数据对账通过后再切换
  resolver 权威读路径。
- 暴露列表、详情、创建、编辑、上传完成、审核和发布 API。
- 执行历史 `active` 资产完整性修复，避免列表状态与交付文件脱节。
- 实现资产列表和详情页。
- 支持运营上传已处理好的 2D/3D 文件。
- 完整发布闸和审计。

退出条件：运营人员无需修改代码即可完成一个资产从草稿到发布的闭环。

### 阶段 B：素材覆盖与自动检查

- 审计当前所有本地 SVG、照片级素材和 11 个 seed GLB。
- 补齐现有布局类别的 `plan_2d`。
- 上线图片、GLB、尺寸、方向和透明边距自动检查。
- 增加缺失资产和失败原因看板。

退出条件：当前布局家具类别有稳定降级，核心类别照片级覆盖率达到验收目标。

### 阶段 C：布局资产统一

- 布局求解后进行确定性通用资产匹配。
- 布局响应增加 `asset_id/content_version/plan_2d_url`。
- 2D、鸟瞰和场景编译消费同一资产身份。
- 小程序移除远程名称硬编码，只保留本地 SVG 降级。

退出条件：同一布局的 2D 与鸟瞰资产一致，资源失败不出现空白，不引入 SKU 概念。

### 阶段 D：外部或离线自动加工

- 增加独立加工任务执行器或接入外部资产处理工具。
- 从合格源模型派生 `plan_2d`、`preview`、`render` 和 manifest。
- 运营端可重试失败任务并查看处理证据。

退出条件：批量资产加工不依赖生产渲染 worker，失败可诊断、可重试、可审计。

## 14. 验收指标

- 运营端完整闭环：创建、上传、审核、发布、退役、阻断全部可用。
- 租户隔离：跨租户资产和对象预览访问测试全部拒绝。
- 发布正确性：发布闸缺任一必需项均 fail-closed。
- 版本正确性：历史内容版本和对象不被覆盖。
- 展示完整性：所有布局类别至少有本地 SVG，核心类别有照片级 `plan_2d`。
- 资产一致性：已解析布局的 2D、鸟瞰和下游场景使用同一 `asset_id + content_version`。
- 降级完整性：远程文件加载失败时家具不空白，布局仍可继续。
- 性能：列表分页查询和详情元数据不读取大文件；预览文件通过对象存储/CDN 交付。
- 安全：上传凭证最小权限、短时有效，私有源文件无永久公开 URL。

## 15. 影响面

后续实施会影响：

- 后端 `design_assets` domain、管理 API、对象存储和异步任务。
- 管理端顶层 `/admin` 路由和导航分组；本任务不改动现有登录后默认落地页。
- SQLAlchemy model 和 Alembic migration。
- IAM 权限种子和角色默认权限。
- OpenAPI 导出与 `packages/api-client` 生成结果。
- 管理端路由、导航、页面、store/API 封装和 UI 契约校验。
- 后续阶段的家具布局响应、小程序 2D 资产加载、鸟瞰预览与场景编译。

阶段 A 不修改 SKU、物料、价格、库存和采购域，也不改变当前 AI-only 生产渲染供应商协议。

## 16. 待确认决策

实施前需要确认以下设计选择：

1. 第一阶段采用四项独立权限，还是暂时复用 `admin:config:write`；本设计推荐独立权限。
2. 生产设计资产是否确认以腾讯云 COS 为权威存储，而不是继续以 MinIO 为主存储；本设计推荐确认。
3. 阶段 A 是否接受运营只上传已加工文件；本设计推荐接受，自动加工延后到阶段 D。
4. `plan_2d` 首发格式是否同时支持 PNG/WebP；本设计推荐两者入库，交付优先 WebP。
5. 已发布 `plan_2d/preview` 是否允许不可变 CDN 公读；本设计推荐沿用现有存储访问策略，默认私有审核、
   发布后按环境配置交付。
