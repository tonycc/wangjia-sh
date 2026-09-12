# STYLE-COVER-001-P2：封面 backfill 与客户端切换任务级plans

- 任务编号：STYLE-COVER-001-P2
- 任务名称：legacy 封面对象迁移、公开缓存身份和跨仓客户端切换
- 状态：进行中（backfill 脚本与测试仅存在于 **R1 分支** `r1-expand-0.6`，不可变提交 `cae0e35`，随 R1 0.6.0 发布标签交付；R2 分支 `r2-contract-0.7` 已按 P3 契约清理删除该脚本与测试。dry-run/apply/幂等/missing/hash_mismatch/storage 失败 6 项覆盖在 R1 分支通过；本地 MinIO 演练、R1 发布、分环境执行与小程序切换依赖外部环境）
- 总计划：[两项改造总plans](./2026-08-23-style-binding-cover-remediation-rollout-plan.md)
- 对应规格：[风格模板全局封面资产与平台治理设计](../specs/2026-08-23-style-cover-global-asset-design.md)
- 前置任务：STYLE-COVER-001-P1、BINDING-CONTEXT-001-B 候选代码均已完成
- 后续任务：STYLE-COVER-001-P3（须同时满足 R1 运行门禁）

## 1. 任务目标

汇总并发布 R1，部署 expand 和兼容应用后提供、执行可重入的 legacy cover backfill，把所有有效租户参考图对象复制为全局内容寻址 cover asset，完成 hash 对账、MinIO/COS 验证、平台管理端切换以及小程序 prepare/bnd2 与 `cover_content_hash` 缓存升级。代码合并不代表任务完成；目标环境 backfill 与跨仓客户端证据均完成后才能关闭本任务。

## 2. 范围

- backfill dry-run/apply/report 命令与测试。
- legacy 对象真实字节 SHA-256 复核和全局路径写入。
- 每模板幂等 DB pointer 回填和审计。
- 本地 MinIO、测试/预发及腾讯云 COS 分环境执行。
- api-client `0.6.0` R1 发布、小程序精确版本升级和缓存逻辑。
- 双读命中、失败、旧路由调用和客户端版本指标。

不包含删除旧列、旧路由或 `is_cover`；这些属于 P3。

## 3. 影响文件或模块

| 模块 | 预计文件 | 改动 |
| --- | --- | --- |
| backfill | `apps/../development/api-integration/scripts/backfill_style_template_covers.py` | dry-run/apply、批次、幂等、报告和退出码 |
| 服务层 | cover repository/service | 单模板迁移 primitive、锁、审计和错误分类 |
| Storage | MinIO/COS adapter | open/read/hash、put/copy/stat 验证 |
| 可观测 | metrics/logging/health | new/legacy read、迁移状态、签名错误、旧路由调用 |
| 契约 | api-client 0.6.0 | R1 累计发布，不单独覆盖已发布版本 |
| 小程序 | 独立仓库 `wangjia-sh-app` | 精确升级、hash 缓存、URL 续签和验收 |
| 管理端 | platform/tenant style views | 最终切到平台入口，移除 legacy 调用 |
| 文档 | runbook、规格、计划、miniapp integration | 执行记录和退出门禁 |

## 4. 实施步骤

### 4.1 backfill 程序

- [x] 实现 `--dry-run`：只读数据库和对象，输出 would-migrate/skipped/missing/hash_mismatch/failed，不写对象或 DB。
- [x] 实现 `--apply`：逐模板读取真实字节、计算 SHA-256、核对 legacy row、写全局对象、stat 复核、短事务回填 pointer 和 audit。
- [x] 使用稳定游标/批次和单模板提交；失败一项不阻断后续，重跑不会重复创建行或对象。
- [x] 提供机器可读 JSON 报告和非零退出码；报告不包含签名 URL、凭证或图片内容。
- [x] 增加并发保护：模板 pointer 已被平台管理员更新时不覆盖，记录 skipped_conflict。

### 4.2 测试与本地演练

- [x] 覆盖成功、重复执行、对象缺失、hash 不符、DB 失败、storage 失败、并发 pointer 变化。（脚本+单测已重建：tests/scripts/test_backfill_style_template_covers.py 6 项通过）
- [ ] 在本地 MinIO 创建 legacy 样本，执行 dry-run → apply → repeat，核对路径、hash、双读和报告。（待外部环境演练）
- [ ] 验证 Alembic 在 storage 不可用时仍能独立升级，证明外部迁移没有混入 migration。（待外部环境演练）

### 4.3 R1 契约与客户端

- [ ] 汇总 #5 B 与 #8 P1/P2 的 OpenAPI 变化，api-client 从 0.5.0 升 0.6.0 并通过 version-bump gate。
- [ ] 发布唯一的 `@tonycc/api-client@0.6.0`，禁止覆盖同版本包。
- [ ] 部署 R1 expand migration 和兼容后端，确认旧应用仍可读取且 migration 没有触发对象访问。
- [ ] 小程序固定升级 0.6.0，同时启用 prepare/bnd2 和 `style_template_id + cover_content_hash` 缓存；URL 过期时刷新模板列表而非改变缓存身份。
- [ ] 完成小程序类型检查、开发者工具、体验版、真实 prepare→render 和封面替换验收，并把证据记录回本计划。
- [ ] 管理端只使用 platform cover API；租户页面不再调用 legacy cover set/clear。

### 4.4 分环境执行

- [ ] 本地 MinIO dry-run/apply 通过并归档报告。
- [ ] 测试/预发环境 dry-run，人工核对数量后 apply，再执行公开接口抽样。
- [ ] 腾讯云生产先 dry-run，确认对象数量、总字节和异常清单；审批后 apply。
- [ ] 生产 apply 后再次 dry-run，要求 remaining=0 或每一废弃项都有产品确认记录。
- [ ] 观察至少一个稳定发布周期，记录 new/legacy read、签名失败、旧路由调用和小程序版本占比。

## 5. 验证方式

> **分支归属（P2-5）**：backfill 脚本与测试仅存在于 **R1 分支** `r1-expand-0.6`（不可变提交 `cae0e35`，随 R1 0.6.0 标签交付）。下列涉及 `tests/scripts` 与 `backfill_style_template_covers.py` 的命令须在 R1 分支执行；在 R2 分支 `r2-contract-0.7` 上该脚本与测试已按 P3 契约清理删除，命令不可运行。backfill 的生产执行以 R1 发布制品为准，与 R2 的删列 contract migration 相互独立。

```sh
cd apps/api && uv run pytest tests/domains/test_style_templates.py tests/domains/test_style_reference_assets.py tests/../development/api-integration/test_style_template_routes.py tests/scripts
cd apps/api && uv run ruff check app scripts tests
cd apps/api && uv run python scripts/backfill_style_template_covers.py --dry-run
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/api-client run check:version-bump
npm run check:openapi-drift
npm run typecheck:admin
npm run lint:admin
git diff --check
```

腾讯云验收只做功能、权限、对象一致性和回滚演练，不执行服务器并发压力或资源峰值测试。

## 6. 失败与回滚

- 单模板迁移失败时保留 legacy fallback，不写坏 pointer。
- 已迁移对象不覆盖、不立即删除；回滚读取时仍可继续使用 legacy FK。
- 小程序 0.6.0 出现问题时可回滚客户端展示，但后端继续保留 additive 字段和双读，不撤销平台权限。
- 生产报告有 missing/hash_mismatch 时不得开始 P3；必须修复、明确废弃或恢复备份。

## 7. 完成条件

- 所有目标环境 backfill 报告满足 remaining=0 或有逐项废弃批准。
- 新旧 content hash 对账一致，公开 URL 来自 `style-covers/`。
- api-client 0.6.0 和小程序精确版本已发布验收。
- 生产旧 cover 路由调用和 legacy read 指标达到 P3 退出阈值。
- 本计划仍需等待总计划 R1 观察周期结束后才能标记完成。
