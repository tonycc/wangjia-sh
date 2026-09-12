# 仓库指南

## 项目结构与模块组织

本仓库包含 AI 装修渲染平台的产品文档、后端 API、管理端 Web、共享契约包、生成的 API client，以及供应链扩展相关规格和plans。微信小程序源码已迁移至独立仓库 `tonycc/wangjia-sh-app`（WX-REPO-001），本仓库仅通过版本化契约包 `@tonycc/api-client` 向小程序交付 API 类型。

- `docs/design/specs/` 存放需求、产品设计、技术架构等specs（原 `docs/../design/specs/`，2026-09-12 按分类结构重排）。
- `docs/design/plans/` 存放当前仍作为实施入口的 MVP、供应链扩展与优化总计划；已完成的逐任务级计划归档至 `docs/history/completed-plans/`。
- `docs/design/prototypes/` 存放当前仍有效的prototypes说明文档；历史原型与 MVP 阶段方案归档至 `docs/history/legacy-prototypes/`。
- C 端小程序高保真 UI 设计稿维护在小程序独立仓库 `wangjia-sh-app` 的 `docs/design/final-ui/`，本仓库不再保留副本。
- `apps/../development/api-integration/` 存放 FastAPI 后端服务、SQLAlchemy models、Alembic migrations、Celery worker、集成适配与 pytest 测试。
- `apps/admin-web/` 存放 Vue 3 + TypeScript 管理端应用。
- 微信小程序源码位于独立仓库 `tonycc/wangjia-sh-app`，本仓库不再包含小程序目录。
- `packages/api-client/` 存放 OpenAPI 导出的 `openapi.json` 与由 `openapi-typescript` 生成的类型。
- `packages/shared-contracts/` 存放前后端共享的业务常量、契约校验脚本和漂移检查。
- `scripts/` 存放本地联调脚本，例如 `scripts/start-local.sh`。

新增文档应放在相关规格、计划或原型目录下。新增应用源码目录、领域模块、数据库表或 API 契约时，应先确认当前请求或对应plans确实覆盖该范围。

## 构建、测试与本地开发命令

当前仓库使用 npm workspaces 管理前端/共享包，后端使用 uv 管理 Python 依赖。没有统一的一键全量验证命令，开发时应根据影响范围选择命令。

常用命令：

```sh
npm run start:local
npm run start:local:full
npm run dev:admin
npm run typecheck:admin
npm run lint:admin
npm run check:openapi-drift

cd apps/api && uv run pytest
cd apps/api && uv run ruff check .
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run python scripts/export_openapi.py

npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
```

C 端原型高保真设计稿以小程序独立仓库 `wangjia-sh-app` 的 `docs/design/final-ui/` 为基准，静态 HTML 原型已不再维护。

除非构建流程明确要求，不要提交 `dist/`、缓存、测试临时文件或其他编译输出。`packages/api-client/src/generated/*` 是生成产物，只能通过生成脚本更新。

## 编码风格与命名约定

Markdown 文档应使用清晰标题、短段落和相对链接。所有项目文档、plans、任务级计划、进度报告和交付说明必须使用中文编写；代码标识符、命令、路径、协议名和第三方专有名词可保留英文。

静态原型中的 HTML/CSS/JS 使用两个空格缩进。HTML 优先使用语义化标签；CSS 类名应描述用途，例如 `phone-screen`、`admin-panel`、`primary-action`。JavaScript 使用 `const`、小函数和 `data-*` 属性管理视图切换。

后端 Python 遵循现有 FastAPI domain 分层、SQLAlchemy 2 写法、Pydantic schema 和 ruff 配置。新增数据库结构必须同时包含 model、migration 和测试。

管理端 Vue 代码使用 TypeScript、Vue Router、Pinia 和现有 API client；跨项目通用的管理端设计约束由 Codex 全局 `AGENTS.md` 提供，本项目的具体实现以[管理端 Web 全局设计规范](docs/design/specs/2026-06-28-admin-list-page-style-spec.md)为准，并保持当前管理端的工作台风格。微信小程序代码位于独立仓库 `tonycc/wangjia-sh-app`，其开发约束见该仓库的 `AGENTS.md`。

## 测试指南

修改文档后，应手动检查标题层级、相对链接、章节编号和过时引用。修改规格或计划时，还应检查主 spec、L3 reference、phase plan 之间的术语、接口、表名和退出条件是否一致。

修改后端后，至少运行受影响的 pytest；涉及公共 model、migration、鉴权、API 契约或状态机时，应扩大到相关 domain/API 测试，并运行 ruff。涉及数据库结构时必须运行 Alembic upgrade。

修改 API request、response、枚举或 OpenAPI 契约后，应执行 OpenAPI 导出、重新生成 `packages/api-client` 类型，并运行契约漂移检查和受影响前端 typecheck。

修改管理端后，先遵循 Codex 全局管理端设计约束，再按本项目的[管理端 Web 全局设计规范](docs/design/specs/2026-06-28-admin-list-page-style-spec.md)落地，运行 `npm run typecheck:admin`，必要时运行 `npm run lint:admin` 和 `npm --workspace apps/admin-web run validate:ui`。新增或改动列表页时，可直接从 `apps/admin-web/templates/ListPage.template.vue` 复制骨架起步；详情、表单、仪表盘和权限页面也必须遵循同一规范中的对应页面模式。微信小程序位于独立仓库 `tonycc/wangjia-sh-app`，其验证命令与约束见该仓库文档。

修改小程序原型说明文档后，应检查与小程序独立仓库 `wangjia-sh-app` 的 `docs/design/final-ui/` 设计稿基准的一致性。

## 提交与 Pull Request 规范

提交信息建议使用简短祈使句，例如 `Add prototype field matrix` 或 `Update MVP implementation plan`。

Pull Request 应包含变更摘要、影响路径、已执行的验证步骤。涉及原型界面变更时，应附截图或录屏；涉及计划或规格变更时，应链接相关文档章节。

## Agent 专用说明

本文件同时作为仓库级入口说明和 agent 开发执行约束。开发时应参考当前任务对应的主规格与plans，但除非用户明确要求生成plans，否则不需要为每次修改新建任务级plans。不要擅自扩大范围、手工修改生成的 API client，或提交任何密钥与敏感信息。

plans作为中大型任务、里程碑任务和用户明确要求规划时的执行依据：

- [AI 装修渲染平台 MVP plans](docs/design/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- [供应链能力扩展设计文档](docs/design/specs/2026-06-05-supply-chain-extension-design.md)
- [供应链能力扩展 L3 Reference](docs/design/specs/2026-06-05-supply-chain-extension-l3-reference.md)
- 各 Phase 阶段级plans入口见 [Superpowers specs索引](docs/design/specs/README.md)，活跃计划文件位于 `docs/design/plans/`，已完成逐任务级计划归档至 `docs/history/completed-plans/`。

供应链扩展以已提交的 v3.0 文档基线为准；Phase 0（IAM 基础）、Phase 1（物料域）已落地，原 Phase 2（报价/BOM/导出）已被智能算量 v2 干净切换取代、无兼容入口，后续 Phase 的推进顺序与计划入口以 specs/README 索引为准。供应链 IAM 采用干净切换策略，不为旧 `admin_users/admin_sessions` 保留兼容桥接。

### 1. 严格按照plans执行

- 当用户明确要求执行某个plans任务，或要求先生成plans时，必须按对应计划执行，不得跳过前置任务或把多个计划任务合并为一次执行。
- 当用户只要求一个具体功能调整、样式调整、文案调整、缺陷修复或小范围开发时，直接按请求实现并验证，不需要先新增或更新plans。
- 如果当前请求明显会改变产品范围、API 契约、数据库结构、安全策略、计费/额度规则或渲染主链路，但用户没有要求生成plans，应先简要说明影响面并等待确认；确认后可以直接实现，仍不自动生成plans。
- 如果用户明确要求更新计划文档，或当前任务已经属于正在执行的计划任务，则同步维护对应计划状态。

### 2. 每次只执行一个任务

- 每轮开发聚焦用户当前请求，不顺手推进无关任务。
- 如果当前请求对应已有plans任务，每轮只执行该计划中的一个任务；当前任务完成、验证并按需更新计划状态后，才能进入下一个计划任务。
- 如果当前请求不是计划任务，按用户请求直接完成实现、验证和交付说明即可。

### 3. 按需生成任务级计划

只有在用户明确要求“生成plans”“先写计划”“按计划执行”，或明确指定要执行现有计划任务时，才需要新建或维护独立的任务级plans Markdown 文件。其他情况下，不得为了小修改、普通功能开发或样式调整自动创建任务级计划文件。

任务级plans文件统一放在：

```text
docs/design/plans/            （当前活跃的总计划与准入记录）
docs/history/completed-plans/ （逐任务级completed-plans归档）
```

文件命名统一使用：

```text
YYYY-MM-DD-task-<任务编号>-<任务英文短名>-implementation-plan.md
```

当且仅当已经创建任务级plans时，主plans中的对应任务应包含 `任务级plans:` 行，使用相对链接指向该独立文件。不得只在对话中说明计划，也不得只把任务级计划写在主plans正文里。

任务级plans至少包含：

- 本次要完成的任务编号和任务名称
- 涉及的文件或模块
- 具体开发步骤
- 验证方式
- 可能影响的上下游模块

如果本次确实创建了任务级计划，计划确认后再按计划开发。开发过程中如需偏离计划，必须先说明原因，并同步更新独立任务级plans文件和主plans中的关联状态。

### 4. 开发过程中的文档更新规范

如果当前任务明确使用了plans，开发过程中的任务推进和文档更新必须同步进行，不得在实现完成后再凭记忆补写状态。未使用plans的普通请求，不需要维护计划状态。

- 使用计划时，首先严格按照plans逐个任务开发，只能从当前plans中选择下一个可执行任务。
- 使用计划时，每个任务开始之前，应创建独立任务级plans Markdown 文件，在主plans对应任务下添加 `任务级plans:` 链接，并明确写出任务编号、任务名称、涉及文件、开发步骤、验证方式和文档更新点。
- 使用计划时，开发期间必须严格按照任务级plans执行；如发现计划不完整或需要调整，必须先更新独立任务级plans文件，再继续开发。
- 使用计划时，每完成任务级开发计划中的一个步骤，必须及时更新该步骤状态；未实现、未验证或存在阻塞的步骤不得标记为完成。
- 使用计划时，每个任务完成并通过验证后，必须立即更新主plans文档中的任务状态、主任务步骤状态，以及独立任务级plans中的步骤状态。
- 如果任务只完成一部分，必须在交付说明中记录已完成项、未完成项、阻塞原因和下一步处理建议；若该任务有plans，也同步写入计划文档。
- 文档状态必须反映真实进度，不得提前勾选未来任务或把未验证内容标记为完成。

### 5. 按计划开发与验证

- 开发必须遵循仓库已有架构、命名和文档约定。
- 优先完成可运行、可验证的最小闭环。
- 每个任务完成后必须执行对应验证命令；如无法执行，必须记录原因。
- 不允许在未验证的情况下声称任务完成。
- 验证失败、验证未执行或验证环境缺失时，不得把对应步骤标记为完成。

### 6. 范围控制

- 只实现当前任务要求的内容。
- 不得因为“顺手”添加额外功能、重构无关模块或调整无关文档。
- 发现有价值但不属于当前任务的优化，应记录为后续建议，不直接实现。
- 需求变更、架构变更或任务范围变化，只有在用户明确要求维护plans或当前任务已经绑定plans时，才必须先更新plans文档；否则先说明影响面，获得确认后直接实现。

### 7. 生成产物约束

- 不得手工修改 OpenAPI 生成产物。
- `packages/api-client/src/generated/*` 只能由生成脚本产生。
- API 类型变更必须从 FastAPI/Pydantic schema 和路由响应模型开始。
- 如生成产物与预期不一致，必须修正后端 schema 或生成配置，不得直接改生成文件绕过问题。

### 8. API 契约变更约束

修改 API request、response、枚举或状态机时，必须同步检查以下影响面：

- 后端 Pydantic schema
- FastAPI 路由响应模型
- OpenAPI 导出结果
- `packages/api-client` 生成结果
- 管理端调用代码
- 小程序独立仓库 `wangjia-sh-app` 的契约包消费（固定精确版本，破坏性变更需兼容迁移）
- 相关测试

破坏性变更包括删除字段、修改字段名、修改字段类型、修改枚举值、修改状态流转。破坏性变更必须在任务计划中明确说明影响范围。

### 9. 数据库变更约束

- 数据库结构变更必须同时更新 SQLAlchemy model 和 Alembic migration。
- 不得只修改 model 而遗漏 migration。
- 删除字段、修改枚举、修改唯一约束、修改外键关系时，必须说明兼容性影响。
- 涉及已有数据迁移时，必须写明迁移策略和回滚风险。

### 10. 安全与敏感信息

- 不得提交酷家乐密钥、AI 供应商密钥、对象存储密钥、数据库密码或任何真实访问凭证。
- 本地环境变量只允许写入 `apps/../development/api-integration/.env`，仓库中只提交 `apps/../development/api-integration/.env.example`。
- 测试样本和录制响应必须脱敏，不得包含真实手机号、用户身份信息或商业敏感数据。
- 日志、测试快照和文档示例不得包含真实密钥或真实用户隐私。

### 11. 依赖管理

- 新增依赖必须说明用途和必要性。
- 不得为很小的问题引入重型依赖。
- 后端依赖必须写入对应 `pyproject.toml`。
- 前端、管理端、小程序和工具依赖必须写入对应 `package.json`。
- 生成工具、构建工具和测试工具也必须纳入依赖管理，不依赖隐式全局安装。

### 12. 协作安全

- 修改文件前必须理解当前内容和已有改动。
- 不得覆盖、删除或回滚他人未确认的改动。
- 不得使用破坏性恢复命令清理工作区。
- 如果当前任务必须修改一个已有不相关改动的文件，应尽量保留原改动并做最小增量修改。
- 如果已有改动导致当前任务无法安全推进，必须先说明冲突点并等待确认。

### 13. 按需更新任务和计划状态

只有当前任务明确使用了plans时，功能开发完成并通过验证后，才必须立即更新plans文档中的任务状态和任务级开发计划状态：

- 每个任务标题下必须维护 `状态:` 行，状态值使用 `未开始`、`进行中`、`已完成` 或 `阻塞`
- 下一项任务可标记为 `状态: 未开始（下一项）`
- 每个任务标题下必须维护 `任务级plans:` 行，链接到对应的独立任务级plans Markdown 文件
- 已完成的步骤从 `- [ ]` 改为 `- [x]`
- 未完成或未验证的步骤保持 `- [ ]`
- 不得提前勾选未来任务
- 如果任务部分完成，必须在计划文档或最终说明中标明剩余项

计划任务的更新目标文件：

```text
docs/design/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md
docs/history/completed-plans/YYYY-MM-DD-task-<任务编号>-<任务英文短名>-implementation-plan.md
```

### 14. 交付说明

每个任务结束时，必须简要说明：

- 完成了什么
- 修改了哪些关键文件
- 执行了哪些验证
- 如本次使用了plans，说明plans状态是否已更新；如未使用计划，可省略该项
- 是否存在遗留问题或下一步建议
