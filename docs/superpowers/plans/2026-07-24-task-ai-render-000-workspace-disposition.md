# AI-RENDER-000 工作区改动处置清单

- 日期：2026-07-24
- 基线分支：`codex/ai-rendering-baseline`
- 设计基线提交：`74c2d32`（`Document AI-only rendering baseline`）
- WIP 检查点分支：`codex/pbr-rollout-checkpoint`
- WIP 检查点提交：`c8c1cf2`（`WIP checkpoint PBR rollout changes`）
- 比较范围：`git diff 74c2d32..c8c1cf2`
- 结论：检查点包含 35 个文件；不直接合入 AI 基线分支，后续仅按本清单逐 hunk 提取。

## 1. 处置规则

- **保留**：可直接应用到 AI 唯一生产链，不依赖 PBR/Blender 路由或产物。
- **改写**：业务语义仍有价值，但当前实现绑定 PBR package、Blender 或旧枚举；必须在对应 AI-RENDER 任务中重新实现并补测试。
- **删除**：只服务 PBR、Blender、shadow、旧 Refiner、PBR 运营开关或已废弃生成契约；不再从检查点提取。

## 2. 保留

| 文件或 hunk | 处置 | 理由 | 后续归属 |
|------|------|------|----------|
| `apps/admin-web/package.json`、`apps/admin-web/scripts/dev.mjs` | 保留 | 管理端开发服务器自动避让已占用端口，与渲染链无关。 | 独立开发体验修复，可在后续基线合并。 |
| `apps/wechat-miniapp/miniprogram/models/render.ts` | 保留 | 只读取 `selected` 资产，避免 candidate/rejected 被误展示。 | AI-RENDER-003 端到端链路验收。 |
| `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts` | 保留 | 结果页只展示 selected 资产，符合新候选选择语义。 | AI-RENDER-003。 |
| `apps/wechat-miniapp/miniprogram/pages/render-space/index.ts` 中“重进页面不自动续接进行中任务”和进度定时器 hunk | 保留 | 保证用户未主动点击时不进入渲染中，且轮询恢复不会遗漏进度。 | AI-RENDER-003。 |
| `docs/runbooks/local-development.md` 中管理端端口自动选择说明 | 保留 | 与 PBR 无关的本地开发说明。 | 独立文档修复。 |

## 3. 改写后保留

| 文件或 hunk | 处置 | 理由与边界 | 后续归属 |
|------|------|----------|----------|
| `apps/api/app/domains/design_assets/integrity.py`、`seed.py` 及对应测试 | 改写 | 稳定对象路径校验适用于控制图/通用资产；当前 `render` LOD 命名和 PBR 语义应改为新链实际消费的 LOD/对象路径契约。 | AI-RENDER-002。 |
| `apps/api/app/domains/scene_compiler/assets.py` 中 storage 分类、名称别名 | 改写 | 家具语义分类直接服务 Semantic 图和实例图；内置 PBR 材质 fallback 不保留。 | AI-RENDER-002。 |
| `apps/api/app/domains/scene_compiler/compiler.py` 中核心家具判定与 `required_furniture_instance_ids` | 改写 | 核心家具集合是 AI 质量期望的重要输入；从 PBR render package 移入 ControlBundle/quality expectations。 | AI-RENDER-002、AI-RENDER-004。 |
| `apps/api/app/domains/scene_compiler/quality_expectations.py`、`schemas.py` 及对应 compiler 测试 | 改写 | 可见像素噪声下限和实例预期有价值；不得继续依赖 PBR package 或错误复用旧版本号。 | AI-RENDER-002、AI-RENDER-004。 |
| `apps/api/app/domains/rendering/pbr_pipeline.py` 的 `flush()`、异常后 `rollback()`、preflight 错误归一化 | 改写 | 事务顺序和失败收敛模式应迁入新 AI pipeline；当前 PBR pipeline 文件整体删除。 | AI-RENDER-003。 |
| `apps/api/app/domains/rendering/pbr_quality.py` 的碰撞容差、遮挡样点和 protect 区域规则及测试 | 改写 | 规则思想可服务 Q0-Q2，但实现依赖 PBR G-buffer、package 与产物，不直接复用模块。 | AI-RENDER-004。 |
| `apps/api/app/integrations/scene_renderer/blender_driver.py` 的 package-authoritative 结构标签逻辑及测试 | 改写 | SceneSpec/实例 ID 真源原则保留；Blender driver 与测试整体删除，标签映射改由软光栅器输出。 | AI-RENDER-002。 |
| `docs/runbooks/local-development.md` 中 Blender 安装路径修正 | 删除原文，保留排障经验 | Blender 部署说明退出；可将“运行时依赖必须在 preflight 显式报错”的原则写入新 AI 运行手册。 | AI-RENDER-006。 |

## 4. 删除，不再提取

| 文件或 hunk | 处置 | 理由 |
|------|------|------|
| `apps/api/app/domains/rendering/pbr_primary.py`、`routing.py`、`workers/tasks.py` 的 PBR 分流和 PBR 不回退 AI hunk | 删除 | 新链没有 AI/PBR 路由，不需要维持 PBR 失败语义。 |
| `apps/api/app/domains/rendering/pbr_pipeline.py` 的 PBR 运行时主体及 `apps/api/tests/domains/rendering/test_pbr_pipeline.py` | 删除 | PBR 编译产物、candidate 与 Blender preflight 不进入新生产链。 |
| `apps/api/app/domains/rendering/pbr_quality.py` 与 `apps/api/tests/domains/rendering/test_pbr_quality.py` 的 PBR 绑定实现 | 删除 | 仅按第 3 节改写可迁移规则，不保留 PBR 模块。 |
| `apps/api/app/integrations/scene_renderer/blender_driver.py` 与 `apps/api/tests/integrations/scene_renderer/test_blender_driver_contract.py` | 删除 | 阶段 A 软光栅器验收后 Blender 运行时退出。 |
| `apps/api/.env.example` 中 Blender 安装提示 | 删除 | 新部署不要求 Blender。 |
| `apps/api/app/domains/admin/router.py`、`schemas.py`、`apps/admin-web/src/api/client.ts`、`apps/admin-web/src/views/config/index.vue`、`apps/api/tests/api/test_admin_config_routes.py` 的 `pbr_base_pipeline_enabled` 和 AI/PBR 选择 hunk | 删除并重建 | 管理端与 API 只保留 AI 模型、质量与修复配置，不暴露链路选择。 |
| `packages/api-client/openapi.json`、`packages/api-client/src/generated/schema.d.ts` 的 PBR 字段 | 删除并重新生成 | 生成物不能手工保留；待后端 schema 完成干净切换后重新导出。 |
| `apps/api/tests/domains/rendering/test_pbr_primary.py`、`test_routing.py`、`apps/api/tests/workers/test_render_pipeline.py` 的 PBR 回退语义测试 | 删除 | 测试的路由前提已被单一 AI pipeline 取代。 |

## 5. 提取顺序与禁止项

1. AI-RENDER-001 不提取任何 WIP 代码，只做供应商能力 Spike。
2. AI-RENDER-002 可从检查点选择性提取资产路径、家具分类、核心家具和可见性规则，并在新软光栅器测试中重新验证。
3. AI-RENDER-003 可复用事务 `flush/rollback` 模式和 selected-only 小程序修复，但不复用 PBR routing。
4. AI-RENDER-004 可将碰撞容差、遮挡和保护区域作为规则来源重新实现，不导入 `pbr_quality.py`。
5. `AI-RENDER-CLEANUP-001` 已完成 PBR、Blender、shadow、运营开关和对应生成契约的删除与重新生成；旧 Refiner 及其 AI 协议仍等待供应商 Spike 结论。

禁止将 `c8c1cf2` 整体 merge 或 cherry-pick 到 AI 基线分支；只允许按本清单提取确认保留的文件或 hunk。
