# 墙面装饰模型体系设计方案

## 1. 目标

让墙面装饰和床、沙发一样，成为 **2D 可摆放、3D 可预览、可从 3D 家具库换款** 的家具，并且支持：

- **离地高度**：模型悬挂在墙上正确的高度，不落在地面
- **贴墙吸附**：在 2D 拖到墙边时自动贴住墙内侧，正面朝向室内
- **统一换款**：3D 家具库上传 `.glb` 后默认使用；没有模型时用程序化简模兜底

本期不做：

- 护墙格栅：更接近墙面材质，后续随墙面材质单独设计
- 约束 AI 效果图，见 4.1
- 窗帘迁移：`curtain` 保持「窗户自动派生 + 换款落位」逻辑

## 2. 首批类目

| 编辑器类目 | 名称 | 3D 库类别 | 默认尺寸 宽×厚×高 (mm) | 默认离地 (mm) |
|---|---|---|---|---|
| `wall-art` | 装饰画 | `wall_art`（新增） | 900 × 40 × 600 | 1300 |
| `wall-mirror` | 挂镜 | `wall_mirror`（新增） | 600 × 30 × 900 | 1100 |
| `wall-tv` | 壁挂电视 | `wall_tv`（新增） | 1450 × 60 × 830 | 900 |
| `wall-shelf` | 壁挂置物架 | `wall_shelf`（新增） | 1000 × 250 × 40 | 1500 |
| `wall-lamp` | 壁灯 | `wall_lamp`（已存在） | 200 × 150 × 300 | 1600 |

## 3. 数据契约

### 3.1 `PlanFurniture` 新增可选字段 `elevation`

位置：[schemas.py](../../../apps/api/app/domains/plan_documents/schemas.py)

```python
class PlanFurniture(PlanValue):
    ...
    elevation: Annotated[float, Field(ge=0, le=4000, allow_inf_nan=False)] | None = None
```

`elevation` 是家具底部到 **所在房间地面** 的高度（mm），缺省视为 0。

兼容策略（非破坏性变更）：

- 已有方案文档无需迁移，读取结果不变
- `PlanValue` 为 `extra="forbid"`，旧后端会拒绝带 `elevation` 的文档，因此必须先部署后端
- 导出 schema 后重新生成客户端，禁止手改 `generated/*`；同步提升 `api-client` 版本号

### 3.2 安装方式

在现有 [catalog.ts](../../../packages/plan-editor/src/internal/catalog.ts) 的类目上增加可选字段，不另建类目列表：

```ts
"wall-art": { label: "装饰画", sizes: [[900, 40, 600]], symbol: "wall-art", mounting: "wall", elevation: 1300 }
```

未声明 `mounting` 的类目视为落地。`plan-editor` 导出 `isWallMounted(furniture)`，吸附、校验、通行、自动布局和 3D 渲染都通过它判断。

### 3.3 全局类别数据库迁移

`wall_art` / `wall_mirror` / `wall_tv` / `wall_shelf` 必须随注册表一起写入数据库，否则生产 `migration-expand` 的目录校验会失败并阻断发布（#98 新增窗帘时漏写迁移，由 #100 补上）。`wall_lamp` 已在库中，不重复写入。

- 新增 Alembic 迁移，参照 [261219_curtain_category.py](../../../apps/api/app/db/migrations/versions/261219_curtain_category.py)：冻结种子、重复执行幂等、`downgrade` 不自动删除类别
- 租户已有类别的编码或别名与新类别冲突时，迁移会拒绝写入；发布前先在生产库只读排查
- 同步推进以下位置：
  - [run_production_expand.py](../../../apps/api/scripts/run_production_expand.py) 的 `TARGET_REVISION`
  - [test_production_compose.py](../../../apps/api/tests/deployment/test_production_compose.py) 的目标版本断言
  - [test_semantic_category_registry_migration.py](../../../apps/api/tests/db/test_semantic_category_registry_migration.py) 的 `SEED_MIGRATIONS`
  - [生产部署手册](../../release/runbooks/tencent-lighthouse-production-deployment.md) 的目标版本与类别总数（43 → 47）

### 3.4 厚度下限

2D 家具库的宽、深下限目前都是 100mm，而装饰画、挂镜和电视只有 30～60mm 厚，运营编辑这些内置项时会无法保存。

将 `depth_mm` 下限统一降到 10mm，宽度保持 100mm，不按类别区分。需同步修改创建与更新接口、图片识别的尺寸范围，以及 [2D 家具库页面](../../../apps/admin-web/src/views/plan-furniture/index.vue) 的输入下限。这只放宽校验，已有数据不受影响。

## 4. 后端改动

| 位置 | 改动 | 交付 |
|---|---|---|
| `plan_documents/schemas.py` | `PlanFurniture.elevation` | PR A |
| [category_registry.py](../../../apps/api/app/domains/design_assets/category_registry.py) | 新增 4 个类别（`wall_mount`、`("wall",)`），复用 `wall_lamp`；数量校验 43 → 47 | PR A |
| 数据库迁移与发布目标 | 见 3.3 | PR A |
| `plan_furniture` 的 `constants.py`、`schemas.py`、`image_processor.py` | 厚度下限，见 3.4 | PR A |
| [document_layout.py](../../../apps/api/app/domains/scenes/document_layout.py) | 5 个墙饰类目加入 `SKIPPED_CATEGORIES` | PR A |
| [constants.py](../../../apps/api/app/domains/plan_furniture/constants.py) | 新增 5 个内置 2D 家具，空间分组为「墙面装饰」；数量 30 → 35 | PR B |

内置 2D 家具不需要迁移，[seed.py](../../../apps/api/app/domains/plan_furniture/seed.py) 会按租户幂等补建。但种子在后端启动和查询目录时自动执行，写入后立即出现在家具目录中，所以 **必须放在 PR B**，不能随 PR A 提前暴露。

### 4.1 AI 效果图的边界

本期墙饰只影响 2D 和 3D 预览，**不约束 AI 效果图**：用户摆好的电视等可能不出现在效果图中，或出现在别的位置。

`document_layout.py` 目前不传离地高度，直接放开会让墙饰按落地体块进入控制图。渲染侧已有 `base_elevation_mm` 和 `wall_mount_elevation_mm`，后续单独立项接入：

1. 将 `elevation` 映射到 `base_elevation_mm`，并声明壁挂安装形态
2. 为墙饰补充语义色板与图例，避免和窗、家具混淆
3. 先接入体量较大的壁挂电视，经出图盲测后再决定其余类目

## 5. 2D 编辑器

### 5.1 目录与图例

- [furniture-shapes.ts](../../../packages/plan-editor/src/view2d/furniture-shapes.ts)：装饰画为窄条加内框线，挂镜为窄条加斜向短线，电视为深色窄条，置物架为窄条加等分短线，壁灯为小半圆
- [furnitureCatalog.ts](../../../apps/admin-web/src/ops-layout/furnitureCatalog.ts)：分组新增「墙面装饰」
- 墙饰在画布上只有几个像素厚，需增加透明点击区域：屏幕上的厚度不小于 12px，不改变实际尺寸和图形

### 5.2 贴墙吸附

```mermaid
flowchart LR
  A["拖动点 P"] --> B["查找 300mm 内最近的实体墙"]
  B -->|无| C["自由放置，标红「未靠墙」"]
  B -->|有| D["投影到墙中线"]
  D --> E["取 P 所在房间一侧的内法线"]
  E --> F["中心 = 投影点 + 法线 ×（墙厚/2 + 家具厚/2）"]
  F --> G["正面朝向房间内"]
  G --> H["沿墙夹紧，不超出墙段两端"]
```

- 只吸附实体墙，不吸附虚拟墙
- 墙面两端以房间净地面边界为准：扣除转角处相邻墙和柱子占用的部分；同一房间内共线的墙段视为一面连续墙
- 吸附逻辑写在 `plan-editor` 的 `LayoutDraft` 中，`add`、`move`、`replace` 和尺寸修改后都重新贴墙
- 新建时写入类目默认离地高度；复制和换款保留原离地高度
- 复制时沿墙错开一个自身宽度
- 朝向由所在墙决定，不提供旋转操作

### 5.3 尺寸修改

[`LayoutDraft.scaleTo`](../../../packages/plan-editor/src/draft.ts) 要求短边不小于 200mm，等比缩放会把 900 × 40 的画变成 4500 × 200。墙饰改用以下规则：

- 画布拖拽只改宽度，**厚度固定**
- 属性面板可改宽度、高度和离地高度
- 宽度下限为 100mm，不使用现有 200mm 下限；[方案编辑页](../../../apps/admin-web/src/ops-layout/OpsPlanEditPage.vue) 的输入和按钮限制同步调整

### 5.4 冲突校验

编辑过程 **只标红提示，不拦截操作；保存时统一拦截**。这与现有「家具在房间外」的处理方式一致，也能覆盖移动墙体、换款等间接造成的冲突。

`LayoutDraft` 新增 `wallMountIssues()`，从当前文档实时计算，不保存结果：

| 问题 | 判定 |
|---|---|
| 未靠墙 | 背面没有贴合实体墙，包括墙体被移动或删除后悬空 |
| 与门窗冲突 | 同一面墙上，沿墙区间与高度区间同时重叠 |
| 与低梁冲突 | 占地与梁重叠，且高度区间重叠；相碰不超过 2mm 不算，避免误判墙内与墙面齐平的梁。小程序对墙饰使用同样的容差 |
| 超出墙面 | 超出墙段两端、墙顶或房间层高 |
| 墙饰互相重叠 | 同一面墙的同一侧，沿墙区间与高度区间同时重叠 |

高度必须换算到同一基准后再比较：

- 墙饰：`floorElevation + elevation` 至 `floorElevation + elevation + height`
- 洞口：`wall.bottom + sill` 至 `wall.bottom + head`
- 上限：`wall.top` 与 `floorElevation + ceilingHeight` 中的较小值

只接触不重叠不算冲突。保存时选中第一件有问题的墙饰并提示原因和数量。后端只校验字段范围，不重复几何校验。

### 5.5 与地面家具的关系

墙饰不参与地面家具碰撞、门区净空、使用空间和通行检查，处理位置与地毯（`isRug`）相同：[circulation.ts](../../../packages/plan-editor/src/internal/circulation.ts)、[passage-grid.ts](../../../packages/plan-editor/src/internal/passage-grid.ts)、[layout-space.ts](../../../packages/plan-editor/src/internal/layout-space.ts)。「房间外」检查不变。

自动布局会把已有任意家具的房间视为已布置。判断时必须忽略墙饰，否则只剩一幅画的房间不会再补地面家具。涉及 [layout.ts](../../../packages/plan-editor/src/internal/layout.ts) 的 `fixed` 和 `LayoutDraft.releaseIfEmpty`；补布置时保留已有墙饰。

### 5.6 属性面板

选中墙饰时在尺寸下方显示 **离地高度 (mm)** 输入框和恢复默认值按钮。无权限的写操作按现有规范不渲染。

## 6. 3D 视图

| 位置 | 改动 |
|---|---|
| [planScene3d.ts](../../../apps/admin-web/src/ops-layout/planScene3d.ts) | `position.y` 使用 `elevation`；墙饰按实际厚度显示，不套用现有 50mm 最小厚度；场景边界计入悬挂高度 |
| [PlanScene3D.vue](../../../apps/admin-web/src/ops-layout/PlanScene3D.vue) | 墙饰不画地面接触阴影；选中框沿用 `position.y` |
| 兜底简模 | 装饰画、挂镜、电视、置物架、壁灯各一款 |
| 换款 | 复用 `replace3DAssetCandidates`，保留 `elevation` |

GLB 朝向沿用 `glbForwardAlignmentY("+Z")`，正面朝房间内。

## 7. 小程序适配

小程序与管理端共用 `plan-editor`，但锁定了独立版本（当前 0.2.2），并有自己的碰撞检查和 3D 渲染。旧版会把墙饰当成落地家具：报「家具相互重叠」或通路受阻，3D 中落在地面。**管理端开放墙饰前，小程序必须先完成适配并全量发布。**

`wangjia-sh-app` 需要：

- 升级 `plan-editor` 与 `api-client`
- `core/rules.ts`：墙饰跳过重叠、门区和地面边界检查，中心仍须在房间内（与 5.5 节「房间外」检查一致）；与低梁的检查计入离地高度
- `core/navigation.ts`：3D 点选计入离地高度
- `view3d`：实例分组键和模型位置计入离地高度

共享包的 `furnitureSurfaces` 在 PR A 中支持 `elevation`。小程序本期只负责正确显示，不开放新增墙饰入口。

## 8. 自动生成墙饰

地面布局全部完成后追加一轮生成（新增 `internal/wall-decor-layout.ts`），以已摆好的家具为锚点，不参与地面布局搜索和评分，也不改变地面家具。

| 房间 | 锚点 | 生成内容 |
|---|---|---|
| 客厅 / 客餐厅 | 沙发靠背贴墙 | 居中 1 幅装饰画，宽度 = min(沙发宽 × 0.6, 1200) |
| 卧室 | 床头贴墙 | 居中 1 幅装饰画，宽度 = min(床宽 × 0.6, 1200) |
| 卫生间 | 洗手台 / 浴室柜贴墙 | 居中 1 面挂镜，宽度 = min(台面宽, 800) |

- 离地高度使用类目默认值
- 锚点背后没有实体墙，或存在 5.4 中的任一问题时不生成，也不尝试挪位
- 房间原本已有地面家具或墙饰时不生成，避免改动已保存的方案或补回用户删掉的墙饰
- 单房重排（`only`）时只处理该房间

床头壁灯、书桌置物架和玄关挂镜先由用户手动摆放，按使用情况再决定是否加入自动生成。

## 9. 交付顺序

```mermaid
flowchart LR
  A["PR A：契约与识别"] --> M["小程序适配并全量发布"]
  M --> B["PR B：管理端摆放与 3D"]
  B --> C["PR C：自动生成"]
```

- **PR A**：`elevation`、类别迁移、厚度下限；`plan-editor` 的类目、图例、`isWallMounted`、5.5 的检查豁免和 `furnitureSurfaces`。管理端的本地兜底目录暂时排除墙饰，用户界面无变化
- **小程序**：见第 7 节
- **PR B**：内置 2D 家具、吸附、尺寸修改、冲突校验、属性面板和 3D 渲染；移除兜底目录的临时排除
- **PR C**：自动生成墙饰。小程序随后再升级一次 `plan-editor`；升级前，未保存运营布局的户型在两端的自动结果会有差异

回退：PR C 可单独回退。PR B 回退后，已保存的墙饰仍保留在方案中；`elevation` 契约和类别迁移不回退，否则旧后端会拒绝这些方案。

## 10. 验证清单

**PR A**

- `elevation` 缺省、边界值和越界；旧方案读取结果不变
- 类别迁移后与注册表一致、重复执行幂等、别名冲突时拒绝写入
- 厚度 10mm 可保存，宽度仍受 100mm 限制
- 墙饰不影响重叠和通行结果；只有墙饰的房间仍会自动布置地面家具，且墙饰保留
- 目录中不出现墙饰

**小程序**

- 沙发上方的画不报重叠或通路受阻，3D 悬挂高度和点选位置正确

**PR B**

- 吸附：水平墙、斜墙、墙段端点、内法线方向
- 尺寸：缩放后厚度不变
- 校验：5.4 的五类问题，覆盖 `floorElevation` 或 `wall.bottom` 不为 0、矮墙、移动和删除墙体
- 有问题时不能保存，修正后可以保存；换款和复制保留离地高度
- 细窄墙饰在默认缩放下可以点选

**PR C**

- 三条规则各自生成；无背墙、与窗冲突时不生成
- 已保存的方案重新打开后不变，删掉的墙饰不会补回
- 自动布局性能无明显下降

每个 PR 按 [AGENTS.md](../../../AGENTS.md) 的常用检查执行，涉及契约时包含 `check:openapi-drift`。

## 11. 已确认的决定

| 问题 | 决定 |
|---|---|
| 首批类目 | 5 类，护墙格栅移出本期 |
| 冲突处理 | 编辑时标红，保存时统一拦截 |
| 自动生成 | 保留，首期 3 条规则，单独交付 |
| 壁挂电视与电视柜 | 不联动 |
| AI 效果图 | 本期不接入 |
| 发布顺序 | 小程序适配全量发布后，管理端再开放墙饰 |
