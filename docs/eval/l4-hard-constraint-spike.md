# L4 托管硬约束能力 spike 协议（OPT4-2 / 决议 2026-07-07）

依据：[OPT4-0 决议](decisions/2026-07-07-opt4-0-l4-trigger-review.md)（已批准：go + 托管硬约束服务）。
**不写死型号**（与编辑 spike 同原则）：托管 ControlNet 类服务代际演进快，本协议只固化
核验标准、工作流规格与判据；具体服务/型号按核验结果填入，经 AiModelConfig 配置接入。

## 一、候选核验清单（OPT4-2 第一步，逐项填）

核验标准（全部满足才进入 spike）：

- **控制输入**：接受结构控制图（线稿/scribble/canny 或 depth），且**强度可调**（对应
  ControlNet conditioning scale，映射我方 `strength`）；
- **出图规格**：≥1280×1280（目标 2K）；
- **计费**：按张/按次计费，无最低消费或包月门槛（当前日渲染量 ≈ 0）；
- **数据面**：国内可用优先；控制图为脱敏几何图，出境评估仅在国内候选全不可用时启动；
- **接入面**：HTTP API + key（贴合现有适配器模式：同步或轮询均可）。

| 候选 | 控制输入（role/强度可调?） | 出图规格 | 单价 | 数据面 | 结论 |
|------|--------------------------|---------|------|--------|------|
| 阿里百炼 涂鸦作画 `wanx-sketch-to-image-lite` | ✓ `sketch_weight` 0-10 可调 | ✗ **仅 768×768** | 0.06元/张 | 国内 | ❌ **不合格**（见下核验） |
| 腾讯混元 图像生成（lineart/depth，蓝图 §10 备选） | 待核验 | 待核验 | 待核验 | 国内 | 待填 |
| LiblibAI 开放平台（SD/Flux + 全套 ControlNet） | ✓ 全系可调（见 2026-07-07 核验） | ✓ width/height 自由 + hiResFix 放大 | ¥10/1000 积分，单张 pointsCost 响应回报 | 国内 | ✅ **合格，spike 首选** |
| 海外通道（fal.ai / Replicate / Stability） | 待核验 | 待核验 | 待核验 | 出境评估后置 | 非首选 |

> **2026-07-07 联网核验（百炼）**：涂鸦作画 `wanx-sketch-to-image-lite` 方向对（有
> `sketch_weight` 强度、异步任务 API、0.06元/张便宜），但两条硬伤淘汰它：① 风格仅
> auto/3d cartoon/anime/oil painting/watercolor/sketch/chinese painting/flat illustration
> ——**无写实照片**，出不了照片级室内效果图；② 分辨率**锁死 768×768**，远低于 ≥1280 要求。
> 而百炼的写实图像能力（wan 系列，**含三臂 AB 在用的 `wan2.7-image-pro`**）是软约束参考
> （edit 模式已实测 +0.06 不够）。**结论：百炼里"写实"与"硬结构控制+可调强度"分属不同模型、
> 不可兼得，这条低接入成本落地路对写实室内走不通。** 转 LiblibAI 验硬约束上限（决议预案）。
> 混元接入规格待续查（战略备选，spike 不阻塞）。

### 1.1 LiblibAI 接入规格（2026-07-07 联网核验，✅ 全部标准通过）

- **Base URL**：`https://openapi.liblibai.cloud`；**异步任务**：提交端点 → `/api/generate/webui/status`
  轮询（状态机 1 等待/2 执行/3 已生图/4 审核/5 成功/6 失败/10 过期）。
- **鉴权**：AccessKey/SecretKey；签名 = HMAC-SHA1(`uri&timestamp&nonce`) → base64，
  经 query 参数 `AccessKey/Signature/Timestamp/SignatureNonce` 传递（AK/SK 从开放平台申请）。
- **端点分层**：`/api/generate/webui/text2img`（进阶模式，自定义模型全参数——**spike 用这个**）；
  `…/text2img/classic`（经典 XL 简参）；`…/text2img/ultra`（旗舰 F.1/Flux——画质升级备选，正合 2.0 节
  "Flux 备选"位）。进阶模板 UUID：`Classic15AndXLTextToImage=e10adc3949ba59abbe56e057f20f883e`。
- **ControlNet**：`generateParams.controlNet[]` 最多 **4 单元**，字段
  `sourceImage / model / controlWeight / unitOrder`——`controlWeight` 即 conditioning scale
  （映射我方 `strength`），多单元支持 lineart+depth 叠加（正合 2.0 节演进路径）。
- **预处理器枚举含 `None=0`**——2.0 节"必避的坑"有官方开关：**直喂我方矢量线稿，不二次提边**。
  类型全：`LineartStandard=32 / MLSD=8 / Canny=1 / Depth 系(Midas/Leres/Zoe/DepthAnything)`。
- **底座与 LoRA**：`checkPointId`（底模 UUID）+ `additionalNetwork[]`（LoRA）——SDXL 写实室内底模
  与室内 LoRA 在平台模型库选定（**spike 前置动作，需登录账号挑 UUID**）。

### 1.2 模型 UUID 选型（2026-07-07，公开渠道核定；首跑前务必 `--verify-only` 复核）

**2026-07-07 修订**：MistoLine 平台实测**不可用**（用户搜索提示模型不可用——第三方 ControlNet
checkpoint 的上架状态不稳定,是托管平台的固有风险）。据此改为**双路径**,首选平台内置控制：

| 路径 | 端点 | 控制方式 | 需要的 UUID | 定位 |
|------|------|----------|-------------|------|
| **① ultra（spike 首选）** | `text2img/ultra` | **平台内置 `controlType=line`**（线稿轮廓,另有 depth/pose）,不依赖第三方 ControlNet 上架 | **零**（底模=星流旗舰,固定） | 最快验证"硬约束能否钳住方位";**无强度旋钮**,无法做强度两档对照 |
| ② webui 进阶（强度对照,第二步） | `text2img` | `controlNet[]` + `controlWeight/controlMode` 全参 | 底模 **XL ArchiVision** `3f69530a66a74d6f82405d9fe31c0b37`;ControlNet 改用**通用型 ControlNet Union SDXL 1.0**（`liblib.art/modelinfo/466a7ce9ed6c4d9d80316223a15be260`,versionUuid 需页面点取,**取前先确认平台显示可用**）;LoRA（可选）Hyper-RAY XL `f22e482fb76a4fed9465453c34ea1b82` | ① 证明钳得住后,做强度/底模/LoRA 的工程化调参 |

判定逻辑：① 若 line 控制钳住方位 → 托管硬约束路线成立（OPT4-0 决议兑现）,再走 ② 调强度与美学;
① 若连内置控制都钳不住 → 排查控制图/对接方式后仍不行,回决议复评节点。

零成本复核（路径②的 UUID;查模型版本信息接口,不耗积分;ControlNet 类若不在该接口范围,
以首次提交报错为准）：

```sh
uv run python scripts/spike_l4_controlnet.py --verify-only \
    --access-key <AK> --secret-key <SK> \
    --checkpoint 3f69530a66a74d6f82405d9fe31c0b37 \
    --lora f22e482fb76a4fed9465453c34ea1b82
```
- **尺寸**：`width/height` 自由设置（XL 甜点 1024~1280，满足 ≥1280）+ `hiResFixInfo`/upscaler 放大 2K。
- **计费**：¥10/1000 积分，注册送 500 试用积分（7 天）；**每任务响应回 `pointsCost` 与
  `accountBalance`**——单张成本首跑即实测，直接填 RenderAttempt 的 unit_price 快照口径。

## 二、工作流规格（与现有契约对齐）

### 2.0 模型组合选型（L4 的"模型" = 底座 + 控制类型 + 领域 LoRA，非单一模型）

| 部件 | 选型 | 依据 |
|------|------|------|
| **控制类型**（最关键） | **lineart ControlNet 起步，depth 作辅助第二控制** | 瓶颈是方位（门窗在哪面墙、平面内位置），线稿类对**平面定位**钳制最直接（门框线画哪、出图在哪）；depth 钳的是**纵深体块**，对平面方位不如线稿直接，故非首要；**seg 不适用**——按 ADE20K 固定类别，与我方门蓝/窗绿自定义色板对不上（semantic 图在 L4 不走 seg） |
| **底座** | **SDXL + 室内/装修 LoRA**（甜点）；Flux 作画质升级备选 | SDXL 的 ControlNet + 室内 LoRA 生态最全最稳；Flux 更强但托管端 ControlNet 支持不一定齐 |
| **领域 LoRA** | 室内/装修 LoRA | 通用底座出图"洋气但不接地气"，LoRA 拉回专业装修审美，兼缓解软约束"准但空/生硬" |

**必避的坑——关预处理器**：lineart/MLSD/canny 在标准工作流默认挂**预处理器（annotator）**，作用是从**照片**提线稿/直线。我方控制图**已是矢量级干净线稿**，必须**关掉预处理器、把控制图直接作为 control hint**，否则二次提边缘会污染门窗线条、走样。这是配置托管工作流最容易踩且最伤忠实度的一点。

**spike 起步组合**：`SDXL + lineart ControlNet（关预处理器，直喂现成线框图）+ 室内 LoRA`，**单控制先验**——保持单变量，验证"硬约束能否钳住方位"；过了再叠 depth 第二控制或换 **MLSD ControlNet**（专为直线结构，墙/门/窗矩形框架钳得更刚）。

**对供应商选择的含义**：LiblibAI 因 SDXL/Flux + 全套 ControlNet + 海量室内 LoRA 齐备，最适合承载这个可调组合；百炼线稿生图是"打包黑盒"，这些部件调不动——故 spike 首选 LiblibAI 验上限，百炼作低接入成本落地候选（见[决议](decisions/2026-07-07-opt4-0-l4-trigger-review.md)候选序列）。

### 2.1 契约映射

- **输入映射**：`AiRenderRequest.control_maps[]`（role + strength）→ 候选服务的控制参数；
  - role=`lineart`：现有控制图工厂即产（当前 AB 用的就是它）——spike 首选控制信号；
  - role=`depth`：`semantic_map.py` 的 z-buffer 已算出逐像素深度，导出灰度图是小步扩展
    （OPT2-4 的正式实现随阶段二，spike 需要时可先做最小导出）；
  - role=`semantic`：作辅助条件（若候选支持多控制输入）。
- **输出映射**：产出图 bytes/尺寸/供应商请求 ID/usage → `AiRenderResult`（不变）。
- **prompt**：沿用 RenderPromptBuilder（风格模板 + 可见开口摘要）；硬约束下结构由控制图钳制，
  prompt 不再承担结构描述职责的验证也纳入 spike 观察项。
- **确定性**：固定 seed 可复现（若候选支持）；参数全量落 RenderAttempt 快照。

## 三、spike 协议（2~5 场景，先证"钳得住"再谈全量）

### 运行（脚本已就位：`scripts/spike_l4_controlnet.py`，2026-07-07）

```sh
# 路径①(首选,零 UUID):星流 ultra 内置线稿控制,三锚点 × 1 = 3 张
uv run python scripts/spike_l4_controlnet.py --out runs/l4-spike \
    --access-key <AK> --secret-key <SK>

# 路径②(强度对照,第二步):webui 进阶模式,三锚点 × 强度两档 = 6 张
uv run python scripts/spike_l4_controlnet.py --out runs/l4-spike-webui --api webui \
    --access-key <AK> --secret-key <SK> \
    --checkpoint 3f69530a66a74d6f82405d9fe31c0b37 \
    --control-model <ControlNet-Union-SDXL-versionUuid> [--lora <LoRA-UUID>]
```

默认 `--api ultra`（`controlType=line`,无强度档位,每场景一发）；webui 模式:强度两档
（0.8/1.0）、`preprocessor=0`（None，直喂线稿不二次提边）、`controlMode=2`
（ControlNet 优先，测上限）、固定 seed=42。控制图两模式相同,与三臂 AB 同代码路径
（`render_room_wireframe`）现场重建。
产物：`<scene>-control.png`（对照用控制图）、`<scene>-w<强度>-0.png`（产出图）、
`probes.json`（时延/pointsCost/accountBalance/审核状态/参数快照，密钥不落盘）。
`sourceImage` 默认 base64 data-uri；若供应商拒收，`--b64-raw` 试裸 base64，
仍不行则 `--url-map`（JSON：`{"alias:room_id": "公网URL"}`）走 URL 模式。

场景选择（复用评测夹具，与三臂 AB 同机位同控制图，可直接对照）：

1. `cache-l-3r-01` 主卧（2 开口，横窗形状曾被 reference 画错）；
2. `cache-l-8r-02` 客厅（3 开口，**reference 曾把正对门画成窗**——方位钳制的试金石）；
3. `cache-x-11r-05` 5 开口客餐厅（最难，三臂均 ~2-4/5）。

判据（对照三臂同场景基线）：

- **主判据**：上述已知失败点是否被钳住——客厅正对门必须是门、5 开口场景召回 ≥4/5 且方位全对；
- 量化口径与全量评测一致（召回/方位/逐房间通过），人工逐开口核对（n 小，不用 VLM）；
- **美观度**：软约束 edit 模式曾出现"准了但空/生硬"，记录硬约束下是否更严重（strength 高低两档对照）；
- 时延/单价/限流实测入 `probes.json` 同款留档。

止损条件（任一命中即停，回决议复评节点）：

- 候选全部不满足核验标准（→ 启动 OPT4-1 自托管 spike，决议已载明）；
- spike 场景硬约束后方位仍错（说明控制信号或对接方式有误，先排查再扩大）；
- 单价超过当前 wan2.7 路径 5 倍且无质量优势。

## 三.5 spike 首轮判定（2026-07-07，路径① ultra line 控制,3/3 成功）

工程数据：¥0.23/张（23 积分/张）、31~55 s/张、固定输出 1280²、审核全过（auditStatus=3）。
接入过程实录（都已修复入库）：本机代理掐国内 API TLS→`trust_env=False`；ultra 的
`controlImage` 拒收 base64 须公网 URL→`--url-map`；连发 429→`--sleep 6` + 退避重试。

| 场景 | 逐开口判定 | 判定 |
|------|-----------|------|
| 主卧（2 开口） | 横窗形状与位置正确（reference 曾画成竖窗）、右墙门正确；左墙多生成一窗（误生成 +1） | **2/2 通过** |
| **客厅（试金石）** | **正对门 = 真实双开门**（reference 曾画成两扇窗）、左门 ✓、右门 ✓ | **3/3 通过** |
| 5 开口客餐厅 | 左窗 ✓、后区门 ✓，其余被木饰面/镜面吞掉；控制线大量具象化 | 部分（~2-3/5） |

**结论一（主判定,达成）：托管硬约束确实钳住方位。** 三臂软约束的标志性失败（客厅正对门
→窗）被 ultra 线稿控制修正——且这还是**无强度旋钮**的简参模式。OPT4-0 决议的
"托管硬约束路线"能力面成立。

**结论二（新失败模式）：控制线被具象化。** 模型把线框的辅助线（墙厚双线、开口内外框、
顶地边界）当作实体画出——客厅出现金色金属框"雕塑"、5 开口场景满屋黑色线材,控制图越密
越严重。**属可调工程问题**（控制强度全程 1.0 且无法调低所致）,不是软约束那种机制天花板。
对策按优先级：路径②的 `controlWeight` 降档（0.5/0.8）+ `endingControlStep≈0.8`
（收尾阶段释放控制,让模型"抹掉"辅助线）+ 负面词（wireframe/wire sculpture/metal frame）;
必要时精简控制图线集（仅墙角线+开口矩形）。

**下一步 = 路径②**（webui 全参,见上表）：验证降档强度能否既保方位又消伪影。

**②′ 轮判定（2026-07-07,消隐净化控制图,3/3 成功,¥0.23/张）：伪影全消,但钳制变松。**
主卧 2/2 保持（横窗✓右门✓,首轮的误生成窗也消失）;**客厅退步 ~1/3（正对门丢失**,变成
长凳+条纹墙**）**;5 开口 ~2/5 持平（侧视开口条被读成墙板拼缝——远好于黑线雕塑）。
**关键发现:控制图信息密度 ≈ ultra 里隐藏的"强度旋钮"**——全边线=强钳制+重伪影,
消隐净化=零伪影+钳制松,两轮正好夹出 trade-off,对 OPT4-3 工作流固化是直接输入。
**第三轮（②″）= 控制图不动,补文字信号**:spike prompt 此前只字未提门窗,而生产 prompt
工厂本就注入"可见开口摘要"（图文一致,蓝图 §5-⑥）——spike 不代表生产形态。
`scene_prompt` 已接 `visible_openings` 推导（"exactly N wall openings: a doorway on
the left wall; …; do not add or remove"）,单变量验证文字能否找回正对门。

**②″ 轮判定（2026-07-07,clean 控制图 + 开口摘要 prompt,3/3 成功）：文字没找回正对门。**
主卧 2/2（右门从移门回正为标准平开门——文字对"门的形式"有效;左墙误生成窗仍在,"禁止增减"
没拦住）;客厅仍 ~1/3（**正对门仍被画成窗**——城市景观窗);5 开口 ~2/5 持平（还多了误生成
家具,prompt 的 empty 也没拦住）。伪影保持为零。**结论:文字信号不足以翻转"远墙居中矩形=窗"
的模型先验**——该位置背光、居中、小矩形,对生成先验太像窗;开口摘要保留（生产形态、对门形式
有效）,但主攻手段升级为控制图侧的定向加权。

**②‴ = solid 风格**:门 = **实心黑矩形**（"黑洞=门洞"天然语义,黑块不可能被画成透光窗）,
窗保持描边框,墙线维持 clean 轻量——只加强失分点,不恢复隐藏线杂讯。`--control-style solid`
已实现,流程同 ②′（controls-only 出图 → 图床 → url-map → 实跑）。

## 三.9 ②‴ 轮判定（2026-07-07,solid 控制图,3/3 成功）：**spike 通过,配方定稿**

| 场景 | 判定 | 细节 |
|------|------|------|
| 主卧 | **2/2 ✓** | 前墙窗✓(宽度略缩)、右墙门洞✓;误生成清零(前三轮的左墙幽灵窗消失) |
| **客厅(试金石)** | **3/3 ✓** | **正对黑洞=标准门洞**(可透视后屋、地板延续)、左门洞✓、右门✓ |
| 5 开口 | **4/5 ✓** | 左近门/右门/后区门/后墙窗全对;唯一丢失=左侧极窄侧视窗(投影宽贴 2% 阈值边界) |
| 伪影 | **全零** | 墙板竖缝属轻度纹理化,可 prompt 微调 |

**四轮迭代收敛路径**:①全边线(钳住 3/3 但金框/黑线伪影)→ ②′消隐(零伪影但正对门丢,
控制图密度=隐藏强度旋钮)→ ②″加开口摘要 prompt(门形式回正,先验没翻)→ **②‴门=实心黑
(黑洞语义直接翻先验,钳制与净度兼得)**。

**L4 托管工作流配方(OPT4-3 固化对象)**:
`LiblibAI ultra(星流旗舰) + controlType=line + solid 控制图(消隐墙线 z-test 描边加粗
+ 门实心黑矩形 + 窗描边框,开口内插至内壁面) + 可见开口摘要 prompt(图文一致)`。
工程参数:¥0.23/张(23 积分)、29~76 s/张、1280²、异步提交+轮询、AK/SK 签名。

**已知局限(带入 OPT4-3/评测)**:门画成无扇门洞(黑洞语义自然结果,门扇 prompt 侧找回);
窗形状跟随比门松;极窄侧视开口易丢(与匹配集阈值口径一致的边界);ultra 无 seed(单图不可
复现,评测靠 repeats);无强度旋钮(密度即旋钮)。

**OPT4-2 完成**:候选核验(百炼✗/LiblibAI✓/混元备选)+ 工作流定义(上表)+ 能力 spike
(四轮,判据达标)。→ OPT4-3 适配器接入(新协议 + solid 控制图产线化 + 能力矩阵 + 契约同步)。

**2026-07-07 追记：路径②原形态不可行,改道 ②′。** ControlNet Union SDXL 1.0 平台同样提示
"模型未发布"——MistoLine + Union 连折两个,判定为**平台第三方 ControlNet checkpoint 在线生图
生态整体不可用**（非个例;对 OPT4-3 的含义:适配器按 ultra 形态接入,不做第三方 ControlNet
选型）。改道 **②′ = 留在 ultra,净化控制信号**:首轮具象化的"金框/黑线"元凶主要是生产线框图
里被墙挡住的**隐藏线**(全边线直出,无遮挡剔除)。新增 `--control-style clean` = 复用语义
光栅化的 z-buffer 管线,面片全涂白、只留 z-test 描边(隐藏线剔除)+ 描边加粗——建筑消隐线图。
流程:`--controls-only --control-style clean` 出净化控制图(0 积分)→ 上图床 → 更新
url-map → ultra 实跑 3 张,对照首轮看具象化是否消退、方位是否保持。若 ②′ 仍有残留伪影,
再叠 prompt 负面词;强度旋钮的工程化(conditioning scale)留给 OPT4-3 按 ultra 实际能力谈。

读现有渲染链路代码得到三条硬结论，直接框定 OPT4-3 范围（联网候选报价核验另计）：

1. **L4 必然是新适配器/新协议，不是现有 `ali_multimodal` 的参数微调。**
   `ali_multimodal.py` 把控制图当作**多模态对话消息内容**下发（`input.messages[].content[].image`
   base64 data-uri，见 `_request_payload` L97-114），模型只当松散参考，**没有 conditioning-scale/
   strength 旋钮**——这就是它天然软约束的根因。DashScope 的结构控制（线稿/ControlNet）型号走的是
   **另一套 API 形态**（异步任务提交 + 轮询，带控制权重参数），与本适配器的流式对话不同。故即使
   "同 dashscope 生态"候选，也要新写适配器（与计划 OPT4-3 "新增 AiRenderAdapter 实现" 范围一致）。

2. **契约缺口已定位（OPT4-3 补齐清单）：**
   - `base.py::AiRenderControlMap` **无 `strength` 字段** → 需新增（映射 ControlNet conditioning scale）；
   - `capabilities.py`：`CONTROL_MAP_ROLES` 现仅 `{lineart, semantic}` → 需加 `depth`；
     `ProtocolCapabilities` **无 `supports_strength`/强度维度** → 需加维度并注册新协议
     （文件注释已预留"depth / style_ref / 多图 / strength 届时加维度"）。

3. **深度图（最强硬约束信号）从现有 z-buffer 导出是小步，非新工程。**
   `semantic_map.py::build_semantic_canvas` 的 `zbuffer` 已逐像素存 `w=1/zc`
   （透视校正逆深度，L83 + L301-302："越大越近，0=无穷远"），在**同一次几何遍历**里算好。
   导出深度 PNG = 取该 buffer 归一化到灰度 + emit，无新几何、无 GPU、无 Blender。
   正式实现属 OPT2-4；**spike 可先用 lineart 控制图起步**（三臂 AB 已在产，零新增代码），
   仅当选定候选是 depth 控制型时才需先做这步最小导出。

**对 spike 顺序的影响**：先用现成 lineart 控制图 + 新适配器打通选定的托管结构控制服务
（第三节三场景）；若首选候选走 depth，则先补 z-buffer 深度导出。

## 五、通过后的路径

spike 通过 → OPT4-3 适配器接入（新协议 + `strength` 字段 + 能力矩阵加 depth/strength 维度 +
管理端/OpenAPI/client 同步）→ OPT4-4 全量 AB（L4 vs L1/L2/L1-edit 四维对比）→ 达标灰度。

## 六、LI-4 家具体块硬约束 spike（2026-07-09，阶段五最后一公里）

**背景**：OPT4-2 定稿配方钳住了**门窗结构**，但家具位置仍是模型自由发挥——用户在小程序拖动家具（LI-2/LI-3）的覆盖，经 `layout_to_prompt_text` 时**坐标被刻意丢弃**（相机视角方位相对，"留给控制图"），软约束到不了出图。本 spike 验证把**家具体块画进 solid 控制图**能否让用户摆位硬约束地体现在效果图里。

**双模型定位（关键，决定判据宽松度）**：走 OPT4-5 双模型链——A（liblib solid + 家具体块）出**结构 + 家具位置准**的底图（家具是盒子无妨），B（wan2.7 img2img）精修成真实家具**并保持位置**（OPT4-4 已证 B 对照片底图结构保持是强项）。所以 A 只需"家具在对的位置"，不需好看；判据核心是 **A 是否钳住位置 + 不破坏门窗**，家具美观交给 B。

**三档强度变体**（`--furniture-style`，仅 `--control-style solid` 生效；同一相机投影、z-buffer 消隐，与墙门窗同权威渲染路径）：

| 变体 | 画法 | 本地控制图预判（cache-l-3r-01:22，2026-07-09） |
|---|---|---|
| `footprint` | 家具地面占位框描边（最轻） | ✅ 干净、门窗完整；疑虑=太轻，ultra 可能不识别为"家具" |
| `wireframe` | 3D 盒线框（中） | ⚠️ 有立体感，但高家具（衣柜 2.2m）线框与墙线交织偏乱 |
| `filled` | 盒面灰填充（强） | ❌ 高家具实心灰盒**糊掉左窗**，过强破坏结构——预期真机淘汰 |

`none`（默认）= 不画家具，OPT4-2 配方逐字节不变（回退/对照）。

### 运行

```sh
# ① 出控制图(不调 API、不需凭据):三锚点 × 三变体 = 9 张,先看再上图床
for fs in footprint wireframe filled; do
  uv run python scripts/spike_l4_controlnet.py --out runs/li4-furniture \
      --control-style solid --furniture-style "$fs" --controls-only
done
# ② 上图床、填 --url-map(键=alias:room_id→直链),实跑 A;
#    凭据从管理端 liblib_ultra 模型自动读,不上命令行:
uv run python scripts/spike_l4_controlnet.py --out runs/li4-furniture \
    --control-style solid --furniture-style footprint \
    --use-default-model --url-map <url-map.json>
# ③ A 出图再走 B(wan2.7 edit img2img)精修补家具美学、保位置
```

### 判据（人工判定，优先 footprint / wireframe，filled 作强对照）

- **[钳位]** A 底图家具是否落在控制图指定位置（对比 footprint 框）——软约束的"方位瓶颈"是否被翻转；
- **[结构]** 门窗是否仍清晰、未被家具体块糊掉（filled 的窗遮挡是硬伤，重点看 footprint/wireframe 有无类似）；
- **[美学]** B 精修后家具是否真实、位置是否保持（双模型链末端）；
- **[取舍]** 若无变体同时满足钳位 + 结构，则硬约束此路不通，回退：软约束（prompt 增强方位，接受瓶颈）或降级 LI-3 为"仅记录不保证出图"。

### 决策（真机后填）

- [ ] 通过变体：______（footprint / wireframe / filled / 均不通过）
- [ ] 若通过 → 产线化：`render_room_solid` 已带 `furniture_layout`/`furniture_style` 参数，pipeline `_render_scenes` solid 分支传入 `solve_room_layout` 结果（LI-4 骨架已消费覆盖，仅需把 layout 透传至控制图）+ 运行时配置 `render_furniture_control_style` 开关；
- [ ] 若不通过 → 记录反例，回退软约束或降级 LI-3 交互语义。
