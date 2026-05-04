# 任务 6：风格模板实施计划

> **给执行 agent 的要求：** 按本计划逐步执行，使用复选框记录进度。每个开发步骤必须先写失败测试并确认失败，再实现代码并确认通过。

**目标：** 实现 MVP 所需的三个初始风格模板，并提供小程序公开列表接口与管理端更新接口。

**架构：** 风格模板使用数据库中的 `StyleTemplate` 持久化。`seed.py` 负责声明和幂等写入初始模板，`service.py` 负责启用过滤、管理端更新和模型转换，`router.py` 只处理 FastAPI 依赖注入与 HTTP 错误转换。

**技术栈：** FastAPI、SQLAlchemy ORM、Pydantic、Pytest、OpenAPI TypeScript client 生成流程。

---

## 范围与边界

本任务只处理风格模板，不实现渲染任务、worker、图片生成、线索管理或前端页面。公开接口只返回启用状态模板；管理端接口允许更新名称、描述、启用状态和 `prompt_config`，不允许更新模板 `code`。

## 文件职责

- 修改 `apps/api/app/domains/styles/router.py`：接入 `StyleTemplateService`，实现公开列表和管理端更新接口。
- 新增 `apps/api/app/domains/styles/service.py`：实现模板查询、启用过滤、管理端更新、错误类型和 ORM 到 Pydantic schema 的转换。
- 新增 `apps/api/app/domains/styles/seed.py`：声明三个默认模板并提供幂等种子写入函数。
- 保持 `apps/api/app/domains/styles/schemas.py` 的现有字段契约；只有在测试暴露必要性时才修改。
- 新增 `apps/api/tests/domains/test_style_templates.py`：覆盖种子幂等、启用过滤和管理端更新。
- 新增 `apps/api/tests/api/test_style_template_routes.py`：覆盖公开接口过滤、管理端 PATCH 和 404。
- 按需更新 `packages/api-client/openapi.json` 和 `packages/api-client/src/generated/schema.d.ts`。
- 更新本任务计划、主实施计划和 `docs/project-progress.md`。

## 默认模板数据

三个模板的 `code` 必须与 `packages/shared-contracts/src/style-codes.ts` 保持一致：

- `modern_minimal`：现代简约，偏明亮、中性色、干净线条。
- `warm_wood`：温暖原木，偏木质、暖色、自然材质。
- `light_luxury`：轻奢质感，偏精致材质、金属点缀、柔和高级感。

默认模板使用确定性 `id`：

- `style-modern-minimal`
- `style-warm-wood`
- `style-light-luxury`

`prompt_config` 使用结构化 JSON，至少包含：

- `style_keywords`
- `material_keywords`
- `lighting`
- `negative_prompt`

---

## 任务 6.1：编写领域层失败测试

状态：已完成

**文件：**

- 新增：`apps/api/tests/domains/test_style_templates.py`

- [x] **步骤 1：新增种子和服务行为测试**

测试应覆盖：

- `seed_default_style_templates` 首次写入三个模板。
- 再次调用种子函数不会新增重复记录。
- 公开列表只返回 `enabled=True` 的模板。
- 管理端更新可以修改 `name`、`description`、`enabled` 和 `prompt_config`。
- 更新不存在模板时抛出领域错误。

- [x] **步骤 2：运行领域层测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_style_templates.py -v
```

预期：测试失败，原因是 `apps/api/app/domains/styles/service.py` 和 `apps/api/app/domains/styles/seed.py` 尚未实现。

---

## 任务 6.2：实现种子数据和服务层

状态：已完成

**文件：**

- 新增：`apps/api/app/domains/styles/seed.py`
- 新增：`apps/api/app/domains/styles/service.py`

- [x] **步骤 1：实现 `seed.py`**

实现要求：

- 提供 `DEFAULT_STYLE_TEMPLATES` 常量。
- 提供 `DEFAULT_STYLE_TEMPLATE_ORDER` 常量，用于稳定排序。
- 提供 `seed_default_style_templates(db_session: Session) -> list[db_models.StyleTemplate]`。
- 根据 `code` 查询已存在模板；已存在时保留管理端已修改字段，不覆盖。
- 缺失模板时创建并提交。

- [x] **步骤 2：实现 `service.py`**

实现要求：

- 提供 `StyleTemplateNotFoundError`。
- 提供 `StyleTemplateService`。
- `list_enabled_templates()` 先确保默认模板存在，再只返回启用模板。
- `update_template(template_id, request)` 只更新请求中非 `None` 字段。
- 输出统一转换为 `app.domains.styles.schemas.StyleTemplate`。

- [x] **步骤 3：运行领域层测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_style_templates.py -v
```

预期：领域层风格模板测试全部通过。

---

## 任务 6.3：编写路由失败测试

状态：已完成

**文件：**

- 新增：`apps/api/tests/api/test_style_template_routes.py`

- [x] **步骤 1：新增 API 行为测试**

测试应覆盖：

- `GET /api/v1/style-templates` 在空数据库中自动返回三个启用模板。
- 通过管理端 PATCH 停用某个模板后，公开列表不再返回该模板。
- `PATCH /api/v1/admin/style-templates/{template_id}` 可更新展示字段和 `prompt_config`。
- 更新不存在模板返回 404。

- [x] **步骤 2：运行路由测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/api/test_style_template_routes.py -v
```

预期：测试失败，原因是当前路由仍返回 501。

---

## 任务 6.4：实现风格模板路由

状态：已完成

**文件：**

- 修改：`apps/api/app/domains/styles/router.py`

- [x] **步骤 1：接入数据库会话和服务依赖**

实现要求：

- 使用 `Depends(get_db_session)` 获取数据库会话。
- 提供 `get_style_template_service` 依赖函数。
- `GET /api/v1/style-templates` 调用 `list_enabled_templates()`。
- `PATCH /api/v1/admin/style-templates/{template_id}` 调用 `update_template()`。

- [x] **步骤 2：实现 404 错误转换**

实现要求：

- 捕获 `StyleTemplateNotFoundError`。
- 返回 `HTTP_404_NOT_FOUND`。

- [x] **步骤 3：运行路由测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/api/test_style_template_routes.py -v
```

预期：路由测试全部通过。

---

## 任务 6.5：契约生成、回归验证和文档更新

状态：已完成

**文件：**

- 按需修改：`packages/api-client/openapi.json`
- 按需修改：`packages/api-client/src/generated/schema.d.ts`
- 修改：`docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改：`docs/superpowers/plans/2026-05-04-task-6-style-templates-implementation-plan.md`
- 修改：`docs/project-progress.md`

- [x] **步骤 1：运行后端任务范围测试**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_style_templates.py tests/api/test_style_template_routes.py tests/api/test_openapi_contract.py -v
```

预期：全部通过。

- [x] **步骤 2：运行风格模板相关 Ruff 检查**

运行：

```sh
cd apps/api
uv run ruff check app/domains/styles tests/domains/test_style_templates.py tests/api/test_style_template_routes.py
```

预期：通过。

- [x] **步骤 3：导出 OpenAPI 并生成 API client**

运行：

```sh
cd apps/api
uv run python scripts/export_openapi.py

cd ../../packages/api-client
npm run generate
npm run typecheck
```

预期：生成流程和类型检查通过。

- [x] **步骤 4：更新计划状态**

更新要求：

- 主实施计划中任务 6 标记为已完成。
- 主实施计划中任务 7 标记为下一项。
- 本任务计划所有已完成步骤勾选。
- `docs/project-progress.md` 更新到任务 6 完成，进度为 7 / 16。

- [x] **步骤 5：最终验证**

运行：

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py tests/integrations/test_kujiale_mock.py tests/domains/test_floorplan_service.py tests/api/test_floorplan_routes.py tests/domains/test_user_service.py tests/domains/test_quota_service.py tests/api/test_user_quota_routes.py tests/domains/test_style_templates.py tests/api/test_style_template_routes.py -v
```

预期：任务 0 到任务 6 范围内的后端测试全部通过。
