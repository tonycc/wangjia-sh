# @tonycc/api-client

AI 装修渲染平台的版本化 API 契约包。包内只包含：

- `openapi.json`：由 FastAPI 后端导出的 OpenAPI 契约。
- `src/generated/schema.d.ts`：由 `openapi-typescript` 生成的 TypeScript 类型。

不包含任何密钥、后端实现或运行时逻辑；消费方应以 `import type` 方式引用。

## 0.26.0 本地候选合同（换个角度，未发布）

`POST /api/v1/plan-render-cameras` 请求新增可选 `candidate_count`（1–4，缺省 1），响应每个房间新增 `candidates`：按自动取景得分排序、站位相距 ≥1.5 m 或视线朝向相差 ≥45° 的候选机位，第一个即 `camera`；眼高、注视高度与视场角沿用自动取景参数。小程序「换个角度」选中候选后将其作为 `/plan-render-jobs` 的 `camera` 提交。均为新增，旧字段不变；小程序精确消费本地 `vendor/tonycc-api-client-0.26.0.tgz`，不发布 registry。

## 0.25.0 本地候选合同（房间机位预览，未发布）

新增 `POST /api/v1/plan-render-cameras`：提交户型方案文档与可选的房间 ID 列表（缺省为全部房间），逐房间返回服务端自动取景的机位（`PlanRenderCamera`，文档世界毫米），与 `/plan-render-jobs` 不传 `camera` 时使用的机位一致；不建单、不扣额。单个房间无法取景时 `camera` 为空并给出 `error_code`（如 `document_room_missing`、`document_room_unrenderable`、`no_safe_camera`），不影响其余房间。小程序据此在本机绘制各房间视角缩略图。纯新增，旧接口不变；小程序精确消费本地 `vendor/tonycc-api-client-0.25.0.tgz`，不发布 registry。

## 0.24.0 本地候选合同（方案效果图，未发布）

新增 `POST /api/v1/plan-render-jobs`：提交户型方案文档、房间 ID、风格与可选机位，为单个房间建一个效果图任务（扣 1 次额度，支持 `Idempotency-Key`），响应沿用 `RenderJob`。机位缺省时服务端自动取景。错误响应 `detail` 为 `{code, message}`，稳定错误码见平台计划 RENDER-DOC §5.1。`RenderScene` 新增可选字段 `plan_room_id`，供小程序把任务映射回编辑器房间。均为新增，旧接口不变；小程序精确消费本地 `vendor/tonycc-api-client-0.24.0.tgz`，不发布 registry。

## 0.23.0 本地候选合同（户型导入修复，未发布）

户型搜索、小区搜索和地区列表统一要求微信用户登录，匿名请求返回 401；请求与响应字段不变。小程序先切换为携带登录凭证，并传递所选户型摘要，再开启服务端鉴权；旧匿名客户端须更新。管理端没有调用这些 C 端检索接口。小程序精确消费本地 `vendor/tonycc-api-client-0.23.0.tgz`，本次不发布 registry。

结构缓存采用 24 小时刷新和无效结构拒绝策略，不改写既有快照；公共来源结构的读取仍要求登录，私有编辑正文仍由方案文档归属校验保护。

## 0.22.0 本地候选合同（M3，未发布）

删除旧布局 GET/PUT、改墙、render-bindings/prepare、预览产物及渲染建单接口和专用 schema；结构快照不再返回改墙谱系字段。方案文档、户型导入、历史任务读取/列表/重试/额度退回保持可用。此版本为破坏性升级，旧客户端不能与清理后的服务端混用。

小程序先停止旧接口调用，再随平台切换；管理端同步删除谱系展示。小程序精确消费本地 `vendor/tonycc-api-client-0.22.0.tgz`。契约从后端导出并通过生成脚本产生类型，未发布 registry。发布和生产迁移仍单独确认。

## 使用方式

微信小程序等外部消费方在 `devDependencies` 中固定**精确版本**：

```json
{
  "devDependencies": {
    "@tonycc/api-client": "0.5.0"
  }
}
```

```ts
import type { components, paths } from "@tonycc/api-client";
```

约束：

- 禁止使用 `*`、`latest` 或浮动版本范围。
- 仅使用 `import type`，本包不提供运行时导出。
- 包发布在 GitHub Packages（`npm.pkg.github.com`）。安装方必须是已在包设置中获得
  包级 Read 授权的账号（仅有 PAT scope 而无包级授权会 403），并使用其个人
  `read:packages` 凭据通过环境变量 `CONTRACT_PACKAGE_READ_TOKEN` 注入；CI 使用
  workflow 内置短期 `GITHUB_TOKEN`（需在包设置中授予对应仓库 Actions 读取权限）。

## 消费端 registry 配置

`@tonycc` scope 默认会请求 npmjs.org，消费仓库必须将 scope 映射到 GitHub
Packages。将本包根目录的 `.npmrc.example` 复制为消费仓库根目录的 `.npmrc`：

```ini
@tonycc:registry=https://npm.pkg.github.com
//npm.pkg.github.com/:_authToken=${CONTRACT_PACKAGE_READ_TOKEN}
```

- `.npmrc` 模板不含明文凭据，可以提交；Token 通过环境变量
  `CONTRACT_PACKAGE_READ_TOKEN` 注入。
- 本地开发：开发者在 shell 环境或本地未跟踪的配置中导出该变量。
- CI：将 Token 配置为最小权限只读 Secret，并在 workflow 中注入环境变量。
- 配置完成后，`npm ci` 才能解析该私有包；独立仓库的隔离验证必须覆盖这一点。

## 版本升级规则

遵循 semver，版本一经发布不可覆盖、不可删除。破坏性判定与递增档位按当前所处
版本线区分：

- **补丁（patch）**：文档、注释或不改变类型的元数据修正。**不承载任何契约变更**。
- **0.x 版本线（开发期）**：删除字段、修改字段名/类型、改变状态语义、新增必填
  字段、既有枚举值集合的任何增删等**破坏性契约变更递增 minor**（0.x 视为开发期，
  minor 即可承载破坏性，无需升 major）。
- **>=1.0.0 稳定版**：上述破坏性变更必须递增 **major**；向后兼容变更（新增接口、
  新增可选字段）递增 minor。

响应枚举扩展同样视为破坏性变更：小程序端以穷举 `Record` 映射状态，旧版本收到
新增枚举值会得到未定义文案；只有在客户端建立明确的未知值兜底与开放枚举契约后，
才可经评审按 minor 处理。

破坏性变更必须先完成服务端兼容（同时支持线上版与待发布版小程序契约），
再发布新版本；旧版本只有在确认不再有受支持客户端消费后才能停止维护。

任何 `openapi.json` 或 `src/generated/` 的变更都必须同步递增 `package.json`
的 `version`（CI 的 `check:version-bump` 会强制检查，按上述 0.x / 稳定版规则判定）。

## 发布流程

1. 按生成流程更新契约（禁止手工编辑 `src/generated/*`）：

   ```sh
   (cd apps/api && uv run python scripts/export_openapi.py)
   npm --workspace packages/api-client run generate
   ```

2. 递增 `packages/api-client/package.json` 的 `version`，并在本文件变更记录中
   新增对应条目。
3. 本地验证：`typecheck`、`check:openapi-drift`、`check:contents`。
4. 合并到 `main` 后，由发布负责人创建 tag：`contract-v<version>`
   （例如 `contract-v0.1.0`），触发 `contract-package-publish.yml` 发布。
   发布安全约束：
   - tag 指向的提交必须已合入受保护的 `main`，workflow 会校验祖先关系，
     防止未审查分支通过 tag 获得发布权限；
   - 发布 job 使用受保护 Environment `contract-release`，需在仓库 Settings →
     Environments 中配置 required reviewers（发布管理员）后才可运行；
   - 仓库应通过 Rulesets 限制 `contract-v*` tag 的创建权限（仅发布管理员）。
5. 发布凭据使用受保护 CI Secret `CONTRACT_PACKAGE_PUBLISH_TOKEN`
   （缺省时回退到 workflow 内置 `GITHUB_TOKEN`），不在仓库或 `.npmrc`
   中保存明文凭据。

## 变更记录

### 0.16.0（2026-09-11，本地候选，未发布）

- 结构快照新增可选 `room_ceilings`，提供逐房顶面开闭、标高、来源和规则版本；后端从本房边界统一解析，预览与冻结任务共用同一事实。
- SceneRoom 新增可选 `ceiling`，SceneWall 新增可选 `bottom_mm` / `top_mm`；历史冻结记录中缺省字段不改变 canonical hash。
- 旧客户端可忽略新字段；新客户端遇到旧后端或旧缓存缺少顶面事实时保持开放，不猜测封顶。发布顺序为后端兼容接口先行、小程序随后。

### 0.13.0（2026-09-08，本地候选，未发布）

- 纳入统一类别/空间上下文、安装底高与支撑、独立桌椅组合关系及保存并发校验契约。
- 小程序必须保留新增字段并正确处理安装高度、组合和保存条件，不能仅升级类型包。当前旧客户端尚未完成兼容验收，不得据此发布新行为。
- 按 0.x 契约规则递增 minor；完成跨仓与历史输入兼容验证后，仍需另行授权发布及部署。

### 0.12.0（2026-09-07）

- 增加场景资产绑定响应中的可选 `required_category`，用于标识 slot 的标准物品类别需求。
- 重新生成 OpenAPI 与 TypeScript 类型；保持旧客户端可忽略该可选字段。

### 0.11.1（2026-09-01）

- 修复消费仓库中的 `0.11.0` 本地归档未包含 `allow_partial` 查询参数生成类型的
  问题，重新生成并打包完整契约；不改变服务端接口语义。
- 消费方应切换到新的 `0.11.1` 归档，不得覆盖已经分发的 `0.11.0` 包。

### 0.11.0（2026-09-01）

- `GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout` 新增可选查询参数
  `allow_partial`（默认 `false`）和成功响应字段 `failed_rooms`。只有调用方
  显式传入 `allow_partial=true` 时，单个空间已证明无解才返回其它成功空间
  及结构化失败诊断。
- 求解器模型/终态校验错误、所有空间均无解或可重试超时仍沿用原错误响应；
  `PUT .../layout` 始终要求整户求解成功后才提交。
- 旧客户端不传 `allow_partial` 时保持原有状态码与完整布局语义；新客户端
  开启后必须显式消费 `failed_rooms`，不得把 `rooms` 子集当作完整布局。

### 0.10.1（2026-08-27）

- 明确 `actual_coverage` 与 `target_coverage` 是每个房间成功响应必带的质量指标，
  修正生成类型中的可选性，不改变运行时字段或接口语义。

### 0.10.0（2026-08-27）

- 户型布局响应新增 `solver_type`、目录/规则版本、房间实际/目标占地率和可选家具
  跳过原因，便于客户端确认 CP-SAT + Shapely 是否生效并展示可解释诊断。
- 仅新增成功响应字段，不删除既有字段或路径；按契约包规则递增 minor
  （0.9.0 → 0.10.0）。

### 0.9.0（2026-08-27）

- 户型布局、渲染绑定 prepare、免费预览和渲染建单接口正式声明
  `LayoutSolverErrorResponse`：错误明细统一包含 `code`、`message`、`room_id` 和
  `retryable`，并覆盖 422/503 响应，客户端无需再猜测未声明的错误体。
- 仅新增错误响应 schema 与既有端点的响应声明，不删除成功响应字段或路径；按契约
  包规则递增 minor（0.8.0 → 0.9.0）。

### 0.8.0（2026-08-25）

- 户型搜索破坏性变更（小程序需升级后消费）：
  - `GET /../development/api-integration/v1/floorplans/search` 响应由 `FloorPlanSearchResult[]` 改为
    `FloorPlanSearchResponse`（含 `total`、`start`、`num`、`items`）；
  - 选中小区后按「城市 `area_id` + 小区名关键词」搜索，不再用 `community_id`
    精确限定酷家乐结果（与酷家乐平台一致）；
  - 缺少可解析的 `keyword`/`area_id` 时返回 422，避免无约束的宽搜。
- `PrepareSlotBinding` 增加 `default_orientation_deg`（默认 `0`），与冻结 SceneSpec /
  AI 控制图摆放共用，便于小程序 preview LOD 朝向对齐。
- 以上属 0.x 版本线的破坏性契约变更，按 minor 递增（0.7.0 → 0.8.0）。

### 0.7.0（2026-08-24）

- BINDING-CONTEXT-001-C 强制切换（小程序需升级后消费）：
  - `CreateRenderJobRequest.binding_preparation_token` 由可选改为必填；
  - 删除 `CreateRenderJobRequest.asset_bindings` 字段及 schema
    `SlotAssetBinding`、`ResolvedSlotBinding`、`UnresolvedSlotBinding`；
  - 删除 `LayoutAssetBinding.binding_token`、`PreviewManifest` 逐 slot
    `binding_token` 与相关签发（bnd1 清理）；
  - 渲染建单仅接受 bnd2 binding-set token，无 `None` 重解析兼容路径。
- 随 STYLE-COVER-001-P3 旧契约清理的破坏性项（R1 双读回退到期移除）：
  - 删除路径 `/../development/api-integration/v1/style-templates/{template_id}`（租户删除入口收敛）；
  - 删除字段 `CreateStyleReferenceAssetRequest.license_status`、
    `StyleReferenceAsset.quality_status`、`StyleReferenceAsset.license_status`、
    `UpdateStyleReferenceAssetRequest.quality_status`、`UpdateStyleReferenceAssetRequest.license_status`；
  - 删除 schema `StyleCode`，`StyleTemplate.code` 类型变更；
  - 枚举值变更 `DesignAssetArtifactProfileView.purpose`（响应枚举扩展，视为破坏性）；
  - 新增必填字段 `PreviewManifestResponse.compiler_version`。
- 以上属 0.x 版本线的破坏性契约变更，按 minor 递增（0.6.0 → 0.7.0）。

### 0.6.0（2026-08-24）

- 新增 prepare 接口 `POST /../development/api-integration/v1/structure-snapshots/{snapshot_id}/render-bindings/prepare`：
  服务端创建短期 `RenderBindingPreparationSnapshot` 并签发单个 `binding_preparation_token`
  （bnd2 binding-set），客户端不再回传逐 slot hash。响应含 `structure_snapshot_id`、
  `layout_revision`、`style_template_id` 渲染上下文，以及带客户端安全签名预览 LOD
  （`preview_lod_url`）的公开 `slot_bindings`，不暴露内部 hash/path。
- `CreateRenderJobRequest` 新增可选 `binding_preparation_token`：提交时服务端
  fail-closed 校验（风格/结构/房间范围/布局/solver/resolver context/产物身份任一漂移
  → 422），成功后原子消费 token。与 `asset_bindings` 互斥。
- 风格模板新增公开封面读取：`StyleTemplate` 增加 `cover_image_url`、`cover_content_hash`，
  全局 cover asset 成为唯一事实源（STYLE-COVER-001）。
- 0.6.0 为 0.5.0 的兼容超集：仅新增能力，不删除 0.5 已发布的路径、字段与枚举，
  R1 保留 legacy 封面双读与 `asset_bindings=None`/bnd1 兼容层。

### 0.5.0（2026-08-18）

- 渲染任务创建 `CreateRenderJobRequest.asset_bindings` 改为**判别联合**
  `ResolvedSlotBinding | UnresolvedSlotBinding`（按 `status` 判别），删除
  `design_asset_version_id`，新增必填 `binding_token`：客户端在预览/布局页所见
  绑定原样回传，服务端 fail-closed 校验（重派生/换版/上下文变化/资产下线 → 422）。
  `status` 为判别字段、显式必填（无默认值）。
  `asset_bindings` 三态：`null`=未提交（服务端补解析，非所见即所得）；非 null 必须
  逐 slot 完整覆盖（含 resolved/unresolved），空数组仅当渲染范围内无家具 slot。
- 布局/预览绑定下发 `binding_token`（`LayoutAssetBinding`、编译预览
  `PreviewManifestResponse.furniture_bindings` 为 `DesignAssetBindingResponse[]`，
  token 必填非空）；token 为上下文签名凭证，不进入任何内容指纹 hash。
- 任务详情 `RenderControlMapArtifact` 增加可选 `map_id`/`order`，图片 URL 读取
  留痕中的实际上传 `object_path`（同 role 多图不再互相覆盖）。
- 布局/预览绑定增加可选 `derivation_job_id`：编译与布局解析时钉定派生任务，
  token 签发按该 job 装载完整产物快照，禁止按展示 LOD hash 反查。
- 以上属 0.x 版本线的破坏性契约变更，按 minor 递增（0.4.0 → 0.5.0）。

### 0.2.0（2026-08-16）

- 新增免费 3D 预览接口 `POST /../development/api-integration/v1/structure-snapshots/{snapshot_id}/preview-artifact`
  （不建渲染任务、不扣额度、不触发 AI），请求体含 `room_id`。
- manifest `DesignAssetBinding` 新增三个**可选**产物字段（向后兼容）：
  `plan_2d`（俯视 2D）、`preview_lod1`（标准 3D，≡既有 `preview_lod`）、
  `preview_lod2`（轻量 3D）。存量资产缺 `plan_2d`/`preview_lod2` 时字段为 `null`，
  不改变 `resolved` 状态。
- 兼容字段 `preview_lod`（≡`preview_lod1`）与 `render_lod` 保留，语义不变。
- 场景编译器版本升级为 `scene-compiler-v8`，旧编译产物按需重编译。
- 均为新增接口 / 新增可选字段，属向后兼容的 minor 变更。

### 0.1.0（2026-08-11）

- 首个可审计契约版本，随微信小程序独立仓库迁移（WX-REPO-001）发布。
- 包名由 workspace 内部的 `@ai-interior/api-client` 更名为 `@tonycc/api-client`，
  类型内容与 `main` 分支当前 OpenAPI 契约一致。

### 0.17.0：布局质量提示

`RoomLayoutView.quality_warnings` 为默认空数组的兼容新增字段，说明模型尺寸受限、紧凑规格回退或覆盖率降级。旧客户端可忽略；新客户端缺失字段时按空数组处理。家具几何仍与 3D 模型使用同一尺寸来源。

### 0.18.0：设计资产适用空间

- 设计资产创建、更新与读取契约增加 `applicable_room_type_codes`；空数组表示全部空间通用。
- 设计资产读取契约增加 `classification_editable`，用于明确源模型入库前可编辑、入库派生后锁定的边界。
- 语义类别目录增加 `room_types` 标准空间词表，管理端不再从类别推荐关系反推可选空间全集。
- 资产匹配改为严格执行适用风格：选择某风格时只允许该风格绑定资产和通用资产，禁止其它风格资产兜底。
- 以上均为兼容新增字段，旧客户端可忽略；新客户端应从目录词表提交标准空间编码。
