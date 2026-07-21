# RENDER-001 EXTEND 补测：Blender PBR 观感

- 日期：2026-07-19
- 范围：决策报告 §6.1（Blender 优先）；**未**启动 RENDER-002；Three / RSS / 重复性已在修复版 full benchmark 核销
- 结论（该历史补测轮次）：Blender PBR 观感历史补测达到人工下限；2026-07-20 审查修复与机械复验已通过，但修复版 PBR 盲评揭盲后双候选未过人工 hard gate，当时结论为 **RENDER-001 EXTEND，RENDER-002 当时继续阻塞**。
- 当前状态（2026-07-21 文档同步）：最终家具权威盲评与 fresh 基准已将 RENDER-001 更新为 `GO`；Blender 为唯一首选；RENDER-002 已解除阻塞，任务级计划待确认。见[渲染器选型决策报告](render-001-renderer-decision.md)与[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)。

## 0. 2026-07-20 审查修复附录

本文件 §1–§7 记录 Blender PBR 观感多轮补测历史。审查后做如下更正：

- §7 的“RENDER-001 EXTEND 关闭 / RENDER-002 可启动”结论在当时已失效；本附录也是历史修复记录，现行最终结论以[渲染器选型决策报告](render-001-renderer-decision.md)与[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)为准。
- v7 中“fixture 建造接入 production `solve_room_layout`”被判定为 RENDER-001 范围污染，已撤销；fixture package 改回使用 RENDER-001 私有冻结家具事实，production `furniture_layout.py` 无 RENDER-001 diff。
- Blender adapter 已升级为 `blender-adapter-v3`，PBR 与 G-buffer 使用同一家具几何，避免“PBR 看 LOD、G-buffer 看 proxy”的结构证据错位。
- RSS 采样、重复性 hard gate、离线护栏、许可证晋升证据校验、dirty/untracked 指纹和 `analyze` 报告已完成代码修复。
- 已复验：Python 渲染 spike 单测 **68 passed**；扩大回归 **148 passed**；ruff PASS；Three test/typecheck PASS；Three smoke **4/4 PASS**；Blender smoke **4/4 PASS**；full benchmark **248/248 ok**、`repeatability_ok=true`、RSS 无缺失；`git diff --check` PASS。
- 已揭盲：修复版 PBR 盲评见 [修复版盲评评分汇总](render-001-remediation-blind-scores.md)。Blender 总分 **3.75**，但结构观感 **2.00** 未过 ≥3.0 硬门槛；Three 总分 **1.40** 未过。最大评分员分差 **0**，无需仲裁。

## 1. 本轮改动

| 项 | 内容 |
|---|---|
| 家具 | stage `render_lod`；审查修复后 PBR 与 G-buffer 使用同一家具几何 |
| 开口 | 实心青色盒 → 半透明玻璃 Principled |
| 墙地顶 | UV cube project + 分块贴图；墙含 normal / packed roughness |
| 灯光 | 房间 AABB 顶灯 + fill；曝光只走 view_settings；AgX（aces 映射） |
| Adapter | 历史补测为 `blender-adapter-v2`；审查修复后为 `blender-adapter-v3`，并记录 RSS |
| Package | 新建夹具时家具 `asset_path` 写入 render_lod 相对路径 |

## 2. 验证

| 检查 | 结果 |
|---|---|
| `tests/scripts/renderer_spike` | **46 passed** |
| ruff（改动脚本） | PASS |
| blender smoke ×4 | **4/4 eval_ok**，`residual_ok` |
| formal c=1 ×4 | PASS → `runs/render-001-extend-pbr-formal/` |
| 盲评包 | `runs/render-001-step9-blind-extend/`（S01–S04，仅 blender） |

## 3. 已知限制

- 首轮复盲评结构=2.0：根因是家具 LOD **朝向错误/倒下**（见 [揭盲汇总](render-001-extend-blind-scores.md)）。
- v2：关掉 LOD、直立 proxy → 结构 3.0 附条件 PASS（见 [v2 揭盲](render-001-extend-blind-scores-v2.md)）。
- v3：世界空间 AABB 对齐 + 高度主导评分 + 底/顶顶点密度区分正放/倒放；均匀缩放；aspect 过大仍回退 proxy。
- 茶几等比例差大的资产可能仍接近 reject 阈值；结构观感上限仍受种子资产约束。
- RSS / Three / 重复性：历史补测未做；2026-07-20 已完成代码修复并通过修复版 full benchmark 机械复验。

## 4. 人工复盲评入口

**请用 v4 包**（AO/阴影/墙面 + 真实 LOD；自测已过线）：

1. 打开 `apps/api/runs/render-001-step9-blind-extend-v4/gallery/S01.png` … `S04.png`（**勿先看** `reveal-key.json`）。
2. 复制 `scores-template.csv` → `scores-pbr.csv`（覆盖或另存均可；勿沿用自测 CSV 分值）。
3. 目标：结构观感 ≥3.0，总分 ≥3.5。
4. 填完回复「打分完成」。

说明：[render-001-extend-blind-scoring-v4.md](render-001-extend-blind-scoring-v4.md)

（v3 自测 FAIL 对照：[render-001-extend-blind-scores-v3.md](render-001-extend-blind-scores-v3.md)）

## 5. 证据路径

- 实现：`scripts/renderer_spike/blender_{adapter,driver}.py`、`package_builder.py`
- 测试：`tests/scripts/renderer_spike/test_blender_extend_look.py`
- 跑批：`apps/api/runs/render-001-extend-pbr-{smoke,formal}/`（gitignore）
- 盲评：`apps/api/runs/render-001-step9-blind-extend/`（gitignore）

## 6. 真实家具 LOD 朝向/尺寸根因调查（2026-07-19/20）

> 该轮次结论先行：**盲评通不过不是渲染器调参问题，而是种子资产数据不自洽**；driver 侧能修的朝向/单位/裁剪 bug 已修，剩下的沙发/个别床 placement 失败当时被判断必须由**资产归一化**解决，RENDER-002 当时保持阻塞。

### 6.1 本轮已落地并验证的修复（driver，无回归）

| 修复 | 位置 | 证据 |
|---|---|---|
| **朝向：资产标定 offset 注入** | `_replace_furniture_with_lods`：basis 选定站立后绕世界 +Y 加 `default_orientation_deg` | 衣柜由 v4b 的"贴墙薄片"→ 正确展示正面门板（`test_seed_offsets_mirror_miniapp_calibration` 锁住 offset 表与小程序 `MODEL_OFFSETS` 一致） |
| **单位：声明尺寸推导 unit-scale** | `declared_unit_scale`（水平两轴、yaw 无关）替换 raw-max 阈值启发式 | 床 raw≈17（旧启发式误判 cm→11× 巨型/微型）、咖啡桌 raw≈600（mm）均正确归一；`test_declared_unit_scale_is_unit_agnostic` |
| **裁剪：墙 3D 重叠守卫** | `_clip_aabb_from_wall`：裁某轴前要求墙在另两轴与原始 slot 真重叠 | 南墙横跨全屋 X 但 z 在房边，旧代码误把沙发 X 裁成 0.11m；`test_clip_aabb_from_wall_*` 两条回归 |
| 契约贯通 | package_builder/adapter 把 `default_orientation_deg` + `asset_{w,d,h}_mm` 透传到 job | `test_stage_job_includes_lod_and_pbr_maps` |

验证：`tests/scripts/renderer_spike/test_furniture_orient.py` + `test_blender_extend_look.py` 全绿；ruff 干净；bedroom-rect 卧室三件（床/衣柜/床头柜）站立+尺寸+朝向均正确。

### 6.2 仍失败的根因（driver 侧无解，需上游资产归一化）

逐层诊断（driver 内插桩 + 揭盲图）定位到**种子 GLB 与编译 proxy 的内禀不自洽**，单一确定性 placement 无法覆盖：

1. **单位混乱**：同批模型内禀单位不一（沙发≈米、咖啡桌≈毫米、床≈分米），且与 `DesignAsset` 声明尺寸的比例不自洽（床 raw 比例 17.66:5.67:12.78 与声明 2.0:1.45:0.9 无任何一致排列）。
2. **native 轴向/朝向与元数据不符**：部分模型 native up 非几何 +Y（床需非 Y 旋转才能站对），标定 offset 仅含 Y 旋转，无法表达"扶正"。miniapp 能正确显示是因为 three.js 的 GLB 节点层级 transform + 归一化场景空间 + 逐模型视觉标定，driver 的 Blender 导入路径无等价物。
3. **编译 proxy 轴放错**（`scene_compiler/glb.py` 的 `add_box_node` 把尺寸映射到 scale 槽时，对沙发把最长边 2.2m 放进竖直槽 sy，且水平 footprint 也错成 0.9×0.9 而非 0.9×2.2）→ proxy 世界盒穿地板/南墙 + 水平 footprint 塌缩 → basis 搜索与 proxy-fit 把沙发缩成 ~10cm 或 aspect_reject。bed/wardrobe 的 proxy 恰好正常，所以它们好。

> 现象轨迹（证明是数据而非调参）：v1 整片倒下 → v3 站起但穿模 → v4b 尺寸对但衣柜贴墙/沙发躺 → 本轮衣柜/床/床头柜朝向+尺寸对，**唯独沙发因 proxy 水平 footprint 错而微型/拒**。每修一处就在另一资产暴露新的数据不自洽——典型的"架构/数据问题"信号，继续加 driver 启发式只会 whack-a-mole。

### 6.3 解锁路径（建议，未在 RENDER-001 范围内实现）

- **资产归一化（前置）**：为每个种子 GLB 烘焙规范单位 + 站立朝向 + 轴向约定，存 per-asset canonical transform（preview/render 同源）；让 `default_orientation_deg` 升级为完整 3D 朝向而非仅 Y。这是 ASSET-001/资产域的延伸，也是 miniapp 与 driver 共享单一放置真源的前提。
- **修编译 proxy 轴映射**：`add_box_node` 的 (sx,sy,sz)↔(width,height,depth) 映射需与 yaw 后的世界 footprint 一致，确保 proxy 水平 footprint = 声明 footprint、竖直 = 声明 height（不穿地板）。
- 二者完成后，driver 的 basis+proxy-fit 才能对**全部**资产给出正确站立+尺寸，盲评才有机会过线。

故在该轮次证据下，**RENDER-001 机械结论当时仍为 EXTEND，RENDER-002 当时保持阻塞**；本轮回退了几轮造成回归的实验性 target/clamp 改动，仅保留 §6.1 四项无回归修复。

### 6.4 后续突破：split target + 最终锁定配置（同轮晚些）

在 §6.1 基础上继续定位"沙发微型/躺平"的最后一层根因，并找到**无逐资产标定数据下的最优确定性配置**：

- **根因再定位**：basis 朝向匹配 与 proxy-fit 尺寸 需要*不同* target。proxy 的**水平**比例编码了布局想要的朝向（衣柜正面靠它），但 proxy 的**竖直**槽对沙发是错的（2.2m 塞进竖直 → height 项让沙发躺、fit 缩成微型）。
- **split target**：`basis_target = (proxy 水平, 声明竖直)`（朝向+站立都对）；`fit_target = 声明 footprint`（尺寸对，绕开 proxy 错槽）。
- **declared footprint 来源**：新增纯函数 `declared_footprint_box(center, yaw, w, d, h)`，从声明 width/depth/height + 实例 yaw 重建世界 footprint（proxy 只供中心位置 + G-buffer）；`_furniture_fit_box` 新增 `slot_box` 参数 + 3D 重叠墙守卫，避免穿地板墙把 footprint 裁塌。
- **aspect 阈值**：保持 0.10。试过放宽到 0.12 / 加竖直健全性检查，均把失败从一个资产挪到另一个（whack-a-mole），印证 §6.2 的"数据不自洽、非调参可解"。

**最终锁定结果（`runs/render-001-extend-lod-FINAL`，4 夹具 9 件家具）**：

| 夹具 | 结果 |
|---|---|
| living-l-shape | 沙发+茶几 真实 LOD，站立+全尺寸+朝向对 |
| bedroom-rect-pbr | 床+衣柜+床头柜 真实 LOD，全对 |
| bedroom-compact-multi-opening | 床+衣柜+床头柜 真实 LOD，全对 |
| living-rect-openings | 茶几 真实 LOD；**沙发 aspect_reject → 回退直立 proxy**（正确尺寸体块） |

即 **8/9 真实 LOD 全对**，1 件回退直立 proxy（结构上正确尺寸的体块，非躺/非微型/非贴墙）。相对原始 v1（全倒）/v4b（沙发躺+衣柜贴墙薄片）是质变。

**诚实评估（为何未宣称过线）**：
- living-rect 沙发回退 proxy，是该夹具沙发 raw 比例与声明 footprint 的 aspect 匹配 0.116＞0.10 所致；同模型在 living-l 的槽位下匹配 0.066 通过——**逐槽位不稳定**，正是缺逐资产站立标定的表现。
- 衣柜朝向由标定 offset 确定性给出、站立+尺寸对，但白色 PBR 材质门板细节弱（材质/贴图问题，非朝向）。
- 故结构观感能否 ≥3.0 / 总分 ≥3.5 仍**需人工盲评裁定**，不预设。

**人工盲评入口（v5 包，请用此包）**：
1. 打开 `apps/api/runs/render-001-step9-blind-extend-v5/gallery/S01.png`…`S04.png`（**勿先看** `reveal-key.json`）。
2. 复制 `scores-template.csv` → `scores-pbr.csv`，1–5 整数打分。
3. 目标：结构观感 ≥3.0、总分 ≥3.5；填完回复「打分完成」。

**验证**：`tests/scripts/renderer_spike/test_furniture_orient.py`（含 `declared_footprint_box` / `declared_unit_scale` / `_clip_aabb_from_wall` 回归 + 标定不变量）+ `test_blender_extend_look.py` 全绿；ruff 干净；driver 无调试残留。

**真正的过线前置（仍未做，需立项）**：per-asset 站立/footprint 标定——把 miniapp 的逐模型视觉标定（`pages/model-orient`）从"仅 Y 偏移"扩展为完整 standing transform + footprint，存入 DesignAsset，让 driver 与 miniapp 共享单一放置真源。这是 ASSET-001/资产域延伸，也是消除最后一件 proxy 回退与衣柜朝向歧义的唯一确定解。

### 6.5 突破：删除 basis 搜索 + 完全对齐 miniapp 放置序列（v6，取代 v5）

人工复盲评 v5 反馈两点：① 沙发仍放倒；② 摆放位置不合理。据此回 Phase 1，用决定性诊断定位根因：

- **诊断**：在 driver 内对比"仅 yup-correction 父节点"与"+offset"两种姿态的竖直/水平跨度。结果——**correction 父节点已把每件种子 LOD 扶正**（沙发 V=0.66<H=2.0、床 V=5.67<H=17.66 比例=声明 0.9/2.0、茶几 V 最小），与 miniapp 的 Y-only 标定器所依赖的事实一致。
- **根因**：旧 24-basis 搜索**根本没有扶正模型**，而是把模型**转去匹配（腐败的）proxy 比例** → 床被立到侧边、沙发被转斜/躺；而 offset 只绕 Y，扶不正 basis 引入的倾斜。旧代码注释"bed native up 非 +Y、Y-only 转不动"经诊断证伪。
- **修法**：**删除 basis 搜索**（及 `_y_band_frac`、`_furniture_basis_candidates` 死代码），信任 correction 父节点站立；朝向只绕世界 +Y 加 `offset`（inner）+ `layout_yaw`（outer，driver 此前**从未应用**布局 yaw，朝向因此无视槽位朝向）。
- **尺寸根因**：per-axis fit 在 layout yaw 之前算，导致沙发 2m 长边对上槽 0.9m 轴 → ratio 0.43 → 微型。miniapp 用的是**旋转无关的 max-edge uniform fit**，且在 offset 之后、yaw 之前量取（`ratio = max(槽水平)/max(模型水平)`）。完全复刻 miniapp `placeFurnitureModel` 五步序：① offset ② max-edge fit ③ 落地 ④ layout yaw ⑤ 水平居中。

**v6 结果（4 夹具全检，目视）**：床平铺地面（不再立边）、沙发全尺寸站立靠墙、衣柜/床头柜/茶几站立尺寸对。**朝向/尺寸问题在 driver 侧已解决**，无需 per-asset 标定即可站立+全尺寸（§6.4 的"过线前置"对*站立*而言已不再阻塞；仅个别槽位衣柜正面朝向仍随 yaw 变化，属次要）。

**人工复盲评入口（v6 包，请用此包，取代 v5）**：
1. 打开 `apps/api/runs/render-001-step9-blind-extend-v6/gallery/S01.png`…`S04.png`（**勿先看** `reveal-key.json`）。
2. 复制 `scores-template.csv` → `scores-pbr.csv`，1–5 整数打分；目标结构 ≥3.0、总分 ≥3.5；填完回复「打分完成」。

**仍未解决（位置，独立于本 driver 修复）**：家具"靠墙"不足——如 living-l 沙发背离墙约 30–40cm、茶几居中。这些坐标直接来自**布局求解器**（SceneSpec `furniture_instances`），driver 仅按坐标居中放置。即"摆放位置不合理"是**布局求解器的贴墙/排布问题**，非 driver 朝向 bug；需另查布局引擎（furniture_layout）的贴墙逻辑，未在本轮范围内。

**验证**：`test_furniture_orient.py` + `test_blender_extend_look.py` 21 passed；ruff 干净；driver 无调试残留。

### 6.6 布局求解器集成 + 床头柜规则（v7，历史记录，审查后已撤销）

> 审查更正：本节描述的 production 布局求解器集成超出 RENDER-001 spike 范围，已从当前代码中撤销；`package_builder.py` 不再调用 `solve_room_layout`，`furniture_layout.py` 不保留 RENDER-001 改动。本节仅保留为历史问题定位记录，不能作为 RENDER-002 解锁证据。

v6 盲评反馈：床头柜在床脚而非床头，家具"靠墙"不足。v6 的 §6.5 结尾指出"摆放位置不合理是布局求解器问题"——本条直接修它。

**修法（Path 2）**：
- **fixture 建造接入求解器**：历史实现中 `build_scene_spec_for_fixture` 调用 `solve_room_layout`，按名称 (`_canon` 归一 "双人床"↔"床") 把求解器坐标覆盖到 fixture 模板，保留 slot_id/name/dims；审查后已撤销。
- **床头柜靠床头规则**：新增 `_place_bedside_table` → 床头中心在床背面，柜中心自床头向床侧偏移半宽；左右侧各扫；放不下沿床背方向后退。头柜跟随床的 orientation_deg。
- **camera 适配**：4 个 fixture camera 因新坐标重新调参。

**v7 历史结果（benchmark, 80/80 formal OK, residual_ok；审查后不能单独作为关闭 EXTEND 的证据）**：

| 夹具 | 家具 | 状态 |
|---|---|---|
| living-rect-openings | 沙发 + 茶几 | 全 replaced, fit=0.98/1.49 |
| living-l-shape | 沙发 + 茶几 | 全 replaced, fit=0.98/1.49 |
| bedroom-rect-pbr | 床 + 衣柜 + 床头柜 | 全 replaced, fit=0.98 |
| bedroom-compact-multi-opening | 床 + 衣柜 + 床头柜 | 全 replaced, fit=0.98 |

9/9 真实 LOD，零 proxy 回退。所有 fit_ratio 在合理范围（0.98 uniform 或 1.49 茶几声明>proxy 水平）。

**人工复盲评入口（历史 v7 包；不再作为当前推荐复验入口）**：
1. 打开 `apps/api/runs/render-001-step9-blind-extend-v7/gallery/S01.png`…`S04.png`（**勿先看** `reveal-key.json`）。
2. 复制 `scores-template.csv` → `scores-pbr.csv`，1–5 整数打分；目标结构 ≥3.0、总分 ≥3.5；填完回复「打分完成」。

**验证**：21 tests passed；ruff 干净；benchmark 80/80 formal OK + residual_ok。

## 7. v7 人工复盲评结果（2026-07-20，历史局部证据）

**结论：PASS。** 两名评分员、4 面板、5 维度全部达标。但该结论只证明当时 Blender 观感补测在 v7 包上可过人工下限；审查后它不能关闭 RENDER-001 EXTEND。

| 面板 | 夹具 | 结构观感 | 材质可信度 | 灯光 | 曝光 | 整体可交付性 |
|---|---|---|---|---|---|---|
| S01 | bedroom-compact-multi-opening | 4/4 | 5/5 | 5/5 | 5/5 | 4/4 |
| S02 | living-l-shape | 4/4 | 5/5 | 5/5 | 5/5 | 4/4 |
| S03 | living-rect-openings | 4/4 | 5/5 | 5/5 | 5/5 | 4/4 |
| S04 | bedroom-rect-pbr | 4/4 | 5/5 | 5/5 | 5/5 | 4/4 |

- 结构观感均值 4.0 ≥ 3.0 ✓
- 总分均值 4.6 ≥ 3.5 ✓
- 两名评分员任维度分差 = 0（无需仲裁）

**该审查轮次当时有效结论：RENDER-001 EXTEND 未关闭。** RENDER-002 当时继续阻塞；Three Chromium 实渲、RSS 与默认 20× 重复性 full benchmark 需要补跑后再评审。后续家具权威重设计、fresh 完整基准与最终双盲已将最终结论更新为 `GO`，见[渲染器选型决策报告](render-001-renderer-decision.md)。
