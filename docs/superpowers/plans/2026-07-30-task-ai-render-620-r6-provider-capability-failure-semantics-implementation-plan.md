# AI-RENDER-620 R6：供应商能力、强度和失败语义收口实施计划

状态: 已完成

任务编号：AI-RENDER-620-R6

上级计划：[AI-RENDER-620 真实户型输入保真与三图风格控制整改实施计划](2026-07-29-task-ai-render-620-input-fidelity-style-ref-implementation-plan.md)

## 1. 本次目标

收口 R5 三图配方的供应商能力声明和付费前失败语义：只允许已接线的编辑模式，删除没有
实际供应商参数映射的伪 `strength` 控制声明，在供应商调用前完成角色、顺序、数量、尺寸、
内容 hash、对象读取与签名 URL 校验，并为可归因输入失败建立稳定错误码和额度回补。

本任务不运行真实付费供应商调用，不修改 Q3=`shadow`、recovery=`off`，不进入 R7/R8。

## 2. 涉及模块

- 能力与供应商协议：`apps/api/app/integrations/ai_render/capabilities.py`、
  `ali_multimodal.py`、`base.py`。
- 输入校验与主链：`apps/api/app/domains/rendering/preflight.py`、
  `control_bundle.py`、`pipeline.py`、`error_codes.py`。
- 配置冻结与模型配置：`domains/rendering/config_freeze.py`、
  `domains/ai_models/service.py`。
- 额度与任务终态：`domains/quotas/`、`domains/rendering/service.py`、
  pipeline 汇总逻辑。
- 测试、实施计划和契约文件。

## 3. 实施步骤

- [x] 审计 `strength` 从 ControlBundle 到供应商 request 的实际消费路径并冻结结论。
- [x] 审计三图配方的 render mode、能力矩阵、图片上限和请求顺序。
- [x] 删除无供应商映射的 strength 运行时字段或补齐真实 request 参数映射及 fixture。
- [x] 三图配方仅允许已验证的 edit 模式，错误配置在付费调用前 fail-closed。
- [x] 在付费调用前校验角色、固定顺序、图片数、delivery、尺寸、内容 hash、对象可读性
  和签名 URL。
- [x] 为签名失败、风格图缺失、未知结构类型和视口不一致建立稳定分组错误码。
- [x] 确认日志不包含签名 URL、密钥或用户隐私，并补齐脱敏断言。
- [x] 对供应商未受理前的输入失败执行幂等额度回补；已受理后的计费语义保持不变。
- [x] 执行受影响 pytest、Ruff、静态扫描、OpenAPI/前端契约检查。
- [x] 同步上级计划、主计划和规格索引状态。

## 4. 验证方式

- request fixture 证明供应商实际收到的字段与能力声明一致，不存在仅落本地对象但未消费的
  “伪强度”。
- 非 edit 三图任务、role/order/count/delivery/size/hash 错误、对象不可读和签名失败均在
  adapter 调用计数为 0 时失败。
- 每类失败均落稳定 error code；日志和 provenance 不出现签名 URL 或密钥。
- 输入失败额度只回补一次；重复 worker、重试或汇总不会重复回补。
- v1 双图历史任务和供应商已受理后的现有幂等保护保持通过。

## 5. 上下游影响

- 上游：R5 的 `StyleReferenceSnapshotV1`、`ControlBundleV2` 与三图固定顺序。
- 下游：R7 读取稳定失败码和额度结果；R8 负责真实小程序/供应商视觉与消费验证。
- 不改变：小程序结果可见性、Q3 shadow、recovery off、真实供应商密钥与计费配置。

## 6. 验证记录

- R6 受影响主链、质量、供应商适配测试：324 项通过。
- 额度、建单、失败重试和渲染 API 回归：67 项通过。
- S3 回读预检与视口漂移修复后定向复跑：2 项通过。
- Ruff 受影响文件检查通过；`npm run check:openapi-drift` 通过。
- 静态扫描确认运行时不存在 `strength` 字段；旧错误码仅保留在稳定兼容映射中。
- 全量后端回归实际结果为 2203 项通过、8 项失败；其中 2 项 R6 相关失败修复后已定向
  通过。剩余 6 项可独立复现且不属于本任务：4 项为
  `tests/scripts/test_eval_lib.py` 的评测夹具门窗缺失，2 项为
  `tests/workers/test_render_pipeline.py` 对旧默认
  `furniture_control_style=none` 的断言与当前 `filled_v3` 默认不一致。
