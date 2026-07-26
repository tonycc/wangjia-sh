"""QualityReportV1 契约与 canonical hash(阶段 B1 / Task B1.1,设计 §5.2「Canonical
报告文档与 hash」、§5.3「报告契约」)。

为什么报告 hash 不对数据库整行求值:报告表携带租户/场景/资产外键、创建时间、运行
审计元数据(host、耗时、provider request id、usage/cost)等**运行事实**,而
``report_hash`` 要回答的是另一个问题——**质量事实是否相同**。设计 §5.2 因此把
hash 定义在 canonical 报告文档上:同一资产重复评测、不同资产的等价输出,只要
schema/policy/rule/decision/input/metrics/issues 一致,hash 必一致;反之任一质量
事实字段变化,hash 必变。数据库行的幂等仍由唯一键
``(render_asset_id, report_type, schema_version, policy_version, input_hash)`` 决定,
与内容 hash 各司其职——§5.2 明确"相同 report_hash 仅表示质量事实内容相同,不用于
跨资产合并"。

canonical 文档的进出口径(§5.2,逐字段冻结):
- 只含:schema_version/policy_version/report_type/mode/decision、input(六个输入
  hash)、rule_versions、schema 规范化后的 metrics 与 issues;
- 排除:report_hash 自身、id/tenant_id/render_scene_id/render_asset_id/
  source_attempt_id、created_at 与任务排队/执行时间、host/process、provider
  request id、usage/cost 等运行审计元数据,以及不参与程序裁决的自由文本 message。
  message 在 dataclass 上保留(排障/展示用),但**永不进入** canonical 文档——
  状态机只读稳定 code/decision/metrics(§5.3、§14 决定 #9)。

序列化规则(§5.2 固定,随 schema_version 冻结):
1. UTF-8;
2. JSON object key 递归字典序;
3. array 保持 schema 定义顺序;metrics 按 name 排序(object),issues 按
   (code, object_id, bbox) 排序,排序键并列时以**整条 canonical issue 条目的
   规范化 JSON** 决胜(见 ``_issue_sort_key`` 对规则 3 补全的说明);
4. NaN/Infinity/-Infinity 禁止——在量化前显式拒绝(``CanonicalizationError``),
   不靠 json.dumps(allow_nan=False) 兜底:Python 会先静默产出非法 JSON;
5. 浮点按字段 schema 小数位量化(``METRIC_DECIMAL_PLACES``,v1 统一 6 位;个别
   字段如 bbox 如需另行规定,进表即升版本),-0 规范为 0;
6. 紧凑分隔符,无多余空白,浮点经 Fraction 精确量化后由标准 json.dumps 输出
   稳定 number 表示。

边界(YAGNI):本模块只交付**契约**——冻结词表、frozen dataclass、canonical 文档
派生与 hash。不建表、不写 repository、不跑规则引擎(B1.2+),也不消费数据库行:
B1.2 落库时由 service 层把 DB 字段(身份/时间/审计)与报告内容组装进本结构,
本模块只保证"给它同一份质量事实,必出同一份 canonical 文档与 hash"。
"""

import hashlib
import json
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

# ---------------------------------------------------------------------------
# 首版冻结常量(§4.2):阈值、规则算法或报告字段任何变化必须升版本,
# 禁止在旧版本上原地改义。
# ---------------------------------------------------------------------------
QUALITY_REPORT_SCHEMA_VERSION = "quality-report-v1"
POLICY_VERSION_Q0_Q2_SHADOW_V1 = "q0-q2-shadow-v1"

REPORT_TYPE_DETERMINISTIC = "deterministic"
REPORT_TYPE_SEMANTIC = "semantic"  # B2(Q3)使用;v1 报告固定 deterministic

MODE_SHADOW = "shadow"  # 阶段 B 固定 shadow:只评测记录,不拦截(§14 决定 #2/#3)
MODE_HARD_GATE = "hard_gate"

# 程序裁决词表(§5.3):状态机/统计只消费这三个值,UNKNOWN 表示证据不足而非失败(§2.4)。
DECISION_PASS = "PASS"
DECISION_FAIL = "FAIL"
DECISION_UNKNOWN = "UNKNOWN"
DECISIONS = frozenset({DECISION_PASS, DECISION_FAIL, DECISION_UNKNOWN})

SEVERITY_INFO = "info"
SEVERITY_WARNING = "warning"
SEVERITY_ERROR = "error"
SEVERITIES = frozenset({SEVERITY_INFO, SEVERITY_WARNING, SEVERITY_ERROR})

# 浮点量化口径(§5.2 规则 5):v1 统一 6 位小数。任一字段需要不同精度时,
# 在本表单独登记——该表本身是 canonical 规则的一部分,改动即 schema 升版。
DEFAULT_DECIMAL_PLACES = 6
METRIC_DECIMAL_PLACES: dict[str, int] = {}

# input 六个输入 hash 的字段顺序(§5.3;canonical 序列化时按键字典序,
# 此处仅作字段完备性文档)。
INPUT_HASH_FIELDS = (
    "scene_spec_hash",
    "camera_hash",
    "layout_hash",
    "control_bundle_hash",
    "asset_content_hash",  # 被评测资产字节内容
    "quality_config_hash",  # config_freeze.QUALITY_CONFIG_V1 冻结快照的 canonical hash
)

#: 报告 input 块中缺失分量的占位值:未知而非伪造,绝不猜测或回退重解。
#: 派生 input_hash 时同样以此占位——组合 hash 只表达"评测时所见输入集合"。
INPUT_HASH_UNKNOWN_PLACEHOLDER = ""


class ContractValidationError(ValueError):
    """契约构造期校验失败:词表越界、固定常量被覆盖、结构不合法。"""


class CanonicalizationError(ValueError):
    """canonical 化失败:非有限浮点(NaN/±Infinity)等违反 §5.2 规则 4 的内容。"""


def _canonical_json_text(payload: object) -> str:
    """canonical JSON 文本(不取 hash 的 ``canonical_json_sha256`` 序列化层)。

    与 ``canonical_json_sha256`` 严格同源——sort_keys / ensure_ascii=False /
    紧凑分隔符——``canonical_json_sha256`` 只是在此基础上取 SHA-256。
    """
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def canonical_json_sha256(payload: object) -> str:
    """canonical JSON SHA-256(全链唯一 helper,§5.2 序列化规则 1/2/6)。

    与 ``compute_report_hash`` 的序列化语义严格同源:UTF-8 原文
    (ensure_ascii=False)、object key 递归字典序、紧凑分隔符。config/quality
    快照、input hash 组合等自由结构的 hash 一律走这里——B1.6 装配收敛前,
    q0/q1/q2 各自维护私有副本且 ensure_ascii 语义不同(冻结快照为 ASCII
    时结果恰好一致,非 ASCII 即漂移),故统一为本函数并锁死语义。
    """
    return hashlib.sha256(_canonical_json_text(payload).encode("utf-8")).hexdigest()


def derive_quality_input_hash(report: "QualityReportV1") -> str:
    """从 ``report.input_hashes`` 派生 DB 行 ``input_hash``(唯一键分量)。

    派生约定(B1.6 装配统一项,冻结):按 ``INPUT_HASH_FIELDS`` 的**声明顺序**
    取六个分量(缺失分量以空串占位),组成 {field: value} 后经
    ``canonical_json_sha256`` 求 hash。字段顺序即本约定的组成部分——
    ``INPUT_HASH_FIELDS`` 演进(升版本)时派生口径随之一致演进,调用方
    (worker)与校验方(save_report)共享同一函数,不存在两份推导。
    """
    components = {
        field: str(report.input_hashes.get(field) or INPUT_HASH_UNKNOWN_PLACEHOLDER)
        for field in INPUT_HASH_FIELDS
    }
    return canonical_json_sha256(components)


@dataclass(frozen=True)
class QualityMetricV1:
    """单条可复算数值指标(§5.3 metrics 元素)。

    metrics 在 canonical 文档中是 object(键=name),而非数组——同一指标只允许
    出现一次,重复 name 在构造期拒绝。decision/threshold 可空:纯记录型指标
    (如 brightness_mean)不参与单项裁决时省略。
    """

    name: str
    value: float
    decision: str | None = None
    threshold: float | None = None

    def __post_init__(self) -> None:
        if not self.name:
            raise ContractValidationError("metric.name 不能为空")
        if self.decision is not None and self.decision not in DECISIONS:
            raise ContractValidationError(
                f"metric.decision 越界: {self.decision!r}(允许 {sorted(DECISIONS)})"
            )


@dataclass(frozen=True)
class QualityIssueV1:
    """单条结构化问题(§5.3 issues 元素)。

    - code/severity/decision 是程序消费的唯一稳定面;message 仅供排障展示,
      不进 canonical 文档,状态机不得解析(§5.3、§14 决定 #9);
    - bbox 为 [x, y, w, h] 像素四元组(可空);object_id 指向结构对象
      (§6.x 期望摘要中的稳定对象标识,可空);
    - evidence 为规则自证材料(如覆盖率、区域计数),只允许 JSON 原生类型,
      canonical 化时递归量化浮点、按键排序。
    """

    code: str
    severity: str
    decision: str
    metric: str | None = None
    value: float | None = None
    threshold: float | None = None
    confidence: float | None = None
    bbox: tuple[float, float, float, float] | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    object_id: str | None = None
    message: str | None = None  # 排障/展示专用;永不进入 canonical 文档

    def __post_init__(self) -> None:
        if not self.code:
            raise ContractValidationError("issue.code 不能为空")
        if self.severity not in SEVERITIES:
            raise ContractValidationError(
                f"issue.severity 越界: {self.severity!r}(允许 {sorted(SEVERITIES)})"
            )
        if self.decision not in DECISIONS:
            raise ContractValidationError(
                f"issue.decision 越界: {self.decision!r}(允许 {sorted(DECISIONS)})"
            )
        if self.bbox is not None and len(self.bbox) != 4:
            raise ContractValidationError(f"issue.bbox 必须是四元组 [x,y,w,h]: {self.bbox!r}")


@dataclass(frozen=True)
class QualityReportV1:
    """一份确定性质量报告的内容面(§5.3;DB 行身份/时间/审计由 B1.2 另行承载)。

    首版四个常量(schema_version/policy_version/report_type/mode)固定,构造时
    传入不同值即拒绝——想改口径请升版本,而不是在 v1 上开口子。
    """

    decision: str
    rule_versions: dict[str, str]
    input_hashes: dict[str, str]
    metrics: tuple[QualityMetricV1, ...] = ()
    issues: tuple[QualityIssueV1, ...] = ()
    schema_version: str = QUALITY_REPORT_SCHEMA_VERSION
    policy_version: str = POLICY_VERSION_Q0_Q2_SHADOW_V1
    report_type: str = REPORT_TYPE_DETERMINISTIC
    mode: str = MODE_SHADOW
    # --- 以下为运行留痕,永不进入 canonical 文档(§5.2 排除项)---
    source_attempt_id: str | None = None  # B1 恒空(§4.1);B2 记 quality_vlm attempt
    created_at: str | None = None
    # host/耗时/usage 等运行审计元数据;序列化(必须是 JSON 原生结构)由 B1.2 的
    # repository 层负责,本契约只承诺它不进入 canonical 文档与 report_hash。
    runtime_audit: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.schema_version != QUALITY_REPORT_SCHEMA_VERSION:
            raise ContractValidationError(
                f"schema_version 固定 {QUALITY_REPORT_SCHEMA_VERSION!r}: {self.schema_version!r}"
            )
        if self.policy_version != POLICY_VERSION_Q0_Q2_SHADOW_V1:
            raise ContractValidationError(
                f"policy_version 固定 {POLICY_VERSION_Q0_Q2_SHADOW_V1!r}: {self.policy_version!r}"
            )
        if self.report_type != REPORT_TYPE_DETERMINISTIC:
            raise ContractValidationError(
                f"report_type 固定 {REPORT_TYPE_DETERMINISTIC!r}: {self.report_type!r}"
            )
        if self.mode != MODE_SHADOW:
            raise ContractValidationError(f"mode 固定 {MODE_SHADOW!r}: {self.mode!r}")
        if self.decision not in DECISIONS:
            raise ContractValidationError(
                f"decision 越界: {self.decision!r}(允许 {sorted(DECISIONS)})"
            )
        unknown_input_keys = set(self.input_hashes) - set(INPUT_HASH_FIELDS)
        if unknown_input_keys:
            raise ContractValidationError(
                f"input_hashes 含未知键: {sorted(unknown_input_keys)}"
                f"(允许 {sorted(INPUT_HASH_FIELDS)};子集允许,键名不可错)"
            )
        names = [metric.name for metric in self.metrics]
        if len(names) != len(set(names)):
            raise ContractValidationError(f"metrics 存在重复 name: {sorted(names)}")


def canonical_report_document(report: QualityReportV1) -> dict[str, Any]:
    """派生 §5.2 canonical 报告文档(纯函数,不含任何运行事实)。

    返回的 dict 只含冻结进出口径内的字段;浮点已按字段 schema 量化、-0 已归一、
    issues 已按 (code, object_id, bbox) + canonical 条目决胜键全序排序、evidence
    已递归规范化。调用方再经
    ``json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)`` 序列化
    即满足规则 1/2/6(见 ``compute_report_hash``)。
    """
    canonical_issues = [(issue, _canonical_issue(issue)) for issue in report.issues]
    canonical_issues.sort(key=lambda pair: _issue_sort_key(*pair))
    return {
        "schema_version": report.schema_version,
        "policy_version": report.policy_version,
        "report_type": report.report_type,
        "mode": report.mode,
        "decision": report.decision,
        "input": {key: str(value) for key, value in report.input_hashes.items()},
        "rule_versions": {key: str(value) for key, value in report.rule_versions.items()},
        "metrics": {
            metric.name: _canonical_metric(metric)
            for metric in sorted(report.metrics, key=lambda metric: metric.name)
        },
        "issues": [entry for _, entry in canonical_issues],
    }


def compute_report_hash(report: QualityReportV1) -> str:
    """canonical 文档的 SHA-256(hex)。

    稳定性断言(§5.2):相同 canonical 输入 + schema + policy + rule versions +
    依赖版本 → 相同 report_hash;host/时间/部署实例等非决定字段不进入 hash。
    序列化语义与 ``canonical_json_sha256`` 同源(allow_nan=False 是规则 4
    的兜底;量化已在文档派生时显式拒绝非有限值)。
    """
    serialized = json.dumps(
        canonical_report_document(report),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _canonical_metric(metric: QualityMetricV1) -> dict[str, Any]:
    entry: dict[str, Any] = {"value": _quantize(metric.value, _places_for(metric.name))}
    if metric.decision is not None:
        entry["decision"] = metric.decision
    if metric.threshold is not None:
        entry["threshold"] = _quantize(metric.threshold, _places_for(metric.name))
    return entry


def _canonical_issue(issue: QualityIssueV1) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "code": issue.code,
        "severity": issue.severity,
        "decision": issue.decision,
        "metric": issue.metric,
        "value": _quantize_optional(issue.value, issue.metric),
        "threshold": _quantize_optional(issue.threshold, issue.metric),
        "confidence": _quantize_optional(issue.confidence, None),
        "bbox": (
            [_quantize(component, _places_for("bbox")) for component in issue.bbox]
            if issue.bbox is not None
            else None
        ),
        "evidence": _normalize_json_value(issue.evidence, path=f"evidence({issue.code})"),
    }
    if issue.object_id is not None:
        entry["object_id"] = issue.object_id
    return entry


def _issue_sort_key(
    issue: QualityIssueV1, entry: dict[str, Any]
) -> tuple[str, str, tuple[float, ...], str]:
    """§5.2 规则 3:issues 按 (code, 对象 id, bbox) 排序;可空项以空值占位,
    保证排序只取决于内容而非 Python None 比较语义。

    占位语义:object_id=None 与 "" 视为同键(v1 词表不允许空串 object_id,无歧义);
    bbox=None 以 () 占位,按元组字典序排在任何四元组之前。

    规则 3 补全(缺陷 P2-7 修复,v1 排序规则的补全而非升版):(code, object_id,
    bbox) 三元组只是排序键的**前缀**;三元组相同但其余 canonical 字段(severity/
    decision/metric/value/threshold/confidence/evidence)不同的 issue,若落在
    Python 稳定排序上,canonical 顺序会被**构造顺序**泄漏决定——同一组 issue 换个
    追加顺序就产出不同 report_hash,违反 §5.2「相同质量事实 → 相同 hash」。故以
    整条 canonical 条目的规范化 JSON 文本作最终决胜键:它由量化后的 canonical 值
    计算,与最终序列化同规则(``_canonical_json_text``,规则 2/6),因此
    canonical 内容不同的两条 issue 排序位置必不同(全序);canonical 条目逐字节
    相同的完全重复 issue 并列相邻,相互顺序无意义。首个版本实现中尚未有线上报告
    出现三元组并列(规则实现按对象逐条产出,object_id/bbox 各不相同),故此补全
    不改变任何既有报告的 canonical 文档与 hash,作为 v1 规则 3 的补全随
    ``quality-report-v1`` 冻结,不升 schema 版本。
    """
    # 排序必须使用已进入 canonical 文档的量化 bbox。若先用原始 float，
    # 两个在六位精度下等价的报告会因微小计算噪声得到不同 issue 顺序/hash。
    canonical_bbox = entry["bbox"]
    bbox_key = tuple(canonical_bbox) if canonical_bbox is not None else ()
    return (issue.code, issue.object_id or "", bbox_key, _canonical_json_text(entry))


def _places_for(field_name: str | None) -> int:
    if field_name is not None and field_name in METRIC_DECIMAL_PLACES:
        return METRIC_DECIMAL_PLACES[field_name]
    return DEFAULT_DECIMAL_PLACES


def _quantize_optional(value: float | None, field_name: str | None) -> float | None:
    if value is None:
        return None
    return _quantize(value, _places_for(field_name))


def _quantize(value: float, places: int) -> float:
    """按字段 schema 小数位量化;NaN/±Infinity 显式拒绝,-0 归一为 0(§5.2 规则 4/5)。

    用 Fraction 取值的**精确二进制表示**做 half-even 舍入(与 Python round 一致),
    再还原为 float——0.420000001 与 0.42 在 6 位精度下落到同一 JSON number,
    而 0.420001 仍保持可区分;标准 json.dumps 对还原后的 float 输出稳定表示。
    """
    if value != value or value in (float("inf"), float("-inf")):
        raise CanonicalizationError(f"非有限浮点禁止进入 canonical 文档: {value!r}")
    scale = Fraction(10) ** places
    quantized = float(Fraction(round(Fraction(value) * scale), scale))
    return 0.0 if quantized == 0 else quantized


def _normalize_json_value(value: Any, path: str) -> Any:
    """递归规范化 evidence:键必须是字符串(JSON object key),值递归量化浮点;
    拒绝非 JSON 原生类型。"""
    if isinstance(value, dict):
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonicalizationError(
                    f"{path}: evidence 键必须是字符串: {key!r}({type(key).__name__})"
                )
            normalized[key] = _normalize_json_value(item, f"{path}.{key}")
        return normalized
    if isinstance(value, (list, tuple)):
        return [_normalize_json_value(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, float):
        return _quantize(value, DEFAULT_DECIMAL_PLACES)
    raise CanonicalizationError(
        f"{path}: 非 JSON 原生类型禁止进入 canonical 文档: {type(value).__name__}"
    )
