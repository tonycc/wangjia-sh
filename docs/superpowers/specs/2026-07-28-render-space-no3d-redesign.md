# 效果图页面(render-space)无 3D 化重构设计方案

- 状态：评审通过，双轨实施完成（2026-07-28 第四轮：策略调整为双轨并存 + 运营端开关；步骤 1–5 已落地，待真机走查）
- 日期：2026-07-28
- 静态设计草稿：[render-space-no3d.html](../../product/prototypes/drafts/render-space-no3d.html)（已同步自适应 FOV 与倾向性文案）
- 涉及页面：`apps/wechat-miniapp/miniprogram/pages/render-space/`

## 0. 评审记录

**第一轮（有条件通过）**：5 项阻断 + 6 项次要问题，已修订——相机指纹结果身份、自适应 FOV（60°–86°）+ 扇形边界裁剪、组件坐标与拖拽契约、无预设机位状态、扣费风险误判；拖动连续跟随 + 松手 5° 吸附、门洞数据、88rpx 命中区、渲染中遮罩措辞、validate:ui 命令、final-ui 流程。

**第二轮（有条件通过）**：3 项阻断 + 5 项补正，已修订——结果态拆为 resultEligible × viewMode、`renderedCamera`/`renderedCameraKind` 三态身份、`toCameraOverlay()` 内部自建 mapper + `getSnapshotStageScale()` 拖拽换算、`rayPolygonIntersection()` 边界规则、变半径采样扇形、门洞数据来源与归属规则、草稿同步、灰度指标计算方法与埋点。

**第三轮（有条件通过）**：2 项阻断 + 2 项非阻断，本版已修订：

1. Overlay 输入改为带身份的 **`CameraOverlayInput[]`**（id/role/presetIndex/interactive），事件回传稳定 `id` + `role`；明确选中标记与出图标记指纹相同时的**去重规则**（见 3.3、4.1）；
2. 点按出图机位/「查看效果图」补齐**完整状态转移**（同步 `cameraByRoom` + `presetIndex` + `viewMode`），并明确切回已出图空间时保留用户未渲染的当前选择（见 3.2、3.4）；
3. 灰度方案更正为**微信平台灰度发布/版本回退**（`env.ts` 为编译期静态配置，无法远程切换）（见 6）；
4. `wx.reportEvent` 事件 ID、字段定义与后台配置列为**上线前置条件**（见 5.1）。

**第四轮（双轨并存策略）**：产品决策从"替换 3D 链路"调整为**双轨并存 + 运营端开关**：

1. 新增独立 2D 页面 `pages/render-space-plan/`，现有 3D 页面 `pages/render-space/` 原样保留；入口（layout-confirm）按运营端开关选择跳转路径（见 4.2、4.6）；
2. 开关复用后端既有 `AdminConfig` 配置组机制（`feature_flags.render_space_plan_enabled`），管理端配置页维护，小程序经 `/api/v1/app-config` 读取——**无新表、无迁移**（见 4.6）；
3. `structure-viewer-3d` 缩略图方法清理时机后移至旧页下线（见 4.3）；灰度回退依赖运营端开关即时切换（见 6）。

## 1. 背景与问题

效果图页（render-space）是逐空间渲染主链路的最后一环：用户在此逐空间选择机位、预览视角、发起渲染并查看效果图。当前实现以 **live 3D 预览**（WebGL）为核心视角选择手段，随功能迭代已积累明显的复杂度与体验问题。

### 1.1 现状链路

```text
layout.rooms(布局) + structure(结构)
  → roomCameraPresets() 计算机位预设(lib/floorplan/camera-presets.ts)
  → structure-viewer-3d 组件(WebGL canvas,室内平视机位)
  → snapshotView() 逐机位截图生成缩略图(generateThumbs)
  → waitFurnitureSettled() 等 glTF 家具模型加载/回退后再截图
  → 单指拖动偏航微调(handleCameraChange → refreshActiveThumb 重截缩略图)
  → 机位持久化(cameraByRoom → wx.Storage)
  → 提交渲染(room_cameras = eye/target)
```

### 1.2 核心痛点

1. **WebGL 原生组件层级问题**。webgl canvas 浮于 WebView 之上，`display:none` 撤不下原生层，当前靠 `wx:if` 整体卸载组件、状态机 `syncStage()` 在「3D 预览 / 效果图 / 渲染中冻结帧」间切换来维持正确叠放，并散落多处 workaround 注释。这是页面脆弱性的主要来源。
2. **缩略图链路重且体验仍不佳**。为生成机位缩略图，页面要维护截图（`snapshotView`）、家具模型加载等待（`waitFurnitureSettled`）、批量重试（`generateThumbs`）、微调重截（`refreshActiveThumb`）等一整套机制；即便如此，白模 3D 截图的信息量和美观度始终有限。
3. **glTF 家具模型链路被本页拖累**。真实家具模型异步加载、失败回退体块、代际作废等逻辑，对布局页（layout-confirm）是必要的，但在效果图页只服务于"让缩略图好看一点"，收益与成本不匹配。
4. **首屏成本**。threejs 场景初始化 + 家具模型下载 + 逐机位截图，在进入页面到可操作之间引入可观延迟；弱网更明显。

### 1.3 关键判断

视角选择的本质是回答两个问题：**"从哪看"**（机位位置）和**"看什么"**（朝向与覆盖范围）。这两个问题在 2D 户型平面上用「机位标记 + 朝向线 + 视野扇形」可以完整、清晰地表达，且与用户已有的户型确认页（floorplan-confirm）、布局页（layout-confirm）的 2D 平面语言一致。3D 预览传达的"画面感"是加分项而非必需——出图后的效果图本身才是画面。

## 2. 目标与非目标

### 2.1 目标

- 效果图页移除 WebGL 3D 预览，视角选择改为 **2D 户型平面 + 机位标记**。
- 保留并简化全部业务能力：空间切换、机位选择、视角微调、额度提示、渲染发起、渲染中/失败/完成状态、效果图查看。
- 提交后端的数据结构与契约**零变更**（`room_cameras` = eye/target，世界毫米）。
- 页面代码显著减重：删除截图、家具等待、原生层级 workaround 等机制。

### 2.2 非目标

- 不改机位预设算法（`lib/floorplan/camera-presets.ts` 的输出结构）、渲染/额度/重试/冲正逻辑；后端变更仅限 `feature_flags` 配置组新增一个开关字段（复用既有 `AdminConfig` JSON 配置机制与 `/api/v1/app-config` 下发通道，无新表、无迁移、无新路由）；
- 不下线 `structure-viewer-3d` 组件本身：floorplan-confirm、layout-confirm 仍在使用，3D 能力继续服务于结构确认与布局编辑；
- 不改渲染结果页（render-result）、任务列表等其他页面；
- 不做视角的"低清实拍预览"（后端预渲染缩略图），列为后续可选增强。

## 3. 设计方案总览

### 3.1 信息架构

```text
┌─────────────────────────────┐
│ 导航栏:‹ 效果图              │
├─────────────────────────────┤
│ 主图区(圆角卡片)             │
│  · 平面模式:2D 户型平面       │
│    - 房间轮廓/门洞/家具占位    │
│    - 机位标记(编号+朝向线     │
│      +自适应视野扇形)          │
│    - 出图机位标记(不可编辑)    │
│  · 结果模式:效果图大图        │
│    - 角标「机位 N · 空间名」   │
│    - 浮动按钮「调整视角」      │
│  · 渲染中:提交瞬间的 2D 平面   │
│    加遮罩 + 进度圆环          │
├─────────────────────────────┤
│ 空间胶囊 tab(客厅/主卧/…)     │
├─────────────────────────────┤
│ 视角信息卡                   │
│  机位 N · 主要朝向沙发区       │
│  预计包含沙发、茶几…          │
├─────────────────────────────┤
│ 额度说明                     │
│ 渲染按钮(主 CTA)             │
└─────────────────────────────┘
```

与现状相比：原「3D 截图缩略图横滑条」整段移除，其职责（展示可选机位 + 选中态）由平面上的机位标记承担；新增「视角信息卡」补充视角语义（措辞为倾向性描述，非确定性承诺，见 3.5）。

### 3.2 视图状态机：结果可展示条件 × 用户视图选择

`viewMode` 从现状的 `overview / roomOverview / interior` 三态简化为 `plan / result` 两态。结果图身份使用**相机指纹**（复用现有 `cameraKeyOf()`，render-space/index.ts:89），且**"能否展示结果"与"当前看哪个视图"是两个独立判断**——指纹相等只是结果可展示的必要条件，不得自动覆盖用户的视图操作（如「调整视角」）：

```ts
// 出图机位身份:显式三态,不用空串同时表示"默认"与"未知"
type RenderedCameraKind = "preset" | "custom" | "default";

// 结果可展示条件(派生,纯函数)
resultEligible =
  space.state === "done"
  && space.imageUrl !== ""
  && (
    space.renderedCameraKind === "default"              // 无预设空间:后端默认机位,无指纹可比
    || cameraKeyOf(space.renderedCamera) === cameraKeyOf(cameraByRoom[roomId])
  );

// 实际渲染哪个视图:viewMode 由用户操作控制
showResult = viewMode === "result" && resultEligible;
```

**viewMode 的状态转移**（全部由用户操作或任务事件驱动，无自动派生覆盖）：

| 触发 | viewMode 转移 |
|---|---|
| 进入/切换空间 | `resultEligible ? "result" : "plan"`（`cameraByRoom` 保持用户当前选择不变，见下方说明） |
| 点按已出图机位标记 / 平面态「查看效果图」入口 | 完整状态转移：`cameraByRoom[roomId] = renderedCamera`、`presetIndex = renderedPresetIndex`（自定义视角为 -1）、`viewMode = "result"`；同步后指纹恢复相等，`resultEligible` 成立 |
| 点「调整视角」（result 模式浮动按钮） | `"plan"`（此后指纹相等也不再自动跳回） |
| 微调生效（拖拽 end 合法落盘） | `"plan"`（指纹变化使 `resultEligible` 变 false，双重脱钩） |
| 渲染发起 | 停留当前视图，主图区叠加渲染中遮罩 |
| 渲染完成（轮询） | `"result"` |
| 渲染失败 | `"plan"` |

**切回已出图空间的选择恢复语义**：`cameraByRoom[roomId]` 始终保留用户**尚未渲染的当前选择**（含微调），切空间不重置为 `renderedCamera`。因此：用户未曾改动时 `cameraByRoom` 与出图机位指纹相等 → 进 `result`；用户已选了其他机位/微调但未渲染 → 指纹不等 → 进 `plan`，用户可点「已出图」标记回看结果（此操作会把当前选择覆盖为出图机位）。

**出图机位的来源**：

- 提交渲染时记录 `renderedCamera`（提交的实际相机，含微调值）与 `renderedCameraKind`（`cameraByRoom` 与某预设指纹相等 → `preset`，否则 → `custom`；无预设空间 → `default`）；
- 恢复历史任务时由 `scene.camera_params` 经 `cameraFromSceneParams` 还原 `renderedCamera`；`camera_params` 缺失 → `renderedCameraKind = "default"`、`renderedCamera = null`；
- `renderedPresetIndex` 仅用于角标"机位 N"（`renderedCamera` 与某预设坐标精确匹配时 = 该下标，否则角标显示"自定义视角"/"默认构图"），不参与身份判断。

派生规则（替代现状 `syncStage()` 中的 canvas 卸载逻辑，全部为普通 view 条件渲染，无原生层级问题）：

```text
渲染中 → 保留提交瞬间的 2D 平面(含选中机位与扇形),加遮罩 + 进度圆环
showResult → 效果图 + 角标 + 「调整视角」浮动按钮
否则     → 2D 平面 + 机位标记 + 出图机位标记 + 底部手势提示
```

### 3.3 2D 平面视觉规范

延续户型确认页/布局页的平面图语言（具体取值以静态草稿为准）：

- 房间轮廓：白底、深灰墙线（约 7px @ 100mm=1 单位比例），门洞开口 + 门扇摆动虚线弧；
- 家具占位：暖色系圆角矩形（沙发米灰 `0xc7beb0`、茶几浅原木 `0xd6b98e`、柜类深木 `0xa5825c`），与 3D 体块调色板同源；
- 机位标记（选中）：品牌橙圆点（白描边、编号）+ 实线朝向线 + 半透明扇形（`rgba(244,112,63,0.14)`）；
- 机位标记（未选中）：白底灰边圆点 + 灰色虚线朝向线 + 浅灰虚线扇形；
- 出图机位标记：仅描边的橙色空心圆点 + 短朝向线，标注"已出图"，**不可编辑**（不响应拖拽），与可调机位视觉区分；
- **标记去重规则**：当前选中机位与出图机位指纹相等时，二者完全重叠——只渲染选中标记，并在其右上角附加"已出图"小徵标（编号圆点样式不变）；仅当指纹不等时才单独渲染空心出图标记。避免重叠标记的触控命中冲突；
- 平面居中自适应主图区，不做画布平移/缩放（单房间平面默认已全览）。

**视野扇形口径（与实际出图一致）**：

- 扇形角度不使用固定值，调用现有 `adaptiveFovDeg(camera)`（camera-presets.ts:83）：eye→target 距离 ≤1600mm 取 86°、≥3500mm 取 60°、中间线性过渡，与后端 `perspective.py` 的 `_adaptive_fov_deg` 完全同公式；微调拖动时随距离实时变化；
- **扇形形状 = 按角度采样的变半径闭合多边形**：从视线方向 −fov/2 到 +fov/2 每 3° 发射一条射线，每条射线独立求 eye 到房间闭合多边形最近交点的距离，路径为 `M eye → 各射线交点 → Z`。不使用"三条射线统一半径"的近似；凹形房间中扇形自然贴合边界、不穿墙；
- 射线求交由 `geometry.ts` 新增纯函数承担（见 5.1）：

```ts
// 返回 origin 沿 angleRad 方向到多边形边界的最近交点距离(mm);无交点返回 null
rayPolygonIntersection(origin: Point2D, angleRad: number, polygon: Point2D[]): number | null;
```

  边界规则：多边形按 `toSegments` 闭合处理；origin 位于某条边上时排除与该边的零距离自交（容差 ε=1mm）；射线与边共线时取该边近端点距离；射线穿过顶点时按单交点计（共点的两条边去重，取最近距离）；
- 未选中机位的虚线扇形同样裁剪，保证多机位对比时口径一致。

### 3.4 交互设计

| 交互 | 行为 |
|---|---|
| 点按**其他**机位圆点 | 选中该机位：`cameraByRoom[roomId] = 对应 preset`（重置到原始预设）；平面高亮；信息卡切换文案 |
| 点按**当前已选**机位圆点 | **不重置相机**（保留微调坐标）；若 `resultEligible` 则 `viewMode = "result"` 回看效果图，否则仅保持选中 |
| 拖动选中机位的朝向线 | 以 eye 为圆心旋转 target，**实时连续跟随**（扇形与 FOV 实时重绘）；**松手时吸附到最近 5°** 并校验落盘 |
| 拖动选中机位圆点 | 短距离拖动机位本身（eye 平移），限房内；松手校验合法性 |
| 点出图机位标记（"已出图"） | 完整状态转移（同 3.2）：`cameraByRoom[roomId] = renderedCamera`、`presetIndex = renderedPresetIndex`、`viewMode = "result"`；平面态「查看效果图」入口执行同样操作。指纹相等时该标记被选中标记吸收（去重规则），点选中标记等效 |
| 点「调整视角」（result 模式） | `viewMode = "plan"`，回到平面重选机位 |
| 切换空间胶囊 | 与现状一致：按 `resultEligible` 初始化视图（见 3.2） |
| 渲染按钮 | 与现状一致：扣费确认 → 发起渲染 → 渲染中遮罩 → 完成落 `result` |

**微调合法性校验**（与现状 `readStoredCameras` 同一口径，复用 `lib/floorplan/geometry.ts`）：

- eye、target 均在房间世界多边形内（`pointInPolygon`）；
- eye 与 target 间距 ≥ 300mm；
- 视线不出房（`sightlineStaysInsidePolygon`）；
- 校验在拖拽 `end` 阶段执行：非法则回弹到 `start` 时的相机并 toast"视角需保持在房间内"；`move` 阶段不做拦截，仅实时重绘。

**触控命中与手势仲裁**：

- 机位圆点视觉半径约 26–30px，另设 **≥88rpx（约 44px）透明命中圆**；朝向线命中带宽度 ≥44rpx；出图机位标记同规格命中区；
- 仲裁规则：touchstart 命中任一机位命中区 → 机位层消费整段手势（不触发画布旋转/平移）；未命中 → 事件冒泡给画布手势。机位层命中优先级高于家具与画布。

### 3.5 视角信息卡与机位语义文案

2D 平面不传达"画面内容"，由信息卡文案补足。文案为**倾向性描述而非确定性承诺**，避免过度预期：

```text
机位 N · 主要朝向{主角家具}区
预计包含{扇形内家具前 3 名}
```

- 主角家具：复用预设算法中的主角判断（面积最大且有朝向语义的家具，如沙发/床/餐桌）；
- 预计包含：落在（已裁剪）视野扇形内的家具名称，取前 3 个；
- 入口方位：以 eye 相对房间中心的方位角映射（东/南/西/北侧）；"入户侧"仅当门洞数据可用且贴近 eye 时启用：
  - **门洞数据来源**：`StructureSnapshot.openings`（render-space 现状已通过 `getStructureSnapshot` 加载，plan-view.ts:1035 同数据源），不是 layout；
  - **门洞→房间归属规则**：门洞 span 中点到各房间多边形边的最近距离 ≤ 墙厚容差（300mm）时归属最近的房间多边形；
  - "入户侧"启用条件：存在归属当前房间的门洞，且 eye 到该门洞中点距离 < 房间对角线 1/4；否则退回方位描述；
- 生成逻辑放 `lib/floorplan/camera-presets.ts` 旁新增 `describeCameraPreset()`，纯前端确定性规则，可单测；生成失败回退"机位 N · 推荐视角"。

**描述的生命周期**：

- 预设机位的描述在 `spaces` 构建时生成一次并缓存（预设坐标不变，缓存不失效）；
- **微调后的相机不缓存描述**：微调生效时临时生成"自定义视角 · 主要朝向{最近主角}区"，回退到预设时恢复缓存文案。避免微调后展示陈旧描述。

### 3.6 无预设机位状态

`roomCameraPresets()` 在极小或凹形复杂房间中可能返回空数组。现状页面有明确兜底（index.wxml:90 的 `preset-empty` 提示 + 后端默认机位出图），重构后保留该能力。此类空间 `renderedCameraKind = "default"`，`resultEligible` 只依赖 `state === "done" && imageUrl !== ""`（无指纹可比，见 3.2）。各区域表现：

| 区域 | 表现 |
|---|---|
| 平面 | 正常渲染房间与家具，**无机位标记**，不可微调（无拖动响应） |
| 信息卡 | 显示"系统默认构图 · 由服务端自动选择机位，出图以实际效果为准" |
| 渲染提交 | `room_cameras: []`，继续走后端默认机位（现状语义不变） |
| 恢复历史任务 | `scene.camera_params` 缺失时 `renderedCamera = null`、`renderedCameraKind = "default"`：效果图角标显示"默认构图"，**不得标为"机位 1"**；viewMode 按 3.2 表初始化，「调整视角」可进入平面（无标记）再返回 |
| 底部提示 | 保留"该空间暂无机位预设，将以默认机位出图"说明文案 |

## 4. 技术设计

### 4.1 组件改造：`plan-viewer-2d` 增加机位层（受控组件）

现有组件消费的是 `plan-view.ts` 生成的**舞台表现模型**（带 `styleText` 的 ConfirmRoom/PlanFurniture 等），坐标映射由私有 `buildSnapshotMapper`（plan-view.ts:1011）完成；`StageMapper`/`createStageMapper`/`toStagePoint` 均为私有实现（plan-view.ts:93/99/114），**不新增公开**。机位层遵循 `toFurnitureOverlay()`（plan-view.ts:1161）的既有模式——overlay 函数内部自建 mapper：

**`plan-view.ts` 新增导出**

机位输入带**标记身份**：纯相机坐标无法表达预设/选中/已出图角色，也无法决定编号、样式与可拖拽性，因此输入为结构化数组而非 `CameraPreset[]`：

```ts
type CameraOverlayInput = {
  id: string;                          // 稳定标识(如 "preset-0"/"rendered"),事件回传用
  camera: CameraPreset;                // 世界毫米
  role: "preset" | "selected" | "rendered"; // 决定样式:编号圆点/高亮选中/空心已出图
  presetIndex: number | null;          // 编号来源;rendered 自定义视角为 null
  interactive: boolean;                // false=不响应拖拽与点选(出图标记只响应点按回看)
};

// 与 toFurnitureOverlay 同模式:内部 buildSnapshotMapper(structureSnapshot, focusRoomId),
// 与房间/家具层坐标系完全一致;扇形生成(adaptiveFovDeg + rayPolygonIntersection 采样)也在内部完成;
// 去重规则(3.3)由页面在装配输入时执行:指纹相等时不传 role:"rendered" 项,改传徵标标记
toCameraOverlay(
  structureSnapshot: StructureSnapshot,
  markers: CameraOverlayInput[],
  roomPolygon: Point2D[],           // 世界毫米闭合多边形,FOV 与边界裁剪用
  focusRoomId: string,
): PlanCameraMarker[];
```

**拖拽增量的坐标换算**复用现有导出 `getSnapshotStageScale(structureSnapshot, focusRoomId)`（plan-view.ts:1154，返回 rpx/mm，注释即"家具拖拽时把舞台位移换算回世界毫米"）。mapper 的 Y 轴翻转（plan-view.ts:114 `offsetY - y*scale`）决定了换算公式：

```ts
const scale = getSnapshotStageScale(snapshot, roomId); // rpx/mm
worldDxMm = stageDx / scale;
worldDyMm = -stageDy / scale; // 舞台 Y 向下、世界 Y 向上,取反
```

页面只依赖这两个导出函数与纯数据类型，不接触 mapper 内部字段。

**组件新增 properties**

```ts
cameraMarkers: { type: Array, value: [] as PlanCameraMarker[] }, // 舞台模型,默认空=无机位层
// tap = 仅点选;adjust = 允许拖圆点/朝向线微调;单空间全览不响应单指画布手势用 gesture="none"
cameraInteraction: { type: String, value: "tap" },
```

注：选中态由 `CameraOverlayInput.role` 表达，组件不需要独立的 `selectedCameraIndex`（实施时移除该冗余 prop，避免双数据源）。

**组件新增事件**

事件回传稳定 `id` 与 `role`（不用数组下标：追加出图标记后下标会歧义）：

```ts
cameratap  { id: string; role: "preset" | "selected" | "rendered"; presetIndex: number | null }
cameradrag {
  id: string;                            // 仅 interactive=true 的标记会产生 drag
  role: "preset" | "selected";
  handle: "eye" | "target";              // 拖圆点=eye,拖朝向线=target
  phase: "start" | "move" | "end";       // start 供页面存底,end 供页面校验/回弹/持久化
  stageDx: number;                       // 相对本段 start 的舞台坐标(rpx)累计增量
  stageDy: number;
}
```

**职责划分**：

- 组件为**受控组件**：拖拽期间不回写 markers，只上报事件；页面按上式换算世界毫米增量、计算新相机后按 `id` 更新 `cameraMarkers` prop 触发重绘（`move` 阶段实时更新实现跟随）；
- 页面在 `start` 记录调整前相机，`end` 执行合法性校验：非法则把 prop 恢复为调整前（视觉回弹）+ toast，合法则写 `cameraByRoom` 并持久化；
- 页面装配输入时执行去重：`cameraKeyOf(selected) === cameraKeyOf(renderedCamera)` 时不输出 `role: "rendered"` 项，改在选中项上附带"已出图"徵标；
- 不传 `cameraMarkers` 时行为完全不变，floorplan-confirm / layout-confirm 零影响。

### 4.2 双轨并存：新增 `render-space-plan` 页面

**策略**：2D 平面版为**新增独立页面** `pages/render-space-plan/`，现有 3D 页面 `pages/render-space/` 原样保留，两页面互不引用；入口按运营端开关选择跳转（见 4.6）。旧页下线前不做大规模重构。

**新页面复用/共享的部分**（从 render-space 抽取为共享工具 `lib/render-space/index.ts`，旧页面改为 import，逻辑不变）：

- 纯工具：`cameraKeyOf` / `cameraFromSceneParams` / `sceneImageUrl` / `polygonAreaSqm` / `waitMs` / `showRenderChargeConfirm` 等；
- 数据加载与 `spaces` 构建：`getStructureLayout` / `getStructureSnapshot` / `getTodayQuota`、`worldPolygon` 与家具点计算、面积过滤；
- 机位预设 `roomCameraPresets()`；机位持久化 `readStoredCameras`/`writeStoredCameras`（校验口径不变）；
- `MINIAPP_STORAGE_KEYS`、quota UI、空间胶囊 tab。

**渲染编排逻辑**（renderSpace / 轮询 / 恢复历史任务 / 进度模拟）与页面 `setData` 状态机耦合紧密，双轨并存期**两页面各自持有**（新页面按本方案的 resultEligible × viewMode 实现）；旧页下线时自然去重，不为抽取而改动旧页。

**`render-space-plan` 新页面的构成**

- 视图两态 `plan / result` 与 `resultEligible` 派生（见 3.2）；
- 平面渲染：`toConfirmStructure(structure, focusRoomId)` + `toFurnitureOverlay(...)` 复用 plan-viewer-2d 既有图层；
- 机位层数据装配：`CameraOverlayInput[]`（含出图机位标记与去重）→ `toCameraOverlay()` → `cameraMarkers` prop；
- cameratap / cameradrag 事件处理（增量换算、校验、回弹、持久化）；
- 视角信息卡（`describeCameraPreset` 缓存 + 微调态临时描述）；
- 无预设机位状态各区域表现（见 3.6）；
- 渲染编排（复用 API 封装与共享工具）：扣费确认 → 发起 → 轮询 → 完成落 `result`；
- 灰度埋点（见 6）：页面曝光、机位点选、渲染发起事件（带 `page_version` 字段）。

**旧 3D 页面在双轨期保持不变**，仅做两处最小调整：改为从共享工具 import 纯函数（逻辑不变）；`SpaceItem.cameraKey` 语义不变。

### 4.3 `structure-viewer-3d` 组件的缩略图专用方法清理（旧页下线后执行）

以下方法/字段仅服务于 render-space 缩略图，**双轨并存期间保留**；待运营端开关全量切至 2D 链路、旧 `render-space` 页面删除后同步清理（组件本体保留给其他两个页面）：

- `snapshotView()` 及 `THUMB_ASPECT_RATIO` / `THUMB_EXPORT_*` / `THUMB_BACKGROUND_COLOR` 常量；
- `waitFurnitureSettled()` 与 state 字段 `furnitureSettled`；
- `loadFurnitureModels` 恢复为无返回值的 fire-and-forget（或保留 Promise 返回但不维护 state，以最小 diff 为准）。

### 4.4 数据结构变化

```ts
// SpaceItem(重构后)
type SpaceItem = {
  roomId: string;
  label: string;
  areaText: string;
  state: "idle" | "rendering" | "done" | "failed";
  imageUrl: string;
  presets: CameraPreset[];
  cameraDescriptions: string[];      // 预设机位描述缓存(与 presets 对齐;微调态不缓存)
  presetIndex: number;               // 当前选中标记下标(仅 UI 选中态;自定义视角为 -1)
  renderedCamera: CameraPreset | null;    // 出图机位(含微调值);default 时为 null
  renderedCameraKind: "preset" | "custom" | "default"; // 出图机位身份
  renderedPresetIndex: number;       // 仅用于角标"机位 N",不参与身份判断
  cameraKey: string;                 // = cameraKeyOf(renderedCamera),恢复/重试链路沿用
  worldPolygon: Point2D[];
  jobId: string;
  sceneId: string;
  // thumbs 字段删除
};
```

`renderedCamera` 的完整坐标支持：把微调后的出图机位重新画到平面（出图机位标记）、切换空间后恢复实际出图机位、从其他机位返回旧效果图（选中标记的 `cameraByRoom` 被替换为 `renderedCamera` 时指纹恢复相等）、以及"机位 N / 自定义视角 / 默认构图"角标区分。

### 4.5 API 契约

渲染主链路零变更：`createRenderJob` 的 `room_cameras`（room_id + eye_x_mm/eye_y_mm/target_x_mm/target_y_mm）结构、后端机位校验、FOV 自适应公式、额度规则均不变；前端微调校验与后端口径保持一致（现状已对齐，继续复用）。

唯一新增：运营端开关字段（见 4.6），复用既有配置机制，不涉及新业务表与新路由。

### 4.6 运营端切换开关（feature_flags）

复用后端既有 `AdminConfig` JSON 配置组机制（与 `consult_lead_enabled` 等同组），**无新表、无 Alembic 迁移、无新路由**：

| 层 | 变更 |
|---|---|
| `app/core/config.py` | `Settings` 新增 `render_space_plan_enabled: bool = False`（默认 3D 链路） |
| `app/core/runtime_config.py` | `MANAGED_CONFIG["feature_flags"]` 增加 `ManagedField("render_space_plan_enabled")` |
| `app/domains/admin/` | `AdminFeatureFlagsConfig` / `UpdateAdminFeatureFlagsConfigRequest` 增加同名字段；feature-flags GET/PATCH 处理（与现有字段同模式） |
| `app/domains/appconfig/` | `/api/v1/app-config` 响应增加 `render_space_plan_enabled`，小程序只读 |
| 管理端 `views/config/index.vue` | 功能开关分组增加「效果图平面选版」`el-switch`，文案注明"开启后 C 端效果图页使用 2D 平面选机位版本" |
| 小程序 | `getAppConfig()` 增加字段；新增 `services/page-variant.ts`：拉取 + `wx.Storage` 缓存（启动异步刷新、当次用缓存值，弱网回退 3D）；layout-confirm 跳转处按开关选择 `render-space` / `render-space-plan` |

开关生效口径：读取失败/未拉取到时一律回退 3D 链路（默认 False 与后端默认一致）；切换开关只影响新进入页面的路由，已进入页不中途切换。

## 5. 影响面

### 5.1 文件清单

**小程序**

| 文件 | 变更 |
|---|---|
| `apps/wechat-miniapp/miniprogram/pages/render-space-plan/`（新增） | 2D 平面版效果图页：机位层、resultEligible × viewMode、信息卡、无预设状态、灰度埋点 |
| `apps/wechat-miniapp/miniprogram/lib/render-space/index.ts`（新增） | 共享纯工具（cameraKeyOf/cameraFromSceneParams/sceneImageUrl/polygonAreaSqm 等），旧页改为 import |
| `apps/wechat-miniapp/miniprogram/pages/render-space/index.ts` | 最小调整：纯工具改为共享 import，逻辑不变 |
| `apps/wechat-miniapp/miniprogram/pages/layout-confirm/index.ts` | 跳转处按开关选择双轨路径 |
| `apps/wechat-miniapp/miniprogram/services/page-variant.ts`（新增） | 开关拉取 + 缓存 + 路径解析 |
| `apps/wechat-miniapp/miniprogram/services/api.ts` | `AppConfig` 增加 `render_space_plan_enabled` |
| `apps/wechat-miniapp/miniprogram/app.json` | 注册 `pages/render-space-plan/index` |
| `apps/wechat-miniapp/miniprogram/components/plan-viewer-2d/index.{ts,wxml,wxss}` | 新增 cameraMarkers/cameraInteraction properties 与 cameratap/cameradrag 事件、命中区与手势仲裁；不传时行为不变 |
| `apps/wechat-miniapp/miniprogram/lib/floorplan/plan-view.ts` | 新增导出 `toCameraOverlay()`（内部自建 mapper；扇形 = adaptiveFovDeg + 变半径采样裁剪） |
| `apps/wechat-miniapp/miniprogram/lib/floorplan/geometry.ts` | 新增导出 `rayPolygonIntersection()`（闭合边、共线、顶点规则见 3.3） |
| `apps/wechat-miniapp/miniprogram/lib/floorplan/camera-presets.ts`（或新文件） | 新增 `describeCameraPreset()` 机位语义文案生成 |
| `apps/wechat-miniapp/tests/` | 新增/补充：`rayPolygonIntersection`、`toCameraOverlay`、`resultEligible`、`describeCameraPreset` 单测 |

**后端**（复用既有配置组，无新表/迁移/路由）

| 文件 | 变更 |
|---|---|
| `apps/api/app/core/config.py` | `Settings.render_space_plan_enabled` |
| `apps/api/app/core/runtime_config.py` | `MANAGED_CONFIG["feature_flags"]` 增加字段 |
| `apps/api/app/domains/admin/schemas.py` / `router.py` | feature-flags GET/PATCH 增加字段 |
| `apps/api/app/domains/appconfig/schemas.py` / `router.py` | `/api/v1/app-config` 下发字段 |
| `apps/api/tests/api/test_admin_config_routes.py` / `test_app_config_routes.py` | 开关读写与默认回退用例 |

**管理端**

| 文件 | 变更 |
|---|---|
| `apps/admin-web/src/views/config/index.vue` | 功能开关分组增加「效果图平面选版」开关 |
| `packages/api-client/src/generated/*` | OpenAPI 导出 + 生成脚本更新（不手改） |

**旧页下线后（不在本期）**：`pages/render-space/` 删除、`structure-viewer-3d` 缩略图方法清理、`app.json` 注销旧路由。

**灰度埋点**：render-space 页面曝光、机位点选、渲染发起按钮点击、渲染发起成功，使用小程序自定义事件上报（`wx.reportEvent`，We 分析查看），用于渲染转化率计算（见 6）。不引入新的分析 SDK。

**上线前置条件**：`wx.reportEvent` 事件 ID 与字段需先在微信公众平台（We 分析-事件管理）配置后方可上报生效——实施任务中须先输出事件 ID 清单（`render_space_exposure` / `render_space_camera_tap` / `render_space_render_tap` / `render_space_render_success`）、字段定义（room_id、role、presetIndex、kind 等）与基础库兼容说明（低版本基础库不支持时静默跳过，不阻断主流程），后台配置完成前不上报。

### 5.2 不受影响

- floorplan-confirm、layout-confirm：机位层为可选，structure-viewer-3d 保留；layout-confirm 仅跳转处分叉；
- 渲染主链路后端 API、渲染 worker、额度体系：零变更（仅 feature_flags 配置组新增一个字段）；
- 旧 `render-space` 3D 页面：逻辑保留，仅纯工具改为共享 import。

### 5.3 依赖变化

无新增依赖。threejs-miniprogram 保留（布局页仍用）。

## 6. 风险与对策

| 风险 | 等级 | 对策 |
|---|---|---|
| 2D 平面无法准确预判透视画面，用户选错机位 | **中高** | 成功出图后换视角属新视角、会再扣 1 次额度，试错成本真实存在，不能仅靠文案化解：① 信息卡只写"主要朝向/预计包含"等倾向性措辞；② 扇形按 `adaptiveFovDeg` + 边界裁剪如实表达覆盖范围；③ 灰度观察并设回退阈值（见下）；④ 后续可评估后端低清预览图增强 |
| 机位语义文案生成不准（方位/主角判断） | 低 | 模板化确定性规则 + 单测覆盖典型房型；失败回退"机位 N · 推荐视角"；无门洞数据时省略方位前缀 |
| plan-viewer-2d 机位层影响既有页面 | 低 | cameraMarkers 默认空、cameraInteraction 默认 tap；floorplan-confirm/layout-confirm 回归验证 |
| 用户已习惯 3D 预览 | 低 | 静态草稿先行评审（已产出）；随灰度指标一并观察 |
| 微调手感（2D 拖朝向线）不如 3D 拖屏直观 | 低 | 实时连续跟随 + 松手 5° 吸附；88rpx 命中区；必要时后续加双指旋转 |
| 凹形房间扇形穿墙误导 | 低 | 变半径采样裁剪（3.3），覆盖范围如实呈现 |

**灰度指标与回退阈值**：

- **首次出图后换机位重渲染率**：从服务端 render-jobs 数据推导——同一用户、同一 `structure_snapshot_id`、同一 `structure_room_id` 下存在多条成功 job 且 `camera_params` 指纹不同的比例；无需新增埋点；
- **渲染转化率**：render-space 页面曝光 → `createRenderJob` 成功的漏斗，曝光/点击/成功事件由 5.1 的 `wx.reportEvent` 埋点提供（旧版 3D 页面需补同源事件或取上线前基线周数据）；
- **回退阈值**：新版上线后 2 周内，换机位重渲率相对基线上升 >20%，或渲染转化率相对基线下降 >10%，回退到 3D 版本；
- **灰度与回退方式**：采用**运营端开关**（4.6 的 `render_space_plan_enabled`）做全量切换与即时回退——关闭即回到 3D 链路，无需发版；灰度期结合微信平台灰度发布（按百分比放量新包）控制风险，两链路代码同包并存。埋点带 `page_version`（`plan` / `3d`）字段，换机位重渲率与渲染转化率可按链路分组对比。

## 7. 验证方案

### 7.1 自动化

- `npm run typecheck:wechat`、`npm run lint:wechat`；
- `npm --workspace apps/wechat-miniapp run test`：新增单测覆盖
  - `rayPolygonIntersection`（矩形/凹形、origin 在边上、共线边、穿顶点去重、无交点）；
  - `toCameraOverlay`（FOV 自适应取值 60°–86°、凹形房间扇形不穿墙、舞台坐标映射与 `toFurnitureOverlay` 同 mapper 一致性）；
  - `resultEligible` 派生（done+imageUrl、kind=default 直通、指纹相等/不等、微调后脱钩）；
  - `describeCameraPreset`（方位映射、门洞归属与"入户侧"启用条件、主角判断、扇形内家具截取、回退文案）；
- `npm --workspace apps/wechat-miniapp run validate:ui`（若 UI 契约脚本涉及 render-space 结构，同步更新）。

### 7.2 真机走查清单

- 进页首屏耗时对比（3D 初始化链移除后应明显变快）；
- 三空间切换 + 机位点选 + 扇形高亮正确；小房间扇形角度明显大于大房间（86° vs 60°）；
- 凹形房间扇形不穿墙；
- 朝向线拖动：连续跟随、松手 5° 吸附；房内合法生效、拖出房间回弹 + toast；
- **微调后点当前已选标记：不丢微调坐标；指纹不等时仍停留平面；回退预设点选其他标记才重置**；
- **微调出图后：平面可见"已出图"机位标记，点它或「查看效果图」回看结果；切空间往返后出图机位正确恢复**；
- 渲染全流程：扣费确认 → 渲染中 2D 平面遮罩 + 进度 → 完成落效果图 → 角标"机位 N / 自定义视角"正确；
- 无预设机位空间：平面无标记、信息卡"系统默认构图"、提交 `room_cameras: []`、恢复任务角标"默认构图"；
- 机位持久化：杀进程重进，微调机位恢复且非法陈旧机位回退预设；
- 弱网（开发者工具限速）：无家具模型加载等待，页面直接可操作；
- 埋点：We 分析可见 render-space 曝光、机位点选、渲染发起事件。

## 8. 落地步骤建议

1. **运营端开关链路**：后端 `feature_flags.render_space_plan_enabled`（config/runtime_config/admin/appconfig + 测试）→ OpenAPI 导出 + api-client 重新生成 → 管理端配置页开关 → 小程序 `getAppConfig` 字段与 `page-variant` 服务；
2. **共享工具抽取**：`lib/render-space/` 纯工具 + 旧页改 import（回归验证）；
3. **`geometry.ts` 射线求交 + plan-view.ts `toCameraOverlay()` + plan-viewer-2d 机位层**：properties/事件/命中仲裁 + 单测，既有页面回归；
4. **机位语义文案**：`describeCameraPreset()`（含门洞归属）+ 单测；
5. **`render-space-plan` 新页面**：接入机位层、resultEligible × viewMode、renderedCamera 三态身份、无预设状态、渲染编排、灰度埋点、layout-confirm 入口分叉；
6. **真机走查 + 静态草稿对照验收**；验收通过后按仓库基准流程更新 `docs/product/prototypes/final-ui/` 高保真设计稿（PNG 基准），草稿 HTML 保留在 `drafts/` 作过程稿，不迁入 final-ui（仓库约定静态 HTML 原型不再维护）；
7. **（后续）旧链路下线**：开关全量且指标达标后，删除 `pages/render-space/`、清理 `structure-viewer-3d` 缩略图方法、注销旧路由。

每步独立可验证，建议拆为独立任务级实施计划执行。

## 9. 附录

- 静态设计草稿（可交互，已同步自适应 FOV 与倾向性文案）：[docs/product/prototypes/drafts/render-space-no3d.html](../../product/prototypes/drafts/render-space-no3d.html)
- 机位预设算法与 FOV 自适应：`apps/wechat-miniapp/miniprogram/lib/floorplan/camera-presets.ts`
- 后端 FOV 同构实现：`apps/api/app/domains/rendering/perspective.py`
- 2D 平面组件与舞台映射：`apps/wechat-miniapp/miniprogram/components/plan-viewer-2d/`、`apps/wechat-miniapp/miniprogram/lib/floorplan/plan-view.ts`
- 渲染页状态机与业务逻辑现状：`apps/wechat-miniapp/miniprogram/pages/render-space/index.ts`
