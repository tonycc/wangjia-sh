# QUALITY-001 固定夹具验证报告

- 日期：2026-07-22
- 任务：QUALITY-001 确定性结构与基础图质量闸
- 状态：已完成；自动化、真实 Blender、人工“基础图可独立交付”验收与步骤 6 全量回归均通过

## 0. 范围变更

- 2026-07-22 用户确认将家具关系约束验证移出 QUALITY-001。
- 本任务继续校验 required 家具的权威变换、落地、OBB/SAT 碰撞、实例完整性和可见性。
- `back_to`、`beside`、`faces`、`in_front_of`、`clearance`、门区和通道约束由上游 solver 负责；后续须先扩展并冻结 solver 输出契约，再由独立任务接入质量校验。

## 1. 固定夹具清单

| 夹具 ID | 房型 | 开口 | 家具 | 尺寸 |
|---|---|---|---|---|
| bedroom-rect-pbr | 矩形卧室 | 2 (窗×1, 门×1) | 3 (床, 床头柜, 衣柜) | 1024×1024 |
| bedroom-compact-multi-opening | 紧凑多开口卧室 | 3+ | 3 | 1024×1024 |
| living-rect-openings | 矩形客厅 | 2+ | 2 (沙发, 桌) | 1024×1024 |
| living-l-shape | L 形客厅 | 2+ | 2 | 1024×1024 |

## 2. 自动化验证结果

### 2.1 契约与 schema

- `RENDER_PACKAGE_SCHEMA_VERSION` = 2 ✅
- `QUALITY_EXPECTATION_VERSION` = "quality-expectation-v1" ✅
- `QUALITY_GATE_CONFIG_VERSION` = "quality-gate-config-v1" ✅
- `QUALITY_REPORT_SCHEMA_VERSION` = 1 ✅
- `COMPILER_VERSION` = "scene-compiler-v7" ✅
- 所有 `QualityIssueCode` 均为 hard fail ✅
- 问题码唯一、稳定 snake_case ✅

### 2.2 质量配置与报告

- `QualityGateConfigV1` 默认配置有效 ✅
- 配置 hash 确定性（同输入同 hash）✅
- 阈值变更 → hash 变更 ✅
- `PbrQualityReportV1` canonical JSON 确定性 ✅
- 报告 hash 随输入变更 ✅
- 报告不含时间戳、绝对路径、签名 URL ✅
- checks 按 check_id 排序 ✅

### 2.3 Pre-render gate

- 有效包通过 ✅
- 退化相机（eye==target）拒绝 ✅
- Pydantic 层拒绝重复 semantic code ✅
- 质量期望引用完整性验证 ✅
- 缺失 quality_expectation_version 拒绝 ✅
- 四个固定夹具编译为 package V2 并通过 production pre-render gate ✅
- 四个固定夹具 package hash 重复编译一致 ✅
- checked-in `package-v2.json` 与真实缓存资产、当前 compiler 逐字节一致 ✅

重建命令：

```sh
cd apps/api
.venv/bin/python scripts/build_renderer_fixtures.py --v2-only
```

### 2.4 Post-render gate

- 通用合成 bundle 通过 ✅
- 缺失文件 → BUNDLE_FILE_MISSING ✅
- 损坏 PNG → IMAGE_DECODE_FAILED ✅
- 报告确定性（同输入同报告）✅
- 四个固定夹具逐夹具 post-render gate ✅

### 2.5 错误注入（负例）

| 负例 | 期望问题码 | 结果 |
|---|---|---|
| 纯黑图 | IMAGE_BLANK / IMAGE_EXPOSURE_DARK | ✅ 拒绝 |
| 纯白图 | IMAGE_EXPOSURE_BRIGHT / IMAGE_BLANK | ✅ 拒绝 |
| NaN depth | GBUFFER_NON_FINITE | ✅ 拒绝 |
| 未知 semantic code | SEMANTIC_UNKNOWN_CODE | ✅ 拒绝 |
| 家具像素不足 | FURNITURE_VISIBILITY_TOO_LOW | ✅ 拒绝 |
| 非二值 protect mask | PROTECT_MASK_NON_BINARY | ✅ 拒绝 |
| sample depth 错误 | SAMPLE_DEPTH_ERROR | ✅ 拒绝 |
| sample ID 错误 | SAMPLE_ID_MISMATCH | ✅ 拒绝 |
| sample normal 错误 | SAMPLE_NORMAL_ERROR | ✅ 拒绝 |
| 开口不可见 | OPENING_NOT_VISIBLE | ✅ 拒绝 |
| 开口投影偏移 | OPENING_PROJECTION_ERROR | ✅ 拒绝 |
| 部分出画开口裁剪 | 裁剪 + visible_frac < 1 | ✅ 通过 |
| 家具 forward 不一致 | FURNITURE_FORWARD_MISMATCH | ✅ 拒绝 |
| 家具未落地 | FURNITURE_GROUND_ERROR | ✅ 拒绝 |
| 家具 OBB/SAT 碰撞 | FURNITURE_RELATION_ERROR | ✅ 拒绝 |

家具关系约束负例（back_to/beside/faces/clearance/通道）已移出本任务范围（2026-07-22 用户确认）。

### 2.6 Pipeline 集成

- 质量通过 → candidate asset 创建，quality_check attempt SUCCEEDED ✅
- 质量失败 → 无 candidate asset，quality_check attempt FAILED ✅
- pbr_render attempt 标记 quality_rejected ✅
- quality report hash 写入 provenance ✅
- 幂等复用成功结果 ✅
- feature flag 关闭 → 旧链不变 ✅

### 2.7 真实 Blender 4.5.11 LTS

使用 production `RenderScenePackageV2`、production Blender adapter、六类输出和 production pre/post gate 运行：

```sh
cd apps/api
.venv/bin/python scripts/run_quality_001_blender_acceptance.py \
  --out /private/tmp/quality001-final-20260722-v4
```

| 夹具 | pre | post | 结果 | package hash | bundle manifest hash | quality report hash |
|---|---:|---:|---:|---|---|---|
| bedroom-rect-pbr | PASS | PASS | PASS | `c235c7349c8c56a2` | `cb41299deb31446f` | `d41972f77b7ba986` |
| living-rect-openings | PASS | PASS | PASS | `8fb2bc2188937e8e` | `43a45a384ef4e661` | `4b9c99f576c2aac9` |

- 两个样例均生成 `pbr_base.png`、depth、normal、semantic、instance、protect mask 六类输出 ✅
- 卧室 required 家具：床、床头柜、衣柜均进入实际 instance buffer ✅
- 客厅 required 家具：沙发、茶几均进入实际 instance buffer ✅
- 两个样例均生成 canonical `quality-report.json`，无 hard fail ✅
- package → bundle manifest → quality report hash 链完整 ✅
- 每次运行结束后 adapter healthcheck 均为 `residual_processes=0` ✅
- provenance 与 `quality_check` attempt 的数据库写入语义由 13 个 pipeline 集成测试覆盖；离线真实 Blender 验收不写业务数据库 ✅

最小人工验收图片保留在本次离线输出目录：

- `/private/tmp/quality001-final-20260722-v4/bedroom-rect-pbr/pbr_base.png`
- `/private/tmp/quality001-final-20260722-v4/living-rect-openings/pbr_base.png`

原始 depth/normal/ID buffer 约 24 MiB/夹具，按仓库生成产物约束不提交；可通过上述命令重建，并以本节 hash 对账。

### 2.8 真实引擎发现并修复的问题

1. Blender 4.5 `Camera.view_frame()` 的固定返回顺序为右上、右下、左下、左上；旧 driver 错误解包导致 G-buffer 相对主图发生 90° 转置。现已显式重排，并增加无 Blender 依赖的契约测试。
2. floor/ceiling GLB 节点原点不是表面中心，直接取原点会落在周界墙上。现改为使用实际三角化房间表面的内部三角形质心，兼容凹多边形与 L 形房间。
3. 连续投影点深度与 post-gate 实际读取的像素中心不完全一致。现将样点冻结到像素中心，并以像素射线与目标平面求交生成期望深度，保留既有 5 mm 容差不放宽。
4. 原墙面绑定到深色粗抹灰材质；首次白色修复复用了 `Stucco - White Rough` 源贴图，视觉复核仍有明显抹灰纹理。最终新增语义类别为 `wall` 的 `skfb_white_latex_wall` 变体，并冻结 `white_latex` surface preset：暖白 `base_color_factor`、非金属、哑光粗糙度，渲染时不再采样粗抹灰纹理；源资产与许可证信息仍保留用于审计。
5. 原 production package 没有有效环境光/灯具参数，Blender driver 又使用脱离 StyleKit 的硬编码灯光。现由 compiler 将 StyleKit 意图转换为确定性的环境光、主灯、补光、曝光与 tone mapping，driver 只执行 package 参数。卧室 mean luma 从 `0.2754` 提升到 `0.7220`，客厅从 `0.2048` 提升到 `0.6831`；暗部裁切均为 `0`，亮部裁切分别为 `0` 和 `0.0018`，未放宽 QUALITY-001 阈值。

### 2.9 人工验收结论

- 最终结论：**人工验收通过**（2026-07-22）
- 已确认：空间结构、门窗开口、家具完整性与布局可以识别。
- 有条件通过问题 1 已修复：墙面使用独立的暖白、非金属、哑光乳胶漆 surface preset，不再呈现深色或粗抹灰纹理。
- 有条件通过问题 2 已修复：室内亮度已提升到正常可读范围，真实 Blender post-gate 继续 PASS，未放宽曝光阈值。
- 用户确认：v4 卧室、客厅基础图可以独立交付；QUALITY-001 步骤 5 验收完成。

## 3. 待完成事项

- [x] 四个固定夹具完成 package V2 内存编译、pre-render gate 和 hash 稳定性验证
- [x] 持久化重建四个 fixture package，复核 canonical/hash、相对 URI 和许可证清单
- [x] 四个固定夹具通过 production post-render gate 和范围内错误注入测试
- [x] 卧室 1024 样例通过 production gate
- [x] 客厅 1024 样例通过 production gate
- [x] 六类输出完整、quality report 正确
- [x] hash 链完整；provenance/attempt 由 pipeline 集成测试对账
- [x] 无残留 Blender 进程
- [x] 人工"基础图可独立交付"检查（2026-07-22 用户确认 v4 卧室、客厅最终验收通过）

## 4. 测试统计

- 最新受影响 Python 专项：137 passed, 3 deselected, 26 warnings
- 沙箱外 Blender PBR 节点图回归：3 passed
- 真实 Blender 4.5.11 LTS 验收：卧室、客厅各 1 个，均 PASS
- 后端全量回归：1335 passed, 2 skipped, 35 warnings
- Ruff 与 `git diff --check`：PASS
- Alembic：唯一 head 与当前数据库均为 `260721_render_002`；本任务不涉及数据库结构或 migration
- OpenAPI：重新导出并生成 client，仅包含预期的 `scene-compiler-v6` → `scene-compiler-v7` 默认值更新；api-client/shared-contracts typecheck 与漂移检查通过
- 管理端：typecheck、lint、UI 契约通过；22 files / 75 tests passed
- 微信小程序：typecheck、lint、project/UI 契约通过；1 file / 11 tests passed
- 依赖审计：无 high/critical；1 个既有 ECharts moderate XSS 公告，修复需 breaking 升级到 6.1.0，且本任务未修改依赖或 lockfile，记录为非阻塞遗留风险
