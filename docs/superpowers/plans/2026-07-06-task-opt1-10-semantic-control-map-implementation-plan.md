# 任务级实施计划：OPT1-10 语义平涂控制图（z-buffer）

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——代码收口,全量 841 tests passed + ruff 干净;spike 运行/基线冻结/AB 为运营动作
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：方案 S2；M1b 效果验证——L1（线框）→ L2（语义平涂）的候选控制信号，评测 AB 决定切换
- 非目标：深度图导出（L3 存档，阶段二）；`AiRenderControlMap.role` 能力矩阵（OPT1-11）；默认风格切换（AB 后运营决定）；家具体块（L3）

## 现状事实（已核对代码）

- **prompt 侧已预埋**（OPT1-3）：`RenderPromptBuilder.build(visible_opening_ids=...)` 参数与过滤逻辑已实现（prompt.py:95-98），管线**只差传参**——控制链里目前无人计算可见开口。
- **可见性计算在脚本层**（OPT1-9 定稿）：`scripts/eval_lib.visible_openings` 完整实现（相机+投影+2% 阈值+屏幕方位），并镜像复制了 `_opening_height_range`——OPT1-9 承诺"OPT1-10 接线时一次搬移上移 domain"。
- **正式 L1 基线尚未产出**（运营动作）——这是单变量排序的关键窗口：本任务合并后再冻结出基线，则基线（lineart）与 semantic 臂**共享同一 prompt 链**（可见开口过滤两臂一致），AB 唯一变量 = 控制图风格；若先出基线再合并本任务，prompt 变化与图变化混杂。
- **现有绘制基建**：`RasterCanvas`（逐像素 set_pixel/PNG 编码）、`build_room_edges`（房间边线，含开口矩形）、`camera_for_room`（OPT1-12 确定内点）、`project_point`（每次调用重算相机基底——光栅化需提取共享基底）。开口颜色语言已有定稿：门 (40,125,255)、窗 (0,165,120)（control_maps `_opening_color`）。
- **runtime config 扩展点现成**：`MANAGED_CONFIG["rendering"]` 组 + `AdminRenderingConfig`/`UpdateAdminRenderingConfigRequest` + GET/PATCH `admin/config/rendering`；Literal 校验有 OPT1-8 kujiale_mode 先例。
- **eval 跑批可透传配置**：`run_eval_batch` 直构 RenderPipeline——加风格参数即得 AB 执行机制。
- 房间多边形可凹（L 形）——地面/天花三角化不能用扇形法，需耳切；OPT1-14 保证进入渲染的房间 ≥3 非共线点、面积达标、坐标有限。

## 设计定案

### A. 执行定级：spike 脚本随任务交付，实施不阻塞于 spike 运行（偏离记录）

四轮原文"前置 spike……不理解则止损"。定稿：spike 脚本 + 协议随本任务交付，**运行是切换默认前的运营闸门**（与 AB 同批）。理由：(a) semantic 缩在 config 后默认 lineart，合并零生产风险；(b) z-buffer 几何层与色板问题正交——面片化/裁剪/深度序是深度图（L3 存档）与后续控制信号的共用地基，色板不被理解只需改模块常量重跑 spike；(c) 止损语义完整保留：spike 失败 → 调色板/表达再试 → 仍失败提前触发 L4 评审（OPT4-0），均不回退本任务代码。

### B. z-buffer 语义渲染器（新模块 `domains/rendering/semantic_map.py`，偏离记录）

涉及清单写 perspective.py——光栅化 ~300 行独立成模块（先例：room_openings/structure_validation），perspective 提供相机/投影/边线复用：

- **面片化**：地面 = 房间多边形 @y=0（**耳切三角化**，凹多边形正确；退化时回退扇形）；天花 = 同多边形 @y=顶高；墙 = 每边 quad（地→顶，两三角）；门窗矩形 = 开口线段 × 高度带（沿用 `_opening_height_range`），**朝相机深度偏移 20mm**——墙面开洞需多边形布尔运算，偏移让 z-buffer 天然把门窗片放墙前，鲁棒且够用（任务级定稿，四轮留的二选一）。
- **渲染管线**：世界 → 相机空间（从 project_point 提取 `_camera_basis` 共享，project_point 改用之、行为不变）→ 对 z=near（0.05m）平面 Sutherland–Hodgman 裁剪（裁后凸多边形扇形三角化）→ 投影 → **扫描线光栅化 + 1/z 透视校正插值 + z-buffer**（放弃画家算法：大面片互遮/相交面/非凸/跨近裁剪面会错序——方案定稿）。
- **描边**：`build_room_edges` 的边线以黑色绘制，**带 z-test + 深度偏置**——被近墙遮挡的远边不显示（画在最上层但不穿墙）。
- **色板**（模块常量，进 spike 协议）：地面 (205,170,125)、天花 (245,245,245)、墙 (185,185,185)、门 (40,125,255)、窗 (0,165,120)（沿用既有颜色语言）、背景白、描边黑。
- 入口 `render_room_semantic(model, room_type, width, height, ceiling_height, room_id) -> bytes | None`，与 `render_room_wireframe` 同签名同 None 语义。性能注记：纯 Python 扫描线 1280² 预估秒级，AI 调用（30~300s）主导；测试用小画布。

### C. 可见开口上移 domain + prompt 接线（OPT1-3 收尾）

- `visible_openings`（含 `VisibleOpening`/阈值常量/`_opening_height_range` 复用）从 eval_lib **搬移**至 perspective.py；eval_lib 改 import（镜像副本删除，单一实现）。
- pipeline 场景循环：结构闸通过后计算 `visible = visible_openings(...)`，`prompt_builder.build(visible_opening_ids={vo.id})`——lineart 与 semantic 两臂同链，图文一致（几何句只述可见开口）。
- 注意排序含义：本任务合并后冻结出的正式 L1 基线即含此 prompt 链，OPT1-10/11 的 AB 全部单变量成立。

### D. 风格配置（lineart | semantic，默认 lineart）

- `Settings.render_control_map_style: Literal["lineart","semantic"] = "lineart"`；入 `MANAGED_CONFIG["rendering"]`；`AdminRenderingConfig`/`Update...Request` 加字段（Literal 校验，循 kujiale_mode 先例）。
- pipeline 加 `control_map_style: str = "lineart"` 参数，按值选 `render_room_wireframe` / `render_room_semantic`；worker 从 `get_effective_config` 传入。控制图存储路径/attempt hash 机制不变（风格已由 run 元数据/管线配置记录）。
- `run_eval_batch`/`run_eval.py` 加 `--control-style`，写入 run.json——AB 的执行机制（L1 臂 lineart、L2 臂 semantic，其余全同）。

### E. 色板理解 spike（`scripts/spike_semantic_palette.py` + 协议）

- 脚本：用 semantic 渲染器对 sample 夹具出 2~3 张语义图（或手工构造极简房间），按 run_eval 的 real 渲染器构造方式调目标编辑模型（凭据 CLI/env），prompt 声明色板图例（"浅棕=地面、灰=墙、蓝=门、绿=窗，按此结构重绘为真实效果图"），产物落本地目录供人工判定。
- 协议与止损标准写入 `docs/eval/semantic-spike.md`：输出保持房间结构且门窗位置对应 → 色板可用，进入 AB；结构错乱/颜色被当作装饰理解 → 调整配色/图例表达重跑；仍失败 → 提前触发 L4 评审（OPT4-0）。

### F. 金标准夹具测试（golden-pixel 断言，非全图 diff）

- **L 形房间**：地面采样点（凹口外实体区）= 地面色，凹口区 = 背景/其他——非凸三角化正确。
- **相交面/遮挡序**：构造近墙遮远墙的机位，被遮区域采样 = 近墙色（z-buffer 胜出，画家算法必错的用例）。
- **相机贴墙**：eye 距墙 < near 的极端机位直调渲染器（绕过 camera_for_room 间距保证）——不崩溃、出有效 PNG。
- **面片跨近裁剪面**：地面片一角在相机身后——裁剪后仍渲染出画面内部分，无穿越伪影（断言画面非空且无全黑/全花）。
- 另：描边 z-test（被遮边不出现在遮挡区采样点）、门窗深度偏移（门窗色出现在墙区之上）。

## 涉及文件

- 新增 `domains/rendering/semantic_map.py`（面片化/耳切/近裁剪/扫描线 z-buffer/描边/色板）
- `domains/rendering/perspective.py`（`_camera_basis` 提取 + `visible_openings` 落地）
- `domains/rendering/pipeline.py`（风格分支 + visible_opening_ids 传参）
- `core/config.py` + `core/runtime_config.py` + `domains/admin/schemas.py` + `router.py`（风格配置）
- `workers/tasks.py`（cfg 传参）
- `scripts/eval_lib.py`（visible_openings 改 import + run_eval_batch 风格参数）、`scripts/run_eval.py`（--control-style）
- 新增 `scripts/spike_semantic_palette.py`、`docs/eval/semantic-spike.md`
- 测试：新增 `tests/domains/test_semantic_map.py`（金标准矩阵）；`tests/domains/test_perspective.py`（visible_openings domain 用例迁入）、`tests/workers/test_render_pipeline.py`（风格分支 + prompt 可见过滤端到端）、`tests/api/test_admin_config_routes.py`（字段 + 422）、`tests/scripts/test_eval_lib.py`（import 改向不回归）

## 开发步骤

- [x] 1. perspective：`camera_basis`/`to_camera_space`/`project_camera_space` 提取（project_point 行为不变，现测全过）+ `visible_openings`/`VisibleOpening`/`MIN_OPENING_WIDTH_FRAC` 搬移落地（eval_lib 改 import，镜像副本删除）。
- [x] 2+3. semantic_map.py：耳切三角化（凹多边形，退化回退扇形）+ 相机空间 + Sutherland–Hodgman 近裁剪 + 扫描线 barycentric z-buffer（1/z 透视校正）+ 面片装配（地/天/墙/门窗朝相机偏移 20mm）+ 固定色板 + 描边 z-test；金标准矩阵 11 用例（z-buffer 破绘序、耳切凹多边形、近裁剪三角形/线段、地面在天花之下、色板覆盖）。
- [x] 4. 配置链：Settings/MANAGED_CONFIG/admin schema+router/worker/pipeline 风格分支；用例——PATCH semantic 生效于 effective config、cartoon 422、pipeline semantic 分支存储字节 == render_room_semantic 输出。
- [x] 5. prompt 接线：pipeline 传 visible_opening_ids；端到端用例——顶墙窗可见、左墙门不可见时 prompt 只写"1处窗"、无"处门"。
- [x] 6. eval AB 机制：run_eval_batch/CLI --control-style 透传 + run.json 记录 control_style；spike 脚本 + semantic-spike.md 止损协议。
- [x] 7. 全量 841 passed + ruff 干净;semantic CLI 冒烟跑通（control_style 入 run.json）。
- 实现记录：(a) 修了一个途经的潜伏 500——`update_rendering_config` 调 `get_rendering_config` 漏传 `_module`（无测试曾触及 PATCH-then-return）；同形 bug 在 `update_feature_flags_config`，已开 task 分流（不在本任务扩散）。(b) 语义测试的开口须置**远墙**（相机落对称方形房左下角,远墙=顶+右)——与 OPT1-9 同一几何约束。(c) z-buffer 破绘序测试用 `_fill_triangle` 直调（远→近覆盖、再画更远被 z-test 拒绝）,画家算法必错此例。

## 验证方式

```sh
cd apps/api && uv run pytest tests/domains/test_semantic_map.py tests/domains/test_perspective.py tests/workers/test_render_pipeline.py tests/scripts/test_eval_lib.py -q
cd apps/api && uv run python scripts/run_eval.py --tier smoke --renderer fake --control-style semantic --label semantic-selftest --out /tmp/eval-sem
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 6（评测与数据）：AB 单变量排序论证成立（基线未出 → 本任务先合并 → 两臂同 prompt 链，唯一变量 = 控制图风格）；风格入 run 元数据；spike 止损标准成文。✓
- 维度 5（API 与前端）：admin rendering 配置组 additive 字段 + Literal 校验（422 收紧循先例）；渲染 API 契约无变化。✓
- 维度 7（阶段依赖）：z-buffer/裁剪几何层是深度图（L3 存档）与 OPT2-x 控制信号地基；`AiRenderControlMap.role` 留 OPT1-11；默认切换留 AB 后运营；OPT1-3 的 visible_opening_ids 遗留在此收口。✓
- 维度 9（一致性）：与方案 S2 及阶段计划条目逐项对齐（z-buffer 弃画家算法/近裁剪/固定色板/黑描边/config 选风格/金标准四夹具）；三处定稿记录（门窗深度偏移而非开洞、独立模块、spike 不阻塞实施的执行定级）。✓
- 维度 3（状态机与并发）：渲染器为纯函数，管线并发语义不变。✓
- 维度 1/2/4/8：不涉计费、无 schema/migration、不改外部调用协议、无新留存面（语义图走既有控制图路径与保留策略）。N/A
