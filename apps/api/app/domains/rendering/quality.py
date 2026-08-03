import io
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlparse

from app.db import models as db_models
from app.domains.rendering.schemas import RenderSceneStatus
from app.integrations.ai_render.base import AiRenderResult

# 线框泄漏启发式(主卧床/衣柜占位框残留):谷值细线密度。
# 真机泄漏常为浅灰/中灰空心框(非近黑),旧「暗像素占比」会漏检。
_WIREFRAME_ANALYZE_SIZE = 384
_WIREFRAME_VALLEY_DROP = 18
_WIREFRAME_LIKE_DELTA = 12
_WIREFRAME_MAX_LIKE_NEIGHBORS = 4
_WIREFRAME_MIN_THIN = 700
_WIREFRAME_MIN_THIN_RATIO = 0.0055


@dataclass(frozen=True)
class QualityIssue:
    scene_id: str | None
    code: str
    message: str


def looks_like_wireframe_leak(image_bytes: bytes | None) -> bool:
    """检测成图是否仍残留家具占位线框(LI-4 / OPT4 线框泄漏)。

    启发式:相对左右或上下两侧更暗的「谷值」像素,且 3×3 内同类邻居偏少 → 细描边。
    实心家具块几乎不产生谷值细线;黑/灰空心框都会。阈值偏严,用于二次精修与交付拦截。
    """
    if not image_bytes:
        return False
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image_bytes)) as image:
            gray = image.convert("L")
            gray.thumbnail((_WIREFRAME_ANALYZE_SIZE, _WIREFRAME_ANALYZE_SIZE))
            width, height = gray.size
            pixels = list(gray.get_flattened_data())
    except Exception:  # noqa: BLE001 — 解码失败不拦交付
        return False

    total = width * height
    if total == 0:
        return False
    thin = 0
    for y in range(2, height - 2):
        row = y * width
        for x in range(2, width - 2):
            value = pixels[row + x]
            h_valley = (
                pixels[row + x - 2] - value >= _WIREFRAME_VALLEY_DROP
                and pixels[row + x + 2] - value >= _WIREFRAME_VALLEY_DROP
            )
            v_valley = (
                pixels[(y - 2) * width + x] - value >= _WIREFRAME_VALLEY_DROP
                and pixels[(y + 2) * width + x] - value >= _WIREFRAME_VALLEY_DROP
            )
            if not (h_valley or v_valley):
                continue
            like = 0
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    if abs(pixels[(y + dy) * width + (x + dx)] - value) <= _WIREFRAME_LIKE_DELTA:
                        like += 1
            if 1 <= like <= _WIREFRAME_MAX_LIKE_NEIGHBORS:
                thin += 1
    if thin < _WIREFRAME_MIN_THIN:
        return False
    return (thin / total) >= _WIREFRAME_MIN_THIN_RATIO


def _histogram_core_stats(
    histogram: list[int],
) -> tuple[int, float, float] | None:
    """直方图 → (total_pixels, variance, single_color_ratio) 的唯一统计核
    (空白/纯色判定的事实源,OPT3-1 #15)。

    阈值承载的 5 行(total/mean/variance/single_color_ratio)只有这一份实现:
    字节路径 ``_blank_image_stats``(旧 BasicQualityChecker)与 Q1 报告规则
    (quality_rules/q1_technical 的内存图像路径)都经 ``convert("L")`` 产出
    直方图后调用本函数——统计语义漂移在两路径间无处可藏(§6.2 兼容适配器
    的可证性前提)。零像素返回 None,由调用方按各自语义处理(旧 checker
    跳过,报告引擎兜底 UNKNOWN)。
    """
    total = sum(histogram)
    if total == 0:
        return None
    mean = sum(value * count for value, count in enumerate(histogram)) / total
    variance = (
        sum(count * (value - mean) ** 2 for value, count in enumerate(histogram)) / total
    )
    single_color_ratio = max(histogram) / total
    return total, variance, single_color_ratio


def _blank_image_stats(
    image_bytes: bytes | None,
) -> tuple[int, float, float] | None:
    """字节输入的灰度直方图统计:解码 + convert("L") 后走共享统计核
    ``_histogram_core_stats``;解码失败/空输入返回 None(不作空白判定)。"""
    if not image_bytes:
        return None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image_bytes)) as image:
            histogram = image.convert("L").histogram()
    except Exception:  # noqa: BLE001 — 解码异常不作空白判定
        return None
    return _histogram_core_stats(histogram)


class QualityCheckError(Exception):
    def __init__(self, issues: list[QualityIssue]) -> None:
        self.issues = issues
        super().__init__(
            "; ".join(f"{issue.code}: {issue.message}" for issue in issues)
        )


class QualityChecker(Protocol):
    def check_render_result(self, scene_id: str, result: AiRenderResult) -> None:
        pass

    def check_asset(
        self,
        scene_id: str,
        image_url: str,
        width: int,
        height: int,
    ) -> None:
        pass

    def check_job(self, job: db_models.RenderJob) -> None:
        pass


class BasicQualityChecker:
    def __init__(
        self,
        min_width: int = 256,
        min_height: int = 256,
        require_public_url: bool = True,
        blank_min_variance: float = 16.0,
        blank_max_single_color_ratio: float = 0.92,
    ) -> None:
        self.min_width = min_width
        self.min_height = min_height
        self.require_public_url = require_public_url
        self.blank_min_variance = blank_min_variance
        self.blank_max_single_color_ratio = blank_max_single_color_ratio

    def check_render_result(self, scene_id: str, result: AiRenderResult) -> None:
        issues = self._dimension_issues(
            scene_id=scene_id,
            width=result.width,
            height=result.height,
        )
        if result.image_bytes == b"":
            issues.append(
                QualityIssue(
                    scene_id=scene_id,
                    code="asset_empty",
                    message="renderer returned empty image bytes",
                )
            )
        blank_issue = self._blank_image_issue(scene_id, result.image_bytes)
        if blank_issue is not None:
            issues.append(blank_issue)
        if not result.image_url and result.image_bytes is None:
            issues.append(
                QualityIssue(
                    scene_id=scene_id,
                    code="asset_missing",
                    message="renderer returned neither image URL nor image bytes",
                )
            )
        self._raise_if_needed(issues)

    def _blank_image_issue(
        self, scene_id: str, image_bytes: bytes | None
    ) -> QualityIssue | None:
        """产出图灰度方差过低或单一颜色占比过高 → 判空白/纯色(OPT3-1,#15)。
        解码失败不在此拦(维度/空 bytes 另有校验),返回 None 避免误杀。"""
        stats = _blank_image_stats(image_bytes)
        if stats is None:
            return None
        _total, variance, single_color_ratio = stats
        if (
            variance < self.blank_min_variance
            or single_color_ratio > self.blank_max_single_color_ratio
        ):
            return QualityIssue(
                scene_id=scene_id,
                code="blank_or_solid_image",
                message=(
                    "render output looks blank/solid "
                    f"(variance={variance:.1f}, single_color_ratio={single_color_ratio:.3f})"
                ),
            )
        return None

    def check_asset(
        self,
        scene_id: str,
        image_url: str,
        width: int,
        height: int,
    ) -> None:
        issues = self._dimension_issues(scene_id=scene_id, width=width, height=height)
        if not image_url:
            issues.append(
                QualityIssue(
                    scene_id=scene_id,
                    code="asset_url_missing",
                    message="render asset URL is empty",
                )
            )
        elif self.require_public_url and not self._is_public_url(image_url):
            issues.append(
                QualityIssue(
                    scene_id=scene_id,
                    code="asset_url_unreachable",
                    message=f"render asset URL is not publicly accessible: {image_url}",
                )
            )
        self._raise_if_needed(issues)

    def check_job(self, job: db_models.RenderJob) -> None:
        issues: list[QualityIssue] = []
        for scene in job.scenes:
            if (
                scene.status == RenderSceneStatus.SUCCEEDED.value
                and len(scene.assets) == 0
            ):
                issues.append(
                    QualityIssue(
                        scene_id=scene.id,
                        code="scene_asset_missing",
                        message=f"succeeded scene has no assets: {scene.id}",
                    )
                )
            for asset in scene.assets:
                issues.extend(
                    self._dimension_issues(
                        scene_id=scene.id,
                        width=asset.width,
                        height=asset.height,
                    )
                )
                if self.require_public_url and not self._is_public_url(asset.image_url):
                    issues.append(
                        QualityIssue(
                            scene_id=scene.id,
                            code="asset_url_unreachable",
                            message=(
                                "render asset URL is not publicly accessible: "
                                f"{asset.image_url}"
                            ),
                        )
                    )
        self._raise_if_needed(issues)

    def _dimension_issues(
        self,
        scene_id: str,
        width: int,
        height: int,
    ) -> list[QualityIssue]:
        if width >= self.min_width and height >= self.min_height:
            return []
        return [
            QualityIssue(
                scene_id=scene_id,
                code="asset_dimensions_invalid",
                message=(
                    f"render asset dimensions {width}x{height} are smaller than "
                    f"{self.min_width}x{self.min_height}"
                ),
            )
        ]

    def _is_public_url(self, image_url: str) -> bool:
        parsed = urlparse(image_url)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    def _raise_if_needed(self, issues: list[QualityIssue]) -> None:
        if issues:
            raise QualityCheckError(issues)
