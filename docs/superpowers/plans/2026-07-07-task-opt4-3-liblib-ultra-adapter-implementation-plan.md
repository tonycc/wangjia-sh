# 实施计划：OPT4-3 LiblibAI ultra 适配器接入（L4 托管硬约束产线化）

- 日期：2026-07-07
- 状态：**已完成**（2026-07-07,T1~T6 全部落地,919 后端测试 + 72 admin 测试 + typecheck + openapi-drift 全绿;commit 2b531ed/8a26eaa/971df42/d19af55）。真机验证(签名/URL 可达性/真实出图)属部署侧,本地不可跑——留待运营用生产凭据 + 公网 storage 执行一次。
- 前置：OPT4-0 决议已批准、OPT4-2 spike 判据达标（配方定稿见 [docs/eval/l4-hard-constraint-spike.md](../../eval/l4-hard-constraint-spike.md)）
- 上级计划：[阶段四](2026-07-04-ai-render-optimization-stage4-plan.md) OPT4-3
- 固化对象（spike 定稿配方）：`LiblibAI ultra + controlType=line + solid 控制图 + 可见开口摘要 prompt`，¥0.23/张、29~76s/张

## 目标

把 spike 验证过的 L4 托管硬约束工作流接入生产渲染管线：新协议适配器 + solid 控制图产线化 +
契约全链路同步。完成后运营可在管理端配置 `liblib_ultra` 模型并（经 OPT4-4 AB 达标后）灰度切默认。

## 任务分解

### T1 solid 控制图产线化（domains/rendering）

- spike 的消隐+实心门渲染（`render_control_clean(fill_doors=True)`）从 `scripts/spike_l4_controlnet.py`
  迁入 `app/domains/rendering/`（并入 `semantic_map.py` 或新 `solid_map.py`，复用 z-buffer 管线、
  `_opening_inset` 内插、描边加粗）；
- 控制图风格开关 `render_control_map_style` 增加 `solid`（现 lineart|semantic）；admin 运行时配置
  枚举同步；
- 迁移 spike 已验行为为正式单测：门实心黑/窗描边/隐藏线剔除/描边连续（无虚线）/调色板无副作用。

### T2 `liblib_ultra` 渲染适配器（integrations/ai_render）

- 新 `liblib_ultra.py`：AK/SK HMAC-SHA1 query 签名（spike 已验算法）→ `text2img/ultra` 提交
  （`controlnet:{controlType,controlImage}`）→ `status` 轮询（终态 5/6/10，间隔 **2s**、超时可配）
  → 产出图下载（复用 `safe_http` 出站校验与限长下载）；
- **凭据存储**：`api_key_ciphertext` 存 `"{access_key}:{secret_key}"` 拼接密文（不动 schema），
  适配器解析；管理端表单提示格式；
- 429 指数退避（适配器内轻量重试,场景级重试兜底）；`auditStatus` 拒绝 → 结构化 failure_code
  （`provider_audit_rejected`）；
- `AiRenderResult`：`usage_json` 带 `pointsCost/accountBalance`（unit_price=¥10/1000 积分,
  RenderAttempt 成本可复算）；`seed` 从 `images[].seed` 回显（比 wan2.7 强）；
- **时延埋点**：提交/排队+生成/下载分段时长记入 `usage_json`（为 OPT4-4 时长维度采数）。

### T3 控制图公网 URL 供给（关键新环节）

- ultra 的 `controlImage` 仅收公网 URL（spike 实测拒收 base64）：渲染管线已将控制图落对象存储,
  为适配器生成**存储代理 HMAC 签名 URL**（公网可达,过期 ≥30min 覆盖排队窗口）;
  `AiRenderRequest.control_maps[].url` 传签名 URL,liblib 适配器消费 `control_maps`（role=lineart
  首项）而非 `control_image_bytes`；
- nginx 存储代理确认不拦非浏览器 UA/无 Referer 回源;
- **dev 环境限制**：本地 MinIO 不公网,dev 用 fake 渲染器;真机验证走生产/隧道（zhengyu.nat300.top）。

### T4 prompt 可见开口摘要（图文一致）

- 核实 `RenderPromptBuilder` 是否已注入"当前机位可见开口摘要"（方案四轮定案"prompt 只述可见开口"；
  spike ②″ 证明其对门形式有效）；未实现则本任务补齐：复用 `visible_openings` 几何推导,
  中文措辞与 spike 英文模板语义一致（"视野内恰有 N 个开口:左墙一门、正前一门…不得增减"）。

### T5 能力矩阵与配置校验

- `capabilities.py`：注册 `liblib_ultra`（roles={lineart}, supports_edit=False,
  max_control_images=1）;role=lineart ↔ controlType=line 映射在适配器内;
- `AiModelConfig` 协议枚举 + `factory.SUPPORTED_PROTOCOLS` 扩展;
- 参数经 `parameters_json`：`image_size`(默认 1280x1280)、`control_type`(line)、
  `ultra_template`(默认 5d7e67…,**配置化不硬编码**——星流模板随版本演进)、`poll_interval`、`timeout`;
- **验证连接**：带签名的 `status` 探活（假 uuid：签名错 → failed;返回业务错误码 → passed）。

### T6 契约全链路同步

- OpenAPI 再生成 → `packages/api-client` 再生成 → `apps/admin-web` 协议下拉/表单提示 + typecheck;
- 管理端连接重测按钮对新协议生效（顺带解决遗留:默认模型 verification_status='failed' 的刷新）。

## 测试清单

- 适配器：签名向量、payload 形状、轮询状态机（成功/失败/过期/超时）、429 退避、下载校验、
  凭据解析、审核拒绝归因（mock http,不打真实 API）;
- solid 渲染：spike 测试迁移 + 风格开关;
- 配置校验：协议枚举/能力矩阵/参数默认值;
- 全量回归 + ruff + admin typecheck。

## 范围外（明确不做,但已排期）

- webui 全参路径（平台第三方 ControlNet 生态不可用,spike 已判）;深度图（OPT2-4）;
  回调推送（轮询够用）;灰度切换与全量 AB（OPT4-4）;门扇找回等 prompt 调优（OPT4-4 一并评）。
- **两模型互补(排入 OPT4-4)**:①**两段式 spike 臂**——liblib 出结构底图 → wan2.7 edit 低强度
  精修(补家具/门扇/材质),3 锚点场景验"结构保持率 + 丰满度提升"(wan2.7 对*照片底图*的图生图
  结构保持是其强项赛道,与对线稿的 +0.06 不可类比;成本约 ¥2);②**失败兜底路由**——liblib
  超时/审核拒/平台故障时降级 wan2.7 保交付(供应商风险对冲),先运营手册级,自动化视 AB 结果。
  注:solid 轮"画面空"一半是 spike prompt 刻意要的(empty room),ultra 美学上限以 OPT4-4
  带家具正式 prompt 的实测为准——互补必要性届时定案。

## 风险与开放问题

- 星流模板 UUID/接口演进 → 已配置化,坏了改配置;
- LiblibAI 回源我方存储代理失败（UA/防火墙）→ T3 真机验证项,兜底为转存公有读 OSS;
- 生成时延 29~76s vs wan2.7 13s → OPT4-4 时长维度正式权衡,整户并行扇出（阶段二）+
  订阅消息形态钝化体感;
- ultra 无 seed 入参 → 评测靠 repeats,已知局限入档。

## 完成定义

- [ ] 管理端可配置 `liblib_ultra` 模型且连接验证通过
- [ ] 渲染管线以 solid 控制图 + 签名 URL 走通真实出图（staging/生产验证 1 单）
- [ ] RenderAttempt 留痕含 pointsCost/seed/分段时延
- [ ] 契约同步（OpenAPI/client/admin typecheck）+ 全量测试绿
- [ ] 阶段四计划状态同步
