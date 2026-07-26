"""阶段 C C4：保护区与 A/B 比较硬闸测试。

人工构造像素 fixture：bbox 内修改 / bbox 外保护区修改 / 边框变化 / 尺寸变化 /
目标未改善 / Q3 不可用。验证四态裁决、漂移硬闸与报告 metrics 完整。
不调用供应商；图像在内存中合成。
"""

from __future__ import annotations

import io

from PIL import Image

from app.domains.rendering.edit_comparison import (
    EditComparisonPolicyV1,
    compare_candidates,
)
from app.domains.rendering.recovery_contracts import (
    EDIT_ACCEPTED,
    EDIT_REJECTED_DRIFT,
    EDIT_REJECTED_QUALITY,
    EDIT_UNCERTAIN,
    RepairRegionV1,
)

W = H = 200
# 中心 40x40 修复区（无 padding），uncertain band 8px。
REGION = RepairRegionV1(
    target_object_id="slot-sofa",
    source="instance_expected",
    source_asset_content_hash="a" * 64,
    normalized_bbox=(80 / W, 80 / H, 120 / W, 120 / H),
    pixel_bbox=(80, 80, 120, 120),
    source_width=W,
    source_height=H,
    padding_policy_version="repair-padding-v1",
)


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _base_image() -> Image.Image:
    """灰底 + 中央修复区一块深色块，四周留清晰边框便于边缘检测。"""
    image = Image.new("RGB", (W, H), (180, 180, 180))
    px = image.load()
    # 修复区深色块。
    for y in range(80, 120):
        for x in range(80, 120):
            px[x, y] = (60, 60, 60)
    # 四角参考方块（保护区内容，漂移检测靶标）。
    for cy, cx in ((20, 20), (20, 170), (170, 20), (170, 170)):
        for y in range(cy, cy + 12):
            for x in range(cx, cx + 12):
                px[x, y] = (20, 20, 120)
    return image


def _modify_region(image: Image.Image, x0: int, y0: int, x1: int, y1: int, color) -> Image.Image:
    copy = image.copy()
    px = copy.load()
    for y in range(y0, y1):
        for x in range(x0, x1):
            px[x, y] = color
    return copy


POLICY = EditComparisonPolicyV1(
    pixel_diff_threshold=24,
    max_pixel_drift_ratio=0.01,
    edge_threshold=32,
    max_edge_drift_ratio=0.02,
    uncertain_boundary_band_px=8,
    border_band_px=10,
    max_border_edge_drift_ratio=0.5,  # 宽松：边框代理不主裁决
    max_opening_edge_drift_ratio=0.02,
)


def _compare(a: bytes, b: bytes, **kwargs):
    kwargs.setdefault("target_region_improvement", "pass")
    kwargs.setdefault("q3_candidate_result", "pass")
    return compare_candidates(
        source_image_bytes=a,
        candidate_image_bytes=b,
        source_asset_content_hash="a" * 64,
        candidate_asset_content_hash="b" * 64,
        region=REGION,
        policy=POLICY,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# L0
# ---------------------------------------------------------------------------


def test_undecodable_candidate_rejected_quality() -> None:
    report = _compare(_png(_base_image()), b"not-an-image")
    assert report.decision == EDIT_REJECTED_QUALITY
    assert "quality_edit_l0_decode_failed" in report.issue_codes


def test_dimension_mismatch_rejected_quality() -> None:
    base = _base_image()
    smaller = base.resize((100, 100))
    report = _compare(_png(base), _png(smaller))
    assert report.decision == EDIT_REJECTED_QUALITY
    assert report.dimension_match is False
    assert "quality_edit_l0_dimension_mismatch" in report.issue_codes


# ---------------------------------------------------------------------------
# 通过路径：bbox 内修改、保护区不变
# ---------------------------------------------------------------------------


def test_bbox_only_change_accepted() -> None:
    base = _base_image()
    # 只改修复区内部（深色 → 浅色），保护区和边界带不动。
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    report = _compare(_png(base), _png(candidate))
    assert report.decision == EDIT_ACCEPTED
    assert report.protected_region_pixel_drift == 0.0
    assert report.dimension_match is True


def test_identical_candidate_accepted() -> None:
    base = _base_image()
    report = _compare(_png(base), _png(base))
    assert report.decision == EDIT_ACCEPTED
    assert report.protected_region_pixel_drift == 0.0
    assert report.protected_region_edge_drift == 0.0


# ---------------------------------------------------------------------------
# 漂移硬闸：bbox 外保护区被修改
# ---------------------------------------------------------------------------


def test_protected_region_change_rejected_drift() -> None:
    base = _base_image()
    # 修复区内部修复 + 保护区大片（右侧墙体 40x120）被改色 → 像素漂移。
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    candidate = _modify_region(candidate, 150, 40, 190, 160, (255, 255, 255))
    report = _compare(_png(base), _png(candidate))
    assert report.decision == EDIT_REJECTED_DRIFT
    assert report.protected_region_pixel_drift > POLICY.max_pixel_drift_ratio
    assert "quality_edit_rejected_drift" in report.issue_codes


def test_wall_repaint_outside_bbox_rejected_drift() -> None:
    base = _base_image()
    # 修复区不动，整面墙（保护区大片）改色 → 高漂移。
    candidate = _modify_region(base, 0, 0, 60, 200, (90, 140, 200))
    report = _compare(_png(base), _png(candidate))
    assert report.decision == EDIT_REJECTED_DRIFT


def test_drift_rejected_regardless_of_q3_pass() -> None:
    # 即使 Q3 通过、目标改善，保护区漂移也必须拒绝——硬闸不可被供应商成功绕过。
    base = _base_image()
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    candidate = _modify_region(candidate, 150, 40, 190, 160, (255, 255, 255))
    report = _compare(
        _png(base), _png(candidate),
        target_region_improvement="pass", q3_candidate_result="pass",
    )
    assert report.decision == EDIT_REJECTED_DRIFT


# ---------------------------------------------------------------------------
# L2/L3：目标改善与结构复评
# ---------------------------------------------------------------------------


def test_target_not_improved_rejected_quality() -> None:
    base = _base_image()
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    report = _compare(
        _png(base), _png(candidate), target_region_improvement="fail",
    )
    assert report.decision == EDIT_REJECTED_QUALITY
    assert "quality_edit_rejected_quality" in report.issue_codes


def test_new_blocking_issue_rejected_quality() -> None:
    base = _base_image()
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    report = _compare(_png(base), _png(candidate), new_blocking_issue=True)
    assert report.decision == EDIT_REJECTED_QUALITY


def test_q3_fail_rejected_quality() -> None:
    base = _base_image()
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    report = _compare(_png(base), _png(candidate), q3_candidate_result="fail")
    assert report.decision == EDIT_REJECTED_QUALITY


# ---------------------------------------------------------------------------
# 不确定路径
# ---------------------------------------------------------------------------


def test_q3_unknown_returns_uncertain_not_accepted() -> None:
    base = _base_image()
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    report = _compare(_png(base), _png(candidate), q3_candidate_result="unknown")
    assert report.decision == EDIT_UNCERTAIN
    assert "quality_edit_comparison_uncertain" in report.issue_codes


def test_target_detector_unknown_returns_uncertain() -> None:
    base = _base_image()
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    report = _compare(_png(base), _png(candidate), target_region_improvement="unknown")
    assert report.decision == EDIT_UNCERTAIN


# ---------------------------------------------------------------------------
# metrics 完整性与可复算
# ---------------------------------------------------------------------------


def test_report_metrics_contain_raw_counts_and_thresholds() -> None:
    base = _base_image()
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    candidate = _modify_region(candidate, 150, 40, 190, 160, (255, 255, 255))
    report = _compare(_png(base), _png(candidate))
    metrics = report.metrics
    assert metrics["metrics_version"] == "edit-comparison-metrics-v1"
    assert "thresholds" in metrics
    pixel = metrics["protected_region_pixel_drift"]
    assert pixel["drifted"] > 0 and pixel["total"] > 0
    assert 0.0 <= pixel["ratio"] <= 1.0
    assert metrics["protected_pixels"] > 0
    assert metrics["excluded_repair_and_boundary_pixels"] > 0


def test_report_hash_deterministic() -> None:
    base = _base_image()
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    first = _compare(_png(base), _png(candidate))
    second = _compare(_png(base), _png(candidate))
    assert first.report_hash == second.report_hash
    assert len(first.report_hash) == 64


def test_uncertain_boundary_band_excludes_repair_edges() -> None:
    # 边界带内（紧邻 bbox 外）的修改不计入保护区漂移——避免 bbox 边缘
    # 抗锯齿/重采样噪声把合法修复误判为漂移。
    base = _base_image()
    candidate = _modify_region(base, 82, 82, 118, 118, (200, 50, 50))
    # 修改边界带内一圈（bbox 外 8px 内），属于 uncertain band，不计入漂移。
    candidate = _modify_region(candidate, 74, 74, 80, 126, (255, 0, 255))
    report = _compare(_png(base), _png(candidate))
    # 边界带被排除，像素漂移应仍接近 0（仅修复区内部改动，不在保护区）。
    assert report.protected_region_pixel_drift <= POLICY.max_pixel_drift_ratio
    assert report.decision == EDIT_ACCEPTED
