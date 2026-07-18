# ASSET-001 设计资产与 PBR 材质领域骨架实施计划

- 日期：2026-07-18
- 任务编号：ASSET-001
- 任务名称：设计资产与 PBR 材质领域骨架
- 状态：进行中
- 当前阶段：计划待确认，尚未开始功能开发
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 前置任务：[SCENE-001 SceneSpecV1 契约与影子 Builder](2026-07-18-task-scene-001-scenespec-v1-shadow-builder-implementation-plan.md)
- 关联任务：[SCENE-002 SceneSpecSnapshot 持久化与渲染场景冻结绑定](2026-07-18-task-scene-002-scenespec-snapshot-binding-implementation-plan.md)

## 1. 任务目标

建立与现有 `RenderAsset`、供应链 `MaterialSku` 解耦的设计资产目录骨架，为后续 StyleKit、SceneCompiler 和 PBR 渲染器提供稳定的资产身份、版本、LOD、许可证和质量状态。

本任务只建立后端领域模型、内部服务、迁移与种子数据，不让当前 SceneSpec 自动解析资产，不切换微信小程序或 worker 的消费路径，不新增对外管理 API。

完成后应具备以下最小闭环：

- 设计家具 GLB 可以登记为 `DesignAsset`，并拥有独立 preview/render LOD 记录；
- PBR 材质可以登记为 `PbrMaterialAsset`，并通过独立绑定表关联现有 `MaterialSku`；
- 资产在许可证、质量、尺寸和内容 hash 未齐备前不能进入 active 状态；
- 当前小程序引用的 11 个家具 GLB 以明确的 draft/unverified 状态幂等导入目录；
- 下游只能通过租户隔离的服务读取可用资产，不能把数据库行、COS 文件名或供应链 SKU 当作 SceneSpec 资产身份。

## 2. 第一性架构决议

### 2.1 资产身份与渲染产物分离

- `DesignAsset` 表示可放入三维场景的设计对象，例如沙发、床、柜体；
- `PbrMaterialAsset` 表示可赋给表面的 PBR 材质，例如地板、墙漆、瓷砖；
- 现有 `RenderAsset` 表示渲染任务生成的图片结果，保持不变；
- 三类对象不得共表或复用 ID，避免“输入资产”和“输出图片”语义混淆。

### 2.2 设计资产与供应链商品解耦

- 本任务不把家具 GLB 直接绑定到 `MaterialSku`；现有物料域描述施工/供应链商品，不是家具商品目录；
- `MaterialAssetBinding` 只连接 `PbrMaterialAsset` 与现有 `MaterialSku`；
- 未来如需家具商品映射，应新增独立商品绑定，不复用本任务的材质绑定字段。

### 2.3 LOD 使用独立子表

`DesignAssetLod` 每行表示一个可独立校验和替换的文件版本：

- `preview`：小程序或快速预览使用；
- `render`：服务端确定性渲染使用；
- 同一资产、用途和内容版本只允许一条记录；
- URI、内容 hash、字节数、三角面数和顶点数属于 LOD，不放在资产主表；
- draft LOD 可以暂缺 hash/网格统计，但 active 资产必须通过激活校验。

### 2.4 版本字段分工

- `TenantScopedBase.version` 继续表示数据库记录版本；
- 资产内容身份使用单独的 `content_version`，不得用更新时间替代；
- LOD 和纹理内容以 SHA-256 hash 作为最终可追溯依据；
- 后续 SceneSpec/manifest 只能引用资产 ID + content version，不能只引用可变 URL。

### 2.5 种子资产默认不可生产使用

当前小程序的 GLB 位于 COS，仓库内没有可审计的源文件、许可证证明、真实尺寸和预计算 hash。因此导入时必须：

- `status = draft`；
- `license_status = unverified`；
- `quality_status = pending`；
- 保存现有 COS source URI 和小程序原生朝向偏移；
- 不伪造许可证、物理尺寸、包围盒、hash 或 render LOD；
- 不在 Alembic migration、应用启动或测试中下载远程 GLB。

只有后续离线审核补齐许可证、尺寸、hash、拓扑指标并通过质量闸后，服务才允许切换为 active。

## 3. 本次范围

### 3.1 包含

- 新增 `design_assets` 领域包、SQLAlchemy models、内部 schemas/constants 和 catalog service；
- 新增 Alembic migration，创建设计资产、LOD、PBR 材质和 SKU 绑定表；
- 在现有 metadata 聚合入口注册新领域 models；
- 实现租户隔离读取、状态流转校验、active 资产解析和 SKU 材质解析；
- 实现当前小程序 11 个 GLB 元数据的固定种子 manifest 与幂等 seed service/CLI；
- 覆盖 model、约束、租户隔离、激活闸、绑定完整性、种子幂等和 migration 测试；
- 同步总体迁移计划与 MVP 主计划状态。

### 3.2 不包含

- 下载、复制、转换、压缩或重新上传 COS GLB；
- 自动计算 GLB 尺寸、包围盒、三角面数、hash 或许可证；
- 新增资产管理端 API/UI；
- 修改微信小程序 `furniture-models.ts` 或切换其模型 URL 来源；
- 修改 SceneSpec Builder，将 `unresolved` 家具自动解析为 `asset_id`；
- StyleKit、SceneCompiler、preview GLB、PBR 渲染、G-buffer 或 AI 增强；
- 新建家具商品域或改变现有 `MaterialSku`、报价、算量和供应链契约；
- 修改 OpenAPI 或生成的 API client。

## 4. 数据模型设计

### 4.1 `design_assets`

使用 `TenantScopedBase`，建议字段：

- `code`：租户内稳定业务编码；
- `name`、`semantic_category`、`asset_kind`；
- `content_version`：资产内容版本；
- `status`：`draft | active | retired | blocked`；
- `license_status`：`unverified | verified | restricted`；
- `license_name`、`license_source_url`、`source_uri`、`source_registry`；
- `quality_status`：`pending | passed | failed`；
- `width_mm`、`depth_mm`、`height_mm`：draft 可空，active 必填且大于 0；
- `default_orientation_deg`；
- `anchor_json`、`bounding_box_json`、`thumbnail_url`；
- 租户内 `(tenant_id, code)` 唯一，按租户、语义类别和状态建索引。

### 4.2 `design_asset_lods`

使用 `TenantScopedBase`，建议字段：

- `design_asset_id` FK；
- `purpose`：`preview | render`；
- `format`：首版只接受 `glb`；
- `content_version`；
- `uri`、`content_hash`、`byte_size`；
- `triangle_count`、`vertex_count`；
- `quality_status`；
- `(tenant_id, design_asset_id, purpose, content_version)` 唯一；
- 服务层校验 LOD 与主资产 tenant 一致。

### 4.3 `pbr_material_assets`

使用 `TenantScopedBase`，建议字段：

- `code`、`name`、`semantic_category`、`content_version`；
- `status`、`license_status`、`quality_status`；
- `base_color_uri`、`normal_uri`、`roughness_uri`、`metallic_uri`、`ao_uri`；
- `texture_set_hash`；
- `physical_width_mm`、`physical_height_mm`；
- `render_params_json`；
- 许可证/source 字段与 DesignAsset 同语义；
- 租户内 `(tenant_id, code)` 唯一。

纹理 URI 除 base color 外可空，以支持非金属或常量参数材质；active 状态必须通过服务层定义的最低完整性检查。

### 4.4 `material_asset_bindings`

使用 `TenantScopedBase`，建议字段：

- `material_sku_id` FK → `materials_skus.id`；
- `pbr_material_asset_id` FK → `pbr_material_assets.id`；
- `status`：`active | inactive`；
- `is_primary`；
- `(tenant_id, material_sku_id, pbr_material_asset_id)` 唯一；
- 服务层校验 binding、SKU 和 PBR asset 三者 tenant 一致；
- 同一 SKU 最多一个 active primary binding，由服务和数据库可表达约束共同保证。

## 5. 激活与读取不变量

### 5.1 DesignAsset 激活闸

切换为 active 前至少要求：

- 许可证状态为 verified，并记录许可证名称或来源；
- 质量状态为 passed；
- 真实宽、深、高均大于 0；
- preview 与 render 两种 GLB LOD 均存在、质量通过，且 `content_version` 与主资产一致；
- 两种 LOD 均具备 SHA-256 content hash；
- 所有 LOD 与主资产 tenant 一致；
- source URI、content version 和默认朝向可追溯。

### 5.2 PbrMaterialAsset 激活闸

切换为 active 前至少要求：

- 许可证 verified、质量 passed；
- base color URI、texture set hash 和物理平铺尺寸有效；
- PBR 参数是可 JSON 序列化的有限值；
- 不要求所有可选纹理贴图同时存在。

### 5.3 Resolver 读取规则

- 默认 resolver 只返回 `active + passed + verified` 的未删除资产；
- draft 种子只能通过显式管理/审计读取，不得被编译器误用；
- 跨租户查询统一返回 not found，不泄露资产存在性；
- SKU 解析只返回同租户 active primary binding 对应的 active PBR asset。

## 6. 当前小程序 GLB 种子边界

种子 manifest 固定覆盖以下 11 个现有模型文件：

```text
closet_m34223
coffee_table_marina
designer_vessel_on_wooden_vanity_unit
dlx_-_wooden_sideboard
dining_set
double_bed_3
lamp
low_poly_bedside_table
sofa
toilet
tv_stand_merlin
```

数据来源为：

- 文件名与朝向：`apps/wechat-miniapp/miniprogram/lib/gltf/furniture-models.ts`；
- URI 基址：`apps/wechat-miniapp/miniprogram/config/env.ts`；
- 当前固定基址：`https://wj-control-pic-1255807932.cos.ap-guangzhou.myqcloud.com/models/`。

种子规则：

- 稳定 ID/业务 code 不依赖数据库自增值；
- 每个模型建立一个 draft `DesignAsset` 和一个 draft preview `DesignAssetLod`；
- 重复执行不新增重复行，不覆盖人工补齐的许可证、尺寸或质量状态；
- seed manifest 变化必须显式新增 content version，不静默改写旧版本；
- 测试只检查 manifest 和数据库结果，不访问 COS 网络。

## 7. 计划涉及文件

预计新增：

```text
apps/api/app/domains/design_assets/__init__.py
apps/api/app/domains/design_assets/constants.py
apps/api/app/domains/design_assets/models.py
apps/api/app/domains/design_assets/schemas.py
apps/api/app/domains/design_assets/service.py
apps/api/app/domains/design_assets/seed.py
apps/api/app/db/migrations/versions/260718_design_asset_catalog.py
apps/api/scripts/seed_design_assets.py
apps/api/tests/domains/design_assets/__init__.py
apps/api/tests/domains/design_assets/test_models.py
apps/api/tests/domains/design_assets/test_service.py
apps/api/tests/domains/design_assets/test_seed.py
```

预计修改：

```text
apps/api/app/db/models.py
apps/api/tests/db/test_models.py
docs/superpowers/plans/2026-07-18-scene-first-rendering-migration-implementation-plan.md
docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md
docs/superpowers/plans/2026-07-18-task-asset-001-design-asset-pbr-material-domain-implementation-plan.md
```

只读复用：

```text
apps/api/app/domains/identity/base.py
apps/api/app/domains/material/models.py
apps/wechat-miniapp/miniprogram/lib/gltf/furniture-models.ts
apps/wechat-miniapp/miniprogram/config/env.ts
```

## 8. 开发步骤

- [ ] 步骤 1：先补失败测试，冻结状态枚举、表名、字段、索引、唯一约束、FK 和 metadata 注册要求；
- [ ] 步骤 2：实现领域 models 与 Alembic migration，确保 upgrade/downgrade 顺序和现有 `MaterialSku` FK 正确；
- [ ] 步骤 3：实现 catalog service 的租户隔离读取、状态流转、DesignAsset/PBR 激活闸和绑定完整性校验；
- [ ] 步骤 4：实现 11 个小程序 GLB 的固定 draft manifest、幂等 seed service 和显式 CLI，不下载远程文件；
- [ ] 步骤 5：补齐旧 seed 重跑、人工补齐字段不被覆盖、跨租户、已删除行、primary binding 和非法激活测试；
- [ ] 步骤 6：验证当前 SceneSpec、RenderAsset、worker、小程序、MaterialSku 和 OpenAPI 均未改变；
- [ ] 步骤 7：运行受影响 pytest、ruff、Alembic、OpenAPI drift 与差异检查；
- [ ] 步骤 8：全部验证通过后同步更新任务级计划、总体迁移计划和 MVP 主计划，并指定 STYLE-001 为下一项。

## 9. 测试与验证

至少执行：

```sh
cd apps/api && uv run pytest -q \
  tests/domains/design_assets \
  tests/domains/material/test_material_models.py \
  tests/db/test_models.py

cd apps/api && uv run ruff check \
  app/domains/design_assets \
  app/db/models.py \
  app/db/migrations/versions/260718_design_asset_catalog.py \
  scripts/seed_design_assets.py \
  tests/domains/design_assets \
  tests/db/test_models.py

cd apps/api && uv run alembic upgrade head
npm run check:openapi-drift
git diff --check
```

迁移 downgrade 必须在一次性测试数据库中验证：

```sh
cd apps/api
uv run alembic downgrade 260718_scene_spec
uv run alembic upgrade head
```

不得在共享开发库、测试库或生产库执行上述 downgrade 验证。

必要断言：

- 四张新表、全部 FK、唯一约束和索引与 model 一致；
- migration 的 down revision 为 `260718_scene_spec`；
- 租户 A 无法读取或绑定租户 B 的资产/SKU；
- draft/unverified/pending 资产不能被 active resolver 返回；
- 缺许可证、真实尺寸、质量结果、preview LOD 或 hash 的资产不能激活；
- 同一 SKU 不会出现两个 active primary binding；
- 11 个 GLB seed 首次导入数量正确，重复执行数量不变且不覆盖人工审核字段；
- seed 和测试不发起网络请求；
- `RenderAsset`、SceneSpec canonical hash、现有 MaterialSku API 和 OpenAPI 不漂移。

## 10. 上下游影响

### 上游

- SCENE-001/SCENE-002 提供稳定 SceneSpec 和快照身份，但本任务不回写其 `asset_id`；
- 现有 `MaterialSku` 仅作为 PBR 材质绑定目标，不修改其表结构；
- 小程序家具 registry 只作为 seed 元数据来源。

### 下游

- STYLE-001 使用 active DesignAsset/PbrMaterialAsset 组装结构化 StyleKit；
- COMPILER-001 按资产 ID、content version 和 LOD purpose 解析 preview/render 文件；
- RENDER-001/002 使用经过许可证和质量审核的 render LOD/PBR 纹理；
- 后续资产管理 UI/API 可以复用 catalog service 和状态流转规则。

### 回滚边界

- 当前 worker、小程序和 SceneSpec 不读取新表，migration 回滚不会影响现有正式渲染；
- seed 只写 draft 数据，不切正式流量；
- 删除新表前需确认下游 STYLE/COMPILER 尚未开始引用。

## 11. 风险与处理

| 风险 | 处理 |
| --- | --- |
| 把 `RenderAsset` 与设计资产混为一谈 | 使用独立领域包和表名，不改现有渲染结果模型 |
| 用 MaterialSku 承载 PBR/GLB 技术字段 | 通过 `MaterialAssetBinding` 解耦，不污染供应链核心模型 |
| COS 文件来源和许可证未知却进入生产 | seed 固定 draft/unverified/pending，active resolver 强制许可证与质量闸 |
| migration 或 seed 访问外部网络 | migration 只建表；seed 只写 manifest 元数据；测试禁止网络 |
| 可变 URL 导致结果不可追溯 | active LOD/PBR 必须记录 content version 与 SHA-256 hash |
| 租户 FK 跨域串数据 | service 校验关联对象 tenant，一律 tenant-scoped 查询 |
| seed 重跑覆盖人工审核结果 | 仅按稳定 code 创建缺失记录，不更新已存在审核字段 |
| 过早修改小程序或 SceneSpec | 本任务无外部 API、无小程序改动、无解析接线 |

## 12. 完成定义

- [ ] 独立任务级计划已确认；
- [ ] DesignAsset、DesignAssetLod、PbrMaterialAsset、MaterialAssetBinding model 与 migration 一致；
- [ ] catalog service 覆盖租户隔离、激活闸、resolver 和绑定完整性；
- [ ] 11 个现有小程序 GLB 以 draft/unverified/pending 状态幂等导入；
- [ ] 未伪造许可证、尺寸、hash、拓扑或 render LOD；
- [ ] 未修改外部 API、生成 client、小程序消费和正式 worker；
- [ ] migration upgrade 及一次性数据库 downgrade/upgrade 验证通过；
- [ ] 受影响 pytest、ruff、OpenAPI drift 和 `git diff --check` 通过；
- [ ] 本计划、总体迁移计划和 MVP 主计划状态真实同步；
- [ ] 交付说明记录关键文件、迁移风险、种子边界和遗留事项。

## 13. 计划确认要求

本文件确认前不开始功能开发。确认时重点检查：

1. 是否接受四表拆分和 `DesignAssetLod` 独立建模；
2. 是否接受当前 11 个 COS GLB 仅以 draft/unverified/pending 导入；
3. 是否接受本任务不新增资产管理 API/UI、不修改小程序和 SceneSpec 解析；
4. 是否接受 `MaterialAssetBinding` 首版只连接 PBR 材质与 `MaterialSku`。
