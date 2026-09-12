# AI 模型配置中心设计

## 1. 文档状态

- 日期：2026-06-30
- 状态：已确认
- 适用范围：运营端 AI 模型配置、后端模型配置 API、渲染运行时模型选择
- 设计基线：采用完整模型管理方式实现前后端，不迁移、不兼容读取旧 `ai_providers` 数据

## 2. 背景与目标

当前运营端把 OpenAI 与万相配置平铺在同一表单中，供应商状态、连接参数、模型参数、密钥和测试动作缺少清晰层级；Token Plan 又因历史兼容逻辑复用 `openai_*` 字段，界面概念与真实图片生成协议不一致。

本次将页面重构为通用的“AI 模型配置中心”，以模型配置为核心实体，实现：

- 保存多套图像模型配置；
- 通过供应商预设快速填写协议与默认参数；
- 支持自定义模型服务地址；
- 每个租户只允许一个默认模型；
- 只有通过基础连接测试的模型才能设为默认；
- 渲染运行时按默认模型的 API 协议构建适配器；
- API Key 加密存储且永不返回明文。

## 3. 范围与非目标

### 3.1 本次范围

- 新增 AI 模型配置数据表和 Alembic migration；
- 新增模型配置 CRUD、测试和设为默认 API；
- 新增供应商预设注册表；
- 重构运营端 AI 配置页面；
- 重构渲染适配器选择逻辑；
- 支持 `Alibaba Multimodal Generation` 与 `OpenAI Images API`；
- 同步 OpenAPI、生成 API client 并覆盖相关测试。

### 3.2 非目标

- 不迁移旧 `AdminConfig.ai_providers` 数据；
- 不兼容读取旧 `ai_render_provider`、`wanxiang_*` 或 `openai_*` AI 运行配置；
- 不实现自动故障切换、权重路由或多模型负载均衡；
- 不支持 Chat Completions、Responses、ComfyUI、Stable Diffusion 等其他协议；
- 不自动执行可能计费的真实生成测试。

## 4. 页面信息架构

### 4.1 模型列表

“AI 供应商”导航项改为“AI 模型”。主区域以卡片展示模型配置，每张卡片包含：

- 配置名称；
- 供应商预设名称；
- API 协议；
- 模型 ID；
- 密钥是否已配置；
- 验证状态与最近测试时间；
- “默认使用”标识；
- 测试、编辑、设为默认、删除操作。

页面顶部提供“添加模型”按钮。没有默认模型时，页面顶部显示阻断式警告，提示完成“保存模型 → 基础连接测试 → 设为默认”。

### 4.2 添加与编辑弹窗

弹窗采用“供应商预设 / 自定义配置”双模式。

通用字段：

- 配置名称；
- API 协议；
- 请求地址模式：基础地址或完整请求地址；
- 请求地址；
- 模型 ID；
- API Key；
- 高级配置。

新增模型时必须填写 API Key。编辑时密钥输入框默认留空，留空表示保持不变，并提供独立的清除操作。弹窗只负责保存，不在保存时自动切换默认模型。

### 4.3 高级配置

高级配置按协议展示：

- Alibaba Multimodal Generation：图片尺寸、请求超时；
- OpenAI Images API：图片尺寸、质量、输出格式、请求超时。

协议变化时重新应用协议默认值，但不得静默覆盖用户已经修改的字段；若存在覆盖风险，必须二次确认。

## 5. 供应商预设与协议

### 5.1 供应商预设

首版提供：

| 预设 | API 协议 | 默认请求地址 | 说明 |
| --- | --- | --- | --- |
| 通义万相 | `ali_multimodal` | `https://dashscope.aliyuncs.com` | DashScope 官方图像生成服务 |
| 百炼 Token Plan | `ali_multimodal` | 不写死工作空间地址 | 用户填写百炼 MaaS 提供的公网 HTTPS 地址 |
| OpenAI | `openai_images` | `https://api.openai.com/v1` | OpenAI 官方 Images API |
| 自定义配置 | 用户选择 | 用户填写 | 仅支持当前已实现的两个协议 |

供应商预设负责填充协议、默认请求地址和协议参数，不决定运行时模型；运行时只读取“默认模型”。

### 5.2 协议定义

`ali_multimodal` 对应 Alibaba Multimodal Generation，请求路径：

```text
/../development/api-integration/v1/services/aigc/multimodal-generation/generation
```

`openai_images` 对应 OpenAI Images API，请求路径：

```text
/images/generations
```

百炼 Token Plan 虽提供部分 OpenAI 兼容接口，但当前图片生成使用 Alibaba Multimodal Generation，因此归入 `ali_multimodal`。

## 6. 请求地址规则

### 6.1 地址模式

- 基础地址：系统根据协议拼接固定生成路径；
- 完整请求地址：系统直接使用用户填写的完整 URL。

页面字段名称统一使用“请求地址”，并明确显示当前地址模式。

### 6.2 安全限制

所有环境采用相同限制：

- 只允许 `https`；
- 禁止 URL 用户名和密码；
- 禁止 `localhost`、环回地址、私网地址、链路本地地址、组播地址和保留地址；
- 域名解析结果只要包含非公网 IP 即拒绝；
- 请求重定向默认关闭；若后续允许重定向，必须逐跳重复校验；
- 模型返回的图片下载 URL 同样执行公网 HTTPS 校验；
- 保存配置、连接测试和实际生成前都由服务端重新校验，不能只依赖前端。

### 6.3 基础连接测试地址

基础连接测试调用不产生图片费用的模型列表接口：

- `ali_multimodal`：在请求地址所属服务根地址下调用 `/compatible-mode/v1/models`；
- `openai_images`：在 OpenAI API 基础地址下调用 `/models`。

完整请求地址模式下，服务端先移除该协议的标准生成路径，再派生模型列表地址。无法派生模型列表地址，或服务不提供对应模型列表接口时，基础连接测试失败，该模型不能设为默认。首版不增加可独立配置的测试地址。

## 7. 数据模型

新增 `ai_model_configs` 表：

| 字段 | 类型 | 约束与含义 |
| --- | --- | --- |
| `id` | string UUID | 主键 |
| `tenant_id` | string | 租户隔离字段，建立索引 |
| `name` | string | 租户内唯一的配置名称 |
| `provider_preset` | string | `wanxiang`、`bailian_token_plan`、`openai`、`custom` |
| `protocol` | string | `ali_multimodal` 或 `openai_images` |
| `endpoint_mode` | string | `base_url` 或 `full_url` |
| `endpoint` | string | 公网 HTTPS 请求地址 |
| `model_id` | string | 供应商模型 ID |
| `api_key_ciphertext` | text | 使用现有 `secret_crypto` 加密 |
| `parameters_json` | JSON | 协议专属生成参数 |
| `is_default` | boolean | 是否为租户默认模型 |
| `verification_status` | string | `unverified`、`passed`、`failed` |
| `last_tested_at` | datetime nullable | 最近一次基础连接测试时间 |
| `last_test_message` | text nullable | 脱敏后的最近测试结果 |
| `created_at` / `updated_at` | datetime | 审计时间 |
| `created_by_identity_user_id` / `updated_by_identity_user_id` | string nullable | 操作人 |

数据库使用部分唯一索引保证同一租户最多一个 `is_default = true`。设为默认必须在同一事务内取消旧默认并启用新默认。

模型的 `endpoint`、`endpoint_mode`、`protocol`、`model_id` 或 API Key 发生变化时，服务层必须将 `verification_status` 重置为 `unverified`，并清空最近测试信息。

现有 `render_jobs` 缺少租户字段。为保证 worker 能在脱离 HTTP subject 后准确解析默认模型，本次 migration 同步增加 `render_jobs.tenant_id` 和索引；历史任务统一回填为 `DEFAULT_TENANT_ID`（字面量 `system_default`），新创建任务必须写入当前 subject 的 `tenant_id`。

## 8. API 设计

管理端 API 使用 `admin:config:write` 与 `render` 模块权限：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/../development/api-integration/v1/admin/ai-model-presets` | 获取协议与供应商预设定义 |
| GET | `/../development/api-integration/v1/admin/ai-models` | 获取当前租户模型列表 |
| POST | `/../development/api-integration/v1/admin/ai-models` | 新增模型配置 |
| GET | `/../development/api-integration/v1/admin/ai-models/{id}` | 获取模型详情，不返回明文密钥 |
| PATCH | `/../development/api-integration/v1/admin/ai-models/{id}` | 修改模型配置 |
| DELETE | `/../development/api-integration/v1/admin/ai-models/{id}` | 删除非默认模型 |
| POST | `/../development/api-integration/v1/admin/ai-models/{id}/test-connection` | 基础连接测试 |
| POST | `/../development/api-integration/v1/admin/ai-models/{id}/test-generation` | 实际生成测试，可能计费 |
| POST | `/../development/api-integration/v1/admin/ai-models/{id}/set-default` | 将已验证模型设为默认 |

响应只返回 `api_key_configured` 与脱敏值。PATCH 请求中的 `api_key` 为空或缺失表示保持不变；清除密钥使用显式 `clear_api_key: true`。

错误约定：

- `404`：模型不存在或不属于当前租户；
- `409`：删除默认模型、未通过基础测试却尝试设为默认、默认状态冲突；
- `422`：协议字段、参数或请求地址不合法；
- `503`：渲染时未配置默认模型；
- 连接测试与实际生成的供应商失败返回结构化测试结果，不在响应中泄露密钥、完整供应商响应或内部网络信息。

旧 `/../development/api-integration/v1/admin/config/ai-providers*` 接口在新页面切换后移除，不保留兼容桥接。

## 9. 状态流转

```text
保存模型
  → unverified
  → 基础连接测试成功
  → passed
  → 设为默认
  → 渲染运行时生效
```

- 基础连接测试不得产生图片费用；
- 实际生成测试为可选项，触发前必须明确提示可能产生费用；
- 基础测试失败时保存配置并记录 `failed`，但不能设为默认；
- 修改关键连接字段后回到 `unverified`；
- 默认模型不能直接删除，必须先将其他已验证模型设为默认；
- 不实现自动回退到其他已保存模型。

## 10. 渲染运行时

渲染任务必须根据任务所属租户读取默认模型，不再从 `Settings` 或 `AdminConfig.ai_providers` 构建 AI renderer。

新增协议适配器工厂：

```text
ali_multimodal → AliMultimodalRenderAdapter
openai_images  → OpenAIImagesRenderAdapter
```

`AliMultimodalRenderAdapter` 统一通义万相与百炼 Token Plan 的相同请求协议，并保留可注入 `httpx.Client` 的构造参数，便于测试。基础地址由工厂拼接协议路径，完整地址原样传入适配器。

若租户没有默认模型，创建渲染任务时返回明确的 `503` 提示“尚未配置默认 AI 模型”，不得回退到旧配置或环境变量。

## 11. 前端交互与错误展示

- 列表加载失败时保留页面框架并显示重试入口；
- 保存期间禁用重复提交；
- 测试按钮显示独立 loading 状态；
- 基础测试结果在模型卡片和详情中同时显示；
- 实际生成测试必须二次确认；
- 设为默认必须二次确认，并明确会影响后续渲染任务；
- 删除操作必须二次确认；默认模型不展示可执行的删除按钮；
- API Key 清除属于高风险操作，必须单独确认；
- 前端不得在日志、状态管理或错误提示中保存明文 API Key。

## 12. 验证策略

### 12.1 后端

- model、migration、唯一默认约束和租户隔离测试；
- CRUD、密钥加密、掩码与清除测试；
- 验证状态流转和关键字段修改重置测试；
- 默认切换事务、删除默认模型冲突测试；
- 请求地址协议、DNS 与 IP 分类安全测试；
- 两种协议的请求体、响应解析、错误和图片下载测试；
- 默认模型适配器工厂和无默认模型 `503` 测试；
- 渲染 worker 使用任务租户默认模型的集成测试。

### 12.2 管理端

- 模型列表、空状态和默认标识测试；
- 预设自动填充与自定义协议切换测试；
- 弹窗字段校验、高级参数和密钥保持不变测试；
- 测试、设为默认、删除限制和错误状态测试；
- `typecheck:admin`、lint 和 UI 契约验证。

### 12.3 API 契约

后端 schema 与路由完成后执行：

```sh
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm run check:openapi-drift
npm --workspace packages/api-client run typecheck
```

不得手工修改 `packages/api-client/src/generated/*`。

## 13. 干净切换与上线条件

本次不迁移旧 AI 配置。部署 API、worker 与管理端后，运营人员必须：

1. 新增模型；
2. 完成基础连接测试；
3. 设为默认模型；
4. 再开放渲染入口。

上线退出条件：

- Alembic migration 可从当前 head 正常升级；
- 后端、管理端和 API 契约验证全部通过；
- 至少配置一个基础连接通过的默认模型；
- 使用默认模型完成一次经人工确认的真实生成 smoke；
- 日志与 API 响应不包含明文密钥。
