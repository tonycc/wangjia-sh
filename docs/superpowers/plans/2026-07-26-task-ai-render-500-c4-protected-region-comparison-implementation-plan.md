# AI-RENDER-500 C4：保护区与 A/B 比较硬闸实施计划

状态: 已完成（2026-07-26）

父任务：[AI-RENDER-500 阶段 C 实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

详细设计：[阶段 C：针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md) §10

## 目标

实现不依赖供应商承诺的保护区漂移检测和 `edit_comparison` 审计报告。`wan2.7-image-pro` 的 bbox 是重绘引导区而非未选区域冻结承诺，本任务在源候选 A 与修复候选 B 之间做确定性像素/边缘/结构比较，是局部修复进入 `execute` 的 hard gate。

## 交付

- [x] `app/domains/rendering/edit_comparison.py`：`compare_candidates` + `EditComparisonPolicyV1`（冻结阈值）+ `_decode_rgb`（EXIF 归一化 + RGB + BT.601 灰度）。
- [x] L0 文件与画布校验：可解码、宽高一致（不一致直接拒绝，不隐式 resize/crop/配准）。
- [x] L1 确定性指标：保护区像素漂移（最大 RGB 通道差超阈像素占比）、保护区边缘漂移（前向差分边缘 XOR/union）、crop/FOV 代理（外圈边框带边缘漂移，保留 proxy 语义）、开口/墙体结构代理。
- [x] 保护区定义：`full_frame - padded_repair_region - uncertain_boundary_band`，边界带不计入漂移分母。
- [x] 四态裁决（§10.3）：L0 失败→`EDIT_REJECTED_QUALITY`；保护区/开口超阈→`EDIT_REJECTED_DRIFT`；目标未改善或新增同级/更严重 issue→`EDIT_REJECTED_QUALITY`；目标检测器或 Q3 复评不可用→`EDIT_UNCERTAIN`；全过→`EDIT_ACCEPTED`。
- [x] 阈值全部进入 `EditComparisonPolicyV1`，不硬编码；原始计数、分母、阈值、派生比例写入报告 metrics。
- [x] L2 目标改善 / L3 结构复评结论以参数注入（`target_region_improvement` / `q3_candidate_result` / `new_blocking_issue`），由 C6 编排器复跑对应检测器后提供——本模块不调用模型、不 import Session。

## 测试（tests/domains/rendering/test_edit_comparison.py，15 项）

- [x] bbox 内修改且保护区不变 → 通过。
- [x] bbox 外保护区（墙体/参考块）变化 → `EDIT_REJECTED_DRIFT`。
- [x] 尺寸不一致 → `EDIT_REJECTED_QUALITY`（dimension_mismatch）。
- [x] 不可解码 → `EDIT_REJECTED_QUALITY`（l0_decode_failed）。
- [x] 目标未改善 / 新增阻断 issue / Q3 fail → `EDIT_REJECTED_QUALITY`。
- [x] Q3 不可用 / 目标检测器 UNKNOWN → `EDIT_UNCERTAIN`，不冒充 accepted。
- [x] **漂移硬闸不被 Q3 pass 或供应商成功绕过**（`test_drift_rejected_regardless_of_q3_pass`）——B 硬漂移被选择比例为 0。
- [x] uncertain 边界带内修改不计入保护区漂移（抗锯齿噪声不误判）。
- [x] report hash 确定性可复算；metrics 含原始计数、分母、阈值、派生比例。

## 验证记录

- C4 定向：`16 passed`（edit_comparison / protected_region / quality_persistence）。
- `uv run ruff check app tests`：通过。
- 全量回归见 C8 总验证（本任务不改动 pipeline / DB / API surface）。

## 边界与后续

- 开口/墙体 contour band 比较首版以修复区外全帧边缘漂移作结构代理；C6 接入阶段 A 同源 expected opening contour band 后升级为独立比较（设计 §10.2.1 #4），升级时提升 metrics/policy version 并重建 golden。
- 阈值 `EditComparisonPolicyV1` 初值未经校准；execute 启用前必须经固定评测集校准并提升版本（设计 §16.4）。
