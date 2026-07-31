# AI-RENDER-620 R8：真实流程端到端实测实施计划

状态: 进行中（本地真实流程缺陷修复，待新任务复测）

任务编号：AI-RENDER-620-R8

上级计划：[AI-RENDER-620 真实户型输入保真与三图风格控制整改实施计划](2026-07-29-task-ai-render-620-input-fidelity-style-ref-implementation-plan.md)

## 1. 本次目标

将 R0-R7 的同一候选 Git SHA 部署到体验版连接的 production 后端，不做双图/三图 A/B，
直接从微信小程序完成至少一轮“真实酷家乐户型 → 结构/布局 → 系统视角 → 风格 →
三图供应商请求 → 对象存储 → 结果页”的可追溯实测。

本任务保持 Q3=`shadow`、recovery=`off`。真实部署、真实酷家乐读取和对象存储验证不授权
额外 AI 图片调用；真实主渲染和 Q3 质量模型调用必须在执行前列明脱敏外发范围、预计
调用次数和费用上限，并取得本任务的新明确授权。

## 2. 涉及模块

- 发布链：`.github/workflows/deploy.yml`、`infra/production/`、生产运行 SHA 与健康检查。
- 小程序：体验版 API 域名、真实选户型/布局/视角/风格/结果页。
- 后端：酷家乐结构、SceneSpec/CameraViewport/ControlBundle、渲染任务与 shadow 报告。
- 证据：管理端任务详情、数据库非敏感摘要、对象存储资产及本任务运行记录。

## 3. 实施步骤

- [ ] 冻结候选 SHA、工作区状态、远端差异和自动部署触发条件。
- [x] 运行 production Compose、部署脚本、工作流、OpenAPI 及 R7 后端/两端前端部署前
  自动化验证。
- [ ] 在候选 production 发布中执行 Alembic migration，并确认数据库 revision 与候选
  head 一致；本地数据库未运行，不以 SQLite 或空库替代 production 迁移证据。
- [ ] 核对 production Q3=`shadow`、recovery=`off`、默认模型、StyleTemplate、
  style reference、酷家乐 AppUID 和对象存储配置；只记录配置状态与脱敏标识。
- [ ] 从历史问题中选择一个代表性真实户型；优先覆盖家具较多并含真实窗的空间，具体
  房间数由该户型实际结构决定，不设置 A/B 样本量。
- [ ] 固定首轮外发范围、预计主渲染/Q3 调用次数、单价依据和人民币费用上限，取得明确
  授权；未授权前调用数必须为 0。
- [ ] 推送候选 SHA，确认 GitHub Actions 构建、部署和 production smoke 均成功，确认
  API/Worker 运行同一 SHA。
- [ ] 在体验版完整执行真实流程，记录 job/scene/attempt、输入 hash、三图角色与最终
  结果，禁止记录签名 URL、密钥、手机号或用户隐私。
- [ ] 人工核对视角、门窗、家具、整体空间比例、风格和小程序结果来源标签；核对 Q2/Q3
  shadow 不改变 selected，recovery 仍为 off。
- [ ] 发现问题时定位并修复，再用相同真实流程复测；每次新增付费调用前重新核对剩余额度。
  - [x] R8-F1：修复存量默认模型缺少 `render_mode` 时三图任务被冻结为
    `reference` 的付费前失败。
  - [x] R8-F2：将 `semantic-palette-v1` 的通用家具单色块升级为按家具类别可辨认的
    v2 调色板，并让 Prompt 动态声明当前场景的颜色—家具对应关系；保持
    `whitebox + semantic + style_ref` 三图数量不变，`instance` 继续仅用于质检。
  - [x] R8-F3：修复小空间“安全净空视角”仍被墙体/近景家具遮挡：
    - [x] 将评分相机的冻结 eye/target height / FOV 传递到小程序预览及
      whitebox、semantic、instance 控制图，消除“评分相机与实发相机不同源”。
    - [x] 小空间自适应水平 FOV 上限由 86° 收窄为 74°，按房间对角线设置
      750–1200mm 动态最小视距；标准 1.5m 机位仍无法完整框入主家具时，仅对
      5㎡及以下空间启用 2.2m 高位俯视兜底。
    - [x] 降级候选优先避免主家具占屏过大，再比较家具朝向；升级
      camera composition / control renderer 版本并保留旧任务回放。
    - [x] 使用最新本地真实户型的三个卫生间离线重建控制图，并运行后端、小程序回归。
  - [x] R8-F4：干净切换为用户在3D空间中自主选择并提交完整渲染相机，彻底删除
    系统最佳视角生成、缩略图选择和旧视角任务兼容链；开发环境历史渲染数据允许清空。
    任务级实施计划：
    [R8-F4 用户自主选择渲染视角实施计划](2026-07-30-task-ai-render-620-r8-f4-user-camera-selection-implementation-plan.md)
  - [ ] 使用新任务复测家具身份、位置、朝向和尺寸是否与布局视角一致。
- [ ] 同步本计划、上级计划、主计划和规格索引的真实状态。

## 4. 当前执行记录

执行日期：2026-07-30

- R7 已提交为 `b2f13abea52f45304d1f308670f998b15d5a57a3`；本地 `main` 比远端
  `origin/main` 领先 6 个提交，包含 R2-R7。R8 准备改动尚未提交，因此最终候选 SHA
  尚未冻结。
- 推送 `main` 会由 `.github/workflows/deploy.yml` 自动检测 API、管理端和契约改动，
  构建相同 SHA 的不可变镜像并部署 production；小程序源码只做验证，不会由该工作流
  自动上传体验版。
- 体验版/正式版 API 域名均为 `https://gzzyai.com`；`/healthz` 和 `/readyz`
  当前分别返回 `ok` 与 `ready`。
- Bash 语法、production Compose config、OpenAPI drift、退役旧链扫描通过；
  production Compose/脚本/工作流/静态扫描定向测试 `22 passed`。
- 发现 R7 的现行 Q2/Q3 shadow 响应缺少退役旧链扫描白名单，已补充精确路径和原因；
  修复后扫描 `997 tracked files / 20 allowlist rules` 通过。
- 新增只读脚本 `apps/api/scripts/render_r8_production_preflight.py`，仅输出模式、配置完整性、
  非敏感模型标识/单价、已审批风格图数量、活动任务和待投递渲染事件数量；敏感字段
  不输出。脚本测试及 Ruff 通过，`2 passed`。
- production 管理端 Chrome 标签页存在，但自动化未能读取页面主体，不能据此确认数据库
  配置；GitHub CLI 登录令牌已失效；本地 Docker 未启动，本地数据库也未运行。
- 用户随后启动本地数据库并通过微信开发者工具创建任务
  `3dda49a7-82f5-4c1b-b0ab-836f90abf071`；主卧场景在供应商调用前以
  `capability_style_reference_requires_edit` 失败。冻结快照同时包含
  `style-reference-recipe-v1` 与 `render_mode=reference`，确认是存量默认模型未显式
  配置 `render_mode` 时的回退口径与三图 edit 硬约束冲突。
- 失败任务没有产生供应商 attempt，`pre_provider_input_quota_reversed` 已完成额度回补。
  开发环境已采用干净切换；旧任务不再支持读取、重试或运行时回退，联调前可使用显式
  清理脚本删除历史渲染数据。
- 已修复新任务配置源：支持 edit 的协议在模型参数缺字段时按能力冻结为 `edit`，通义万相/
  百炼预设显式携带 `render_mode=edit`，管理端高级配置新增渲染模式入口；显式
  `reference` 与三图不兼容时仍由 preflight fail-closed，不放宽供应商能力约束。
- 回归验证：后端配置冻结、worker、模型预设和 preflight 相关全集 `116 passed`；
  管理端模型表单与对话框 `9 passed`；后端 Ruff、管理端 typecheck/lint、
  `git diff --check` 均通过。
- 对本地现有默认模型执行只读冻结验证：数据库参数仍未显式存储 `render_mode`，修复后
  生成的快照为顶层 `render_mode=edit`、输入合同 `render_mode=edit`，协议仍为
  `ali_multimodal`、配方仍为 `style-reference-recipe-v1`；验证过程没有建单或调用
  供应商。下一步仍需从小程序创建新任务完成真实模型请求复测。
- 新任务 `999fd445-bc0d-4d6e-9b55-8d53e50c9408` 已成功调用主模型并在小程序展示主卧
  结果，但人工核对发现家具及摆放位置与布局视角不一致。冻结 SceneSpec 中床、床头柜、
  衣柜的坐标、尺寸、朝向和画面位置文字锚点均正确，供应商 provenance 也确认实际发送
  `whitebox + semantic + style_ref`，排除布局冻结或三图漏发。
- 下载并对账本次实发控制图后确认：whitebox 将三件家具绘制为同色灰块且相互连成大块，
  semantic 又将床、床头柜和衣柜全部绘制为同一种紫色；只有未发送给主模型的
  `instance:quality_only` 能区分三个实例。主模型收到的图像控制信号无法把 Prompt 中
  的家具名称绑定到具体色块，因而按常见卧室布局重排。R8-F2 采用类别语义色板修复，
  不增加模型输入数量、不改变费用口径、不启用 Q3 enforce 或 recovery。
- 已完成 R8-F2：新任务冻结 `semantic-palette-v2` 与 `render-prompt-v4`；床、床头柜、
  衣柜等常用家具按类别使用不同语义色，Prompt 只动态声明当前场景实际出现的
  “颜色—家具”对应关系及不可互换/移动约束。`semantic-palette-v1` 仍可按原单色规则
  回放，避免存量任务因运行时升级失效。
- 使用任务 `999fd445-bc0d-4d6e-9b55-8d53e50c9408` 的冻结 SceneSpec 离线重建
  semantic 控制图，确认床为紫色、床头柜为黄色、衣柜为橙红色，机位、房间结构及家具
  几何均未改变；离线验证没有创建新任务或调用供应商。
- 回归验证：语义图、Prompt、ControlBundle、SceneSpec 与配置冻结定向测试
  `92 passed`；冻结输入、Q0 与 quality worker 扩展测试首轮 `106 passed / 1 failed`，
  唯一失败为测试夹具未按生产 worker 读取冻结 `render_mode`，修正后该用例
  `1 passed`；另增存量 `semantic-palette-v1` 冻结回放测试 `1 passed`；相关 Ruff
  与 `git diff --check` 均通过。
- 截至当前：R8-F2/R8-F3 未推送、未部署，本轮修复没有发起新增供应商调用；必须创建新任务
  才能验证真实模型是否保持家具身份、位置、朝向和尺寸，旧任务及旧结果保持冻结不变。
- 用户反馈多个空间仍出现“家具较密 · 已采用安全净空视角”但画面被遮挡。对最新本地
  真实快照 `353a1109-ce72-43ff-a111-bcb1657208b3` 离线复现后确认，三个卫生间的
  现行 eye→target 距离仅约 696mm、518mm、655mm，且都使用 86° 超广角；实际
  semantic 控制图同样出现大面积近墙/洁具遮挡，排除仅为小程序预览问题。
- 进一步发现 camera composition 评分会按主家具把 target height 调至约
  0.75–0.90m，但小程序 3D 预览和控制图重建固定使用 1.20m；FOV 也由平面坐标重新
  推导，导致冻结视口虽然记录完整相机，实际消费者只读取 XY。R8-F3 先修复完整相机
  同源，再收窄小空间广角、提高动态最小视距和调整降级排序；离线诊断未调用供应商。
- R8-F3 已完成：`camera-composition-v2` 将近距 FOV 上限收窄至 74°，动态最小视距
  为 750–1200mm；5㎡及以下空间仅在 1.5m 标准机位无法形成舒适构图时，使用 2.2m
  高位俯视兜底。`control-renderer-v3` 消费冻结 eye/target height 与 FOV，小程序
  预览同步消费 eye/target height；`control-renderer-v2` 存量任务继续按旧参数回放。
- 使用快照 `353a1109-ce72-43ff-a111-bcb1657208b3` 的三个真实卫生间离线重建后，
  新 eye→target 距离分别约为 921mm、1212mm、767mm，FOV 均不超过 74°；其中
  2.02㎡卫生间从两件家具均被截断改善为两件全部完整入画，2.54㎡凹形卫生间的
  主洗手台由截断改善为完整入画。离线输出位于 `/private/tmp/wangjia-camera-final/`，
  未调用主模型或 Q3。
- R8-F3 回归：相机/控制图/冻结输入定向测试 `76 passed`，结构布局、SceneSpec、
  Q0、instance、semantic expectation、provenance 与 quality worker 扩展测试
  `159 passed`；后端 Ruff 通过；小程序 typecheck、lint、viewport contract
  `3 passed` 与 project config 校验均通过。

## 5. 验证方式

- production release、API、Worker 与候选 Git SHA 一致，健康检查和部署 smoke 通过。
- 至少一个真实任务可追溯到酷家乐结构、SceneSpec、CameraViewport、三图
  ControlBundle、供应商 attempt、selected 资产和 Q2/Q3 shadow 报告。
- 最终结果在体验版可见并明确标注来源；失败时仍显示预览、最近结果或可操作失败状态。
- Q3 保持 `shadow`，recovery 保持 `off`，无自动候选替换或自动重生成。

## 6. 停止线

- production 配置无法证明 Q3=`shadow` 或 recovery=`off`。
- 候选 SHA、API 与 Worker 运行 SHA 不一致，或部署 smoke 失败。
- 外发范围、调用次数、单价或费用上限未确认。
- 控制图/风格图包含超出装修渲染所需的用户隐私或不可授权内容。
- 首轮复现窗变门、意外开口或严重视角漂移且无法从冻结输入定位；停止新增付费调用，
  先修复确定性链路。

## 7. 上下游影响

- 上游：R0-R7 已提交的结构、视口、构图、三图输入、preflight 和结果可见性能力。
- 下游：R8 完成后才能将 AI-RENDER-620 标记为完成；该结论仅代表真实功能实测，不代表
  A/B 或统计质量准入。
