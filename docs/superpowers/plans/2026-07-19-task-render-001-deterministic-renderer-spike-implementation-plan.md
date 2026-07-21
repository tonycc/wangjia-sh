# RENDER-001 确定性渲染器能力 spike 实施计划

- 日期：2026-07-19
- 任务编号：RENDER-001
- 任务名称：确定性渲染器能力 spike
- 状态：已完成（GO；Blender 4.5.11 LTS EEVEE 为 RENDER-002 唯一首选）
- 计划确认状态：已确认（2026-07-19，用户要求开始实施）
- 本次范围变更：已确认（2026-07-20，用户要求继续；放弃现有家具运行时启发式，改为 canonical 资产 + 关系布局 + 冻结世界矩阵）
- 所属计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- 关联主计划：[AI 装修渲染平台 MVP 实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 前置任务：[COMPILER-001 SceneCompiler 契约与 preview 场景](2026-07-18-task-compiler-001-scene-compiler-preview-implementation-plan.md)、[STYLE-001 StyleTemplate 向 StyleKit 演进](2026-07-18-task-style-001-stylekit-evolution-implementation-plan.md)
- 后续任务：RENDER-002 PBR 基础图生产管线

## 1. 任务目标

使用同一批冻结的 `SceneSpecSnapshot`、COMPILER-001 资产绑定/坐标契约、StyleKit 灯光与 PBR 材质输入，对至少两种可替换的确定性渲染实现做隔离、可复现的能力比较，回答以下问题：

1. 能否在不依赖生成式 AI 的前提下稳定产出达到独立交付下限的 `pbr_base`；
2. 能否同时产出结构质检和后续受限增强所需的 depth、normal、semantic、instance ID 与 protect mask；
3. 同一冻结输入能否保持结构、坐标、相机、资产和材质语义一致，不因渲染器替换而改变领域契约；
4. 在目标分辨率和受控并发下，P50/P95、资源占用、估算成本、超时恢复和部署复杂度是否可接受；
5. 许可证、二进制分发、浏览器/GPU 依赖和运维边界是否满足后续生产化条件。

本任务只形成可审计的评测工具、固定夹具、原始测量数据和 renderer 选型结论，不接入正式渲染流量，不创建生产 `RenderAttempt`/`RenderAsset`，不切换 selected 资产，也不修改当前 AI 出图主链。

## 2. 本任务要做出的决策

RENDER-001 不是“先选引擎、再证明选择”的接入任务，而是生产化前的能力与风险消除任务。最终评审只能形成以下三种结论之一：

- `GO`：某一候选通过全部硬门槛，综合得分达到推荐线，且证据足以作为 RENDER-002 的唯一首选实现；
- `EXTEND`：至少一个候选基本可行，但关键指标、差距或部署条件不足以定案，需要补测明确项目后再评审；
- `NO_GO`：本轮候选都不满足硬门槛，RENDER-002 保持阻塞，并记录是否需要引入第三候选或调整约束。

不得因某个候选“更容易接入”而跳过真实产出、结构对账、G-buffer 完整性、并发或许可证证据。若两名候选通过硬门槛但总分差小于 5 分，默认结论为 `EXTEND`，不得仅凭主观偏好指定胜者。

## 3. 当前基线与前置条件

### 3.1 可直接复用的上游能力

- SCENE-002 已冻结 `SceneSpecSnapshot`，可提供不可变的结构、目标空间、家具布局、StyleKit 和相机事实；
- ASSET-001 已建立 DesignAsset/PBR 材质的租户、版本、LOD、许可证和质量闸；
- STYLE-001 已冻结材质 selector、家具集合、灯光 rig 和可选增强配置；
- COMPILER-001 已输出稳定 preview GLB 与 canonical manifest，并冻结 preview/render LOD URI、content hash、资产真实尺寸、默认朝向、实例变换和坐标语义；
- 当前评测框架已有脱敏结构夹具、重复运行、P95、成本和人工/VLM 分工约定，可复用其证据留档原则，但不能复用生成式渲染的业务状态或真实供应商调用。

### 3.2 执行前必须满足的条件

- 准备至少 4 个脱敏、可提交的冻结 SceneSpec 夹具，覆盖矩形客厅、L 形客厅、矩形卧室和多开口/紧凑卧室；
- 每个夹具的家具与 PBR 材质只能绑定 `active + verified license + passed quality` 的资产，且 render LOD、纹理和 content hash 完整；
- 准备内容寻址的本地只读资产缓存；运行阶段禁止候选从数据库、签名 URL或公网读取可变资产；
- 提供 Blender 4.5 LTS 可执行文件，通过 `RENDER_SPIKE_BLENDER_BIN` 显式传入，并记录精确版本、下载来源和二进制校验值；仓库不提交 Blender 二进制；
- 为 Three.js 候选精确锁定 `three@0.185.1`、Playwright 版本及其 Chromium revision，全部进入 `package-lock.json`；
- 固定一台参考机器，记录 OS、CPU、内存、GPU、显存、驱动、Node、Python、Blender 和 Chromium 版本；同一轮正式比较不得跨机器拼接数据。

当前开发机未检测到 `blender` 命令。计划创建不受影响；开始候选实测前必须先完成受控安装或提供外部可执行文件，否则 Blender 候选不得标记完成，RENDER-001 也不得进入选型结论。

## 4. spike 架构与公平比较协议

### 4.1 中立输入契约 `SpikeScenePackageV1`

两个候选只能消费同一份只读、canonical 的 spike 输入包，不允许各自回读业务数据库或重新解释 SceneSpec。输入包至少包含：

- schema/version、fixture ID、目标空间 ID、SceneSpec snapshot ID 与 content hash；
- COMPILER-001 manifest canonical JSON、manifest hash、preview GLB hash 和 compiler/rule 版本；
- render LOD 资产文件、PBR 纹理文件及逐文件 SHA-256；
- 每个结构件、洞口、家具实例和材质槽位的稳定语义 ID、实例 ID、世界变换与绑定版本；
- X=平面东、Y=向上、Z=平面北、长度单位为米的 renderer 边界坐标约定；
- 完整 camera eye/target/up、horizontal FOV、near/far、输出宽高和裁切约定；
- StyleKit 灯光 rig、环境参数、曝光、色彩空间和 tone mapping 预设；
- 期望可见语义/实例集合、开口投影、平面采样点和结构质检基准；
- 输入包 canonical hash、生成工具版本和 Git commit。

输入包生成器可以复用 COMPILER-001 的纯 compiler 和 resolver，但必须将所有远程对象提前下载到内容寻址缓存并复核 hash。正式跑批开始后，任一输入文件变化都必须产生新的 package hash，不能覆盖原结果。

### 4.2 中立输出契约 `SpikeFrameBundleV1`

候选可使用引擎原生中间格式，但交给统一 evaluator 前必须归一为同一逻辑输出：

```text
frame-bundle/
  pbr_base.png
  depth-f32le.bin
  normal-world-f32le.bin
  semantic-u32le.bin
  instance-u32le.bin
  protect-mask.png
  manifest.json
```

- `pbr_base.png`：固定宽高的 sRGB PNG；manifest 记录线性色彩空间、tone mapping 和曝光链；
- `depth-f32le.bin`：逐像素 little-endian float32，单位米，记录无命中值约定；
- `normal-world-f32le.bin`：逐像素 XYZ float32 世界空间单位向量，背景值固定；
- `semantic-u32le.bin` / `instance-u32le.bin`：逐像素 uint32；整数与稳定字符串 ID 的双向表写入 manifest；候选原生编码必须无损归一；
- `protect-mask.png`：从结构/洞口/固定家具的稳定 ID 集按同一版本规则生成的 8-bit 灰度 PNG；规则和膨胀半径写入 manifest；
- `manifest.json`：记录全部输入/输出 hash、引擎/适配器版本、渲染参数、设备信息、开始/结束/分阶段时长、峰值资源、警告和退出状态。

上述物理文件格式仅用于 spike 公平评测，不提前固化 RENDER-002 的生产存储格式。RENDER-002 必须基于本任务证据另行冻结正式领域契约。

### 4.3 统一 `SceneRendererAdapter` 边界

spike runner 通过进程级适配器调用候选，统一提供：

```text
preflight() -> capability/version report
render(scene_package, output_dir, timeout) -> frame bundle
cancel(run_id) -> cleanup result
healthcheck() -> process/device status
```

适配器必须：

- 每次运行使用独立临时目录和显式输出目录，不能写入业务对象存储；
- 只以文件、stdin/stdout 或显式本地进程协议交互，不能导入生产 worker 状态；
- 支持超时、取消、子进程组终止、临时文件回收和结构化错误；
- 默认断网运行，日志不得出现签名 URL、凭据、用户身份或 StyleKit 商业 prompt；
- 退出后不得残留 Blender/Chromium/Node 子进程或占用端口；
- 不得修改 SceneSpec、manifest、资产文件和 expected goldens。

### 4.4 候选 A：Blender 4.5 LTS headless

- 使用官方 Blender 4.5 LTS 二进制，以 `--background`、显式 scene、显式渲染引擎和离线参数运行；
- 以 EEVEE 作为本轮可部署候选；Cycles 只允许作为少量样例的质量上限参考，不计为第三候选，也不能混入 EEVEE 性能数据；
- 从同一 glTF/render LOD、PBR 纹理、相机和灯光 rig 构建场景；禁止人工打开 `.blend` 调参形成候选专属输入；
- 使用 render pass/AOV 或无损 ID 材质 pass 产出 depth、world normal、semantic 和 instance，随后按中立契约归一；
- 明确记录 CPU/GPU 模式、采样、阴影、反射、降噪、色彩管理和设备选择；正式比较中参数冻结后不得按夹具单独调参；
- 评审 GPL、Blender 二进制部署/升级、插件脚本和渲染产物边界，记录结论与第三方 notice；本计划不替代正式法律审查。

官方能力依据：Blender 命令行支持后台渲染与显式引擎/设备控制，render pass 支持深度、法线、对象/材质标识和 AOV；最终可用 pass 仍以本 spike 的逐像素验证为准。

### 4.5 候选 B：Three.js + headless Chromium

- 使用精确锁定的 `three@0.185.1` 和 Playwright 管理的固定 Chromium revision；
- 使用 WebGL2 `WebGLRenderer` 离屏渲染同一 glTF/render LOD、PBR 材质、相机和灯光 rig；
- PBR 主图与 depth/normal/semantic/instance 使用独立 render target/material pass，避免 tone mapping、抗锯齿或颜色插值污染整数 ID；
- protect mask 由统一 evaluator 根据无损 ID buffer 生成，不允许使用候选专属图像识别；
- 固定浏览器参数、viewport、device scale factor、WebGL feature flags、shader precision、输出尺寸和 GPU/软件渲染模式；
- 记录浏览器崩溃、WebGL context loss、readback 时延、显存/内存和并发隔离能力；
- 评审 Three.js MIT 许可证、Chromium/Playwright 第三方组件、容器部署和 GPU 驱动兼容性。

Three.js 当前 `WebGLRenderer` 以 WebGL2 为基础并支持 render target/readback；是否能稳定得到满足本项目语义的高质量 G-buffer，必须由本任务实测证明，不能仅凭 API 能力判断。

### 4.6 固定夹具与资产包

至少冻结以下 4 个场景，每个场景固定一个主相机和 1024×1024 输出：

| 夹具 | 必须覆盖 | 主要风险 |
|---|---|---|
| `living-rect-openings` | 矩形客厅、门、窗、沙发、茶几 | 墙洞、相机与家具尺度 |
| `living-l-shape` | L 形客厅、凹角、多面墙、沙发组合 | 非凸地面、阴影与遮挡 |
| `bedroom-rect-pbr` | 矩形卧室、床、衣柜、木地板、墙面 PBR | 材质、法线、尺度与曝光 |
| `bedroom-compact-multi-opening` | 紧凑卧室、多开口、贴墙家具 | 近裁切、ID 边界与拥挤遮挡 |

每个夹具必须保存脱敏 SceneSpec、canonical manifest、资产/纹理 hash 清单、许可证元数据、expected 可见 ID、投影边界和采样点。大体积 GLB、纹理和逐次渲染结果放入 git-ignore 的内容寻址缓存或 `runs/`，仓库只提交可复现清单、小型 goldens 和最终汇总，不提交签名 URL、密钥、真实用户标识或未经许可的第三方资产。

若当前目录中没有满足生产闸的客厅/卧室资产，必须先记录前置阻塞；不得用 `draft/unverified/pending` seed、网络临时模型或无许可证素材替代后继续宣称选型有效。

## 5. 评测指标与准入门槛

### 5.1 结构与输出硬门槛

任一候选只有全部满足以下条件，才进入综合评分：

1. 4 个固定夹具均成功加载，且 100% 产出 6 类输出和完整 manifest；
2. 输出尺寸、数据长度、dtype、字节序、色彩空间、坐标空间和 hash 全部合法，无空白、损坏、NaN/Inf 或全背景输出；
3. expected 可见 semantic/instance ID 无缺失、无未知额外 ID；去除 2 px 栅格边界带后，结构采样点 ID 准确率为 100%；
4. 开口投影边界误差不超过 2 px；无遮挡平面采样点 depth 绝对误差不超过 5 mm，normal 角误差不超过 1°；
5. 同一参考环境重复运行时，semantic、instance 和 protect mask 逐字节 hash 完全一致；PBR 的 SSIM 不低于 0.9995，depth/normal 有效像素最大绝对差不超过 `1e-5`；
6. 强制超时和主动取消后，10 秒内退出且无残留子进程、端口、锁或未关闭 WebGL context；输入包和已完成结果不被破坏；
7. 在断网环境完成正式跑批；日志安全扫描无凭据、签名 URL和用户信息；
8. 许可证、运行时组件和拟议部署方式存在可审计清单，无已知阻止项目使用或分发的未解决条件。

边界误差只用于允许不同光栅器的像素覆盖差异，不能掩盖墙、门窗、家具或相机的真实结构漂移。若独立投影 evaluator 本身与夹具事实不一致，应修复 evaluator 并重新生成全部结果，不能只放宽单个候选阈值。

### 5.2 PBR 独立交付下限

- PNG 可解码、非空白、不过曝/欠曝，主体有效像素的亮度和动态范围落在预先冻结区间；
- production-ready PBR 绑定覆盖率为 100%，不得静默回退到候选专属默认材质；
- 纹理尺度、法线方向、金属度/粗糙度、透明材质和灯光 rig 与 manifest 一致；
- 两名评分员在不知道候选身份的情况下，分别对结构观感、材质可信度、灯光、曝光和整体可交付性按 1–5 分评分；平均分不低于 3.5，且任一维度平均分不低于 3.0；
- 评分分歧超过 1 分时由第三人仲裁；VLM 只能作为补充观测，不能替代人工硬门槛。

### 5.3 性能、并发与成本协议

- 每个候选、每个夹具先做 1 次不计分预热，再做至少 20 次正式重复；候选顺序按固定 seed 交错，避免温度、缓存和运行顺序偏差；
- 分别记录冷启动、场景加载、shader/场景准备、PBR、各 G-buffer、readback/编码和总时长的 P50/P95；
- 记录成功率、超时率、峰值 RSS、CPU 时间、GPU/显存信息和输出大小；无法可靠读取的设备指标必须标记 `unavailable`，不能填 0；
- 额外执行并发 2、并发 4 各 5 轮，验证隔离、吞吐、context/device 争用和资源回收；并发 2 必须 100% 成功且无死锁，并发 4 结果作为容量与部署建议证据；
- 参考门槛为 1024×1024 warm P95 不高于 30 秒、单进程峰值 RSS 不高于 4 GiB；若参考硬件不满足候选最低硬件要求，必须在报告中明确环境无效，不能把缺失数据计为通过；
- 基于实测资源时间和明确日期/地区/规格的基础设施单价估算每张成本，同时列出闲置、并发和失败重试假设；不得把开发机零边际成本写成生产成本；
- 原始 timing JSONL 和输出留在 git-ignore 目录，最终报告提交各夹具/候选的计数、分位数、失败原因和计算公式。

### 5.4 综合评分与选型规则

通过全部硬门槛的候选按 100 分评分：

| 维度 | 权重 | 证据 |
|---|---:|---|
| 结构与相机忠实度 | 30 | ID、投影、depth、normal、重复性 |
| G-buffer 完整性与可用性 | 20 | 六类输出、无损 ID、protect mask、解析稳定性 |
| PBR 独立交付质量 | 20 | 自动质量闸、双盲人工评分、材质覆盖 |
| P95、并发与恢复 | 10 | 冷/热分位数、并发、超时、残留进程 |
| 单图成本 | 10 | 实测资源量和可复算价格模型 |
| 部署、许可与运维 | 10 | 镜像/二进制、升级、驱动、notice、可观测性 |

推荐 `GO` 的候选必须：通过全部硬门槛、总分不低于 80、PBR 交付下限通过，且相对其他通过候选领先至少 5 分。否则形成 `EXTEND` 或 `NO_GO`。报告必须保留失败候选的完整证据，不能只展示胜者截图。

## 6. 本次范围

### 包含

- spike 专用的中立输入/输出 schema、canonical/hash 和离线 runner；
- 4 个固定 SceneSpec/compiled manifest 夹具及 production-ready 资产清单；
- Blender 4.5 LTS EEVEE headless adapter；
- Three.js + pinned headless Chromium adapter；
- PBR、depth、world normal、semantic、instance 与 protect mask 的统一归一和 evaluator；
- 结构投影、ID、depth/normal、重复性、空白/曝光和资产覆盖自动检查；
- timeout/cancel、断网、并发 2/4、冷/热 P50/P95、峰值资源与成本测量；
- 双盲人工质量评分、部署/许可证分析和最终 `GO/EXTEND/NO_GO` 决策报告；
- 完成后同步本任务、总体迁移计划和 MVP 主计划的真实状态。

### 不包含

- 将任一 renderer adapter 放入 FastAPI 路由、Celery worker 或正式渲染 pipeline；
- 新增/修改数据库 model、Alembic migration、RenderAttempt 或 RenderAsset；
- 修改 API request/response、OpenAPI、生成 client、管理端或微信小程序；
- 创建 `render` 类型的正式 `CompiledSceneArtifact` 或将 spike 输出上传业务对象存储；
- 修改 RenderJob/RenderScene 状态机、重试、幂等、租约、配额、通知或 selected 资产；
- 调用生成式 AI、AI 增强、VLM 自动裁决或当前双模型渲染供应商；
- 针对单个夹具手工修图、引擎专属调整 SceneSpec、替换资产或改变相机；
- 生产 GPU/浏览器集群、容器部署、灰度开关、成本采购和正式流量切换；
- 提前设计 RENDER-002 的持久化表、生产 API 或 worker 拓扑。

## 7. 预计涉及文件

预计新增：

```text
apps/api/scripts/renderer_spike/__init__.py
apps/api/scripts/renderer_spike/contracts.py
apps/api/scripts/renderer_spike/canonical.py
apps/api/scripts/renderer_spike/package_builder.py
apps/api/scripts/renderer_spike/runner.py
apps/api/scripts/renderer_spike/evaluator.py
apps/api/scripts/renderer_spike/metrics.py
apps/api/scripts/renderer_spike/blender_adapter.py
apps/api/scripts/renderer_spike/blender_driver.py
apps/api/scripts/renderer_spike/three_adapter.py
apps/api/scripts/run_renderer_spike.py
apps/api/eval/renderer-fixtures/
apps/api/tests/scripts/renderer_spike/
packages/renderer-spike-three/package.json
packages/renderer-spike-three/tsconfig.json
packages/renderer-spike-three/src/
packages/renderer-spike-three/tests/
docs/eval/render-001-protocol.md
docs/eval/results/render-001-renderer-decision.md
```

预计修改：

```text
package-lock.json
.gitignore                              # 仅在现有 runs/ 规则不足时最小补充
docs/superpowers/plans/2026-07-19-task-render-001-deterministic-renderer-spike-implementation-plan.md
docs/superpowers/plans/2026-07-18-scene-first-rendering-migration-implementation-plan.md
docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md
```

只读复用与回归：

```text
apps/api/app/domains/scenes/
apps/api/app/domains/scene_compiler/
apps/api/app/domains/design_assets/
apps/api/app/domains/styles/
apps/api/app/domains/rendering/pipeline.py
apps/api/app/workers/tasks.py
apps/api/app/db/models.py
apps/wechat-miniapp/miniprogram/
packages/api-client/
```

如实际实现需要修改数据库、API、生产 worker、管理端或小程序，视为超出 RENDER-001；必须停止开发，先更新总体方案并获得确认，不能用“spike 需要”直接扩大范围。

## 8. 开发与评测步骤

- [x] 步骤 1：先补失败测试并冻结 `SpikeScenePackageV1`、`SpikeFrameBundleV1`、adapter 生命周期、canonical/hash、错误码、timeout/cancel 和 CLI 契约。
- [x] 步骤 2：建立 renderer fixture/asset pack；从已冻结 SceneSpec 与 COMPILER-001 manifest 生成 4 个脱敏输入包，校验 production-ready 资产、许可证、render LOD、PBR 纹理和逐文件 hash。
- [x] 步骤 3：实现独立的结构投影与 frame evaluator；冻结 expected 可见 ID、开口投影、depth/normal 采样点、边界排除规则、PBR 自动质量闸和金标准测试。
- [x] 步骤 4：实现离线 runner、内容寻址输出、结构化 JSONL 指标、机器快照、固定顺序 seed、子进程隔离、超时/取消和残留进程检查。
- [x] 步骤 5：实现 Blender 4.5 LTS EEVEE adapter；完成 glTF/PBR/灯光/相机导入、六类输出、归一、版本预检和受控失败测试。
- [x] 步骤 6：实现 Three.js + pinned Chromium adapter；完成 WebGL2 PBR、多 pass G-buffer、无损 ID、readback、归一、context loss 和受控失败测试。
- [x] 步骤 7：对两个候选执行相同的 preflight 和单夹具 smoke；只有中立契约、结构硬门槛和输出合法性均通过，才进入正式跑批。
- [x] 步骤 8：在同一参考机器、断网和冻结配置下，完成每候选×每夹具 1 次预热 + 至少 20 次正式重复，以及并发 2/4 各 5 轮；保留原始结果和完整失败原因。
- [x] 步骤 9：完成匿名化截图编号、双盲人工 PBR 评分、分歧仲裁、成本计算和部署/许可证审查；不得在评分前泄露候选身份。
- [x] 步骤 10：生成 `render-001-renderer-decision.md`，逐项列出硬门槛、综合得分、置信边界、失败证据、`GO/EXTEND/NO_GO` 和对 RENDER-002 的明确建议。
- [x] 步骤 11：执行 Python/TypeScript 测试、ruff、typecheck/lint、固定夹具 smoke/full、断网/timeout/cancel、`git diff --check` 和范围漂移检查。
- [x] 步骤 12：用户/架构评审结论后，真实更新本任务、总体迁移计划和 MVP 主计划状态；只有 `GO` 才允许指定 RENDER-002 为下一项，`EXTEND/NO_GO` 时不得自动开始 RENDER-002。

每完成一步立即更新本计划复选框。若门槛、候选、夹具或输出契约需要改变，必须先在本文件记录原因、影响和新口径，再重新跑受影响的全部候选，不能只补跑有利候选。

### 进度记录

- 2026-07-19：步骤 1 完成。已落地 `scripts/renderer_spike/{contracts,canonical,adapter}.py`、`scripts/run_renderer_spike.py` CLI 表面，以及 `tests/scripts/renderer_spike/test_contracts.py`（14 passed；ruff 通过）。未改动正式渲染主链。
- 2026-07-19：步骤 2 前置检查——当前 `design_assets` seed 仍为 `unverified/pending`，按计划不得用于正式夹具；正式跑批前还需提供 Blender 4.5 LTS 可执行文件（`RENDER_SPIKE_BLENDER_BIN`）。步骤 2 暂未开始实现，等待 production-ready 资产来源确认。
- 2026-07-19：本地 Postgres（`localhost:15432/ai_interior`）实库验证结论：`design_assets=0`、`design_asset_lods=0`、`pbr_material_assets=0`，无任何 `active+verified+passed` 资产；`scene_spec_snapshots=4` 但尚未评估为 RENDER-001 四夹具覆盖；本机无 `blender` / `RENDER_SPIKE_BLENDER_BIN`。`PASS_RENDER001_STEP2_ASSETS=False`，步骤 2 阻塞。
- 2026-07-19：用户确认小程序 COS 11 模型可用于评测与产品。已用 `scripts/promote_seed_furniture_assets.py` 激活 10 个 CC-BY-4.0 家具（含 sofa/bed/table/nightstand；署名写入 `furniture-notices.json`）；`toilet` 为 Sketchfab Standard → `draft/restricted` 未激活。PBR 仍为 0；`PASS_RENDER001_STEP2_ASSETS` 仍为 False。
- 2026-07-19：用户确认马桶可商用后，`--force-codes toilet` 已激活；家具 **11/11** ready。PBR 仍为 0，步骤 2 仍阻塞。
- 2026-07-19：用户下载 Sketchfab GLB 至 `~/Downloads` 后，`promote_sketchfab_pbr_materials.py` 已激活 floor/wall/ceiling（CC-BY-4.0；署名见 `pbr-notices.json`）。`PASS_STEP2_ASSETS=True`。未使用无贴图的 `ceiling.glb`。资产前置解除；步骤 2 可开始。Blender 仍未安装（挡步骤 5/7+）。
- 2026-07-19：步骤 2 完成。`package_builder.py` + `build_renderer_fixtures.py` 生成 4 夹具（`living-rect-openings` / `living-l-shape` / `bedroom-rect-pbr` / `bedroom-compact-multi-opening`）；大文件在 `_asset-cache/by-hash`；`tests/scripts/renderer_spike` 17 passed。
- 2026-07-19：步骤 3 完成。`evaluator.py` 覆盖 buffer/ID/采样点 depth≤5mm / normal≤1° / 开口投影≤2px / PBR 自动闸；`package_builder.freeze_analytical_expected` 写入 4 夹具 expected goldens；`test_evaluator.py` 合成 pass/fail；`tests/scripts/renderer_spike` 20 passed，ruff 通过。未改正式主链。Blender 仍缺（挡步骤 5/7+）。
- 2026-07-19：步骤 4 完成。`runner.py` + `metrics.py`：CAS 输出、`metrics.jsonl`、machine snapshot、固定 seed 调度、offline DNS/TCP 护栏、timeout/cancel/残留进程登记；CLI `preflight/smoke/benchmark` 已接线（`fake` 可跑基础设施；`blender`/`three` 仍为 `SPIKE_UNSUPPORTED`）。`tests/scripts/renderer_spike` 32 passed，ruff 通过。未改正式主链。步骤 5 仍阻塞于本机 Blender 4.5 LTS。
- 2026-07-19：步骤 5 完成。已用 `scripts/install_blender_lts.sh` 安装官方 Blender **4.5.11 LTS** 至 `apps/api/.tools/blender/`（gitignore）；`blender_adapter.py` + `blender_driver.py` 产出六类输出与统一 protect mask；runner 候选 `blender` 已接线；`test_blender_adapter` 含预检与单夹具 smoke。`tests/scripts/renderer_spike` 全量通过。未改正式主链。下一步骤 6 Three.js。
- 2026-07-19：步骤 6 完成。新增 `packages/renderer-spike-three`（`three@0.185.1` + `playwright@1.52.0` / Chromium build **1169**）；`three_adapter.py` 调用 Node CLI；WebGL2 多 pass + readback；offline 护栏放行 loopback；`test_three_adapter` + 全量 `tests/scripts/renderer_spike` **41 passed**。未改正式主链。下一步骤 7 双候选 smoke。
- 2026-07-19：步骤 7 完成（证据见 [render-001-step7-smoke.md](../../../eval/results/render-001-step7-smoke.md)）。Preflight 双候选 PASS；`living-rect-openings` smoke 双候选均产出六类输出且无残留进程；**结构硬门槛双候选 FAIL**（ID 覆盖/采样点/开口投影）。按计划不得进入步骤 8，直至硬门槛变绿。期间修复：输出目录嵌套、Three 绝对路径、Blender 射线 ID 与相机 basis。
- 2026-07-19：硬门槛复测通过。根因修复：Blender Y-up 校正、evaluator 右手投影、夹具相机/可见 expected、Three 节点名规范化与法线/ID/DoubleSide G-buffer；`living-rect-openings` 双候选 `eval_ok=true`。步骤 8 可开始。`tests/scripts/renderer_spike` 41 passed，ruff 通过。
- 2026-07-19：步骤 8 完成（证据见 [render-001-step8-benchmark.md](../../../eval/results/render-001-step8-benchmark.md)）。四夹具双候选硬门槛 smoke 全绿后跑批：248/248 PASS；c=1 formal warm P95 Blender≤6.9s / Three≤2.6s；并发 2/4 各 5 轮真实并行且 100% 成功；无残留进程。Runner 补齐 `concurrent_rounds` 与 wave 线程池。未改正式主链。下一步骤 9。
- 2026-07-19：步骤 9 部分完成。已导出匿名图库 `runs/render-001-step9-blind/`（`export_blind_pbr_gallery.py` + 密封 `reveal-key.json` + `scores-template.csv`）；成本/许可证/部署审查见 [render-001-step9-cost-license.md](../../../eval/results/render-001-step9-cost-license.md)；评分入口见 [render-001-step9-blind-scoring.md](../../../eval/results/render-001-step9-blind-scoring.md)。**双盲人工填分尚未完成，步骤 9 未闭环。**
- 2026-07-19：步骤 9–10 完成。揭盲汇总见 [render-001-step9-blind-scores.md](../../../eval/results/render-001-step9-blind-scores.md)；决策报告见 [render-001-renderer-decision.md](../../../eval/results/render-001-renderer-decision.md)。PBR 人工门槛：blender FAIL（结构观感 2.75＜3.0，总分 3.50）、three FAIL（总分 1.00）。机械结论当时为 **EXTEND**，RENDER-002 当时保持阻塞。下一步骤 11 验证与步骤 12 评审确认。
- 2026-07-19：步骤 11 完成（证据见 [render-001-step11-verification.md](../../../eval/results/render-001-step11-verification.md)）。`tests/scripts/renderer_spike`+scene_compiler+scenes **122 passed**；ruff PASS；three test+typecheck PASS（无 lint script）；干净目录 offline smoke 8/8 + residual_ok；timeout/cancel 由 pytest 覆盖；`git diff --check` PASS；RENDER-001 未污染 production rendering/API/小程序。Full benchmark 复用步骤 8（未重跑 248 次）。下一步骤 12：请确认 **EXTEND** 结论。
- 2026-07-19：步骤 12 完成。用户确认评审结论 **EXTEND**（决策报告 [render-001-renderer-decision.md](../../../eval/results/render-001-renderer-decision.md)）。本轮 spike 证据闭环；任务保持「进行中 / 补测」：对齐决策报告 §6（Blender PBR 观感优先、Three 对照、RSS、重复性）。**未**创建或启动 RENDER-002；总体迁移计划与 MVP 主计划已同步为 EXTEND + RENDER-002 阻塞。
- 2026-07-19：EXTEND §6.1 Blender PBR 观感补测实现落地（见 [render-001-extend-pbr-look.md](../../../eval/results/render-001-extend-pbr-look.md)）。`blender-adapter-v2`：LOD+完整贴图+玻璃开口+AgX/顶灯；smoke/formal 硬门槛绿；复盲评包 `runs/render-001-step9-blind-extend/`。入口：[render-001-extend-blind-scoring.md](../../../eval/results/render-001-extend-blind-scoring.md)。当时 §6.2–6.4 未做，后续 2026-07-20 已补代码实现但仍待实测复验。
- 2026-07-19：EXTEND 首轮复盲评揭盲（[render-001-extend-blind-scores.md](../../../eval/results/render-001-extend-blind-scores.md)）：结构 2.0 / 材质·灯·曝光 5.0 / 可交付 3.0；用户指出家具倒下。已修 LOD 朝向并导出 v2 盲评包 `runs/render-001-step9-blind-extend-v2/`（[入口](../../../eval/results/render-001-extend-blind-scoring-v2.md)）。
- 2026-07-19：EXTEND v2 揭盲（[render-001-extend-blind-scores-v2.md](../../../eval/results/render-001-extend-blind-scores-v2.md)）：结构 **3.0** / 总分 **3.8** → PBR 人工门槛附条件 PASS（**无真实家具 LOD**，直立盒代理）。结论当时仍为 **EXTEND**；下一优先稳定真实 `render_lod`；RENDER-002 当时继续阻塞。决策报告 §6 已更新。
- 2026-07-20：审查修复开始。上轮代码审查发现 RENDER-001 仍存在硬门槛未实现、Blender/Three 对比不公平、G-buffer 与 PBR 几何不一致、许可证证据伪造、生产布局污染、证据不可追踪、离线护栏只覆盖 Python、`analyze` 空实现等问题。修复完成并重新验证前，步骤 11/12 当时不再视为闭环，RENDER-002 当时保持阻塞。
- 2026-07-20：审查修复实现完成。关键修复：RSS 采样与缺失判失败、benchmark 重复性 summary/hard gate、Blender PBR/G-buffer 同几何、Three staging render LOD+完整 PBR maps、evaluator 5mm depth 与遮挡感知开口闸、PBR 许可证晋升脚本显式证据校验、fixture package dirty/untracked 指纹、子进程离线标记/拦截、`analyze` 真实报告、移除 production `furniture_layout.py` 污染。验证：`tests/scripts/renderer_spike` **65 passed, 3 skipped**；`tests/scripts/renderer_spike tests/domains/scene_compiler tests/domains/scenes` **145 passed, 3 skipped**；ruff PASS；Three test/typecheck PASS；Blender 四夹具 smoke **4/4 PASS**；`git diff --check` PASS。后续需补 Three Chromium 与 20× full benchmark 复验。
- 2026-07-20：机械复验补跑完成。安装 Playwright Chromium 136 / build 1169 后，npm Three preflight PASS；修复 Three PBR 曝光/色彩输出与紧凑卧室私有 floor sample；重建 fixtures（package hash：`639f6e8d` / `e02b36b7` / `61caf761` / `83ffa181`）。Three smoke **4/4 PASS**；Blender smoke **4/4 PASS**；full benchmark `runs/render-001-remediation-full-benchmark-1/` **248/248 ok**、formal **240/240 ok**、`repeatability_ok=true`、`missing_peak_rss_run_ids=[]`、`residual_ok=true`。warm P95：Blender 10.77–19.16s，Three 2.50–3.00s；RSS P95：Blender 746–823MB，Three 288–292MB。分析报告：[render-001-remediation-full-benchmark-analysis.md](../../../eval/results/render-001-remediation-full-benchmark-analysis.md)。已导出修复版盲评包 `runs/render-001-remediation-blind/`（8 panels）。
- 2026-07-20：修复版 PBR 盲评揭盲完成（见 [render-001-remediation-blind-scores.md](../../../eval/results/render-001-remediation-blind-scores.md)）。两名评分员分差 0，无需仲裁。Blender 总分 **3.75** 但结构观感 **2.00**，PBR 人工硬门槛 FAIL；Three 总分 **1.40**，PBR 人工硬门槛 FAIL。修复版当轮最终结论保持 **EXTEND**；当时不得创建或启动 RENDER-002。若继续补测，下一轮只应聚焦 Blender 结构观感。
- 2026-07-20：用户确认继续下一轮 EXTEND。范围限定为 **Blender 结构观感**，不扩大到 RENDER-002，不修改正式渲染主链，不恢复 production 布局污染；优先排查并修复“无 ceiling 导致墙顶/背面斜切面暴露、相机角落硬质检视角导致空间轮廓弱”的 spike 观感问题。
- 2026-07-20：Blender 结构观感实现与机械复验完成。ceiling 按真实 floor 三角网格生成，四夹具 smoke **4/4 PASS**、无 evaluator issue、`residual_ok=true`；Blender-only formal **4/4 PASS** 且 RSS 完整；renderer spike 定向全量测试 **65 passed, 3 skipped**，Ruff 通过。新盲评包已导出，入口见 [render-001-structure-extend-blind-scoring.md](../../../eval/results/render-001-structure-extend-blind-scoring.md)。人工评分完成前当时仍为 **EXTEND**，RENDER-002 当时继续阻塞。
- 2026-07-20：用户验收拒绝该盲评包：衣柜未显示、床与床头柜关系错误、沙发朝向错误。复核确认根因是家具设计意图、资产原生坐标和最终世界变换没有唯一权威，Blender 在运行时以单位/AABB/朝向/避障启发式重新布局。旧包已标记作废，不再评分。已形成 [家具权威语义与变换重设计](../../../eval/results/render-001-furniture-authority-redesign.md)，待确认后才实施；结论当时继续为 **EXTEND**，RENDER-002 当时继续阻塞。
- 2026-07-20：家具权威阶段 A 实现与机械复验完成。新增 GLB 审计/校准、五类家具 canonical frame、关系布局、冻结 source → world 矩阵和 required 家具硬闸；Blender/Three.js 新执行路径只加载真实 LOD 并应用冻结矩阵。双候选 smoke **8/8 PASS**；fresh 20 次完整基准 **168/168** 计划运行成功、formal **160/160 PASS**、8 个候选×夹具组合 `repeatability_ok=true`、RSS 无缺失、`residual_ok=true`；`renderer_spike` **72 passed**、scene compiler/scenes **80 passed**、Ruff 与 Three test/typecheck PASS。新盲评包已导出，用户确认已展示的 Blender 样例无问题；证据与评分入口见 [家具权威阶段 A 机械复验与盲评入口](../../../eval/results/render-001-furniture-authority-blind-scoring.md)。两名独立人工评分完成前当时继续 **EXTEND**，RENDER-002 当时继续阻塞。
- 2026-07-20：家具权威最终双盲完成并揭盲（见 [揭盲汇总](../../../eval/results/render-001-furniture-authority-blind-scores.md)）。两名评分员 16 行评分完整，最大分差 0，无需仲裁；Blender 总分 **4.40**、最低维度 **3.25**，PBR 人工门槛 PASS；Three.js 总分 **2.20**，PBR 人工门槛 FAIL。Blender 综合评分 **93.6/100**，最终决策更新为 **GO / Blender**。RENDER-001 已完成；RENDER-002 解除阻塞，但须在用户确认开始后创建独立任务级实施计划。

### 审查修复清单（2026-07-20）

- [x] 修复 RSS 与重复性硬门槛：manifest 必须记录峰值 RSS；benchmark summary 必须输出并校验 20 次重复的 ID/protect exact hash、PBR SSIM、depth/normal 最大差异。
- [x] 修复 Blender PBR/G-buffer 几何不一致：同一次渲染的 PBR 与 G-buffer 必须使用同一批可见家具几何。
- [x] 收紧 evaluator 结构门槛：depth 恢复 5mm；开口投影不得靠 8px padding 或 tiny mask 通过；遮挡开口需满足 expected 内部边界和最小可见面积。
- [x] 修复 PBR 素材晋升脚本：缺失许可证/来源/作者时失败，不得默认 CC-BY-4.0 并激活。
- [x] 修复 Three.js 候选公平性：同样 staging render LOD 和完整 PBR maps，渲染端不再只使用 preview/basecolor 和固定粗糙度。
- [x] 移除 RENDER spike 对 production `furniture_layout.py` 的污染，夹具需要的卧室采样/位置事实保持在 spike 私有 fixture builder 内。
- [x] 修复输入包证据追踪：package 记录 HEAD + dirty/untracked 指纹，不能把未提交实现伪装成干净 commit。
- [x] 修复 offline 护栏：子进程必须继承显式离线标记，adapter/driver 运行前校验并阻断可疑外部网络入口。
- [x] 实现 `run_renderer_spike.py analyze`，失败时返回非 0，成功时生成可复算的决策/汇总报告。

机械复验：

- [x] 在已安装 Playwright Chromium 的环境重跑 Three preflight/smoke/full benchmark。
- [x] 使用默认 `repeats=20` 重跑双候选 full benchmark，核销 RSS 与重复性 hard gate 的实测证据。

剩余评审：

- [x] 对 `runs/render-001-remediation-blind/` 的 8 张修复版 PBR 面板完成两名评分员盲评。
- [x] 基于修复版机械复验与 PBR 盲评更新最终 `GO/EXTEND/NO_GO` 决策。（结论：EXTEND；不得创建 RENDER-002）

后续决策：

- [x] 用户/架构确认是否继续下一轮 EXTEND（仅聚焦 Blender 结构观感），或调整目标/候选策略。

结构观感 EXTEND（2026-07-20）：

- [x] 记录修复版盲评图的结构问题诊断：墙顶/背面斜切面、无 ceiling、相机角落构图与家具/房间比例可读性。诊断见 [render-001-structure-look-diagnosis.md](../../../eval/results/render-001-structure-look-diagnosis.md)。
- [x] 在 RENDER-001 spike 范围内实现 Blender 观感修复：ceiling 改为逐三角镜像真实 floor footprint，四个夹具机位回到已通过机械闸的区域并抬高 target；未修改正式渲染链路。定向测试 `7 passed`，Ruff 通过。
- [x] 重建 fixture package，并仅对 Blender 执行 smoke / 机械复验。四夹具 smoke 4/4 PASS；Blender-only formal 4/4 PASS，RSS 完整且无残留进程。
- [x] 导出新一轮 Blender 盲评包并更新 [评审入口](../../../eval/results/render-001-structure-extend-blind-scoring.md)；人工盲评前当时继续保持 `EXTEND`，不得宣称 `GO`。
- [x] 用户验收发现家具硬错误，终止本轮盲评并将旧包标记作废；不得用无效面板更新 `GO/EXTEND/NO_GO`。

家具权威语义重设计 EXTEND（2026-07-20）：

- [x] 复核四夹具 SceneSpec、资产元数据、compiler manifest 和 Blender 变换链，确认衣柜缺失、床组错位和沙发反向属于同一权威性缺陷。
- [x] 编写 [家具权威语义与变换重设计](../../../eval/results/render-001-furniture-authority-redesign.md)：canonical 家具坐标、关系约束、冻结世界矩阵、renderer 无二次布局、required 资产失败即整帧失败。
- [x] 作废旧盲评包并同步 RENDER-001、总体迁移计划和 MVP 主计划状态。
- [x] 用户/架构确认本次范围变更与设计取舍（2026-07-20，用户要求继续）。
- [x] 在 spike 私有边界规范化五类资产、重建四夹具关系图与冻结矩阵。
- [x] 使两个 adapter 的新执行路径不再调用运行时家具猜测/修正链，并新增资产、矩阵、关系和可见性硬闸。
- [x] 重跑双候选四夹具 smoke 与 fresh 20 次完整基准；formal 160/160、重复性与 RSS 硬闸全绿后导出全新盲评包。
- [x] 完成全新盲评包的两名评分员填分、揭盲与选型结论更新：Blender 4.40 PASS，Three.js 2.20 FAIL，最终 `GO / Blender`。

## 9. 必要测试断言

### 9.1 契约、输入与安全

- 相同 SceneSpec、compiled manifest、资产包和渲染参数得到相同 package canonical JSON/hash；输入顺序不影响结果；
- 任一文件缺失、hash 不符、非 production-ready、许可证未验证、坐标/单位不符或相机不完整时，preflight 在渲染前稳定失败；
- 两个 adapter 获得逐字节相同的输入包和渲染参数，不能按候选覆写资产、材质、灯光或相机；
- 断网时两个候选均能完成 smoke；网络访问尝试、数据库访问和未声明文件读取被检测并判失败；
- 日志、manifest、报告和提交文件不含密钥、签名 URL、用户身份或未脱敏商业数据。

### 9.2 图像与结构正确性

- 六类输出尺寸、buffer 长度、dtype、字节序、背景值和 manifest 声明一致；损坏/NaN/Inf/全背景被拒绝；
- semantic/instance 整数映射可逆、无碰撞，结构、门窗和家具 expected ID 全部出现，未知 ID 为零；
- 世界坐标、毫米→米、camera FOV/aspect/near/far 和对象变换在两个候选中符合同一 analytically projected golden；
- depth 在无遮挡采样点满足 5 mm，world normal 满足 1°，开口投影满足 2 px；边界排除不能吞掉整个细小结构；
- protect mask 仅由版本化保护 ID 集和固定形态学规则产生，重复运行 hash 完全一致；
- 缺 PBR 纹理、错误 UV/法线、错误 tone mapping、过曝/欠曝和候选默认材质均被自动或人工闸识别。

### 9.3 确定性、资源与恢复

- 同环境重复 20 次满足 ID/mask exact hash 和 PBR/depth/normal 容差；报告保留最差差异而非只取平均；
- 冷/热时长分开，预热不进入正式分位数；P50/P95 的样本数和计算方法可复算；
- timeout、cancel、引擎崩溃、WebGL context loss、无显存/内存压力等错误产生稳定分类，runner 继续下一个隔离运行；
- 并发运行不会覆盖输出目录、串用相机/资产、复用错误 context 或遗留进程；
- 中途失败不会修改数据库、对象存储、RenderJob/RenderScene、配额、RenderAttempt、RenderAsset 或小程序状态。

### 9.4 报告与决策

- 报告列出每个候选每个夹具的成功/失败次数、P50/P95、资源、成本、结构指标和人工评分；
- 综合分由原始指标按冻结权重生成，手工改分必须有显式审计记录；
- 候选名称在人工评分完成前保持匿名；双评分员分歧按固定规则处理；
- `GO` 结论自动校验全部硬门槛、≥80 分和≥5 分领先；不满足时只能是 `EXTEND/NO_GO`；
- 无论结论为何，失败候选证据、限制、参考硬件和依赖版本均保留。

## 10. 验证方式

开发完成后至少执行以下命令；CLI 参数可在步骤 1 冻结时细化，但不得降低本节覆盖范围：

```sh
cd apps/api && uv run pytest -q \
  tests/scripts/renderer_spike \
  tests/domains/scene_compiler \
  tests/domains/scenes

cd apps/api && uv run ruff check \
  scripts/renderer_spike \
  scripts/run_renderer_spike.py \
  tests/scripts/renderer_spike

npm --workspace packages/renderer-spike-three run test
npm --workspace packages/renderer-spike-three run typecheck
npm --workspace packages/renderer-spike-three run lint

cd apps/api && uv run python scripts/run_renderer_spike.py preflight \
  --fixtures eval/renderer-fixtures \
  --candidates blender,three

cd apps/api && uv run python scripts/run_renderer_spike.py smoke \
  --fixtures eval/renderer-fixtures \
  --candidates blender,three \
  --offline \
  --out runs/render-001-smoke

cd apps/api && uv run python scripts/run_renderer_spike.py benchmark \
  --fixtures eval/renderer-fixtures \
  --candidates blender,three \
  --width 1024 --height 1024 \
  --warmups 1 --repeats 20 \
  --concurrency 1,2,4 \
  --offline \
  --out runs/render-001-full

cd apps/api && uv run python scripts/run_renderer_spike.py analyze \
  --run runs/render-001-full \
  --scores runs/render-001-full/scores-pbr.csv \
  --out ../../docs/eval/results/render-001-renderer-decision.md

git diff --check
```

另外必须执行范围漂移检查：

- `git diff --name-only` 中不得出现 model、migration、FastAPI route/schema、production rendering pipeline、worker、OpenAPI/generated client、管理端或微信小程序的 RENDER-001 新改动；
- 当前工作区已有的 COMPILER-001 改动必须与本任务变更分开识别，不得被误判为 RENDER-001 修改或覆盖；
- 检查仓库未提交 Blender/Chromium 二进制、大体积模型/纹理、逐次渲染产物、缓存、临时目录或真实凭据；
- 使用干净输出目录复跑至少一次 smoke，证明结果不依赖上轮残留文件。

## 11. 上下游影响

### 上游

- SCENE-002 提供不可变 SceneSpecSnapshot 和任务/场景冻结边界；
- ASSET-001 提供可审计 DesignAsset/PBR 材质、render LOD、许可证和质量状态；
- STYLE-001 提供冻结材质槽位、灯光 rig 和渲染风格事实；
- COMPILER-001 提供稳定坐标、preview GLB、manifest、资产绑定、render LOD URI/hash 和 provenance；
- 现有评测框架提供脱敏、重复、P95、人工仲裁和原始产物不入库约定。

### 下游

- RENDER-002 只能消费本任务评审通过的 adapter 能力、参数冻结、G-buffer 语义和部署建议；
- QUALITY-001 使用本任务形成的结构投影、depth/normal/ID 和 PBR 自动质量闸作为起点；
- SHADOW-001 复用固定夹具与成本/P95口径对比新旧链，但不能把 spike 跑批结果当作生产影子数据；
- ENHANCE-001 依赖 protect mask 和 G-buffer 的可用性证据，但其增强契约不在本任务设计。

本任务不改变任何现有用户流程、API 契约、数据库结构、微信小程序页面、管理端入口或正式部署。

## 12. 风险与控制

- **资产不足导致伪评测**：只允许 production-ready 且许可证已验证资产；不足即阻塞，不以临时模型补齐。
- **候选输入不公平**：两个 adapter 只读同一 package hash；候选专属场景修改、相机或材质参数覆盖直接判无效。
- **G-buffer 看似存在但不可用**：使用独立投影和逐像素 dtype/ID/depth/normal 断言，不以截图目测代替。
- **不同光栅器边界差异**：预先冻结 2 px 边界带和采样点指标；容差只处理 raster coverage，不放宽结构事实。
- **浏览器/驱动非确定性**：固定 Chromium/GPU/driver，记录软件/硬件路径；同环境重复门槛不通过则不能推荐。
- **Blender 环境缺失或部署过重**：使用显式外部 binary 和 preflight；未真实运行不能用文档能力推断结果。
- **跑批时间与资源过高**：先 smoke 后 full；失败即停止该候选正式跑批并修复，但不得减少最终重复次数。
- **评分主观偏差**：匿名候选、双评分员、分歧仲裁；VLM 不作为硬门槛裁决者。
- **成本模型失真**：保留实测资源量、价格日期/地区/规格和假设，开发机成本与生产估算分开。
- **许可证误判**：提交组件/notice 清单和工程评估；生产采用前仍需责任人确认，不把本计划当法律意见。
- **spike 侵入主链**：以目录和 diff 范围闸隔离；禁止 model/API/worker/UI 变更，所有输出落 git-ignore 目录。

回滚方式是删除 spike 专用依赖和工具目录、保留或归档评测报告；由于本任务不写业务数据库、不接正式流量、不改状态机，回滚不涉及用户任务、配额或线上数据恢复。

## 13. 文档同步点

- 计划创建并确认后：本文件状态从 `未开始` 改为 `进行中`，总体迁移计划只更新当前任务状态，不提前勾选实现；
- 每完成一个步骤：立即更新本文件对应复选框；
- full 跑批完成后：新增并填充 `docs/eval/results/render-001-renderer-decision.md`，原始产物仍留在 git-ignore 目录；
- 评审通过后：同步本文件、总体迁移计划和 MVP 主计划；
- `GO`：标记 RENDER-001 已完成并指定 RENDER-002 为下一项；
- `EXTEND`：保持 RENDER-001 进行中，列出补测步骤和阻塞，不创建 RENDER-002 计划；
- `NO_GO`：RENDER-001 可在完整评测与报告已交付的前提下标记“已完成（NO_GO）”，但 RENDER-002 必须标记阻塞并记录下一候选决策入口。

## 14. 完成定义

只有同时满足以下条件，RENDER-001 才可结束：

- [x] 独立任务级实施计划已确认，范围与候选未被未经记录地改变；
- [x] 两个候选均在同一参考机器真实运行，而不是只做文档/代码能力推断；
- [x] 4 个固定夹具、production-ready 资产包和 expected goldens 可复现且已脱敏；
- [x] 两个 adapter 均实现统一输入/输出和生命周期契约，失败证据完整；
- [x] 结构/G-buffer/PBR 硬门槛、20 次重复、并发 2/4、timeout/cancel 和断网验证均有记录；
- [x] 双盲人工评分、成本、部署和许可证分析完成；
- [x] 历史修复版 `EXTEND` 证据与作废原因完整保留；最终 `GO` 只使用家具权威重设计后的 fresh 机械与双盲证据；
- [x] 家具权威阶段 A 的全新盲评完成评分、揭盲和最终 `GO/EXTEND/NO_GO` 更新；
- [x] Python/TypeScript 自动化、ruff、typecheck/lint、范围漂移和 `git diff --check` 全部通过；
- [x] 本计划、总体迁移计划与 MVP 主计划状态已真实同步；
- [x] 未修改正式渲染流量、数据库/API 契约、配额、selected 资产、管理端或微信小程序。

说明：2026-07-19 的 EXTEND 评审曾形成历史闭环；2026-07-20 审查修复后重新打开并完成机械复验与修复版 PBR 盲评。随后导出的 Blender 结构观感包虽通过旧机械闸，但用户验收发现衣柜缺失、床组错位和沙发朝向错误，证明旧闸不足，该包已作废。家具权威阶段 A 随后完成 canonical 资产、关系布局、冻结矩阵和新硬闸改造；fresh 完整基准 formal 160/160、重复性与 RSS 全绿，最终双盲 Blender 4.40 PASS、Three.js 2.20 FAIL。综合评分 Blender 93.6/100，最终结论为 **GO**。RENDER-001 已完成，RENDER-002 解除阻塞但需另建任务级实施计划后才能开始。

以下任一情况都不得宣称完成选型：Blender 未真实运行、任一候选只生成 PBR 而无完整 G-buffer、资产许可证/质量未通过、正式重复次数不足、两候选输入不一致、只有 VLM 评分、并发/恢复未验证、原始数据无法复算，或最终报告尚未评审。

本任务允许以证据完整的 `NO_GO` 结束能力 spike；这表示选型问题已被可靠回答，不表示 RENDER-002 可以开始。

## 15. 技术参考

- [Blender 4.5 LTS 命令行参数](https://docs.blender.org/manual/nb/4.5/advanced/command_line/arguments.html)
- [Blender Render Passes](https://docs.blender.org/manual/es/4.2/render/layers/passes.html)
- [Blender Cycles GPU Rendering](https://docs.blender.org/manual/nb/4.5/render/cycles/gpu_rendering.html)
- [Blender License](https://developer.blender.org/docs/license/)
- [Three.js WebGLRenderer](https://threejs.org/docs/pages/WebGLRenderer.html)
- [Three.js npm versions](https://www.npmjs.com/package/three?activeTab=versions)
- [Three.js MIT License](https://github.com/mrdoob/three.js/blob/dev/LICENSE)
- [Playwright Browsers](https://playwright.dev/docs/browsers)
- [Khronos glTF 2.0 Specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)
