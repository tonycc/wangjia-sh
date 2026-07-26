"""B1.8 统计层测试:Wilson 单侧 95% 区间、MetricEstimate、分层、FPR/FNR。

参考值纪律:Wilson 期望值由本文件内的独立实现(statsmodels
``proportion_confint(method="wilson")`` 同式)现算,不照抄库实现;
语义用例按 §6.5 冻结(误杀/漏检分母只含可判样本,UNKNOWN 另计)。
"""

from __future__ import annotations

import math

import pytest

from scripts.eval_lib import (
    INSUFFICIENT_SAMPLE,
    MIN_SAMPLE_V1,
    MIN_SAMPLE_VERSION,
    MetricEstimate,
    _normal_ppf,
    proportion_estimate,
    rule_error_estimates,
    stratify_rows,
    wilson_interval,
)

# ---------------------------------------------------------------------------
# 独立参考实现(与被测实现不同写法;数值来自 Wilson score interval 定义)
# ---------------------------------------------------------------------------


def _reference_wilson(k: int, n: int, z: float) -> tuple[float, float]:
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return center - half, center + half


_Z_ONE_SIDED_95 = 1.6448536269514722  # 标准正态 0.95 分位(scipy norm.ppf)


# ---------------------------------------------------------------------------
# wilson_interval:已知答案 + 口径
# ---------------------------------------------------------------------------


class TestWilsonInterval:
    @pytest.mark.parametrize(
        ("k", "n"),
        [(0, 10), (1, 10), (3, 10), (5, 10), (9, 10), (10, 10), (2, 324), (324, 324)],
    )
    def test_two_sided_matches_reference(self, k: int, n: int) -> None:
        lo, hi = wilson_interval(k, n, side="two-sided")
        ref_lo, ref_hi = _reference_wilson(k, n, _Z_ONE_SIDED_95)
        assert lo == pytest.approx(ref_lo, abs=1e-12)
        assert hi == pytest.approx(ref_hi, abs=1e-12)

    def test_lower_side(self) -> None:
        lo, hi = wilson_interval(8, 10, side="lower")
        ref_lo, _ = _reference_wilson(8, 10, _Z_ONE_SIDED_95)
        assert lo == pytest.approx(ref_lo, abs=1e-12)
        assert hi == 1.0

    def test_upper_side(self) -> None:
        lo, hi = wilson_interval(2, 10, side="upper")
        _, ref_hi = _reference_wilson(2, 10, _Z_ONE_SIDED_95)
        assert lo == 0.0
        assert hi == pytest.approx(ref_hi, abs=1e-12)

    def test_default_side_is_two_sided(self) -> None:
        assert wilson_interval(5, 10) == wilson_interval(5, 10, side="two-sided")

    def test_zero_success_lower_bound_is_zero(self) -> None:
        lo, hi = wilson_interval(0, 30, side="lower")
        # 精确相等:Wilson 闭式真值 p=0 → 下界恒 0;approx 会放过 1e-18
        # 浮点尾差回潮(曾有 6.9e-18 的伪界从通用公式漏出)。
        assert lo == 0.0
        assert hi == 1.0

    def test_full_success_upper_bound_is_one(self) -> None:
        lo, hi = wilson_interval(30, 30, side="upper")
        # 精确相等:p=1 闭式真值上界恒 1(p=0 的对偶,同钉死纪律)。
        assert lo == 0.0
        assert hi == 1.0

    def test_zero_total_returns_degenerate(self) -> None:
        assert wilson_interval(0, 0, side="lower") == (0.0, 1.0)
        assert wilson_interval(0, 0, side="upper") == (0.0, 1.0)

    def test_invalid_inputs_raise(self) -> None:
        with pytest.raises(ValueError):
            wilson_interval(11, 10, side="lower")
        with pytest.raises(ValueError):
            wilson_interval(-1, 10, side="lower")
        with pytest.raises(ValueError):
            wilson_interval(5, 10, confidence=1.5, side="lower")
        with pytest.raises(ValueError):
            wilson_interval(5, 10, side="sideways")


class TestNormalPpf:
    """_normal_ppf 已知答案(标准正态逆 CDF;单侧 z 口径 = Φ⁻¹(confidence))。"""

    @pytest.mark.parametrize(
        ("probability", "expected"),
        [
            (0.95, 1.6448536269514722),  # 默认路径常量 _Z_95 的同值反算
            (0.975, 1.959963984540054),  # 经典双侧 95% 的 z
            (0.99, 2.3263478740408408),
        ],
    )
    def test_known_quantiles(self, probability: float, expected: float) -> None:
        # Acklam 单段有理逼近的实测精度 ~2e-9(见 eval_lib docstring 修正)。
        assert _normal_ppf(probability) == pytest.approx(expected, abs=1e-8)

    def test_non_default_confidence_uses_one_sided_z(self) -> None:
        # confidence=0.99 的单侧下界必须等于独立参考实现按 z=Φ⁻¹(0.99)
        # 计算的下界——钉死「confidence 分位(单侧)」而非「(1+c)/2 分位
        # (双侧)」的口径(两口径在 0.99 上差 0.25 个 z,参考值可分)。
        lo, hi = wilson_interval(90, 100, confidence=0.99, side="lower")
        ref_lo, _ = _reference_wilson(90, 100, 2.3263478740408408)
        assert lo == pytest.approx(ref_lo, abs=1e-8)
        assert hi == 1.0


# ---------------------------------------------------------------------------
# proportion_estimate / MetricEstimate:点估计 + 绑带 + 样本不足哨兵
# ---------------------------------------------------------------------------


class TestProportionEstimate:
    def test_lower_bound_convention_for_pass_metrics(self) -> None:
        est = proportion_estimate(95, 100, side="lower")
        assert isinstance(est, MetricEstimate)
        assert est.numerator == 95
        assert est.denominator == 100
        assert est.estimate == pytest.approx(0.95)
        assert est.ci_bound == pytest.approx(
            _reference_wilson(95, 100, _Z_ONE_SIDED_95)[0], abs=1e-12
        )
        assert est.ci_side == "lower"
        assert not est.insufficient
        payload = est.to_dict()
        assert payload["numerator"] == 95
        assert payload["denominator"] == 100
        assert payload["ci_confidence"] == pytest.approx(0.95)
        assert payload["estimate"] == pytest.approx(0.95)

    def test_upper_bound_convention_for_error_metrics(self) -> None:
        est = proportion_estimate(3, 100, side="upper")
        assert est.ci_bound == pytest.approx(
            _reference_wilson(3, 100, _Z_ONE_SIDED_95)[1], abs=1e-12
        )
        assert est.ci_side == "upper"

    def test_insufficient_sample_emits_sentinel_not_estimate(self) -> None:
        est = proportion_estimate(5, MIN_SAMPLE_V1 - 1, side="lower")
        assert est.insufficient
        payload = est.to_dict()
        # §6.5:样本不足输出哨兵,不得把点估计包装成结论(estimate/ci_bound 置空)。
        assert payload["estimate"] == INSUFFICIENT_SAMPLE
        assert payload["ci_bound"] == INSUFFICIENT_SAMPLE
        assert payload["insufficient"] is True
        assert payload["min_sample_version"] == MIN_SAMPLE_VERSION
        # 分子分母仍如实给出(计数事实不是结论)。
        assert payload["numerator"] == 5
        assert payload["denominator"] == MIN_SAMPLE_V1 - 1

    def test_boundary_denominator_is_sufficient(self) -> None:
        est = proportion_estimate(3, MIN_SAMPLE_V1, side="lower")
        assert not est.insufficient

    def test_min_sample_override(self) -> None:
        est = proportion_estimate(2, 5, side="lower", min_sample=3)
        assert not est.insufficient

    def test_zero_denominator_is_insufficient(self) -> None:
        est = proportion_estimate(0, 0, side="lower")
        assert est.insufficient
        assert est.to_dict()["estimate"] == INSUFFICIENT_SAMPLE


# ---------------------------------------------------------------------------
# stratify_rows:按 manifest 六维分层
# ---------------------------------------------------------------------------


class TestStratifyRows:
    def test_groups_by_dimension_and_drops_missing(self) -> None:
        rows = [
            {"case_id": "a", "strata": {"space_type": "living_room", "camera": "corner"}},
            {"case_id": "b", "strata": {"space_type": "living_room", "camera": "heuristic"}},
            {"case_id": "c", "strata": {"space_type": "kitchen", "camera": "corner"}},
            {"case_id": "d"},  # 无 strata:不得静默归入任何桶
        ]
        by_space = stratify_rows(rows, "space_type")
        assert set(by_space) == {"living_room", "kitchen"}
        assert [r["case_id"] for r in by_space["living_room"]] == ["a", "b"]
        by_camera = stratify_rows(rows, "camera")
        assert set(by_camera) == {"corner", "heuristic"}

    def test_empty_rows_yield_empty_groups(self) -> None:
        assert stratify_rows([], "space_type") == {}


# ---------------------------------------------------------------------------
# rule_error_estimates:误杀/漏检/UNKNOWN(§6.5 口径)
# ---------------------------------------------------------------------------


def _pair(case_id: str, index: int, *, fired: bool, defect: bool | None) -> dict:
    return {"case_id": case_id, "output_index": index, "rule_fired": fired, "true_defect": defect}


class TestRuleErrorEstimates:
    def test_known_fpr_fnr(self) -> None:
        pairs = [
            _pair("c", 0, fired=True, defect=False),  # 误杀
            _pair("c", 1, fired=False, defect=False),
            _pair("c", 2, fired=False, defect=False),
            _pair("c", 3, fired=True, defect=True),
            _pair("c", 4, fired=False, defect=True),  # 漏检
            _pair("c", 5, fired=True, defect=None),  # UNKNOWN:不计入 FPR/FNR 分母
        ]
        out = rule_error_estimates(pairs, min_sample=1)
        fpr = out["fpr"].to_dict()
        fnr = out["fnr"].to_dict()
        unknown = out["unknown_share"].to_dict()
        assert (fpr["numerator"], fpr["denominator"]) == (1, 3)
        assert fpr["estimate"] == pytest.approx(1 / 3)
        assert fpr["ci_side"] == "upper"  # 错误率一律上界(≥ 口径的对面)
        assert (fnr["numerator"], fnr["denominator"]) == (1, 2)
        assert fnr["estimate"] == pytest.approx(0.5)
        assert fnr["ci_side"] == "upper"
        # UNKNOWN 占比按全部样本计(可判 + 不可判)。
        assert (unknown["numerator"], unknown["denominator"]) == (1, 6)

    def test_duplicate_output_identity_counted_once(self) -> None:
        # §6.5:同一 (case, output) 的幂等重复投递只计一次;重复行按首行计。
        pairs = [
            _pair("c", 0, fired=True, defect=False),
            _pair("c", 0, fired=True, defect=False),  # 重复投递
            _pair("c", 1, fired=False, defect=True),
        ]
        out = rule_error_estimates(pairs, min_sample=1)
        assert out["fpr"].denominator == 1
        assert out["fnr"].denominator == 1

    def test_identical_duplicates_report_no_conflicts(self) -> None:
        # 幂等重投(载荷完全一致)是正常路径:静默去重,conflicts 为空。
        pairs = [
            _pair("c", 0, fired=True, defect=False),
            _pair("c", 0, fired=True, defect=False),
            _pair("c", 1, fired=False, defect=None),
            _pair("c", 1, fired=False, defect=None),
        ]
        out = rule_error_estimates(pairs, min_sample=1)
        assert out["conflicts"] == []

    def test_conflicting_duplicates_are_surfaced(self) -> None:
        # P2 评审:同 key 但 true_defect/rule_fired 冲突 = 标注数据完整性
        # 问题,必须显式可见(冲突键列表),不得静默 first-win 吞掉;
        # 统计口径不变(仍按首行计,不 raise——合法的幂等重投不能被殃及)。
        pairs = [
            _pair("c", 0, fired=False, defect=False),
            _pair("c", 0, fired=False, defect=True),  # true_defect 冲突
            _pair("c", 1, fired=False, defect=True),
            _pair("c", 1, fired=True, defect=True),  # rule_fired 冲突
            _pair("c", 2, fired=False, defect=False),
        ]
        out = rule_error_estimates(pairs, min_sample=1)
        conflicts = out["conflicts"]
        assert conflicts == [
            {"case_id": "c", "output_index": 0},
            {"case_id": "c", "output_index": 1},
        ]
        # 首行口径不受影响
        assert out["fpr"].denominator == 2
        assert out["fnr"].denominator == 1

    def test_conflict_payload_fields_are_compared(self) -> None:
        # 无关字段不同(如标注者/时间戳元数据)不算冲突:只比对称职字段
        # (rule_fired, true_defect)。
        first = _pair("c", 0, fired=True, defect=False) | {"annotator": "a"}
        dupe = _pair("c", 0, fired=True, defect=False) | {"annotator": "b"}
        out = rule_error_estimates([first, dupe], min_sample=1)
        assert out["conflicts"] == []

    def test_empty_pairs_are_insufficient(self) -> None:
        out = rule_error_estimates([], min_sample=1)
        assert out["fpr"].insufficient
        assert out["fnr"].insufficient
        assert out["unknown_share"].insufficient
        assert out["conflicts"] == []

    def test_all_unknown_leaves_error_rates_without_denominator(self) -> None:
        pairs = [_pair("c", i, fired=i % 2 == 0, defect=None) for i in range(4)]
        out = rule_error_estimates(pairs, min_sample=1)
        assert out["fpr"].denominator == 0
        assert out["fpr"].insufficient
        assert out["unknown_share"].to_dict()["estimate"] == pytest.approx(1.0)
