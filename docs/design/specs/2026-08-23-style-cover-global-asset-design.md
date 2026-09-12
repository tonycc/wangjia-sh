# 风格模板全局封面资产与平台治理设计方案（#8）

状态：已定案，P0/P1 已完成，P2/P3 代码级进行中（R1/R2 发布与跨仓验收待外部环境）

总plans：[两项改造总plans](../plans/2026-08-23-style-binding-cover-remediation-rollout-plan.md)

## 1. 背景

风格模板 `StyleTemplate` 是全局目录，公开接口 `GET /../development/api-integration/v1/style-templates` 在没有租户上下文的情况下向小程序返回全部启用模板。当前封面却通过 `cover_reference_asset_id` 指向带 `tenant_id` 的 `StyleReferenceAsset`，形成以下冲突：

1. 任一租户管理员都可以把本租户参考图写入全局模板，后写租户覆盖先写租户。
2. C 端读取的是某个具体租户对象路径的签名 URL，但无法判断该租户。
3. 源参考图停用、删除或对象丢失会影响公开封面生命周期。
4. 当前全局 `StyleTemplate` 的创建、更新、启停也使用 tenant scope 的 `admin:config:write`，不仅封面，整个全局风格目录都缺少明确的平台所有权。
5. 当前设置和清除封面的 API 以租户参考图 `asset_id` 为操作对象；复制解耦后，源图删除会让清除入口失去目标。

封面必须从租户参考图中彻底剥离，成为平台拥有、独立生命周期、只用于展示的全局资产。

## 2. 设计目标

1. 全局风格模板及其封面只能由 platform subject 管理。
2. 租户管理员只能管理本租户的 AI 风格参考图，不能修改公开封面或全局模板。
3. 封面对象路径、数据库身份和生命周期不依赖任何租户资产。
4. 封面替换采用不可变内容资产和原子指针切换，避免覆盖对象和半完成状态。
5. Alembic 只处理数据库结构；COS/MinIO 对象复制由可重入 backfill 程序完成。
6. C 端获得稳定 `content_hash` 作为缓存身份，同时继续使用短期签名 URL 下载私有对象。
7. 全局封面永远不能进入 AI 渲染的风格参考图选择集合。
8. 方案必须同时支持本地 MinIO 和腾讯云 COS，不依赖本地文件系统路径。

## 3. 非目标

- 不把 StyleTemplate 改为租户级模板。
- 不让 C 端请求携带租户以选择不同封面。
- 不把全局封面作为 `StyleReferenceAsset` 的特殊租户行或使用伪租户 ID。
- 不在数据库 migration 中访问 COS/MinIO。
- 不在本任务引入封面审核流、多尺寸响应式图片或 CDN 图片处理服务。
- 不进行服务器并发压力或资源峰值测试；只做功能、权限、事务边界和存储适配验证。

## 4. 所有权与权限边界

### 4.1 全局资源

以下资源归平台所有：

- StyleTemplate 的创建、更新、启用和停用；
- 全局封面的上传、替换、清除和历史清理；
- 全局封面的授权来源与审计信息。

新增平台权限：

```text
platform:style:manage
```

该权限必须：

- 注册到 permission catalog；
- 默认授予 platform admin；
- 通过 `require_platform_permission("platform:style:manage")` 校验；
- 只接受 `subject_scope=platform`，不能使用 tenant membership token 代替；
- 在平台管理端提供独立入口。

### 4.2 租户资源

`StyleReferenceAsset` 继续保持 tenant scope：

- 租户管理员可以上传、启停和删除本租户参考图；
- 参考图继续供 AI 渲染按 `tenant_id + style_template_id + room_family` 选择；
- 租户页面只能只读查看全局模板基础信息，不能设置全局封面；
- 删除 `POST/DELETE /../development/api-integration/v1/admin/style-reference-assets/{asset_id}/cover` 的租户写能力。

现有全局 StyleTemplate 的 tenant 写路由也必须一并迁移到 platform scope，不能只修复封面而保留同类越权入口。

### 4.3 审计

全局写操作必须记录审计，不作为可选增强。复用现有支持 platform scope、target 和 payload diff 的审计基础设施，至少记录：

- `style_template.create/update/enable/disable`；
- `style_template.cover.set`；
- `style_template.cover.clear`；
- 操作者、client、trace、目标模板；
- 原 `active_cover_asset_id/content_hash` 与新值；
- 成功、冲突和失败结果。

审计 payload 不记录 base64 图片、签名 URL、对象存储凭证或其它敏感信息。

## 5. 数据模型

### 5.1 采用独立全局资产表

采用 `style_template_cover_assets`，不采用直接把 object path/hash 平铺到 `style_templates` 的方案。独立表可以表达不可变内容、来源、审计和延迟清理，也避免模板行出现半填充的对象元数据。

建议模型：

```text
StyleTemplateCoverAsset (global / PlatformBase)
├── id: String(36) PK
├── style_template_id: FK style_templates.id, not null
├── object_path: String(512), unique, not null
├── content_hash: String(64), not null
├── mime_type: String(64), not null
├── width: Integer, not null
├── height: Integer, not null
├── byte_size: Integer, not null
├── source_type: upload | promoted_reference | legacy_backfill
├── source_name/source_url/license_name: nullable
├── source_tenant_id: nullable provenance value, no FK
├── source_reference_asset_id: nullable provenance value, no FK
├── created_by_identity_user_id: nullable FK identity_users.id
├── created_at/updated_at
└── retired_at: nullable

StyleTemplate
└── active_cover_asset_id: nullable FK style_template_cover_assets.id, ON DELETE SET NULL
```

约束：

- 唯一约束 `(style_template_id, content_hash)`，相同内容重复提交时幂等复用。
- 服务层切换 active pointer 前必须验证 cover asset 属于同一 template。
- cover asset 内容创建后不可原地修改；替换封面创建或复用新行，再切换指针。
- `source_tenant_id/source_reference_asset_id` 只用于来源审计，不建立外键，源参考图删除不影响全局资产。
- `retired_at` 只表示已经离开 active pointer；对象实际删除由延迟 GC 完成。
- 重新启用历史 cover asset 时清空 `retired_at`；同一 asset 不能同时处于 active 和 retired 状态。
- 新上传和参考图晋升必须提供非空 `license_name` 或平台定义的内部版权声明；仅 legacy backfill 允许保留历史空值并进入迁移报告。

### 5.2 对象路径

最终对象使用不含租户的内容寻址路径：

```text
style-covers/{style_template_id}/{content_hash}.png
```

规则：

- 上传图片经 EXIF 方向处理并统一规范化为 PNG 后计算 SHA-256。
- 同一模板同一 hash 使用同一路径，写入应幂等。
- 对象保持 private，通过 `storage.signed_url` 下发。
- 写入 metadata 至少包含 `sha256`、`style-template-id` 和 schema version。
- 不覆盖不同 hash 的旧对象，不使用可变的 `current.png`。

## 6. 平台 API

### 6.1 全局模板管理

新增或迁移到：

```http
GET   /../development/api-integration/v1/platform/style-templates
POST  /../development/api-integration/v1/platform/style-templates
PATCH /../development/api-integration/v1/platform/style-templates/{template_id}
```

全部要求 `platform:style:manage`。租户侧可以保留只读 option/list 接口供选择风格，但不能暴露写操作。

### 6.2 直接上传全局封面

推荐默认入口：

```http
PUT /../development/api-integration/v1/platform/style-templates/{template_id}/cover
Authorization: Bearer <platform token>
Content-Type: application/json
```

请求示例：

```json
{
  "image_base64": "...",
  "mime_type": "image/png",
  "expected_cover_content_hash": null,
  "source_name": "现代简约封面",
  "source_url": null,
  "license_name": "内部授权"
}
```

`expected_cover_content_hash` 必填但可为 `null`，作为 compare-and-swap 前置条件：

- 当前无封面时客户端传 `null`；
- 当前有封面时传页面读取到的 hash；
- 当前值与预期不符返回 `409 style_cover_conflict`，防止两个平台管理员互相覆盖。

封面是低频、小文件的管理操作，可沿用服务端接收并规范化图片的实现，避免为本期单独引入上传会话子系统。大小、格式和尺寸限制与风格参考图保持同级约束，并在写 COS 前完成校验。

新上传必须提供版权/授权声明；服务端统一移除图片 EXIF 等非必要元数据，避免公开图片携带位置、设备或作者隐私信息。

### 6.3 清除封面

```http
DELETE /../development/api-integration/v1/platform/style-templates/{template_id}/cover
If-Match: <current-cover-content-hash>
```

清除操作按 template 定位，不再依赖源参考图是否存在。hash 不匹配返回 409；成功后只清空 active pointer，历史对象进入延迟清理，不同步删除。

### 6.4 可选的参考图晋升

如运营确需从租户参考图复用图片，可以后续增加平台专用入口：

```http
POST /../development/api-integration/v1/platform/style-templates/{template_id}/cover/promote
```

请求必须显式包含 `source_tenant_id`、`source_reference_asset_id` 和 `expected_cover_content_hash`。服务端以 platform 权限跨租户读取源资产，校验 active、模板归属、对象 hash 和授权信息后复制。该能力不能恢复到租户管理员页面，也不是首期必需条件。

## 7. 对象存储与数据库一致性

COS/MinIO 与数据库不存在分布式事务，运行时必须采用“不可变对象先完成，数据库后切换”的顺序：

1. 解码、规范化图片，计算 `content_hash`、尺寸和 byte size。
2. 写入内容寻址对象；已存在相同路径时执行 stat/hash 元数据核验后复用。
3. 对写入结果执行 `stat_object`，核对 byte size、content type 和 sha256 metadata。
4. 开启数据库事务并锁定 `StyleTemplate` 行。
5. 比较 `expected_cover_content_hash`，创建或复用 cover asset 行，切换 `active_cover_asset_id`。
6. 在同一数据库事务记录 audit event。
7. 提交后把旧 cover 标记 retired；达到保留期后由幂等 GC 删除非 active 对象。

失败语义：

- 对象写入失败：不写数据库。
- 对象成功但数据库失败：留下无引用内容寻址对象，不形成公开坏指针；由孤儿扫描/GC 回收。
- 数据库提交成功后旧对象清理失败：不影响新封面，通过重试队列或定时 GC 后续处理。
- 禁止先提交数据库路径再上传对象。

默认保留已替换封面 7 天，以覆盖签名 URL 过期、误操作恢复和部署回滚；保留期可配置。GC 删除前必须再次确认没有任何 `active_cover_asset_id` 引用。

## 8. C 端公开契约与缓存

`GET /../development/api-integration/v1/style-templates` 仍不需要租户上下文，并返回：

```json
{
  "id": "style-template-id",
  "code": "modern_minimal",
  "name": "现代简约",
  "description": "...",
  "cover_image_url": "https://signed-url",
  "cover_content_hash": "sha256-or-null"
}
```

约定：

- `cover_image_url` 保持兼容字段，值改为全局 cover object 的签名 URL。
- 新增可空 `cover_content_hash`，这是 additive OpenAPI 变更。
- 小程序以 `style_template_id + cover_content_hash` 作为本地缓存键；签名 URL 只用于下载，不作为内容身份。
- 封面变化时 hash 必须变化；同内容重复设置时 hash 保持不变。
- 签名失败时该模板仍返回，`cover_image_url=null`，服务端按 template/hash 记录错误并触发可观测告警。

不得向公开响应返回 `object_path`、来源租户、来源参考图、license 内部说明或操作者信息。

## 9. 与 AI 渲染的隔离不变量

全局封面是纯展示资产：

- `StyleReferenceAssetRepository.eligible_for_room` 只能查询 `style_reference_assets`；
- `style_template_cover_assets` 不具有 `room_family` 或 AI eligibility 状态；
- SceneSpec 的 `style_reference`、appearance delivery plan 和 AI prompt 输入不得读取全局封面；
- 设置、替换或清除封面不能改变同一渲染请求的参考图选择或渲染 input hash。

该不变量必须有回归测试，防止后续为了“复用图片”把公开封面误接入 AI 渲染主链路。

## 10. 数据迁移

现有 `260822_style_cover_image` 已进入 Git 历史，应默认视为可能已在某个环境执行，不直接重写。只有部署清单明确证明所有非一次性环境均未执行时，才可以在合并前重排迁移；默认实施以下 expand/backfill/contract 流程。

### 10.1 Expand migration（仅数据库）

1. 创建 `style_template_cover_assets`。
2. 给 `style_templates` 增加 `active_cover_asset_id`。
3. 保留 `cover_reference_asset_id` 和旧 relationship。
4. 读取路径改为新指针优先、旧外键兜底。

Alembic migration 不导入 Storage、不读取环境存储凭证、不访问网络。

### 10.2 可重入 backfill

提供独立命令，例如：

```sh
cd apps/api && uv run python scripts/backfill_style_template_covers.py --dry-run
cd apps/api && uv run python scripts/backfill_style_template_covers.py --apply
```

每个旧封面的处理步骤：

1. 读取 `cover_reference_asset_id` 对应行及对象。
2. 计算对象真实 SHA-256，并与数据库 `content_hash` 核对。
3. 将对象写入全局内容寻址路径并 stat 复核。
4. 幂等创建 `source_type=legacy_backfill` 的 cover asset 行。
5. 在短数据库事务内锁模板、设置 active pointer 并写审计。
6. 输出 migrated/skipped/missing/hash_mismatch/failed 分类报告。

单项失败不能阻断其它模板；失败模板继续走旧字段兜底，修复对象后可重复执行。命令必须同时适配本地 MinIO 与腾讯云 COS 的 Storage 实现。

### 10.3 Cutover 验证

进入 contract migration 前必须同时满足：

- 所有非空旧封面均已迁移或由产品明确确认废弃；
- backfill 报告无 unresolved failure；
- 新旧读取结果按 content hash 一致；
- 公开接口在 MinIO 和 COS 环境都能签发新路径 URL；
- 平台 UI 已接管封面管理，租户 UI 不再调用旧 cover 路由；
- 小程序已消费 `cover_content_hash`，且不依赖租户对象路径。

### 10.4 Contract migration

1. 删除 `style_templates.cover_reference_asset_id` 外键和列。
2. 删除 `StyleTemplate.cover_reference_asset` relationship。
3. 删除 `StyleReferenceAsset.is_cover` API 字段及 `_is_cover` 查询。
4. 删除租户 set/clear cover 路由和旧双读逻辑。

contract migration 完成后不承诺自动恢复原租户来源外键；执行前必须保留数据库备份和 backfill 报告。

## 11. 管理端调整

### 11.1 平台管理端

新增全局风格模板页面，受 `platform:style:manage` 控制：

- 管理模板基础信息、启停和封面；
- 展示当前封面、content hash、更新时间和操作者；
- 上传前完成格式、大小和尺寸校验；
- 替换与清除要求二次确认，并发送 expected hash；
- 409 冲突时提示“封面已被其他管理员更新，请刷新后重试”。

### 11.2 租户管理端

- 风格模板作为只读选择上下文。
- 继续管理本租户参考图及其 AI eligibility。
- 移除“设为封面”“清除封面”和 `is_cover` 展示。
- 不以禁用按钮代替权限控制；无平台权限时不渲染全局写操作。

## 12. API 与版本影响

| 范围 | 影响 |
| --- | --- |
| Public API | 新增可空 `cover_content_hash`，`cover_image_url` 保持 |
| Platform API | 新增全局模板和封面管理路由 |
| Tenant admin API | 删除全局模板写入口、参考图 set/clear cover 路由及最终的 `is_cover` |
| OpenAPI | 有 additive 与 breaking 变更，必须重新导出 |
| api-client | 必须重新生成并按破坏性版本升级 |
| admin-web | 平台/租户页面与权限路由拆分 |
| 小程序 | 升级精确 api-client 版本并使用 content hash 缓存 |

当前 `@tonycc/api-client` 基线为 `0.5.0`。版本固定分两次：

- R1 使用 `0.6.0`，发布平台 API、全局 cover additive 字段和客户端迁移，同时保留 legacy FK、路由、`is_cover` 与双读。
- backfill、管理端/小程序切换和观察门禁完成后，R2 与 #5 干净切换共用 `0.7.0`，删除 legacy 契约。

expand 和 contract migration 不能出现在同一次部署的 Alembic upgrade 中；两者之间必须真实执行对象 backfill 和数据核验。

## 13. 分阶段实施顺序

### 阶段 0：权限止血

任务级plans：[STYLE-COVER-001-P0](../plans/2026-08-23-task-STYLE-COVER-001-P0-permission-containment-implementation-plan.md)

状态：已完成

- 禁止 tenant subject 设置/清除全局封面。
- 暂时阻断 tenant scope 的全局 StyleTemplate 写入口；平台正式入口在阶段 1 提供。
- 管理端隐藏租户侧全局写操作。

### 阶段 1：平台能力与 expand

任务级plans：[STYLE-COVER-001-P1](../plans/2026-08-23-task-STYLE-COVER-001-P1-global-cover-foundation-implementation-plan.md)

状态：已完成

- 新增 `platform:style:manage`、平台路由和审计。
- 新增全局 cover asset model/migration。
- 完成对象写入、CAS 指针切换、双读和 GC 边界。

### 阶段 2：backfill 与客户端切换

任务级plans：[STYLE-COVER-001-P2](../plans/2026-08-23-task-STYLE-COVER-001-P2-backfill-client-cutover-implementation-plan.md)

状态：进行中（代码级完成，backfill 属 R1 分支提交 cae0e35；环境执行待外部）

- 在本地 MinIO 先 dry-run/apply 验证，再在腾讯云环境执行。
- 发布 R1 OpenAPI/api-client 0.6.0，升级 admin-web 和小程序。
- 观察新旧读结果、签名失败和 backfill 报告。

### 阶段 3：contract 清理

任务级plans：[STYLE-COVER-001-P3](../plans/2026-08-23-task-STYLE-COVER-001-P3-legacy-contract-cleanup-implementation-plan.md)

状态：进行中（代码级清理完成，R2 发布与环境排空门禁待外部）

- 满足 cutover 条件后删除旧外键、旧路由和 `is_cover`。
- 与 #5 阶段 C 汇总 R2 OpenAPI，发布 api-client 0.7.0。
- 保留审计和 backfill 报告用于追溯。

## 14. 测试与验收

### 14.1 权限与租户隔离

- tenant admin 调全局模板或封面写路由返回 403。
- platform subject 没有 `platform:style:manage` 返回 403。
- 有权限的 platform admin 可以上传、替换和清除。
- 租户 A/B 的参考图操作均不能改变公开封面。

### 14.2 对象与事务

- 上传规范化、content hash、对象路径和 metadata 一致。
- 重复上传相同内容幂等复用。
- expected hash 不匹配返回 409，不切换指针。
- 模拟 storage 写失败时数据库不变。
- 模拟 DB 提交失败时公开指针不变，孤儿对象可被 GC 识别。
- 旧对象只在非 active 且超过保留期后删除。

### 14.3 迁移

- Alembic 在 storage 不可用时仍能完成 expand/contract 的数据库结构操作。
- backfill 对成功、对象缺失、hash 不符和重复执行分别覆盖。
- 双读期间新字段优先、旧字段兜底。
- MinIO 与 COS adapter 均通过对象读取、写入、stat、签名 URL 测试。

### 14.4 公共接口和 AI 隔离

- 所有 C 端用户对同一模板获得相同 `cover_content_hash`，URL 不含租户路径。
- 替换封面后 hash 变化；重复相同内容 hash 不变。
- 源租户参考图停用或删除后公开封面仍可访问。
- 设置、替换、清除封面前后，AI 风格参考图选择与渲染 input hash 不变。

建议验证命令：

```sh
cd apps/api && uv run pytest tests/domains/test_style_templates.py tests/domains/test_style_reference_assets.py tests/../development/api-integration/test_style_template_routes.py tests/db
cd apps/api && uv run ruff check .
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm run check:openapi-drift
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
```

## 15. 风险与回滚

- 阶段 0 会撤销租户管理员原有的全局写能力，这是安全修复而非兼容行为；不能回滚到任意租户可覆盖全局资源。
- expand 和双读阶段可通过恢复旧字段优先回滚读取，但平台写入产生的新对象应保留，避免数据丢失。
- backfill 可重复执行，不通过手工改库跳过失败项。
- contract migration 属于单向清理；执行前必须完成备份、报告核验和客户端切换。
- COS 短时故障不应破坏数据库指针；公开接口可暂时返回 `cover_image_url=null` 并告警，不能回退到跨租户旧对象。
