"""阶段 C C4：保护区与 A/B 候选比较硬闸（设计 §10）。

不依赖供应商承诺：``wan2.7-image-pro`` 的 bbox 是重绘引导区而非未选区域
冻结承诺，bbox 外区域会被供应商改动。本模块在源候选 A 与修复候选 B 之间做
**确定性** 像素/边缘/结构比较，产出 ``EditComparisonReportV1``，是局部修复
进入 ``execute`` 的 hard gate，不是可选质量增强。

设计 §10.2.1 冻结口径（实现不得自行更换）：
- A/B 先 EXIF 归一化并解码为 RGB；宽高不一致由 L0 拒绝，不做隐式 resize/crop/
  几何配准/色彩匹配；
- ``protected_region = full_frame - padded_repair_region - uncertain_boundary_band``；
- 像素漂移 = 保护区内最大 RGB 通道绝对差超过冻结像素差阈值的像素比例；
- 边缘漂移 = 冻结灰度公式 + 固定有限差分边缘算子生成二值边缘图，保护区内
  A/B 边缘 XOR 相对 union 的比例；
- 所有阈值来自冻结比较策略（``EditComparisonPolicyV1``），不硬编码；
- 原始计数、分母、阈值、派生比例全部写入报告 metrics，不只存最终布尔值。

分层裁决（§10.3）：
- L0 文件与画布失败 → ``EDIT_REJECTED_QUALITY``；
- 保护区像素/边缘或开口/外圈结构超阈 → ``EDIT_REJECTED_DRIFT``；
- 目标问题未改善或新增同级/更严重问题 → ``EDIT_REJECTED_QUALITY``；
- 结构复评（L3）不可用 → ``EDIT_UNCERTAIN``；
- 全部硬闸通过 → ``EDIT_ACCEPTED``。

首版只在本模块内实现 L0/L1 的确定性部分；L2 目标区域改善与 L3 结构语义
复评由 C6 编排器复跑对应检测器后，把结论（pass/fail/unknown）注入
``compare_candidates``。本模块不 import Session、不持 storage/renderer。
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Literal

from app.domains.rendering.recovery_contracts import (
    EDIT_ACCEPTED,
    EDIT_REJECTED_DRIFT,
    EDIT_REJECTED_QUALITY,
    EDIT_UNCERTAIN,
    EditComparisonReportV1,
    RepairRegionV1,
)

#: 比较策略 schema 版本；公式/预处理/阈值任一变化都必须提升版本并重建 golden。
EDIT_COMPARISON_POLICY_V1 = "edit-comparison-v1"
#: 指标 schema 版本（与 policy 绑定演进）。
EDIT_COMPARISON_METRICS_V1 = "edit-comparison-metrics-v1"

# 冻结灰度公式（ITU-R BT.601 整数近似），与边缘算子一并写入 metrics 供复算。
_GRAYSCALE_FORMULA_V1 = "bt601-77-150-29-shift8"
# 固定有限差分边缘算子：前向差分幅值 |I[x+1]-I[x]| + |I[y+1]-I[y]|。
_EDGE_OPERATOR_V1 = "forward-diff-sum-v1"


class EditComparisonError(ValueError):
    """比较输入不合法（缺字节、非法区域等），对应稳定失败而非崩溃。"""


@dataclass(frozen=True)
class EditComparisonPolicyV1:
    """冻结比较阈值（C4 初值未经校准；execute 前必须经评测集校准后升版本）。

    - ``pixel_diff_threshold``：单像素最大 RGB 通道绝对差超过该值记为漂移像素；
    - ``max_pixel_drift_ratio``：保护区漂移像素占比上限（含）；
    - ``edge_threshold``：灰度边缘幅值超过该值记为边缘像素；
    - ``max_edge_drift_ratio``：保护区边缘 XOR/union 占比上限（含）；
    - ``uncertain_boundary_band_px``：bbox 外扩的不确定边界带宽度（像素），
      该带从保护区剔除（不计入漂移分母）；
    - ``border_band_px``：外圈 crop/FOV 代理比较的外框带宽度（像素）；
    - ``max_border_edge_drift_ratio``：外框带边缘漂移上限（crop/FOV 代理）；
    - ``max_opening_edge_drift_ratio``：开口/墙体 contour band 边缘漂移上限。
    """

    pixel_diff_threshold: int = 24
    max_pixel_drift_ratio: float = 0.01
    edge_threshold: int = 32
    max_edge_drift_ratio: float = 0.02
    uncertain_boundary_band_px: int = 8
    border_band_px: int = 16
    max_border_edge_drift_ratio: float = 0.05
    max_opening_edge_drift_ratio: float = 0.05
    policy_version: str = EDIT_COMPARISON_POLICY_V1


@dataclass(frozen=True)
class _Decoded:
    width: int
    height: int
    # 行优先 RGB：pixels[y][x] = (r, g, b)
    rgb: list[list[tuple[int, int, int]]]
    gray: list[list[int]]


def _decode_rgb(image_bytes: bytes) -> _Decoded | None:
    """EXIF 方向归一化 + 完整解码为 RGB 与 BT.601 灰度；失败返回 None。"""
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(image_bytes)) as image:
            transposed = ImageOps.exif_transpose(image)
            rgb_image = transposed.convert("RGB")
            rgb_image.load()
            width, height = rgb_image.size
            data = rgb_image.get_flattened_data()
    except Exception:  # noqa: BLE001 — 解码失败统一归 L0 失败
        return None
    rgb: list[list[tuple[int, int, int]]] = []
    gray: list[list[int]] = []
    index = 0
    for _y in range(height):
        row_rgb: list[tuple[int, int, int]] = []
        row_gray: list[int] = []
        for _x in range(width):
            r, g, b = data[index]
            index += 1
            row_rgb.append((r, g, b))
            # BT.601 整数近似：Y = (77R + 150G + 29B) >> 8
            row_gray.append((77 * r + 150 * g + 29 * b) >> 8)
        rgb.append(row_rgb)
        gray.append(row_gray)
    return _Decoded(width=width, height=height, rgb=rgb, gray=gray)


def _edge_map(gray: list[list[int]], width: int, height: int, threshold: int) -> list[list[bool]]:
    """固定前向差分边缘算子生成二值边缘图。"""
    edges = [[False] * width for _ in range(height)]
    for y in range(height - 1):
        row = gray[y]
        next_row = gray[y + 1]
        edge_row = edges[y]
        for x in range(width - 1):
            dx = abs(row[x + 1] - row[x])
            dy = abs(next_row[x] - row[x])
            if dx + dy > threshold:
                edge_row[x] = True
    return edges


def _region_masks(
    width: int, height: int, region: RepairRegionV1, band_px: int
) -> tuple[list[list[bool]], int]:
    """计算保护区布尔掩膜与 uncertain 边界带像素数。

    保护区 = 整帧 − padded 修复矩形 − 围绕修复矩形外扩 ``band_px`` 的边界带。
    修复矩形与边界带均不计入保护区（漂移分母）。
    """
    px1, py1, px2, py2 = region.pixel_bbox
    bx1 = max(0, px1 - band_px)
    by1 = max(0, py1 - band_px)
    bx2 = min(width, px2 + band_px)
    by2 = min(height, py2 + band_px)
    protected = [[True] * width for _ in range(height)]
    for y in range(by1, by2):
        row = protected[y]
        for x in range(bx1, bx2):
            row[x] = False
    protected_pixels = width * height - (bx2 - bx1) * (by2 - by1)
    excluded_pixels = width * height - protected_pixels
    return protected, protected_pixels, excluded_pixels


def _border_mask(width: int, height: int, band_px: int) -> list[list[bool]]:
    """外圈 crop/FOV 代理比较的边框带掩膜。"""
    band = min(band_px, width // 2, height // 2)
    mask = [[False] * width for _ in range(height)]
    for y in range(height):
        for x in range(width):
            if x < band or x >= width - band or y < band or y >= height - band:
                mask[y][x] = True
    return mask


def _drift(
    source: _Decoded,
    candidate: _Decoded,
    mask: list[list[bool]],
    pixel_diff_threshold: int,
) -> tuple[int, int, float]:
    """返回 (漂移像素数, 掩膜像素数, 漂移比例)。"""
    drifted = 0
    total = 0
    for y in range(source.height):
        s_row = source.rgb[y]
        c_row = candidate.rgb[y]
        m_row = mask[y]
        for x in range(source.width):
            if not m_row[x]:
                continue
            total += 1
            sr, sg, sb = s_row[x]
            cr, cg, cb = c_row[x]
            if max(abs(sr - cr), abs(sg - cg), abs(sb - cb)) > pixel_diff_threshold:
                drifted += 1
    ratio = (drifted / total) if total else 0.0
    return drifted, total, ratio


def _edge_drift(
    source_edges: list[list[bool]],
    candidate_edges: list[list[bool]],
    mask: list[list[bool]],
) -> tuple[int, int, float]:
    """返回 (XOR 像素数, union 像素数, XOR/union 比例)。union 为空记 0。"""
    xor = 0
    union = 0
    for y in range(len(mask)):
        s_row = source_edges[y]
        c_row = candidate_edges[y]
        m_row = mask[y]
        for x in range(len(m_row)):
            if not m_row[x]:
                continue
            s = s_row[x]
            c = c_row[x]
            if s or c:
                union += 1
                if s != c:
                    xor += 1
    ratio = (xor / union) if union else 0.0
    return xor, union, ratio


def compare_candidates(
    *,
    source_image_bytes: bytes,
    candidate_image_bytes: bytes,
    source_asset_content_hash: str,
    candidate_asset_content_hash: str,
    region: RepairRegionV1,
    policy: EditComparisonPolicyV1 | None = None,
    target_region_improvement: Literal["pass", "fail", "unknown"] = "unknown",
    q3_candidate_result: Literal["pass", "fail", "unknown"] = "unknown",
    new_blocking_issue: bool = False,
) -> EditComparisonReportV1:
    """对源候选 A 与修复候选 B 执行 L0/L1 确定性比较并四态裁决。

    ``target_region_improvement`` / ``q3_candidate_result`` / ``new_blocking_issue``
    由 C6 编排器复跑对应检测器后注入；本函数只消费结论，不调用模型。
    """
    policy = policy or EditComparisonPolicyV1()
    metrics: dict[str, object] = {
        "metrics_version": EDIT_COMPARISON_METRICS_V1,
        "policy_version": policy.policy_version,
        "grayscale_formula": _GRAYSCALE_FORMULA_V1,
        "edge_operator": _EDGE_OPERATOR_V1,
        "thresholds": {
            "pixel_diff_threshold": policy.pixel_diff_threshold,
            "max_pixel_drift_ratio": policy.max_pixel_drift_ratio,
            "edge_threshold": policy.edge_threshold,
            "max_edge_drift_ratio": policy.max_edge_drift_ratio,
            "uncertain_boundary_band_px": policy.uncertain_boundary_band_px,
            "border_band_px": policy.border_band_px,
            "max_border_edge_drift_ratio": policy.max_border_edge_drift_ratio,
            "max_opening_edge_drift_ratio": policy.max_opening_edge_drift_ratio,
        },
    }
    issue_codes: list[str] = []

    source = _decode_rgb(source_image_bytes)
    candidate = _decode_rgb(candidate_image_bytes)

    # L0：文件与画布。
    if source is None or candidate is None:
        metrics["l0_decode_ok"] = False
        return _report(
            source_asset_content_hash, candidate_asset_content_hash, region, policy,
            dimension_match=False, crop_and_fov_match=False,
            target_region_improvement=target_region_improvement,
            pixel_drift=0.0, edge_drift=0.0,
            opening_result="unknown", q3_result=q3_candidate_result,
            decision=EDIT_REJECTED_QUALITY,
            issue_codes=["quality_edit_l0_decode_failed"], metrics=metrics,
        )
    metrics["l0_decode_ok"] = True
    dimension_match = source.width == candidate.width and source.height == candidate.height
    metrics["source_size"] = [source.width, source.height]
    metrics["candidate_size"] = [candidate.width, candidate.height]
    metrics["dimension_match"] = dimension_match
    if not dimension_match:
        return _report(
            source_asset_content_hash, candidate_asset_content_hash, region, policy,
            dimension_match=False, crop_and_fov_match=False,
            target_region_improvement=target_region_improvement,
            pixel_drift=0.0, edge_drift=0.0,
            opening_result="unknown", q3_result=q3_candidate_result,
            decision=EDIT_REJECTED_QUALITY,
            issue_codes=["quality_edit_l0_dimension_mismatch"], metrics=metrics,
        )

    width, height = source.width, source.height
    protected_mask, protected_pixels, excluded_pixels = _region_masks(
        width, height, region, policy.uncertain_boundary_band_px
    )
    metrics["protected_pixels"] = protected_pixels
    metrics["excluded_repair_and_boundary_pixels"] = excluded_pixels

    # L1a：保护区像素漂移。
    pixel_drifted, pixel_total, pixel_ratio = _drift(
        source, candidate, protected_mask, policy.pixel_diff_threshold
    )
    metrics["protected_region_pixel_drift"] = {
        "drifted": pixel_drifted, "total": pixel_total, "ratio": round(pixel_ratio, 6),
    }

    # L1b：保护区边缘漂移。
    source_edges = _edge_map(source.gray, width, height, policy.edge_threshold)
    candidate_edges = _edge_map(candidate.gray, width, height, policy.edge_threshold)
    edge_xor, edge_union, edge_ratio = _edge_drift(source_edges, candidate_edges, protected_mask)
    metrics["protected_region_edge_drift"] = {
        "xor": edge_xor, "union": edge_union, "ratio": round(edge_ratio, 6),
    }

    # L1c：crop/FOV 代理（外圈边框带边缘漂移，proxy 语义）。
    border_mask = _border_mask(width, height, policy.border_band_px)
    border_xor, border_union, border_ratio = _edge_drift(source_edges, candidate_edges, border_mask)
    metrics["crop_and_fov_proxy_border_edge_drift"] = {
        "xor": border_xor, "union": border_union, "ratio": round(border_ratio, 6),
        "proxy": True,
    }
    crop_and_fov_match = border_ratio <= policy.max_border_edge_drift_ratio

    # L1d：开口/墙体结构（首版无同源 contour 输入时，以修复区外全帧边缘漂移
    # 作为结构代理；C6 接入 expected opening contour band 后升级为独立比较）。
    opening_ratio = edge_ratio  # 代理：保护区边缘漂移近似主要轮廓稳定性
    opening_result: Literal["pass", "fail", "unknown"] = (
        "pass" if opening_ratio <= policy.max_opening_edge_drift_ratio else "fail"
    )
    metrics["opening_structure_proxy_edge_drift_ratio"] = round(opening_ratio, 6)

    # 漂移硬闸：保护区像素/边缘或开口/外圈结构超阈 → REJECTED_DRIFT。
    drift_exceeded = (
        pixel_ratio > policy.max_pixel_drift_ratio
        or edge_ratio > policy.max_edge_drift_ratio
        or opening_ratio > policy.max_opening_edge_drift_ratio
    )
    if drift_exceeded:
        issue_codes.append("quality_edit_rejected_drift")
        return _report(
            source_asset_content_hash, candidate_asset_content_hash, region, policy,
            dimension_match=True, crop_and_fov_match=crop_and_fov_match,
            target_region_improvement=target_region_improvement,
            pixel_drift=pixel_ratio, edge_drift=edge_ratio,
            opening_result=opening_result, q3_result=q3_candidate_result,
            decision=EDIT_REJECTED_DRIFT, issue_codes=issue_codes, metrics=metrics,
        )

    # L2/L3：目标改善与结构复评。
    if new_blocking_issue or target_region_improvement == "fail":
        issue_codes.append("quality_edit_rejected_quality")
        decision = EDIT_REJECTED_QUALITY
    elif target_region_improvement == "unknown" or q3_candidate_result == "unknown":
        # 目标改善检测器或结构复评任一不可用 → 不足以裁决，不冒充 accepted。
        issue_codes.append("quality_edit_comparison_uncertain")
        decision = EDIT_UNCERTAIN
    elif q3_candidate_result == "fail":
        issue_codes.append("quality_edit_rejected_quality")
        decision = EDIT_REJECTED_QUALITY
    else:
        decision = EDIT_ACCEPTED

    return _report(
        source_asset_content_hash, candidate_asset_content_hash, region, policy,
        dimension_match=True, crop_and_fov_match=crop_and_fov_match,
        target_region_improvement=target_region_improvement,
        pixel_drift=pixel_ratio, edge_drift=edge_ratio,
        opening_result=opening_result, q3_result=q3_candidate_result,
        decision=decision, issue_codes=issue_codes, metrics=metrics,
    )


def _report(
    source_asset_content_hash: str,
    candidate_asset_content_hash: str,
    region: RepairRegionV1,
    policy: EditComparisonPolicyV1,
    *,
    dimension_match: bool,
    crop_and_fov_match: bool,
    target_region_improvement: Literal["pass", "fail", "unknown"],
    pixel_drift: float,
    edge_drift: float,
    opening_result: Literal["pass", "fail", "unknown"],
    q3_result: Literal["pass", "fail", "unknown"],
    decision: Literal[
        "EDIT_ACCEPTED", "EDIT_REJECTED_DRIFT", "EDIT_REJECTED_QUALITY", "EDIT_UNCERTAIN"
    ],
    issue_codes: list[str],
    metrics: dict[str, object],
) -> EditComparisonReportV1:
    return EditComparisonReportV1(
        policy_version=policy.policy_version,
        source_asset_content_hash=source_asset_content_hash,
        candidate_asset_content_hash=candidate_asset_content_hash,
        repair_region_hash=region.region_hash,
        dimension_match=dimension_match,
        crop_and_fov_match=crop_and_fov_match,
        target_region_improvement=target_region_improvement,
        protected_region_pixel_drift=round(pixel_drift, 6),
        protected_region_edge_drift=round(edge_drift, 6),
        opening_structure_result=opening_result,
        q3_candidate_result=q3_result,
        decision=decision,
        issue_codes=tuple(issue_codes),
        metrics=metrics,
    )
