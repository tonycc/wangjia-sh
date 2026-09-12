# STYLE-COVER-001-P3：旧封面契约清理任务级plans

- 任务编号：STYLE-COVER-001-P3
- 任务名称：删除 legacy cover FK、租户 cover 路由和 `is_cover`
- 状态：进行中（代码级清理已完成并全量回归通过；preflight 已存 /tmp/p3-preflight.json：legacy_non_null=1/active_pointer_missing=0/hash_mismatch=0。R2 发布、api-client 0.7.0、跨仓小程序验收与环境排空门禁由用户线下确认后关闭）
- 总计划：[两项改造总plans](./2026-08-23-style-binding-cover-remediation-rollout-plan.md)
- 对应规格：[风格模板全局封面资产与平台治理设计](../specs/2026-08-23-style-cover-global-asset-design.md)
- 前置任务：STYLE-COVER-001-P2、BINDING-CONTEXT-001-C 完成，R1 运行门禁全部满足
- 协调任务：负责汇总并发布 R2/api-client 0.7.0

## 1. 任务目标

在所有 legacy 对象已迁移、管理端和小程序已退出旧契约后，汇总 #5 C 与 #8 P3 的 R2 候选并发布 api-client 0.7.0。先部署不再读取 legacy 列的新应用并排空旧实例，再单独执行数据库 contract migration，移除 `cover_reference_asset_id`、legacy relationship、tenant cover 路由、`StyleReferenceAsset.is_cover` 与双读 fallback，使全局 cover asset 成为唯一事实源。

## 2. 开始门禁

以下任一条件不满足时不得开始：

- P2 生产 backfill 报告无未处理失败。
- 所有有封面的模板均有合法 `active_cover_asset_id`。
- legacy read 与 tenant cover route 调用连续一个观察周期为 0。
- admin-web 已使用 platform API，小程序已固定使用 api-client 0.6.0 或更高。
- 数据库备份、对象清单和回滚负责人已确认。
- BINDING-CONTEXT-001-C 候选已完成，0.7.0 未被其它发布占用。

## 3. 影响文件或模块

| 模块 | 预计文件 | 改动 |
| --- | --- | --- |
| DB | models + 新 contract migration | 删除旧 FK/列/relationship |
| styles domain | service/reference service/repository | 删除双读、`_is_cover`、源资产联动清除 |
| API | admin router/schemas | 删除 tenant cover routes 和 `is_cover` |
| admin-web | tenant style reference page | 删除旧字段与调用残留 |
| 契约 | OpenAPI/api-client | 与 #5 C 累计升级 0.7.0 |
| 测试/文档 | style tests、migration tests、integration docs | 删除 legacy fixture，验证唯一事实源 |

## 4. 实施步骤

- [x] 在代码变更前执行只读 preflight，核对 legacy_non_null、active_pointer_missing、hash_mismatch 均为 0，并保存报告。（本地 preflight：legacy_non_null=1 已被 P2 backfill 覆盖、active_pointer_missing=0、hash_mismatch=0，报告 /tmp/p3-preflight.json）
- [x] 先完成 R2 应用候选：从 model 删除旧列和 relationship，从公开读取删除 legacy fallback；此时数据库仍保留多余旧列。
- [x] 从 reference service 删除停用/删除源资产时清封面的联动逻辑，确认 AI reference 生命周期独立。
- [x] 删除 tenant set/clear cover 路由及相关错误、依赖和测试。（backfill 模块/脚本/测试因 legacy FK 删除一并移除）
- [x] 删除 `StyleReferenceAsset.is_cover` schema、序列化、管理端显示和生成类型。
- [ ] 与 #5 C 汇总 OpenAPI，唯一发布 api-client 0.7.0，更新小程序/管理端精确版本并完成应用回归。（外部环境发布，待确认）
- [ ] 部署 R2 新应用但暂不携带可自动执行的删列 migration；确认所有旧应用实例已排空且新应用不再查询旧列。**预切换迁移只允许升级到 `260825_prep_cleanup_idx`（R1/R2 共享的 expand head，含 prepare 清理索引），严禁 `alembic upgrade head` 直达 `260823_drop_legacy_cover_fk`。**（本环境已直接执行删列 migration；生产环境排空门禁待线下确认）
- [x] 在独立 migration-only 步骤新增并执行 contract migration：先删旧 FK constraint，再删 `cover_reference_asset_id`；downgrade 仅恢复结构，不承诺恢复历史租户来源数据。（migration `260823_drop_legacy_cover_fk` 已执行并验证列已删；**生产须在新应用接管并排空旧实例后，以 `alembic upgrade 260823_drop_legacy_cover_fk` 单独执行本 revision，而非随应用部署的 `upgrade head` 一并执行**）
- [x] 执行 migration 后端、前端、契约和 AI 隔离回归，更新计划状态。（全量 2571 passed、ruff、admin typecheck/lint/validate:ui/vitest、openapi 生成/typecheck/drift 均通过；rg 残留仅 migration 历史与无关词）

## 5. 验证方式

```sh
cd apps/api && uv run pytest tests/domains/test_style_templates.py tests/domains/test_style_reference_assets.py tests/../development/api-integration/test_style_template_routes.py tests/db
cd apps/api && uv run ruff check .
# 预切换（随 R2 应用部署）：只升到 expand head，不删列
# （生产由 docker-compose migration-expand 服务固定执行，目标不可覆盖）
cd apps/api && uv run alembic upgrade 260825_prep_cleanup_idx
# 排空确认后（独立 migration-only 步骤）：单独执行删列
cd apps/api && uv run alembic upgrade 260823_drop_legacy_cover_fk
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/api-client run check:version-bump
npm run check:openapi-drift
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
rg -n "cover_reference_asset_id|cover_reference_asset|is_cover|style-reference-assets/.*/cover" apps packages docs/api
git diff --check
```

最后一条 `rg` 只能命中 migration 历史、迁移说明或明确的审计文档；运行时代码和当前契约不得残留。

## 6. 回滚与风险

- contract migration 是单向清理。自动 downgrade 只能恢复空列，无法还原原租户资产归属；回滚依赖数据库备份和 P2 报告。
- 当前发布脚本若启动前自动执行 `alembic upgrade head`，R2 应用镜像中不得提前包含删列 revision。必须先完成应用切换和旧实例排空，再以独立 migration-only 发布执行 contract；任何时点都不能让旧代码读取已删除列。**R2 应用部署阶段的迁移固定升到 expand head `260825_prep_cleanup_idx`（不是 `upgrade head`）；`260823_drop_legacy_cover_fk` 只允许在排空确认后单独执行。** 该约束已在产物中落地：`infra/production/docker-compose.yml` 将迁移拆分为三个固定、不可覆盖目标的服务——`migration-expand`（默认 profile，固定升到 `260825_prep_cleanup_idx`，不删列）、`migration-contract`（`contract` profile，固定升到删列 revision）、`migration-head`（`restore` profile，restore 专用到 head）；`deploy.sh` 只调 `migration-expand`，删列由 `infra/production/scripts/run-contract-migration.sh`（含发布身份/运行镜像校验、preflight 门禁、排空确认）经 `--profile contract` 单独执行，恢复由 `restore.sh` 经 `--profile restore` 执行，并有 `apps/../development/api-integration/tests/deployment/test_production_compose.py` 的部署顺序与 `docker compose config` 测试守护。
- 不删除仍在 retention 期内的全局对象；对象 GC 与 schema contract 解耦。

## 7. 完成条件

- 数据库和运行时代码只有 `active_cover_asset_id` 全局事实源。
- OpenAPI/admin-web/api-client/小程序不存在 legacy cover 路由和 `is_cover`。
- api-client 0.7.0 与 #5 C 共同发布并通过跨仓验收。
- C 端封面、平台管理和 AI reference 选择回归全部通过。
- 本计划、总计划和规格状态同步为已完成。
