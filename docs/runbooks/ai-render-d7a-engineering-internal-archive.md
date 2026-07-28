# AI 渲染 D7-A 工程链路与内部演练归档

状态: 已归档（工程链路完成、内部演练完成、公开生产阻塞）

归档日期：2026-07-28

任务计划：[AI-RENDER-600 D7-A 工程链路与内部演练归档实施计划](../superpowers/plans/2026-07-28-task-ai-render-600-d7-a-engineering-internal-archive-implementation-plan.md)

## 1. 归档结论

AI-RENDER-600 的 D1-D5、C9-R1、D6-A 和 D6-B 已形成可重复验证的工程与专用内部租户
闭环。运行仓库只保留新 AI pipeline，内部真实演练结论为 `INTERNAL_DRILL_PASS`，最终
恢复模式为 `off`。

当前状态固定为：

```text
工程链路完成
内部演练完成
公开生产阻塞
```

阶段 C 仍为 `EXTEND`。本归档不是阶段 C `GO`，不允许普通租户 `execute`、扩大灰度或
真实用户自动交付；AI-RENDER-600 和阶段 D 均不得标记为正式“已完成”。

## 2. 提交与检查点

| 范围 | 提交 | 归档内容 |
| --- | --- | --- |
| 删除前只读基线 | `161b668` | D1-D3 大规模删除前的 Git 检查点；只读参考，不恢复旧链 |
| D1-D3 | `1758a91` | 删除 Liblib、旧 Refiner、全图 refine、单图控制兼容；新增资产标签迁移 |
| D1-D3 审核加固 | `3d1b687`、`91516df`、`d3f19c2`、`6270bc6` | 旧协议配置迁移、Q0 provenance、A2 ControlBundle/机位和闭环回归 |
| D4 | `6c0c914` | API/管理端/小程序 selected-only、稳定失败与显式重新生成收口 |
| D5 | `a7808a2` | 部署依赖清理、全仓旧链扫描、allowlist 与 CI 门禁 |
| C9-R1 | `01fb2a7` | 39 输出/63 panel 纯离线保守回放，内部演练门 `PASS` |
| D6-A | `904c3c0` | 自动化工程验收 |
| D6-B 准备与执行 | `13bf057`、`d6405b0`、`581e4f4` | 专用租户、真实三输出、回退、人工确认和最终结论 |

当前归档基线为 `581e4f4`。为避免把用户工作区中的未提交契约改动混入证据，以下均记录
该提交中的 Git blob：

```text
OpenAPI:
a88257aa79b0f91f544771d34d306e7d1d494ad7

260727_ai_enhanced_to_primary:
ffe8ea59833fb57d44562b50e002a228c4d8f6ea

260727_drop_legacy_protocols:
232f9cafb984c6622c5957dd77be7a4600d8ed3c

retired-path allowlist:
51212d1f0a312fb5a3c9d3458112491ca7c8eff3
```

## 3. 删除与改写清单

### 3.1 已删除的可执行实现

- `apps/api/app/integrations/ai_render/liblib_ultra.py`
- `apps/api/app/integrations/ai_render/openai_images.py`
- `apps/api/tests/integrations/test_liblib_ultra.py`
- `apps/api/tests/integrations/test_openai_image_render.py`
- `apps/api/tests/workers/test_build_refiner.py`
- `apps/api/scripts/gen_furniture_photos.py`
- 旧 Refiner `_maybe_refine`、`build_refine_wireframe_cleanup`、全图 `refine` attempt 与
  线框泄漏后二次全图重绘路径
- `control_image_bytes`、单图 base64/multipart fallback、whitebox-only 降级和单图 Q0
  对账豁免

D1-D3 主提交共涉及 62 个文件，新增 853 行、删除 3182 行；D4 另删除孤立的
`compiled-preview` 测试，D5 删除最后一个 Liblib 家具贴图脚本。

### 3.2 已改写的运行边界

- AI 模型协议、预设、探活和 factory 只接受 `ali_multimodal`。
- generation 必须发送冻结多图 ControlBundle；repair 使用类型化 bbox 请求；A2 使用同源
  ControlBundle 和派生机位，不回退旧协议。
- Worker 只装配新 AI pipeline；终局失败不会进入 PBR、Blender、Liblib 或旧 Refiner。
- 管理端不再暴露旧协议、Refiner 或旧控制图选项。
- 小程序只展示唯一 selected；candidate 不作为用户降级终图。
- 部署 CI 在构建前执行旧链静态退出扫描。

## 4. Migration 与数据结果

当前唯一 Alembic head：

```text
260727_drop_legacy_protocols
```

前向迁移结果：

- `260727_ai_enhanced_to_primary` 将 283 条 `ai_enhanced` 资产改标签为 `ai_primary`，
  不删行，不破坏外键。
- 迁移核对保留 390 份质量报告、191 条 selected 和 192 条 attempt 审计引用。
- `260727_drop_legacy_protocols` 删除 `liblib_ultra/openai_images` 模型配置；已知开发库中
  `system_default` 的 1 条旧默认配置被删除，并只允许回退到
  `verification_status=passed` 的 `ali_multimodal` 默认模型。
- 两个迁移均为前向清理，不重建已删除密钥或把资产改回 `ai_enhanced`。
- 空库全量升级与现有开发库升级已在 D3 验证，最终 migration head 唯一。

未执行旧渲染任务、历史 attempt 或对象存储资产的批量物理删除。selected 审计链继续保留；
旧对象数量和字节数尚未形成完整盘点，因此不得写为“运行数据已全部清理”。

## 5. 自动化与静态证据

| 阶段 | 结果 |
| --- | --- |
| D1-D3 主清理 | 后端全量 `1917 passed`，Ruff、管理端/小程序、OpenAPI 与静态零命中通过 |
| 审核加固 | 后端全量最高 `1917 passed`，Q0 闭环和 migration 默认模型验证通过 |
| D4 | 小程序 `12 passed`，typecheck、lint、项目/UI 与 OpenAPI drift 通过 |
| D5 | 部署/扫描 `20 passed`；后端全量 `1979 passed`、`187 warnings`；两端与静态门禁通过 |
| D6-A 定向 | `67 passed`、`4 warnings` |
| D6-A 扩展集 | `145 passed`、`45 warnings` |
| D6-A 后端全量 | `2009 passed`、`187 warnings` |
| D6-A 前端 | 管理端 75 测试、小程序 13 测试；typecheck/lint/UI/项目门禁通过 |
| D6-B runner 相关 | 最终相关回归 `63 passed`；Ruff、OpenAPI drift、旧链扫描通过 |

D6-A 的 187 条警告来自既有 HTTP 422、测试短 JWT 密钥和 Pillow 弃用提示，无测试失败。
管理端在 Node `v26.5.0` 下需设置持久化 `localStorage` 文件后运行，75/75 已通过。

## 6. D6-B 真实内部演练

- 专用租户：`ai-render-d6b-internal-v1`
- 样例：3 个脱敏 calibration fixture；未读取 holdout
- 调用：每例一次 generation 和一次 quality VLM；未触发 repair、A2 或备用模型
- 系统结果：客厅 `selected/Q3 PASS`；卧室、厨房 `candidate/Q3 FAIL`
- 人工结果：`lead-01` 对三图全部判定 `PASS`
- 最终结论：`INTERNAL_DRILL_PASS`
- 回退：`execute -> plan_only -> off`
- 最终模式：`off`
- 报告 SHA-256：
  `9a95183b5c94cc432434cfe26419ca46b364a590980ae4f707d9013282443907`

卧室和厨房是人工可交付但 Q3 拒绝的 false negative。这证明真实供应商、对象存储、质量
调用、终态和回退链路可以闭环，同时也证明当前质量策略不具备公开生产自动交付条件。

## 7. 允许残留

- 历史规格、归档 migration、准入记录、评测报告和 Git 检查点。
- Q0-Q3 的 `shadow` 质量语义和对应测试，不是旧 shadow 渲染链。
- glTF 标准 PBR 材质、前端 CSS/Three.js shadow，不是 PBR/Blender 渲染装配。
- Q2 wireframe 检测、质量负样本和 ControlBundle 所需通用软光栅能力。
- `SceneSpecSnapshot`、布局 revision、相机、白模/Semantic/instance/depth/protect mask、
  provenance、租约、claim token、fencing、配额、通知和审计链。
- 酷家乐临时样本 adapter 与 mesh fixture；该项是公开生产真实户型阻塞，不属于旧 AI 链。

所有运行代码残留必须继续通过
[旧链静态扫描](ai-render-retired-path-static-scan.md) 的最小 allowlist。

## 8. 未执行与公开生产阻塞

- 未运行新的正式 calibration 和一次性 holdout；阶段 C 保持 `EXTEND`。
- 未执行普通租户 `execute`、真实用户自动交付、扩大灰度或正式生产切换。
- 未完成真实酷家乐 adapter 和真实户型端到端验收。
- 未完成生产环境密钥、对象存储、Redis/Celery、账号和小程序真机验收。
- 未完成旧任务、历史 attempt 和对象存储对象的完整数量/字节盘点及物理清理。
- 未形成 D6-C 质量准入和 D7-B 正式生产归档。

## 9. 回退边界

运行时回退只允许：

1. 将恢复模式从 `execute` 降为 `plan_only`。
2. 将恢复模式继续降为 `off`。
3. 停止新任务并回退到已验证的新链发布版本。

不得恢复 PBR、Blender、Liblib、旧 Refiner、单图控制或任何其他已删除链路。删除前基线和
Git 历史仅作只读审计来源，不得整体 merge 或 cherry-pick 回生产。

## 10. 下一步

下一质量任务为 D6-C：链路稳定后只运行一次新 calibration，达标后通过 fail-closed 门禁
运行一次 holdout；阶段 C 正式 `GO` 后才能受限灰度。D6-C 与灰度完成后再执行 D7-B，
届时才允许判断 AI-RENDER-600 是否正式完成。

## 11. 本次归档验证

- OpenAPI drift：通过。
- 旧链静态退出：通过，1051 个 Git 跟踪文件、16 条 allowlist。
- Alembic：唯一 head 为 `260727_drop_legacy_protocols`。
- D7-A Markdown 相对链接检查：通过。
- `git diff --check`：通过。
