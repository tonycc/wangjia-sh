# STYLE-COVER-001-P1：全局封面基础能力任务级plans

- 任务编号：STYLE-COVER-001-P1
- 任务名称：平台权限、全局封面资产、expand migration 与双读
- 状态：已完成（4.1–4.6 全部完成并复验通过）
- 总计划：[两项改造总plans](./2026-08-23-style-binding-cover-remediation-rollout-plan.md)
- 对应规格：[风格模板全局封面资产与平台治理设计](../specs/2026-08-23-style-cover-global-asset-design.md)
- 前置任务：STYLE-COVER-001-P0 已完成
- 后续任务：STYLE-COVER-001-P2

## 1. 任务目标

建立可投入 R1 的完整全局封面基础能力：新增平台权限和平台管理入口，创建不可变 cover asset 模型与 expand migration，实现 MinIO/COS 内容寻址写入、CAS 指针切换、审计、延迟 GC 边界和新字段优先/旧字段兜底的双读。

任务完成时仍保留 `cover_reference_asset_id`、旧响应字段和旧数据库关系，不执行对象 backfill，也不删除任何旧契约。

## 2. 关键决策

- 权限使用 `platform:style:manage`，所有全局写路由要求 platform subject。
- 数据模型使用 `style_template_cover_assets` + `style_templates.active_cover_asset_id`。
- cover asset 不可变，路径为 `style-covers/{template_id}/{sha256}.png`。
- 上传顺序为对象完成并 stat 校验后，再锁模板并切换 DB 指针。
- 公共读取新 pointer 优先、legacy FK 兜底。
- AI style reference 查询不得关联 cover asset 表。
- R1 只包含 expand migration；contract migration 属于 P3。

## 3. 影响文件或模块

| 模块 | 预计文件 | 改动 |
| --- | --- | --- |
| IAM | `identity/seed.py`、permission migration、权限测试 | 注册 `platform:style:manage` 并授予 platform admin |
| DB | `apps/../development/api-integration/app/db/models.py`、新 Alembic revision | cover asset 表、active pointer、索引和约束 |
| 样式域 | `styles/service.py`、新 cover service/repository、schemas | 上传、校验、CAS、双读、序列化 |
| Storage | 现有 `Storage` 抽象及 adapter tests | 复用 put/stat/signed/delete；不新增旁路 SDK |
| 平台 API | 新 platform router/dependencies | 全局模板和 cover PUT/DELETE |
| 审计 | 现有 audit service/schema | platform scope 的 template/cover 事件 |
| 管理端 | PlatformLayout、router、全局风格页面及测试 | 平台入口、权限控制、上传/冲突/状态反馈 |
| 契约 | styles schemas、OpenAPI、api-client | 新平台 API、可空 `cover_content_hash`；R1 累计到 0.6.0 |
| 测试 | domain/API/DB/admin tests | 权限、模型、事务、双读、AI 隔离 |

## 4. 实施步骤

### 4.1 IAM 与平台路由骨架

- [x] 新增 permission catalog migration 和 seed：`platform:style:manage`，同步权限分类与 platform admin 默认集合。
- [x] 增加 platform permission/API 回归测试，确保 tenant token 与缺权限 platform token 均为 403。
- [x] 创建平台 StyleTemplate list/create/update 路由，复用现有 domain service，删除对 tenant module context 的依赖。

### 4.2 数据库 expand

- [x] 新增 `StyleTemplateCoverAsset` model，包含内容、尺寸、来源、license、操作者和 retired 元数据。
- [x] 给 `StyleTemplate` 增加 `active_cover_asset_id` 与关系，并保留 legacy `cover_reference_asset_id`。
- [x] 新建单独 Alembic expand revision；migration 只建表、列、FK、唯一约束和索引，不导入 Storage 或访问网络。
- [x] 增加 upgrade/downgrade、空库和含 legacy 数据库的 migration 测试。

### 4.3 全局 cover service

- [x] 复用并抽取图片解码、EXIF 处理、像素/大小门禁和 PNG 规范化逻辑，避免 cover/reference 两套规则漂移。
- [x] 新上传要求 license/版权声明，清除 EXIF，计算 SHA-256 并生成全局内容寻址路径。
- [x] 写对象后 stat 校验 size、content type 和 sha256 metadata；相同 hash 幂等复用。
- [x] 锁定 template，比较 `expected_cover_content_hash`，创建/复用资产、切换 pointer、更新 retired 状态并写 audit；冲突返回 409。
- [x] 清除封面按 template + If-Match 操作，只清 pointer，不同步删除对象。
- [x] 增加非 active 对象保留期与幂等 GC service/命令骨架，删除前重验无 active 引用。

### 4.4 读取、公开契约与 AI 隔离

- [x] `_cover_image_url` 改为 active cover 优先、legacy reference 兜底，并在签名失败时记录 template/hash 后返回 null。
- [x] `PublicStyleTemplate` 新增可空 `cover_content_hash`；legacy fallback 也返回 legacy content hash，保证迁移期缓存身份稳定。
- [x] 增加测试证明 cover asset 不会进入 `eligible_for_room`、SceneSpec style reference 或 render input hash。

### 4.5 平台管理端

- [x] 增加 platform 风格模板页面、路由元数据和 `platform:style:manage` 权限控制。
- [x] 覆盖加载、空、错误、无权限、上传、替换、清除、409 冲突和成功状态。
- [x] 发送 expected hash，替换/清除二次确认；不显示内部 object path 或来源租户。
- [x] 租户页面保持只读模板 + 本租户参考图管理，不恢复 P0 已移除写按钮。

### 4.6 契约和验证

- [x] 从后端导出 OpenAPI并生成 api-client，禁止手改生成文件。
- [x] 将本任务契约变更纳入 R1 集成分支的累计 `0.6.0`，不单独提前合入 main 消耗该版本。
- [x] 执行全部定向验证并更新本计划、总计划和规格状态。

## 5. 验证方式

```sh
cd apps/api && uv run pytest tests/domains/test_style_templates.py tests/domains/test_style_reference_assets.py tests/../development/api-integration/test_style_template_routes.py tests/db tests/domains/identity
cd apps/api && uv run ruff check .
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm run check:openapi-drift
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
git diff --check
```

对象存储集成测试必须分别覆盖：

- 本地 MinIO：put/stat/signed/delete、同 hash 幂等、DB 回滚后孤儿识别。
- S3/COS adapter：参数、metadata、异常映射和签名 URL；真实腾讯云执行留给 P2。

## 6. 迁移与回滚

- expand migration 可回滚新增 pointer/table，但回滚前确认没有只存在于新表的运营上传。
- 读取保留 legacy fallback，因此 P1 失败时可以切回 legacy 读取而不丢旧封面。
- 新对象内容寻址且不可变，DB 失败只产生可回收孤儿，不允许写出悬空 active pointer。
- 不修改或重写已进入历史的 `260822_style_cover_image`。

## 7. 完成条件

- platform 权限、API 和管理端可完成全局模板/封面管理。
- tenant subject 无法调用任何全局写入口。
- expand migration、双读、CAS、审计、MinIO 和 adapter 测试全部通过。
- legacy 字段/路由仍在，尚未执行 contract cleanup。
- R1 api-client 变更已在集成分支汇总，但未绕过 P2 和 R1 运行门禁。
