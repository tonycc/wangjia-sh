"""Q2 图像伪影 shadow 规则测试(阶段 B1 / Task B1.5,设计 §6.3、§5.2/§5.3)。

钉住的契约:

- 正负样本语料(全部 PIL 确定性生成,种子固定):线框(全图网格 /
  局部残片)、过曝(大面积白)、欠曝(大面积黑)、异常边框(黑边
  letterbox / 白边框)、图像损坏(中部解码填充色带 / 异色块);负样本
  (噪声照、略暗可接受、少量合理细线、JPEG 噪声)对**任何**规则不出
  issue;
- 每条规则 metrics 恒在(校准基质,B1.8),值断言为精确计算值或紧区间;
  issue 携带 code/metric/value/threshold/bbox(空间类)/object_id(边框
  边名)/evidence(含 rule_version + threshold_version,计划 §4.3);
- 线框 local/global 语义:global 触发时**抑制** local(取最强一条,
  模块 docstring 冻结);局部残片 → 只出 local,全图网格 → 只出 global;
- 旧 hard check 兼容回归(§6.2):test_wireframe_leak.py 的三条语料在
  本报告路径下——盒轮廓(黑/灰)与实心家具,``legacy_heuristic_triggered``
  指标与旧启发式逐案一致;新规则与旧启发式的**分类不要求逐一致**
  (发散如实钉住:旧启发式对满屏噪声+4 条细线、对 3 盒轮廓都判
  True,新规则的「成束 ≥8 条同向长线」结构闸都不出 issue——误报面
  收窄正是新规则存在的理由;两条路径的判定各自钉在各自测试里,
  pipeline 旧 hard check 一行未动);
- shadow 纪律:正语料全量评测永不抛 QualityCheckError(及任何异常);
  无字节/空字节/坏字节/严格解码失败 → 「无像素基准」空报告 PASS
  (整图裁决归 Q1,不重复);``looks_like_wireframe_leak`` 及
  test_wireframe_leak.py 一行未动(本文件不 import 其测试,各自钉住);
- 确定性:同 bytes 两次评测 report_hash 恒同;阈值(经快照覆盖)或
  算法版本变化 → hash 必变;
- 纯函数边界:评测不 add/commit/flush(§2.2)。
"""

import hashlib
import io
import random

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.domains.rendering import error_codes
from app.domains.rendering.quality import QualityCheckError
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    MODE_SHADOW,
    POLICY_VERSION_Q0_Q2_SHADOW_V1,
    QUALITY_REPORT_SCHEMA_VERSION,
    REPORT_TYPE_DETERMINISTIC,
    SEVERITY_ERROR,
    canonical_report_document,
    compute_report_hash,
)
from app.domains.rendering.quality_rules import q2_artifacts as q2_artifacts_module
from app.domains.rendering.quality_rules.q2_artifacts import (
    Q2_THRESHOLD_VERSION_V1,
    Q2_THRESHOLDS_V1,
    RULE_VERSION_Q2_ARTIFACTS,
    RULE_VERSION_Q2_BORDER,
    RULE_VERSION_Q2_CORRUPTION,
    RULE_VERSION_Q2_EXPOSURE,
    RULE_VERSION_Q2_WIREFRAME,
    evaluate_q2_artifacts,
)


@pytest.fixture
def wireframe_issue_enabled(monkeypatch: pytest.MonkeyPatch):
    """显式开启线框 issue 产出（覆盖规则的完整行为；默认降级见降级语义测试）。"""
    monkeypatch.setattr(q2_artifacts_module, "Q2_WIREFRAME_EMIT_ISSUE", True)
    yield

# ---------------------------------------------------------------------------
# 确定性 PIL 语料(种子固定;图像即夹具,不落盘)
# ---------------------------------------------------------------------------


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _noise_image(size: tuple[int, int], *, seed: int) -> Image.Image:
    """确定性满幅噪声图(photo-like 基底):任何「满屏纹理」负样本的底板。"""
    rng = random.Random(seed)
    image = Image.new("RGB", size)
    image.putdata(
        [(rng.randrange(256),) * 3 for _ in range(size[0] * size[1])]
    )
    return image


def _dark_acceptable_image() -> Image.Image:
    """略暗但可接受的负样本:均值 ~50 的受限噪声,阴影/高光零裁切。"""
    rng = random.Random(12)
    image = Image.new("RGB", (384, 384))
    image.putdata(
        [
            tuple(
                max(0, min(255, channel + rng.randrange(-18, 19)))
                for channel in (52, 50, 48)
            )
            for _ in range(384 * 384)
        ]
    )
    return image


def _wireframe_global_image() -> Image.Image:
    """全图线框正样本:噪声底上 16px 间隔全幅细线网格(semantic map 全泄漏)。"""
    image = _noise_image((384, 384), seed=1)
    draw = ImageDraw.Draw(image)
    for k in range(4, 380, 16):
        draw.line([(k, 0), (k, 383)], fill=(30, 30, 30), width=1)
        draw.line([(0, k), (383, k)], fill=(30, 30, 30), width=1)
    return image


def _wireframe_local_image() -> Image.Image:
    """局部线框正样本:4×4 微差平色块背景(防边缘统一带触发边框规则)
    + 中央 128×128 的 16px 网格残片(semantic map 局部泄漏)。"""
    image = Image.new("RGB", (384, 384), (226, 220, 210))
    draw = ImageDraw.Draw(image)
    colors = [
        (226, 220, 210), (214, 205, 190), (200, 190, 175), (232, 228, 220),
        (210, 200, 185), (190, 180, 168), (224, 214, 198), (206, 196, 182),
        (218, 208, 192),
    ]
    for row in range(4):
        for col in range(4):
            draw.rectangle(
                (col * 96, row * 96, col * 96 + 95, row * 96 + 95),
                fill=colors[(row * 4 + col) % len(colors)],
            )
    for index in range(9):
        k = 130 + index * 16
        draw.line([(k, 130), (k, 258)], fill=(30, 30, 30), width=1)
        draw.line([(130, k), (258, k)], fill=(30, 30, 30), width=1)
    return image


def _legit_thin_lines_image() -> Image.Image:
    """少量合理细线负样本(窗框式 4 条线,低于成束线数闸)。"""
    image = _noise_image((384, 384), seed=7)
    draw = ImageDraw.Draw(image)
    for k in (128, 256):
        draw.line([(k, 64), (k, 320)], fill=(250, 250, 250), width=1)
        draw.line([(64, k), (320, k)], fill=(250, 250, 250), width=1)
    return image


def _overexposed_image() -> Image.Image:
    """严重过曝正样本:上 241/384 纯白(高光裁切 ~63% > 25% 阈值)。"""
    image = _noise_image((384, 384), seed=10)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 383, 240), fill=(255, 255, 255))
    return image


def _underexposed_image() -> Image.Image:
    """严重欠曝正样本:中央 288×288 纯黑(阴影裁切 ~57% > 35% 阈值)。"""
    image = _noise_image((384, 384), seed=11)
    draw = ImageDraw.Draw(image)
    draw.rectangle((48, 48, 335, 335), fill=(0, 0, 0))
    return image


def _letterbox_image() -> Image.Image:
    """黑边 letterbox 正样本:上下各 40px 纯黑带。"""
    image = _noise_image((384, 384), seed=13)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 383, 39), fill=(0, 0, 0))
    draw.rectangle((0, 344, 383, 383), fill=(0, 0, 0))
    return image


def _white_frame_image() -> Image.Image:
    """白边框正样本:四边各 16px 纯白框。"""
    image = _noise_image((384, 384), seed=14)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 383, 383), outline=(255, 255, 255), width=16)
    return image


def _mid_black_band_image() -> Image.Image:
    """图像损坏正样本:中部 96px 高统一黑带(PIL 截断填充样式——
    LOAD_TRUNCATED_IMAGES 宽容解码对 RGB 源补 (0,0,0));带上下仍是
    满幅噪声,阴影裁切(26.8%)低于欠曝阈值(35%),排除欠曝干扰。"""
    image = _noise_image((384, 384), seed=15)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 160, 383, 255), fill=(0, 0, 0))
    return image


def _color_block_image() -> Image.Image:
    """图像损坏正样本:中央 128×128 异色统一块(局部解码失败代理)。"""
    image = _noise_image((384, 384), seed=16)
    draw = ImageDraw.Draw(image)
    draw.rectangle((96, 96, 223, 223), fill=(200, 40, 40))
    return image


# 旧启发式兼容回归语料(与 tests/domains/test_wireframe_leak.py 同构造;
# 复制而非 import —— 两个文件各自钉住两条路径,互不因对方演进松动)。
def _legacy_box_outlines_image() -> Image.Image:
    image = Image.new("RGB", (512, 512), (240, 240, 240))
    draw = ImageDraw.Draw(image)
    for box in ((80, 120, 280, 280), (320, 80, 460, 400), (100, 320, 300, 460)):
        draw.rectangle(box, outline=(10, 10, 10), width=2)
    return image


def _legacy_grey_box_outlines_image() -> Image.Image:
    image = Image.new("RGB", (512, 512), (220, 210, 195))
    draw = ImageDraw.Draw(image)
    for box in ((80, 120, 280, 280), (320, 80, 460, 400), (100, 320, 300, 460)):
        draw.rectangle(box, outline=(150, 145, 140), width=2)
    return image


def _legacy_solid_furniture_image() -> Image.Image:
    image = Image.new("RGB", (512, 512), (230, 225, 215))
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 100, 260, 300), fill=(120, 90, 70))
    draw.rectangle((300, 80, 470, 420), fill=(200, 200, 205))
    draw.ellipse((180, 340, 320, 460), fill=(90, 110, 80))
    return image


# ---------------------------------------------------------------------------
# 非方图逐轴缩放夹具(评审 Important #1:thumbnail 保宽高比,x/y 轴比例
# 不同,bbox 还原必须逐轴独立——768×384 → 分析面 384×192,x 轴缩 2 倍)
# ---------------------------------------------------------------------------


def _nonsquare_wireframe_local_image() -> Image.Image:
    """768×384 非方图:8×4 微差平色块背景 + (300,130) 处 128×128 网格残片。

    分析面为 384×192(x 轴缩 2 倍、y 轴不缩):若 bbox 还原错用 x 轴
    比例,y/h 会放大 2 倍——本夹具把正确值钉死。
    """
    image = Image.new("RGB", (768, 384), (226, 220, 210))
    draw = ImageDraw.Draw(image)
    colors = [
        (226, 220, 210), (214, 205, 190), (200, 190, 175), (232, 228, 220),
        (210, 200, 185), (190, 180, 168), (224, 214, 198), (206, 196, 182),
        (218, 208, 192),
    ]
    for row in range(4):
        for col in range(8):
            draw.rectangle(
                (col * 96, row * 96, col * 96 + 95, row * 96 + 95),
                fill=colors[(row * 8 + col) % len(colors)],
            )
    for index in range(9):
        x = 300 + index * 16
        y = 130 + index * 16
        draw.line([(x, 130), (x, 258)], fill=(30, 30, 30), width=1)
        draw.line([(300, y), (428, y)], fill=(30, 30, 30), width=1)
    return image


def _nonsquare_letterbox_image() -> Image.Image:
    """768×384 非方图:上下各 40px 纯黑 letterbox 带。"""
    image = _noise_image((768, 384), seed=22)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 767, 39), fill=(0, 0, 0))
    draw.rectangle((0, 344, 767, 383), fill=(0, 0, 0))
    return image


def _solid_uniform_image() -> Image.Image:
    """整幅统一色(评审 Important #2):纯色整图不是「边框」。"""
    return Image.new("RGB", (384, 384), (200, 200, 200))


#: 全量正语料(shadow 纪律与确定性测试复用):每类伪影至少一份。
POSITIVE_CORPUS = {
    "wireframe_global": _wireframe_global_image,
    "wireframe_local": _wireframe_local_image,
    "overexposed": _overexposed_image,
    "underexposed": _underexposed_image,
    "letterbox": _letterbox_image,
    "white_frame": _white_frame_image,
    "mid_black_band": _mid_black_band_image,
    "color_block": _color_block_image,
}

#: 全量负语料:任何规则都不得出 issue。
NEGATIVE_CORPUS = {
    "noise": lambda: _noise_image((384, 384), seed=42),
    "dark_acceptable": _dark_acceptable_image,
    "legit_thin_lines": _legit_thin_lines_image,
}


def _evaluate(image: Image.Image, **kwargs) -> object:
    return evaluate_q2_artifacts(image_bytes=_png(image), **kwargs)


def _metrics(report) -> dict[str, float]:
    return {metric.name: metric.value for metric in report.metrics}


def _issues(report, code: str):
    return [issue for issue in report.issues if issue.code == code]


# ---------------------------------------------------------------------------
# 报告骨架 / 版本登记
# ---------------------------------------------------------------------------


class TestReportSkeleton:
    def test_report_constants_and_rule_versions(self) -> None:
        report = _evaluate(_noise_image((384, 384), seed=42), quality_config={})

        assert report.schema_version == QUALITY_REPORT_SCHEMA_VERSION
        assert report.policy_version == POLICY_VERSION_Q0_Q2_SHADOW_V1
        assert report.report_type == REPORT_TYPE_DETERMINISTIC
        assert report.mode == MODE_SHADOW
        # 版本纪律:包 + 阈值 + 四条规则算法版本,6 键全景一次登记。
        assert report.rule_versions == {
            "q2_artifacts": RULE_VERSION_Q2_ARTIFACTS,
            "q2_artifacts_thresholds": Q2_THRESHOLD_VERSION_V1,
            "q2_artifacts_wireframe": RULE_VERSION_Q2_WIREFRAME,
            "q2_artifacts_exposure": RULE_VERSION_Q2_EXPOSURE,
            "q2_artifacts_border": RULE_VERSION_Q2_BORDER,
            "q2_artifacts_corruption": RULE_VERSION_Q2_CORRUPTION,
        }
        assert RULE_VERSION_Q2_ARTIFACTS == "q2-artifacts-v1"
        assert Q2_THRESHOLD_VERSION_V1 == "q2-thresholds-v1"

    def test_input_hashes_asset_content_and_config(self) -> None:
        raw = _png(_noise_image((384, 384), seed=42))
        report = evaluate_q2_artifacts(image_bytes=raw, quality_config={})

        assert report.input_hashes["asset_content_hash"] == hashlib.sha256(
            raw
        ).hexdigest()
        assert set(report.input_hashes) == {
            "asset_content_hash",
            "quality_config_hash",
        }

    def test_threshold_table_is_versioned_and_complete(self) -> None:
        """阈值集键全景(19 键,缺/多键即破):快照回退口径的唯一事实源。"""
        assert set(Q2_THRESHOLDS_V1) == {
            "wireframe_valley_drop",
            "wireframe_like_delta",
            "wireframe_max_like_neighbors",
            "wireframe_min_thin_pixels",
            "wireframe_local_min_coverage",
            "wireframe_global_min_coverage",
            "wireframe_min_region_pixels",
            "wireframe_min_directional_lines",
            "highlight_clip_level",
            "shadow_clip_level",
            "overexposed_clip_ratio",
            "underexposed_clip_ratio",
            "border_color_tolerance",
            "border_min_band_px",
            "border_min_band_coverage",
            "corruption_cell_px",
            "corruption_flat_cell_range",
            "corruption_flat_deviation_min",
            "corruption_min_block_cells",
        }


# ---------------------------------------------------------------------------
# (a) 线框泄漏
# ---------------------------------------------------------------------------


class TestWireframeRule:
    def test_global_full_frame_grid(self, wireframe_issue_enabled) -> None:
        report = _evaluate(_wireframe_global_image(), quality_config={})
        metrics = _metrics(report)

        # metrics 恒在且为精确计算值(384×384,细线网格 mask 统计;
        # 谷值判据在均匀噪声背景 ~1/2 理论命中率 → 密度显著高于线像素)。
        assert report.decision == DECISION_FAIL
        assert metrics["wireframe_thin_line_density"] == pytest.approx(
            35242 / 147456, abs=1e-9
        )
        assert metrics["wireframe_directional_lines"] == 24.0
        assert metrics["wireframe_num_significant_regions"] >= 1.0
        assert metrics["wireframe_coverage"] == pytest.approx(0.5071, abs=1e-3)
        assert metrics["wireframe_legacy_heuristic_triggered"] == 1.0

        wireframe_issues = [
            issue
            for issue in report.issues
            if issue.code.startswith("quality_wireframe")
        ]
        # global 抑制 local:只出一条,且为 global 码。
        assert len(wireframe_issues) == 1
        issue = wireframe_issues[0]
        assert issue.code == error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL
        assert issue.severity == SEVERITY_ERROR
        assert issue.decision == DECISION_FAIL
        assert issue.metric == "wireframe_coverage"
        assert issue.value == pytest.approx(0.5071, abs=1e-3)
        assert issue.threshold == Q2_THRESHOLDS_V1["wireframe_global_min_coverage"]
        assert issue.bbox is not None
        evidence = issue.evidence
        assert evidence["classification"] == "global"
        assert evidence["rule_version"] == RULE_VERSION_Q2_WIREFRAME
        assert evidence["threshold_version"] == Q2_THRESHOLD_VERSION_V1
        assert evidence["legacy_heuristic_triggered"] is True
        assert evidence["num_regions"] >= 1
        assert evidence["thin_line_pixels"] == 35242
        assert len(evidence["top_regions"]) >= 1

    def test_local_patch_classified_local_only(self, wireframe_issue_enabled) -> None:
        report = _evaluate(_wireframe_local_image(), quality_config={})
        metrics = _metrics(report)

        wireframe_issues = [
            issue
            for issue in report.issues
            if issue.code.startswith("quality_wireframe")
        ]
        assert len(wireframe_issues) == 1
        issue = wireframe_issues[0]
        assert issue.code == error_codes.QUALITY_WIREFRAME_LEAK_LOCAL
        assert issue.evidence["classification"] == "local"
        assert issue.threshold == Q2_THRESHOLDS_V1["wireframe_local_min_coverage"]
        # 局部残片:覆盖率在 (local, global] 区间,bbox 精确锁定残片位置。
        local_min = Q2_THRESHOLDS_V1["wireframe_local_min_coverage"]
        global_min = Q2_THRESHOLDS_V1["wireframe_global_min_coverage"]
        assert local_min < metrics["wireframe_coverage"] <= global_min
        assert issue.bbox == pytest.approx((130.0, 130.0, 129.0, 129.0), abs=0.5)
        assert issue.evidence["largest_region_px"] == 2160

    def test_default_downgrade_suppresses_wireframe_issue_keeps_metrics(self) -> None:
        """默认降级（Q2_WIREFRAME_EMIT_ISSUE=False）：metrics 保留、线框 issue 抑制、
        不进 FAIL——未校准前不冤枉真实设计线条（护墙板分缝/木地板纹理/条纹织物）。"""
        report = _evaluate(_wireframe_global_image(), quality_config={})
        metrics = _metrics(report)

        assert report.decision == DECISION_PASS
        assert metrics["wireframe_coverage"] == pytest.approx(0.5071, abs=1e-3)
        assert metrics["wireframe_directional_lines"] == 24.0
        assert metrics["wireframe_thin_line_density"] == pytest.approx(
            35242 / 147456, abs=1e-9
        )
        assert _issues(report, error_codes.QUALITY_WIREFRAME_LEAK_LOCAL) == []
        assert _issues(report, error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL) == []

    def test_legit_thin_lines_below_directional_gate(self) -> None:
        """少量合理细线:旧启发式判 True(发散如实钉住),新规则结构闸不检出。"""
        report = _evaluate(_legit_thin_lines_image(), quality_config={})
        metrics = _metrics(report)

        assert metrics["wireframe_legacy_heuristic_triggered"] == 1.0
        assert metrics["wireframe_directional_lines"] < Q2_THRESHOLDS_V1[
            "wireframe_min_directional_lines"
        ]
        assert _issues(report, error_codes.QUALITY_WIREFRAME_LEAK_LOCAL) == []
        assert _issues(report, error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL) == []

    def test_legacy_corpus_box_outlines_detected(self) -> None:
        """兼容回归(§6.2):旧 hard check 判 True 的盒轮廓语料,新规则同向。

        新规则结构闸(成束 ≥8 条同向细线)对 3 盒(6 条同向)不触发
        issue——发散如实钉住:旧启发式按全图细线密度判泄漏,新规则
        要求成束线框结构(墙边/少量家具棱的误报面由此收窄;这正是
        新规则存在的理由,是否替换旧启发式由 B1.8 评测决定)。
        """
        for build in (_legacy_box_outlines_image, _legacy_grey_box_outlines_image):
            report = _evaluate(build(), quality_config={})
            metrics = _metrics(report)
            assert metrics["wireframe_legacy_heuristic_triggered"] == 1.0
            assert metrics["wireframe_num_significant_regions"] == 3.0
            assert metrics["wireframe_coverage"] > Q2_THRESHOLDS_V1[
                "wireframe_local_min_coverage"
            ]
            assert metrics["wireframe_directional_lines"] == 6.0
            assert not [
                issue
                for issue in report.issues
                if issue.code.startswith("quality_wireframe")
            ]

    def test_legacy_corpus_solid_furniture_ignored(self) -> None:
        """兼容回归(§6.2):实心家具语料两路径都不检出线框。"""
        report = _evaluate(_legacy_solid_furniture_image(), quality_config={})
        metrics = _metrics(report)
        assert metrics["wireframe_legacy_heuristic_triggered"] == 0.0
        assert metrics["wireframe_directional_lines"] == 0.0
        assert not [
            issue
            for issue in report.issues
            if issue.code.startswith("quality_wireframe")
        ]


# ---------------------------------------------------------------------------
# (b)(c) 曝光
# ---------------------------------------------------------------------------


class TestExposureRule:
    def test_overexposed_fires_with_metrics(self) -> None:
        report = _evaluate(_overexposed_image(), quality_config={})
        metrics = _metrics(report)

        assert metrics["exposure_highlight_clip_ratio"] == pytest.approx(
            0.6364, abs=1e-3
        )
        assert metrics["exposure_shadow_clip_ratio"] < 0.02
        assert metrics["exposure_luminance_mean"] == pytest.approx(207.5, abs=0.5)
        assert metrics["exposure_dynamic_range"] == 249.0

        issues = _issues(report, error_codes.QUALITY_TECHNICAL_OVEREXPOSED)
        assert len(issues) == 1
        issue = issues[0]
        assert issue.metric == "exposure_highlight_clip_ratio"
        assert issue.value == pytest.approx(0.6364, abs=1e-3)
        assert issue.threshold == Q2_THRESHOLDS_V1["overexposed_clip_ratio"]
        assert issue.evidence["rule_version"] == RULE_VERSION_Q2_EXPOSURE
        assert issue.evidence["threshold_version"] == Q2_THRESHOLD_VERSION_V1
        assert issue.evidence["highlight_clip_level"] == 250
        # 单测语料中过曝/欠曝互斥(模块 docstring 钉住)。
        assert _issues(report, error_codes.QUALITY_TECHNICAL_UNDEREXPOSED) == []

    def test_underexposed_fires_with_metrics(self) -> None:
        report = _evaluate(_underexposed_image(), quality_config={})
        metrics = _metrics(report)

        assert metrics["exposure_shadow_clip_ratio"] == pytest.approx(
            0.5729, abs=1e-3
        )
        assert metrics["exposure_highlight_clip_ratio"] < 0.02
        assert metrics["exposure_luminance_mean"] == pytest.approx(55.7, abs=0.5)

        issues = _issues(report, error_codes.QUALITY_TECHNICAL_UNDEREXPOSED)
        assert len(issues) == 1
        issue = issues[0]
        assert issue.metric == "exposure_shadow_clip_ratio"
        assert issue.threshold == Q2_THRESHOLDS_V1["underexposed_clip_ratio"]
        assert issue.evidence["shadow_clip_level"] == 5
        assert _issues(report, error_codes.QUALITY_TECHNICAL_OVEREXPOSED) == []

    def test_dark_but_acceptable_passes(self) -> None:
        report = _evaluate(_dark_acceptable_image(), quality_config={})
        metrics = _metrics(report)

        assert metrics["exposure_shadow_clip_ratio"] == 0.0
        assert metrics["exposure_highlight_clip_ratio"] == 0.0
        assert metrics["exposure_luminance_mean"] == pytest.approx(50.4, abs=0.5)
        assert metrics["exposure_dynamic_range"] == 29.0
        assert report.issues == ()

    def test_snapshot_threshold_override_changes_verdict(self) -> None:
        """阈值只来自快照(有键)或版本化默认(缺键):覆盖即翻转裁决。"""
        image = _overexposed_image()
        overridden = _evaluate(
            image,
            quality_config={"overexposed_clip_ratio": 0.9},
        )
        assert _issues(overridden, error_codes.QUALITY_TECHNICAL_OVEREXPOSED) == []
        default_report = _evaluate(image, quality_config={})
        assert compute_report_hash(overridden) != compute_report_hash(default_report)


# ---------------------------------------------------------------------------
# (d) 异常边框
# ---------------------------------------------------------------------------


class TestBorderRule:
    def test_letterbox_top_bottom_bands(self) -> None:
        report = _evaluate(_letterbox_image(), quality_config={})
        metrics = _metrics(report)

        assert metrics["border_top_band_px"] == 40.0
        assert metrics["border_bottom_band_px"] == 40.0
        assert metrics["border_left_band_px"] == 0.0
        assert metrics["border_right_band_px"] == 0.0
        assert metrics["border_top_band_coverage"] == 1.0
        assert (metrics["border_top_band_r"], metrics["border_top_band_g"],
                metrics["border_top_band_b"]) == (0.0, 0.0, 0.0)

        issues = _issues(report, error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER)
        assert {issue.object_id for issue in issues} == {"top", "bottom"}
        for issue in issues:
            assert issue.severity == SEVERITY_ERROR
            assert issue.value == 40.0
            assert issue.threshold == Q2_THRESHOLDS_V1["border_min_band_px"]
            assert issue.evidence["rule_version"] == RULE_VERSION_Q2_BORDER
            assert issue.evidence["threshold_version"] == Q2_THRESHOLD_VERSION_V1
            assert issue.evidence["band_color_rgb"] == [0, 0, 0]
            assert issue.evidence["band_coverage"] == 1.0
        by_edge = {issue.object_id: issue for issue in issues}
        assert by_edge["top"].bbox == pytest.approx((0.0, 0.0, 384.0, 40.0))
        assert by_edge["bottom"].bbox == pytest.approx((0.0, 344.0, 384.0, 40.0))

    def test_white_frame_all_four_edges(self) -> None:
        report = _evaluate(_white_frame_image(), quality_config={})
        metrics = _metrics(report)

        for edge in ("top", "bottom", "left", "right"):
            assert metrics[f"border_{edge}_band_px"] == 16.0
            assert metrics[f"border_{edge}_band_coverage"] == 1.0
            assert metrics[f"border_{edge}_band_r"] == 255.0
        issues = _issues(report, error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER)
        assert {issue.object_id for issue in issues} == {
            "top",
            "bottom",
            "left",
            "right",
        }
        by_edge = {issue.object_id: issue for issue in issues}
        assert by_edge["left"].bbox == pytest.approx((0.0, 0.0, 16.0, 384.0))
        assert by_edge["right"].bbox == pytest.approx((368.0, 0.0, 16.0, 384.0))

    def test_clean_images_have_no_border_issue(self) -> None:
        for name, build in NEGATIVE_CORPUS.items():
            report = _evaluate(build(), quality_config={})
            assert (
                _issues(report, error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER) == []
            ), name

    def test_border_metrics_always_present(self) -> None:
        """metrics 是校准基质:无 issue 的图也必须携带四边完整指标。"""
        report = _evaluate(_noise_image((384, 384), seed=42), quality_config={})
        metrics = _metrics(report)
        for edge in ("top", "bottom", "left", "right"):
            for suffix in ("band_px", "band_coverage", "band_r", "band_g", "band_b"):
                assert f"border_{edge}_{suffix}" in metrics

    def test_solid_uniform_image_is_not_a_border(self) -> None:
        """整幅统一色(带宽 == 边深)不出边框 issue(评审 Important #2)。

        纯色整图的裁决归 Q1 blank(variance/single_color 阈值口径);边框
        规则 metrics 如实记录全深带宽供 B1.8 区分,issue 抑制——校准期
        两条规则不重叠。
        """
        report = _evaluate(_solid_uniform_image(), quality_config={})
        metrics = _metrics(report)

        for edge in ("top", "bottom", "left", "right"):
            assert metrics[f"border_{edge}_band_px"] == 384.0
            assert metrics[f"border_{edge}_band_coverage"] == 1.0
        assert _issues(report, error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER) == []
        assert report.issues == ()
        assert report.decision == DECISION_PASS


# ---------------------------------------------------------------------------
# 非方图逐轴 bbox 还原(评审 Important #1)
# ---------------------------------------------------------------------------


class TestNonSquareScale:
    def test_wireframe_bbox_uses_per_axis_scale(self, wireframe_issue_enabled) -> None:
        """768×384(分析面 384×192,x 轴缩 2 倍):bbox 两轴独立还原。

        残片源坐标 (300,130)-(428,258);BILINEAR 重采样边缘过渡带使
        连通区域 bbox 有 ≤2px(源坐标 ≤4px)的容差,中心与量级必须正确
        ——错用 x 轴比例会把 y/h 放大 2 倍,断言当场失败。
        """
        report = _evaluate(_nonsquare_wireframe_local_image(), quality_config={})

        issues = _issues(report, error_codes.QUALITY_WIREFRAME_LEAK_LOCAL)
        assert len(issues) == 1
        issue = issues[0]
        assert issue.evidence["classification"] == "local"
        assert issue.bbox == pytest.approx((300.0, 130.0, 128.0, 128.0), abs=4.0)
        # 错用 x 轴比例时 h 会变成 ~264(132×2):显式钉住上界。
        assert issue.bbox[3] < 140.0

    def test_border_bbox_uses_per_axis_scale(self) -> None:
        """768×384 letterbox:bbox 宽度随 x 轴、高度随 y 轴各自还原。"""
        report = _evaluate(_nonsquare_letterbox_image(), quality_config={})

        issues = _issues(report, error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER)
        assert {issue.object_id for issue in issues} == {"top", "bottom"}
        by_edge = {issue.object_id: issue for issue in issues}
        # 分析面 384×192:带宽测得 38px(y 轴不缩 → 还原 38;BILINEAR
        # 边界过渡行吃掉 2px);宽度必须还原为 768 而非 384。
        assert by_edge["top"].bbox == pytest.approx((0.0, 0.0, 768.0, 38.0))
        assert by_edge["bottom"].bbox == pytest.approx((0.0, 346.0, 768.0, 38.0))


# ---------------------------------------------------------------------------
# (e) 图像损坏(局部伪影)
# ---------------------------------------------------------------------------


class TestCorruptionRule:
    def test_mid_black_band_decode_fill(self) -> None:
        report = _evaluate(_mid_black_band_image(), quality_config={})
        metrics = _metrics(report)

        assert metrics["corruption_flat_blocks"] >= 1.0
        # 96×384 黑带 = 22×6 = 132 格(16px 网格,剔边 16,余边不计)。
        assert metrics["corruption_largest_block_cells"] == 132.0
        assert metrics["corruption_engine_relaxed_decode"] == 1.0

        issues = _issues(report, error_codes.QUALITY_TECHNICAL_CORRUPTION)
        assert len(issues) == 1
        issue = issues[0]
        assert issue.metric == "corruption_largest_block_cells"
        assert issue.value == 132.0
        assert issue.threshold == Q2_THRESHOLDS_V1["corruption_min_block_cells"]
        # 黑带 y∈[160,256):剔边后网格行 10..15 → bbox (16,160,352,96)。
        assert issue.bbox == pytest.approx((16.0, 160.0, 352.0, 96.0))
        assert issue.evidence["rule_version"] == RULE_VERSION_Q2_CORRUPTION
        assert issue.evidence["threshold_version"] == Q2_THRESHOLD_VERSION_V1
        # 阴影裁切 26.8% < 35% 欠曝阈值:排除欠曝干扰(夹具设计意图)。
        assert metrics["exposure_shadow_clip_ratio"] < Q2_THRESHOLDS_V1[
            "underexposed_clip_ratio"
        ]
        assert _issues(report, error_codes.QUALITY_TECHNICAL_UNDEREXPOSED) == []
        assert _issues(report, error_codes.QUALITY_TECHNICAL_OVEREXPOSED) == []

    def test_anomalous_color_block(self) -> None:
        report = _evaluate(_color_block_image(), quality_config={})
        metrics = _metrics(report)

        assert metrics["corruption_largest_block_cells"] == 64.0
        issues = _issues(report, error_codes.QUALITY_TECHNICAL_CORRUPTION)
        assert len(issues) == 1
        assert issues[0].bbox == pytest.approx((96.0, 96.0, 128.0, 128.0))

    def test_clean_images_have_no_corruption_issue(self) -> None:
        for build in NEGATIVE_CORPUS.values():
            report = _evaluate(build(), quality_config={})
            assert _issues(report, error_codes.QUALITY_TECHNICAL_CORRUPTION) == []

    def test_strict_decode_failure_is_q1_territory(self) -> None:
        """严格解码失败 → 空报告(整图裁决归 Q1,§6.3 归口决策)。"""
        raw = _png(_noise_image((512, 512), seed=17))
        truncated = raw[: len(raw) // 2]
        report = evaluate_q2_artifacts(image_bytes=truncated, quality_config={})
        assert report.decision == DECISION_PASS
        assert report.issues == ()
        assert report.metrics == ()
        # 坏字节仍留内容 hash(缺失/截断事实由 Q0/Q1 的报告表达)。
        assert report.input_hashes["asset_content_hash"] == hashlib.sha256(
            truncated
        ).hexdigest()


# ---------------------------------------------------------------------------
# shadow 纪律 / 确定性 / 纯函数边界
# ---------------------------------------------------------------------------


class TestShadowAndDeterminism:
    def test_positive_corpus_never_raises(self) -> None:
        """shadow 纪律:全量正语料评测永不抛 QualityCheckError(及任何异常)。"""
        for name, build in POSITIVE_CORPUS.items():
            try:
                report = _evaluate(build(), quality_config={})
            except QualityCheckError as exc:  # pragma: no cover - 防御性断言
                raise AssertionError(f"{name}: shadow 规则不得抛 QualityCheckError") from exc
            assert report.decision in (DECISION_PASS, DECISION_FAIL), name
            # 出了 issue 的资产:码 ∈ Q2 词表。
            for issue in report.issues:
                assert issue.code in {
                    error_codes.QUALITY_WIREFRAME_LEAK_LOCAL,
                    error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL,
                    error_codes.QUALITY_TECHNICAL_OVEREXPOSED,
                    error_codes.QUALITY_TECHNICAL_UNDEREXPOSED,
                    error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER,
                    error_codes.QUALITY_TECHNICAL_CORRUPTION,
                }, name

    def test_negative_corpus_has_no_issues(self) -> None:
        for name, build in NEGATIVE_CORPUS.items():
            report = _evaluate(build(), quality_config={})
            assert report.issues == (), name
            assert report.decision == DECISION_PASS, name

    def test_no_pixel_basis_inputs_return_empty_pass(self) -> None:
        for payload in (None, b"", b"not an image"):
            report = evaluate_q2_artifacts(image_bytes=payload, quality_config={})
            assert report.decision == DECISION_PASS
            assert report.issues == ()
            assert report.metrics == ()

    def test_determinism_same_bytes_same_hash(self) -> None:
        raw = _png(_wireframe_global_image())
        first = evaluate_q2_artifacts(image_bytes=raw, quality_config={})
        second = evaluate_q2_artifacts(image_bytes=raw, quality_config={})
        assert compute_report_hash(first) == compute_report_hash(second)
        assert canonical_report_document(first) == canonical_report_document(second)

    def test_threshold_change_changes_hash(self) -> None:
        raw = _png(_noise_image((384, 384), seed=42))
        default = evaluate_q2_artifacts(image_bytes=raw, quality_config={})
        overridden = evaluate_q2_artifacts(
            image_bytes=raw,
            quality_config={"corruption_flat_cell_range": 5},
        )
        assert compute_report_hash(default) != compute_report_hash(overridden)

    def test_purity_no_orm_writes(self, wireframe_issue_enabled) -> None:
        """评测不 add/commit/flush(§2.2 纯函数边界;输入全是物化值)。"""
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        session_factory = sessionmaker(bind=engine)
        session: Session = session_factory()
        touched: list[str] = []

        @event.listens_for(session, "before_flush")
        def _forbid_flush(_session, _flush_context, _instances) -> None:  # noqa: ANN001
            touched.append("flush")
            raise AssertionError("Q2 评测不得触发 flush")

        report = _evaluate(_wireframe_global_image(), quality_config={})
        assert touched == []
        assert report.decision == DECISION_FAIL
        session.close()

    def test_jpeg_input_uses_same_engine(self) -> None:
        """非 PNG 输入(JPEG 噪声图)走同一引擎且不误报。"""
        buffer = io.BytesIO()
        _noise_image((384, 384), seed=50).save(buffer, format="JPEG", quality=92)
        report = evaluate_q2_artifacts(
            image_bytes=buffer.getvalue(), quality_config={}
        )
        assert report.issues == ()
        assert report.decision == DECISION_PASS
