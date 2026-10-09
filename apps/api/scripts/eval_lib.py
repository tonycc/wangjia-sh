"""AI 渲染评测框架核心库(OPT1-9 / 方案 S4)。

纯函数集中于此(夹具加载、匹配集推导、打分表生成、汇总统计),CLI 壳只做 I/O。
零生产代码依赖方向:本库 import domain 的公开函数(相机/投影/开口归属/结构构建),
domain 不 import 本库——评测是旁路工具。
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.domains.rendering.control_maps import (
    RoomGeometry,
    SpatialModel,
    SpatialModelBuilder,
    encode_rgb_png,
)
from app.domains.rendering.perspective import (  # noqa: F401 — 对外复用 domain 的匹配集口径
    MIN_OPENING_WIDTH_FRAC,
    VisibleOpening,
    visible_openings,
)
from app.domains.rendering.structure_validation import structure_snapshot_source

# 身份字段:夹具结构性脱敏——这些键不得出现在夹具中(非事后擦除)
FORBIDDEN_FIXTURE_KEYS = frozenset(
    {"plan_id", "planId", "city", "community_name", "communityName", "address"}
)


def load_fixture(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def assert_fixture_desensitized(fixture: dict[str, Any]) -> None:
    """夹具不得携带户型身份字段(递归检查所有嵌套 dict 的键)。"""
    stack: list[Any] = [fixture]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if key in FORBIDDEN_FIXTURE_KEYS:
                    raise ValueError(f"fixture carries identity field: {key}")
                stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)


def fixture_to_spatial_model(fixture: dict[str, Any]) -> SpatialModel:
    """夹具四个几何字段 → SpatialModel,走生产同款 SpatialModelBuilder(控制链一致)。"""
    source = structure_snapshot_source(
        _FixtureStructure(
            rooms=fixture.get("rooms", []),
            walls=fixture.get("walls", []),
            openings=fixture.get("openings", []),
            element_mesh_summary=fixture.get("elements", []),
        )
    )
    return SpatialModelBuilder().build(source)


@dataclass(frozen=True)
class _FixtureStructure:
    rooms: list
    walls: list
    openings: list
    element_mesh_summary: list


# ---------------------------------------------------------------------------
# 打分表(逐开口 + 逐场景)——预填期望值,评分列留白
# ---------------------------------------------------------------------------

OPENING_SCORE_COLUMNS = [
    "fixture_alias", "room_id", "room_type", "repeat_index",
    "opening_id", "kind", "expected_orientation", "expected_norm_x", "expected_norm_y",
    "recalled_a", "orientation_ok_a", "observed_norm_x_a", "observed_norm_y_a",
    "recalled_b", "orientation_ok_b", "observed_norm_x_b", "observed_norm_y_b",
    "recalled_final", "orientation_ok_final", "observed_norm_x_final", "observed_norm_y_final",
]

SCENE_SCORE_COLUMNS = [
    "fixture_alias", "room_id", "room_type", "repeat_index",
    "false_generated_a", "fidelity_a", "aesthetics_a",
    "false_generated_b", "fidelity_b", "aesthetics_b",
    "false_generated_final", "fidelity_final", "aesthetics_final",
]


def opening_score_rows(
    fixture_alias: str,
    room: RoomGeometry,
    visible: list[VisibleOpening],
    repeat_index: int,
) -> list[dict[str, Any]]:
    return [
        {
            "fixture_alias": fixture_alias,
            "room_id": room.id,
            "room_type": room.room_type,
            "repeat_index": repeat_index,
            "opening_id": vo.id,
            "kind": vo.kind,
            "expected_orientation": vo.orientation,
            "expected_norm_x": vo.norm_x,
            "expected_norm_y": vo.norm_y,
        }
        for vo in visible
    ]


def scene_score_row(
    fixture_alias: str, room: RoomGeometry, repeat_index: int
) -> dict[str, Any]:
    return {
        "fixture_alias": fixture_alias,
        "room_id": room.id,
        "room_type": room.room_type,
        "repeat_index": repeat_index,
    }


# ---------------------------------------------------------------------------
# 汇总统计(读填好的行 + attempt 工程数据)
# ---------------------------------------------------------------------------


def _truthy(value: Any) -> bool:
    return str(value).strip() in {"1", "true", "True", "yes", "y"}


def _present(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def summarize_openings(opening_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """逐开口召回率/方位正确率/归一化位置误差(用仲裁后的 *_final 列)。"""
    total = len(opening_rows)
    recalled = [row for row in opening_rows if _truthy(row.get("recalled_final"))]
    oriented = [row for row in recalled if _truthy(row.get("orientation_ok_final"))]
    position_errors: list[float] = []
    for row in recalled:
        ox = row.get("observed_norm_x_final")
        oy = row.get("observed_norm_y_final")
        if _present(ox) and _present(oy):
            expected = (float(row["expected_norm_x"]), float(row["expected_norm_y"]))
            position_errors.append(math.dist(expected, (float(ox), float(oy))))
    return {
        "opening_count": total,
        "recall_rate": len(recalled) / total if total else 0.0,
        "orientation_accuracy": len(oriented) / len(recalled) if recalled else 0.0,
        "mean_position_error": (
            sum(position_errors) / len(position_errors) if position_errors else None
        ),
    }


def per_room_pass_rate(opening_rows: list[dict[str, Any]]) -> float:
    """逐房间通过率(门槛口径):(场景×重复)内可见开口全召回且方位正确的比例。"""
    scenes: dict[tuple, list[dict]] = {}
    for row in opening_rows:
        key = (row["fixture_alias"], row["room_id"], row["repeat_index"])
        scenes.setdefault(key, []).append(row)
    if not scenes:
        return 0.0
    passed = 0
    for rows in scenes.values():
        if all(
            _truthy(r.get("recalled_final")) and _truthy(r.get("orientation_ok_final"))
            for r in rows
        ):
            passed += 1
    return passed / len(scenes)


def recall_rate_volatility(opening_rows: list[dict[str, Any]]) -> dict[str, float]:
    """重复间召回率波动范围(S4:配置间比较须附波动)。"""
    by_repeat: dict[Any, list[dict]] = {}
    for row in opening_rows:
        by_repeat.setdefault(row["repeat_index"], []).append(row)
    rates = [summarize_openings(rows)["recall_rate"] for rows in by_repeat.values()]
    if not rates:
        return {"min": 0.0, "max": 0.0, "mean": 0.0}
    return {"min": min(rates), "max": max(rates), "mean": sum(rates) / len(rates)}


def disagreement_rows(
    rows: list[dict[str, Any]], columns: list[tuple[str, str]]
) -> list[dict[str, Any]]:
    """双评分员分歧行(a≠b),供人工仲裁。columns = [(col_a, col_b), ...]。"""
    flagged = []
    for row in rows:
        if any(
            str(row.get(col_a, "")).strip() != str(row.get(col_b, "")).strip()
            for col_a, col_b in columns
        ):
            flagged.append(row)
    return flagged


def _percentile(sorted_values: list[float], percentile: float) -> float | None:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = percentile / 100 * (len(sorted_values) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return sorted_values[low]
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (rank - low)


def _attempt_cost(attempt: dict[str, Any]) -> float | None:
    price = attempt.get("unit_price_snapshot_json") or {}
    if not isinstance(price, dict):
        return None
    usage = attempt.get("usage_json") or {}
    if not isinstance(usage, dict):
        return None
    per_input_token = price.get("per_input_token")
    per_output_token = price.get("per_output_token")
    if per_input_token is not None or per_output_token is not None:
        input_tokens = usage.get("input_tokens", usage.get("prompt_tokens"))
        output_tokens = usage.get("output_tokens", usage.get("completion_tokens"))
        if input_tokens is None or output_tokens is None:
            return None
        try:
            return float(per_input_token) * float(input_tokens) + float(
                per_output_token
            ) * float(output_tokens)
        except (TypeError, ValueError):
            return None
    per_image = price.get("per_image")
    if per_image is None:
        return None
    count = usage.get("image_count", 1)
    try:
        return float(per_image) * float(count)
    except (TypeError, ValueError):
        return None


def summarize_attempts(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    """工程项:成功率 / P95 时长 / 单图成本(RenderAttempt 数据源)。"""
    total = len(attempts)
    succeeded = [a for a in attempts if a.get("status") == "SUCCEEDED"]
    durations = sorted(
        a["duration_ms"] for a in succeeded if a.get("duration_ms") is not None
    )
    costs = [c for a in succeeded if (c := _attempt_cost(a)) is not None]
    return {
        "attempt_count": total,
        "success_rate": len(succeeded) / total if total else 0.0,
        "p50_duration_ms": _percentile([float(d) for d in durations], 50),
        "p95_duration_ms": _percentile([float(d) for d in durations], 95),
        "mean_cost": sum(costs) / len(costs) if costs else None,
        "total_cost": sum(costs) if costs else None,
    }


# ---------------------------------------------------------------------------
# B1.8 统计口径(设计 §6.5):Wilson 单侧 95% 区间、分层、误杀/漏检、样本不足
# ---------------------------------------------------------------------------

#: 比例区间用 Wilson score interval;z 取标准正态 0.95 分位。
#:
#: 报告口径(冻结):「率须 ≥ 门槛」的指标(通过率、检出率、技术成功率)
#: 报告**单侧 95% 下界**——下界过门槛才算有证据;「率须 ≤ 门槛」的指标
#: (误杀率、漏检率、UNKNOWN 占比)报告**单侧 95% 上界**——上界破门槛即无证据。
#: 同一 z 的两侧 Wilson 端点恰好互为单侧 95% 区间端点,因此本实现按
#: side 返回 (bound, 1.0) 或 (0.0, bound),不做 Bonferroni 之类的二次修正。
#: 选择依据:Wilson 在小样本与极端比例(0/1)下不退化,正态近似(Wald)
#: 在 n<30 且 p 贴边时会给出越界区间,不满足 §6.5「小样本不得包装结论」。
_Z_95 = 1.6448536269514722

#: 样本不足哨兵:统计输出里凡 estimate/ci_bound 为该值,即「不可作结论」;
#: 分子/分母仍如实给出(计数是事实,不是结论)。
INSUFFICIENT_SAMPLE = "INSUFFICIENT_SAMPLE"

#: 最小样本量(版本化;调整即升版本串,报告里随 min_sample_version 留痕)。
#: v1 取 30:Wilson 下界在 n=30、p=0.9 时已能把「真实通过率 ≥ ~78%」说清,
#: 低于 30 的格子单侧界宽到失去判别力,按 §6.5 一律哨兵而非点估计。
MIN_SAMPLE_V1 = 30
MIN_SAMPLE_VERSION = "min-sample-v1"

#: 版本共现图谱(考古用):同一份评测证据里相互咬合的版本串——
#: - eval_set(语料/负样本/标注的版本名,如 q0-q2-baseline-v2)决定
#:   manifest/标注/run 三者必须同源(score_quality_rules 强制校验);
#: - MIN_SAMPLE_VERSION(本模块,样本不足判定口径)随 summary.json 每个
#:   比例格子留痕;改动 MIN_SAMPLE_V1 即升名;
#: - Q2_THRESHOLD_VERSION_V1(q2_artifacts,INITIAL 未校准阈值)进
#:   summary.json 的 q2_threshold_version;人工标注校准后升版替换;
#: - QUALITY_CONFIG_V1(config_freeze「quality-v1」,Q1 冻结快照版本)
#:   与语料版本无关——quality-v1.json(语料 v1)已废弃,勿把两个
#:   「v1」串当成同一演进线。
#: 任一版本串变化 = 对应口径变化;历史 summary.json 凭这四个串可解释。

WilsonSide = Literal["lower", "upper", "two-sided"]


def wilson_interval(
    successes: int,
    total: int,
    *,
    confidence: float = 0.95,
    side: WilsonSide = "two-sided",
) -> tuple[float, float]:
    """Wilson score 置信区间(默认双侧;单侧由 side 指定保留哪一端)。

    side 口径:z 恒取 confidence 分位(不做 α 拆分)——"lower" 返回
    (下界, 1.0),"upper" 返回 (0.0, 上界),即真正的单侧 confidence 区间;
    "two-sided" 返回同 z 的 (下界, 上界),对应 (2*confidence-1)=90% 双侧。
    报告口径见模块注释:通过率类取 lower、错误率类取 upper。
    """
    if side not in {"lower", "upper", "two-sided"}:
        raise ValueError(f"side 必须是 lower/upper/two-sided: {side!r}")
    if not 0 < confidence < 1:
        raise ValueError(f"confidence 越界: {confidence!r}")
    if successes < 0 or total < 0 or successes > total:
        raise ValueError(f"非法计数: successes={successes} total={total}")
    if total == 0:
        return (0.0, 1.0)
    if confidence != 0.95:
        # 反解标准正态分位(Acklam 逆近似,实测精度 ~2e-9,已知答案测试
        # 按 1e-8 钉住);默认路径直接用常量。
        # z 取 confidence 分位(单侧口径):与 _Z_95 = Φ⁻¹(0.95) 同一约定,
        # 不做 α 拆分(见 docstring 与模块注释)。
        z = _normal_ppf(confidence)
    else:
        z = _Z_95
    p = successes / total
    if p == 0.0 or p == 1.0:
        # 极端比例下 center 与 half 公式相等,浮点尾差会漏出 1e-18 级的
        # 伪界——用 Wilson 闭式真值钉死(测试按 1e-12 断言):
        # p=0 → [0, 1-n/(n+z²)];p=1 → [n/(n+z²), 1]
        edge = 1.0 / (1.0 + z * z / total)
        lower, upper = (0.0, 1.0 - edge) if p == 0.0 else (edge, 1.0)
    else:
        denom = 1.0 + z * z / total
        center = (p + z * z / (2 * total)) / denom
        half = (
            z
            * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
            / denom
        )
        lower = max(0.0, center - half)
        upper = min(1.0, center + half)
    if side == "lower":
        return (lower, 1.0)
    if side == "upper":
        return (0.0, upper)
    return (lower, upper)


def _normal_ppf(probability: float) -> float:
    """标准正态逆 CDF(Acklam 有理逼近;仅供非默认 confidence 使用)。"""
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
         3.754408661907416e00]
    p_low, p_high = 0.02425, 1 - 0.02425
    if probability < p_low:
        q = math.sqrt(-2 * math.log(probability))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    if probability > p_high:
        q = math.sqrt(-2 * math.log(1 - probability))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    q = probability - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
        ((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1
    )


@dataclass(frozen=True)
class MetricEstimate:
    """一个比例指标的完整表述(§6.5:分子/分母/点估计/单侧 95% 界/样本不足)。

    insufficient=True 时 ``to_dict`` 把 estimate/ci_bound 序列化为
    ``INSUFFICIENT_SAMPLE``——点估计在样本不足时不得出现在报告里被误读
    为准入结论;numerator/denominator 是计数事实,始终保留。
    """

    numerator: int
    denominator: int
    estimate: float | None
    ci_bound: float | None
    ci_side: str  # "lower"(通过率类,下界)或 "upper"(错误率类,上界)
    ci_confidence: float
    insufficient: bool
    min_sample_version: str = MIN_SAMPLE_VERSION

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "numerator": self.numerator,
            "denominator": self.denominator,
            "estimate": self.estimate,
            "ci_side": self.ci_side,
            "ci_confidence": self.ci_confidence,
            "ci_bound": self.ci_bound,
            "insufficient": self.insufficient,
            "min_sample_version": self.min_sample_version,
        }
        if self.insufficient:
            payload["estimate"] = INSUFFICIENT_SAMPLE
            payload["ci_bound"] = INSUFFICIENT_SAMPLE
        return payload


def proportion_estimate(
    numerator: int,
    denominator: int,
    *,
    side: str,
    min_sample: int = MIN_SAMPLE_V1,
    confidence: float = 0.95,
) -> MetricEstimate:
    """计数 → MetricEstimate;denominator < min_sample → 样本不足哨兵。

    side 必须显式给("lower"/"upper"):指标是「≥ 门槛」还是「≤ 门槛」
    是语义决定,调用方声明,库里不猜。
    """
    if side not in {"lower", "upper"}:
        raise ValueError(f"报告口径只允许 lower/upper: {side!r}")
    insufficient = denominator < min_sample
    if denominator <= 0:
        estimate = None
        bound = None
    else:
        estimate = numerator / denominator
        if side == "lower":
            bound = wilson_interval(numerator, denominator, confidence=confidence, side="lower")[0]
        else:
            bound = wilson_interval(numerator, denominator, confidence=confidence, side="upper")[1]
    return MetricEstimate(
        numerator=numerator,
        denominator=denominator,
        estimate=estimate,
        ci_bound=bound,
        ci_side=side,
        ci_confidence=confidence,
        insufficient=insufficient,
    )


def stratify_rows(rows: list[dict[str, Any]], dimension: str) -> dict[str, list[dict[str, Any]]]:
    """按 manifest strata 维度分层;无 strata 或缺该维度的行不进任何桶。

    静默归桶是分层统计最常见的口径欺骗(缺维度行被并进"其他"),因此
    宁可丢行也不虚构桶——丢了多少由调用方对比总行数审计。
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        strata = row.get("strata")
        if not isinstance(strata, dict):
            continue
        value = strata.get(dimension)
        if value is None:
            continue
        groups.setdefault(str(value), []).append(row)
    return groups


def rule_error_estimates(
    pairs: list[dict[str, Any]],
    *,
    min_sample: int = MIN_SAMPLE_V1,
    confidence: float = 0.95,
) -> dict[str, MetricEstimate]:
    """逐 (case, output) 的「规则判定 × 真值」对 → 误杀率/漏检率/UNKNOWN 占比。

    行口径(冻结,§6.5):
    - ``rule_fired``:规则对该输出出了 error issue(bool);
    - ``true_defect``:真值(人工终值或负样本期望)——True 有缺陷、
      False 干净、None 不可判(UNKNOWN);
    - 误杀率(FPR)= 干净样本中规则误报的比例,分母只含 ``true_defect is False``;
    - 漏检率(FNR)= 缺陷样本中规则漏报的比例,分母只含 ``true_defect is True``;
    - UNKNOWN 不进 FPR/FNR 任一分母,单独以「全样本中 UNKNOWN 占比」报告
      (不可判样本若被悄悄剔除,FPR/FNR 会被美化;占比因此必须显式);
    - 分母纪律:按 ``(case_id, output_index)`` 去重——同一输出的幂等
      重复投递/重复读取只计一次(载荷完全一致的重复静默按首行计,§6.5
      「同一资产的幂等报告只计一次」);不同 output_index 即使内容
      相同仍分别计数(不同 generation attempt);
    - 冲突纪律(P2 评审):同 key 但对称职字段(``rule_fired`` /
      ``true_defect``)取值不同的重复行 = 标注数据完整性问题——统计口径
      仍按首行计(不 raise,合法幂等重投不受殃及),但冲突键以
      ``conflicts`` 列表显式返回(按 (case_id, output_index) 排序,
      deterministic),由 harness 落入 summary 并 stderr 警告,绝不静默
      first-win;无关元数据字段差异不算冲突。
    """
    seen: dict[tuple[Any, Any], dict[str, Any]] = {}
    conflicts: list[tuple[Any, Any]] = []
    for pair in pairs:
        key = (pair.get("case_id"), pair.get("output_index"))
        first = seen.get(key)
        if first is None:
            seen[key] = pair
            continue
        if any(
            pair.get(field) != first.get(field)
            for field in ("rule_fired", "true_defect")
        ):
            conflicts.append(key)
    deduped = list(seen.values())

    clean = [p for p in deduped if p.get("true_defect") is False]
    defect = [p for p in deduped if p.get("true_defect") is True]
    unknown = [p for p in deduped if p.get("true_defect") is None]
    false_positive = sum(1 for p in clean if p.get("rule_fired"))
    false_negative = sum(1 for p in defect if not p.get("rule_fired"))
    return {
        "fpr": proportion_estimate(
            false_positive, len(clean),
            side="upper", min_sample=min_sample, confidence=confidence,
        ),
        "fnr": proportion_estimate(
            false_negative, len(defect),
            side="upper", min_sample=min_sample, confidence=confidence,
        ),
        "unknown_share": proportion_estimate(
            len(unknown), len(deduped),
            side="upper", min_sample=min_sample, confidence=confidence,
        ),
        "conflicts": [
            {"case_id": case_id, "output_index": output_index}
            for case_id, output_index in sorted(conflicts)
        ],
    }


# ---------------------------------------------------------------------------
# 跑批 runner(进程内直跑管线;正式跑批用真实适配器,fake 供框架自测/CI)
# ---------------------------------------------------------------------------


class LocalDirStorage:
    """把产物写到本地目录(pipeline 只调 put_bytes)。产物 git-ignore,不入库。"""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def put_bytes(
        self, path: str, content_type: str, data: bytes, *, public_read: bool = False
    ) -> Any:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

        @dataclass(frozen=True)
        class _Stored:
            path: str
            url: str
            content_type: str
            size_bytes: int

        # resolve():相对 --out 也能表达为 file:// URI(as_uri 要求绝对路径)
        return _Stored(str(path), target.resolve().as_uri(), content_type, len(data))

    def signed_url(self, path: str, expires_seconds: int) -> str:
        """离线 smoke 的签名占位(https 形式)。

        pipeline 的 ``url_delivery_required`` 对多图协议要求 model_input 有 https
        签名 URL,否则场景失败。FakeRenderer 不真下载,占位即可走通离线 smoke;
        **真实跑批(--renderer real)绝不能用本存储**——真实适配器会真下载该
        URL 而失败,必须用真实对象存储(COS,见 run_eval.py)。
        """
        return f"https://eval.local/{path}?expires={expires_seconds}"


class FakeRenderer:
    """确定性占位图渲染器(框架自测/CI 用;正式跑批用真实模型)。"""

    def __init__(self, width: int = 1024, height: int = 1024) -> None:
        self.width = width
        self.height = height

    def render_scene(self, request: Any) -> Any:
        from app.integrations.ai_render.base import AiRenderResult

        raw = bytearray()
        for _ in range(self.height):
            raw.append(0)  # PNG 每行前置 filter 字节
            raw.extend(b"\x80\x80\x80" * self.width)
        return AiRenderResult(
            image_url=f"fake://images/{request.scene_id}",
            image_bytes=encode_rgb_png(self.width, self.height, bytes(raw)),
            mime_type="image/png",
            width=self.width,
            height=self.height,
            provider_request_id=f"fake-{request.scene_id}",
            usage_json={"image_count": 1},
        )


class RetryingRenderer:
    """给真实适配器加节流:每次调用前 pace 秒、失败指数退避重试。

    234 次背靠背调用会撞供应商 RPM/配额(全量 AB 曾 L1 全败、L2 仅 22/117 成功)。
    pace 拉开调用间隔避开 RPM;retry 吸收瞬时 429。硬性日配额退避也救不了——
    但届时 run.json 的 failure_reason 会如实显示原因(不再盲飞)。
    """

    def __init__(self, inner: Any, *, retries: int = 3, pace_s: float = 0.0,
                 backoff_s: float = 5.0) -> None:
        self.inner = inner
        self.retries = retries
        self.pace_s = pace_s
        self.backoff_s = backoff_s

    def render_scene(self, request: Any) -> Any:
        from app.integrations.ai_render.base import AiRenderError

        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            if self.pace_s > 0:
                time.sleep(self.pace_s)
            try:
                return self.inner.render_scene(request)
            except AiRenderError as error:
                last_error = error
                if attempt < self.retries:
                    time.sleep(self.backoff_s * (2**attempt))
        raise last_error  # type: ignore[misc]

    def close(self) -> None:
        close = getattr(self.inner, "close", None)
        if callable(close):
            close()


@dataclass(frozen=True)
class RunResult:
    attempts: list[dict[str, Any]]
    opening_rows: list[dict[str, Any]]
    scene_rows: list[dict[str, Any]]
    scene_failures: list[dict[str, Any]] = field(default_factory=list)


def run_eval_batch(
    fixtures: list[dict[str, Any]],
    renderer: Any,
    storage: Any,
    *,
    repeats: int = 1,
    width: int = 960,
    height: int = 1280,
    model_snapshot: dict[str, Any] | None = None,
    control_map_style: str = "solid",
    render_mode: str = "edit",
) -> RunResult:
    """逐夹具 × 重复直跑 RenderPipeline,汇出 attempts + 打分表行。

    每 (夹具, 重复) 建独立 job(重试语义下同一 SUCCEEDED 场景不重跑,故按重复分 job)。
    quality_checker 不挂——评测要模型原始产出。
    """
    from app.domains.rendering.viewport_contract import render_size_contract

    frozen_size = render_size_contract().provider_input
    if (width, height) != frozen_size:
        raise ValueError(
            f"eval 画布必须与生产冻结尺寸一致: expected={frozen_size}, "
            f"actual={(width, height)}"
        )

    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import models as db_models
    from app.db.base import Base
    from app.domains.rendering.pipeline import RenderPipeline

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()

    attempts: list[dict[str, Any]] = []
    opening_rows: list[dict[str, Any]] = []
    scene_rows: list[dict[str, Any]] = []
    scene_failures: list[dict[str, Any]] = []
    try:
        style = db_models.StyleTemplate(
            id="eval-style", code="modern_minimal", name="现代简约",
            description="eval", enabled=True, prompt_config={},
        )
        floorplan = db_models.FloorPlanSnapshot(
            id="eval-fp", source_plan_id="eval", city="eval", community_name="eval",
            name="eval", area_square_meters=0, room_summary="eval",
        )
        session.add_all(
            [style, floorplan, db_models.User(id="eval", openid="eval-openid")]
        )
        session.commit()

        for fixture in fixtures:
            alias = fixture["alias"]
            model = fixture_to_spatial_model(fixture)
            for repeat in range(repeats):
                job_id = f"{alias}-r{repeat}"
                _seed_eval_job(
                    session,
                    db_models,
                    fixture,
                    model,
                    job_id,
                    style.id,
                    model_snapshot=model_snapshot,
                    control_map_style=control_map_style,
                    render_mode=render_mode,
                )
                RenderPipeline(
                    db_session=session,
                    renderer=renderer,
                    storage=storage,
                    control_image_size=(width, height),
                    model_snapshot=model_snapshot,
                    control_map_style=control_map_style,
                    render_mode=render_mode,
                ).run(job_id)

                for room in model.rooms:
                    visible = visible_openings(
                        model,
                        room,
                        width,
                        height,
                        camera_xy=_eval_camera_xy(fixture, room.id),
                    )
                    opening_rows.extend(
                        opening_score_rows(alias, room, visible, repeat)
                    )
                    scene_rows.append(scene_score_row(alias, room, repeat))

        for attempt in session.scalars(select(db_models.RenderAttempt)).all():
            attempts.append(
                {
                    "status": attempt.status,
                    "duration_ms": attempt.duration_ms,
                    "error_code": attempt.error_code,
                    "usage_json": attempt.usage_json,
                    "unit_price_snapshot_json": attempt.unit_price_snapshot_json,
                }
            )
        # 失败场景的 failure_reason 含供应商原始错误(如 "...failed with status 429"),
        # 汇入 run.json 便于诊断——不可再对失败盲飞。
        for scene in session.scalars(
            select(db_models.RenderScene).where(db_models.RenderScene.status == "FAILED")
        ).all():
            scene_failures.append(
                {"scene_id": scene.id, "room_type": scene.room_type,
                 "failure_reason": scene.failure_reason}
            )
    finally:
        session.close()
        engine.dispose()

    return RunResult(
        attempts=attempts, opening_rows=opening_rows, scene_rows=scene_rows,
        scene_failures=scene_failures,
    )


def _eval_camera_params(fixture: dict[str, Any], room_id: str) -> dict[str, Any]:
    cameras = fixture.get("cameras")
    camera = cameras.get(room_id) if isinstance(cameras, dict) else None
    if not isinstance(camera, dict):
        raise ValueError(f"eval fixture 缺少房间 {room_id!r} 的完整用户相机")
    required = {
        "eye_x_mm",
        "eye_y_mm",
        "target_x_mm",
        "target_y_mm",
        "eye_height_mm",
        "target_height_mm",
        "fov_horizontal_deg",
    }
    missing = sorted(required - set(camera))
    if missing:
        raise ValueError(f"eval fixture 房间 {room_id!r} 相机缺字段: {missing}")
    return {
        "v": 3,
        "eye": [float(camera["eye_x_mm"]), float(camera["eye_y_mm"])],
        "target": [
            float(camera["target_x_mm"]),
            float(camera["target_y_mm"]),
        ],
        "eye_height_mm": float(camera["eye_height_mm"]),
        "target_height_mm": float(camera["target_height_mm"]),
        "fov_horizontal_deg": float(camera["fov_horizontal_deg"]),
        "selection_mode": "user",
    }


def _eval_camera_xy(
    fixture: dict[str, Any],
    room_id: str,
) -> tuple[tuple[float, float], tuple[float, float]]:
    camera = _eval_camera_params(fixture, room_id)
    return (
        (float(camera["eye"][0]), float(camera["eye"][1])),
        (float(camera["target"][0]), float(camera["target"][1])),
    )


def _eval_renderer_snapshot(
    *,
    model_snapshot: dict[str, Any] | None,
    control_map_style: str,
    render_mode: str,
) -> dict[str, Any]:
    from app.domains.floorplans.openings import KUJIALE_OPENING_PARSER_VERSION
    from app.domains.rendering.config_freeze import (
        FURNITURE_CONTROL_STYLE_VERSION,
        RENDER_CONFIG_SNAPSHOT_V1,
    )
    from app.domains.rendering.control_bundle import (
        CONTROL_BUNDLE_SCHEMA_VERSION,
        freeze_control_renderer_version,
        uses_geometry_control_maps,
    )
    from app.domains.rendering.glb_rasterizer import GEOMETRY_CONTROL_RECIPE_VERSION
    from app.domains.rendering.layout_model import (
        CATALOG_VERSION,
        RULESET_VERSION,
        SCHEMA_VERSION,
    )
    from app.domains.rendering.perspective import CAMERA_CONTRACT_VERSION
    from app.domains.rendering.prompt import (
        RENDER_PROMPT_TEMPLATE_HASH,
        RENDER_PROMPT_TEMPLATE_VERSION,
    )
    from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_VERSION
    from app.domains.rendering.viewport_contract import (
        CAMERA_VIEWPORT_CONTRACT_VERSION,
        render_size_contract,
    )

    size_payload = render_size_contract().to_dict()
    size_hash = hashlib.sha256(
        json.dumps(
            size_payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    control_renderer_version = freeze_control_renderer_version()
    input_contract = {
        "structure_parser_version": KUJIALE_OPENING_PARSER_VERSION,
        "layout_schema_version": SCHEMA_VERSION,
        "layout_catalog_version": CATALOG_VERSION,
        "layout_ruleset_version": RULESET_VERSION,
        "camera_contract_version": CAMERA_CONTRACT_VERSION,
        "viewport_contract_version": CAMERA_VIEWPORT_CONTRACT_VERSION,
        "control_bundle_schema_version": CONTROL_BUNDLE_SCHEMA_VERSION,
        "control_renderer_version": control_renderer_version,
        "geometry_control_recipe_version": (
            GEOMETRY_CONTROL_RECIPE_VERSION
            if uses_geometry_control_maps(control_renderer_version)
            else None
        ),
        "semantic_palette_version": SEMANTIC_PALETTE_VERSION,
        "control_map_style": control_map_style,
        "furniture_control_style": FURNITURE_CONTROL_STYLE_VERSION,
        "render_mode": render_mode,
        "prompt_template_version": RENDER_PROMPT_TEMPLATE_VERSION,
        "prompt_template_hash": RENDER_PROMPT_TEMPLATE_HASH,
        "size_contract": size_payload,
        "size_contract_hash": size_hash,
        "style_reference_mode": "dual_fallback",
        "style_reference_recipe_version": None,
    }
    return {
        "version": RENDER_CONFIG_SNAPSHOT_V1,
        "control_map_style": control_map_style,
        "furniture_control_style": FURNITURE_CONTROL_STYLE_VERSION,
        "render_mode": render_mode,
        "model": model_snapshot or {},
        "size_contract": size_payload,
        "input_contract": input_contract,
    }


def _seed_eval_job(
    session,
    db_models,
    fixture,
    model,
    job_id,
    style_id,
    *,
    model_snapshot: dict[str, Any] | None,
    control_map_style: str,
    render_mode: str,
) -> None:
    from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus

    structure = db_models.StructureSnapshot(
        id=f"struct-{job_id}",
        floor_plan_snapshot_id="eval-fp",
        rooms=fixture.get("rooms", []),
        walls=fixture.get("walls", []),
        openings=fixture.get("openings", []),
        element_mesh_summary=fixture.get("elements", []),
    )
    job = db_models.RenderJob(
        id=job_id, tenant_id="eval", user_id="eval",
        structure_snapshot_id=structure.id, style_template_id=style_id,
        status=RenderJobStatus.QUEUED.value,
        renderer_config_snapshot_json=_eval_renderer_snapshot(
            model_snapshot=model_snapshot,
            control_map_style=control_map_style,
            render_mode=render_mode,
        ),
    )
    session.add_all([structure, job])
    scenes = []
    for index, room in enumerate(model.rooms):
        scene = db_models.RenderScene(
            id=f"{job_id}-s{index}",
            render_job_id=job_id,
            room_type=room.room_type or room.name or f"room-{index}",
            structure_room_id=room.id,
            camera_params=_eval_camera_params(fixture, room.id),
            status=RenderSceneStatus.PENDING.value,
        )
        scenes.append(scene)
        session.add(scene)
    session.flush()
    from app.domains.rendering.layout_model import layout_structure_hash
    from app.domains.scenes.canonical import content_hash
    from app.domains.scenes.schemas_v2 import SceneSpecV2
    from app.domains.scenes.service import SceneSpecSnapshotService
    from app.domains.scenes.validation import validate_scene_spec

    frozen = fixture.get("frozen_scene_specs") or {}
    expected_hash = layout_structure_hash(structure_snapshot_source(structure))
    shared_contract = None
    for scene in scenes:
        payload = frozen.get(scene.structure_room_id)
        if payload is None:
            raise ValueError("评测夹具必须提供每个房间的 frozen_scene_specs；旧布局生成已退役")
        spec = SceneSpecV2.model_validate(payload)
        validate_scene_spec(spec)
        if spec.metadata.structure_hash != expected_hash:
            raise ValueError("冻结场景与评测夹具结构不一致")
        camera = spec.presentation.viewport_contract
        params = scene.camera_params
        if (list(camera.camera_xy[0]) != params["eye"]
                or list(camera.camera_xy[1]) != params["target"]
                or camera.eye_mm.y != params["eye_height_mm"]
                or camera.target_mm.y != params["target_height_mm"]
                or camera.fov_horizontal_deg != params["fov_horizontal_deg"]):
            raise ValueError("冻结场景与评测夹具相机不一致")
        targets = [room.id for room in spec.structure.rooms if room.is_target]
        if targets != [scene.structure_room_id]:
            raise ValueError("冻结场景目标房间与评测夹具不一致")
        contract = spec.metadata.input_contract
        if shared_contract is not None and shared_contract != contract:
            raise ValueError("同一评测任务的冻结输入配方不一致")
        shared_contract = contract
        if contract.control_map_style != control_map_style or contract.render_mode != render_mode:
            raise ValueError("冻结场景配方与评测参数不一致")
        # 仅重建临时数据库外键；几何、摆位、相机和冻结提示词保持原样。
        spec.metadata.structure_snapshot_id = structure.id
        spec.metadata.content_hash = content_hash(spec)
        row = SceneSpecSnapshotService(session).create(tenant_id="eval", spec=spec)
        scene.scene_spec_snapshot_id = row.id
        snapshot = dict(job.renderer_config_snapshot_json)
        snapshot["input_contract"] = contract.model_dump(mode="json")
        snapshot["size_contract"] = contract.size_contract.model_dump(mode="json")
        job.renderer_config_snapshot_json = snapshot
    session.commit()
