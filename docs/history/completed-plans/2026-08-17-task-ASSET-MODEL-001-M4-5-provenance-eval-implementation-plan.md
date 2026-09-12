# M4-5：provenance + 一致率评测 + 实测 —— 任务级plans

- 任务编号：ASSET-MODEL-001 M4-5（隶属 M4，接续 M4-4）
- 任务名称：provenance 来源留痕增强（D4）+ 固定样本集商品保真一致率评测工具 + 端到端实测收口
- 关联主计划：[M4 AI 控制接入plans §7 M4-5](./2026-08-17-task-ASSET-MODEL-001-M4-ai-control-integration-implementation-plan.md)
- 上游已完成：M4-1～M4-4（绑定穿透/冻结钉定、GLB 栅格化器、control-renderer-v6、appearance_ref 投递）
- 决策（2026-08-17 用户定案）：
  ① **provenance 增强**——`control_maps_sent` 条目补来源语义（appearance_ref 带 slot_id/
  furniture_name/delivery_kind；semantic 图带 real_geometry_slot_ids）；
  ② **开发评测工具**——固定样本集批量跑「派生→编译→渲染→输出」，产出对比图 + 指标表；
  ③ **混合度量**——脚本产出对比拼图 + 颜色/SSIM 等辅助指标供参考，最终以人工逐项「可辨认一致」
  判定为准；
  ④ **本轮交付范围**——provenance + 评测工具 + 样本集跑批；**微信开发者工具端到端实测由用户
  发起**（需真实环境/供应商额度，不在本会话自动完成）。
- **最终修正（2026-08-18 复审）**：过程层 provenance 已落地。
- **验收收口（2026-08-19）**：用户在微信开发者工具验证整条链路渲染效果，结论「基本符合预期」。
  据此放开新任务默认冻结 `control-renderer-v6`；`AI_INTERIOR_CONTROL_RENDERER_V6_ENABLED=false`
  可回退 v5。固定集 CSV `fidelity_rate` 未另填，以本次端到端人工判定为结果层依据。
- **在线闸（2026-08-19）**：`control_renderer_v6_enabled` 默认 true。
- 状态：已完成（2026-08-19；M4-7 / 阶段 B2 仍独立未开始）

---

## 1. 任务目标与范围

M4-5 是 M4 的**退出收口**阶段。§0.2 明确验收分两层：
- **过程层**：`control_maps_sent`/input_hash 记录 `ai_control`/`appearance_ref` 的 content_hash
  （spec §10 红线，不满足不得上线）。
- **结果层**：固定样本集上「输出图家具与绑定商品的一致率」（人工评审 + 可量化指标）——
  **M4 真正的退出标准**。

两层同时通过，才允许把 `ai_ready` 资产接入在线链，并允许 provenance 声称其参与生成。

**本阶段三件事**：
1. **provenance 增强（D4 落地）**：让 `control_maps_sent` 能区分「哪些家具来自真实 artifact」，
   否则踩 spec §10 红线（混合降级是接线初期常态，必须可追溯）。
2. **一致率评测工具**：固定样本集批量渲染 + 产出「输出图 vs 绑定商品 appearance_ref」对比拼图
   + 辅助量化指标（颜色直方图/SSIM 等）+ 人工评审表。
3. **端到端实测**：微信开发者工具实测 B1 效果（**由用户发起**，本会话只备好链路与工具）。

**范围边界**：
- 不改 bundle 结构/协议（M4-3/M4-4 已定）；provenance 是纯增量留痕。
- 评测工具复用现有 eval 体系（`eval_corpus.py`/`build_annotation_sheet.py` 模式），不另起炉灶。
- 样本集需绑定**真实 appearance_ref 资产**（区别于 B1.7 纯几何合成 corpus）；真实资产
  由用户在派生链产出后提供/指定。
- 微信实测需真实环境/供应商额度，本会话不自动执行。

成功标志：
- `control_maps_sent` 条目含来源语义；Q0 对账可区分真几何/footprint、主推/sheet。
- 评测工具可对一批样本产出对比拼图 + 指标表 + 人工评审表（CSV）。
- 端到端链路就绪，可由用户在微信开发者工具实测。

---

## 2. 当前实现现状（以代码为准）

- **provenance 留痕（B1.6 已落地）**：`pipeline.py:705` `sent_map_entries` 记录实发
  `{role, delivery, content_hash}`，写入 `asset.provenance_manifest_json.control_maps_sent`；
  Q0（`quality_rules/q0_input.py`）按它对账 role/delivery/content_hash 三方一致。
- **M4-4 已埋点**：appearance_ref 的 `ControlMapAsset.parameters` 已带 `slot_id`/
  `furniture_name`/`recipe`/`delivery_kind`(primary/contact_sheet)——provenance 增强可直接
  从 `sent.parameters` 提取，无需改 bundle。
- **真几何 vs footprint 未透出**：semantic 图家具层 `_draw_furniture`（`semantic_map.py:500`）
  按 `item.slot_id in furniture_meshes` 逐实例混绘，但该「哪些 slot 用了真几何」信息留在
  函数内部，未写入任何留痕。pipeline 已知 `furniture_meshes` 与 `layout`，可在 semantic 图的
  parameters 记录 `real_geometry_slot_ids`。
- **现有 eval 体系**：`scripts/eval_corpus.py`（确定性合成几何 corpus，B1.7）、
  `build_annotation_sheet.py`（双评分员 CSV + 仲裁）。均针对**几何/技术质量**，未绑定真实
  商品资产；M4-5 商品保真评测需新增「绑定 appearance_ref 资产」的样本与对比维度。

---

## 3. 涉及文件

| 模块 | 文件 | 改动 |
| --- | --- | --- |
| provenance | `app/domains/rendering/pipeline.py` | semantic 图 parameters 记 real_geometry_slot_ids；sent_map_entries 携带来源语义 |
| provenance 结构 | `app/domains/rendering/control_bundle.py` | semantic asset 装配时接收 real_geometry 清单（经 parameters） |
| 评测工具 | `apps/../development/api-integration/scripts/` 新增 `run_appearance_fidelity_eval.py` 等 | 固定样本集批量渲染 + 对比拼图 + 指标 + 评审表 |
| 评测对比 | `apps/../development/api-integration/scripts/` 新增 `build_appearance_fidelity_sheet.py` | 输出图 vs appearance_ref 对比拼图 + 人工评审 CSV |
| 测试 | rendering 相关 | provenance 来源语义、Q0 对账兼容 |

---

## 4. 开发步骤

### 步骤 1：semantic 图 provenance 记真几何来源（D4）
- pipeline 已知 `furniture_meshes`（真几何 slot 集合）与 `layout.items`（全部 slot）。
- semantic asset 的 `ControlMapAsset.parameters` 增 `real_geometry_slot_ids`（用了真几何的
  slot 列表，排序确定性）与 `footprint_slot_ids`（回退 footprint 的 slot 列表）。
- 实现：build_control_bundle 增 `real_geometry_slot_ids: tuple[str,...]` 参数，写入 semantic
  asset parameters（该信息 pipeline 持有，无需改 `_draw_furniture`）。

### 步骤 2：sent_map_entries 携带来源语义
- `sent_map_entries`（pipeline.py:705）每条目除 role/delivery/content_hash 外，并入
  `sent.parameters` 的来源字段（appearance_ref 的 slot_id/furniture_name/delivery_kind/recipe；
  semantic 的 real_geometry_slot_ids/footprint_slot_ids）。
- 保持向后兼容：Q0 对账只读 role/delivery/content_hash，新增字段不影响既有对账。

### 步骤 3：一致率评测工具（批量渲染 + 对比拼图）
- [x] `scripts/run_appearance_fidelity_eval.py`：对固定样本集按 derive→compile→render
  编排，收集输出图 + 各家具 appearance_ref，写出 sheet CLI 可消费的 `sheet_manifest.json`。
  当前 CLI 仅 `--stages fake`（读目录中已有 appearance_ref / 源文件，渲染为目录中的
  `output_image` 或确定性占位 PNG）。真实 Blender 派生与供应商渲染不在脚本内嵌。
- [x] `scripts/build_appearance_fidelity_sheet.py`：把已有输出图 + appearance_ref 拼成对比图，
  生成人工评审 CSV。
- [x] 辅助量化指标：颜色直方图/SSIM 近似，供人工参考（非判定依据）。

### 步骤 4：测试 + 全量验证
- provenance 来源语义单测（semantic 真几何清单、appearance_ref 来源字段进 sent_map_entries）。
- Q0 对账兼容性回归（新增字段不破坏既有对账）。
- 评测工具的拼图/CSV 生成单测（确定性）。
- 全量 pytest + ruff。

### 步骤 5：端到端实测准备（用户发起）
- 备好微信开发者工具实测链路说明；真实样本集与供应商额度由用户准备。
- 本会话不自动执行实测。

---

## 5. 验证方式

```bash
cd apps/api && uv run pytest tests/domains/rendering -q
cd apps/api && uv run pytest            # 全量
cd apps/api && uv run ruff check .
```

- provenance：`control_maps_sent` 条目含 real_geometry_slot_ids / appearance 来源字段；
  Q0 对账仍通过。
- 评测工具：同输入必同对比拼图/CSV（确定性）。

---

## 6. 影响面与上下游

- **上游依赖**：M4-4（appearance_ref parameters 已带 slot_id/delivery_kind）。
- **下游影响**：M4-7/B2 扩 depth/normal 时 provenance 同口径扩展。
- **契约影响**：`control_maps_sent` 条目**增量**加字段（向后兼容，Q0 只读三元组）；
  不改 API request/response、数据库表结构、bundle schema/renderer 版本。
- **数据依赖**：一致率评测需真实 appearance_ref 资产样本——**由用户在派生链产出后提供**；
  纯合成 corpus（B1.7）不含真实商品外观，不能替代。

---

## 7. 风险

| 风险 | 说明 | 缓解 |
| --- | --- | --- |
| 真实样本集缺失 | 商品保真评测必须绑定真实 appearance_ref 资产，合成 corpus 不含 | 用户提供/指定样本；工具先就绪，样本到位即跑批 |
| 一致率偏人工 | 「可辨认一致」无量化金标准 | 混合度量：辅助指标供参考，人工逐项判定为准；双评分员 + 仲裁复用现有模式 |
| provenance 字段膨胀 | sent 条目加字段影响存储/对账 | 仅增量、向后兼容；Q0 不读新字段 |
| 实测环境依赖 | 微信实测需真实环境/供应商额度 | 本会话只备链路，实测由用户发起；效果不达标不上线 |

---

## 8. 实施记录（2026-08-17，M4-5 已交付）

**实现要点**

- **provenance 来源语义（D4 落地）**：
  - semantic 图 `ControlMapAsset.parameters` 增 `real_geometry_slot_ids`/`footprint_slot_ids`
    （排序确定性）——逐实例区分真几何 vs footprint（spec §10 红线）。
  - `pipeline.sent_map_entries` 每条目在三元组（role/delivery/content_hash）外增 `source` 块，
    并入 appearance_ref 的 slot_id/furniture_name/delivery_kind(primary/contact_sheet)/recipe/
    source_content_hash/object_path 与 semantic 的真几何/footprint 清单。Q0 只读三元组，向后兼容。
- **重构（生产/回放同口径）**：`_load_furniture_meshes`/`_load_appearance_refs`/
  `_geometry_source_slots` 提取为 `pipeline.py` 模块级函数（storage 参数化），实例方法保留薄包装。
- **修复回放对账缺口（关键）**：`workers/quality_tasks.py` 的 Q0 回放重建此前**未传**
  `furniture_meshes`/`appearance_*`/real/footprint slots，导致重建 bundle_hash 与生产实发口径漂移、
  误报 `quality_input_bundle_mismatch`。已补齐为与生产同口径（共用模块级装载函数）。这同时修复了
  M4-2/M4-4 引入的隐性对账缺口（此前测试场景未绑资产才未暴露）。
- **一致率评测工具（混合度量）**：
  - `scripts/appearance_fidelity.py`（纯函数核心库）：对比拼图 `build_fidelity_sheet_image`
    （确定性网格、slot_id 字典序、无字体纯图）、辅助指标 `color_histogram_correlation`/
    `mse_similarity`（**仅供人工参考，不作判定阈值**）、评审行 `review_rows`（score 留白待人工）、
    `fidelity_rate`（一致率=评1/已评，无已评返回 None）、`case_content_hash`（对账/复现）。
  - `scripts/build_appearance_fidelity_sheet.py`（CLI 壳）：从样本 manifest 收集输出图 +
    appearance_ref，产出对比拼图 PNG + 评审 CSV（复用 annotation sheet 模式，脱敏 alias）。

**验证结果**

- 新增 `tests/scripts/test_appearance_fidelity.py`（8 项）：拼图确定性（顺序无关）、指标
  （同色=1/异色更低）、评审行排序+留白、一致率计数、content_hash 确定性。
- `test_glb_rasterizer.py` 增 2 项：`_geometry_source_slots` 真几何/footprint 拆分、semantic
  asset 携带来源 provenance（排序确定性）。
- `test_pipeline_quality_provenance.py` 断言更新：sent 条目允许 `source` 块，且 semantic 必带
  real/footprint 清单。
- `test_ai_render_capabilities.py` 断言同步：`CONTROL_MAP_ROLES`/`ali_multimodal.roles` 含
  appearance_ref（M4-4 漏跑的 integrations 快照，本次补齐）。
- CLI 端到端验证：临时 manifest → 产出对比拼图 PNG + 评审 CSV（含辅助指标、score 留白）。
- `pytest`（apps/api 全量）：**2377 passed** + 2 个能力断言快照修复后 **全绿**；
  rendering+scenes 781 passed；`ruff check .` All checks passed；ReadLints 无错误。

**影响确认**

- `control_maps_sent` 条目**增量**加 `source` 块（向后兼容，Q0 只读三元组）；不改 API/数据库/
  bundle schema/renderer 版本。
- semantic asset parameters 增 real/footprint → bundle_hash 变化（正常，provenance 留痕）；
  生产与回放同口径，对账一致。

---

## 8.1 冻结产物完整性加固（2026-08-18，P2-5/P2-7 修复）

在 M4-5 provenance 基础上，针对「消费冻结产物前不核 content_hash」「`asset_bindings_hash`
不可校验」「ai_control 回退无告警」三项加固：

- **P2-7 统一冻结产物读取器**（`pipeline.read_frozen_artifact`）：所有冻结产物（ai_control
  GLB、appearance_ref 图、contact sheet 源图）消费前经同一读取器——流式读 + SHA-256 核
  `content_hash` + `byte_size` 上限校验，不相信裸 object_path。异常分类：对象 404
  （`StorageObjectNotFoundError`，确定）/ 5xx/超时（`StorageBackendError`，瞬时，上抛交
  worker 重试）/ hash 或大小不符（`FrozenArtifactHashMismatchError`，确定）。禁止 hash 不符
  后 re-resolve 当前 active artifact——冻结 path/hash 不得漂移。
  - `ArtifactRefSnapshotV1`/`SlotArtifactRef` 新增 `byte_size`（可选），freezing 从
    `DesignAssetArtifact.byte_size` 填充；旧构造不传默认 `None`（跳过大小校验，仍核 hash）。
- **ai_control 装载（P1-6f/P2-7b）**：`_load_furniture_meshes_from_storage` 走
  统一读取器；hash 不符 / 404 / GLB 解析失败一律 fail-closed（禁止静默回退 footprint）；`StorageBackendError` 上抛重试。
  appearance_ref 不走回退——它参与 prompt 图序，失败必须 fail-closed（见 M4-4 §9）。
- **P2-5 移除 `CreateRenderJobRequest.asset_bindings_hash`**：该字段无法对应可靠服务端真值
  （客户端传值不可校验，形同虚设）。整包 hash 由编译器 `PreviewManifest.asset_bindings_hash`
  承载并在编译期校验（`PreviewAssetBindingsHashMismatchError`），渲染请求侧删除。
  **API 契约变更**：删字段属破坏性变更，已重新导出 OpenAPI + 重新生成 `packages/api-client`
  类型（漂移检查 + typecheck 通过）。小程序契约包固定精确版本，升版时同步移除该字段引用。
- **P2-5b 所见绑定缺 slot fail-closed**：`_resolve_scene_slot_bindings` 新增校验——客户端
  提供了 `asset_bindings`（非空）就必须覆盖所有 layout slot；缺 slot 不再静默 re-resolve
  （所见非所得），抛 `SceneSpecFreezeError("asset_binding_incomplete", ...)` 要求刷新预览重发
  完整绑定。未提供（空）仍走增量 re-resolve（向后兼容）。

**验证**：`test_appearance_ref.py` 增 hash 不符/404/瞬时错误/footprint 回退用例；全量
`pytest`：**2396 passed**；`ruff check .` All checks passed；OpenAPI 导出 + API client
生成 + 漂移检查 + typecheck 全部通过。

## 8.2 评测 runner（2026-08-19）

补齐 `scripts/run_appearance_fidelity_eval.py`：

- `appearance_fidelity.parse_eval_catalog` / `run_fidelity_eval`：目录按 `case_alias` 排序，
  拒绝身份字段；每个 case 强制 derive→compile→render；写出 `cases/<alias>/output.png`、
  `cases/<alias>/refs/<slot>.webp` 与 `sheet_manifest.json`（sheet CLI 原契约）。
- CLI `--stages fake`：读取目录中的源文件与 appearance_ref；渲染优先用目录 `output_image`，
  否则写确定性占位 PNG。真实 Blender / 供应商调用不在脚本内嵌。
- 单测 `tests/scripts/test_run_appearance_fidelity_eval.py`：别名排序、身份字段拒绝、
  三阶段调用顺序、缺 ref fail-closed、CLI 产物可被 sheet CLI 消费。

**验证**：`uv run pytest tests/scripts/test_run_appearance_fidelity_eval.py tests/scripts/test_appearance_fidelity.py -q` → **12 passed**；相关 ruff 通过。

## 9. 微信开发者工具端到端实测（用户发起）

过程层与 fake runner 已就绪；结果层仍缺真实样本跑批（见 §10）。实测由用户在真实环境发起，步骤：

1. **备样本**：在派生链产出若干绑定 `ai_control`+`appearance_ref` 的真实商品资产（`ai_ready`）。
2. **建场景**：小程序内用这些资产布置客厅/卧室，确认预览绑定（所见）。
3. **提交渲染**：携带所见绑定引用（M4-1 `asset_bindings`）提交渲染 job。
4. **核对过程层**：渲染完成后查 `asset.provenance_manifest_json.control_maps_sent`——
   semantic 图 `source.real_geometry_slot_ids` 应列出绑了 ai_control 的 slot；appearance_ref
   条目应带 slot_id/furniture_name/delivery_kind；`attempt.input_hash` 与实发口径一致（Q0 对账通过）。
5. **核对结果层**：用 `scripts/run_appearance_fidelity_eval.py` 收集输出图 + appearance_ref
   （真实输出填入目录 `output_image`），再以 `scripts/build_appearance_fidelity_sheet.py`
   生成对比拼图 + 评审 CSV，人工逐项评「可辨认一致」（1/0），`fidelity_rate` 汇总一致率。
6. **收口**：过程层 + 结果层（§0.2）同时通过，才允许放开在线链并允许 provenance 声称参与生成；
   不达标则按 §10 风险表回退（保留 control-renderer-v6 切换开关）。

## 10. 待验收项（2026-08-19 已收口）

1. ~~实现并验证 `scripts/run_appearance_fidelity_eval.py`~~（2026-08-19：fake 三阶段编排
   与 sheet manifest 契约已落地；见 §8.2）。
2. ~~真实样本结果层验收~~（2026-08-19：用户在微信开发者工具验证整条链路，结论「基本符合预期」；
   未另填固定集 CSV `fidelity_rate`）。
3. ~~微信开发者工具端到端实测（§9）~~（同 2）。

已据此将新任务默认冻结改为 v6。阶段 B2（M4-7 全量控制图）仍独立。
