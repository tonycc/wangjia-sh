# AI-RENDER-620 R0 现状证据与文档真源基线记录

状态: 已完成（2026-07-29；production 当次请求证据移交 R8 真实流程采集）

记录时间：2026-07-29

关联计划：[AI-RENDER-620 真实户型输入保真与三图风格控制整改实施计划](2026-07-29-task-ai-render-620-input-fidelity-style-ref-implementation-plan.md)

## 1. 证据边界

本记录只包含非密钥配置、内容 hash、稳定 ID、类型计数和用户已提供的失败信息。
不记录酷家乐 App Key/Secret、AI 供应商密钥、对象存储签名 URL、用户身份或户型原始
结构正文。

当前可验证范围：

- 本地 Git 工作区与源码。
- 本地 PostgreSQL 中的脱敏配置、模型元数据、StyleTemplate、结构快照类型计数和失败
  场景。
- 用户在当前任务中提供的生产失败日志和问题截图。
- 对真实酷家乐户型 `3fo3xse5bsyc` 的只读结构调用结果仅到达认证失败，不包含结构正文。

当前不可验证范围：

- production 服务器实际运行的 Git SHA、容器镜像 digest、租户数据库覆盖配置和模型实体。
- production job 的完整 `renderer_config_snapshot_json`、SceneSpec、CameraViewport 和
  ControlBundle provenance。
- 酷家乐 `/v2/floorplanstructure/data` 原始 `structureInfos[].tp` 分布。

不得使用本地配置或用户截图冒充上述 production 证据。

## 2. Git 与工作区基线

- 分支：`main`。
- HEAD：`4300be4c3304022a520dd6450241f5c1d9b6cf48`。
- HEAD 时间：`2026-07-29T17:56:16+08:00`。
- HEAD 标题：`Allow path-filtered verification to deploy`。
- R0 取证时工作区共有 56 个已修改或未跟踪路径，包含线索、部署、小程序和渲染等多组
  用户改动；AI-RENDER-620 不得覆盖或回滚这些改动。

关键渲染文件工作区内容 hash：

| 文件 | SHA-256 |
| --- | --- |
| `apps/api/app/integrations/kujiale/real.py` | `4baf3a4511b2dba6e297a40030414c6d0583ee5a35cc1eb3dd6930796a1f1265` |
| `apps/api/app/domains/rendering/control_maps.py` | `25755be89292d1bd164e5136ce8a16aa901b11db1c2e08b815c4979b650025ca` |
| `apps/api/app/domains/rendering/control_bundle.py` | `a2d6e3c1b99002be4c804a02175299c29c3e6f4b7d89b57ae397efa16793a4ff` |
| `apps/api/app/domains/rendering/prompt.py` | `c15f4e4b030c28822c68a24b306d0f8ad50818ea000957d2e8287a11aedb053f` |
| `apps/api/app/integrations/ai_render/capabilities.py` | `ed0ff8bfb2aeadaed452fdebb368a7dcbe2fa64860d1f460ed59d7ff65422b27` |
| `apps/api/app/integrations/ai_render/ali_multimodal.py` | `0b543104e1e4d2eca34a55b2ef630c9f04f89c47111563ed0e975e79153cbe13` |
| `apps/api/app/domains/rendering/config_freeze.py` | `98a47c1902f732fa8b169e7d11fa43bd546970fcf8aa3354c504f9b7deb03d93` |
| `apps/wechat-miniapp/miniprogram/pages/render-space/index.ts` | `add8500b142f59d84a95d75237b112115a0e857f6c144d43ceb5680e075be222` |
| `apps/wechat-miniapp/miniprogram/components/structure-viewer-3d/index.ts` | `ca8175243ba286718527d8dc8602ae124d74ee3aa45b5c2e7fda90f1b52bd22e` |

以上 hash 只用于识别 R0 当时的混合工作区内容，不代表可发布 commit。

## 3. 当前运行能力真相

### 3.1 ControlBundle 与供应商输入

- 当前 schema 是 `control-bundle-v1`。
- `build_control_bundle()` 只构建 `whitebox` 和 `semantic` 两张图。
- `style_ref`、`instance`、`depth` 只有角色词表或目标规格，未进入当前 ControlBundle。
- `ali_multimodal` 当前能力矩阵只放行 `whitebox/semantic`。
- 当前 StyleTemplate 只有文字 Prompt 与 StyleKit；数据库没有版本化风格参考图业务实体。
- 供应商适配器按 `control_maps` 顺序发送多图，但不消费
  `AiRenderControlMap.strength`。

结论：当前实际是双图输入，不是目标规格描述的
`whitebox + semantic + style_ref` 三图输入。

### 3.2 模型与冻结配置

本地 `system_default` 默认主模型的脱敏事实：

- 协议：`ali_multimodal`。
- 模型：`wan2.7-image-pro`。
- 图片尺寸配置：`2K`。
- 验证状态：`passed`。
- `parameters_json` 没有显式 `render_mode`。
- `config_freeze.py` 对缺失值回退为 `render_mode=reference`。

因此当前生产候选代码不能宣称主模型以明确的三图 `edit` 模式运行。

本地 StyleTemplate 共 3 个，均启用且 StyleKit revision 为 1：

- `modern_minimal`。
- `warm_wood`。
- `light_luxury`。

三者均没有风格参考图资产绑定。

### 3.3 质量与恢复模式

代码默认：

- Q0=`enforce`。
- Q1=`enforce`。
- Q2=`shadow`。
- Q3=`shadow`。
- recovery=`off`。

R0 查询发现本地 `system_default` 数据库覆盖为 recovery=`plan_only`。本轮已将默认业务
租户收口为：

- Q2=`shadow`。
- Q3=`shadow`。
- recovery=`off`。

提交后已用新进程重新读取 effective config，结果仍为
Q2=`shadow`、Q3=`shadow`、recovery=`off`。

评测专用租户保留其历史 `plan_only/execute` 快照，不作为普通业务租户配置。

production 数据库覆盖值尚未取得，不能仅凭本地修改宣称 production 已完成收口。

### 3.4 小程序视口

- 小程序结构查看器使用透视相机并按运行时 canvas aspect 计算垂直 FOV。
- 机位缩略图额外固定按 `288 / 180 = 1.6` 做中心裁剪。
- `RenderScene.camera_params` 当前主要冻结 `eye/target`，没有冻结完整 viewport、FOV、
  near/far、像素输出尺寸和裁剪合同。
- 模型图片尺寸由模型参数单独决定，默认 `2K`，没有与 1.6 缩略图形成单一尺寸合同。

结论：即使 `eye/target` 相同，用户预览、控制图和最终结果仍可能拥有不同入镜边界。

## 4. 酷家乐结构证据

### 4.1 代码事实

`RealKujialeAdapter.get_structure_mesh()` 直接用大小写敏感的 `tp` 精确值分类：

- `room` → room。
- `wall` → wall。
- `door/window/opening` → opening。
- 其他全部 → element。

因此 `FloorWindow`、`BayWindow`、`SlidingDoor` 等上游变体会进入 element。

当前未提交的 `control_maps.py` 在下游增加了大小写与字段兜底归一化，但真实适配器已经
先完成错误分流，且结构快照只保存分类后的 `openings/element_mesh_summary`，下游无法
恢复所有上游原始语义。

### 4.2 本地缓存统计

本地数据库：

- 842 个 StructureSnapshot。
- 82 个不同 source plan。
- 已分类 opening：`door=2003`、`window=1912`、`opening=165`。
- element：`pillar=1111`、`beam=166`、`floorHole=165`、`column=1`。

该统计只反映适配器分类后的数据，不能作为上游原始类型分布。

### 4.3 真实接口取证结果

对户型 `3fo3xse5bsyc` 的只读结构调用返回：

- HTTP 400。
- 业务消息：`Auth check failed`。

没有获得结构正文。日志与记录不得保存请求 URL、签名或凭证。

该结果说明本地当前酷家乐结构凭证状态不能用于 R0 原始类型导出；用户已确认生产搜索页面
可返回结果，但搜索成功不能替代结构接口和 production 配置快照验证。

## 5. 未提交渲染改动处置

### 5.1 `control_maps.py` 与测试

改动规模：

- 业务代码 `+41/-8`。
- `test_control_maps.py` `+72`。

处置：`改写后保留`。

保留：

- 供应商类型大小写归一化的意图。
- `windowType/doorType` 字段兜底。
- `FloorWindow/BayWindow/SlidingDoor` 回归样例。

改写：

- 归一化必须前移到 `RealKujialeAdapter` 和版本化 SceneSpec。
- 必须保留 `raw_type/subtype`，不能只压成 `door/window/opening` 后丢失证据。
- 开口必须使用自身 `segmentInfos` 和真实竖向范围，不能用整面墙点集或固定高度替代。
- 现有下游函数作为历史/防御兼容层保留，不能作为 R1 完成依据。

删除：本轮无删除项。

### 5.2 `prompt.py` 与测试

改动规模：

- 业务代码 `+31/-2`。
- `test_render_prompt.py` `+23`。
- `test_render_pipeline.py` `+3`。

处置：`保留并在 R2/R5 收口`。

保留：

- 窗不是门、禁止新增门洞、禁止跨墙角移动的明确约束。
- 相机、透视、画面位置不得漂移的防御性约束。
- 对应负向词和回归测试。

后续收口：

- Prompt 必须从冻结 SceneSpec、CameraViewport 和三图实际角色生成。
- 相机锁定不能替代 R3 的单一视口合同。
- 窗类型语句不能替代 R1 的真实结构归一化。
- Prompt 模板版本和 hash 必须进入任务冻结快照。

删除：本轮无删除项。

### 5.3 验证

执行：

```sh
cd apps/api
uv run pytest \
  tests/domains/test_control_maps.py \
  tests/domains/test_render_prompt.py \
  tests/workers/test_render_pipeline.py -q
```

结果：`86 passed in 101.04s`。

## 6. 用户提供的生产问题证据

### 6.1 失败日志

用户提供的 production 失败样本：

- job `97d7ea24-06d5-405b-b0c6-33607a091cad`，scene
  `5a795f6f-a0c7-4465-bcfa-e554476dc6b6`，次卧，
  `input_control_map_failed`，whitebox 签名 URL 失败。
- job `3cb16405-c30b-444d-95db-3a9ce196c388`，scene
  `4dcb057f-e9ea-49ff-bff2-4eabd863c75d`，客餐厅，
  `input_control_map_failed`，whitebox 签名 URL 失败。

这些 ID 只证明 production 曾执行真实渲染任务，不足以证明当前容器 SHA、模型配置或
问题是否已经在当前 release 中修复。

### 6.2 问题截图内容 hash

| 证据 | 尺寸 | SHA-256 | 问题 |
| --- | --- | --- | --- |
| 当前视角/窗变门结果 | `646×1094` | `d47080ec9fc97ffff7314cd6b86f05d598fb762a737a2535f37ad6be7d0a1a6d` | 效果图视角与缩略图不一致，窗被生成成门 |
| 卧室新增门结果 | `648×1260` | `6209aed59eb9c846a1055b1d836bd4e702f6216f4f0e2be8a091d0dd8a117089` | 墙上新增不存在的门 |
| 家具占满空间结果 | `654×714` | `98fc4d49e750ef5999ec816ea37cf60a408d3cd74cdedf83c2de4e52cf2a4153` | 家具比例过大、空间整体感不足 |
| 用户提供的目标风格参考 | `394×394` | `c4dff4755ff8cf967346b88a999891937a70c5e4b97246c211756612b473365c` | 整体空间、材质和灯光目标 |

截图原文件位于系统临时目录，hash 只用于本轮对账；不将用户图片复制进仓库。

## 7. 文档真源结论

以当前代码和 R0 证据为准：

- AI-RENDER-100 只验证了实际双图多图调用和 bbox；`style_ref` 生产主渲染未验证。
- 当前 ControlBundle 只有 whitebox/semantic，不含 instance/depth/style_ref。
- 新任务家具控制算法版本是 `filled_v3`，不是项目进度中旧写的 `filled_v2`。
- Q3 Pilot 正式记录结论是 `EXTEND`，不是 `GO`。
- RealKujialeAdapter 已接线并可由 `kujiale_mode=real` 选择；Mock 只应描述为测试/演示
  数据源，不能再写成唯一运行数据源。
- 用户已确认生产/体验版存在真实户型搜索和渲染流量；AI-RENDER-610 的 L0 `BLOCKED`
  只能作为历史快照，当前精确 production SHA/config 仍待补证。
- AI-RENDER-620 按最新决定不执行 A/B 或统计准入，功能完成后直接走真实流程实测。

## 8. production 证据的后续采集

本地共有 456 个 RenderJob、842 个 StructureSnapshot，足以支持 R1-R7 的确定性开发与
自动化验证。用户提供的两个 production job ID 以及户型 `3fo3xse5bsyc` 不存在于本地
数据库，因此不能用本地数据复盘那两次 production 请求，但这不影响结构解析和冻结契约
的开发。

以下证据改为在 R8 真实流程实测时从新建任务直接采集：

1. `system_default` 的 Q2/Q3/recovery、默认主模型 protocol/model/image_size/render_mode、
   3 个 StyleTemplate revision/hash。
2. 任一当前 production job 的 renderer snapshot、SceneSpec hash、camera params、
   ControlBundle roles/hash 和实际发包角色。

另需在可用的酷家乐结构凭证下，对至少一个真实户型导出脱敏后的原始
`structureInfos[].tp/type/windowType/doorType` 计数。

边界：

- R1-R7 可以基于本地结构快照、脱敏 fixture、代码事实和自动化测试继续。
- 未到 R8 前不调用 AI 供应商，不把本地结果写成 production 已验证。
- R8 新建真实任务时必须同时保存上述 production 配置、原始类型和 provenance。
