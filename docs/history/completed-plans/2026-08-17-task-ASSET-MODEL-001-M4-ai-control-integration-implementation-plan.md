# M4：AI 控制链接入 ai_control / appearance_ref —— plans

- 任务编号：ASSET-MODEL-001 M4（接续 ASSET-ROOT-001 之后）
- 任务名称：把派生产物 `ai_control` / `appearance_ref` 真正接入 AI 渲染主链
- 关联规格：[设计模型自动派生优化设计 §10 / M4](../specs/2026-08-14-design-model-derivation-optimization-design.md)
- 本计划性质：plans（M4-1~M4-7 已落地）。
- 状态：M4-1~M4-7 已完成（M4-7 于 2026-08-19 微信实测后收口，新任务默认 v7）

---

## 0. 价值假设与成功度量（先回答「为什么接」）

### 0.1 价值假设

现状配方是**刻意设计**的：家具只以「类别轮廓」喂给模型，让 AI 自由生成好看的同类家具
（§2.2 详述）。接入 `ai_control` 真实几何后，产品语义发生根本变化——从「AI 想象一件
同类家具」变成「渲染图必须呈现绑定的真实商品」。

**这个变化只有在供应链场景下才有价值**：渲染图里的家具可购买、所见即所得。因此本计划的
目标不是「把已产出的产物接上线」的技术接线，而是：

> **商品保真**——输出图中的家具必须与绑定的真实商品在外观/造型上可辨认地一致。

若该假设不成立（平台不需要「渲染图=可购商品」），则 M4 的价值链不成立，应重新评估是否做。

### 0.2 成功度量（结果证据，而非过程证据）

「artifact 的 content_hash 出现在 AI 输入里」只是**过程证据**——hash 进了输入但模型无视它，
任务照样「达标」。因此验收分两层：

| 层 | 度量 | 性质 |
| --- | --- | --- |
| 过程 | `control_maps_sent` / input_hash 记录 `ai_control`/`appearance_ref` 的 content_hash | 必要，不满足 spec §10 红线则不得上线 |
| 结果 | 固定样本集上「输出图家具与绑定商品的一致率」（人工评审 + 可量化指标） | **M4 真正的退出标准** |

只有两层同时通过，才允许把 `ai_ready` 资产接入在线链，并允许 provenance 声称其参与生成。

---

## 1. 实现现状（以当前代码为准）

### 1.1 派生侧：两个 AI 产物已产出，但无下游消费

`design_assets/artifact_profiles.py` 定义、派生时不可变写入 `design_asset_artifacts`：

| purpose | 形态 | 关键约束 | readiness |
| --- | --- | --- | --- |
| `ai_control` | GLB 三维模型（无贴图，`max_texture_edge_px=0`） | ≤2MiB / ≤50k 三角面 | `ai_ready` |
| `appearance_ref` | webp 二维图（1–4 变体，固定相机中性背景） | ≤800KiB / ≤1536px | `ai_ready` |

- 唯一消费点是 `design_assets/operations.py::_readiness` 的
  `ai_ready = "ai_control" in purposes and "appearance_ref" in purposes`（仅就绪度统计）。
- 全仓库 `rendering/` 链路**没有任何一处引用**这两个 purpose → 纯「产出未接线」。

### 1.2 渲染链：AI 控制输入走另一条独立路径，与派生产物无关

渲染时 `rendering/control_bundle.py::build_control_bundle` **现场构建** `ControlBundle`
（落 `render-jobs/{id}/control-maps/*.png`），逐 job、按冻结相机生成，全是 **2D PNG**：

| role | 内容 | delivery |
| --- | --- | --- |
| `whitebox` | 房间建筑结构（墙/门/窗，不含家具） | `model_input` |
| `semantic` | 家具以**类别着色的平面轮廓**（`render_room_semantic`，喂家具布局） | `model_input` |
| `style_ref` | 风格参考图（见 1.3） | `model_input` |
| `instance` | 逐家具实例分割图（`render_instance_map`） | `quality_only`（不喂模型，仅质检对账） |

关键事实：当前配方刻意让 whitebox 只表达建筑、家具仅在 semantic 中以**类别轮廓**表达，
避免模型把代理几何照抄成成品家具。所有控制图在同一冻结相机参数下各渲染一次。

### 1.3 风格参考：来自风格模板库，不是 `appearance_ref`

`scenes/freezing.py` 在冻结时按 `style_template_id + room_family` 选一张已审核的**风格模板
参考图资产**，落成 `StyleReferenceSnapshotV1`（object_path/content_hash/宽高）；渲染时
`load_style_reference_input` 读它。与 `design_asset_artifacts` 的 `appearance_ref` 是
**两套来源**：前者=房间级风格模板，后者=单家具资产的派生外观图。

### 1.4 形态差异（接线的核心障碍）

| 维度 | 派生 `ai_control`/`appearance_ref` | 渲染链 control_maps/style_ref |
| --- | --- | --- |
| 形态 | GLB 模型 / webp 图 | 全是 PNG 2D 渲染图 |
| 粒度 | 单资产（一件家具） | 整场景/整房间（按相机投影） |
| 视角 | 资产规范视角 | 冻结用户相机透视投影 |
| 生成时机 | 派生时一次性 | 渲染时逐 job 现场构建 |

### 1.5 现状数据流

```mermaid
flowchart LR
    subgraph derive [派生链 M2]
        src[FBX/OBJ 源] --> artifacts[design_asset_artifacts]
        artifacts --> ai["ai_control GLB"]
        artifacts --> app["appearance_ref webp x1..4"]
    end
    subgraph render [AI 渲染链 现状]
        spec[冻结 SceneSpec + 相机] --> bundle[build_control_bundle]
        bundle --> wb[whitebox PNG 建筑]
        bundle --> sem[semantic PNG 家具类别轮廓]
        bundle --> sr[style_ref PNG 风格模板]
        bundle --> ins[instance PNG quality_only]
        wb --> aiRender[AI 主渲染]
        sem --> aiRender
        sr --> aiRender
    end
    ai -. 未接线 .-> bundle
    app -. 未接线 .-> sr
```

---

## 2. 设计出处与约束（spec §10 / M4）

spec 已明确设计意图，本计划据此落地，不另起争议：

- §4：「由服务端根据 `ai_control` 和冻结相机生成深度、法线、轮廓、实例及语义控制图」；
  「由多角度 `appearance_ref` 表达颜色、材质和造型，避免将大 GLB 直接作为图像模型输入」。
- §10：`ai_control` **不作为大文件直接提交图像模型**；服务端用冻结相机把它**确定性栅格化**
  为 depth/normal/silhouette/instance/semantic 控制图，再与 `appearance_ref`、风格参考、
  结构化 Prompt 一起进 AI 主渲染。
- §10 红线：**未实际消费 `ai_control` 前，`ai_ready` 仅作能力标识，不得在 provenance
  声称其已参与在线生成**（现状即如此，本计划两层验收通过后才允许改）。
- M4 退出条件：在线证据能证明具体 Artifact 真实参与控制图与 AI 输入 —— 本计划在 §0.2
  把它升级为「过程 + 结果」双层，避免只满足过程却达不到商品保真。

---

## 3. 差距分析（现状 vs M4 目标）

| 差距 | 现状 | M4 目标 | 阻塞点 |
| --- | --- | --- | --- |
| G1 GLB→投影控制图 | 无 GLB 栅格化器；控制图全是房间几何实时渲染 | 从 `ai_control` 生成家具级控制图 | 缺「GLB→冻结相机投影 PNG」渲染器 |
| G2 相机/坐标/遮挡同源 | 控制图按冻结相机渲染；`ai_control` 是资产规范视角 | 二者同相机、同世界坐标，且与现有 `RasterCanvas` 共享 z-buffer/房间外壳遮挡语义（墙挡家具） | 需把资产 canonical 帧变换到场景相机，并接入既有遮挡合成，否则新图家具穿墙可见 |
| G3 bundle 契约 | `control-bundle-v2` / `control-renderer-v5` fail-closed，不识别新 role | 新增/演进 role | 需升 schema + 能力矩阵 |
| G4 供应商角色 | `ali_multimodal` roles 仅 `whitebox/semantic/style_ref` | depth/normal/silhouette/instance 入包 | 协议能力矩阵不识别，且供应商是否吃这些角色待验证 |
| G5 appearance_ref 语义 | style_ref=房间风格模板；appearance_ref=家具外观 | 家具级外观约束 | 供应商无「家具级外观」角色；多图顺序/语义待实测 |

---

## 4. 供应商能力结论（调研已定）

`integrations/ai_render/capabilities.py` 唯一在线协议 `ali_multimodal`：

- `max_control_images=9`、`supports_multi_image=True`（多图顺序输入，历史已实测 ✅）
- `supports_bbox_edit=True`（bbox 引导重绘，非冻结保护区）
- `roles = {whitebox, semantic, style_ref}` —— **协议级**没有 depth/normal/instance-as-model-input、
  也没有「家具外观」角色
- `supports_mask_edit=False`、`supports_seed=False`

**精度修正（相对 v1）**：全局词表 `CONTROL_MAP_ROLES` **已含** `depth`、`instance`；
`control_bundle.py` **已定义** `ROLE_DEPTH`（第 61 行）与 `DELIVERY_ARCHIVE_ONLY`（第 68 行）。
真正缺的只有两点：
1. `normal`、`silhouette` 两个 role 尚未进入全局词表；
2. `ali_multimodal` 的**协议级** `roles` 未声明 `depth/instance`（preflight 会 fail-closed）。

**含义**：
- `ai_control` 若想产出 depth/normal，`normal` 需先入全局词表，`ali_multimodal.roles` 需扩，
  且要实测确认模型真吃这些控制信号（方式见 §5 末注，微信开发者工具端到端实测）。
- `appearance_ref` 只能以**额外 `model_input` 图**身份进入多图 messages（顺序语义），或借助
  bbox 引导定位到具体家具区域；**没有现成的「单家具外观约束」协议语义**，效果须实测收口。

---

## 5. 候选接线路径（用户已选「并列两路径，实施前再定」）

> **重要修正（相对 v1）**：v1 推荐「A + A1 最小闭环」并低估了 A 的成本。澄清如下——
> **A 若只把 `ai_control` 增强到 quality_only 的 instance 图，不满足 M4 退出条件**（§0.2
> 要求参与 AI 输入）。A 若要达标，必须把 instance 升为 `model_input`，而这同样要扩
> `ali_multimodal` 协议 roles + 实测验证（见 §5 末注），成本并不比 B 低一个量级。因此：

### 路径 A：`ai_control` 增强 instance 图（前置步骤，非完整 M4）

- 不改 whitebox/semantic 主结构；新增一步把 `ai_control` 栅格化为**更精确的 instance 图**
  （替代/增强现有 `render_instance_map` 的代理盒）。
- **若停在 `quality_only`**：只是把 instance 质检从代理盒升级为真几何，**不构成 AI 输入，
  不满足 M4 退出条件**，仅作为路径 B 的前置/过渡。
- **若升为 `model_input`**：需扩 `ali_multimodal.roles`（加 `instance`）+ 实测验证模型是否消费
  instance 控制图。此时成本 ≈ 路径 B 的协议扩展部分。
- 定位：**质检增强**可独立先做；**作为 M4 达标路径则需协议扩展**，不能只算「侵入小」。

### 路径 B：GLB→相机投影栅格化器，`ai_control` 驱动语义/实例（贴合 spec §10）

- 新增 `rendering/` 下的 GLB 栅格化器：读 `ai_control`，按冻结相机 + 场景布局的世界变换，
  投影成 depth/normal/silhouette/instance/semantic PNG。
- 优点：完整对齐 spec §10，家具轮廓/遮挡来自真实几何而非代理盒，精度上限高；**是商品保真
  （§0.1）的正解**——真实几何进模型输入，输出才可能呈现绑定商品。
- 缺点：要新建 GLB 软件渲染/光栅化能力（或引入渲染依赖）；供应商是否吃 depth/normal 角色
  仍是未知数（G4）。

### A/B 裁决依据（挂到 §0.1 价值假设）—— 定案：路径 B 分两阶段

- 若目标是**质检增强**（instance 更准）→ 路径 A 的 quality_only 版即可，但那不是 M4。
- 若目标是**商品保真**（§0.1，M4 本意）→ 必须让真实几何进 `model_input`，A 升 model_input
  与 B 在「协议扩展 + 实测验证」上成本相当，B 还多出一套全量控制图能力。
- **共有前置（A/B 都绕不开）**：D1 资产身份穿透、D2 冻结钉定 + schema v3、D3 appearance_ref
  混合投递、**GLB 栅格化器**、微信开发者工具实测（协议扩展在 B1 替换方案下推迟到 B2，
  见下方定案）。
- **成本事实**：后端现状**无任何 GLB 解析/光栅化依赖**（无 trimesh/pygltflib/pyrender/numpy，
  仅 Pillow），A 与 B 都需新建 GLB 栅格化器——A 省不下这个最大头，只省「多产出几种图 +
  多实测几项」；而实测已统一改为微信开发者工具端到端验证，A/B 实测成本差被抹平。
- **定案**：**路径 B，分两阶段落地**以控制风险——
- **阶段 B1（形态定案：替换，即「semantic 接真几何」取正）**：`ai_control` 真实几何按语义
  色实体填充（类别=颜色，复用现有语义色板），**直接替换现有 semantic 图的家具 footprint 层**
  ——不新增第二张语义色图。理由：若另发一张新图，模型会同时收到 footprint 版与真实几何版
  两张语义色图，同一家具形状互相矛盾，控制信号冲突。机器对账用的 24-bit ID 色 instance 图
  **保留原样**（`quality_only`，一图不背两职责）。
- **B1 替换方案的重要推论——无需协议扩展**：B1 产物 role 仍是 `semantic`（`ali_multimodal`
  协议**已支持**），preflight 天然放行；`ali_multimodal.roles` 扩展**推迟到 B2**
  （depth/normal/silhouette 才需要）。B1 的契约改动收敛为升 `CONTROL_RENDERER_VERSION`
  （家具渲染方式变更）。B1 成本进一步下降，核心验证项聚焦为
  「GLB 栅格化器 + 模型对真实几何 semantic 的反应」。
- **阶段 B2**：再扩 depth/normal/silhouette 等全量控制图（此时才扩词表与协议 roles），
  按需引入 A2 bbox。

> **实测方式（用户已定）**：本计划涉及的供应商能力验证（depth/normal 是否被模型消费、
> appearance_ref 混合投递效果）**不做独立人工 spike**，统一在开发完成后于**微信开发者工具**
> 中端到端实测收口。

> **semantic 是否接真几何——已随 B1 形态定案取正**：现状刻意「不给模型真实家具轮廓」是
> 「AI 自由想象家具」时代的配方；商品保真目标（§0.1）下，真实轮廓正是让模型贴合真实商品
> 的手段。B1 即 semantic 家具层从 footprint 切换为真实几何投影（无 `ai_control` 的实例按
> D4 回退为 footprint 混绘）。

---

## 6. M4-0 决策门：定案结果（D1/D2/D3/D5/B1 形态=替换/路径 已定）

> 以下决策项已经定案（见各节「定案」标注）。B1 形态定案为**替换**（semantic 家具层接真几何，
> 不新增语义色图，详见 §5）。剩余未定：D4 混合降级的具体 provenance 结构、A2 bbox 的 B2
> 细节，在落地阶段按本节口径展开。

### 决策 D1：资产身份穿透 + 绑定来源 —— 定案：builder.py 穿透；绑定来源以 D5 客户端引用为准

- **事实（相对 v2 修正）**：冻结 `FurnitureInstance`（`scenes/schemas.py`）虽有 `asset_id` /
  `resolution_status` 字段，但 `scenes/builder.py` 构建实例时**硬编码**
  `asset_id=None, resolution_status=UNRESOLVED`，且全仓库没有任何代码把它置为
  `RESOLVED`——这是**只有 schema、没有生产者的死字段**。今天所有冻结场景的家具实例
  100% 是 `unresolved`。仅修 `pipeline.py::_layout_from_spec` 只会把 `None` 穿透过去。
- **定案（与 D5 收敛为同一机制）**：资产身份穿透的落点在 `scenes/builder.py`（构建实例时写入
  真实 `asset_id`）；但**绑定来源不是 builder 重新跑 `resolve_slot_binding`**，而是 **D5 定案的
  「客户端携带的所见绑定引用」**——builder 接收该引用并写入 spec（详见 D5）。由此 D1 与 D5 是
  同一机制的两半：D5 定「绑定从哪来」，D1 定「写进哪、怎么穿透到渲染域」。
- **落地三段**：
  1. **绑定来源**：冻结时取客户端提交的所见绑定引用（D5），slot 无法匹配时增量 re-resolve
     （回退规则见 D5）；
  2. **写入 spec**：`builder.py` 把 `asset_id` / `resolution_status` 落真实值（与 D2 的 artifact
     快照钉定同步做）；
  3. **穿透到渲染域**：`FurnitureItem` 增加 `asset_id` / 绑定引用，`_layout_from_spec` 不再丢弃。
- 影响面：`scenes/builder.py`（穿透落点）、`scenes/freezing.py`（接收客户端引用）、
  `scene_compiler/assets.py`（增量 re-resolve 复用 `resolve_slot_binding`）、
  `furniture_layout.py`、`pipeline.py::_layout_from_spec`。

### 决策 D2：冻结时钉定 artifact 内容 —— 定案：干净切到 schema v3（不留 v2 兼容窗口）

- **问题**：`asset_id` ≠ 内容钉定。资产在冻结与渲染之间可被重新派生（`profile_hash` 变化、
  新任务产出新 artifact），同一冻结场景两次渲染会吃到不同字节——**违反「冻结即确定」根基**。
- **先例**：`style_ref` 在冻结时落 `StyleReferenceSnapshotV1`（object_path + content_hash +
  尺寸）。`ai_control`/`appearance_ref` **走同一模式**，freeze 时按 artifact `content_hash` 钉定。
- **定案**：系统未上线、不考虑历史数据，**`SceneSpecV2` schema 干净升级到 v3**，
  `SUPPORTED_*` 只收 v3，**不保留 v2 兼容窗口**。
- **影响范围（如实表述）**：冻结发生在 job 提交时，每个新 job 天然新冻结，故新链路不受影响；
  真正受影响的是**旧 job 的重放/execute 候选链路**——`_candidate_replay_context` 读取旧 frozen
  spec，v3-only 后旧 spec 直接 fail-closed 失效（旧 job 无法再被重放为新渲染，须以新 job 重新
  提交冻结）。系统未上线，可接受。
- **波及解耦预览链路**：预览快照同样经 `SceneSpecSnapshotService` 构建/校验，
  `scenes/preview_contract.py` 构建 `FrozenInputContractV2`——schema 干净切 v3 后，
  预览快照构建与场景编译读取需一并升级，不可遗漏。
- 影响面：`scenes/freezing.py`、`scenes/schemas_v2.py`（新增 artifact 快照结构）、
  `scenes/preview_contract.py` 与场景编译快照读取链路。

### 决策 D3：9 图预算下 appearance_ref 的选择策略 —— 定案：混合

- **问题**：`max_control_images=9`；基础 `model_input` 为 3 张（whitebox/semantic/style_ref；
  **B1 采用替换方案不新增图，基础图数不变**），剩 6 槽；每件家具 `appearance_ref` 有 1–4 张，
  一个客厅常见 8–15 件家具——**必然超额**。B2 若把 depth/normal/silhouette 并入 model_input，
  槽位需重新分配。
- **效果权衡**：家具级外观约束无协议语义，效果上限取决于「模型能否把参考图明确关联到具体
  家具」。逐张投单件最清晰但槽位消耗快；contact sheet 覆盖广但单件保真弱。
- **定案**：**混合**——主推家具（按画面占比/类别权重选 top-K）逐张直投以保关键件保真，
  次要家具拼 contact sheet 以保覆盖。接受 Prompt 与选择逻辑最复杂为代价，换取整体渲染效果
  最好。
- **contact sheet 工程要求**：contact sheet 是合成图，须**确定性拼版 + recipe 版本化**（类比
  `style-reference-recipe-v2`）才能进 bundle_hash 口径；webp→供应商输入格式的转换也纳入同一
  recipe，保证可复现。
- **A1/A2 定案**：以 **A1（多图顺序 + Prompt 点名）为主**；**A2 的 bbox 引导留作 B2 增强**——
  B1 不引入 bbox，先靠顺序语义 + Prompt，效果不足时在 B2 再评估 bbox 引导定位。
- 影响面：`prompt.py`（主推件点名 + sheet 说明）、`control_bundle.py`（投递子集、contact sheet
  recipe、重算 hash）。

### 决策 D4：混合就绪度的逐实例降级语义 —— 待定（落地阶段细化 provenance 结构）

- **问题**：一个场景必然混着 `resolution_status=unresolved` 的实例、已绑定但无 `ai_control`
  的资产、`ai_ready` 完整的资产。且按 D1 的事实，现状**全员 unresolved**——逐实例降级不是
  边角情况，而是接线初期的常态。
- **方向已定、结构待定**：栅格化时逐实例回退（真实几何 / 代理盒**混绘**）；provenance 必须能
  区分「这张控制图里哪些家具来自真实 artifact」——否则踩 spec §10 红线。具体的 provenance
  数据结构在 M4-2/M4-5 落地时细化。
- 影响面：栅格化器、`control_maps_sent`/provenance 结构。

### 决策 D5：预览所见 vs 冻结所钉的绑定一致性 —— 定案：客户端携带所见绑定引用

- **问题**：小程序预览里用户看到的家具来自**编译时**的 `resolve_slot_binding`（可变——这正是
  P5 缓存漂移修复存在的原因）。冻结若重跑解析或拷贝机制不当，会有「预览看 X、渲染钉 Y」的
  不一致窗口，在源头破坏商品保真（§0.1）。
- **「拷贝预览 manifest」为何不闭环（v5 缺陷，本轮重开）**：原设想「拷贝用户预览时那份
  `CompiledSceneArtifact` 的 binding」在现有机制下**拷不到用户所见**——
  - **不可寻址**：解耦预览 `ensure_room_preview_artifact` 用**占位相机**建独立预览快照，manifest
    挂在该快照下；而冻结（job 提交时）新建的是**带用户相机的另一个快照**，snapshot_id 不同、
    缓存键 `(tenant, snapshot, kind, compiler_version)` 对不上。且小程序布局界面的家具可能来自
    layout 接口 `_resolve_layout_asset_bindings`——**实时解析、根本不落库**，无 manifest 可拷。
  - **易失**：即便找到编译行，P5 漂移机制会主动 `delete` 旧行（`scene_compiler/service.py`），
    预览与提交渲染之间任何重编译都会替换它，冻结时拷到的是**重编译后的新绑定**，漂移原样回归。
- **定案**：**客户端提交渲染 job 时显式携带所见绑定引用**（逐 slot `asset_id` 列表，或
  `asset_bindings_hash` + 逐 slot 明细），服务端校验后钉定。这是唯一不引入新易失性、真正闭环
  「所见即所得」的方案；该引用字段也为 D3 主推家具选择提供了天然扩展载体（未来可支持用户
  指定主推件，现阶段仍按 top-K 自动选）。
- **契约影响**：属 **API 契约变更**（job 提交请求体新增绑定引用字段），牵动
  `@tonycc/api-client`（已因 ASSET-ROOT-001 升 0.3.0，增量可控）与小程序仓库 `wangjia-sh-app`
  联调。
- **layout override 回退规则**：用户预览后改了布局（layout override）再提交渲染时，旧 manifest
  的 slot 集合与冻结布局可能对不上——**slot 无法匹配客户端引用时，对该 slot 增量 re-resolve**
  （复用 `resolve_slot_binding`），并在 provenance 标注该 slot 为「非用户所见、服务端补解析」。
- 影响面：渲染 job 提交 API（请求体契约）、`scenes/freezing.py`（校验+钉定）、
  `scenes/builder.py`（穿透）、`scene_compiler/assets.py`（增量 re-resolve）、
  `packages/api-client`、`wangjia-sh-app` 小程序仓库。

---

## 7. 分阶段任务拆解（落地时执行，本次不做）

> 以下为落地阶段建议，**本计划不含代码改动**；每阶段均须先更新对应任务级计划再动手。
> **M4-0 是硬前置**。

- **M4-0 决策门（已全部定案）**：D1=builder.py 穿透、绑定来源以 D5 客户端引用为准；D2=干净切
  schema v3（无 v2 窗口）；D3=混合（主推逐张 + 次要 contact sheet，A1 为主、bbox 留 B2）；
  D5=客户端提交渲染 job 时携带所见绑定引用；**B1 形态=替换**（semantic 家具层接真几何，
  role 不变、无需协议扩展，ID 色 instance 图保留 quality_only）；
  **路径=路径 B 分两阶段**（B1=semantic 真几何化，B2=扩 depth/normal/silhouette）。
  **剩余未定**：D4 provenance 具体结构、A2 bbox 的 B2 细节，落地阶段细化。
- **M4-1 绑定引用契约 + 冻结钉定 + 穿透**：渲染 job 提交 API 新增所见绑定引用字段（D5，契约
  变更 → api-client + 小程序联调）；freezing 校验引用并钉定；builder 穿透落 `FurnitureInstance
  .asset_id`（slot 不匹配时增量 re-resolve）；`SceneSpecV2` 增 artifact 快照（content_hash 钉定）
  并升 v3（D2）；`FurnitureItem` 带 `asset_id`。
  - 任务级plans：[M4-1 绑定引用契约+冻结钉定+穿透](./2026-08-17-task-ASSET-MODEL-001-M4-1-binding-freeze-contract-implementation-plan.md)（已完成 2026-08-17）
  - 状态：已完成（api-client 0.4.0；小程序跨仓联调为独立后续任务）
- **M4-2 GLB 栅格化器（阶段 B1）**：新建 GLB→相机投影栅格化器（需引入 GLB 解析/光栅化依赖，
  现状仅 Pillow），`ai_control` + 冻结相机 → 真实几何语义色实体填充，**替换 semantic 图家具
  footprint 层**；须与现有 `RasterCanvas` 共享 z-buffer/房间外壳遮挡语义（G2）；含逐实例混绘
  （无 `ai_control` 的实例回退 footprint，D4）。ID 色 instance 图保留原样（quality_only）。
  - 任务级plans：[M4-2 GLB 栅格化器（阶段 B1）](./2026-08-17-task-ASSET-MODEL-001-M4-2-glb-rasterizer-implementation-plan.md)（已完成 2026-08-17）
  - 状态：已完成（自解析 GLB + numpy 顶点变换，投影/填充复用 `_raster_triangle` 保 G2 同源；
    `_draw_furniture` 逐实例混绘；pipeline 按 `furniture_artifacts` content_hash 装载 ai_control；
    rendering 689 + scenes/design_assets 130 测试通过，ruff 全过）
- **M4-3 bundle 契约（阶段 B1）**：role/词表不变（B1 替换方案无需扩协议），升
  `CONTROL_RENDERER_VERSION`（家具渲染方式变更）。**开发内自测**：M4-3 后可用一张手工
  构造的真几何语义色图直调供应商 API 做廉价验证（非独立人工 spike），确认模型反应后再推进。
  - 任务级plans：[M4-3 bundle 契约（阶段 B1）](./2026-08-17-task-ASSET-MODEL-001-M4-3-bundle-contract-implementation-plan.md)（已完成 2026-08-17）
  - 状态：已完成（control-renderer-v6 实现保留。**M4-5 在线闸（2026-08-19）**：
    未完成真实样本一致率与微信实测前，新任务默认冻结 **control-renderer-v5**（footprint）；
    运行时同时支持 v5/v6，主链与 A2 按冻结版本选择配方。打开
    `AI_INTERIOR_CONTROL_RENDERER_V6_ENABLED` 后才冻结 v6。**此前修正**：派生脚本已把
    scale+offset 烘焙进 ai_control.glb（export_apply=True），渲染侧再乘
    source_to_canonical 属重复归一化，已**删除** `ArtifactRefSnapshotV1.source_to_canonical_matrix`
    字段及整条冻结/消费链；GLB 单位与坐标轴对齐问题一并修复。另 ControlMapAsset 引入
    唯一 `map_id` 解决同 role 多 appearance_ref 覆盖/Q0 折叠，`CONTROL_BUNDLE_SCHEMA_VERSION`
    已升 **control-bundle-v3**，`FrozenInputContractV2` 同步。全量测试通过，ruff 全过）
- **M4-4 appearance_ref 投递**：按混合策略（D3，A1 为主）进 bundle，contact sheet 走确定性拼版
  + recipe 版本化，Prompt 声明主推件 + sheet 语义。
  - 任务级plans：[M4-4 appearance_ref 投递（阶段 B1）](./2026-08-17-task-ASSET-MODEL-001-M4-4-appearance-ref-delivery-implementation-plan.md)（已完成 2026-08-17）
  - 状态：已完成（新增 appearance_ref role + capabilities；主推 top-3 逐张直投 + 次要 contact
    sheet 固定网格拼版 + recipe 版本化；prompt 显式图序点名；槽位 ≤9 fail-closed；rendering 702
    + scenes 77 测试通过，ruff 全过）
- **M4-5 provenance + 评测 + 实测**：`control_maps_sent`/input_hash 记录 content_hash 并区分真实
  几何来源（D4）；固定样本集输出侧一致率评测（§0.2 结果层）；微信开发者工具端到端实测 B1 效果，
  通过后放开在线链。
  - 任务级plans：[M4-5 provenance+评测+实测](./2026-08-17-task-ASSET-MODEL-001-M4-5-provenance-eval-implementation-plan.md)
  - 状态：已完成（2026-08-19。微信开发者工具整链渲染「基本符合预期」；新任务默认冻结
    control-renderer-v6。`control_renderer_v6_enabled=false` 可回退 v5。固定集 CSV
    `fidelity_rate` 未另填，以本次端到端人工判定为结果层依据）
- **M4-6 资产绑定不可变 token（fail-closed）**：预览/布局签发 `binding_token`，提交时重算校验。
  - 任务级plans：[M4-6 binding token fail-closed](./2026-08-18-task-ASSET-MODEL-001-M4-6-binding-token-fail-closed-implementation-plan.md)
  - 状态：已完成 2026-08-18
- **M4-7 全量控制图（阶段 B2）**：扩 `normal`/`silhouette` 入词表 + `ali_multimodal.roles`
  （含 `depth`；协议扩展集中在此阶段），栅格化器产出 depth/normal/silhouette；9 图槽位重新
  分配（D3）；按需引入 A2 bbox 引导；微信开发者工具实测后并入 model_input。
  - 任务级plans：[M4-7 全量控制图（阶段 B2）](./2026-08-19-task-ASSET-MODEL-001-M4-7-full-control-maps-implementation-plan.md)
  - 状态：已完成（2026-08-19。微信开发者工具任务 `0f6bf626-bb4a-4f4c-88ba-f15cbbffe650`
    冻 `control-renderer-v7`，`control_maps_sent` 含 depth/normal/silhouette；用户确认效果可接受。
    新任务默认冻结 control-renderer-v7。`control_renderer_v7_enabled=false` 可回退 v6；
    再关 v6 回退 v5）

---

## 8. 影响面（落地时触及的文件）

- 新增：`apps/../development/api-integration/app/domains/rendering/glb_rasterizer.py`（GLB→PNG 投影，语义色实体填充，
  与 `RasterCanvas` 共享 z-buffer/遮挡）
- 修改：渲染 job 提交 API 路由/schema（新增所见绑定引用字段，D5，**契约变更**）
- 修改：`apps/../development/api-integration/app/domains/scenes/builder.py`（资产身份穿透落点，D1/D5）
- 修改：`apps/../development/api-integration/app/domains/scenes/freezing.py`（校验客户端引用 + 钉定 content_hash，D2/D5）
- 修改：`apps/../development/api-integration/app/domains/scene_compiler/assets.py`（slot 不匹配时增量 re-resolve 复用
  `resolve_slot_binding`，D1/D5）
- 修改：`apps/../development/api-integration/app/domains/scene_compiler/service.py`（D5 引用校验/绑定来源口径）
- 修改：`apps/../development/api-integration/app/domains/rendering/furniture_layout.py`（`FurnitureItem` 增资产身份，D1）
- 修改：`apps/../development/api-integration/app/domains/rendering/pipeline.py`（`_layout_from_spec` 穿透 asset_id、投递、provenance）
- 修改：`apps/../development/api-integration/app/domains/rendering/control_bundle.py`（新 role、bundle 组装、schema 版本、
  9 图投递子集、contact sheet recipe、重算 hash）
- 修改：`apps/../development/api-integration/app/domains/rendering/prompt.py`（参考图语义声明，D3）
- 修改：`apps/../development/api-integration/app/domains/scenes/schemas_v2.py`（artifact 快照结构，D2）
- 修改：`apps/../development/api-integration/app/domains/scenes/preview_contract.py` 及场景编译快照读取链路（schema v3
  切换波及，D2）
- 修改：`apps/../development/api-integration/app/domains/rendering/semantic_map.py`（家具层 footprint → 真几何投影，
  B1 替换方案，**确认改动**）
- 修改（仅 B2）：`apps/../development/api-integration/app/integrations/ai_render/capabilities.py`（协议 roles，G4；
  B1 无需改动）
- 契约联动：`packages/api-client`（生成类型 + 版本）、小程序仓库 `wangjia-sh-app`（提交渲染时
  携带所见绑定引用，D5）
- 测试：`tests/domains/rendering/`、`tests/domains/design_assets/`、端到端回放用例

---

## 9. 验证方式（落地阶段）

- `cd apps/api && uv run pytest`（重点 rendering/design_assets）
- `cd apps/api && uv run ruff check .`
- 固定样本集端到端回放：派生 → 编译 → 渲染，断言 `control_maps_sent` 含 `ai_control`/
  `appearance_ref` 的 content_hash（过程层）。
- **结果层（M4 真退出标准，§0.2）**：固定样本集上输出图家具与绑定商品的一致率评测。
- **端到端实测（替代人工 spike，用户已定）**：开发完成后在**微信开发者工具**中实测 depth/normal
  （若走路径 B）与 appearance_ref 混合投递（D3）的真实渲染效果。

---

## 10. 风险与开放问题

| 风险/问题 | 说明 | 缓解 |
| --- | --- | --- |
| GLB 软件光栅化依赖 | 路径 B 需渲染能力，可能引入重型依赖 | 路径 A 先用现成代理投影；B 前评估依赖体积 |
| **运行时性能预算** | 现状光栅对象是代理盒（每件约 12 三角面），纯 Python 逐三角填充；`ai_control` 上限 5 万三角面 × N 件，同一软光栅在 worker 可能从毫秒级涨到分钟级 | numpy 向量化 / 降采样 / 面数预算再压缩；定义渲染超时与降级阈值 |
| 供应商不吃 depth/normal | G4：协议无此 role，模型可能忽略（仅 B2） | 开发完成后在微信开发者工具实测，不通过则只保留 semantic；**协议扩展集中在 B2，B1 零协议改动** |
| **B1 核心假设无前置验证** | 「模型对真几何 semantic 的反应」在 M4-1～M4-3 建完后才第一次验证；但 B1 替换方案下 role 仍是协议已支持的 `semantic`，风险已比新增 role 显著降低 | 尊重「不做独立人工 spike」；M4-3 后允许用一张手工构造的真几何语义色图直调供应商 API 做**开发内廉价自测**（非独立 spike），尽早暴露 |
| 真几何 semantic 效果回退 | 替换 footprint 后若模型输出变差（如照抄无贴图几何的生硬感），主渲染质量受损 | 固定样本集前后对比（§0.2 结果层）；保留 renderer version 切换开关，可回退旧 footprint 配方 |
| appearance_ref 语义漂移 | 家具级外观约束无协议语义 | 质量闸前后比较 + A1 顺序语义 + Prompt 点名；不达标不上线；A2 bbox 留 B2 |
| 冻结契约版本迁移 | v3-only 后旧 job 重放/execute 候选链路（`_candidate_replay_context`）fail-closed | **已定案 D2**：系统未上线、不考虑历史数据；新 job 天然新冻结不受影响 |
| 预览-渲染绑定漂移 | 冻结重新解析/拷贝机制不当导致与预览所见不一致 | **已定案 D5**：客户端携带所见绑定引用，服务端校验钉定，真正闭环 |
| **开放问题** | D4 provenance 具体结构、A2 bbox 的 B2 细节 | 落地阶段细化；M4-0（D1/D2/D3/D5 载体/B1 形态/路径 B 分两阶段）已收敛 |

---

## 11. 本次交付边界

本计划为**纯方案/调研文档**：已列价值假设与成功度量、实现现状、设计出处、差距、供应商能力
结论、候选路径与裁决、M4-0 全部定案（D1 穿透 / D2 干净切 v3 / D3 混合 + A1 主 + contact sheet
recipe / D5 客户端携带所见绑定引用 / **B1 形态=替换**（semantic 家具层接真几何、零协议改动）/
路径 B 分两阶段）、落地阶段拆解与影响面；**不含任何代码改动**。M4-0 已收敛，实施时按 §7 阶段
（B1→B2）另行创建任务级计划并逐阶段验证；仅 D4 provenance 具体结构与 A2 bbox 的 B2 细节在
对应阶段细化。

---

## 附：v2 相对 v1 的修订记录

1. 新增 §0「价值假设与成功度量」：明确商品保真目标，验收升级为「过程 + 结果」双层。
2. 修正 §5：路径 A 标明「quality_only 版不满足 M4 退出条件」，升 model_input 则需协议扩展 +
   spike，成本重估；A/B 裁决依据挂到价值假设。
3. 新增 §6「M4-0 决策门」：把资产身份穿透（D1）、冻结钉定 schema + 版本窗口（D2）、9 图
   选择策略（D3）、混合就绪度降级（D4）列为前置定案项；§8 影响面补齐 `freezing.py`/
   `schemas_v2.py`/`furniture_layout.py`/`pipeline.py` 与契约版本窗口。
4. §10 增加运行时性能预算风险（numpy 向量化 / 降采样 / 面数再压缩 / 超时降级）。
5. 精度修正：`CONTROL_MAP_ROLES` 已含 `depth`/`instance`，`control_bundle.py` 已定义
   `ROLE_DEPTH`/`DELIVERY_ARCHIVE_ONLY`；真正缺的仅 `normal/silhouette` 入词表 +
   `ali_multimodal` 协议级 roles。
6. `semantic_map.py` 改为「视 M4-0 定案才改」，不再预置。

## 附：v3 相对 v2 的修订记录

1. **D1 事实修正与范围扩大**：`FurnitureInstance.asset_id` 是死字段（`builder.py` 硬编码
   `None`/`UNRESOLVED`，全仓库无生产者），D1 从「穿透」扩为「冻结时绑定解析（复用
   `resolve_slot_binding`）→ 写入 spec → 穿透渲染域」三段。
2. **新增 D5「预览-冻结绑定一致性」**：冻结重新解析 vs 拷贝预览 manifest 绑定二选一，
   后者更贴合 §0.1 所见即所得。
3. D4 补充「现状全员 unresolved，逐实例降级是接线初期常态」。
4. §7 M4-0/M4-1、§8 影响面（补 `scenes/builder.py`、`scene_compiler/assets.py`）、
   §10 风险表同步更新。

## 附：v4 相对 v3 的修订记录（M4-0 定案）

1. **D1 定案**：绑定解析调用点放 `builder.py`（构建实例时即解析，spec 天生带真实 asset_id）。
2. **D2 定案**：不考虑历史数据，`SceneSpecV2` 干净切到 v3、不留 v2 兼容窗口，存量场景渲染前
   重冻结。
3. **D3 定案**：appearance_ref 采用**混合**投递（主推家具逐张 + 次要拼 contact sheet），整体
   渲染效果最好，接受 Prompt/选择逻辑最复杂。
4. **D5 定案**：冻结时**拷贝预览 manifest 绑定**（复用已编译 `CompiledSceneArtifact` 的
   binding），所见即所得；D1 的解析口径随之以预览 manifest 为准。
5. §6 决策门改为「定案结果」，§7 M4-0/M4-1、§10 风险表同步；剩余未定收敛为 A/B 路径、
   A1/A2 细节、D4 provenance 结构。
6. **实测方式变更**：所有供应商能力验证（depth/normal 是否被消费、appearance_ref 混合投递
   效果）不再做独立人工 spike，统一改为开发完成后在**微信开发者工具**中端到端实测
   （§4/§5/§7/§9/§10 同步）。

## 附：v5 相对 v4 的修订记录（A/B 定案）

1. **路径定案：路径 B 分两阶段**。依据 §0.1 商品保真目标，B 上限更高；且 A 省不下「GLB
   栅格化器 + 协议扩展」两个最大头（后端现状无任何 GLB 依赖，仅 Pillow），实测又统一改为
   微信开发者工具端到端验证，A/B 成本差被抹平。阶段 B1=instance 进 model_input（验证栅格化器
   + 协议），阶段 B2=扩 depth/normal/silhouette。
2. §7 任务拆解补阶段 B2 全量控制图，M4-2/M4-3/M4-5 标注 B1 口径。
   （后续编号：B2 现为 M4-7；M4-6 留给 binding token fail-closed。）
3. §10 风险表 depth/normal 缓解补「B1 先验证 instance 降风险」；开放问题收敛为仅 D4 provenance
   结构。
4. §11 交付边界同步「M4-0 全部定案」。

## 附：v6 相对 v5 的修订记录（复审修复：D5 重开 + B1 形态 + 文字收敛）

1. **D5 重开并改定案（本轮最大缺陷）**：v5「拷贝预览 manifest 绑定」不闭环——预览走占位相机
   独立快照、缓存键对不上（不可寻址），且 P5 漂移机制会删编译行（易失），layout 接口实时解析
   不落库（无 manifest 可拷）。改定为**客户端提交渲染 job 时显式携带所见绑定引用**（逐 slot
   asset_id / asset_bindings_hash），服务端校验钉定——唯一不引入新易失性的闭环方案；属 API
   契约变更，牵动 api-client + 小程序仓库。补 layout override 回退：slot 不匹配时增量 re-resolve。
2. **D1 与 D5 收敛为同一机制**：D1 不再写「builder 重新跑 resolve_slot_binding」，改为「D5 定
   绑定来源（客户端引用）、D1 定穿透落点（builder 写入 spec + 穿透渲染域）」。
3. **B1 补模型侧呈现形态定案**：真实几何按**语义色实体填充**（复用语义色板，模型可理解），
   而非现状 instance 图的 24-bit ID 色 + 黑底（机器对账图，对模型无意义）。
4. **A1/A2 真正定案**：A1 多图顺序 + Prompt 点名为主；A2 bbox 引导留作 B2 增强。
5. **风险表 B1 自证循环修复**：新增「B1 核心假设无前置验证」行，允许 M4-3 后用手工构造图直调
   供应商 API 做开发内廉价自测（非独立 spike）。
6. **小瑕疵同步**：§6 引言、D2 表述（改为「旧 job 重放/execute 候选链路 fail-closed」）、
   §8 影响面（补 job 提交 API 契约、scene_compiler/service.py、api-client、小程序仓库）、
   D3 补 contact sheet 确定性拼版 + recipe 版本化 + webp 转换纳入口径。

## 附：v7 相对 v6 的修订记录（B1 形态冲突修复）

1. **B1 形态改定案为「替换」**：v6 的「语义色实体填充新图」与现有 semantic 图重叠——模型会
   收到 footprint 版与真几何版两张语义色图，同一家具形状互相矛盾。改为真几何投影**直接替换
   semantic 图家具 footprint 层**（「semantic 接真几何」显式取正，§5 末注同步）；ID 色
   instance 图保留 quality_only 原职责，一图不背两职责。
2. **B1 重要推论——零协议改动**：替换方案下 role 仍是协议已支持的 `semantic`，
   `ali_multimodal.roles` 扩展推迟到 B2；B1 契约改动收敛为升 `CONTROL_RENDERER_VERSION`。
   §7 M4-2/M4-3、§8（capabilities.py 标注仅 B2）、§10 风险表同步。
   （B2 现编号为 M4-7。）
3. **D3 算术修正**：B1 替换不新增图，基础 model_input 仍 3 张、剩 6 槽；B2 扩图时重新分配。
4. **D2 影响面补解耦预览链路**：`preview_contract.py` 与场景编译快照读取同受 schema v3
   切换波及。
5. **D5 措辞统一**：删除与 D3 不符的「用户指定主推家具」，改为「引用字段为 D3 提供扩展
   载体，现阶段按 top-K 自动选」。
6. **G2 扩为「相机/坐标/遮挡同源」**：栅格化器须与 `RasterCanvas` 共享 z-buffer/房间外壳
   遮挡语义，否则家具穿墙可见；M4-2 与 §8 同步。
7. **新增风险行**：「真几何 semantic 效果回退」——保留 renderer version 切换开关可回退旧
   footprint 配方。
