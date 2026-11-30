# 仓库指南

## 项目结构与模块组织

本仓库包含 AI 装修渲染平台的产品文档、后端 API、管理端 Web、共享契约包、生成的 API client，以及供应链扩展相关规格和实施计划。微信小程序源码已迁移至独立仓库 `tonycc/wangjia-sh-app`（WX-REPO-001），本仓库仅通过版本化契约包 `@tonycc/api-client` 向小程序交付 API 类型。

- `docs/design/specs/` 存放当前有效的设计规格；已过期的规格直接删除，通过 Git 历史追溯。
- `docs/design/plans/` 只存放进行中的实施计划；完成或放弃的计划直接删除，不设归档目录。
- `apps/api/` 存放 FastAPI 后端服务、SQLAlchemy models、Alembic migrations、Celery worker、集成适配与 pytest 测试。
- `apps/admin-web/` 存放 Vue 3 + TypeScript 管理端应用。
- 微信小程序源码位于独立仓库 `tonycc/wangjia-sh-app`，本仓库不再包含小程序目录。
- `packages/api-client/` 存放 OpenAPI 导出的 `openapi.json` 与由 `openapi-typescript` 生成的类型。
- `packages/plan-editor/` 存放户型导入与自动家具布局的唯一实现；小程序通过 `vendor/tonycc-plan-editor-*.tgz` 精确版本消费，升级靠换 tarball。
- `packages/shared-contracts/` 存放前后端共享的业务常量、契约校验脚本和漂移检查。
- `scripts/` 存放本地联调脚本，例如 `scripts/start-local.sh`。

新增文档应放在相关规格或计划目录下。新增应用源码目录、领域模块、数据库表或 API 契约时，应先确认当前请求或对应实施计划确实覆盖该范围。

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

Markdown 文档应使用清晰标题、短段落和相对链接。所有项目文档、实施计划、任务级计划、进度报告和交付说明必须使用中文编写；代码标识符、命令、路径、协议名和第三方专有名词可保留英文。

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

### 标准交付与 PR 合并流程

功能开发并完成本地验证后，遵循以下标准交付流程（除非用户明确要求仅保留本地改动或暂不合并）：

1. **创建功能分支并提交 PR**：从主分支切出功能分支提交改动并推送远端，创建 Pull Request（不直接向主分支推送）。
2. **自动 Code Review**：PR 创建后，自动对变更 diff 进行 Code Review（重点核查业务逻辑、权限与数据隔离、API/DB 契约一致性、异常处理与测试覆盖）；若发现阻塞项或明显缺陷，在原分支修复、补充验证并重新推送。
3. **CI 通过后合并并删除分支**：等待 PR 关联的全部 CI 检查通过且 Code Review 无阻塞项后，合并 PR 到目标分支，并删除远端与本地已合并的功能分支，切回主分支同步最新代码。

## Agent 专用说明

本文件同时作为仓库级入口说明和 agent 开发执行约束。开发时应参考当前任务对应的主规格与实施计划，但除非用户明确要求生成实施计划，否则不需要为每次修改新建任务级实施计划。不要擅自扩大范围、手工修改生成的 API client，或提交任何密钥与敏感信息。

实施计划作为中大型任务、里程碑任务和用户明确要求规划时的执行依据：

- [供应链能力扩展设计文档](docs/design/specs/2026-06-05-supply-chain-extension-design.md)
- [供应链能力扩展 L3 Reference](docs/design/specs/2026-06-05-supply-chain-extension-l3-reference.md)
- 实施计划入口见 [规格与计划索引](docs/design/specs/README.md)，进行中的计划文件位于 `docs/design/plans/`。

供应链扩展以已提交的 v3.0 文档基线为准；Phase 0（IAM 基础）、Phase 1（物料域）已落地，原 Phase 2（报价/BOM/导出）已被智能算量 v2 干净切换取代、无兼容入口，后续 Phase 的推进顺序与计划入口以 specs/README 索引为准。供应链 IAM 采用干净切换策略，不为旧 `admin_users/admin_sessions` 保留兼容桥接。

### 执行范围与计划

- 按用户当前授权连续完成实现、相关验证和失败修复。执行已确认计划时遵循依赖顺序，可连续推进授权覆盖的多个任务，不因单个任务完成而自动停下。
- 普通功能调整、缺陷修复、样式或文案修改直接实现并验证；仅在用户要求规划时新建实施计划。执行现有计划优先更新原计划，不为每个子任务再生成独立文件。
- 涉及 API、数据库、权限、计费或渲染主链路时检查上下游影响；已被请求覆盖的必要修改不重复确认。额外改变产品范围、安全策略或破坏性兼容决策且授权不明确时，说明具体选择并等待确认。用户明确要求先审设计或计划时保留该确认点。
- 已使用计划时，在有实际进展或阻塞时更新状态；未实现、未验证的步骤不标为完成。新建活跃计划放在 `docs/design/plans/`；计划完成后把仍有效的结论写回对应规格，再删除计划文件并同步修正引用。
- 独立任务计划仅在用户明确要求时创建，包含范围、步骤、上下游影响和验证方式，并从主计划链接。常规实施细节调整可说明后同步更新计划并继续；范围扩展遵循本节确认边界。
- 只处理当前请求范围，保留已有改动；无关优化作为建议。检查失败时修复本次修改造成的问题，再运行受影响检查；无新变化不重复已通过检查。

### 生成产物约束

- 不得手工修改 OpenAPI 生成产物。
- `packages/api-client/src/generated/*` 只能由生成脚本产生。
- API 类型变更必须从 FastAPI/Pydantic schema 和路由响应模型开始。
- 如生成产物与预期不一致，必须修正后端 schema 或生成配置，不得直接改生成文件绕过问题。

### API 契约变更约束

修改 API request、response、枚举或状态机时，必须同步检查以下影响面：

- 后端 Pydantic schema
- FastAPI 路由响应模型
- OpenAPI 导出结果
- `packages/api-client` 生成结果
- 管理端调用代码
- 小程序独立仓库 `wangjia-sh-app` 的契约包消费（固定精确版本，破坏性变更需兼容迁移）
- 相关测试

破坏性变更包括删除字段、修改字段名、修改字段类型、修改枚举值、修改状态流转。破坏性变更必须说明影响范围、兼容策略和验证方式；已使用计划时同步记录。

### 数据库变更约束

- 数据库结构变更必须同时更新 SQLAlchemy model 和 Alembic migration。
- 不得只修改 model 而遗漏 migration。
- 删除字段、修改枚举、修改唯一约束、修改外键关系时，必须说明兼容性影响。
- 涉及已有数据迁移时，必须写明迁移策略和回滚风险。

### 安全与敏感信息

- 不得提交酷家乐密钥、AI 供应商密钥、对象存储密钥、数据库密码或任何真实访问凭证。
- 本地环境变量只允许写入 `apps/api/.env`，仓库中只提交 `apps/api/.env.example`。
- 测试样本和录制响应必须脱敏，不得包含真实手机号、用户身份信息或商业敏感数据。
- 日志、测试快照和文档示例不得包含真实密钥或真实用户隐私。

### 依赖管理

- 新增依赖必须说明用途和必要性。
- 不得为很小的问题引入重型依赖。
- 后端依赖必须写入对应 `pyproject.toml`。
- 前端、管理端、小程序和工具依赖必须写入对应 `package.json`。
- 生成工具、构建工具和测试工具也必须纳入依赖管理，不依赖隐式全局安装。

### 协作安全

- 修改文件前必须理解当前内容和已有改动。
- 不得覆盖、删除或回滚他人未确认的改动。
- 不得使用破坏性恢复命令清理工作区。
- 如果当前任务必须修改一个已有不相关改动的文件，应尽量保留原改动并做最小增量修改。
- 如果已有改动导致当前任务无法安全推进，必须先说明冲突点并等待确认。

## Cursor Cloud specific instructions

Cloud Agent 启动前会执行 `.cursor/install.sh`，每次开机执行 `.cursor/start.sh`。不要把数据库、API 或 Vite 放进 install。

- install 安装 WeasyPrint 系统库、Docker（`fuse-overlayfs` 与 `iptables-legacy`）、uv，然后在仓库根目录执行 `npm ci`，并在 `apps/api` 执行 `uv sync --frozen`。缺少 `apps/api/.env` 时从 `.env.example` 复制；不要提交 `.env`。
- start 拉起 Docker，再执行 `scripts/start-local.sh --no-model-derivation`，并在 tmux 会话 `admin` 中运行 `npm run dev:admin`。默认跳过模型派生镜像；需要模型转换时再去掉 `--no-model-derivation`。
- start 把 Docker socket 保持为 `root:docker` 且 `660`，并把当前用户加入 `docker` 组。不要把 `/var/run/docker.sock` 改成 `666`。
- 若 Compose 里的 MinIO 镜像无法拉取，start 会把 `pgsty/silo:RELEASE.2026-10-26T00-00-00Z` 打成该镜像标签后再启动。本地 Compose 已直接使用这个标签。生产 Compose 仍钉已从 Docker Hub 删除的 `minio/minio:RELEASE.2025-04-22T22-12-26Z`，更换生产镜像要单独变更。
- API：`http://127.0.0.1:8001/readyz`。管理端：`http://127.0.0.1:5173/`。本地种子账号是 `admin@wangjia.ai` / `admin123`（仅 `AI_INTERIOR_ENVIRONMENT=local`）。
- 日志在 `/tmp/ai-interior-api.log` 与 `/tmp/ai-interior-admin.log`。tmux 会话名为 `api` 和 `admin`。
- 常用检查：`cd apps/api && uv run ruff check app tests`、`cd apps/api && uv run pytest -n 4 --dist=worksteal`、`npm run typecheck:admin`。

### 交付说明

每个任务结束时，必须简要说明：

- 完成了什么
- 修改了哪些关键文件
- 执行了哪些验证
- 如本次使用了实施计划，说明实施计划状态是否已更新；如未使用计划，可省略该项
- 是否存在遗留问题或下一步建议
