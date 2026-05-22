# 任务 O7 Mesh 渲染增强 PoC Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:test-driven-development and superpowers:verification-before-completion. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 基于 mock mesh 和用户提供的脱敏 `structureInfos` 样例，生成可检查的空间模型、中间图和轻量控制图，为后续 O8 image-to-image / control input 提供结构约束输入。

**Architecture:** 本任务只做二维轻量 PoC，不引入 Blender，不接真实 AI 控制图输入。新增 `SpatialModelBuilder` 风格的解析模块，将 `structureInfos` 中的 room、wall、door/window/opening、pillar/beam/floorHole 归一化为内部二维空间模型；新增纯标准库 PNG 控制图渲染器，输出 room mask、wall line、opening overlay 三类控制图；新增存储函数将控制图写入对象存储路径。当前 `RenderPipeline` 暂不消费这些控制图，O8 后续再接入 AI adapter 请求。

**Tech Stack:** Python 标准库、FastAPI 现有 storage 抽象、pytest、Ruff、Markdown。

**状态:** 已完成

---

## 1. 文件范围

- 新增: `apps/api/app/domains/rendering/control_maps.py`
- 新增: `apps/api/tests/fixtures/kujiale_structure_infos_sample.json`
- 新增: `apps/api/tests/domains/test_control_maps.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260519-task-O7-Mesh渲染增强PoC-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写 structureInfos fixture 与红测**

  - 将用户提供的脱敏结构样例裁剪为代表性 fixture，保留 `wall`、`ARC2` 弧墙、`room`、`opening`、`door`、`window`、`pillar`、`beam`、`floorHole`。
  - 新增测试断言空间模型能解析房间、墙体、开口和结构构件。
  - 新增测试断言控制图 PNG 非空、尺寸正确且包含非白色像素。
  - 新增测试断言控制图可写入 storage，并使用稳定路径。

  预期: 先失败，因为 `control_maps.py` 尚不存在。

  结果: 已完成。红测确认失败，`app.domains.rendering.control_maps` 尚不存在。

- [x] **步骤 2: 实现空间模型解析**

  - 支持真实 `d.structureInfos` / `structureInfos` 数据形态。
  - 支持现有 mock mesh 的 `roomInfoList`、`wallProfile`、`holeInfoList`、`elementMeshInfoList` 兼容入口。
  - `LS2` 直线直接转为二维线段，`ARC2` 弧线首版折线近似。
  - `curve3d` 开口按最长 XY 线段投影为二维开口。

  结果: 已完成。`SpatialModelBuilder` 可解析真实 `structureInfos` 样例，并保留 mock mesh 兼容入口，包括 `elementMeshInfoList` 结构构件摘要。

- [x] **步骤 3: 实现轻量 PNG 控制图**

  - 使用标准库生成 PNG，不新增 Pillow/OpenCV 依赖。
  - 输出:
    - `room_mask`: 房间轮廓填充。
    - `wall_lines`: 墙体线稿和结构构件轮廓。
    - `opening_overlay`: 墙体、门窗、开口和结构构件叠加图。
  - 固定默认画布 `512x512`，自动归一化真实坐标到画布坐标。

  结果: 已完成。`ControlMapRenderer` 生成 `room-mask`、`wall-lines`、`opening-overlay` 三类 PNG 控制图。

- [x] **步骤 4: 实现存储输出**

  - 新增 `store_control_maps(storage, job_id, maps)`，写入:
    - `render-jobs/{job_id}/control-maps/room-mask.png`
    - `render-jobs/{job_id}/control-maps/wall-lines.png`
    - `render-jobs/{job_id}/control-maps/opening-overlay.png`
  - 返回可供后续 O8 接入的控制图元数据。

  结果: 已完成。`store_control_maps` 写入稳定对象存储路径并返回控制图元数据。

- [x] **步骤 5: 运行验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_control_maps.py -v
  uv run ruff check app/domains/rendering/control_maps.py tests/domains/test_control_maps.py
  cd ../..
  git diff --check
  ```

  结果: 已完成。目标测试、Ruff 和 `git diff --check` 均已通过。

- [x] **步骤 6: 更新计划状态**

  验证通过后:

  - 将 O7 从 `未开始（本轮按用户要求跳过）` 更新为 `已完成`。
  - 记录 O7 是轻量控制图 PoC，尚未接入 O8 AI 请求。
  - 将 O8 保持 `阻塞`，但说明下一步可基于 O7 控制图升级 image-to-image / control input。

  结果: 已完成。主 MVP 实施计划和后 MVP 优化计划均已同步 O7 完成状态，并更新 O8 阻塞说明。

## 3. 验证结果

验证时间: 2026-05-19

- `uv run pytest tests/domains/test_control_maps.py -v`: 通过，`4 passed`。
- `uv run ruff check app/domains/rendering/control_maps.py tests/domains/test_control_maps.py`: 通过。
- `git diff --check`: 通过。

## 4. 交付说明

- 已交付 `structureInfos` 和 mock mesh 到二维空间模型的轻量解析能力。
- 已交付 `room-mask`、`wall-lines`、`opening-overlay` 三类 PNG 控制图生成能力。
- 已交付控制图稳定存储路径输出能力。
- 遗留项: 控制图尚未接入 O8 真实 AI image-to-image / control input，请在 O8 解除 API key 阻塞后继续处理。
