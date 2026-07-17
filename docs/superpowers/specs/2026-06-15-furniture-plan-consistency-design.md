# 设计：彩平图 ↔ 效果图 一致性（共享家具布局文字方案）

> 历史记录：本设计的前提（彩平图 ↔ 效果图双注入同一份家具计划）已随 AI 彩平图退役失效：集成点 `colored_preview_service.py` 已删除，`furniture_plan.py` 已无生产调用方；渲染侧家具文本现由 `furniture_layout.layout_to_prompt_text` 提供。保留原文作为历史记录。

- 日期：2026-06-15
- 状态：已与用户对齐，待写实现计划
- 背景：彩平图（`layout-confirm` 户型布局页）与逐房间透视效果图（`render-result`）是两次独立 wan2.7-image 生成、无共享家具布局，摆放对不上。详见记忆 [[colored-floorplan-render-consistency-deferred]]。

## 1. 目标与一致性档位

**一致性档位（用户选定）= 同一套家具 + 大致位置**：彩平图与效果图"认得出是同一个房间"——家具种类一致、大位置对应（床靠同一面墙）、风格材质一致。**不追求**逐件像素级对齐（阿里只有软参考、无硬 ControlNet，逐件精确不现实）。

## 2. 方案：共享「家具布局文字」，同时注入两边 prompt

一个**确定性家具布局规划器**（纯 Python，无 AI）从 `SpatialModel` 算出每个房间的家具计划（家具清单 + 粗粒度靠墙/分区），输出一段中文。**同一份文字**注入彩平图 prompt 和逐房间效果图 prompt。两边都从同一 `SpatialModel`、同一房间（靠已有 `structure_room_id` 对应）算计划 → 文字必然相同 → 两边 wan 各自在本视角摆同一套家具、靠同一面墙。

```
SpatialModel(房间多边形 + 门窗)
   └─ build_room_furniture_plan(room, openings) → RoomFurniturePlan
         └─ to_prompt_text() = "家具：儿童床靠最长的墙；书桌靠窗；书架、衣柜靠墙；入口留通道。"
              ├──► 彩平图 prompt（colored_preview_service，枚举每个房间）
              └──► 效果图 prompt（RenderPromptBuilder，逐房间用该房间计划）
```

## 3. 布局怎么算（几何 → 文字，不算坐标）

**家具目录**（房间名/类型规范化 → 有序家具清单，覆盖 `ROOM_NAME_OPTIONS`）：
- 客厅/客餐厅 → 沙发、茶几、电视柜（含"餐"则 + 餐桌椅）
- 主卧/次卧 → 床、床头柜、衣柜
- 儿童房 → 儿童床、书桌、书架、衣柜
- 书房 → 书桌、书架、椅子
- 厨房 → 橱柜、灶台、水槽
- 卫生间 → 马桶、洗手台、淋浴
- 阳台 → 休闲椅、洗衣机；玄关 → 鞋柜；衣帽间 → 挂衣架、储物柜；储物间/其他 → 储物柜（默认）

**粗粒度摆放规则**（用房间多边形 + 门窗，仅产出"靠哪"文字）：
1. **最长的墙** = 多边形最长边 → 主家具（床/沙发）"靠最长的墙"。
2. **带窗的墙**（openings kind=window 所在边）→ 书桌/休闲位"靠窗"。
3. **门**（kind=door）→ "入口处留通道，不放挡门家具"。
4. 其余家具 → "靠墙"；居中类（茶几/餐桌）→ "居中"。
5. 平局按边索引顺序取，保证**确定性**（同输入永远同结果）。

输出 `list[(furniture, placement)]`；`to_prompt_text()` 拼成一句中文。粒度到"墙"级。

## 4. 架构（分阶段，spike 是硬门槛）

```
Stage 0 spike（手写 1 段家具文字）
   ├─► 注入彩平图生成
   └─► 注入透视效果图生成
        人眼判断：两张是否同一房间(同套家具+床靠同墙)？
        通过 → 建规划器 + 接两条管线；不通过 → 回报，升级几何约束方案
   ▼
Stage 1  furniture_plan.py：目录 + build_room_furniture_plan + to_prompt_text（单测）
   ▼
Stage 2  注入两边：colored_preview_service（彩平图，枚举每房间） + RenderPromptBuilder/pipeline（效果图，逐房间）
   ▼
Stage 3  端到端：mock 户型生成彩平图 + 效果图，人眼比对一致性
```

## 5. 组件 / 文件

| 动作 | 文件 | 职责 |
|------|------|------|
| 新建 | `app/domains/rendering/furniture_plan.py` | `RoomFurniturePlan`、`FURNITURE_CATALOG`、`build_room_furniture_plan(room, openings)`、`to_prompt_text()` |
| 新建 | `scripts/furniture_consistency_spike.py` | Stage 0 spike（同文字注入两边，人眼判断） |
| 修改 | `app/domains/floorplans/colored_preview_service.py` | 每房间算计划，注入 `build_colored_prompt` |
| 修改 | `app/domains/rendering/prompt.py` | `RenderPromptBuilder.build` 接受家具计划文字并注入 |
| 修改 | `app/domains/rendering/pipeline.py` | `_render_scenes` 逐场景算该房间计划，传给 builder |
| 复用 | `control_maps`（RoomGeometry/SpatialModel/几何）、万相适配器、透视线框 | 不改 |
| 测试 | `tests/domains/test_furniture_plan.py`；更新 colored_preview_service / prompt 测试 | |

## 6. 数据流

- **彩平图**：`layout-confirm` → colored-preview 端点 → 建 SpatialModel → 每房间 `build_room_furniture_plan` → 计划文字进彩平图 prompt → wan。
- **效果图**：渲染任务 → `pipeline._render_scenes` 每场景 → 建 SpatialModel → 按 `structure_room_id` 选房间 → `build_room_furniture_plan` → 计划文字进 `RenderPromptBuilder.build` → wan。
- 两路同函数同房间 → 计划文字一致。

## 7. 测试与验收

- **单测** `furniture_plan`：房间类型→家具清单；最长墙检测（已知多边形→预期边）；带窗墙→"靠窗"；摆放确定性（同输入同输出）；`to_prompt_text` 文案。
- **集成**：同一房间，彩平图 prompt 与效果图 prompt 含**完全相同**的家具计划文字（断言子串一致）。
- **真实 E2E**（人工）：mock 户型生成彩平图 + 逐房间效果图，人眼比对——家具种类一致、主家具靠同面墙、风格一致即通过。
- 全量测试 + ruff 通过。

## 8. 范围

### 在内
- 确定性家具规划器（目录 + 墙级粗摆放，覆盖 `ROOM_NAME_OPTIONS`）。
- 同一份计划文字注入彩平图与效果图两边 prompt。
- Stage 0 spike 硬门槛。
- 单测 + 集成 + 真实 E2E。

### 不在内（YAGNI）
- 家具尺寸、碰撞检测、家具库 DB、风格相关家具替换。
- 把家具画进图（线稿 footprint / 线框 3D 盒）——那是方案三，仅当本方案 spike 失败才考虑。
- 逐件像素级对齐。
- 酷家乐真实家具数据（真实对接时若提供家具布局，可替换本规划器为"读酷家乐家具"）。

## 9. 风险

- **软约束**：wan 是否真按"靠最长墙/靠窗"摆放——spike 验证；不保证每件都听话，但主家具应趋同。
- 房间类型规范化要兼容用户改名（次卧/客餐厅等）——复用现有 room_type/override 归一。
- 多房间真实数据的边角（房间无对应 scene 等）留待酷家乐集成时用真实数据校验；核心 join 已稳（`structure_room_id`）。
- spike 失败 → 升级方案三（几何家具约束），届时另写 spec。
