# 阶段 B：AI 渲染质量评测与结构语义裁决设计

- 日期：2026-07-26
- 状态：已确认（2026-07-26，完成设计评审修订）
- 上位设计：[AI 唯一生产渲染链优化设计](2026-07-24-ai-only-production-rendering-design.md)
- 前置基线：[AI 唯一生产渲染链设计](2026-07-24-ai-only-production-rendering-design.md)
- 对应范围：上位设计 §10、§13、§17、§18 阶段 B1/B2
- plans：
  - [AI-RENDER-300 B1 评测报告](../plans/2026-07-26-ai-render-300-b1-evaluation-report.md)
  - [AI-RENDER-400 Q3 Pilot 准入记录](../plans/2026-07-26-ai-render-400-q3-pilot-admission-record.md)

## 1. 决策结论

阶段 B 不以“继续增加生成模型能力”为目标，而是建立一套可复算、可校准、可审计的质量系统，使平台能够回答：

1. 本次渲染输入和产物在技术上是否完整、有效；
2. 产物是否存在可由确定性规则识别的伪影；
3. 产物是否保留当前机位应看到的空间类型、门窗和核心家具；
4. 自动裁决的误杀率、漏检率和置信度是否达到生产准入要求；
5. 后续阶段 C 应选择局部修复、全局重试还是明确失败。

阶段 B 拆成两个独立里程碑：

- **B1 / AI-RENDER-300**：固定评测集、人工标注规范、版本化质量报告和 Q0-Q2 确定性规则；
- **B2 / AI-RENDER-400**：Q3 结构语义报告、`quality_vlm` shadow 调用、人工标注校准与准入证据。

B1 完成后仍只允许内部测试。B2 达到退出条件前，新 Q2/Q3 规则不得改变 `selected`、场景状态、配额、通知或用户可见结果。

## 2. 设计原则

### 2.1 可复算与可追溯分层

每份报告必须绑定：

- `SceneSpecSnapshot`、相机、布局和 ControlBundle hash；
- 渲染资产 content hash；
- 质量报告 schema version、policy version 和规则版本；
- 质量配置 hash；
- 外部质量模型配置 hash 和 `quality_vlm` attempt ID（仅 B2）；
- 代码版本、运行时间和完整 issues/metrics。

- Q0-Q2 是确定性报告：同一 canonical 输入、schema、policy、规则和依赖版本必须产生相同 `report_hash`；
- Q3 是外部模型报告：只要求同一已落库 attempt 的响应可以重新解析出相同报告，不承诺不同 attempt 的模型输出一致；
- Q3 跨 attempt 比较必须依赖模型配置、Prompt、输入图片、供应商响应和 usage 的 provenance 链，不能把相同 Prompt 当作可复现证据。

### 2.2 规则、模型和状态机解耦

- Q0-Q2 规则只返回结构化报告，不直接修改 ORM 状态；
- Q3/VLM 只返回结构化语义报告，不直接选择资产；
- 是否 hard gate 由独立 policy 决定；
- 阶段 B 默认 policy 为 `shadow`；
- 只有通过标注集校准并获得明确评审结论的规则，后续才可进入 `hard_gate`。

### 2.3 不用美观度抵消结构错误

空间类型、门窗、核心家具和严重结构漂移属于独立门槛。美观度只能用于结构合格候选之间的排序。

### 2.4 低置信度不等于失败

Q3 输出必须支持 `PASS | FAIL | UNKNOWN`。低置信度、证据不足或模型输出不可解析时进入 `UNKNOWN`，不得单独拒绝资产。

### 2.5 B1 与 B2 分离验收

B1 是确定性质量工程，B2 是带人工标注、视觉模型和统计校准的独立 ML 质量项目。B2 不得因为 B1 代码完成而提前标记完成。

## 3. 当前基础与缺口

### 3.1 可直接复用

- `rendering/preflight.py`：生产前置结构、相机、控制包和模型能力检查，Q0 复用其结构化结果；
- `rendering/control_bundle.py`：ControlBundle、控制图 hash 和 provenance；
- `rendering/quality.py`：尺寸、空白、纯色和线框泄漏基础规则；
- `rendering/instance_map.py`：家具实例 ID、bbox、可见像素和遮挡信息；
- `rendering/perspective.py`：当前相机下可见门窗集合；
- `RenderAttempt`：已预留 `quality_vlm` attempt 语义及输入、模型、usage、价格和耗时字段；
- `RenderAsset.provenance_manifest_json`：可写入质量报告引用；
- `scripts/eval_lib.py`、`run_eval.py`、`score_eval.py`、`score_eval_vlm.py`：已有离线跑批、双评分员、VLM 打分和校准工具。

### 3.2 必须补齐

- 当前 `BasicQualityChecker` 以抛异常为主，没有版本化报告契约；
- 解码失败在部分规则中被忽略，Q1 无统一裁决；
- Q2 缺严重过曝/欠曝、异常边框、全图与局部线框覆盖率等稳定指标；
- 评测夹具规模和覆盖维度不足，尚不能支持 95%/98%/99% 门槛；
- 现有 VLM 脚本输出不是生产 `quality_vlm` attempt，也没有固定 JSON schema、模型快照和失败隔离；
- 没有不可变质量报告实体，资产 provenance 尚未写入质量报告 id/hash/version；
- 没有 Q3 的结构化期望摘要和可见家具目标集合；
- 没有误杀、漏检、低置信度占比及置信区间的统一计算。

### 3.3 供应商已知能力约束

`AI-RENDER-100` 已对生产模型 `wan2.7-image-pro` 得出有条件 GO，阶段 B/C 必须按实测能力设计：

- **seed 不可用**：供应商会静默忽略未支持的 `seed`；重复输出只能记录为独立随机调用，自动重试必须改变控制表达、Prompt 或已评测模型，不能声称通过 seed 复现；
- **mask 不可用**：当前局部编辑只支持矩形 bbox，不支持像素级 mask；Q2/Q3 的对象定位必须输出 bbox，非矩形修复能力不得写入阶段 C 前提；
- **bbox 不冻结保护区**：bbox 是重绘引导区，不是保护区；阶段 C 接入局部修复前，修复前后保护区域漂移检测必须是 hard gate；
- 阶段 B 的评测清单必须保留上述能力快照，模型或协议能力变化后重新执行对应固定评测，不能依据参数名推断能力。

## 4. 总体架构

```text
SceneSpec + Camera + Layout + ControlBundle
                    |
                    v
              AI 主渲染资产
                    |
                    v
       Quality Evaluation Request（幂等）
                    |
          +---------+---------+
          |                   |
          v                   v
   B1 Q0-Q2 Engine      B2 Q3 Shadow Judge
   确定性、无外部调用      VLM/检测器/人工标签
          |                   |
          +---------+---------+
                    v
           RenderQualityReport
                    |
        +-----------+-----------+
        |                       |
        v                       v
  Asset provenance        离线评测与校准
  id/hash/version          误杀/漏检/置信区间
                                |
                                v
                       GO / EXTEND / NO_GO
```

阶段 B 的在线接入采用异步 shadow：

1. 渲染资产完成当前既有选择流程；
2. 事务内写入质量评测 outbox 事件；
3. 独立 quality worker 幂等执行 Q0-Q2；
4. B2 启用时再执行 `quality_vlm` shadow；
5. 报告写入数据库并更新资产 provenance 引用；
6. 阶段 B 不反向修改既有 `selected` 和用户结果。

该顺序避免新评测系统影响当前渲染时延和成功率。后续 hard gate 若获批准，再由阶段 C/D 设计“候选先评测、通过后 selected”的事务顺序。

## 5. 版本化质量报告

### 5.1 数据模型

新增不可变表 `render_quality_reports`：

| 字段 | 说明 |
|---|---|
| `id` | UUID |
| `tenant_id` | 租户隔离与审计，外键 `ON DELETE RESTRICT` |
| `render_scene_id` | 对应场景，外键 `ON DELETE RESTRICT` |
| `render_asset_id` | 被评测资产，外键 `ON DELETE RESTRICT` |
| `report_type` | `deterministic | semantic` |
| `schema_version` | 报告结构版本，例如 `quality-report-v1` |
| `policy_version` | 阈值和裁决策略版本 |
| `mode` | `shadow | hard_gate`，阶段 B 固定为 `shadow` |
| `decision` | `PASS | FAIL | UNKNOWN` |
| `input_hash` | SceneSpec、相机、布局、ControlBundle、资产和配置的组合 hash |
| `report_hash` | canonical JSON SHA-256 |
| `rule_versions_json` | 参与报告的规则、算法和依赖版本 |
| `metrics_json` | 可复算数值指标 |
| `issues_json` | 结构化问题列表 |
| `source_attempt_id` | B2 的 `quality_vlm` attempt，可空；有值时外键 `ON DELETE RESTRICT` |
| `runtime_version_json` | 代码、规则、依赖版本 |
| `created_at` | 创建时间 |

唯一约束：

```text
(render_asset_id, report_type, schema_version, policy_version, input_hash)
```

报告 insert-only。规则或阈值变化必须生成新 `policy_version` 和新报告，不覆盖旧结果。

ORM relationship 和数据库外键均不得配置从 tenant、scene、asset 或 attempt 到质量报告的删除级联。有质量报告引用的父记录不能硬删除；资产二进制可以按独立存储生命周期清理，但资产元数据必须保留。质量报告只允许由独立、可审计的保留策略显式清理，父记录删除不得连带删除报告。

### 5.2 Canonical 报告文档与 hash

`report_hash` 定义为 canonical 报告文档的 SHA-256，不对数据库整行直接求 hash。canonical 文档只包含：

- `schema_version`、`policy_version`、`report_type`、`mode` 和 `decision`；
- `input`；
- `rule_versions`；
- 经过 schema 规范化的 `metrics` 和 `issues`。

必须排除：

- `report_hash` 自身；
- `id`、`tenant_id`、`render_scene_id`、`render_asset_id`、`source_attempt_id`；
- `created_at`、任务排队/执行时间、host/process、provider request id；
- usage、成本和其他运行审计元数据；
- 不参与程序裁决的自由文本 `message`。

序列化规则固定为：

1. UTF-8；
2. JSON object key 递归字典序；
3. array 保持 schema 定义顺序；`issues` 先按 `code`、对象 id、bbox 排序；
4. 禁止 `NaN`、`Infinity` 和 `-Infinity`；
5. 浮点值按字段 schema 规定的小数位量化，`-0` 规范为 `0`；
6. 无多余空白，使用稳定 JSON number 表示。

Q0-Q2 的稳定性断言是：相同 canonical 输入、schema、policy、rule versions 和依赖版本得到相同 `report_hash`。`runtime_version_json` 仍单独留痕，但 host、时间、部署实例等非决定性字段不进入 hash。

不同 case、attempt 或 asset 可以产生相同 `report_hash`，其含义仅是“质量事实内容相同”，不表示同一评测样本，也不用于跨资产合并。行身份和幂等仍由报告唯一约束决定。

### 5.3 报告契约

```json
{
  "schema_version": "quality-report-v1",
  "policy_version": "q0-q2-shadow-v1",
  "report_type": "deterministic",
  "mode": "shadow",
  "decision": "PASS",
  "rule_versions": {
    "q0_reconciliation": "q0-reconciliation-v1",
    "q1_technical": "q1-technical-v1",
    "q2_artifacts": "q2-artifacts-v1"
  },
  "input": {
    "scene_spec_hash": "...",
    "camera_hash": "...",
    "layout_hash": "...",
    "control_bundle_hash": "...",
    "asset_content_hash": "...",
    "quality_config_hash": "..."
  },
  "metrics": {},
  "issues": [
    {
      "code": "quality_technical_overexposed",
      "severity": "error",
      "decision": "FAIL",
      "metric": "highlight_clip_ratio",
      "value": 0.42,
      "threshold": 0.25,
      "confidence": 1.0,
      "bbox": null,
      "evidence": {}
    }
  ]
}
```

`message` 只用于排障和展示，状态机不得解析文本。程序决策只读取稳定 code、decision 和 metrics。

`quality_config_hash` 直接来自任务创建时冻结的质量配置快照：对 `config_freeze.py` 的 `QUALITY_CONFIG_V1` 快照做上述 canonical JSON SHA-256。Q2 的新增阈值和算法由 `policy_version` 与 `rule_versions` 管理，不另建一份同名运行时配置。

### 5.4 Provenance

`RenderAsset.provenance_manifest_json` 增加引用，不复制整份报告：

```json
{
  "quality_reports": [
    {
      "id": "...",
      "type": "deterministic",
      "schema_version": "quality-report-v1",
      "policy_version": "q0-q2-shadow-v1",
      "report_hash": "...",
      "decision": "PASS"
    }
  ]
}
```

更新 provenance 时必须带资产当前 content hash 条件，禁止旧评测任务把报告挂到已变化资产。

## 6. B1：评测基础与 Q0-Q2

### 6.1 Q0 输入一致性

Q0 的唯一新增职责是对账，不再实现一套结构、相机或控制包校验器。生产 pipeline 必须把 `run_preflight` 的结构化结果或等价的已提交 provenance 随质量请求留痕；Q0 调用现有 preflight 公共函数或读取该结果，不复制其判断逻辑。

Q0 报告至少对账：

- preflight 结构化结果中的 SceneSpec、相机、布局、尺寸契约和 ControlBundle schema/version；
- 控制图 role、delivery、尺寸、content hash、bundle hash 与实发控制图集合；
- `RenderAttempt.input_hash`、`RenderAsset.render_input_hash`、当前重建 `bundle_hash`；
- 资产对应 generation attempt、scene claim、renderer config hash 和 provenance。

已有 preflight 校验失败仍由生产前置流程处理；Q0 只把已校验事实和跨记录 hash 不一致转成可审计 issue。若历史数据没有结构化 preflight 结果，可调用同一个 `run_preflight` 实现回放；不得在 Q0 复制规则。

### 6.2 Q1 技术质量

Q1 规则：

- 字节存在且可完整解码；
- MIME、扩展名和真实格式一致；
- 宽高、宽高比和尺寸契约一致；
- content hash 与存储对象一致；
- 非空图、非单色图；
- 对象路径存在，签名 URL 仅作访问验证，不进入报告明文；
- alpha、ICC/EXIF 旋转和异常裁切按版本化策略规范化。

Q1 继续保留现有已上线硬检查行为。重构为报告引擎时必须提供兼容适配器。无漂移的判定标准是：对同一固定资产语料，新旧执行路径产生相同的 `QualityCheckError.issues[].code` 多重集合，并保持相同的场景成功/失败结果；message 和 issue 顺序不作为兼容契约。

线框泄漏归属 Q2。当前 pipeline 层的 `looks_like_wireframe_leak` 及其既有 hard check 必须纳入兼容回归，B1 不删除、不放宽；B1 新增的局部/全局覆盖率规则只写 shadow 报告，后续经评测后再决定是否替换旧启发式。

### 6.3 Q2 图像伪影

首版只实现可解释、可构造正负样本的规则：

- 线框泄漏：连通区域、细线密度和画面覆盖率，区分局部与全图；
- 严重过曝：高亮裁切比例、亮度均值和动态范围；
- 严重欠曝：阴影裁切比例、亮度均值和动态范围；
- 异常边框：四边固定色带、黑边/白边宽度和覆盖率；
- 图像损坏：截断、局部解码失败和异常色块。

Q2 新规则在 B1 全部为 shadow。阈值只能来自标注集校准，不直接沿用经验常量进入 hard gate。

### 6.4 评测集与人工标注

固定评测集要求：

- 不少于 100 个 case；
- 每个模型配置、每个 case 不少于 3 次输出；
- 按空间类型、户型形状、机位、遮挡、风格、横竖画幅分层；
- 同一户型的变体不能跨 calibration/holdout，避免数据泄漏；
- 建议 70% calibration、30% holdout；
- Q1/Q2 同时包含自然失败样本和程序化构造的确定性负样本；
- 夹具使用 alias 和 hash，不含 plan id、小区、地址、手机号或用户身份；
- 原图和生成图写对象存储或 git-ignore run 目录，仓库只保存脱敏 manifest、schema、标签和 hash。

### 6.4.1 小样本 Shadow Pilot 例外

若仅验证 Q3 shadow 的协议、异步链路和运行指标，可使用独立、版本化的小样本 pilot。
本轮 `q3-pilot-30-v1` 固定为 10 个不同户型族 case × 3 次独立 generation = 30 个输出；
它保留原始 family split 仅供未来扩样追溯，但本轮不进行人工标注或正式 holdout 比较。

pilot 只能报告严格 JSON 有效率、`PASS | FAIL | UNKNOWN`/置信度/issue 分布、调用成功率、
时延和成本，结论固定为 `EXTEND`。它不得替代本节的 ≥100 case 要求、不得报告人工真值
precision/recall/F1 或误杀/漏检，也不得作为 `GO`、hard gate 或用户可见裁决的依据。

标注采用双评分员加仲裁。B1 标签只覆盖技术质量和 Q2 伪影，不要求评分员判断复杂结构语义。

### 6.5 统计口径

报告必须给出：

- 分子、分母和点估计；
- 单侧 95% Wilson 置信区间；
- 按空间类型、机位、风格和画幅分层结果；
- 规则误杀率、漏检率和 `UNKNOWN` 占比；
- 模型调用技术成功率、P50/P95 时延和成本；
- calibration 与 holdout 分开报告。

样本量不足时输出 `INSUFFICIENT_SAMPLE`，不得把点估计包装为准入结论。

统计分母按独立生成输出计算：一次真实 generation provider 调用产生的独立 attempt/asset 记一个样本；质量任务重试、同一报告重复投递和重复读取不增加分母。每个 case 的“不少于 3 次输出”指至少 3 次独立生成调用，不要求或假定 seed 可用。不同输出即使内容相同、`report_hash` 相同，仍按不同 generation attempt 计数；同一资产的幂等报告只计一次。

## 7. B2：Q3 结构语义质量

### 7.1 结构化期望摘要

Q3 不让 VLM 自由猜测目标。系统先从冻结输入构造 `SemanticExpectationV1`：

- 目标 `room_type`；
- 当前机位可见门窗：id、kind、屏幕方位、归一化 bbox；
- 当前机位可见核心家具：instance id、category、屏幕 bbox、可见比例、遮挡率；
- 相机 horizon、主要消失方向和构图安全区；
- 允许变化项：材质、软装细节、装饰摆件；
- 禁止变化项：空间类型、门窗数量与方位、核心家具类别与主要位置；家具位置匹配同时
  包含方向和贴墙关系，`semantic_footprint_v1` 的类别轮廓、旋转方向和 instance 图
  是该判断的共同证据。

期望集合必须使用 `perspective.py`、Semantic 图和 instance 图的同源投影结果，不按房间全量对象计算。

### 7.2 Q3 报告字段

至少包含：

- `room_type_match`；
- `visible_opening_recall`；
- `unexpected_opening_count`；
- `opening_position_match`；
- `core_furniture_recall`；
- `furniture_position_match`；
- `camera_composition_match`；
- `wireframe_or_placeholder_detected`；
- `severe_structure_drift`；
- `aesthetic_score`；
- `confidence`；
- `issues[]`。

每个对象级问题尽量携带 expected id、observed bbox 和证据索引，为阶段 C 的 bbox 局部修复提供输入。
床头/靠背翻转、旋转到另一面墙或改变冻结布局中的贴墙关系，统一记为
`furniture_position_match=false` 和 `quality_structure_furniture_position_drift`。

### 7.3 Quality VLM 边界

新增独立 `QualityVlmAdapter`，不复用图片生成 `AiRenderAdapter`：

- 输入：效果图、whitebox、semantic、instance 可视化图和结构化期望摘要；
- 输出：固定 JSON schema；
- 调用前创建 `quality_vlm` write-ahead attempt；
- 保存模型、版本、Prompt hash、图片 hash、usage、价格和耗时；
- 不把 base64、签名 URL、API key 写日志或数据库；
- JSON 解析失败、超时和限流使用稳定 `quality_vlm_*` 错误码；
- 阶段 B2 失败只记录 `UNKNOWN`，不得影响当前 selected。

质量模型配置必须冻结。job 创建时在质量配置快照中记录质量模型 config id、协议、模型名、参数和 policy version；运行时只从模型实体读取密钥。Q3 保持 `shadow` 时，
无论报告为 `PASS`、`FAIL`、`UNKNOWN` 或质量模型调用失败，都不得阻断成功生成资产的
selected 状态和小程序展示。

### 7.4 校准与准入

VLM 先在 calibration 集运行，再冻结 Prompt、schema、模型和阈值，最后一次性评估 holdout。

至少报告：

- 每个 Q3 字段的 precision、recall、F1；
- 结构错误的误杀率和漏检率；
- 置信度分桶校准；
- 不同空间类型和遮挡水平的分层结果；
- VLM 与双人工标签的一致率；
- JSON 有效率、调用成功率、P95 和单图成本。

准入初值沿用上位设计 §17.3，但必须同时报告样本量和单侧 95% 置信区间。任一结构指标未达标时结论为 `EXTEND` 或 `NO_GO`，不能用美观度抵消。

B2 的最终交付是评测证据和 `GO | EXTEND | NO_GO` 决策记录，不自动开启 hard gate。

## 8. 代码边界

建议新增：

```text
apps/../development/api-integration/app/domains/rendering/quality_report.py
apps/../development/api-integration/app/domains/rendering/quality_rules/
  q0_input.py
  q1_technical.py
  q2_artifacts.py
  q3_semantic.py
apps/../development/api-integration/app/domains/rendering/quality_service.py
apps/../development/api-integration/app/integrations/quality_vlm/
  base.py
  openai_compatible.py
  factory.py
apps/../development/api-integration/app/workers/quality_tasks.py
apps/../development/api-integration/eval/manifests/
apps/../development/api-integration/eval/schemas/
apps/../development/api-integration/eval/annotations/
```

建议改造：

```text
apps/../development/api-integration/app/domains/rendering/quality.py
apps/../development/api-integration/app/domains/rendering/pipeline.py
apps/../development/api-integration/app/domains/rendering/config_freeze.py
apps/../development/api-integration/app/db/models.py
apps/../development/api-integration/scripts/eval_lib.py
apps/../development/api-integration/scripts/run_eval.py
apps/../development/api-integration/scripts/score_eval.py
apps/../development/api-integration/scripts/score_eval_vlm.py
```

现有 `quality.py` 不立即删除。B1 先让它成为新报告引擎的兼容适配器，待回归证明旧硬门槛无漂移后再收敛重复代码。

## 9. API 与管理端边界

阶段 B 默认不新增用户端接口和页面。

内部管理/评测所需能力优先使用 CLI 和数据库查询。只有当人工标注或报告查看确实需要多人协作时，再单独设计管理端质量工作台，不在 B1/B2 中顺手扩张。

若新增内部 API，必须：

- 通过租户和权限校验；
- 不返回签名 URL、密钥或未脱敏 SceneSpec；
- 从 FastAPI schema 开始生成 OpenAPI client；
- 同步管理端 typecheck 和契约漂移检查。

## 10. 状态、失败与幂等

- 质量任务幂等键使用报告唯一约束；
- 同一输入和 policy version 重复投递返回已有报告；
- report task 失败不得改变 render scene/job；
- `quality_vlm` attempt 使用 write-ahead、状态条件更新和租约恢复；
- 资产 content hash 改变时旧任务不得写 provenance；
- B1/B2 shadow 不触发配额冲正和用户通知；
- 评测任务自身的告警使用 `quality_system_*`，资产问题使用 `quality_technical_*` 或 `quality_structure_*`。
- 质量任务允许分钟级最终一致性，outbox pending 由 dispatcher/beat 补发；质量队列等待时间单独监控，不计入渲染主链 P95。

## 11. 安全与数据治理

- 固定评测集不得包含真实小区、地址、手机号、openid 或可识别用户信息；
- 原始用户图片不得直接进入可提交的 fixture；
- 对象存储评测目录与生产资产目录隔离；
- API key 只从加密模型实体读取；
- Prompt 和响应日志只记录 hash、schema version、usage 和错误码；
- VLM 响应中的自由文本不直接写状态机，报告只接受 schema 校验后的字段；
- 标注导出采用 alias，不暴露内部数据库 id。

## 12. 实施顺序与退出条件

### 12.1 B1 / AI-RENDER-300

顺序：

1. 冻结报告 schema、规则版本和错误码；
2. 建表与 repository/service；
3. 将现有 Q0/Q1 适配为报告；
4. 实现 Q2 shadow 规则；
5. 接异步质量任务和 provenance；
6. 建固定评测集、标注规范和统计工具；
7. 跑 calibration/holdout 并形成 B1 报告。

退出条件：

- 固定评测集达到不少于 100 case、每配置每 case 不少于 3 次输出；
- Q0/Q1 可稳定复算，现有生产硬门槛无行为漂移；
- Q2 每条规则有正负样本、版本、误杀/漏检统计；
- 报告 insert-only、hash 稳定、重复执行幂等；
- selected、状态、配额、通知不受新 shadow 规则影响；
- 明确列出 Q0-Q2 无法判断的结构问题；
- 结论只允许内部测试，不声明生产准入。

### 12.2 B2 / AI-RENDER-400

顺序：

1. 冻结 Q3 期望摘要和报告 schema；
2. 建立结构语义人工标签；
3. 实现 `QualityVlmAdapter` 和质量模型冻结；
4. 接 `quality_vlm` write-ahead attempt 和异步 shadow；
5. 校准 Prompt、模型、阈值和置信度；
6. 在 holdout 集评估并形成准入结论。

退出条件：

- Q3 报告覆盖上位设计 §10.2 全部字段；
- VLM 调用、输入、Prompt、模型、usage、成本和输出均可审计；
- shadow 失败不影响当前 selected；
- 误杀率、漏检率、低置信度和置信区间完整；
- Q3、经评测的专用检测器或人工审核至少一项达到准入门槛；
- 形成 `GO | EXTEND | NO_GO` 决策记录；
- 未经单独确认不得开启 hard gate。

## 13. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| 把 B1 完成误当成可上线 | 结构错误图仍会交付 | 文档和代码固定 `shadow`，B1 出口明确仅内部测试 |
| 评测集不具代表性 | 指标虚高 | 分层抽样、户型隔离、holdout、每 case 三次输出 |
| Q2 经验阈值误杀 | 好图被拒绝 | B1 不 hard gate，正负样本校准后再评审 |
| VLM 自由文本漂移 | 状态机不稳定 | 固定 JSON schema、严格解析、UNKNOWN 保守策略 |
| VLM 与生成模型同偏差 | 漏检结构错误 | 双人工标签、独立模型、必要时第二裁判或专用检测器 |
| Shadow 增加主链时延 | 用户等待变长 | 独立 quality queue，资产提交后异步执行 |
| 报告与资产错绑 | 审计失真 | content hash 条件更新、唯一幂等键、insert-only |
| 样本量无法证明 98%/99% | 准入结论失真 | 报告置信区间；不足则扩样，不按点估计放行 |

## 14. 本方案冻结的决定

1. 阶段 B 拆分 B1/B2，按两个任务独立实施和验收；
2. B1 新增规则和 B2 VLM 全部先 shadow；
3. 阶段 B 不改变用户当前 selected、状态、配额和通知；
4. 使用版本化、不可变 `render_quality_reports`，不把报告只留在日志或临时 CSV；
5. Q0-Q2 不创建 attempt；外部 VLM 一次调用对应一个 `quality_vlm` attempt；
6. 固定评测集不少于 100 case，每个模型配置每 case 不少于 3 次输出；
7. 质量结果必须报告样本量和置信区间；
8. B2 只交付准入证据，不自动开启 hard gate；
9. 阶段 C 只能消费稳定 issue code、对象定位和置信度，不能解析错误文本；
10. PBR、Blender、Liblib 或旧 Refiner 不作为阶段 B 的对照运行链或回退路径。
11. 资产、场景或 attempt 删除不得级联删除质量报告；报告按独立审计保留策略处理。
12. `report_hash` 是质量事实内容指纹，不是 case、attempt、asset 或统计样本的身份。
13. wan2.7 不支持 seed 和 mask，bbox 不冻结保护区；阶段 C 必须以 bbox 修复和保护区漂移 hard gate 为前提。

## 15. 设计评审修订记录

2026-07-26 确认前评审完成以下修订：

1. 为报告引用冻结 `ON DELETE RESTRICT` 和独立保留策略，禁止资产级联删除审计报告；
2. 定义 canonical 报告文档、排除字段、浮点和排序规则，澄清相同 hash 不代表同一评测样本；
3. 将 Q0 限定为复用 preflight 结果后的跨记录对账；
4. 回写 wan2.7 无 seed、无 mask、bbox 不冻结保护区三项 spike 硬约束；
5. 定义 Q1 无漂移标准，并将既有线框 hard check 与新增 Q2 shadow 规则分开；
6. 固定统计分母为独立 generation 输出，不受质量任务幂等合并影响；
7. 明确 Q0-Q2 要求确定性可复算，Q3 要求 attempt 级可追溯。
