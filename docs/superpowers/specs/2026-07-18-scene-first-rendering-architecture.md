# Scene-first 确定性效果图渲染架构

- 日期：2026-07-18
- 状态：历史架构；PBR/Blender 运行时按 2026-07-24 新设计退出，仅复用新 AI 链需要的通用确定性能力
- 后续权威设计：[AI 唯一生产渲染链优化设计](2026-07-24-ai-only-production-rendering-design.md)
- 取代目标态：[自研 AI 户型效果图生成系统全局实现方案](2026-07-04-ai-render-full-solution-blueprint.md) 中以生成模型直接产出最终图的 L2/L3 路线
- 实施入口：[Scene-first 渲染架构迁移实施计划](../plans/2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 适用范围：微信小程序逐空间、逐视角效果图生成，以及后续 3D 漫游、视频、BOM、报价和智能算量复用

> **历史说明（2026-07-24）**：本文记录历史 Scene-first/PBR 方案。在线生产渲染已调整为生成式 AI 单链；系统尚未上线，因此 Blender/PBR 运行时将直接删除，只复用 SceneSpec、确定性布局、通用场景编译、资产版本和质量规则中被新 AI 链实际消费的部分。后续实现与冲突处理以 [AI 唯一生产渲染链优化设计](2026-07-24-ai-only-production-rendering-design.md) 为准。

## 1. 决策结论

目标架构采用：

> 权威 SceneSpec + 确定性布局与约束引擎 + 3D 场景编译 + 确定性 PBR 渲染 + 可选 AI 受限增强

效果图的结构正确性必须由三维场景构造保证，不再依赖生成模型“尽力保持”控制图。AI 不再是权威主渲染器，只可承担结构化设计提案、材质辅助、局部软装补充、光影调色和超分等可失败、可回退的增强职责。

模型调用次数不是架构目标。标准场景允许零次 AI 图像调用；启用增强时通常为一次，失败时回退到已达交付标准的确定性 PBR 基础图。

## 2. 产品目标与边界

### 2.1 必须保证的事实

- 房间轮廓、比例和空间关系；
- 墙体、门、窗、梁柱等结构构件；
- 用户选择的空间和视角；
- 用户确认的家具类别、数量、位置和朝向；
- 同一场景跨视角、同一户型跨空间的设计一致性；
- 每张交付图可追溯到结构、布局、风格、资产、相机和渲染器版本。

### 2.2 允许系统设计的内容

- 地、墙、顶材质；
- 家具具体款式和软装搭配；
- 灯具、配色、曝光和光照；
- 非结构装饰物和照片质感。

### 2.3 输入缺失的处理原则

户型源可能缺失层高、墙高、窗台高度、门型、真实朝向和采光等信息。系统不得默默将推断值包装成事实。所有推断值必须记录：

- `source`：原始数据、规则推断、系统默认、用户确认；
- `confidence`：置信度；
- `user_confirmed`：是否经用户确认；
- `rule_version`：产生该值的规则版本。

重要推断项应在布局确认或空间出图页以简洁方式告知用户。

## 3. 核心不变量

1. `SceneSpec` 是预览、渲染、质检和后续算量的唯一空间语义真源。
2. 创建渲染任务后绑定的 SceneSpec 不可变；修改布局、风格或机位必须生成新 revision。
3. 小程序预览与服务端渲染消费相同 SceneSpec、资产 ID、变换矩阵和相机语义。
4. 结构层只读；AI 不得修改墙、门、窗和主要家具的几何轮廓。
5. PBR 基础图必须独立达到交付下限；AI 增强失败不得导致无图可交付。
6. 所有生成、编译、渲染、增强和质检步骤必须留下输入 hash、引擎版本、耗时、成本和产物关联。
7. 任何资产、材质或渲染器替换不得改变 SceneSpec 对外语义。

## 4. 权威 SceneSpec

SceneSpec 使用版本化、语言无关的 JSON 契约，最小组成如下：

```text
SceneSpec
├── metadata
│   ├── schema_version
│   ├── structure_snapshot_id
│   ├── structure_hash
│   ├── layout_revision
│   ├── style_kit_version
│   └── content_hash
├── structure
│   ├── rooms
│   ├── walls
│   ├── openings
│   └── structural_elements
├── assumptions
│   ├── ceiling_height
│   ├── wall_height
│   └── opening_defaults
├── design
│   ├── furniture_instances
│   ├── material_assignments
│   ├── lighting
│   └── style_kit
└── presentation
    ├── camera
    ├── output_size
    └── exposure
```

### 4.1 坐标语义

- 世界坐标单位统一为毫米；
- 明确 X/Y/Z 轴方向和旋转正方向；
- 家具实例使用稳定 `slot_id`、`asset_id` 和完整变换；
- 相机必须包含位置、目标、眼高、FOV、近远裁剪面和输出宽高比；
- 契约禁止依赖小程序像素坐标或供应商私有坐标。

### 4.2 Canonical JSON 与 hash

- 映射键按稳定顺序序列化；
- 浮点数按契约精度归一化；
- 无语义的数组顺序必须稳定排序；
- `content_hash` 不包含创建时间等非业务字段；
- 相同业务输入必须生成逐字节相同的 canonical JSON 和 hash。

## 5. 三层场景模型

### 5.1 StructureLayer

保存墙、门、窗、梁柱、房间边界等不可修改结构事实。结构层由 `StructureSnapshot` 构建，并记录原始字段来源和默认值。

### 5.2 DesignLayer

保存家具实例、材质分配、灯光和风格套件。AI 可以提出结构化候选，但候选必须经过确定性约束校验后才能进入本层。

### 5.3 PresentationLayer

保存相机、曝光、分辨率和画幅。新视角可以复用相同 StructureLayer 与 DesignLayer，但必须生成新的 SceneSpec revision 或独立 presentation snapshot，确保计费和结果可追溯。

## 6. 资产与风格体系

### 6.1 DesignAsset

渲染资产与供应链商品解耦，通过可选关联表连接。资产至少包含：

- 语义类别、真实尺寸和默认朝向；
- preview/render 两级 GLB 或等价 LOD；
- 包围盒、锚点、许可证来源和版本；
- 缩略图、状态和租户范围；
- 可选物料 SKU 或商品 SKU 关联。

### 6.2 PbrMaterialAsset

材质资产至少包含 base color、normal、roughness、metallic、AO、物理平铺尺度和渲染参数。现有物料域继续管理商品、规格和价格；PBR 资产通过绑定表与物料 SKU 关联，不直接污染供应链核心模型。

### 6.3 StyleKit

现有仅含 prompt 的 `StyleTemplate` 演进为结构化 StyleKit：

- 地、墙、顶材质槽位；
- 房间类型对应家具集合；
- 灯光 rig；
- 软装与装饰规则集；
- 可选 AI 增强配置。

## 7. 场景编译与渲染

```text
SceneSpec
  → SceneCompiler
      → preview.glb
      → render.glb / renderer-native scene
      → semantic / depth / normal / instance-id / protect-mask
  → SceneRenderer
      → pbr_base
  → Optional ImageEnhancer
      → ai_enhanced
  → QualityGate
      → selected asset
```

### 7.1 SceneCompiler

- 同一输入必须得到稳定几何；
- preview 与 render 资产共享语义 ID 和变换；
- 编译器输出 manifest，记录 SceneSpec hash、资产版本和产物 hash；
- 结构洞口应以真实开洞或等价确定性几何表达，不能只画在线稿上。

### 7.2 SceneRenderer

渲染器通过适配器接入，可使用自托管 headless 引擎或托管渲染服务。选择不影响领域契约。基础输出至少包含 PBR 主图和质量校验需要的 G-buffer。

### 7.3 ImageEnhancer

AI 增强是独立、可关闭的适配器：

- 输入 PBR 基础图、depth、normal、semantic、instance ID 和保护 mask；
- 只允许低强度或局部编辑；
- 墙体、门窗和主要家具轮廓属于保护区域；
- 增强结果不通过结构保护校验时选择 PBR 基础图；
- 不得因增强供应商失败而把场景置为无可交付结果。

## 8. 质量体系

### 8.1 渲染前确定性校验

- 结构有效、相机在合法区域、资产存在；
- 家具不越界、不碰撞、不堵门、满足最小通道；
- 所有 SceneSpec 引用的资产和材质版本可解析；
- 编译 manifest 与 SceneSpec hash 匹配。

### 8.2 PBR 基础图校验

- 尺寸、解码、空白、曝光和资产完整性；
- 深度、ID、开口投影与 SceneSpec 的确定性对账；
- 基础图达到独立交付下限。

### 8.3 AI 增强校验

- 保护区域边缘漂移；
- 门窗和家具实例数量、位置、轮廓变化；
- 风格、美观度和伪影；
- VLM 仅作为补充评分，不作为结构事实的唯一裁判。

## 9. 领域模型演进

目标态新增或扩展：

- `SceneSpecSnapshot`：每个目标空间/视角一份不可变 SceneSpec、canonical JSON、content hash、revision；
- `DesignAsset`、`PbrMaterialAsset`、`MaterialAssetBinding`、`StyleKit`；
- `CompiledSceneArtifact`：preview/render 场景和 G-buffer manifest；
- `RenderScene.scene_spec_snapshot_id`；多空间 `RenderJob` 通过其场景快照集合完成整单冻结；
- `RenderJob.render_strategy`、`renderer_config_snapshot`；
- `RenderAttempt` 支持 `scene_compile | pbr_render | ai_enhance | quality_check`；
- `RenderAsset.variant` 支持 `preview | pbr_base | ai_enhanced`，并记录 provenance manifest。

所有 API 变更优先增加可选字段或新增端点，在灰度迁移完成前不删除当前小程序依赖字段。

## 10. 用户流程

1. 用户选择户型并确认空间语义；
2. 系统生成布局，用户在 2D/3D 中调整并确认；
3. 用户选择风格和机位；
4. 系统冻结 SceneSpec，并立即展示同源实时 3D 预览；
5. 异步生成 PBR 基础图；
6. 按策略执行 AI 增强；
7. 质检选择增强图或基础图；
8. 结果页只展示 selected 资产，内部保留完整溯源。

## 11. 迁移原则

- 不做大爆炸重写；先建立 SceneSpec 旁路，再逐步接管资产、编译和渲染；
- 双轨影子渲染不向用户展示，也不重复扣配额；
- 只有固定评测集证明新链路达到门槛，才灰度切换 selected 资产；
- 旧 AI 生成链在迁移期作为回退，不继续扩展为目标态；
- 新旧链路必须共享同一 SceneSpec，避免比较时输入不一致；
- 每个里程碑必须有快速关闭开关和明确回滚边界。

## 12. 非目标

- 本阶段不建设完整室内设计 CAD 编辑器；
- 不要求首版覆盖所有家具和物料；缺失资产使用明确占位并阻止错误的“真实商品”表达；
- 不在 SceneSpec 契约任务中选择具体渲染器或新增 GPU 基础设施；
- 不让生成式 3D 资产直接进入生产目录而跳过尺寸、拓扑、许可证和质量审核；
- 不把 VLM 评分当成结构正确性的唯一依据。

## 13. 验收指标

- SceneSpec 确定性：相同输入 canonical JSON 与 hash 100% 一致；
- 预览/渲染一致性：墙、门窗、家具和相机使用同一语义与变换；
- PBR 结构正确率：由场景构造保证，固定夹具不得出现结构漂移；
- AI 增强结构保护通过率、基础图回退成功率分别统计；
- 成功率、P95 时长、单图成本、美观度继续进入固定评测集；
- 新链切换前不得降低当前任务幂等、配额、租约和资产留痕能力。
