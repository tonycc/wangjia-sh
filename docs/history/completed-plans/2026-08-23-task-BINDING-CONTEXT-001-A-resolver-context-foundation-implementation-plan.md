# BINDING-CONTEXT-001-A：解析上下文与 bnd2 基础任务级plans

- 任务编号：BINDING-CONTEXT-001-A
- 任务名称：统一 BindingResolverContextV2、结果指纹与 bnd2 primitive
- 状态：已完成（经评审修复 3 P1 + 3 P2 后复验通过）
- 总计划：[两项改造总plans](./2026-08-23-style-binding-cover-remediation-rollout-plan.md)
- 对应规格：[绑定解析上下文与渲染 token 身份贯通设计](../specs/2026-08-23-style-binding-context-propagation-design.md)
- 前置任务：STYLE-COVER-001-P0 建议先完成；无代码硬依赖
- 后续任务：BINDING-CONTEXT-001-B

## 1. 任务目标

在不改变公共 API schema、不要求小程序同步升级的前提下，建立解析上下文单一事实源，修复编译与 `asset_bindings=None` 冻结兼容路径之间的 `style_template_id/category_map/name_hints` 漂移，并实现尚未对外签发的 bnd2 token 文档与结果指纹 primitive。

本任务是内部基础设施任务。完成后不能宣称 token 主链路已经闭环；prepare API、客户端迁移和 bnd1 拒绝属于 B 阶段。

## 2. 核心设计

- 新增不可变 `BindingResolverContextV2`，由服务端工厂一次加载 tenant、style、StyleKit、动态类别和名称提示。
- `resolver_context_hash` 使用稳定 canonical JSON + SHA-256。
- `binding_result_hash` 使用 `binding_fingerprint_payload`，排除 token 与签名 URL。
- compiler、cache drift 和 freezing compat 只接收 context，不再散传可选参数。
- `compile_input_hash` 纳入 resolver context，递增 `COMPILER_VERSION`。
- `binding_token_document_v2` 与 bnd2 HMAC 单元可落地，但 A 阶段不改变 layout/manifest/create render 的线上 token 行为。

## 3. 影响文件或模块

| 模块 | 预计文件 | 改动 |
| --- | --- | --- |
| context | 新建 `scene_compiler/binding_context.py` 或现有合适模块 | context dataclass、builder、canonical hash |
| catalog | `scene_compiler/catalog.py`、semantic category loader | 稳定排序、动态 map/hints 装载 |
| resolver/compiler | `assets.py`、`compiler.py`、`service.py`、canonical helpers | context 入参、result hash、compile input hash |
| freezing | `scenes/freezing.py` | None 兼容路径使用完整 context |
| token | `design_assets/binding_token.py` | bnd2 文档/签名/校验 primitive，与 bnd1 暂时并存 |
| tests | scene compiler/scenes/design assets tests | 确定性、一致性、hash 和漂移测试 |
| 文档 | 当前计划/总计划/规格 | 记录实际实现和 compiler version |

## 4. 实施步骤

### 4.1 冻结 canonical 口径

- [x] 盘点所有 `resolve_slot_binding/resolve_furniture_bindings/compute_furniture_bindings_hash` 调用点，确认 layout、compiler、freezing、tests 的差异。
- [x] 定义 `BindingResolverContextV2` 和 context schema/version 常量，明确运行时字段与 hash 字段。
- [x] 实现 category map canonical：key 稳定排序、候选数组保持业务优先级。
- [x] 实现 name hints canonical：loader 使用 `sort_order, created_at, id`，hash 顺序与 resolver 消费顺序一致。
- [x] 复核 StyleKit config 与 `style_kit_content_hash`；缺失组合或 hash 不符 fail-closed。

### 4.2 收敛 resolver 与 compiler

- [x] 修改 resolver/compiler 接口接收统一 context，移除入口自行选择静态 fallback 的能力；纯无风格调用也使用显式 null context。
- [x] compiler build/cache drift 使用同一个 context builder，不重复加载或重组 map/hints。
- [x] freezing `asset_bindings=None` 路径传入 job style、StyleKit、category map 和 name hints，结果标记 `server_compat`。
- [x] layout 暂不改变 API，但内部解析改用无风格 context + 动态 map/hints，消除租户自定义类别退化。

### 4.3 结果与 token primitive

- [x] 实现单 slot `binding_result_hash`，使用 canonical storage handle 和内容字段，禁止签名 URL 进入摘要。
- [x] 实现 `binding_token_document_v2`、`compute/verify bnd2`，包含 scope、style、context hash、result hash 和既有 artifact identity。
- [x] bnd1 与 bnd2 使用显式版本分派，不让旧 verifier 误把 bnd2 当 bnd1；本阶段不切换线上签发者。
- [x] `compile_input_hash` 纳入 resolver context，并递增 compiler version，验证旧 artifact 按正常缓存失效机制重编译。

### 4.4 测试和文档

- [x] 增加自定义 category/name hint、专属/通用风格资产和 stable ordering 用例。
- [x] 断言 compiler 与 freezing compat 对相同 context 选择一致。
- [x] 断言 context 任一身份字段变化 hash 变化；无关 DB 返回顺序不改变 hash。
- [x] 断言 bnd2 文档确定性、任一字段漂移失效、artifact purpose/variant 缺失以 null 入摘要。
- [x] 执行验证并同步当前计划、总计划和规格的实际文件/版本。

## 5. 验证方式

```sh
cd apps/api && uv run pytest tests/domains/scene_compiler tests/domains/scenes tests/domains/design_assets
cd apps/api && uv run ruff check app/domains/scene_compiler app/domains/scenes app/domains/design_assets tests/domains/scene_compiler tests/domains/scenes tests/domains/design_assets
git diff --check
```

关键断言：

- 同 context + 同 slot + 同 ready assets，compiler/freezing/layout 无风格口径分别确定性。
- 自定义 category/name hint 不再只在 compiler 生效。
- A 阶段 OpenAPI 和 generated api-client 没有 diff；若产生 diff，说明范围越界，必须先更新计划。

**实施偏差记录（评审 P1#3 修复引入的契约正确化）**：`PreviewManifestV1.compiler_version`
原带随 `COMPILER_VERSION` 漂移的 OpenAPI 默认值，使内部缓存版本递增改变公开契约。修复为
必填字段（无默认值），公开契约不再含会漂移的内部版本默认值。已重新导出 `openapi.json` 并
重新生成 api-client（`compiler_version: string` 类型不变，仅移除 `@default` 注释，非破坏性）。
该偏差已按选项 (b)「明确作为契约变更并重新导出、生成」处理，范围限定为该默认值退役，
其余公共 request/response/枚举无变化。

## 6. 风险与回滚

- compiler version 变化会触发预览 artifact 重编译，应确认缓存删除/重建路径，不手工改存量 manifest。
- context builder 不应在每 slot 查询数据库；按请求/房间批次加载一次，避免 N+1。
- A 阶段保留线上 bnd1 是临时状态，必须在总计划中保持 B 为下一依赖任务，不能把 A 标为整项 #5 完成。
- 回滚可恢复旧 resolver 入参，但不能通过回滚掩盖已发现的 dynamic context 漂移；若回滚，至少保留监控和问题记录。

## 7. 完成条件

- 统一 context、canonical hash、result hash 和 bnd2 primitive 均有测试。
- compiler/cache/freezing compat 使用同一 context 工厂。
- 无公共 API/OpenAPI 变化。
- 定向 pytest、ruff、diff check 通过。
- BINDING-CONTEXT-001-B 标记为下一项，#5 总状态仍为“实施中”。
