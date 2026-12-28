"""底图前置校验与成品图容差校验（拦截空白/纯色废图，允许模型微小像素偏差）。"""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageStat, UnidentifiedImageError

BASE_IMAGE_MAX_BYTES = 1_048_576  # 1 MB，确保连同表单稳过 Nginx 2MB 限制
BASE_IMAGE_WIDTH = 1280
BASE_IMAGE_HEIGHT = 960

OUTPUT_TARGET_WIDTH = 1536
OUTPUT_TARGET_HEIGHT = 1152
OUTPUT_DIM_TOLERANCE = 0.05  # 允许 ±5% 像素偏差
OUTPUT_ASPECT_TOLERANCE = 0.03  # 允许 ±3% 宽高比偏差

DEFAULT_BLANK_MIN_VARIANCE = 16.0
DEFAULT_BLANK_MAX_SINGLE_COLOR_RATIO = 0.92


class BaseImageValidationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class OutputImageValidationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _check_non_blank(
    img: Image.Image,
    *,
    min_variance: float,
    max_single_color_ratio: float,
) -> bool:
    """判断图片是否为有效画面（非纯黑/纯白/单一色块）。"""
    gray = img.convert("L")
    stat = ImageStat.Stat(gray)
    variance = float(stat.var[0]) if stat.var else 0.0
    if variance < min_variance:
        return False

    hist = gray.histogram()
    total = sum(hist)
    if total <= 0:
        return False
    dominant_ratio = max(hist) / total
    return dominant_ratio <= max_single_color_ratio


def validate_base_image(
    image_bytes: bytes,
    *,
    min_variance: float = DEFAULT_BLANK_MIN_VARIANCE,
    max_single_color_ratio: float = DEFAULT_BLANK_MAX_SINGLE_COLOR_RATIO,
) -> tuple[int, int]:
    """扣额度前校验上传的 3D 底图：≤1MB、合法 JPEG、1280×960 且非空白。"""
    if not image_bytes:
        raise BaseImageValidationError("base_image_empty", "底图内容为空，请重新拍摄当前视角")
    if len(image_bytes) > BASE_IMAGE_MAX_BYTES:
        raise BaseImageValidationError(
            "base_image_too_large",
            "底图体积超过 1MB 上限，请重新生成底图后再试",
        )
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            img.load()
            if img.format != "JPEG":
                raise BaseImageValidationError(
                    "base_image_invalid_format",
                    "底图须为 JPEG 格式",
                )
            width, height = img.size
            if (width, height) != (BASE_IMAGE_WIDTH, BASE_IMAGE_HEIGHT):
                raise BaseImageValidationError(
                    "base_image_invalid_dimensions",
                    f"底图尺寸须为 {BASE_IMAGE_WIDTH}×{BASE_IMAGE_HEIGHT}（4:3 横幅）",
                )
            if not _check_non_blank(
                img,
                min_variance=min_variance,
                max_single_color_ratio=max_single_color_ratio,
            ):
                raise BaseImageValidationError(
                    "base_image_blank",
                    "当前画面接近纯色或为空白镜头，请将 3D 视角对准房间后再试（本次未扣额度）",
                )
            return width, height
    except BaseImageValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as error:
        raise BaseImageValidationError(
            "base_image_corrupted",
            "底图文件无法解析，请重新拍摄当前视角",
        ) from error


def validate_output_image(
    image_bytes: bytes,
    *,
    expected_size: tuple[int, int] | None = (OUTPUT_TARGET_WIDTH, OUTPUT_TARGET_HEIGHT),
    max_dim_tolerance: float = OUTPUT_DIM_TOLERANCE,
    max_aspect_tolerance: float = OUTPUT_ASPECT_TOLERANCE,
    min_variance: float = DEFAULT_BLANK_MIN_VARIANCE,
    max_single_color_ratio: float = DEFAULT_BLANK_MAX_SINGLE_COLOR_RATIO,
) -> tuple[int, int]:
    """校验模型返回成品图：拒绝损坏与空白/纯色图；指定 expected_size 时额外校验尺寸与画幅容差。"""
    if not image_bytes:
        raise OutputImageValidationError("output_image_empty", "模型未返回有效图片内容")
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            img.load()
            actual_w, actual_h = img.size
            if actual_w <= 0 or actual_h <= 0:
                raise OutputImageValidationError(
                    "output_image_invalid_dimensions", "成品图尺寸无效"
                )

            if expected_size is not None:
                exp_w, exp_h = expected_size
                w_diff = abs(actual_w - exp_w) / exp_w
                h_diff = abs(actual_h - exp_h) / exp_h
                actual_aspect = actual_w / actual_h
                exp_aspect = exp_w / exp_h
                aspect_diff = abs(actual_aspect - exp_aspect) / exp_aspect

                if w_diff > max_dim_tolerance or h_diff > max_dim_tolerance:
                    raise OutputImageValidationError(
                        "output_image_size_out_of_tolerance",
                        f"成品图尺寸 {actual_w}×{actual_h} 偏离目标 {exp_w}×{exp_h} 超过容差",
                    )
                if aspect_diff > max_aspect_tolerance:
                    raise OutputImageValidationError(
                        "output_image_aspect_out_of_tolerance",
                        f"成品图画幅比例 {actual_w}:{actual_h} 偏离 4:3 超过容差",
                    )
            if not _check_non_blank(
                img,
                min_variance=min_variance,
                max_single_color_ratio=max_single_color_ratio,
            ):
                raise OutputImageValidationError(
                    "output_image_blank",
                    "模型返回空白或纯色画面，请重试",
                )
            return actual_w, actual_h
    except OutputImageValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as error:
        raise OutputImageValidationError(
            "output_image_corrupted",
            "模型返回图片数据损坏",
        ) from error
