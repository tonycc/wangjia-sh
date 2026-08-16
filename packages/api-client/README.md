# @tonycc/api-client

AI 装修渲染平台的版本化 API 契约包。包内只包含：

- `openapi.json`：由 FastAPI 后端导出的 OpenAPI 契约。
- `src/generated/schema.d.ts`：由 `openapi-typescript` 生成的 TypeScript 类型。

不包含任何密钥、后端实现或运行时逻辑；消费方应以 `import type` 方式引用。

## 使用方式

微信小程序等外部消费方在 `devDependencies` 中固定**精确版本**：

```json
{
  "devDependencies": {
    "@tonycc/api-client": "0.2.0"
  }
}
```

```ts
import type { components, paths } from "@tonycc/api-client";
```

约束：

- 禁止使用 `*`、`latest` 或浮动版本范围。
- 仅使用 `import type`，本包不提供运行时导出。
- 包发布在 GitHub Packages（`npm.pkg.github.com`）。安装方必须是已在包设置中获得
  包级 Read 授权的账号（仅有 PAT scope 而无包级授权会 403），并使用其个人
  `read:packages` 凭据通过环境变量 `CONTRACT_PACKAGE_READ_TOKEN` 注入；CI 使用
  workflow 内置短期 `GITHUB_TOKEN`（需在包设置中授予对应仓库 Actions 读取权限）。

## 消费端 registry 配置

`@tonycc` scope 默认会请求 npmjs.org，消费仓库必须将 scope 映射到 GitHub
Packages。将本包根目录的 `.npmrc.example` 复制为消费仓库根目录的 `.npmrc`：

```ini
@tonycc:registry=https://npm.pkg.github.com
//npm.pkg.github.com/:_authToken=${CONTRACT_PACKAGE_READ_TOKEN}
```

- `.npmrc` 模板不含明文凭据，可以提交；Token 通过环境变量
  `CONTRACT_PACKAGE_READ_TOKEN` 注入。
- 本地开发：开发者在 shell 环境或本地未跟踪的配置中导出该变量。
- CI：将 Token 配置为最小权限只读 Secret，并在 workflow 中注入环境变量。
- 配置完成后，`npm ci` 才能解析该私有包；独立仓库的隔离验证必须覆盖这一点。

## 版本升级规则

遵循 semver，版本一经发布不可覆盖、不可删除：

- **补丁（patch）**：文档、注释或不改变类型的元数据修正。
- **次版本（minor）**：新增接口、新增可选字段等向后兼容变更。
- **主版本（major）**：删除字段、修改字段名/类型、改变状态语义、新增必填字段，
  以及**既有枚举值集合的任何增删**。响应枚举扩展同样视为破坏性变更：小程序端以
  穷举 `Record` 映射状态，旧版本收到新增枚举值会得到未定义文案；只有在客户端建立
  明确的未知值兜底与开放枚举契约后，才可经评审按 minor 处理。

破坏性变更必须先完成服务端兼容（同时支持线上版与待发布版小程序契约），
再发布新的主版本；旧版本只有在确认不再有受支持客户端消费后才能停止维护。

任何 `openapi.json` 或 `src/generated/` 的变更都必须同步递增 `package.json`
的 `version`（CI 的 `check:version-bump` 会强制检查）。

## 发布流程

1. 按生成流程更新契约（禁止手工编辑 `src/generated/*`）：

   ```sh
   (cd apps/api && uv run python scripts/export_openapi.py)
   npm --workspace packages/api-client run generate
   ```

2. 递增 `packages/api-client/package.json` 的 `version`，并在本文件变更记录中
   新增对应条目。
3. 本地验证：`typecheck`、`check:openapi-drift`、`check:contents`。
4. 合并到 `main` 后，由发布负责人创建 tag：`contract-v<version>`
   （例如 `contract-v0.1.0`），触发 `contract-package-publish.yml` 发布。
   发布安全约束：
   - tag 指向的提交必须已合入受保护的 `main`，workflow 会校验祖先关系，
     防止未审查分支通过 tag 获得发布权限；
   - 发布 job 使用受保护 Environment `contract-release`，需在仓库 Settings →
     Environments 中配置 required reviewers（发布管理员）后才可运行；
   - 仓库应通过 Rulesets 限制 `contract-v*` tag 的创建权限（仅发布管理员）。
5. 发布凭据使用受保护 CI Secret `CONTRACT_PACKAGE_PUBLISH_TOKEN`
   （缺省时回退到 workflow 内置 `GITHUB_TOKEN`），不在仓库或 `.npmrc`
   中保存明文凭据。

## 变更记录

### 0.2.0（2026-08-16）

- 新增免费 3D 预览接口 `POST /api/v1/structure-snapshots/{snapshot_id}/preview-artifact`
  （不建渲染任务、不扣额度、不触发 AI），请求体含 `room_id`。
- manifest `DesignAssetBinding` 新增三个**可选**产物字段（向后兼容）：
  `plan_2d`（俯视 2D）、`preview_lod1`（标准 3D，≡既有 `preview_lod`）、
  `preview_lod2`（轻量 3D）。存量资产缺 `plan_2d`/`preview_lod2` 时字段为 `null`，
  不改变 `resolved` 状态。
- 兼容字段 `preview_lod`（≡`preview_lod1`）与 `render_lod` 保留，语义不变。
- 场景编译器版本升级为 `scene-compiler-v8`，旧编译产物按需重编译。
- 均为新增接口 / 新增可选字段，属向后兼容的 minor 变更。

### 0.1.0（2026-08-11）

- 首个可审计契约版本，随微信小程序独立仓库迁移（WX-REPO-001）发布。
- 包名由 workspace 内部的 `@ai-interior/api-client` 更名为 `@tonycc/api-client`，
  类型内容与 `main` 分支当前 OpenAPI 契约一致。
