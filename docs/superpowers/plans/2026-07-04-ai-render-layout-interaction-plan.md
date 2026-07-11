# 实施计划：布局交互化 — 户型结构图页面调整家具摆位（阶段五）

- 日期：2026-07-04
- 修订：2026-07-05 —— 随方案评审修订同步：LI-2 补结构快照绑定、layout revision、乐观锁与失效/迁移策略；四轮终审：LI-1 布局资源身份改用 structure snapshot（与已绑 `structure_snapshot_id` 的契约一致，避免同 plan 多快照下"当前布局"歧义）
- 状态：**代码全部完成**（2026-07-08~09，LI-1/2/3/4 全部落地）——后端 + 契约 + admin + 小程序静态检查全绿。剩两项非代码动作:①LI-3 小程序 UI/手势待真机验(无模拟器);②LI-4 硬约束待运营在 admin 把 `render_furniture_control_style` 配成 `wireframe` 启用(默认 none 不影响现有)。真机 spike 已验 wireframe+双模型配方成立
- 依据方案：[AI 效果图渲染链路架构与流程优化](../specs/2026-07-04-ai-render-optimization-plan.md) §7 阶段五；[全局实现方案蓝图](../specs/2026-07-04-ai-render-full-solution-blueprint.md) §11「布局交互化」
- 前置：阶段二 OPT2-1~OPT2-3 完成（布局输出契约、求解器、家具体块进控制图）；OPT2-1 的"可覆盖契约"设计是本计划零返工的前提
- 规模预估：F1/F2 就绪后约 1~2 周

## 产品闭环

结构图页面显示俯视布局（房间多边形 + 家具色块，纯 Python 确定性绘制，毫秒级、零 AI 成本）→ 用户拖动/旋转家具 → 实时校验（不重叠、不压门洞、通道 ≥0.8m）→ 确认布局 → 渲染任务携带用户布局 → 控制图含用户摆位 → 效果图忠实呈现。

## 任务列表

### LI-1 布局读取 API

- 状态: ✅ 已完成（2026-07-08，commit d37f7c1）——`GET /api/v1/structure-snapshots/{snapshot_id}/layout` 暴露求解器几何布局(每件 slot_id+房间局部占位框+朝向+structure_hash);资源身份=结构快照;FloorPlanService.get_structure_layout(build model→逐房 solve,退化房跳过,缺失 404);契约同步(OpenAPI/client/drift 绿),4 测试。前置 OPT2-1~2(布局引擎+约束)已完成,OPT2-3 家具进控制图降级决策点(不阻塞 LI)。
- 目标：暴露求解器布局结果——每件家具稳定 ID、房间局部坐标占位框、朝向（即 OPT2-1 契约的对外投影）；四轮终审——资源身份以 **structure snapshot** 为准（布局契约已绑 `structure_snapshot_id`），挂载点二选一：新增 `GET /api/v1/structure-snapshots/{snapshot_id}/layout`，或让彩平图响应直接回传 snapshot ID + 布局；**不用** `/floorplans/{plan_id}/layout`——同一 plan 存在多个快照时"当前布局"不确定，且会与 LI-2 乐观锁冲突。**API 契约变更**：OpenAPI 导出、client 再生成、漂移检查。
- 涉及：`domains/rendering/`（或 floorplans）router/schemas、`domains/rendering/layout.py`、`packages/api-client`。

### LI-2 布局覆盖契约与持久化

- 状态: ✅ 已完成（2026-07-09，commit bb04f87 + 564c585）——T1 求解器钉住重排（`fixed_items`：用户固定件原位作障碍、其余绕开重排）+ 布局校验 `validate_layout`（出界/压门/重叠→结构化 `LayoutViolation`；门障碍与求解器同构造，保证求解器自身输出恒过校验）；T2 `furniture_layout_overrides` 表（model + migration；`layout_revision` 手动乐观锁、`structure_hash` 绑定失效、(tenant,user,snapshot) 唯一）；T3 `save_layout_override`（逐房校验→`LayoutValidationError`/422、乐观锁 upsert→`LayoutRevisionConflictError`/409）+ `get_structure_layout` 叠加覆盖（结构变更致失效则回退求解器布局并标记 `override_stale`，**不静默套用**）；T4 `PUT /api/v1/structure-snapshots/{id}/layout`、契约同步（openapi + client 再生成 + drift 绿）。13 新测试（8 几何 + 5 服务），后端 978 全绿。**待 LI-3 消费**：前端拖拽提交、`override_stale` 提示用户重新确认的 UI。
- 目标：渲染任务请求增加 `furniture_layout_overrides`（类比现有 `room_name_overrides`）；求解器支持"钉住重排"——用户固定件不动、其余件绕开重排；非法摆位（出界/压门洞/通道不足）返回结构化校验错误；用户布局按 plan + 用户持久化，并绑定 `structure_snapshot_id` 与 layout revision，写入走乐观锁（revision 不匹配返回冲突错误）；结构快照变化后旧布局标记失效，进入渲染前重新校验——失败项走"钉住重排"迁移或提示用户确认，不得静默套用（**model + migration 同步**）。
- 涉及：`domains/rendering/service.py`/`schemas.py`、`domains/rendering/layout.py`、`db/models.py` + Alembic migration、OpenAPI/client 同步、测试。

### LI-3 小程序拖拽交互

- 状态: ✅ 已完成（2026-07-09，commit 9423d60 T1 + 70e0421 polygon + 0184d2e T2-T5）——独立全屏 `layout-edit` 页：结构俯视图房间边线 + 可拖家具矩形 + 客户端出界/重叠红框即时反馈 + 落位自动贴墙（`snapOrientation`）+ 保存覆盖（`saveLayoutOverride`，后端 422/409 展示）；从 `layout-confirm`「调整布局」工具栏入口进。`lib/floorplan/furniture-edit.ts`（世界↔stage 映射、客户端校验、吸附朝向，几何从后端 `furniture_layout` 移植）；LI-1 补返回房间局部多边形作俯视图 + 校验数据源。`typecheck:wechat`/`validate:project`/`validate:ui`/`lint` 全绿。**UI/手势正确性待真机验**（miniapp 无模拟器、无单测，只保证静态绿 + 逻辑移植自已测后端）。MVP 未含手动旋转（落位自动吸附朝向覆盖多数场景），留增量。
- 目标：floorplan 结构图页面增加家具图层——渲染 LI-1 返回的家具矩形（复用现有 canvas/overlay 组件体系）；选中/拖动/旋转手势；客户端轻量校验（出界/重叠即时反馈）+ 服务端校验错误展示；确认后提交覆盖。遵循小程序页面四件套维护与 `typecheck:wechat`/`validate:*` 验证。
- 涉及：`apps/wechat-miniapp/miniprogram/` floorplan 相关页面与 `lib/floorplan` 组件、`services/` API 封装。

### LI-4 渲染链路消费用户布局 + 端到端验证

- 状态: ✅ 已完成（2026-07-09，骨架 556389a + spike + 产线化 cf51426）——管线 `_load_layout_overrides` 消费用户覆盖 → `solve_room_layout(fixed_items=)` 钉住重排、失效回退（`rebuild_fixed_items` 与 LI-2 读取共用）。**最后一公里已收口**：真机 spike（`spike_l4_controlnet.py --furniture-style` + `run_l4_ab.py` A→B，四变体）验证——footprint 太轻被无视、filled 实心块被 ultra 当墙柱、**wireframe 钳住家具位置**，双模型 B(wan2.7) 把线框精修成实体家具并保结构（cache-l-8r-02 优秀、cache-l-3r-01 贴墙高家具也 hold 住）。产线化：pipeline solid 控制图按 `render_furniture_control_style` 开关（none 默认逐字节不变 / wireframe 产线配方）叠加求解布局（含覆盖）的家具体块 + 走双模型链；ManagedField 可 admin 覆盖 + 表单。**产品边界**（影响 LI-3 预期）：硬约束保证「大致摆位 + 结构 + 美观」，**不保证家具类型 / 像素级位置**（B 会合理化）。协议与真机判据见 [l4-hard-constraint-spike.md](../../eval/l4-hard-constraint-spike.md) §6。**2026-07-11 逐空间真机产线化收尾**:真机跑通后暴露 wireframe 家具体块经 A（star-3-ultra）残留成黑色空框，而产线 `build_refine` 只说"保持结构不变"→ B（wan2.7）把黑框当结构保留 → **黑框泄漏伪影**（spike 时零伪影用的是无家具 solid，产品化 refine prompt 丢了去线框引导）。修复：refine prompt 加"把黑线框/金属框架/空盒渲成对应实体家具、去框架" + `_REFINE_NEGATIVE` 加线框词（commit bc40dda），客餐厅真机验证黑框消除。见 memory [[per-space-render-l4-gotchas]]。
- 目标：管线布局来源改为"用户覆盖优先、求解器兜底"（对下游 F2/控制图/prompt 透明）；端到端集成测试：覆盖布局 → 控制图家具体块位置与覆盖一致；评测集新增"用户布局忠实率"分项（拖动后的出图是否遵守用户摆位）。
- 涉及：`domains/rendering/pipeline.py`、集成测试、`docs/eval/`。

## 完成定义

- [ ] 用户可在结构图页面拖动家具并成功出图，效果图家具位置与用户摆位一致（评测分项达标）
- [ ] 全链路契约同步完成（OpenAPI、client 再生成、`typecheck:wechat`、契约漂移检查）
- [ ] migration 已跑；`cd apps/api && uv run pytest` 全量通过、ruff 干净
- [ ] 本计划状态与实际进度一致
