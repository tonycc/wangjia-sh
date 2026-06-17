# 设计：管理端运行时配置（env + DB 覆盖，真正生效）

- 日期：2026-06-17
- 状态：已与用户对齐，待写实现计划
- 背景：管理端"配置"页能改 quota / rendering / feature-flags / ai-providers / kujiale，但所有运行时消费方都读 `get_settings()`（env），**后台改了不生效**——只是存进 `AdminConfig` 表 + 在后台页面回显。目标：让这些配置**通过管理端真正生效**。

## 1. 目标与范围

**目标**：管理端可编辑的配置项，保存后**在几十秒内**对 API 与渲染 worker 真正生效，无需重启/重部署。

**方案 = C（右尺寸最优）**：统一分层 ConfigProvider + 配置注册表 + 短 TTL 缓存（不做 NOTIFY 事件失效——配置低频变更、~30s 可接受、仅 2 进程，TTL 即最优；ConfigProvider 把"传播"做成可替换层，未来需要即时再加 NOTIFY 不必重构）。

### 可管（5 组，含密钥）
- `quota`：daily_free_quota
- `rendering`：render_job_expire_after_minutes、render_job_expiry_check_interval_seconds
- `feature_flags`：consult_lead_enabled、render_retry_enabled、wechat_subscribe_message_enabled
- `ai_providers`：ai_render_provider(openai|wanxiang)、openai_base_url、openai_image_model、openai_image_size、openai_image_quality、openai_image_output_format、openai_request_timeout_seconds、**openai_api_key(密钥)**、**wanxiang_api_key(密钥)**、wanxiang_endpoint、wanxiang_model、wanxiang_image_size
- `kujiale`：kujiale_mode、**kujiale_app_key(密钥)**、**kujiale_app_secret(密钥)**

### 留 env（不可管，基础设施/认证）
DATABASE_URL、REDIS_URL、对象存储 endpoint/bucket/region/keys、JWT_SECRET_KEY、PHONE_HASH_SECRET、environment、CORS_ALLOWED_ORIGINS。
→ 管理员无法弄坏 DB/认证/存储；最坏把某供应商配错，可在后台改回恢复。

## 2. 架构：两个新构件

### ① 配置注册表（单一事实源）
轻量声明式常量，声明每个可管字段 `{字段名(对齐 Settings 属性), 类型, 分组, secret?}`。一处定义，三处复用：解析器（哪些字段可被 DB 覆盖）、admin 校验、密钥脱敏。

### ② 有效配置解析器（统一 + 短 TTL）
```python
def get_effective_config(db, tenant=DEFAULT_TENANT_ID) -> Settings:
    overrides = _load_overrides(db, tenant)   # 读 5 组 AdminConfig.value_json，按注册表挑字段 → 扁平 {settings_field: value}
    return _base_env_settings().model_copy(update=overrides)
```
- 返回 **`Settings` 实例**（env 值被 DB 覆盖项盖掉）；消费方读法同 `settings.xxx`，基础设施字段原样透传 → **统一入口**。
- **每进程短 TTL 缓存**（~30s，模块级 `{tenant: (timestamp, Settings)}`）；过期重读 DB。API/worker 各自缓存。
- `get_settings()`（纯 env、lru_cache）**保留**，仅用于启动期/基础设施；业务逻辑改用解析器。
- **校验在写入时**（PATCH，按注册表）→ 保证存入合法值 → `model_copy`(不重校验) 安全。

## 3. 消费方接入

| 消费点 | 字段 | db 来源 |
|---|---|---|
| `workers/tasks.build_ai_renderer` + 渲染管线 | ai_providers 全组 | worker 自建 session |
| 额度校验（建渲染任务） | daily_free_quota | API Depends |
| 渲染任务过期（celery-beat + 建任务） | rendering 组 | worker session |
| 功能开关（咨询/重试/订阅消息） | feature_flags 组 | API/worker |
| 酷家乐适配器工厂 | kujiale 组 | API Depends |

每处：`cfg = get_effective_config(db)` → 读 `cfg.字段`。API 经 FastAPI 依赖注入解析器；worker 在任务内建 session 调用。

## 4. 后台 GET/PATCH 改造（复用解析器 + 注册表）

- **GET** `/api/v1/admin/config/*`：返回**解析器有效值**（不再手工 merge）；密钥字段按注册表**脱敏**（只回 `*_configured` 布尔，与现状一致）。
- **PATCH** `/api/v1/admin/config/*`：按**注册表校验**（如 `ai_render_provider ∈ {openai,wanxiang}`、数值范围）→ 合法才 `_upsert_config` 进 `AdminConfig`（已有）→ **立即清本进程(API)缓存**（管理员即时见效；worker TTL 内拾取）。
- **新增 `ai_render_provider`** 到 ai_providers 组（替代已删的废弃 `ai_renderer_mode`，这次真生效）；admin-web 配置页加 provider 选择（openai|wanxiang）。

## 5. 需给 Settings 补的字段
`kujiale_app_key: str | None = None`、`kujiale_app_secret: str | None = None`（env 默认空）——注册表需要它们做 env 默认 + 类型；当前 `Settings` 缺这两项（kujiale 仍 mock）。

## 6. 密钥处理
- **v1**：沿用现状——密钥明文存 `AdminConfig.value_json`，GET 脱敏（`*_configured`），运行时解析器取真值。
- **加密 at-rest**（app 层 Fernet，主密钥来自 env）：**不在本期**，列为紧随其后的硬化项。

## 7. 容错 / 安全
- PATCH 写入校验挡非法值。
- **解析器读 DB 失败 → 回退 env `Settings`**（AdminConfig 不可用也不瘫，渲染照常用 env 值）。
- 缓存：GIL 下 dict+时间戳足够；worker/API 各缓存互不影响。
- 基础设施/JWT 不可管 → 管理员无法弄坏认证/DB/存储。

## 8. 测试与验收
- **单测 解析器**：纯 env（无覆盖）；DB 覆盖生效；密钥透传；多组合并；TTL（命中 + 过期重读）；DB 异常回退 env。
- **单测 注册表/校验**：PATCH 非法值被拒（provider 越界、类型错）。
- **单测 admin**：GET 返回有效值且密钥脱敏；PATCH 后同进程 GET 即时反映（缓存清除）。
- **集成 消费方**：改 provider → 解析器返回新值 → `build_ai_renderer` 选对适配器；改 quota → 额度校验用新值。
- 全量测试 + ruff + admin-web typecheck 通过。
- 真实 E2E（手动）：后台改 provider/quota，几十秒内 worker 行为变化。

## 9. 范围外（YAGNI / 后续）
- NOTIFY 即时失效、配置版本/审计/回滚、多租户（仍用 DEFAULT_TENANT_ID）、密钥加密、配置服务(etcd/Consul)/Vault。
- admin-web UI 不做注册表驱动的动态表单（保持手写 el-form，消费后端 API）。

## 10. 组件 / 文件
| 动作 | 文件 | 职责 |
|------|------|------|
| 新建 | `app/core/runtime_config.py` | 配置注册表 + `get_effective_config(db)` + TTL 缓存 + `invalidate_cache()` |
| 修改 | `app/core/config.py` | 补 `kujiale_app_key/secret` 字段 |
| 修改 | `app/workers/tasks.py` | `build_ai_renderer` 等改用有效配置（worker session） |
| 修改 | 额度校验 / 渲染过期 / 功能开关 / 酷家乐工厂 各消费点 | 改读 `get_effective_config(db)` |
| 修改 | `app/domains/admin/router.py`、`schemas.py` | GET/PATCH 复用解析器 + 注册表校验 + 加 `ai_render_provider` |
| 修改 | `apps/admin-web/src/.../config/index.vue`、`api/client.ts` | provider 选择 + 类型 |
| 测试 | `tests/core/test_runtime_config.py` + 各消费/admin 测试更新 | |
