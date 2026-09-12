# STYLE-COVER-001-P0：全局风格写权限止血任务级plans

- 任务编号：STYLE-COVER-001-P0
- 任务名称：阻断 tenant subject 修改全局 StyleTemplate 与封面
- 状态：已完成
- 总计划：[两项改造总plans](./2026-08-23-style-binding-cover-remediation-rollout-plan.md)
- 对应规格：[风格模板全局封面资产与平台治理设计](../specs/2026-08-23-style-cover-global-asset-design.md)
- 前置任务：无
- 后续任务：STYLE-COVER-001-P1、BINDING-CONTEXT-001-A

## 1. 任务目标

在不新增 cover 资产表、不访问对象存储、不修改 C 端公开 DTO 的前提下，立即阻断任意租户管理员修改全局 StyleTemplate、设置全局封面或清除全局封面。租户风格参考图上传、启停、删除以及 C 端读取当前历史封面保持可用。

该任务允许全局风格写能力在 P1 上线前暂时只读。安全边界优先于维持错误的 tenant 写入口。

## 2. 范围

### 本任务包含

- 阻断 tenant scope 的 StyleTemplate create/update/enable/disable。
- 阻断 tenant scope 的 style reference set/clear cover。
- 租户管理端移除或隐藏对应写入口。
- 增加稳定 403 错误码、权限和数据库不变回归测试。
- 更新管理端提示和 API 文档，明确平台入口将在 P1 提供。

### 本任务不包含

- `platform:style:manage` permission catalog 迁移。
- 平台 StyleTemplate/cover API。
- `style_template_cover_assets`、`active_cover_asset_id` 或任何 cover migration。
- COS/MinIO 复制、backfill、GC。
- `PublicStyleTemplate` 字段变化或 api-client 版本升级。

## 3. 影响文件或模块

| 模块 | 预计文件 | 改动 |
| --- | --- | --- |
| 后端路由 | `apps/../development/api-integration/app/domains/admin/router.py` | 对四类全局写操作统一返回 403，保留只读与租户参考图操作 |
| 错误语义 | admin/domain exception 或共享错误常量 | 新增 `GLOBAL_STYLE_WRITE_REQUIRES_PLATFORM` |
| 后端测试 | `apps/../development/api-integration/tests/../development/api-integration/test_style_template_routes.py`、相关 domain tests | tenant 写入被拒、DB 不变、公开读不回归 |
| 管理端 | `apps/admin-web/src/views/admin/*style*`、路由/权限测试 | 移除 create/edit/enable/cover 写按钮，保留参考图管理 |
| 文档 | 当前计划、总计划、规格和管理端说明 | 记录临时只读边界 |

实施前以 `rg` 确认实际页面和测试文件；不因计划中的路径示例而创建平行模块。

## 4. 实施步骤

- [x] 盘点所有会修改全局 `style_templates` 或 `cover_reference_asset_id` 的 HTTP 路由、service 调用和管理端入口，建立测试清单。
- [x] 增加集中式安全拒绝边界，tenant subject 调用全局写接口统一返回 HTTP 403 + `GLOBAL_STYLE_WRITE_REQUIRES_PLATFORM`；禁止只在前端隐藏。
- [x] 保持 `GET /../development/api-integration/v1/style-templates`、全局 options/list 读取和租户参考图 CRUD 可用。
- [x] 确认应用启动 seed 等内部系统流程不经过 tenant HTTP 权限边界，避免阻断默认模板初始化。
- [x] 管理端移除 StyleTemplate 新建、编辑、启停、设封面和清除封面的写操作；页面说明该目录由平台统一管理。
- [x] 增加 tenant A、tenant B 及无权限 subject 的回归测试，断言请求被拒且模板/封面字段没有变化。
- [x] 增加公开模板读取与租户参考图 CRUD 回归，证明止血没有误伤读取和 AI 参考图管理。
- [x] 执行后端和管理端验证，更新本计划与总计划状态。

## 5. 验证方式

```sh
cd apps/api && uv run pytest tests/../development/api-integration/test_style_template_routes.py tests/domains/test_style_templates.py tests/domains/test_style_reference_assets.py
cd apps/api && uv run ruff check app/domains/admin app/domains/styles tests/../development/api-integration/test_style_template_routes.py tests/domains/test_style_templates.py tests/domains/test_style_reference_assets.py
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
git diff --check
```

必须人工检查：

- 使用 tenant admin 登录时不出现全局模板和封面写按钮。
- 直接调用旧写 API 得到 403，而不是 404、500 或成功。
- 当前公开封面仍能在小程序/接口显示。

## 6. 回滚与风险

- 不允许回滚到 tenant 可写。若 P0 造成运营阻塞，应加速 P1 平台入口，不恢复越权路由。
- 本任务不删路由和字段，P1 可在相同路径暂时复用 service，但最终必须迁到 platform API。
- 若发现还有非 HTTP 后台任务修改全局模板，应记录来源并在 P1 纳入平台服务边界；P0 至少先封住所有租户入口。

## 7. 完成条件

- 所有 tenant subject 对全局模板/封面写操作均 fail-closed。
- 租户参考图管理和 C 端读取无回归。
- 管理端无越权写入口。
- 定向后端测试、ruff、管理端 typecheck/lint/UI 校验全部通过。
- 本计划和总计划状态已同步，STYLE-COVER-001-P1 或 BINDING-CONTEXT-001-A 被标记为下一项。
