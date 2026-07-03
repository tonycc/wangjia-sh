# 单一来源配置(后台统一管理运营配置)— 设计

> 历史记录：本文保留实施当时的生产路径；当前生产入口以 `infra/production/` 和生产 runbook 为准。

**目标:** 让后台成为非技术业务管理员管理**所有运营配置**的唯一入口,密钥在数据库中加密存储,并把 `.env`(及其它所有配置文件)收缩为**仅部署引导**——彻底消除"多头配置"。

**背景:** 本轮直接承接刚交付的 *admin-runtime-config* 那一轮(生效配置解析器 + 注册表 + 30s TTL 缓存,见 `2026-06-17-admin-runtime-config-design.md`)。上一轮让后台修改在运行时生效,但保留了"env 默认 + DB 覆盖"两层模型,业务配置仍同时存在于 `.env`/compose 和 DB。本轮把业务配置彻底移出 env,并补全后台覆盖。

**状态:** 设计 —— 待用户评审后再写实施计划。

---

## 1. 问题

运营配置(AI 供应商 + 密钥、kujiale、微信、额度、渲染参数)目前**同时存在于多处**:

- `apps/api/.env`(开发)与 `infra/docker/.env.production`(生产,由 `scripts/deploy.sh` 生成)
- 由 `infra/docker/docker-compose.prod.yml` 注入容器
- 代码默认值在 `apps/api/app/core/config.py`
- 并在后台 DB 中**部分**可覆盖(上一轮的成果)

对**非技术业务管理员(画像 "b")** 而言这很困惑:无法判断某个值来自哪里,能在 UI 里把 AI 供应商切到 `wanxiang` 却无法在那里设置万相密钥(env-only),还要为本该 UI 管理的项去改部署文件。

## 2. 目标 / 非目标

**目标**
- 业务管理员在后台 UI 管理 **100% 的运营配置**(单一管理界面)。
- **任何运营值都不再存在于两处。** `.env`/compose/`deploy.sh` 只承载部署引导。
- 搬进 DB 的密钥**静态加密**(Fernet),由一把引导主密钥保护。
- **安全迁移**:在删除任何 env 值之前,先把现有 env 值(含真实万相密钥)捕获入库——不丢配置、不停机。
- 每个后台字段显示其**来源**("默认" vs "已自定义")与生效值。

**非目标**
- 彻底消灭 env。部署引导(DB/Redis/JWT/手机号哈希/对象存储/管理员凭据/CORS/environment + 新增加密主密钥)留在 env。这属于*安装*,而非*配置管理*,业务管理员永远不见。
- 把**对象存储**凭据搬进后台(用户决定:留作引导/基础设施)。
- 把无消费者的 `consult_lead_enabled` / `render_retry_enabled` 开关接到实际逻辑(单独跟踪;不在本轮范围)。
- 微信**小程序自身**的 `appid`(`apps/wechat-miniapp/project.config.json`,独立构建生态;不属于后端配置)。
- 超出现有 `DEFAULT_TENANT_ID` 模型的多租户密钥隔离。

## 3. 配置边界

### 3.1 运营配置 → 后台(DB,单一来源),按 `AdminConfig.key` 分组

| 分组 | 字段 | 密钥(DB 中加密) |
|------|------|--------------------|
| `quota` | `daily_free_quota` | — |
| `rendering` | `render_job_expire_after_minutes`、`render_job_expiry_check_interval_seconds` | — |
| `feature_flags` | `wechat_subscribe_message_enabled`、`consult_lead_enabled`\*、`render_retry_enabled`\* | — |
| `ai_providers` | `ai_render_provider`、`openai_base_url`、`openai_image_model`、`openai_image_size`、`openai_image_quality`、`openai_image_output_format`、`openai_request_timeout_seconds`、`openai_api_key`(存为 `api_key`)、`wanxiang_endpoint`、`wanxiang_model`、`wanxiang_image_size`、`wanxiang_request_timeout_seconds`、`wanxiang_api_key` | `openai_api_key`、`wanxiang_api_key` |
| `kujiale` | `kujiale_mode`、`kujiale_app_key`(存为 `app_key`)、`kujiale_app_secret`(存为 `app_secret`) | `kujiale_app_key`、`kujiale_app_secret` |
| `wechat` *(新增分组)* | `wechat_app_id`、`wechat_app_secret`、`wechat_subscribe_template_render_done` | `wechat_app_secret` |

`*` 无消费者(inert)—— 可解析但本轮不改动。

**五个 DB 加密密钥:** `openai_api_key`、`wanxiang_api_key`、`kujiale_app_key`、`kujiale_app_secret`、`wechat_app_secret`。

### 3.2 部署引导 → 仅 env(部署时设一次;管理员不可见)

`environment`、`database_url`、`redis_url`、`jwt_secret_key`(+ jwt 过期参数)、`phone_hash_secret`、`cors_allowed_origins`、`admin_local_username` / `admin_local_password` / `admin_local_display_name`、`render_job_queue_backend`、`object_storage_backend` / `object_storage_bucket` / `object_storage_endpoint_url` / `object_storage_region` / `object_storage_access_key_id` / `object_storage_secret_access_key` / `object_storage_public_base_url`、**`config_encryption_key`(新增)**。

## 4. 架构

```
代码默认值 (config.py)  ──种子/迁移──▶  admin_configs (DB,单一来源)  ──解析器──▶  生效 Settings
   出厂默认                  捕获非默认 env 值、加密密钥、幂等        解密密钥、叠加到默认之上
   + 结构契约
```

- **`config.py` 字段保留** —— 它们是出厂默认、解析器/注册表依赖的结构契约(`Settings.model_copy(update=...)`)、以及 DB 宕机时的兜底。只删除**喂给业务字段的 env 变量**;字段声明本身保留。
- **env 不再承载业务配置**,同一个值不再存在两处。解析器的 `base = get_settings()` 对业务字段而言退化为"代码默认值"(无业务 env),再被 DB 叠加覆盖。DB 是权威来源。
- 复用上一轮的解析器、注册表、30s TTL 缓存,以及写时 `invalidate_cache`。

## 5. 组件

### 5.1 `apps/api/app/core/config.py`
- **不删任何字段。** 保留所有业务字段;校验默认值确为期望的出厂默认(已是 —— 见 `config.py:25-53`)。这些默认成为种子来源,因此 compose/`deploy.sh` 里冗余的 `${VAR:-默认值}` 一并移除,默认值收敛于此。
- 新增引导字段 `config_encryption_key: str | None = None`。

### 5.2 密钥加密 —— `apps/api/app/core/secret_crypto.py`(新建)
- 使用 `cryptography` 的 Fernet(在 `apps/api/pyproject.toml` 加依赖)。
- `encrypt(plaintext: str) -> str` 与 `decrypt(token: str) -> str`,密钥取自 `get_settings().config_encryption_key`。
- `is_encrypted(value: str) -> bool`(尝试 `Fernet.decrypt`;成功即已是密文)—— 供迁移避免重复加密。
- 主密钥缺失行为:当某密钥需要加/解密而主密钥缺失时,在调用处抛出清晰的 `RuntimeError`;解析器对单个无法解密的密钥降级为"未配置"(见 §7),不会让整个配置解析崩溃。

### 5.3 配置注册表 —— `apps/api/app/core/runtime_config.py`
- 新增 `wechat` 分组(`wechat_app_id`、`wechat_app_secret` 密钥、`wechat_subscribe_template_render_done`)。
- 在 `ai_providers` 增加 `wanxiang_request_timeout_seconds`。
- 现有 `secret=True` 标志现在额外驱动**加密**(写)与**解密**(读)。现有 `stored_key` 桥接(`api_key`/`app_key`/`app_secret`)不变。

### 5.4 解析器解密 —— `_load_overrides`
- 对每个受管字段:读 `value_json[stored_key or name]`;若 `field.secret` 则 `decrypt`(失败时:记日志 + 跳过 ⇒ 该字段回退默认/None);否则用原值。随后照旧叠加。缓存与兜底语义不变。

### 5.5 种子 / 从 env 迁移 —— `apps/api/app/core/config_seed.py`(新建),API 启动时调用
幂等流程,逐字段:
1. 若该字段的 `stored_key` 在其分组行中**缺失**:计算 `env_value = getattr(get_settings(), name)` 与 `code_default = Settings.model_fields[name].default`。若 `env_value` 非 None **且**不等于 `code_default`,写入(密钥则加密)。这样**只捕获非默认的 env 值**(如真实万相密钥)——默认值不入库,UI 才能区分"默认 vs 已自定义"。
2. 若字段值**已存在但是明文密钥**(上一轮遗留):重新存为密文。
3. 绝不覆盖已加密 / 已自定义的值(跨重启幂等)。
- 每次启动跑一次;env 业务变量删除后,它捕获不到新值,即为 no-op。

### 5.6 后台 API —— `apps/api/app/domains/admin/{schemas,router}.py`
- 扩展 `AdminAiProviderConfig` 及请求体,加入**万相**字段(`wanxiang_api_key` 只写、`wanxiang_endpoint`、`wanxiang_model`、`wanxiang_image_size`、`wanxiang_request_timeout_seconds`)和 `wanxiang_api_key_configured`(掩码)。现有单一 `api_key` 字段明确标注为 **OpenAI** 密钥。
- 新增一对 **wechat 配置端点**(`GET`/`PATCH /api/v1/admin/config/wechat`):`wechat_app_id`、`wechat_app_secret`(只写,掩码为 `app_secret_configured`)、`wechat_subscribe_template_render_done`。
- 任意密钥字段 PATCH 时:`_upsert_config` 前先 `encrypt(...)`;GET 保持 `*_configured` 掩码;保持写时 `invalidate_cache(tenant_id)`(上一轮已有)。
- **来源元数据:** 每个配置 GET 响应新增 `customized_fields: list[str]`(该分组 `value_json` 中存在的字段名)。UI 据此渲染"默认 / 已自定义"标签。密钥只报告"已配置/未配置",绝不返回值。

### 5.7 后台前端 UI —— `apps/admin-web/src/...`
- AI 面板:新增**万相(wanxiang)**区(密钥 + endpoint + model + size + timeout);现有密钥字段标注为 **OpenAI**。供应商选择器已存在。
- 新增**微信(wechat)**面板:app_id + app_secret(掩码) + 订阅模板 id。(`wechat_subscribe_message_enabled` 开关仍留在现有的"功能开关"面板。)
- 每个字段显示生效值 + **来源标签**("默认 / 已自定义",取自 `customized_fields`)。
- 相应更新 `client.ts` 接口。

### 5.8 清理(部署/文档)—— **最后**做,在 §10 验证通过之后
- 从以下文件移除业务 `AI_INTERIOR_*` 行:`apps/api/.env`、`.env.example`、`infra/docker/docker-compose.prod.yml`、`infra/docker/.env.production.example`。
- `scripts/deploy.sh`:不再把业务块(微信/OpenAI/Kujiale,约 94-103 行)写进 `.env.production`;**新增生成 `CONFIG_ENCRYPTION_KEY`**(类比 `JWT_SECRET`);提示改为"请在后台 UI 配置 AI/微信/Kujiale"而非 env 提示。
- 在 `docker-compose.prod.yml`、`.env.production.example`、`.env.example` 及开发 `apps/api/.env` 的引导区加上 `AI_INTERIOR_CONFIG_ENCRYPTION_KEY`。
- 更新活文档(`docs/runbooks/local-development.md`、`docs/setup/local.md`、`docs/runbooks/mvp-demo-script.md`),把业务配置指向后台 UI。历史 `docs/superpowers/plans|specs/*` 不动。
- `scripts/start-local.sh` 本就只设引导/基础设施 —— 不动。

## 6. 数据流

**管理员保存密钥(如万相密钥):** UI PATCH → 路由校验 → `encrypt(value)` → `_upsert_config`(密文入 `value_json`)→ `invalidate_cache(tenant)` → GET 返回 `wanxiang_api_key_configured=true`(绝不返回值)。

**worker 渲染:** `get_effective_config(db)` → 缓存未命中 → `_load_overrides` 读 DB,对密钥字段 `decrypt` → 叠加到代码默认之上 → `build_ai_renderer(cfg)` 用真实万相密钥。

**新代码首次启动(env 仍在):** 启动种子捕获非默认 env 值(如真实万相密钥)→ 加密 → 写 DB。运维在后台 UI 验证后,再删除 env 业务变量(§5.8)。后续启动:种子为 no-op。

## 7. 错误处理与边界情况

- **启动时 `CONFIG_ENCRYPTION_KEY` 缺失:** 密钥的种子/解密会清晰报错;在所有模板中将该主密钥标注为必填。开发模板附带一把开发主密钥 + 生成命令。解析器层面:单个无法解密的密钥会记日志并视为**未配置**(None)—— 消费者随后抛出明确的"需要密钥"错误,而不是让整个配置解析崩溃。
- **DB 不可达:** 解析器返回 env/默认 `Settings`(现有兜底)—— 不变。
- **DB 中遗留明文密钥**(上一轮产生):由种子迁移为密文;过渡窗口内解析器也容忍明文回退。
- **密钥轮换:** 不在本轮自动化范围;文档化的手动流程 = 五个密钥字段"旧密钥解密 → 新密钥加密"。(未来可做 CLI。)
- **PATCH 传入空/纯空白密钥:** 视为"不改动"(现有行为),不存储。

## 8. 安全考量

- `CONFIG_ENCRYPTION_KEY` 是保护其余所有密钥的唯一引导主密钥;它**必须存在 DB 之外**(env)且**必须备份** —— 丢失会导致 DB 中所有密文不可恢复(运维生成新主密钥后,在 UI 重新录入密钥)。这个取舍(1 把 env 主密钥 vs N 个散落 env 密钥)正是本次改造的目的,已获认可。
- 密钥永不被 GET 返回、永不记日志、只以密文存储。DB 泄露(备份/快照/导出)不再暴露密钥。
- 此前泄露过的真实密钥(微信 secret、万相密钥)会被迁移原样捕获;借此工作**仍建议轮换**。

## 9. 迁移与上线(有序 —— 不可调换顺序)

1. 发布 Phase A+B 代码,**env 业务变量仍保留**,并加上 `CONFIG_ENCRYPTION_KEY`。
2. 启动 → 启动种子把 env 业务值(含密钥,加密)捕获入库。
3. 在后台 UI 验证所有运营配置就位(尤其万相密钥的 `*_configured`)且渲染正常。
4. **然后**执行 Phase C:从 `.env`/compose/`.env.production`/`deploy.sh` 删除业务 env 变量。
5. 重新部署 → DB 成为唯一来源。

**回滚:** 第 4 步之前,env 仍持有一切 → 可安全回退代码。第 4 步之后,回滚需恢复 env 业务变量(保留一份 `.env.production` 备份)。

## 10. 测试策略

- **加密单测**(`tests/core/test_secret_crypto.py`):encrypt→decrypt 往返;`is_encrypted` 真/假;错误/缺失主密钥时 decrypt 抛错。
- **解析器**(`tests/core/test_runtime_config.py`):密文形式的密钥字段解密进生效配置;无法解密的密钥降级为 None(不崩溃);wechat 分组可解析;现有测试保持绿色。
- **种子/迁移**(`tests/core/test_config_seed.py`):非默认 env 值被捕获(密钥加密);默认值**不**写库;二次运行幂等;遗留明文密钥升级为密文;已自定义值不被覆盖。
- **后台路由**(`tests/api/test_admin_config_routes.py`):万相 GET/PATCH 往返 + `*_configured` 掩码 + 经解析器生效;新 wechat 端点同上;`customized_fields` 正确;非法 provider 仍 422。
- Phase C 清理前,**全量测试 + ruff + admin typecheck/lint** 全绿。

## 11. 阶段划分(供计划使用)

- **Phase A — 后端单一来源核心:** secret_crypto + `config_encryption_key` + 注册表(wechat 分组、wanxiang timeout)+ 解析器解密 + 种子/从 env 迁移 + 后台 PATCH 写时加密。*出口:* DB 权威、密钥加密、env 仍在(已捕获)。完整测试。
- **Phase B — 后台覆盖 + UI + 来源透明:** 后台 API(万相字段、wechat 端点、`customized_fields`)+ 后台前端(万相区、微信面板、来源标签)。*出口:* 业务管理员可在 UI 管理一切。
- **Phase C — 清理 + 文档:** 从所有文件删业务 env、在引导文件加主密钥、更新 `deploy.sh` + 活文档。*出口:* 单一来源,无多头。

## 12. 风险与待定问题

- **加密主密钥丢失**是头号风险(以备份 + 文档缓解)。
- **迁移顺序**必须遵守(先种子后删 env)。
- 新增 `cryptography` 依赖(确认在 API 镜像中可构建)。
- 待定:UI 是否加每字段"重置为默认"动作(从 `value_json` 删除该键)?建议在 Phase B 作为小增项;默认=做,因为它与"默认/已自定义"显示天然配套。

## 13. 完整文件改动清单(来自全仓检索)

**清理(删业务行 / 重新生成):** `apps/api/.env`、`.env.example`、`infra/docker/.env.production.example`、`infra/docker/docker-compose.prod.yml`、`scripts/deploy.sh`。
**唯一默认源(保留,校准):** `apps/api/app/core/config.py`。
**新增后端模块:** `app/core/secret_crypto.py`、`app/core/config_seed.py`。
**编辑后端:** `app/core/runtime_config.py`、`app/domains/admin/{schemas,router}.py`、`app/main.py` 中的启动接线。
**编辑前端:** `apps/admin-web/src/api/client.ts`、`apps/admin-web/src/views/config/index.vue`。
**本就仅引导(不改):** `scripts/start-local.sh`。
**更新活文档:** `docs/runbooks/local-development.md`、`docs/setup/local.md`、`docs/runbooks/mvp-demo-script.md`。
**保持原样:** `docs/superpowers/plans|specs/*`(历史)、`apps/wechat-miniapp/project.config.json`(独立生态)、`packages/api-client/*`(生成物)。无 CI/k8s/helm。
