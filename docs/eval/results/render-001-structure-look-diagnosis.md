# RENDER-001 Blender 结构观感 EXTEND 诊断

- 日期：2026-07-20
- 范围：仅限 `RENDER-001` spike，不修改正式 SceneCompiler、渲染 worker、API、配额或 selected 资产
- 输入证据：`render-001-remediation-blind/` 失败盲评图、`render-001-structure-extend-blender-smoke-1..17/` 试跑结果
- 历史诊断结论：该轮次当时不能进入 `RENDER-002`；先修复顶面表达和室内机位，再重新执行 Blender 机械复验与人工盲评
- 当前状态（2026-07-21 文档同步）：后续用户验收发现结构观感包仍存在衣柜缺失、床组位置错误和沙发朝向错误，该包已作废；家具权威重设计、fresh 完整基准与最终双盲已将 RENDER-001 更新为 `GO`。见[家具权威重设计](render-001-furniture-authority-redesign.md)、[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)与[渲染器选型决策报告](render-001-renderer-decision.md)。

## 1. 观察结果

1. 修复版盲评中的四张 Blender 图均能正确呈现主要家具、地面和门窗，但房间顶部直接暴露世界背景，墙体顶部和背面形成斜切轮廓，结构观感只有 2.0。
2. `COMPILER-001` preview GLB 当前只包含 floor、wall solids、opening proxy 和 furniture proxy/LOD，没有 ceiling mesh；因此 Blender 不能从输入场景直接得到封闭室内空间。
3. 早期 EXTEND 试跑曾按 floor 包围盒创建单个矩形顶板。该方案会把 L 型房间凹口错误覆盖，并且四顶点大面在当前视角下产生明显三角片和错误遮挡，不能继续使用。
4. 第 13–17 轮将相机进一步压到墙角并缩窄 FOV。第 17 轮只有 2/4 夹具通过机械闸：`living-rect-openings` 门洞投影失败，`bedroom-rect-pbr` floor sample depth 失败；近墙还进入视锥，出现贯穿画面的斜切遮挡。
5. 审查修复版使用的四个旧机位已通过 4/4 机械闸。结构观感修复应以这些已知合法区域为基线，只温和调整目标高度和 FOV，不重新发明机位算法。

## 2. 根因与修复边界

### 2.1 顶面缺失

根因是 spike 输入没有 ceiling 几何，而不是 PBR 材质缺失。修复方式是在 Blender adapter/driver 内，根据已冻结 floor 三角网格和 wall top 高度生成 spike-only ceiling：

- 逐三角复制真实 floor footprint，不使用 AABB 或 overscan；
- ceiling 面法线朝室内；
- 使用独立稳定 semantic/instance ID 并进入 G-buffer ID 映射；
- 只影响 Blender spike，不能回写 SceneSpec、compiled artifact 或生产 compiler。

### 2.2 机位与近墙遮挡

根因是相机离边界过近且视锥切入近墙。修复方式：

- 回到已通过机械闸的旧相机区域；
- 将 target 高度抬到接近自然室内摄影视线，减少俯视和开顶感；
- 适度收窄超广角，但不能牺牲门窗和结构 sample 可见性；
- 不启用实验性的 wall-box → 单面墙替换，避免再次引入顶点排序和错误遮挡。

## 3. 退出条件

- 四个 fixture 均生成真实 footprint ceiling，L 型房凹口不被矩形顶板覆盖；
- Blender smoke 4/4 通过 evaluator，且无残留进程；
- PBR 图不再出现开顶背景、包围盒顶板或近墙大面积斜切遮挡；
- 在该诊断轮次、评分前导出新的仅 Blender 盲评包；人工评分前保持 `EXTEND`，不得宣称 `GO`。
