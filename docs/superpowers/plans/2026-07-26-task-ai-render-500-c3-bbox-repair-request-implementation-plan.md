# AI-RENDER-500 C3：单对象 bbox 区域与结构化 repair 请求实施计划

状态: 已完成（2026-07-26）

父任务：[AI-RENDER-500 阶段 C 实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

详细设计：[阶段 C：针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md)

## 目标

从阶段 A 实例图与稳定结构 issue 构造单对象、同源画布的 `RepairRegionV1`，并在 Ali 适配器边界生成供应商 `bbox_list`。不接入生产 repair pipeline，不发送 mask、seed 或实例图。

## 步骤

- [x] 实现实例 bbox、observed bbox 并集、padding、clamp、取整、面积与保护区校验（`app/domains/rendering/repair.py`）。
- [x] 构造版本化 `RepairRegionV1`、类型化 repair request、中文 prompt 与 input hash。
- [x] 在 Ali 适配器仅接收类型化 request 并转换单图三层 `bbox_list`。
- [x] 覆盖画布转换、unsafe region、请求字段、prompt 与 hash 的 golden/单元测试。
- [x] 完成受影响测试、Ruff，并同步父/MVP 计划状态。

## 收尾记录（本次会话）

C3 核心构建器与适配器接线此前已完成，但删除 `extra_edit_parameters` 自由透传通道后留下破坏性变更未收尾。本轮补齐：

1. **修复集成测试** `tests/integrations/test_ali_multimodal_multiimage.py`：删除基于 `extra_edit_parameters` 的 `test_bbox_list_passthrough_to_parameters`，替换为 `test_typed_repair_emits_single_image_three_layer_bbox_list`——断言业务层类型化 repair 请求经适配器边界转为已验证的单图三层 `bbox_list`，且不发送 mask/seed/实例图。
2. **修复 spike 脚本** `scripts/run_spike.py`：`_run_bbox_repair` 改用 `build_typed_repair_request` 构造请求；`_build_fake_renderer` 移除对已删除字段的引用（seed 固定为 None，wan2.7 本不支持 seed）。
3. **新增单元测试** `tests/domains/rendering/test_repair.py`（13 项）：实例画布→归一化→源候选像素的坐标转换与取整、异尺寸画布重缩放、padding/clamp、expected/observed 并集、invisible/occluded/面积越界/保护区相交/无效画布 unsafe 判定、版本化 object-scoped prompt、repair input hash 幂等与模型配置敏感性、region hash 确定性。

## 验证记录

- C3 定向：`60 passed`（repair_region / repair / instance_map / bbox / ali_multimodal）。
- 新增 `test_repair.py`：`13 passed`。
- `uv run ruff check app tests scripts`：通过。
- `extra_edit_parameters` 在 app/tests/scripts 中已无残留引用。
- 全量回归基线：`1898 passed`，仅原失败的 1 项 passthrough 测试（已被类型化替换修复）。
