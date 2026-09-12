# AI-RENDER-500 阶段 C：恢复链实施与准入总记录

状态: 工程完成、生产准入延期（2026-07-28；阶段 C 结论 `EXTEND`）

对应规格：
[阶段 C 针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md)

正式证据：
[阶段 C 恢复准入记录](2026-07-26-ai-render-500-stage-c-admission-record.md)

> 本文已合并原 C1-C9 任务级计划和 C9-R1 执行记录。历史逐步计划通过 Git 历史追溯，
> 不再作为当前实施入口。

## 1. 目标与边界

阶段 C 在主生成结果不满足 Q0-Q3 时，以确定性、可审计且有成本上限的方式完成：

1. 质量失败分类与恢复决策冻结。
2. 单对象 bbox 局部修复和保护区比较。
3. 最多一次全局重生成与可选备用模型。
4. 候选优先裁决、唯一 selected 或稳定失败。
5. 通过固定 calibration/holdout 证据决定是否允许公开生产自动交付。

恢复模式只允许 `off`、`plan_only` 和 `execute`。任何失败都不得回退 PBR、Blender、
Liblib、旧 Refiner 或单图控制链。

## 2. 已落地工程能力

- 恢复策略、预算、deadline、质量准入和模型配置进入冻结 config snapshot。
- 恢复决策、候选资产、quality report、attempt 和 selected provenance 可追溯。
- repair 只接受类型化 `RepairRequest` 和单对象 bbox；保护区漂移触发硬阻断。
- `plan_only` 只记录计划，不调用付费恢复；`execute` 采用 candidate-first 编排。
- 主生成 A、局部修复 B、全局重生成 A2 和备用模型均受动作次数、累计预算与 deadline
  约束。
- Q3 `UNKNOWN`、无可交付候选、供应商/存储/数据库异常均 fail-closed。
- 候选排序和 selected 写入使用租约、claim token 与 fencing，终态最多一个 selected。
- API、管理端和小程序只消费最终 selected；candidate 不作为用户降级结果。

## 3. 阶段任务汇总

| 阶段 | 状态 | 合并后的交付结论 |
| --- | --- | --- |
| C1 | 已完成 | 恢复契约、配置、canonical hash、决策矩阵和旧快照兼容 |
| C2 | 已完成 | 恢复决策持久化、候选生命周期、唯一 selected 约束和 migration |
| C3 | 已完成 | 单对象 bbox、padding、边界裁剪、结构化 repair 请求和供应商映射 |
| C4 | 已完成 | protect mask、A/B 保护区比较、结构与局部收益硬闸 |
| C5 | 已完成 | `plan_only` 编排、预算/deadline 规划和零付费保证 |
| C6-C8 | 功能完成 | candidate-first `execute`、repair/A2/备用模型、最终裁决与端到端状态 |
| C9 | 工程完成、准入延期 | fixed-set、真实 calibration、双盲评分和离线回放完成；正式 holdout 未运行 |

## 4. C9 固定评测结果

2026-07-27 的真实 calibration 共 39 个输出，完成双评分员盲评、`lead-01` 仲裁、揭盲评分
和逐例失败归因：

- Q3 false negative：22 个。
- Q3 false positive：15 个。
- false failure：12 个。
- 24 个全局重生成没有观察到人工正收益。
- 当前自动策略不能证明公开生产所需的结构保持和无错误 selected 门槛。

C9-R1 使用同一批既有报告和人工标签执行纯离线保守回放，不调用供应商、不生成图片：

| 策略结果 | 数量 |
| --- | ---: |
| 自动接受干净主图 | 8 |
| 转人工复核 | 31 |
| 全局重生成 | 0 |

39 输出、63 panel 的重复回放逐字节一致，内部演练门为 `PASS`。该结果仅允许继续 D6-A
和专用内部租户 D6-B，不是阶段 C `GO`。

## 5. 当前准入结论

阶段 C 正式结论保持 `EXTEND`：

- candidate-first 工程链已完成。
- D6-B 三个脱敏 fixture 的真实供应商链路已闭环，人工均判定 `PASS`。
- 卧室、厨房被 Q3 拒绝，继续证明 false negative 风险。
- D6-C C0-C1 已冻结受控人工复核口径；C2 新 calibration 和 C3 holdout 延期。
- 普通租户 `execute`、扩大灰度和真实用户自动交付继续阻塞。

受控 production 演练改由
[AI-RENDER-610 受控生产环境上线plans](2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)
推进，并始终保持 100% 人工复核和 `execute -> plan_only -> off` 回退。

## 6. 验证证据摘要

工程任务完成时已覆盖：

- 恢复契约、候选持久化、bbox、保护区、编排、预算、deadline 和唯一 selected 定向测试。
- Worker、质量、配额、通知、幂等、租约、claim token、fencing 与故障注入回归。
- OpenAPI 导出与漂移检查、API client、管理端和小程序 typecheck/lint/UI 门禁。
- Ruff、Alembic 空库/现有库升级、旧链静态退出和密钥扫描。

D6-A 最终证据为后端定向 `67 passed`、扩展集 `145 passed`、全量 `2009 passed`；
管理端 75 项、小程序 13 项测试和两端静态门禁通过。D6-B 真实演练报告 SHA-256：

```text
9a95183b5c94cc432434cfe26419ca46b364a590980ae4f707d9013282443907
```

完整历史命令、逐任务通过数和提交可从 Git 历史中的原 C1-C9 计划及阶段 D 总记录追溯。

## 7. 剩余工作

1. 优先解除 AI-RENDER-610 的外部生产资源阻塞，以 recovery `off` 部署同一完整 SHA。
2. 只在明确授权、费用上限和 100% 人工复核下运行 production 最小受控演练。
3. 公开自动交付若恢复推进，按
   [D6-C 公开生产质量准入plans](2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md)
   执行一次新 calibration；达标后才运行一次 holdout。
4. 只有阶段 C 正式 `GO` 才允许普通用户自动交付。

## 8. 完成定义

工程完成条件已经满足：恢复链、审计链、预算/deadline、候选裁决、API/前端和自动化验证
均已落地。

生产完成条件尚未满足：正式 calibration/holdout、公开生产质量门槛、真实酷家乐输入和
受限灰度均未完成。因此 AI-RENDER-500 不得标记为生产完成。
