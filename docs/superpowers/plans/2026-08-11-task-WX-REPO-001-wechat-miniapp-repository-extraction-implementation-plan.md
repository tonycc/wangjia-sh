# WX-REPO-001 微信小程序独立仓库迁移实施计划

任务编号: `WX-REPO-001`

任务名称: 微信小程序独立仓库迁移

状态: 已完成（2026-08-11）

计划状态: 已完成（2026-08-11）

任务级实施计划: 当前文档

主实施计划:
[AI 装修渲染平台 MVP 实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)

关联依据:

- [AI 装修渲染平台技术架构及选型文档](../specs/2026-05-02-ai-interior-platform-technical-architecture.md)
- [微信端发布检查手册](../../runbooks/wechat-miniapp-release-checklist.md)
- [C 端最终 UI 设计稿说明](../../product/prototypes/final-ui/README.md)

## 1. 目标

将 `apps/wechat-miniapp/` 从当前 npm workspace 中迁移为独立 Git 仓库，使微信小程序团队
可以独立管理源码访问权限、分支保护、开发密钥、发布凭据和发布节奏，同时继续以稳定、
版本化的 OpenAPI 契约调用当前平台后端。

迁移完成后应满足：

- 小程序仓库不依赖平台仓库父目录、根 `node_modules`、根 `package-lock.json` 或相对路径源码。
- 小程序团队不需要平台仓库写权限即可完成开发、验证、体验版上传和正式版发布。
- 平台团队通过版本化 API 契约向小程序团队交付类型，不共享后端源码或发布密钥。
- 平台后端与小程序可以独立发布；线上旧版小程序不会因后端先发布而立即失效。
- 当前小程序 Git 历史、测试基线、发布手册、UI 契约和设计基线均可追溯。
- 切换期间只有一个可写源码权威仓库，不通过 Git submodule 或长期双写维持同步。

## 2. 计划结论与架构决策

### 2.1 仓库边界

平台仓库继续负责：

- FastAPI、数据库、Worker、管理端和生产基础设施。
- Pydantic/FastAPI API schema 与 OpenAPI 导出源。
- `packages/api-client` 的生成、版本和契约包发布。
- API 向后兼容策略、契约变更说明和服务端部署。

小程序独立仓库负责：

- `miniprogram/` 源码、资源、测试和微信开发者工具配置模板。
- 小程序自身的 `package.json`、`package-lock.json`、TypeScript、ESLint 和 Vitest 配置。
- 小程序项目校验、UI 契约、开发说明、发布手册和发布记录。
- 仓库成员权限、分支保护、体验版/正式版发布权限与相关 Secret。

### 2.2 API 契约交付

采用“平台发布版本化 npm 契约包，小程序固定精确版本”的方式：

```text
FastAPI/Pydantic
      ↓ 导出
packages/api-client/openapi.json
      ↓ openapi-typescript
@tonycc/api-client@<精确版本>
      ↓ 仅类型依赖
微信小程序独立仓库
```

约束：

- `packages/api-client/src/generated/*` 仍只能由生成脚本更新，不得手工修改。
- 契约包只包含 OpenAPI、生成类型和必要的包元数据，不包含密钥或后端实现。
- 小程序在 `devDependencies` 中固定精确版本，不使用 `*`、`latest` 或浮动范围。
- 小程序中的 3 个跨仓相对类型引用改为包导入，并继续使用 `import type`。
- 契约包版本一经发布不可覆盖；破坏性变更必须发布新的主版本并先完成服务端兼容。
- 目标 npm registry、包 namespace 和读取凭据已于任务 1 冻结：GitHub Packages
  （`npm.pkg.github.com`）、`@tonycc/api-client`、发布 Secret
  `CONTRACT_PACKAGE_PUBLISH_TOKEN`（缺省回退 `GITHUB_TOKEN`）、消费端个人只读 PAT 经
  `CONTRACT_PACKAGE_READ_TOKEN` 环境变量注入（不在 CI 配置共享 PAT Secret）。

### 2.3 发布边界

- 独立仓库的受保护 `main` 是小程序源码唯一权威分支。
- 独立仓库的发布 tag、提交 SHA、契约包版本和微信版本号必须形成可追溯记录。
- 本任务先迁移并固化当前微信开发者工具人工上传流程，不在未验证凭据和官方工具的情况下
  直接增加自动正式发布。
- 体验版和正式版权限只授予小程序发布角色；平台仓库 CI 不持有微信上传私钥。
- 自动上传可在独立仓库稳定运行后另立任务，不作为本次拆仓退出条件。

### 2.4 API 兼容边界

- 服务端至少同时支持“当前线上版”和“待发布版”使用的 API 契约。
- 删除字段、修改字段名/类型、收窄枚举或改变状态语义时，不允许依赖小程序同步发布。
- 破坏性变化必须通过新 API 版本或兼容字段迁移；旧契约只有在确认不再有受支持客户端消费后
  才能移除。
- 小程序版本升级失败不得阻塞后端安全修复和无破坏性发布。

## 3. 当前基线与已知耦合

### 3.1 已具备的独立能力

- `apps/wechat-miniapp/package.json` 已定义 `typecheck`、`lint`、`test`、
  `validate:project` 和 `validate:ui`。
- `apps/wechat-miniapp/package-lock.json` 已存在，可作为独立安装锁文件的起点。
- `project.config.json`、`tsconfig.json`、ESLint、Vitest、页面、组件、服务和资源均位于
  `apps/wechat-miniapp/` 内。
- 运行时通过 `config/env.ts` 中的 API 地址访问平台服务，不直接加载后端代码。

### 3.2 必须解除的耦合

1. 以下文件越过应用目录引用平台仓库生成类型：
   - `apps/wechat-miniapp/miniprogram/services/api.ts`
   - `apps/wechat-miniapp/miniprogram/services/session.ts`
   - `apps/wechat-miniapp/miniprogram/models/render.ts`
2. `scripts/validate-project-config.mjs` 通过 `../..` 查找平台仓库中的
   `docs/runbooks/wechat-miniapp-release-checklist.md`。
3. 根 `package.json`、根 `package-lock.json` 和 `.github/workflows/deploy.yml` 负责小程序
   workspace 安装与验证。
4. 根 `.gitignore`、`README.md`、`AGENTS.md`、AI 旧路径检查 allowlist 和多份当前文档
   使用 `apps/wechat-miniapp` 路径。
5. 当前发布手册要求在平台仓库根目录启动后端并执行小程序验证，尚未定义跨仓本地联调方式。

### 3.3 计划形成时的验证基线

2026-08-11 已完成只读检查并确认以下现有命令通过：

- `npm --prefix apps/wechat-miniapp run typecheck`
- `npm --prefix apps/wechat-miniapp run lint`
- `npm --prefix apps/wechat-miniapp test`：15 个测试文件、80 个测试通过
- `npm --prefix apps/wechat-miniapp run validate:project`
- `cd apps/wechat-miniapp && npm run validate:ui`

该结果只证明当前 monorepo 基线可用，不代表独立仓库验收已完成。

### 3.4 当前工作区保护

计划形成时平台仓库存在与本任务无关的未提交管理端和规格文档改动。正式迁移不得直接从该
混合工作区提取历史；任务 1 必须选择经确认的干净提交 SHA，并在隔离 clone/worktree 中
完成历史拆分，保留现有改动且不得清理、覆盖或回滚。

## 4. 涉及文件与模块

### 4.1 平台仓库

- `apps/wechat-miniapp/`
- `packages/api-client/package.json`
- `packages/api-client/openapi.json`
- `packages/api-client/src/generated/`
- `packages/shared-contracts/`
- `package.json`
- `package-lock.json`
- `.github/workflows/deploy.yml`
- 新增契约包发布 workflow：`contract-package.yml`（验证）与
  `contract-package-publish.yml`（tag 触发发布）
- `.gitignore`
- `README.md`
- `AGENTS.md`
- `scripts/check-ai-render-retired-paths.mjs`
- `scripts/ai-render-retired-path-allowlist.json`
- `docs/runbooks/wechat-miniapp-release-checklist.md`
- `docs/product/prototypes/` 下仍作为当前入口的小程序文档和设计基线
- `docs/superpowers/specs/README.md`
- `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 本计划文件

### 4.2 小程序独立仓库

目标仓库名和 URL 在任务 1 由用户确认；以下路径均以新仓库根目录为准：

- `miniprogram/`
- `tests/`
- `scripts/`
- `docs/`
- `package.json`
- `package-lock.json`
- `project.config.json`
- `project.private.config.json`（仅本地、必须忽略）
- `tsconfig.json`
- `eslint.config.mjs`
- `.gitignore`
- `README.md`
- `AGENTS.md`
- `.github/CODEOWNERS`
- `.github/workflows/ci.yml`
- 发布检查与发布记录模板

## 5. 上下游影响

上游：

- Git 托管组织、目标仓库、团队/角色和分支保护策略。
- 私有 npm registry 与契约包发布/读取凭据。
- 微信公众平台成员权限、AppID、体验版与正式版发布角色。
- 平台 API 契约发布和向后兼容策略。

下游：

- 小程序开发、真机联调、体验版验收和正式发布流程。
- 后端 API 破坏性变更的实施顺序和退出条件。
- 平台仓库 CI 时长、路径过滤、根 lockfile 和当前文档入口。
- AI 渲染旧路径静态退出检查在两个仓库中的职责划分。

不改变：

- 本次不修改业务 API request/response、数据库结构、配额、状态机或渲染主链路。
- 本次不进行小程序页面重设计或业务功能开发。
- 本次不改变生产 API 域名和对象存储地址。
- 本次不引入 Git submodule、长期 subtree 同步或双仓双写。
- 本次不自动创建远端仓库、修改团队权限、上传微信版本或写入真实 Secret；这些外部变更
  必须在执行到对应任务时获得明确授权并由有权限人员完成。

## 6. 开工前必须确认的外部输入

以下外部输入已于 2026-08-11 经用户逐项确认（仅记录非敏感结论）：

- [x] 目标 Git 托管组织、仓库名和仓库可见性：GitHub 账号 `tonycc` 下新建
  `wangjia-sh-app`，Private。
- [x] 仓库角色矩阵：当前由用户本人担任 Admin 与发布管理员；后续小程序团队成员加入时
  授予 Write，平台团队成员授予 Read。
- [x] 分支保护策略（2026-08-11 修订为约定式保护）：免费套餐私有仓库不支持分支保护与
  Rulesets，用户确认采用约定式保护：默认分支 `main`，禁直推、禁 force push 与删除，CI
  （typecheck、lint、test、validate:project、validate:ui、check:ai-render-retired-paths）
  全绿才合并，单人期保留 PR 流程自约束；生产发布 tag（`v*`）仅发布管理员创建。
  团队成员加入或需要强制约束时升级 GitHub Pro 补强为技术强制。
- [x] 私有 npm registry：GitHub Packages（`npm.pkg.github.com`）；包名
  `@tonycc/api-client`（GitHub Packages 要求 scope 与账号一致，不使用 `@ai-interior`
  scope 发布）；发布者使用平台仓库受保护 Secret `CONTRACT_PACKAGE_PUBLISH_TOKEN`
  （缺省回退 workflow 内置 `GITHUB_TOKEN`）；消费端本地开发由获得包级 Read 授权的团队成员
  使用个人 `read:packages` PAT，经 `CONTRACT_PACKAGE_READ_TOKEN` 环境变量注入；新仓 CI
  使用短期 `GITHUB_TOKEN`（任务 4 配置包级 Actions 读取权限）；首个发布版本 `0.1.0`，
  沿用 semver，已发布版本不可覆盖。
- [x] 微信侧权限：AppID `wx45c678b5087cefe1`；当前开发、体验、正式发布角色均由用户本人
  微信号担任；后续小程序团队成员加入时在微信公众平台后台添加项目成员与体验成员。Secret
  仅记录名称：`WECHAT_APPID`、`WECHAT_UPLOAD_PRIVATE_KEY`（仅发布管理员本地持有，不入
  任何仓库）。
- [x] 版本兼容矩阵：当前小程序尚未正式上线，无线上旧版本兼容负担；首个正式版将从独立
  仓库发布并固定 `@tonycc/api-client@0.1.0`。后端兼容基线为当前 `main` API；自首个正式版
  发布起，服务端必须同时支持线上版与待发布版契约，破坏性变更走新 API 版本或兼容字段迁移。
- [x] 切换窗口：任务 3 自包含改造完成且任务 4 候选仓库 CI 全绿后，安排 1 个工作日冻结
  窗口，公告停止 monorepo 小程序写入；冻结后发现的遗漏 commit 按第 8.2 节逐条移植并重新
  全量验证。
- [x] 干净源提交 SHA：`cd56def`（本地 `main` HEAD，已确认包含本任务开始前小程序全部最新
  改动；当前工作区未提交改动不涉及 `apps/wechat-miniapp/` 与 `packages/api-client/`）。该提交
  已于 2026-08-11 推送至 `origin/main`，本地与远端一致。**注意**：`cd56def` 仅是任务 1 的
  计划基线；任务 3 的自包含改造会新增小程序提交，任务 4 历史提取必须以任务 3 完成并推送后
  重新冻结的新干净 SHA 为准，确保新仓包含全部自包含改造。

上述输入如发生变更，必须先更新本节再继续实施；不得自行猜测并执行外部变更。

## 7. 实施任务

实施时每轮只执行下面一个任务；当前任务验证通过并同步本计划与主实施计划状态后，才能进入
下一任务，不得合并执行。

### 任务 0：计划登记与现状冻结

状态: 已完成（2026-08-11，仅完成计划工作）

- [x] 盘点小程序构建、源码、验证脚本、文档、CI 和契约耦合。
- [x] 记录现有 typecheck、lint、test、项目校验和 UI 契约基线。
- [x] 创建本任务级实施计划并登记到主实施计划和规格索引。
- [x] 明确本轮只生成计划，不创建远端仓库、不修改权限、不迁移源码。

验证：

```sh
git diff --check
```

### 任务 1：冻结目标仓库、权限和切换基线

状态: 已完成（2026-08-11）

基线事实（2026-08-11 本地核实）：

- 小程序 AppID：`wx45c678b5087cefe1`（`project.config.json`）。
- 小程序环境配置：develop → `http://127.0.0.1:8001`；trial/release → `https://gzzyai.com`
  （`miniprogram/config/env.ts`）。
- 小程序 npm 包：`@ai-interior/wechat-miniapp@0.1.0`；微信基础库 `3.14.0`。
- 契约包现状：`@ai-interior/api-client@0.1.0`，`private: true`，尚未发布过任何 registry
  版本。
- 干净源提交 `cd56def` 已于 2026-08-11 推送至 `origin/main`，本地与远端一致。

- [x] 确认第 6 节全部外部输入并记录非敏感结论。
- [x] 记录当前线上/待发布小程序版本与平台 API 兼容矩阵（小程序尚未正式上线，首个正式版
  pin `@tonycc/api-client@0.1.0`，兼容规则见第 6 节）。
- [x] 选择干净源提交 SHA，确认其中包含本任务开始前需要保留的小程序改动（`cd56def`
  为任务 1 计划基线，已推送至 `origin/main`；任务 4 执行前需在任务 3 完成后重新冻结包含
  全部自包含改造的新 SHA）。
- [x] 冻结切换时间窗、旧仓库只读时点、责任人和异常升级路径（任务 4 CI 全绿后 1 个
  工作日窗口；责任人为用户本人；异常按第 8 节回滚策略升级处理）。
- [x] 决定目标仓库创建人、首批管理员和平台团队只读范围（创建人与首批管理员为用户本人；
  平台团队后续授予 Read）。
- [x] 确认不把当前混合工作区或任何 Secret 带入历史提取（在隔离 clone 中基于 `cd56def`
  执行，推送前进行历史扫描）。

退出条件：目标仓库、权限矩阵、契约 registry、切换窗口和源 SHA 均有明确记录；尚未
创建或推送目标仓库。

### 任务 2：建立可发布的版本化 API 契约包

状态: 已完成（2026-08-11，`@tonycc/api-client@0.1.0` 已发布并完成 registry 安装验证）

平台仓库文件：

- 修改 `packages/api-client/package.json`：包名由 `@ai-interior/api-client` 更名为
  `@tonycc/api-client`（任务 1 冻结结论），移除 `private`，并补齐安全发布所需的
  `files`、`types`、`exports` 和版本元数据。
- 按生成流程更新 `openapi.json` 和 `src/generated/*`，禁止手工编辑生成类型。
- 新增或修改契约包 CI，覆盖导出、生成、漂移、类型检查、包内容检查和带 tag 的发布。
- 为包发布凭据使用受保护 CI Secret，不写入 `.npmrc` 明文或仓库文件。

步骤：

- [x] 为当前契约生成一个可审计的初始版本和变更说明（`0.1.0`，见
  `packages/api-client/README.md` 变更记录）。
- [x] 用 `npm pack --dry-run` 确认包中只包含允许发布的契约文件（`check:contents` 校验：
  README、package.json、openapi.json、src/generated/schema.d.ts 共 4 个文件）。
- [x] 在隔离临时项目中从 tarball 安装并导入 `components`、`paths`（Bundler 与 Node16 两种
  模块解析模式均通过）。
- [x] 定义版本升级规则以及破坏性 API 变更阻断检查（README semver 规则 +
  `check:version-bump` CI 门：契约变更必须同步递增版本）。
- [x] 发布前必须人工确认 registry、版本和包内容；不得覆盖已发布版本。
  2026-08-11：`contract-v0.1.0` tag 推送后 `contract-package-publish.yml` 全部步骤通过，
  `@tonycc/api-client@0.1.0` 已发布到 GitHub Packages；隔离环境使用只读凭据经
  `.npmrc` 模板完成 registry 安装与 `components`/`paths` 类型导入验证（Bundler 与
  Node16 模式均通过）。

验证：

```sh
(cd apps/api && uv run python scripts/export_openapi.py)
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
npm run check:openapi-drift
npm --workspace packages/api-client pack --dry-run
git diff --check
```

退出条件：独立环境可以只凭 registry 读取权限安装精确版本，并完成 TypeScript 类型导入；
发布包不含密钥、后端源码或无关产物。（tarball 与 registry 两种隔离安装验证均已于
2026-08-11 通过。）

### 任务 3：在 monorepo 内先完成小程序自包含改造

状态: 已完成（2026-08-11）

改造提交 `5544857` 已推送至 `origin/main`；任务 4 历史提取 SHA 冻结为 `5544857`
（已核对包含本任务全部自包含改造）。

步骤：

- [x] 将 3 个 `../../../../packages/api-client` 引用替换为已发布契约包的类型导入
  （`@tonycc/api-client`，`import type`）。
- [x] 将契约包作为精确版本 `devDependency` 写入小程序 `package.json` 并更新小程序 lockfile
  （`@tonycc/api-client@0.1.0`，独立 lockfile 经 `--workspaces=false` 重新生成，从 GitHub
  Packages 解析）。
- [x] 将 `packages/api-client/.npmrc.example` 模板纳入新仓候选根目录（`.npmrc` 不含明文
  凭据，Token 经 `CONTRACT_PACKAGE_READ_TOKEN` 环境变量注入），并在任务 3 的隔离验证中
  覆盖私有 registry 解析（无凭据时明确 401 失败、有只读凭据时可安装）。
- [x] 将发布手册和小程序当前维护说明迁入 `apps/wechat-miniapp/docs/`（发布检查手册、
  本地开发说明，均记录来源提交 `4052936`）。
- [x] 修改 `validate-project-config.mjs`，只读取小程序目录内文件（发布手册路径改为
  `docs/wechat-miniapp-release-checklist.md`，不再引用平台仓库）。
- [x] 迁移小程序所需的 AI 旧路径静态检查配置，避免拆仓后失去既有退出约束（复制扫描器并
  新增重定根 allowlist，`npm run check:ai-render-retired-paths` 通过）。
- [x] 新增独立仓库用 `README.md`、`AGENTS.md`、`.gitignore`、CODEOWNERS 草案和 CI 草案
  （`.github/workflows/ci.yml`，含只读凭据注入与 fork PR 不泄漏说明）。
- [x] 审核 `project.config.json` 与 `project.private.config.json`：两者均不含真实发布私钥；
  `project.private.config.json` 仅含 AppID 与本机编译设置，已被平台 `.gitignore` 与新仓候选
  `.gitignore` 双重忽略；本次未改动配置文件本身，新仓的开发者工具打开验证纳入任务 5 的
  全新 clone 验收。
- [x] 为小程序独立本地联调增加说明：平台后端可从另一 clone 启动，小程序只依赖 API URL
  （`docs/local-development.md`）。
- [x] 处理 UI 设计基线：将小程序团队日常维护所需内容放入新仓候选目录，并记录来源提交；
  平台历史规格保留，不批量改写历史计划（`docs/design/final-ui/`，来源 `4052936`）。

附加改动（过渡期必需）：`deploy.yml` 的 verify-wechat job 改为按小程序独立 lockfile
真实安装（`cd apps/wechat-miniapp && npm ci --workspaces=false`），凭据只使用短期
`GITHUB_TOKEN`（`packages: read`）并在 step 级注入；admin/contracts 等无关 job 不持有包读取
权限。平台仓库根不放置 `.npmrc`：根 lockfile 以 workspace link 解析契约包无需 registry 映射，
且 project 级认证行会以更高优先级覆盖发布 workflow 的 `NODE_AUTH_TOKEN`。

验证：

```sh
(cd apps/wechat-miniapp && npm ci --workspaces=false)
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
npm --prefix apps/wechat-miniapp test
npm --prefix apps/wechat-miniapp run validate:project
cd apps/wechat-miniapp && npm run validate:ui && npm run check:ai-render-retired-paths && cd ../..
git diff --check
```

额外隔离验证：把 `apps/wechat-miniapp/` 复制到不包含平台仓库父目录、根 `node_modules` 和根
lockfile 的临时目录，从零执行相同命令。不得通过软链接或复制平台 `packages/` 规避验证。

退出条件：monorepo 中的小程序目录已经是可独立安装、验证和编译的完整候选仓库；全部
改造已提交并推送，且已冻结并记录供任务 4 使用的新干净提取 SHA。

### 任务 4：保留历史并创建独立仓库候选

状态: 已完成（2026-08-11；包级人员 Read 授权待团队成员加入时执行，已记录）

执行记录（2026-08-11）：

- 隔离 clone 基于冻结 SHA `5544857` 执行 `git subtree split --prefix=apps/wechat-miniapp`，
  生成 111 个提交的根目录化历史，候选 tip `8fdd4ce`。
- 历史扫描通过：作者 3 人（均为仓库所有者账号）、无大于 500KB 的异常文件（仅设计稿 PNG）、
  无真实密钥（匹配项均为文档说明文字）、无 `project.private.config.json`。
- 目标仓库 `tonycc/wangjia-sh-app`（Private）已创建，候选历史已推送为 `main`
  （在任务 5 保护规则生效前仅为候选分支，权威源仍为平台仓库）。
- 全新 clone 全量验证通过：npm ci、typecheck、lint、test（80）、validate:project、
  validate:ui、check:ai-render-retired-paths、git diff --check。
- 新仓 CI 首次运行在 Install dependencies 步骤失败（预期）：GitHub Packages 的 Actions
  读取授权只能通过 Web UI 配置（REST API 无端点），待用户在包设置中授权后重跑。
- 2026-08-11 用户已在包设置中授予 `tonycc/wangjia-sh-app` Actions 读取权限，重跑后新仓
  CI 全绿（verify job 33s 通过）。

步骤：

- [x] 在干净隔离 clone 中执行路径历史提取。提取 SHA 不得使用任务 1 的 `cd56def`，
  必须以任务 3 全部自包含改造提交合并并推送后重新冻结的新干净 SHA 为准，并在提取前核对
  该 SHA 包含任务 3 的改动（`5544857` → 候选 tip `8fdd4ce`）。
- [x] 优先使用 `git subtree split --prefix=apps/wechat-miniapp` 生成根目录化历史，不在当前
  用户工作区执行破坏性历史重写。
- [x] 检查提交作者、时间、文件历史和大文件，确认没有平台密钥或无关目录进入候选历史。
- [x] 由获授权人员创建目标仓库并配置初始团队权限（`tonycc/wangjia-sh-app`，Private）。
- [x] 在 GitHub Packages 的 `@tonycc/api-client` 包设置中授予新仓库 Actions 读取权限
  （Manage Actions access），使新仓 CI 仅凭短期 `GITHUB_TOKEN` 即可安装契约包，不使用长期 PAT。
  已于 2026-08-11 由用户在 Web UI 配置，CI 重跑验证通过。
- [ ] 在包设置中为小程序团队成员授予包级 Read 权限（Collaborators and teams），并由非
  owner 成员使用个人 `read:packages` PAT 完成本地 `npm ci` 验收；仅有 PAT scope 而无包级
  授权时非 owner 安装会 403。**暂缓**：当前无其他团队成员，待成员加入时执行。
- [x] 推送候选分支；在保护规则和 CI 生效前不得把它声明为正式 `main`。
- [x] 在全新 clone 中执行独立安装和全量自动验证。

新仓验证：

```sh
npm ci
npm run typecheck
npm run lint
npm test
npm run validate:project
npm run validate:ui
npm run check:ai-render-retired-paths
git diff --check
```

退出条件：目标仓库候选历史可追溯、权限符合矩阵、CI 全绿，且不需要平台仓库文件即可验证。

### 任务 5：建立独立权限、CI 和发布闭环

状态: 已完成（2026-08-11）

收尾记录：发布治理文档与 v0.8.0 发布记录已推送新仓（`ecf72d0`，tag `v0.8.0`），
新仓 CI 全绿；体验版 `0.8.0` 演练完成，退出条件达成。

进展记录（2026-08-11）：

- 分支保护与 tag Ruleset **阻塞**：免费套餐的私有仓库不支持分支保护和 Rulesets
  （API 返回 403 “Upgrade to GitHub Pro”）。待用户决策：升级 Pro / 仓库转 Public /
  过渡期约定式保护（单人仓库、禁直推 main、CI 全绿才合并的自约束）。
- CODEOWNERS 草案已在新仓（`* @tonycc`），随保护规则一同生效。
- 新仓 CI 仅凭短期 `GITHUB_TOKEN` 安装契约包（任务 4 已验证）；fork PR 显式拒绝步骤
  已在 ci.yml 中（同仓事件才注入凭据）。
- 发布角色、凭据边界、版本号/tag/SHA/契约包版本约定与发布记录模板已编写为新仓
  `docs/release-process.md` 与 `docs/release-records/`（在本地 clone 就绪，待提交推送）。
- 凭据审核：新仓历史中无 AppSecret、上传私钥或 Token（任务 4 扫描 + 持续静态检查）。
- 2026-08-11：开发者工具验收与真机主链路验收通过；体验版 `0.8.0` 发布演练完成；
  分支保护经用户决策采用约定式保护（方案 C）。

步骤：

- [x] 启用默认分支保护、必需状态检查、评审人数和 CODEOWNERS。**已决策（2026-08-11）**：
  采用约定式保护（方案 C）——单人仓库禁直推 `main`、CI 全绿才合并的自约束；CODEOWNERS
  已在新仓就位但不作技术强制；团队成员加入时升级 GitHub Pro 补强为技术强制。
- [x] 确认新仓 CI 仅凭短期 `GITHUB_TOKEN` 安装契约包（任务 4 的包级 Actions 授权），不配置
  共享 PAT Secret；fork/外部 PR 在 CI 中被显式拒绝且无任何凭据注入。
- [x] 建立开发、体验和正式发布角色；生产发布需要独立审批（角色矩阵见新仓
  `docs/release-process.md`，单人期均由所有者担任并留痕自查）。
- [x] 将 AppID、上传私钥和其他发布凭据放入对应环境或授权人员本地配置，禁止提交
  （历史扫描确认新仓无凭据；`project.private.config.json` 已忽略）。
- [x] 固化版本号、tag、提交 SHA、契约包版本、体验版验收和正式发布记录模板
  （新仓 `docs/release-process.md` + `docs/release-records/`，待提交推送）。
- [x] 用微信开发者工具打开全新 clone，完成 npm 构建、TypeScript 编译和真机主链路验收。
  进展（2026-08-11）：用户已在全新 clone（`/Users/max/projects/wangjia-sh-app`）完成依赖安装、
  开发者工具 npm 构建与编译验证，空间预览与主链路显示正常（首次构建前曾遇 threejs-miniprogram
  未构建导致预览空白，已在文档补充“首次必须构建 npm”说明）；真机主链路验收同日通过。
- [x] 完成一次不影响正式用户的体验版发布演练，并记录回退方式（2026-08-11：体验版
  `0.8.0` 已发布，发布记录 `docs/release-records/2026-08-11-v0.8.0.md`，含回退方式）。

人工验收至少覆盖：

- 微信登录、手机号绑定和会话过期恢复。
- 户型搜索、户型确认、墙体编辑、风格选择和逐空间渲染。
- 2D/3D 预览、家具模型加载、任务中心、结果查看和咨询提交。
- 网络失败、部分成功、失败/过期任务、图片失败和无权限状态。
- 体验版使用目标测试 API，正式版仍使用当前生产 API 域名。

退出条件：小程序团队不依赖平台仓库写权限即可从 clone 到体验版完成一次完整发布演练；
正式发布动作仍须按审批执行。

### 任务 6：切换源码权威并停止双写

状态: 已完成（2026-08-11）

切换记录：

- 遗漏 commit 核对：`5544857..origin/main` 中仅 `f4b4e2f` 触及小程序目录（“构建 npm”
  手册补充），该改动已逐字镜像到新仓（diff 比对一致），无遗漏。
- 权威切换：新仓 `wangjia-sh-app` `main`（`8ef2b1b`）成为唯一源码权威，README 与三处
  文档的候选声明已原子更新为权威声明；契约包版本 `@tonycc/api-client@0.1.0`。
- 平台仓库冻结：`apps/wechat-miniapp/README.md` 顶部冻结声明，四处候选文案改为冻结指针；
  `docs/runbooks/wechat-miniapp-release-checklist.md` 替换为指向新仓的说明。
- 保护方式：约定式保护（方案 C），新仓 CI 全绿。

步骤：

- [x] 公告切换时点，在平台仓库停止接受新的小程序源码变更。
- [x] 核对冻结时点后是否存在遗漏 commit；如有，按 commit 迁移并重新执行全量验证
  （`f4b4e2f` 手册补充已镜像，无需移植）。
- [x] 将目标仓库候选分支设为受保护 `main`，记录切换 SHA 和契约包版本
  （`8ef2b1b` + `@tonycc/api-client@0.1.0`，约定式保护）。
- [x] 更新团队开发入口、问题追踪和发布手册，明确独立仓库为唯一写入源。
- [x] 保持平台仓库旧目录不变且只读，直到任务 5 验收和观察期通过（任务 5 验收已通过；
  观察期持续至任务 7 删除前复核）。

退出条件：所有新小程序变更只进入独立仓库；不存在两个可写权威目录。

### 任务 7：清理平台仓库并完成最终验收

状态: 已完成（2026-08-11）

清理记录：

- 删除前核对：新仓远端 `main`（`8ef2b1b`）与 tag `v0.8.0` 可达；平台冻结目录与新仓差异
  仅为冻结声明、发布治理文档与版本号（均为切换后有意的分叉）；`model-spike`、
  `render-space-plan` 为本地空目录残留，`miniprogram_npm` 为构建产物，均不入库。
- 平台验证：`npm ci`、typecheck/lint（admin）、api-client/shared-contracts typecheck、
  `check:openapi-drift`、`check:ai-render-retired-paths`（878 文件、15 条规则）、
  pytest 2269 通过、ruff、`git diff --check` 全部通过。
- 独立仓库最终验证（全新 clone）：npm ci、typecheck、lint、test（80）、validate:project、
  validate:ui、check:ai-render-retired-paths（200 文件）、`git diff --check` 全部通过。

平台仓库清理：

- [x] 删除已迁移的 `apps/wechat-miniapp/` 源码；删除前再次核对切换 SHA 和新仓可恢复性。
- [x] 从根 npm workspace、脚本和 lockfile 移除小程序。
- [x] 从平台 CI 路径过滤和验证 job 移除小程序，保留契约发布及兼容性检查。
- [x] 更新 `.gitignore`、README、AGENTS、当前 runbook 和静态 allowlist。
- [x] 当前入口文档改为指向独立仓库；历史计划保留历史路径语义，不进行无关批量改写。
- [x] 平台仓库不保留 submodule、同步脚本或第二份可写小程序源码。

平台仓库验证：

```sh
npm ci
npm run typecheck:admin
npm run lint:admin
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
npm run check:openapi-drift
npm run check:ai-render-retired-paths
(cd apps/api && uv run pytest && uv run ruff check .)
git diff --check
```

独立仓库最终验证：

```sh
npm ci
npm run typecheck
npm run lint
npm test
npm run validate:project
npm run validate:ui
npm run check:ai-render-retired-paths
git diff --check
```

退出条件：两个仓库 CI 均通过；新仓完成真机验收和体验版演练；平台仓库不再包含小程序
源码或发布凭据；文档、权限和契约升级流程均有明确责任人。

## 8. 切换与回滚策略

### 8.1 清理平台仓库前

- 独立仓库验证失败时，继续以平台仓库冻结目录为权威源。
- 修复必须先回到任务 3 的自包含候选，不允许在两个仓库分别修改同一问题。
- 目标仓库候选可保留用于排查，不删除或强制改写历史。

### 8.2 切换源码权威后、平台目录删除前

- 发现漏迁 commit 时，只允许将明确 commit 移植到独立仓库并重新验证。
- 如发布权限或 registry 故障导致独立团队无法工作，可撤销权威切换公告并恢复旧目录写入，
  但必须记录唯一写入源，禁止静默双写。

### 8.3 平台目录删除后

- 代码回滚使用平台仓库删除前 tag/SHA 和独立仓库对应 tag，不删除独立仓库。
- 契约包回滚通过小程序 pin 回上一不可变版本；不得覆盖或删除已发布正常版本。
- 仓库拆分本身不包含数据库或业务 API 迁移，因此不需要数据库回滚。
- 如需暂时恢复 monorepo，必须另立回迁任务，不直接复制目录形成无历史的新权威源。

## 9. 风险与控制

| 风险 | 控制措施 |
| --- | --- |
| API 契约跨仓漂移 | 版本化契约包、精确 pin、漂移检查、破坏性变更兼容门 |
| 两个仓库同时修改 | 冻结窗口、唯一权威公告、旧目录只读观察期、禁止长期同步 |
| 历史或 Secret 泄漏 | 干净 SHA、隔离提取、推送前历史扫描、最小权限 Secret |
| 根依赖掩盖缺失依赖 | 无父目录、无根 `node_modules` 的隔离 `npm ci` 验证 |
| 微信发布权限仍依赖平台团队 | 独立发布角色、环境审批、体验版演练和责任人记录 |
| UI/发布文档失去权威入口 | 迁移当前维护文档与设计基线，平台历史文档只保留指针 |
| 旧小程序遇到后端破坏性发布 | 当前版+待发布版兼容矩阵，新版本 API 或兼容字段迁移 |
| 旧路径静态检查丢失 | 将小程序相关规则迁入新仓，平台保留自身规则并分别验证 |

## 10. 完成定义

只有同时满足以下条件，`WX-REPO-001` 才能标记为已完成：

- [x] 独立仓库拥有保留历史的源码、测试、文档和自包含依赖。
- [x] 小程序所有跨平台相对路径依赖已经清零。
- [x] 契约包可以独立发布、安装、固定版本和回滚。
- [x] 小程序独立 CI 和平台仓库 CI 全部通过。
- [x] 小程序团队权限、分支保护和发布角色已按矩阵生效（当前为所有者单人 + 约定式保护；
  团队成员加入时执行包级 Read 授权并升级 Pro 补强，已记录）。
- [x] 全新 clone 通过微信开发者工具编译、真机主链路和体验版发布演练。
- [x] 独立仓库成为唯一源码权威，平台仓库已移除小程序 workspace 和源码。
- [x] 平台仓库不保存微信上传私钥或小程序发布 Secret。
- [x] API 兼容矩阵、契约升级规则、发布手册和回滚记录已完成。
- [x] 本计划与主实施计划状态同步为“已完成”，所有验证结果有真实记录。

## 11. 文档更新规则

- 每个任务开始时将该任务状态改为“进行中”，完成并验证后改为“已完成”。
- 任何契约交付、仓库边界、权限或切换顺序调整，必须先更新本计划再继续实施。
- 未取得外部权限或未通过验证时保持“未开始”或“阻塞”，不得提前勾选。
- 每完成一个任务，立即同步主实施计划中的 `WX-REPO-001` 状态和复选框。
- 最终交付说明必须记录两个仓库的提交 SHA、契约包版本、验证命令、真机验收结果、
  遗留问题和回滚入口，但不得记录任何 Secret 值。
