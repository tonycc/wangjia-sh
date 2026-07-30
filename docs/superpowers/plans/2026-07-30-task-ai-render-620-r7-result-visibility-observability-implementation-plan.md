# AI-RENDER-620 R7：结果可见性、shadow 质检和运营可观测性实施计划

状态: 已完成（2026-07-30）

任务编号：AI-RENDER-620-R7

上级计划：[AI-RENDER-620 真实户型输入保真与三图风格控制整改实施计划](2026-07-29-task-ai-render-620-input-fidelity-style-ref-implementation-plan.md)

## 1. 本次目标

保证主渲染成功后立即成为用户可见结果，Q2/Q3 shadow 的异步状态和结论不改变
`selected`；小程序明确区分 AI 效果图、机位预览、最近一次结果和失败状态；管理端及
指标能够按稳定问题码和输入维度定位窗变门、意外开口、视角漂移、家具占满、空间类型
错误及风格不符。

本任务保持 Q3=`shadow`、recovery=`off`，不执行真实付费供应商调用，不进入 R8。

## 2. 涉及模块

- 后端结果与质量摘要：`apps/api/app/domains/rendering/`、
  `apps/api/app/domains/quality/`、相关 API schema/router/service。
- 指标与运营查询：后端 metrics、管理端渲染任务详情/列表与测试。
- 微信小程序：`apps/wechat-miniapp/miniprogram/` 的任务结果、机位预览和失败状态页面。
- 共享契约与生成 client：仅当后端公开 API schema 确需调整时由生成脚本更新。
- R7 测试、上级计划、主计划和规格索引。

## 3. 实施步骤

- [x] 审计 primary selected、Q2/Q3 shadow 写入、任务响应和小程序展示的现有状态流。
- [x] 钉住 primary 成功后立即 selected，后续 shadow 报告不得反向修改 selected 或额度。
- [x] 为用户结果响应补齐可见结果、最近结果、预览和失败的明确状态/来源语义。
- [x] 小程序按结果来源展示 AI 效果图、机位预览、最近一次结果和渲染失败，并保留重试
  与返回操作入口。
- [x] 暴露 shadow 质量报告完成状态、主要 issue code 和人工复核状态，不阻断结果查看。
- [x] 增加结构/构图/风格问题的稳定聚合维度和指标。
- [x] 管理端按模型版本、输入配方、房间类型、酷家乐类型和 StyleTemplate 展示或筛选。
- [x] 补齐后端、小程序、管理端测试；执行 Ruff、pytest、前端 typecheck/lint 和契约检查。
- [x] 同步上级计划、主计划和规格索引状态。

## 4. 验证记录

- 后端 Ruff 通过；`test_render_attempt.py + test_quality_tasks.py` 共 `45 passed`。
- OpenAPI 导出、API client 生成及 typecheck、shared-contracts typecheck、OpenAPI drift
  检查通过。
- 微信小程序 typecheck、lint、`61 passed`、UI 契约和项目配置校验通过。
- 管理端 typecheck、lint、`77 passed`、UI 契约校验通过；Node 运行时需显式提供
  `--localstorage-file`，否则既有 token 测试会因运行时未创建 `localStorage` 失败。
- `git diff --check` 通过；未调用真实 AI 供应商，未产生付费图片。

## 5. 验证方式

- primary 资产提交后立即出现在小程序结果响应；Q2/Q3 延迟、UNKNOWN 或 FAIL 均不移除它。
- 无新 AI 结果时可展示明确标注的机位预览或最近一次 AI 结果；失败状态不出现空白页。
- API 与 UI 清楚标识结果来源、任务状态、shadow 质量状态和可执行操作。
- 聚合数据能按模型/配方/房间/酷家乐类型/风格模板及目标 issue code 查询。
- Q3 继续为 shadow，recovery 继续关闭；相关回归测试钉住。

## 6. 上下游影响

- 上游：R6 稳定错误码、三图 input hash、模型快照和输入失败额度语义。
- 下游：R8 使用本任务的可见结果状态和运营维度完成真实全链路实测。
- 不改变：供应商付费请求配方、Q3 shadow、recovery off、真实密钥和生产配置。
