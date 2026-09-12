# M4-3：bundle 契约升级（阶段 B1）—— 任务级plans

- 任务编号：ASSET-MODEL-001 M4-3（隶属 M4，接续 M4-2）
- 任务名称：升 `CONTROL_RENDERER_VERSION`（家具渲染方式：footprint→真几何实体）
- 关联主计划：[M4 AI 控制接入plans §7 M4-3](./2026-08-17-task-ASSET-MODEL-001-M4-ai-control-integration-implementation-plan.md)
- 上游已完成：M4-1（绑定穿透+冻结钉定+schema v3）、M4-2（GLB 栅格化器，semantic 家具层真几何实体填充）
- 决策（2026-08-17 用户定案）：升 renderer 版本 v5→v6。
- **最终修正（2026-08-18）**：派生脚本已把 scale+offset 烘焙进 `ai_control.glb` 顶点
  （`export_apply=True`），渲染侧再乘 `source_to_canonical` 属重复归一化。已**删除**
  `ArtifactRefSnapshotV1.source_to_canonical_matrix` 及冻结/消费链；GLB 栅格化直接使用
  已 canonical 的网格。主计划同步记录见
  [M4 主计划最终修正](./2026-08-17-task-ASSET-MODEL-001-M4-ai-control-integration-implementation-plan.md)。
  **禁止按本文件 §1–§4 旧步骤重新引入双重变换。**
- 状态：已完成（2026-08-17 落地 v6；2026-08-18 删除重复矩阵变换）
- **M4-5 在线闸（2026-08-19）**：v6 实现保留，但新任务默认冻结 v5；运行时同时支持 v5/v6。
  打开 `AI_INTERIOR_CONTROL_RENDERER_V6_ENABLED` 后才把新任务冻结为 v6。成功标志中
  「新冻结场景一律 v6 / 旧 v5 拒绝」在 M4-5 验收前不再生效。

---

## 1. 任务目标与范围

M4-2 把 semantic 图家具层从 2D footprint 轮廓升级为 ai_control 真几何实体填充，这是**渲染器行为
变更**——同一冻结场景在 M4-2 前后产出的 semantic 图不同。按契约规则（`CONTROL_RENDERER_VERSION`
注释：渲染器行为变化时递增），必须升 `control-renderer-v5`→`v6`，让旧冻结场景显式失效重冻结，
避免「同一 content_hash 产出不同图」的可复现性破坏。

早期曾计划把 `source_to_canonical_matrix` 钉进冻结快照并由渲染再乘。**该方案已撤销**：
派生脚本把 scale+offset 烘焙进 `ai_control.glb` 顶点后，再乘矩阵是双重变换。最终只升
renderer 版本；快照与渲染链路均不携带、不消费该矩阵。

**范围边界**：不改 role/词表（B1 替换方案无需扩协议）；本任务不改
`CONTROL_BUNDLE_SCHEMA_VERSION`（后续身份契约升级见 M4-4）；不做 appearance_ref 投递
（M4-4）、provenance（M4-5）、B2 depth/normal。

成功标志：
- 新冻结场景 `control_renderer_version == "control-renderer-v6"`，semantic 图家具走真几何实体。
- `ai_control.glb` 顶点已在派生时烘焙为 canonical；渲染侧 **不再** 乘 `source_to_canonical`，
  快照 **不再** 携带 `source_to_canonical_matrix`。
- 旧 v5 冻结场景在运行时被显式拒绝（提示重冻结），不产出语义漂移图。

---

## 2. 当前实现现状（任务启动时快照；最终状态见文首最终修正与 §8）

- `control_bundle.py:53`：`CONTROL_RENDERER_VERSION = "control-renderer-v5"`，
  `SUPPORTED_CONTROL_RENDERER_VERSIONS = frozenset({...})`；`build_control_bundle` 校验
  `control_renderer_version in SUPPORTED_CONTROL_RENDERER_VERSIONS`。
- `scenes/schemas_v2.py:58`：`FrozenInputContractV2.control_renderer_version:
  Literal["control-renderer-v5"]`（冻结时钉死，参与 content hash）。
- `pipeline.py:_validate_v2_runtime_contract`（≈2447）：运行时校验冻结契约的
  `control_renderer_version in SUPPORTED_CONTROL_RENDERER_VERSIONS`，不在则 `ValueError`。
- `config_freeze.py:656`：冻结配置写入 `control_renderer_version: CONTROL_RENDERER_VERSION`。
- `ArtifactRefSnapshotV1`（schemas_v2.py:148）：含 `purpose/content_hash/object_path/mime_type`，
  **无** `source_to_canonical_matrix`。
- `builder.py::SlotArtifactRef`（中转 dataclass）：无 canonical 矩阵字段。
- `freezing.py::_resolve_scene_slot_bindings`（≈152/190）：从 `resolve_active_artifacts` 的
  `DesignAssetArtifact` 装配 `SlotArtifactRef`；artifact 关联的 `DesignAssetVersion`
  有 `source_to_canonical_matrix_json`。
- `builder_v2.py:123-137`：`SlotArtifactRef` → `ArtifactRefSnapshotV1` 落定。
- `pipeline.py::_load_furniture_meshes`（≈2370）：按 `purpose=="ai_control"` 读字节，
  `parse_glb_mesh` 后 `source_to_canonical=None`（M4-2 假设）。
- `glb_rasterizer.placement_matrix`：`source_to_canonical` 为 None 时跳过归一。

---

## 3. 涉及文件

| 模块 | 文件 | 改动 |
| --- | --- | --- |
| 契约版本 | `app/domains/rendering/control_bundle.py` | `CONTROL_RENDERER_VERSION` v5→v6 |
| 冻结契约 schema | `app/domains/scenes/schemas_v2.py` | `control_renderer_version` Literal v5→v6；**不** 增 `source_to_canonical_matrix` |
| 渲染消费 | `app/domains/rendering/pipeline.py` / `glb_rasterizer.py` | 直接使用已烘焙 canonical 的 `ai_control.glb`，不再乘 source_to_canonical |
| 测试 | scenes/rendering 相关 | 版本断言、旧版本拒绝；矩阵钉定/再乘测试已删除 |

---

## 4. 开发步骤

### 步骤 1：升 CONTROL_RENDERER_VERSION v5→v6
- `control_bundle.py`：`CONTROL_RENDERER_VERSION = "control-renderer-v6"`，注释说明 B1 家具真几何实体。
- `schemas_v2.py`：`FrozenInputContractV2.control_renderer_version: Literal["control-renderer-v6"]`。
- 不改 `SUPPORTED_CONTROL_RENDERER_VERSIONS` 结构（仍 frozenset 单值），自然含 v6。
- 影响：旧 v5 冻结场景运行时 `_validate_v2_runtime_contract` 拒绝 → 重冻结。系统未上线，无存量。

### 步骤 2：ArtifactRefSnapshotV1 增 source_to_canonical_matrix
- **已撤销（2026-08-18）**：勿再向 `ArtifactRefSnapshotV1` / `SlotArtifactRef` 添加
  `source_to_canonical_matrix`。ai_control 顶点已烘焙归一化，渲染消费该字段会造成双重变换。

### 步骤 3：冻结装配链补带矩阵
- **已撤销（2026-08-18）**：冻结装配不再读取 `DesignAssetVersion.source_to_canonical_matrix_json`
  写入快照。

### 步骤 4：渲染消费钉定矩阵
- **已撤销（2026-08-18）**：`_load_furniture_meshes` / `placement_matrix` 不再接收或再乘
  `source_to_canonical`；解析后的 GlbMesh 直接按布局坐标摆放（canonical +Z 与布局 +X 的
  朝向对齐由 `90° - orientation_deg` 处理，见 M4-2/P1-4）。

### 步骤 5：测试 + 全量验证
- 版本断言：新冻结场景 `control_renderer_version == v6`；契约 hash 变化。
- **不** 断言快照或 `GlbMesh` 携带 `source_to_canonical_matrix`（该字段已删除）。
- 全量 pytest + ruff。

---

## 5. 验证方式

```bash
cd apps/api && uv run pytest tests/domains/scenes tests/domains/rendering -q
cd apps/api && uv run pytest            # 全量
cd apps/api && uv run ruff check .
```

- 关键断言：`control-renderer-v6` 生效；旧 v5 场景显式拒绝；快照与渲染 **均无**
  `source_to_canonical_matrix` / 再乘归一化。

---

## 6. 影响面与上下游

- **上游依赖**：M4-2 已落地（真几何实体填充 + ai_control 装载；顶点已烘焙 canonical）。
- **下游影响**：M4-4 appearance_ref 投递、M4-5 provenance、阶段 B2（复用栅格化器，**不要**
  再引入 source_to_canonical 双重变换）。
- **契约影响**：`FrozenInputContractV2.control_renderer_version` Literal v5→v6。
  `ArtifactRefSnapshotV1` **不** 增加矩阵字段。
  **不改 API request/response**（`CreateRenderJobRequest` 不变）、不改数据库表结构。
  （ControlBundle schema 后续升级见 M4-4，不在本任务。）
- **内容 hash 影响**：`control_renderer_version` 参与 spec content hash → 升级后所有场景重冻结
  （系统未上线，无存量）。删除矩阵字段后不再因该字段触发额外 hash 变化。

---

## 7. 风险

| 风险 | 说明 | 缓解 |
| --- | --- | --- |
| 版本升级漏改 | `control-renderer-v5` 字面量散落多处（Literal/常量/测试） | 全局搜 `control-renderer-v5` 逐一核对；全量测试兜底 |
| 按旧计划重引入双重变换 | 早期步骤曾要求快照钉定并再乘 `source_to_canonical_matrix` | 文首最终修正 + 步骤 2–4 已撤销；禁止再加该字段 |

---

## 8. 实施记录（2026-08-17，M4-3 已完成）

**实现要点**

- **`control_bundle.py`**：`CONTROL_RENDERER_VERSION = "control-renderer-v6"`（注释说明 B1 家具
  真几何实体）；`SUPPORTED_CONTROL_RENDERER_VERSIONS` 自动含 v6。全局仅 2 处 `control-renderer-v5`
  字面量（常量 + Literal），无散落。
- **`scenes/schemas_v2.py`**：
  - `FrozenInputContractV2.control_renderer_version: Literal["control-renderer-v6"]`。
  - **最终修正**：`ArtifactRefSnapshotV1` **不** 含 `source_to_canonical_matrix`（已删除）。
- **`pipeline.py::_load_furniture_meshes` / `glb_rasterizer.py`**：直接解析 canonical
  `ai_control.glb`，`placement_matrix` 不再乘 source_to_canonical。

**验证结果**

- 保留测试：`test_frozen_contract_uses_renderer_v6`——新冻结场景 v6 生效。
- 原「钉定矩阵 / 渲染再乘矩阵」测试已删除或改写为「不再重复归一化」。
- 后续全量回归见 M4 主计划（矩阵删除后全量测试通过）。

**影响确认**

- `control_renderer_version` 参与 spec content hash → 升级后场景重冻结（系统未上线，无存量）。
- 旧 v5 冻结场景运行时 `_validate_v2_runtime_contract` 拒绝（提示重冻结）。
- 未改 API request/response、数据库表结构。ControlBundle 身份契约的后续 `map_id` /
  v3 升级见 M4-4 最终修正，不在本任务范围。

**下一步**：M4-4 appearance_ref 投递。
