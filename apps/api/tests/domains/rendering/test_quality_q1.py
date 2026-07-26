"""Q1 技术质量报告测试(阶段 B1 / Task B1.4,设计 §6.2、§5.2/§5.3)。

钉住的契约:

- 规则全矩阵:空字节(asset_empty 等价)、完整解码(截断 JPEG / 非图片字节
  → quality_technical_decode_failed)、声明 MIME/扩展名 vs 实际格式
  (quality_technical_format_mismatch)、最小宽高
  (quality_technical_dimensions_invalid,边界 256×256 恰好通过)、宽高比
  vs 尺寸契约(quality_technical_aspect_ratio_mismatch,容差版本化)、
  content hash(quality_technical_hash_mismatch)、空白/纯色
  (quality_technical_blank,阈值只取冻结快照,与旧 checker 同一统计实现)、
  对象路径缺失(quality_technical_object_missing)、对象在但字节取不到
  (quality_technical_bytes_unavailable,P1-6;旧 checker 无对应形参组合,
  不进映射多重集合);任一 error issue → FAIL;
- 签名 URL 纪律(§6.2):URL 仅作访问验证,报告明文(序列化后的 canonical
  文档、metrics、issues、evidence、message)绝不出现 URL 字符串;
- 规范化策略 v1(``Q1_NORMALIZATION_POLICY_V1``):EXIF 旋转在像素检查前
  转置(RGB 6×4 + Orientation=6 → 按 4×6 评估)、ICC 弃用转 sRGB、RGBA 按
  合成 alpha 展平、异常裁切不检测(留给 Q2 边框规则)——夹具固定 EXIF
  JPEG / RGBA PNG / 非方图;
- 无漂移(§6.2 判定标准):同一固定语料过旧 BasicQualityChecker(冻结快照
  同阈值)与新报告路径,映射后 issues[].code 多重集合相等、通过/失败终态
  相等;message 与 issue 顺序不参与兼容契约;
- 线框泄漏显式出界:线框语料在 Q1 报告里**不**产生任何线框 issue code
  (Q2 专属,§6.2);pipeline 既有 hard check 由 test_wireframe_leak.py 钉住,
  本任务不移动不放宽;
- 确定性:同输入两次 report_hash 恒同;任一度量/阈值/输入变化 hash 必变;
- 纯函数边界:评测过程不发生任何 session add/commit/flush,不修改传入
  ORM 对象属性。
"""

import hashlib
import io
import json
import random
from collections import Counter

import pytest
from PIL import Image, ImageDraw, ImageOps
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering import error_codes
from app.domains.rendering.quality import (
    BasicQualityChecker,
    QualityCheckError,
    looks_like_wireframe_leak,
)
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    DECISION_UNKNOWN,
    INPUT_HASH_FIELDS,
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    canonical_report_document,
    compute_report_hash,
)
from app.domains.rendering.quality_rules.q1_technical import (
    ASPECT_RATIO_TOLERANCE_V1,
    CODE_MAPPING_VERSION_V1,
    LEGACY_TO_Q1_REPORT_CODE_V1,
    Q1_NORMALIZATION_POLICY_V1,
    RULE_VERSION_Q1_TECHNICAL,
    evaluate_q1_technical,
    evaluate_q1_technical_for_render_result,
    legacy_outcome_consistent_with_report,
    map_legacy_issues_to_report_codes,
)
from app.domains.rendering.size_contract import SizeContract
from app.integrations.ai_render.base import AiRenderResult

# ---------------------------------------------------------------------------
# 冻结配置快照口径(与 config_freeze.build_quality_config_snapshot 同形;
# 测试侧直接钉死数值,阈值漂移即破测试——这正是兼容回归要的 alarm)
# ---------------------------------------------------------------------------
FROZEN_QUALITY_SNAPSHOT = {
    "config_version": "quality-v1",
    "blank_min_variance": 16.0,
    "blank_max_single_color_ratio": 0.92,
    "min_width": 256,
    "min_height": 256,
    "require_public_url": True,
}

_SIZE_CONTRACT_SQUARE = SizeContract(
    logical_viewport=(1280, 1280),
    provider_input=(1280, 1280),
    requested_output=(1024, 1024),
    resize_policy_version="resize-policy-v1",
)
_SIZE_CONTRACT_WIDE = SizeContract(
    logical_viewport=(1280, 720),
    provider_input=(1280, 720),
    requested_output=(1024, 576),
    resize_policy_version="resize-policy-v1",
)


def _noise_rgb_image(size: tuple[int, int], *, seed: int) -> Image.Image:
    """确定性噪声图(photo-like):灰度方差远高于 16,任何阈值口径下都非空白。"""
    rng = random.Random(seed)
    image = Image.new("RGB", size)
    pixels = [
        (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        for _ in range(size[0] * size[1])
    ]
    image.putdata(pixels)
    return image


def _encode(image: Image.Image, fmt: str) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _exif_rotated_jpeg_bytes(
    *, size: tuple[int, int] = (600, 400), orientation: int = 6
) -> bytes:
    """物理像素为横图但 EXIF Orientation=6(显示时应旋转 90° → 竖图)。"""
    image = _noise_rgb_image(size, seed=7)
    exif = Image.Exif()
    exif[274] = orientation  # 0x0112 Orientation
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


def _wireframe_like_png_bytes() -> bytes:
    """旧启发式判定为线框泄漏的图(暖底 + 空心灰框,2px 描边)。

    与 tests/domains/test_wireframe_leak.py 的真机形态夹具同法构造;
    先自检 looks_like_wireframe_leak 为 True,否则语料失去意义。
    """
    image = Image.new("RGB", (512, 512), (220, 210, 195))
    draw = ImageDraw.Draw(image)
    for box in ((80, 120, 280, 280), (320, 80, 460, 400), (100, 320, 300, 460)):
        draw.rectangle(box, outline=(150, 145, 140), width=2)
    return _encode(image, "PNG")


def _evaluate_bytes(
    image_bytes: bytes | None,
    *,
    declared_mime: str | None = "image/png",
    declared_extension: str | None = ".png",
    expected_content_hash: str | None = None,
    object_path: str | None = "renders/job-1/scene-1.png",
    access_url: str | None = None,
    size_contract: SizeContract | None = None,
    quality_config: dict | None = None,
):
    return evaluate_q1_technical(
        image_bytes=image_bytes,
        declared_mime=declared_mime,
        declared_extension=declared_extension,
        expected_content_hash=expected_content_hash,
        object_path=object_path,
        access_url=access_url,
        size_contract=size_contract,
        quality_config=FROZEN_QUALITY_SNAPSHOT if quality_config is None else quality_config,
    )


def _metrics(report) -> dict:
    """报告 metrics 按 name 索引(M5 去重访问器)。"""
    return {m.name: m for m in report.metrics}


def _issue_by_code(report, code: str):
    """按稳定 code 取唯一 issue(测试断言用;缺失即失败)。"""
    return next(i for i in report.issues if i.code == code)


def _issue_codes(report) -> set[str]:
    return {i.code for i in report.issues}


# ---------------------------------------------------------------------------
# 解码与字节存在
# ---------------------------------------------------------------------------


class TestBytesAndDecode:
    def test_valid_png_passes(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=1), "PNG")
        report = _evaluate_bytes(png, expected_content_hash=_sha256(png))

        assert report.decision == DECISION_PASS
        assert not [i for i in report.issues if i.severity == SEVERITY_ERROR]
        assert report.rule_versions == {"q1_technical": RULE_VERSION_Q1_TECHNICAL}

    def test_valid_jpeg_passes(self) -> None:
        jpeg = _encode(_noise_rgb_image((512, 512), seed=2), "JPEG")
        report = _evaluate_bytes(
            jpeg,
            declared_mime="image/jpeg",
            declared_extension=".jpg",
            expected_content_hash=_sha256(jpeg),
        )

        assert report.decision == DECISION_PASS

    def test_empty_bytes_fails_as_asset_empty_equivalent(self) -> None:
        """空字节 → quality_technical_blank(与旧 asset_empty 的映射码)。"""
        report = _evaluate_bytes(b"")

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_BLANK)
        assert issue.severity == SEVERITY_ERROR
        assert issue.decision == DECISION_FAIL

    def test_missing_bytes_fails_as_object_missing(self) -> None:
        """字节与对象路径同时缺失 → quality_technical_object_missing(旧 asset_missing 语义)。"""
        report = _evaluate_bytes(None, object_path=None)

        assert report.decision == DECISION_FAIL
        codes = {i.code for i in report.issues}
        assert error_codes.QUALITY_TECHNICAL_OBJECT_MISSING in codes

    def test_bytes_none_with_object_path_fails_as_bytes_unavailable(self) -> None:
        """对象路径在但字节缺(存储读取失败)→ quality_technical_bytes_unavailable + FAIL。

        P1-6 回归:metric 级 bytes_present=FAIL 不参与裁决,缺 error issue 时
        整体曾误判 PASS——对象落库但评测期读不到字节的资产是技术上破损的
        产物,报告必须 FAIL。旧 checker 无对应形参组合(字节 None + 存储对象
        存在,见模块 docstring),映射多重集合不变。
        """
        report = _evaluate_bytes(
            None,
            object_path="renders/job-1/scene-1.png",
            expected_content_hash="a" * 64,
        )

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_BYTES_UNAVAILABLE)
        assert issue.severity == SEVERITY_ERROR
        assert issue.decision == DECISION_FAIL
        assert issue.evidence["bytes_present"] is False
        assert issue.evidence["object_path_present"] is True
        # object 仍在,不重复报 object_missing;指标如实记录
        assert error_codes.QUALITY_TECHNICAL_OBJECT_MISSING not in _issue_codes(report)
        metrics = _metrics(report)
        assert metrics["bytes_present"].value == 0.0
        assert metrics["bytes_present"].decision == DECISION_FAIL
        assert metrics["object_present"].value == 1.0
        # 字节缺 → 实际 hash 无从计算,input 分量如实留空(不伪造)
        assert report.input_hashes["asset_content_hash"] == ""

    def test_empty_bytes_still_blank_not_bytes_unavailable(self) -> None:
        """三态边界:空字节(b"")仍走 blank(旧 asset_empty 映射),不滑入新码。"""
        report = _evaluate_bytes(b"", object_path="renders/job-1/scene-1.png")

        assert report.decision == DECISION_FAIL
        assert error_codes.QUALITY_TECHNICAL_BLANK in _issue_codes(report)
        assert error_codes.QUALITY_TECHNICAL_BYTES_UNAVAILABLE not in _issue_codes(report)

    def test_truncated_jpeg_decode_failed(self) -> None:
        jpeg = _encode(_noise_rgb_image((512, 512), seed=3), "JPEG")
        truncated = jpeg[: len(jpeg) // 3]
        report = _evaluate_bytes(
            truncated,
            declared_mime="image/jpeg",
            declared_extension=".jpg",
        )

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_DECODE_FAILED)
        assert issue.severity == SEVERITY_ERROR
        # 解码失败的图不应再级联出尺寸/宽高比等像素级 issue。
        assert not [
            i
            for i in report.issues
            if i.code
            in {
                error_codes.QUALITY_TECHNICAL_DIMENSIONS_INVALID,
                error_codes.QUALITY_TECHNICAL_ASPECT_RATIO_MISMATCH,
                error_codes.QUALITY_TECHNICAL_BLANK,
            }
        ]

    def test_non_image_bytes_decode_failed(self) -> None:
        report = _evaluate_bytes(b"\x00\x01\x02 not an image \xff" * 64)

        assert report.decision == DECISION_FAIL
        assert error_codes.QUALITY_TECHNICAL_DECODE_FAILED in {
            i.code for i in report.issues
        }


# ---------------------------------------------------------------------------
# 格式一致性(MIME/扩展名 vs 实际)
# ---------------------------------------------------------------------------


class TestFormatConsistency:
    def test_png_bytes_declared_jpeg_mime_fails(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=4), "PNG")
        report = _evaluate_bytes(png, declared_mime="image/jpeg")

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_FORMAT_MISMATCH)
        assert issue.evidence["declared_mime"] == "image/jpeg"
        assert issue.evidence["actual_format"] == "PNG"

    def test_jpeg_bytes_with_png_extension_fails(self) -> None:
        jpeg = _encode(_noise_rgb_image((512, 512), seed=5), "JPEG")
        report = _evaluate_bytes(
            jpeg, declared_mime="image/jpeg", declared_extension=".png"
        )

        assert report.decision == DECISION_FAIL
        assert error_codes.QUALITY_TECHNICAL_FORMAT_MISMATCH in {
            i.code for i in report.issues
        }

    def test_consistent_mime_and_extension_pass(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=6), "PNG")
        report = _evaluate_bytes(png)

        assert error_codes.QUALITY_TECHNICAL_FORMAT_MISMATCH not in {
            i.code for i in report.issues
        }
        metric = _metrics(report)["format_match"]
        assert metric.value == 1.0
        assert metric.decision == DECISION_PASS

    def test_undeclared_mime_and_extension_skip_format_check(self) -> None:
        """声明缺失 = 无法对账,不裁决格式(UNKNOWN 不是失败语义,§2.4)。"""
        png = _encode(_noise_rgb_image((512, 512), seed=7), "PNG")
        report = _evaluate_bytes(png, declared_mime=None, declared_extension=None)

        assert error_codes.QUALITY_TECHNICAL_FORMAT_MISMATCH not in {
            i.code for i in report.issues
        }
        metric = _metrics(report)["format_match"]
        assert metric.decision == DECISION_UNKNOWN


# ---------------------------------------------------------------------------
# 尺寸与宽高比
# ---------------------------------------------------------------------------


class TestDimensionsAndAspect:
    def test_below_min_dimensions_fails(self) -> None:
        png = _encode(_noise_rgb_image((128, 256), seed=8), "PNG")
        report = _evaluate_bytes(png)

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_DIMENSIONS_INVALID)
        assert issue.metric == "min_dimension"
        assert issue.value == 128.0
        assert issue.threshold == 256.0

    def test_exact_min_dimensions_pass(self) -> None:
        """恰好 256×256 通过(边界含端点,与旧 checker >= 语义一致)。"""
        png = _encode(_noise_rgb_image((256, 256), seed=9), "PNG")
        report = _evaluate_bytes(png)

        assert error_codes.QUALITY_TECHNICAL_DIMENSIONS_INVALID not in {
            i.code for i in report.issues
        }
        metric = _metrics(report)["min_dimension"]
        assert metric.decision == DECISION_PASS

    def test_aspect_ratio_mismatch_against_contract(self) -> None:
        """1024×576 资产 vs 方图契约(1.0) → 宽高比 issue。"""
        png = _encode(_noise_rgb_image((1024, 576), seed=10), "PNG")
        report = _evaluate_bytes(png, size_contract=_SIZE_CONTRACT_SQUARE)

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_ASPECT_RATIO_MISMATCH)
        assert issue.metric == "aspect_ratio"
        assert issue.value == pytest.approx(1024 / 576, abs=1e-6)
        assert issue.threshold == pytest.approx(1.0, abs=1e-6)
        assert issue.evidence["tolerance"] == pytest.approx(ASPECT_RATIO_TOLERANCE_V1)

    def test_aspect_ratio_within_tolerance_passes(self) -> None:
        """1024×576 vs 契约 (1024,576):相对偏差为 0,必须通过。

        容差边界只钉相对口径:偏差恰好 = 容差 × 期望值 的构造(整数像素
        难精确落在边界)用直接函数参数验证,见
        test_aspect_ratio_tolerance_is_relative。
        """
        png = _encode(_noise_rgb_image((1024, 576), seed=11), "PNG")
        report = _evaluate_bytes(png, size_contract=_SIZE_CONTRACT_WIDE)

        assert error_codes.QUALITY_TECHNICAL_ASPECT_RATIO_MISMATCH not in {
            i.code for i in report.issues
        }
        metric = _metrics(report)["aspect_ratio_match"]
        assert metric.value == 1.0

    def test_no_contract_skips_aspect_check(self) -> None:
        png = _encode(_noise_rgb_image((1024, 576), seed=12), "PNG")
        report = _evaluate_bytes(png, size_contract=None)

        assert error_codes.QUALITY_TECHNICAL_ASPECT_RATIO_MISMATCH not in {
            i.code for i in report.issues
        }

    def test_non_square_image_uses_normalized_dimensions(self) -> None:
        """非方图按转置后(规范化)尺寸评估:1024×576 宽图契约下通过。"""
        png = _encode(_noise_rgb_image((1024, 576), seed=13), "PNG")
        report = _evaluate_bytes(png, size_contract=_SIZE_CONTRACT_WIDE)

        assert report.decision == DECISION_PASS
        width = _metrics(report)["image_width"].value
        height = _metrics(report)["image_height"].value
        assert (width, height) == (1024.0, 576.0)


# ---------------------------------------------------------------------------
# content hash
# ---------------------------------------------------------------------------


class TestContentHash:
    def test_matching_hash_passes(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=14), "PNG")
        report = _evaluate_bytes(png, expected_content_hash=_sha256(png))

        metric = _metrics(report)["content_hash_match"]
        assert metric.value == 1.0
        assert metric.decision == DECISION_PASS
        assert error_codes.QUALITY_TECHNICAL_HASH_MISMATCH not in {
            i.code for i in report.issues
        }

    def test_mismatched_hash_fails(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=15), "PNG")
        report = _evaluate_bytes(png, expected_content_hash=_sha256(b"tampered"))

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_HASH_MISMATCH)
        assert issue.severity == SEVERITY_ERROR
        # evidence 允许携带 hash 值(hash 不是 URL,不受明文纪律约束)。
        assert issue.evidence["actual_content_hash"] == _sha256(png)

    def test_missing_expected_hash_is_unknown_not_fail(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=16), "PNG")
        report = _evaluate_bytes(png, expected_content_hash=None)

        metric = _metrics(report)["content_hash_match"]
        assert metric.decision == DECISION_UNKNOWN
        assert error_codes.QUALITY_TECHNICAL_HASH_MISMATCH not in {
            i.code for i in report.issues
        }

    def test_asset_content_hash_enters_input_block(self) -> None:
        """报告 input.asset_content_hash = 实际字节 SHA-256(§5.3 输入分量)。"""
        png = _encode(_noise_rgb_image((512, 512), seed=17), "PNG")
        report = _evaluate_bytes(png, expected_content_hash=_sha256(png))

        assert report.input_hashes["asset_content_hash"] == _sha256(png)
        assert set(report.input_hashes) <= set(INPUT_HASH_FIELDS)


# ---------------------------------------------------------------------------
# 空白/纯色(阈值只取冻结快照,与旧 checker 同一统计实现)
# ---------------------------------------------------------------------------


class TestBlankAndSolid:
    def test_solid_color_fails(self) -> None:
        png = _encode(Image.new("RGB", (512, 512), (240, 240, 240)), "PNG")
        report = _evaluate_bytes(png)

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_BLANK)
        assert issue.metric == "blank_score"
        assert issue.evidence["blank_min_variance"] == pytest.approx(16.0)
        assert issue.evidence["blank_max_single_color_ratio"] == pytest.approx(0.92)

    def test_low_variance_noise_below_threshold_fails(self) -> None:
        """窄幅噪声(值域 ±2,方差 < 16)按空白拦截——与旧 checker 同语义。"""
        rng = random.Random(18)
        base = 128
        image = Image.new("L", (512, 512))
        image.putdata([base + rng.randrange(-2, 3) for _ in range(512 * 512)])
        png = _encode(image.convert("RGB"), "PNG")

        report = _evaluate_bytes(png)

        assert error_codes.QUALITY_TECHNICAL_BLANK in {i.code for i in report.issues}

    def test_textured_image_passes(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=19), "PNG")
        report = _evaluate_bytes(png)

        assert error_codes.QUALITY_TECHNICAL_BLANK not in {i.code for i in report.issues}
        metrics = _metrics(report)
        assert metrics["grayscale_variance"].value >= 16.0
        assert metrics["grayscale_variance"].decision == DECISION_PASS
        assert metrics["grayscale_variance"].threshold == pytest.approx(16.0)
        assert metrics["single_color_ratio"].threshold == pytest.approx(0.92)

    def test_blank_thresholds_come_from_snapshot_not_code(self) -> None:
        """放宽快照阈值后同一张纯色图仍因 single_color_ratio 触发,
        而阈值本身必须如实来自传入快照(非模块常量)。"""
        png = _encode(Image.new("RGB", (512, 512), (10, 200, 30)), "PNG")
        relaxed = dict(FROZEN_QUALITY_SNAPSHOT, blank_max_single_color_ratio=0.5)
        report = _evaluate_bytes(png, quality_config=relaxed)

        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_BLANK)
        assert issue.evidence["blank_max_single_color_ratio"] == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# 对象路径与签名 URL
# ---------------------------------------------------------------------------


class TestObjectPathAndUrl:
    def test_missing_object_path_fails(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=20), "PNG")
        report = _evaluate_bytes(png, object_path=None)

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_OBJECT_MISSING)
        assert issue.severity == SEVERITY_ERROR

    def test_empty_object_path_fails(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=21), "PNG")
        report = _evaluate_bytes(png, object_path="")

        assert error_codes.QUALITY_TECHNICAL_OBJECT_MISSING in {
            i.code for i in report.issues
        }

    def test_signed_url_never_enters_report_plaintext(self) -> None:
        """§6.2:签名 URL 仅作访问验证——序列化报告全文不得含 URL 任一子串。"""
        png = _encode(_noise_rgb_image((512, 512), seed=22), "PNG")
        signed_url = (
            "https://oss-cn-shanghai.aliyuncs.com/renders/job-9/scene-9.png"
            "?OSSAccessKeyId=AKIDEXAMPLE&Expires=1893456000&Signature=SECRET%2Ftoken"
        )
        report = _evaluate_bytes(
            png,
            expected_content_hash=_sha256(png),
            object_path="renders/job-9/scene-9.png",
            access_url=signed_url,
        )

        serialized = json.dumps(
            canonical_report_document(report), ensure_ascii=False, sort_keys=True
        )
        # 连 message(不进 canonical)一起扫:报告 dataclass 全字段。
        full_dump = serialized + json.dumps(
            [i.message or "" for i in report.issues], ensure_ascii=False
        )
        for fragment in (signed_url, "SECRET", "Signature", "OSSAccessKeyId", "Expires"):
            assert fragment not in full_dump

    def test_unreachable_access_url_fails_without_url_echo(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=23), "PNG")
        report = _evaluate_bytes(png, access_url="signed://internal-object-ref")

        assert report.decision == DECISION_FAIL
        issue = _issue_by_code(report, error_codes.QUALITY_TECHNICAL_OBJECT_MISSING)
        assert issue.evidence["url_accessible"] is False
        assert "signed://internal-object-ref" not in json.dumps(
            canonical_report_document(report), ensure_ascii=False
        )

    def test_object_metrics_recorded(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=24), "PNG")
        report = _evaluate_bytes(
            png,
            object_path="renders/a.png",
            access_url="https://cdn.example.com/renders/a.png?sig=x",
        )

        metrics = _metrics(report)
        assert metrics["object_present"].value == 1.0
        assert metrics["object_present"].decision == DECISION_PASS
        assert metrics["url_accessible"].value == 1.0


# ---------------------------------------------------------------------------
# 规范化策略 v1:EXIF / alpha / ICC / 非方图
# ---------------------------------------------------------------------------


class TestNormalizationPolicyV1:
    def test_policy_is_versioned_and_documented(self) -> None:
        assert Q1_NORMALIZATION_POLICY_V1["version"] == "q1-normalization-v1"
        assert Q1_NORMALIZATION_POLICY_V1["exif_orientation"] == "transpose_before_pixel_checks"
        assert Q1_NORMALIZATION_POLICY_V1["icc_profile"] == "discard_convert_srgb"
        assert Q1_NORMALIZATION_POLICY_V1["alpha"] == "composite_on_opaque"
        assert Q1_NORMALIZATION_POLICY_V1["abnormal_crop"] == "not_detected_q2_border_rule"

    def test_exif_rotated_jpeg_uses_transposed_dimensions(self) -> None:
        """物理 600×400 + Orientation=6 → 规范化后按 400×600 评估。

        若不转置,400 高的物理图在 600 宽契约下会给出相反的宽高比结论;
        本夹具钉住「像素检查看到转置后图像」。
        """
        jpeg = _exif_rotated_jpeg_bytes(size=(600, 400), orientation=6)
        report = _evaluate_bytes(
            jpeg,
            declared_mime="image/jpeg",
            declared_extension=".jpg",
            size_contract=SizeContract(
                logical_viewport=(720, 1280),
                provider_input=(720, 1280),
                requested_output=(400, 600),
                resize_policy_version="resize-policy-v1",
            ),
        )

        metrics = _metrics(report)
        assert metrics["exif_orientation_applied"].value == 1.0
        assert (metrics["image_width"].value, metrics["image_height"].value) == (
            400.0,
            600.0,
        )
        assert error_codes.QUALITY_TECHNICAL_ASPECT_RATIO_MISMATCH not in {
            i.code for i in report.issues
        }

    def test_exif_rotation_applied_before_blank_check(self) -> None:
        """EXIF 旋转影响像素检查输入:转置后图与手工 exif_transpose 一致。"""
        jpeg = _exif_rotated_jpeg_bytes(size=(600, 400), orientation=6)
        report = _evaluate_bytes(jpeg, declared_mime="image/jpeg")

        with Image.open(io.BytesIO(jpeg)) as raw:
            expected_histogram = (
                ImageOps.exif_transpose(raw).convert("L").histogram()
            )
        total = sum(expected_histogram)
        expected_ratio = max(expected_histogram) / total
        metric = _metrics(report)["single_color_ratio"]
        assert metric.value == pytest.approx(expected_ratio, abs=1e-6)

    def test_rgba_png_handled_per_policy(self) -> None:
        """RGBA 输入按策略展平评估:尺寸/解码正常,模式进 metrics 证据。"""
        image = _noise_rgb_image((512, 512), seed=25).convert("RGBA")
        png = _encode(image, "PNG")
        report = _evaluate_bytes(png)

        assert report.decision == DECISION_PASS
        metrics = _metrics(report)
        assert metrics["source_had_alpha"].value == 1.0

    @pytest.mark.parametrize("mode", ["RGBA", "LA", "P"])
    def test_alpha_modes_flattened_per_policy(self, mode: str) -> None:
        """M3:LA / P+transparency 与 RGBA 同样钉住 alpha 展平语义。

        半透明像素经 convert("L") 展平(与旧 checker 对同源图像的行为
        完全相同);source_had_alpha 如实记录,解码/尺寸/裁决不受影响。
        """
        base = _noise_rgb_image((512, 512), seed=27)
        if mode == "P":
            image = base.convert("RGBA").convert(
                "P", palette=Image.Palette.ADAPTIVE, colors=64
            )
            image.info["transparency"] = 0  # 调色板索引 0 标记为透明
        elif mode == "LA":
            image = base.convert("LA")
        else:
            image = base.convert("RGBA")
        png = _encode(image, "PNG")

        report = _evaluate_bytes(png)

        assert report.decision == DECISION_PASS
        assert _metrics(report)["source_had_alpha"].value == 1.0

    def test_opaque_mode_has_no_alpha(self) -> None:
        report = _evaluate_bytes(_encode(_noise_rgb_image((512, 512), seed=28), "PNG"))

        assert _metrics(report)["source_had_alpha"].value == 0.0

    def test_exif_180_rotation_detected_by_tag_not_size(self) -> None:
        """180°(Orientation=3)不改变尺寸:exif_applied 必须按标签值判定。

        尺寸比较法(转置前后 size 不等)会漏报 180°/镜像类方向——评审发现
        的 latent 缺陷,本夹具钉住修复后的口径。
        """
        jpeg = _exif_rotated_jpeg_bytes(size=(512, 512), orientation=3)
        report = _evaluate_bytes(jpeg, declared_mime="image/jpeg")

        metrics = _metrics(report)
        assert metrics["exif_orientation_applied"].value == 1.0
        # 尺寸不变但像素已旋转:直方图与手工 exif_transpose 一致。
        with Image.open(io.BytesIO(jpeg)) as raw:
            expected = ImageOps.exif_transpose(raw).convert("L").histogram()
        assert _metrics(report)["single_color_ratio"].value == pytest.approx(
            max(expected) / sum(expected), abs=1e-6
        )

    def test_no_exif_rotation_leaves_dimensions(self) -> None:
        png = _encode(_noise_rgb_image((512, 384), seed=26), "PNG")
        report = _evaluate_bytes(png)

        metrics = _metrics(report)
        assert metrics["exif_orientation_applied"].value == 0.0
        assert (metrics["image_width"].value, metrics["image_height"].value) == (
            512.0,
            384.0,
        )


# ---------------------------------------------------------------------------
# 兼容适配器:旧 raise 路径 ↔ 新报告路径 无漂移(§6.2 判定标准)
# ---------------------------------------------------------------------------


def _legacy_checker_from_snapshot() -> BasicQualityChecker:
    """与 workers/tasks.py build_quality_checker_from_snapshot 同语义的构造。"""
    return BasicQualityChecker(
        min_width=FROZEN_QUALITY_SNAPSHOT["min_width"],
        min_height=FROZEN_QUALITY_SNAPSHOT["min_height"],
        require_public_url=FROZEN_QUALITY_SNAPSHOT["require_public_url"],
        blank_min_variance=FROZEN_QUALITY_SNAPSHOT["blank_min_variance"],
        blank_max_single_color_ratio=FROZEN_QUALITY_SNAPSHOT[
            "blank_max_single_color_ratio"
        ],
    )


def _corpus() -> dict[str, bytes | None]:
    """无漂移回归固定语料(全部 PIL 生成、种子固定,不依赖外部文件)。

    覆盖旧 hard check 的全部行为面:正常、空字节、缺字节、尺寸不足、
    空白/纯色、低方差噪声、非方正常图、EXIF 旋转、RGBA、截断、非图字节。
    """
    solid = _encode(Image.new("RGB", (512, 512), (240, 240, 240)), "PNG")
    rng = random.Random(101)
    low_variance = Image.new("L", (512, 512))
    low_variance.putdata([128 + rng.randrange(-2, 3) for _ in range(512 * 512)])
    jpeg_full = _encode(_noise_rgb_image((512, 512), seed=102), "JPEG")
    return {
        "ok_square_png": _encode(_noise_rgb_image((512, 512), seed=100), "PNG"),
        "ok_wide_jpeg": jpeg_full,
        "empty_bytes": b"",
        "missing_bytes": None,
        "undersized_png": _encode(_noise_rgb_image((128, 128), seed=103), "PNG"),
        "solid_png": solid,
        "low_variance_png": _encode(low_variance.convert("RGB"), "PNG"),
        "exif_rotated_jpeg": _exif_rotated_jpeg_bytes(size=(600, 400), orientation=6),
        "rgba_png": _encode(_noise_rgb_image((512, 512), seed=104).convert("RGBA"), "PNG"),
        "truncated_jpeg": jpeg_full[: len(jpeg_full) // 3],
        "garbage_bytes": b"\x89garbage-not-image" * 32,
    }


class TestCompatibilityAdapter:
    def test_mapping_table_is_versioned_and_covers_legacy_codes(self) -> None:
        assert CODE_MAPPING_VERSION_V1 == "q1-legacy-mapping-v1"
        # 旧 checker 可能产出的全部 render_result 相关码必须有映射。
        assert LEGACY_TO_Q1_REPORT_CODE_V1["asset_empty"] == (
            error_codes.QUALITY_TECHNICAL_BLANK
        )
        assert LEGACY_TO_Q1_REPORT_CODE_V1["blank_or_solid_image"] == (
            error_codes.QUALITY_TECHNICAL_BLANK
        )
        assert LEGACY_TO_Q1_REPORT_CODE_V1["asset_dimensions_invalid"] == (
            error_codes.QUALITY_TECHNICAL_DIMENSIONS_INVALID
        )
        assert LEGACY_TO_Q1_REPORT_CODE_V1["asset_missing"] == (
            error_codes.QUALITY_TECHNICAL_OBJECT_MISSING
        )
        # 未知旧码必须显式拒绝,不得静默透传(防"helpfully"新增漏映射)。
        with pytest.raises(KeyError):
            map_legacy_issues_to_report_codes(["some_future_code"])

    def test_no_drift_fixed_corpus(self) -> None:
        """§6.2 无漂移判定:同一语料,映射后 code 多重集合相等;旧路径失败
        ⇒ 报告必须 FAIL(新路径的 B1 新增探测允许更严,由交集判据隔离)。"""
        def _result(
            image_bytes: bytes | None, *, mime: str = "image/png", url: str | None = None
        ) -> AiRenderResult:
            # 声明宽高取实际像素(无法解码时回退 512):旧 checker 查声明值、
            # Q1 查实际解码值——两路径必须看到同一事实,多重集合才可比;
            # 声明 ≠ 实际的漂移探测(尺寸对账)是 Q1 新能力,另行单测。
            declared = (512, 512)
            if image_bytes:
                try:
                    with Image.open(io.BytesIO(image_bytes)) as probe:
                        declared = probe.size
                except Exception:  # noqa: BLE001 — 截断/垃圾字节保留回退值
                    pass
            return AiRenderResult(
                image_url=url if url is not None else "https://cdn.example.com/renders/ok.png",
                image_bytes=image_bytes,
                mime_type=mime,
                width=declared[0],
                height=declared[1],
                provider_request_id="corpus",
            )

        checker = _legacy_checker_from_snapshot()
        corpus = _corpus()
        cases = {
            "ok_square_png": _result(corpus["ok_square_png"]),
            # 声明格式与字节一致,隔离 B1 新增的 format 探测(新路径可以更严,
            # 但不许在这个语料上误报——交集判据之外的正交行为单独钉住)。
            "ok_wide_jpeg": _result(corpus["ok_wide_jpeg"], mime="image/jpeg"),
            "empty_bytes": _result(corpus["empty_bytes"]),
            "missing_bytes": _result(corpus["missing_bytes"]),
            "undersized_png": _result(corpus["undersized_png"]),
            "solid_png": _result(corpus["solid_png"]),
            "low_variance_png": _result(corpus["low_variance_png"]),
            "exif_rotated_jpeg": _result(
                corpus["exif_rotated_jpeg"], mime="image/jpeg"
            ),
            "rgba_png": _result(corpus["rgba_png"]),
            "truncated_jpeg": _result(corpus["truncated_jpeg"], mime="image/jpeg"),
            "garbage_bytes": _result(corpus["garbage_bytes"]),
            # 多 issue 复合失败(评审要求覆盖 Counter 多重性):空字节 + 无 URL
            # → 旧 [asset_empty, asset_missing];新 blank + object_missing。
            "empty_bytes_no_url": _result(b"", url=""),
            # 低方差 + 尺寸不足:旧 [dimensions, blank] 两码同发。
            "undersized_low_variance": _result(
                _encode(
                    Image.new("L", (128, 128), 128).convert("RGB"), "PNG"
                )
            ),
        }
        for name, result in cases.items():
            legacy_codes: list[str] = []
            legacy_passed = True
            try:
                checker.check_render_result(scene_id=f"scene-{name}", result=result)
            except QualityCheckError as error:
                legacy_passed = False
                legacy_codes = [issue.code for issue in error.issues]

            report = evaluate_q1_technical_for_render_result(
                result,
                quality_config=FROZEN_QUALITY_SNAPSHOT,
            )
            mapped_legacy = map_legacy_issues_to_report_codes(legacy_codes)
            mapped_report = [
                issue.code
                for issue in report.issues
                if issue.code in set(LEGACY_TO_Q1_REPORT_CODE_V1.values())
                and issue.severity == SEVERITY_ERROR
            ]

            assert legacy_outcome_consistent_with_report(
                legacy_passed=legacy_passed, report=report
            ), (
                f"{name}: 旧路径 passed={legacy_passed}, "
                f"新报告 decision={report.decision}"
            )
            assert Counter(mapped_legacy) == Counter(mapped_report), (
                f"{name}: 旧 {sorted(mapped_legacy)} != 新 {sorted(mapped_report)}"
            )

    def test_wireframe_stays_out_of_q1_scope(self) -> None:
        """线框泄漏归 Q2(§6.2):Q1 报告对线框语料不得产生线框 issue code。"""
        wireframe_png = _wireframe_like_png_bytes()
        assert looks_like_wireframe_leak(wireframe_png)  # 语料自检:旧启发式确实命中

        report = _evaluate_bytes(wireframe_png)

        assert not [
            issue
            for issue in report.issues
            if "wireframe" in issue.code
        ]
        # 旧 pipeline hard check 语义未动:启发式函数行为本任务不改(见
        # tests/domains/test_wireframe_leak.py 的既有钉住测试)。


# ---------------------------------------------------------------------------
# 确定性与 canonical hash
# ---------------------------------------------------------------------------


class TestDeterminism:
    def test_same_input_same_report_hash(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=30), "PNG")
        report_a = _evaluate_bytes(png, expected_content_hash=_sha256(png))
        report_b = _evaluate_bytes(png, expected_content_hash=_sha256(png))

        assert compute_report_hash(report_a) == compute_report_hash(report_b)

    def test_threshold_change_changes_hash(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=31), "PNG")
        base = _evaluate_bytes(png)
        shifted = _evaluate_bytes(
            png, quality_config=dict(FROZEN_QUALITY_SNAPSHOT, blank_min_variance=20.0)
        )

        assert compute_report_hash(base) != compute_report_hash(shifted)

    def test_byte_change_changes_hash(self) -> None:
        png_a = _encode(_noise_rgb_image((512, 512), seed=32), "PNG")
        png_b = _encode(_noise_rgb_image((512, 512), seed=33), "PNG")

        assert compute_report_hash(_evaluate_bytes(png_a)) != compute_report_hash(
            _evaluate_bytes(png_b)
        )

    def test_report_carries_quality_config_hash(self) -> None:
        png = _encode(_noise_rgb_image((512, 512), seed=34), "PNG")
        report = _evaluate_bytes(png)

        assert report.input_hashes["quality_config_hash"]
        other = _evaluate_bytes(
            png, quality_config=dict(FROZEN_QUALITY_SNAPSHOT, min_width=512)
        )
        assert (
            report.input_hashes["quality_config_hash"]
            != other.input_hashes["quality_config_hash"]
        )

    def test_rule_version_pinned(self) -> None:
        assert RULE_VERSION_Q1_TECHNICAL == "q1-technical-v1"


# ---------------------------------------------------------------------------
# 系统兜底与纯函数边界
# ---------------------------------------------------------------------------


class TestSystemFallbackAndPurity:
    def test_zero_total_histogram_is_unknown_not_crash(self) -> None:
        """零像素等异常统计 → quality_system_report_failed + decision=UNKNOWN。"""
        png = _encode(_noise_rgb_image((512, 512), seed=35), "PNG")
        report = evaluate_q1_technical(
            image_bytes=png,
            declared_mime="image/png",
            declared_extension=".png",
            expected_content_hash=None,
            object_path="renders/x.png",
            access_url=None,
            size_contract=None,
            quality_config=FROZEN_QUALITY_SNAPSHOT,
            _blank_stats_override=lambda _image: (0, 0.0, 0.0),
        )

        assert report.decision == DECISION_UNKNOWN
        issue = _issue_by_code(report, error_codes.QUALITY_SYSTEM_REPORT_FAILED)
        assert issue.severity == SEVERITY_WARNING
        assert issue.decision == DECISION_UNKNOWN

    def test_purity_no_orm_writes(self) -> None:
        """评测不 add/commit/flush、不修改传入 ORM 对象(§2.2 纯函数边界)。"""
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        session_factory = sessionmaker(bind=engine)
        session: Session = session_factory()
        touched: list[str] = []

        @event.listens_for(session, "before_flush")
        def _forbid_flush(_session, _flush_context, _instances) -> None:  # noqa: ANN001
            touched.append("flush")
            raise AssertionError("Q1 评测不得触发 flush")

        asset = db_models.RenderAsset(
            id="asset-1",
            render_scene_id="scene-1",
            image_url="https://cdn.example.com/renders/asset-1.png?sig=secret",
            width=512,
            height=512,
            status="selected",
            object_path="renders/asset-1.png",
            content_hash=None,
            mime_type="image/png",
        )
        png = _encode(_noise_rgb_image((512, 512), seed=36), "PNG")
        asset.content_hash = _sha256(png)
        before = {
            column.name: getattr(asset, column.name)
            for column in db_models.RenderAsset.__table__.columns
        }

        report = evaluate_q1_technical(
            image_bytes=png,
            declared_mime=asset.mime_type,
            declared_extension=".png",
            expected_content_hash=asset.content_hash,
            object_path=asset.object_path,
            access_url=asset.image_url,
            size_contract=_SIZE_CONTRACT_SQUARE,
            quality_config=FROZEN_QUALITY_SNAPSHOT,
        )

        after = {
            column.name: getattr(asset, column.name)
            for column in db_models.RenderAsset.__table__.columns
        }
        assert touched == []
        assert before == after
        assert report.decision == DECISION_PASS
        session.close()

    def test_snapshot_version_drift_warns_not_fails(self) -> None:
        """非 quality-v1 快照:warning 留痕,不翻转裁决(口径漂移 ≠ 资产缺陷)。"""
        png = _encode(_noise_rgb_image((512, 512), seed=37), "PNG")
        report = _evaluate_bytes(
            png,
            quality_config=dict(FROZEN_QUALITY_SNAPSHOT, config_version="quality-v0"),
        )

        drift = [
            i
            for i in report.issues
            if i.code == error_codes.QUALITY_INPUT_SCHEMA_VERSION_DRIFT
        ]
        assert len(drift) == 1
        assert drift[0].severity == SEVERITY_WARNING
        assert drift[0].decision == DECISION_PASS
        assert report.decision == DECISION_PASS
