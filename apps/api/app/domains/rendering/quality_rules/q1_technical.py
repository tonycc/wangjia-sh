"""Q1 技术质量规则与 BasicQualityChecker 兼容适配器(阶段 B1 / Task B1.4,
设计 §6.2、§5.2/§5.3)。

Q1 只回答「产物文件本身是否完好且与留痕一致」:字节存在、完整可解码、
声明 MIME/扩展名与真实格式一致、宽高/宽高比符合尺寸契约、content hash
与字节一致、非空非纯色、对象路径存在、签名 URL 可访问。它不解码语义
(空间/家具/线框归 Q2/Q3),也不重复 Q0 的跨记录对账。

与旧 hard check 的关系(§6.2 无漂移判定标准):
- 旧 ``BasicQualityChecker`` 的公开行为**逐字节保持**——pipeline 硬闸继续
  调它,产出旧码(asset_empty/blank_or_solid_image/...);直方图统计核只有
  一份实现(``quality._histogram_core_stats``),旧 checker 的字节路径与本
  模块的内存图像路径都经 convert("L") 后调用它,阈值语义漂移无处可藏;
- 本报告路径使用新码 ``quality_technical_*``(error_codes,计划 §4.3)。
  新旧码语义对应关系版本化冻结在 ``LEGACY_TO_Q1_REPORT_CODE_V1``;
- 无漂移 = 同一固定语料上,旧路径 raise/不raise 与新报告 FAIL/PASS 一致,
  且映射后 issues[].code 多重集合相等;message 与 issue 顺序不参与兼容
  契约(§6.2)。适配器因此放在本模块而非独立文件:映射表与产出这些码的
  规则是同一版本单元,任何一边演进都必须过同一个 RULE_VERSION 评审。

语义对齐决策(旧路径只有单字节路径 check_render_result 参与逐语料回归):
- 旧 checker 不转置 EXIF;Q1 按 ``Q1_NORMALIZATION_POLICY_V1`` 在像素检查
  前转置。为使两路径可比,适配入口 ``evaluate_q1_technical_for_render_result``
  在调共享统计前先对输入字节做同策略规范化——于是两路径对同一输入喂给
  同一统计实现的字节完全相同,无漂移证明才是构造性而非近似的;
- 空字节:旧码 asset_empty,新码 quality_technical_blank(空字节是「非空
  图」规则的最强违反,且 blank 判定本身不可能执行);
- 不可解码:旧路径对空字节以外的坏字节不产出码(维度声明值可能通过),
  新路径产出 quality_technical_decode_failed——这是 B1 新增的探测能力,
  映射多重集合自然只覆盖两侧都有的码,decode_failed 留在报告里;
- 字节缺失但对象路径在(P1-6):新码 quality_technical_bytes_unavailable
  (FAIL)。旧 checker 无对应形参组合——check_render_result 的
  asset_missing 要求字节与 URL 同时缺失(字节 None + URL 在 = 旧路径
  放行,产物以 URL 形式存在,与本入口的"存储对象在"不同义),check_asset
  只有 URL 维度没有字节维度;故本码与 decode_failed 同类,是报告路径
  新增探测,不进映射多重集合;
- 线框泄漏**不属于** Q1(§6.2):本模块绝不产出线框 issue code;pipeline
  层 ``looks_like_wireframe_leak`` 既有 hard check 不移动、不放宽,由
  tests/domains/test_wireframe_leak.py 与本模块的无漂移语料共同钉住。

签名 URL 纪律(§6.2):URL 只用于访问验证(http/https + netloc)。报告
明文(issues/metrics/evidence/canonical 文档/message)永不出现 URL 字符
串——evidence 只落 scheme/host 是否合规的布尔结论,不落 URL 本身。

规范化策略 v1(``Q1_NORMALIZATION_POLICY_V1``,刻意小而确定):
- EXIF orientation:像素检查(尺寸/宽高比/直方图)前用 exif_transpose
  转置——看到的图 = 用户看到的图;
- ICC profile:弃用内嵌 profile,按 PIL 解码的 sRGB 像素评估(确定性优先
  于色彩保真;渲染产物本就走 sRGB 交付);
- alpha:convert("L") 时按 PIL 合成语义展平(与旧 checker 同一行为),
  source_had_alpha 记 metrics;
- 异常裁切:v1 不检测,归 Q2 边框规则(不在 Q1 发明第二份启发式)。

纯函数边界(§2.2):不 import Session、不持 renderer/storage,不
add/commit/flush,不修改传入 ORM 对象;输入全部是物化值(bytes/字符串/
冻结快照 dict)。确定性:同 bytes + 同快照 → 同 report_hash。
"""

import hashlib
import io
from typing import Any, NamedTuple
from urllib.parse import urlparse

from app.domains.rendering import error_codes
from app.domains.rendering.config_freeze import QUALITY_CONFIG_V1
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    DECISION_UNKNOWN,
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    QualityIssueV1,
    QualityMetricV1,
    QualityReportV1,
    canonical_json_sha256,
)
from app.domains.rendering.size_contract import SizeContract
from app.integrations.ai_render.base import AiRenderResult

RULE_VERSION_Q1_TECHNICAL = "q1-technical-v1"

#: 全链唯一 canonical JSON SHA-256 helper(B1.6 装配收敛):模块内别名保留,
#: 语义由 quality_report.canonical_json_sha256 单点冻结(UTF-8 原文)。
_canonical_json_sha256 = canonical_json_sha256

#: 宽高比相对容差(v1):|actual/expected - 1| <= 2% 判一致。2% 容纳供应商
#: 按 16 对齐重采样后的像素级偏差(resize-policy-v1);收紧/放宽即升版本。
ASPECT_RATIO_TOLERANCE_V1 = 0.02

#: 规范化策略 v1(冻结;任何一条语义变化都必须升版本并更新夹具)。
Q1_NORMALIZATION_POLICY_V1: dict[str, str] = {
    "version": "q1-normalization-v1",
    "exif_orientation": "transpose_before_pixel_checks",
    "icc_profile": "discard_convert_srgb",
    "alpha": "composite_on_opaque",
    "abnormal_crop": "not_detected_q2_border_rule",
}

# ---------------------------------------------------------------------------
# 兼容适配器(§6.2):旧 raise 路径码 → 新报告码,版本化单点维护。
# 只覆盖 BasicQualityChecker.check_render_result 可产出的码;check_asset/
# check_job 的 URL/scene 级码(asset_url_missing/scene_asset_missing)属
# 对象/场景存在性对账,语义由 quality_technical_object_missing 与 Q0 承接,
# 不进入本多重集合(旧硬闸行为本身一行未动)。
# ---------------------------------------------------------------------------
CODE_MAPPING_VERSION_V1 = "q1-legacy-mapping-v1"

LEGACY_TO_Q1_REPORT_CODE_V1: dict[str, str] = {
    "asset_empty": error_codes.QUALITY_TECHNICAL_BLANK,
    "blank_or_solid_image": error_codes.QUALITY_TECHNICAL_BLANK,
    "asset_dimensions_invalid": error_codes.QUALITY_TECHNICAL_DIMENSIONS_INVALID,
    "asset_missing": error_codes.QUALITY_TECHNICAL_OBJECT_MISSING,
}

#: MIME(小写)→ PIL format。声明侧只允许这三种交付格式;其余声明即不匹配。
_MIME_TO_FORMAT: dict[str, str] = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/webp": "WEBP",
}
_EXTENSION_TO_FORMAT: dict[str, str] = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
}


def evaluate_q1_technical(
    *,
    image_bytes: bytes | None,
    declared_mime: str | None,
    declared_extension: str | None,
    expected_content_hash: str | None,
    object_path: str | None,
    access_url: str | None,
    size_contract: SizeContract | None,
    quality_config: dict[str, Any],
    _blank_stats_override: Any = None,
) -> QualityReportV1:
    """对单份渲染产物评估 Q1 技术质量,产出确定性报告(纯函数)。

    输入全部物化:字节、声明 MIME/扩展名、留痕 content hash、对象路径、
    签名 URL(仅访问验证)、尺寸契约、冻结质量快照
    (``config_freeze.build_quality_config_snapshot`` 同形)。阈值只读快照,
    无 code 级回退默认——快照缺键即 KeyError,属装配 bug 而非评测结论。

    ``_blank_stats_override`` 仅测试用:注入替代空白统计输出(覆盖零像素
    等真实字节无法构造的引擎兜底分支),生产调用方不得传。
    """
    issues: list[QualityIssueV1] = []
    metrics: list[QualityMetricV1] = []

    # --- 快照版本漂移:warning 留痕,不翻转裁决(口径漂移 ≠ 资产缺陷) -----
    config_version = quality_config.get("config_version")
    if config_version != QUALITY_CONFIG_V1:
        issues.append(
            QualityIssueV1(
                code=error_codes.QUALITY_INPUT_SCHEMA_VERSION_DRIFT,
                severity=SEVERITY_WARNING,
                decision=DECISION_PASS,
                evidence={
                    "field": "quality_config_version",
                    "expected": QUALITY_CONFIG_V1,
                    "actual": str(config_version),
                },
                message=f"质量配置版本漂移: {config_version!r} != {QUALITY_CONFIG_V1!r}",
            )
        )

    # --- 字节存在与对象路径存在 -------------------------------------------
    # 三态(与旧 checker 的 issue 面一一对应,无漂移适配的语义基础):
    # - bytes==b""(有字节、长度 0)→ blank code(旧 asset_empty 的映射码);
    # - bytes is None 且对象路径也缺 → object_missing(旧 asset_missing);
    # - bytes is None 但对象路径在 → bytes_unavailable(P1-6):产物落库
    #   却读不到字节,属技术破损,必须 FAIL——此前只记 bytes_present=0 的
    #   metric 级 FAIL,而 metric 不参与 _assemble 裁决,曾整体误判 PASS。
    #   旧 checker 无对应组合:check_render_result 的 asset_missing 要求
    #   字节与 URL 同时缺失(字节 None + URL 在 = 旧路径放行,产物以 URL
    #   形式存在);check_asset 只有 URL 维度没有字节维度。故本码无旧映射
    #   可入,LEGACY_TO_Q1_REPORT_CODE_V1 多重集合保持不变;像素级检查
    #   无从执行仍不级联(缺失事实由本条 error issue 表达)。
    bytes_supplied = image_bytes is not None and len(image_bytes) > 0
    object_present = bool(object_path and object_path.strip())
    if not bytes_supplied and not object_present:
        # 字节与对象路径同时缺失:产物不存在(旧 asset_missing 语义)。
        issues.append(
            _error(
                error_codes.QUALITY_TECHNICAL_OBJECT_MISSING,
                evidence={"bytes_present": False, "object_path_present": False},
                message="产物字节与对象路径同时缺失",
            )
        )
    elif not object_present:
        issues.append(
            _error(
                error_codes.QUALITY_TECHNICAL_OBJECT_MISSING,
                evidence={
                    "bytes_present": bytes_supplied,
                    "object_path_present": False,
                },
                message="渲染产物对象路径缺失",
            )
        )
    elif not bytes_supplied and image_bytes is None:
        # 对象路径在但字节为 None(存储读取失败/对象已清理):产物存在而
        # 无法核验——资产质量结论 FAIL(worker 侧 QUALITY_SYSTEM_ASSET_BYTES_
        # UNAVAILABLE 日志码记同一事件的系统侧,不重复进报告)。
        issues.append(
            _error(
                error_codes.QUALITY_TECHNICAL_BYTES_UNAVAILABLE,
                evidence={"bytes_present": False, "object_path_present": True},
                message="产物对象路径在但字节不可用(存储读取失败或对象已清理)",
            )
        )
    metrics.append(
        QualityMetricV1(
            name="object_present",
            value=1.0 if object_present else 0.0,
            decision=DECISION_PASS if object_present else DECISION_FAIL,
        )
    )

    # --- 签名 URL:仅访问验证,结论布尔化,URL 本身不进报告明文(§6.2) -----
    if access_url is not None:
        accessible = _is_accessible_url(access_url)
        if not accessible:
            issues.append(
                _error(
                    error_codes.QUALITY_TECHNICAL_OBJECT_MISSING,
                    # 只落结论,不落 URL;字符串比较测试钉住无明文。
                    evidence={"url_accessible": False},
                    message="产物访问 URL 不可达(非 http/https 或缺 host)",
                )
            )
        metrics.append(
            QualityMetricV1(
                name="url_accessible",
                value=1.0 if accessible else 0.0,
                decision=DECISION_PASS if accessible else DECISION_FAIL,
            )
        )

    if not bytes_supplied:
        if image_bytes is not None:
            # 空字节(b""):blank code 承接旧 asset_empty 映射(空字节 =
            # 非空图规则的最强违反,blank 判定本身不可能执行)。
            issues.append(
                _error(
                    error_codes.QUALITY_TECHNICAL_BLANK,
                    evidence={"byte_length": 0},
                    message="渲染产物为空字节",
                )
            )
        metrics.append(
            QualityMetricV1(name="bytes_present", value=0.0, decision=DECISION_FAIL)
        )
        return _assemble(
            issues=issues,
            metrics=metrics,
            quality_config=quality_config,
            asset_content_hash=None,
        )
    metrics.append(
        QualityMetricV1(name="bytes_present", value=1.0, decision=DECISION_PASS)
    )

    actual_content_hash = hashlib.sha256(image_bytes).hexdigest()

    # --- content hash 对账 -------------------------------------------------
    if expected_content_hash is None:
        metrics.append(
            QualityMetricV1(name="content_hash_match", value=0.0, decision=DECISION_UNKNOWN)
        )
    else:
        hash_match = expected_content_hash == actual_content_hash
        if not hash_match:
            issues.append(
                _error(
                    error_codes.QUALITY_TECHNICAL_HASH_MISMATCH,
                    evidence={
                        "expected_content_hash": expected_content_hash,
                        "actual_content_hash": actual_content_hash,
                    },
                    message="留痕 content hash 与产物字节 SHA-256 不一致",
                )
            )
        metrics.append(
            QualityMetricV1(
                name="content_hash_match",
                value=1.0 if hash_match else 0.0,
                decision=DECISION_PASS if hash_match else DECISION_FAIL,
            )
        )

    # --- 完整解码(规范化策略 v1 在此生效:EXIF 转置/ICC 弃用/alpha 展平) ---
    normalized = _decode_and_normalize(image_bytes)
    if normalized is None:
        issues.append(
            _error(
                error_codes.QUALITY_TECHNICAL_DECODE_FAILED,
                evidence={"byte_length": len(image_bytes)},
                message="渲染产物不可完整解码(截断/损坏/非图片字节)",
            )
        )
        metrics.append(
            QualityMetricV1(name="decode_ok", value=0.0, decision=DECISION_FAIL)
        )
        # 解码失败的图不再级联尺寸/宽高比/格式/空白判定(结论无像素基准)。
        return _assemble(
            issues=issues,
            metrics=metrics,
            quality_config=quality_config,
            asset_content_hash=actual_content_hash,
        )
    metrics.append(
        QualityMetricV1(name="decode_ok", value=1.0, decision=DECISION_PASS)
    )
    image = normalized.image
    width, height = image.size
    metrics.extend(
        [
            QualityMetricV1(name="image_width", value=float(width)),
            QualityMetricV1(name="image_height", value=float(height)),
            QualityMetricV1(
                name="exif_orientation_applied",
                value=1.0 if normalized.exif_orientation_applied else 0.0,
            ),
            QualityMetricV1(
                name="source_had_alpha", value=1.0 if normalized.had_alpha else 0.0
            ),
        ]
    )

    # --- 格式一致性:声明 MIME/扩展名 vs 实际 ------------------------------
    format_issue = _format_consistency_issue(
        declared_mime=declared_mime,
        declared_extension=declared_extension,
        actual_format=normalized.actual_format,
    )
    if format_issue is not None:
        issues.append(format_issue)
    has_recognized_declaration = any(
        (raw or "").strip().lower() in table
        for raw, table in (
            (declared_mime, _MIME_TO_FORMAT),
            (declared_extension, _EXTENSION_TO_FORMAT),
        )
    )
    if not has_recognized_declaration:
        metrics.append(
            QualityMetricV1(name="format_match", value=0.0, decision=DECISION_UNKNOWN)
        )
    else:
        metrics.append(
            QualityMetricV1(
                name="format_match",
                value=0.0 if format_issue is not None else 1.0,
                decision=DECISION_FAIL if format_issue is not None else DECISION_PASS,
            )
        )

    # --- 最小宽高(阈值取冻结快照,边界含端点,与旧 checker >= 一致) --------
    min_width = int(quality_config["min_width"])
    min_height = int(quality_config["min_height"])
    min_dimension = min(width, height)
    min_required = min(min_width, min_height)
    dimensions_ok = width >= min_width and height >= min_height
    if not dimensions_ok:
        issues.append(
            _error(
                error_codes.QUALITY_TECHNICAL_DIMENSIONS_INVALID,
                metric="min_dimension",
                value=float(min_dimension),
                threshold=float(min_required),
                evidence={
                    "width": width,
                    "height": height,
                    "min_width": min_width,
                    "min_height": min_height,
                },
                message=(
                    f"渲染产物尺寸 {width}x{height} 低于最小要求 "
                    f"{min_width}x{min_height}"
                ),
            )
        )
    metrics.append(
        QualityMetricV1(
            name="min_dimension",
            value=float(min_dimension),
            decision=DECISION_PASS if dimensions_ok else DECISION_FAIL,
            threshold=float(min_required),
        )
    )

    # --- 宽高比 vs 尺寸契约(相对容差,版本化) ------------------------------
    if size_contract is not None and height > 0:
        expected_aspect = size_contract.aspect_ratio
        actual_aspect = width / height
        deviation = abs(actual_aspect / expected_aspect - 1.0)
        aspect_ok = deviation <= ASPECT_RATIO_TOLERANCE_V1
        if not aspect_ok:
            issues.append(
                _error(
                    error_codes.QUALITY_TECHNICAL_ASPECT_RATIO_MISMATCH,
                    metric="aspect_ratio",
                    value=actual_aspect,
                    threshold=expected_aspect,
                    evidence={
                        "width": width,
                        "height": height,
                        "expected_aspect": expected_aspect,
                        "relative_deviation": deviation,
                        "tolerance": ASPECT_RATIO_TOLERANCE_V1,
                    },
                    message=(
                        f"渲染产物宽高比 {actual_aspect:.4f} 偏离尺寸契约 "
                        f"{expected_aspect:.4f}(相对偏差 {deviation:.4f} > "
                        f"{ASPECT_RATIO_TOLERANCE_V1})"
                    ),
                )
            )
        metrics.append(
            QualityMetricV1(
                name="aspect_ratio_match",
                value=1.0 if aspect_ok else 0.0,
                decision=DECISION_PASS if aspect_ok else DECISION_FAIL,
            )
        )

    # --- 空白/纯色(与旧 checker 同一统计实现;阈值只取冻结快照) ------------
    # 直接对规范化后的内存图像统计(不经过重编码):JPEG 源重编码会把二次
    # 压缩噪声带进直方图,破坏与 exif_transpose 基准的一致性;convert("L")
    # 的 alpha 展平语义与旧 checker 对 RGBA 源的行为完全相同。
    if _blank_stats_override is not None:
        # 测试注入:替代共享统计实现的输出(覆盖零像素等真实字节无法构造
        # 的引擎兜底分支);零 total 即"统计无法计算"。
        total, variance, single_color_ratio = _blank_stats_override(image)
        stats = (total, variance, single_color_ratio) if total > 0 else None
    else:
        stats = _histogram_stats(image)
    if stats is None:
        # 引擎兜底:统计失败(零像素等)不是资产质量结论 → UNKNOWN(§5.3)。
        issues.append(
            QualityIssueV1(
                code=error_codes.QUALITY_SYSTEM_REPORT_FAILED,
                severity=SEVERITY_WARNING,
                decision=DECISION_UNKNOWN,
                evidence={"stage": "blank_stats"},
                message="空白统计无法计算(零像素/异常直方图)",
            )
        )
    else:
        _total, variance, single_color_ratio = stats
        blank_min_variance = float(quality_config["blank_min_variance"])
        blank_max_ratio = float(quality_config["blank_max_single_color_ratio"])
        is_blank = (
            variance < blank_min_variance or single_color_ratio > blank_max_ratio
        )
        metrics.extend(
            [
                QualityMetricV1(
                    name="grayscale_variance",
                    value=variance,
                    decision=DECISION_FAIL if variance < blank_min_variance else DECISION_PASS,
                    threshold=blank_min_variance,
                ),
                QualityMetricV1(
                    name="single_color_ratio",
                    value=single_color_ratio,
                    decision=(
                        DECISION_FAIL
                        if single_color_ratio > blank_max_ratio
                        else DECISION_PASS
                    ),
                    threshold=blank_max_ratio,
                ),
            ]
        )
        if is_blank:
            issues.append(
                _error(
                    error_codes.QUALITY_TECHNICAL_BLANK,
                    metric="blank_score",
                    value=variance,
                    threshold=blank_min_variance,
                    evidence={
                        "grayscale_variance": variance,
                        "single_color_ratio": single_color_ratio,
                        "blank_min_variance": blank_min_variance,
                        "blank_max_single_color_ratio": blank_max_ratio,
                    },
                    message=(
                        "渲染产物疑似空白/纯色 "
                        f"(variance={variance:.1f}, "
                        f"single_color_ratio={single_color_ratio:.3f})"
                    ),
                )
            )

    return _assemble(
        issues=issues,
        metrics=metrics,
        quality_config=quality_config,
        asset_content_hash=actual_content_hash,
    )


def evaluate_q1_technical_for_render_result(
    result: AiRenderResult,
    *,
    quality_config: dict[str, Any],
    size_contract: SizeContract | None = None,
) -> QualityReportV1:
    """兼容适配入口:以 provider 直出结果(AiRenderResult)为输入评估 Q1。

    与旧 ``BasicQualityChecker.check_render_result`` 严格同输入面。为让
    无漂移比较构造性成立,先按 ``Q1_NORMALIZATION_POLICY_V1`` 规范化输入
    字节——于是新旧两路径的直方图统计核看到完全相同的灰度分布;provider 引用
    URL(image_url)在此入口**只**承接旧 asset_missing 语义(字节与 URL
    同时缺失 = 产物不存在),不作访问验证、不进报告明文。
    """
    normalized_bytes = _normalize_source_bytes(result.image_bytes)
    has_url = bool(result.image_url)
    return evaluate_q1_technical(
        image_bytes=normalized_bytes,
        declared_mime=result.mime_type or None,
        declared_extension=None,
        expected_content_hash=None,  # provider 直出无留痕 hash → UNKNOWN,不裁决
        # provider 直出阶段未落存储:无对象路径可言。与旧 asset_missing 同
        # 语义——URL 在 = 产物以 URL 形式存在;字节与 URL 同时缺失才报缺失。
        object_path="provider-inline" if (normalized_bytes is not None or has_url) else None,
        access_url=None,  # provider 引用 URL 不作访问验证(非存储签名 URL)
        size_contract=size_contract,
        quality_config=quality_config,
    )


def map_legacy_issues_to_report_codes(legacy_codes: list[str]) -> list[str]:
    """旧 QualityCheckError.issues[].code → 新报告码(``CODE_MAPPING_VERSION_V1``)。

    未知码显式 KeyError:旧 checker 新增 issue code 而映射表未同步时,
    无漂移测试必须当场失败,而不是静默漏比(§6.2 判定标准的完备性前提)。
    """
    return [LEGACY_TO_Q1_REPORT_CODE_V1[code] for code in legacy_codes]


def legacy_outcome_consistent_with_report(
    *, legacy_passed: bool, report: QualityReportV1
) -> bool:
    """单向兜底断言:旧硬闸拦下的东西,新报告绝不放行(FAIL⇒FAIL)。

    多重集合比较(版本化映射的交集码,§6.2)是语义主证据;本函数只做
    粗粒度单向兜底——报告路径的 B1 新增探测(decode_failed/
    format_mismatch/hash_mismatch/aspect_ratio_mismatch)在旧路径无对应
    行为,允许报告更严,因此只断言两点:旧路径失败 ⇒ 报告必须 FAIL;
    报告 UNKNOWN(引擎兜底,证据不足)与任何硬闸终态都不"兼容"——它
    要求人工介入,不许静默滑过回归。旧路径通过而报告 FAIL 是否等价,
    由多重集合判据决定(映射交集为空即无漂移)。
    """
    if report.decision == DECISION_UNKNOWN:
        return False
    if not legacy_passed:
        return report.decision == DECISION_FAIL
    return True


# ---------------------------------------------------------------------------
# 内部件(全部纯函数;不导出,口径演进随 RULE_VERSION 升版)
# ---------------------------------------------------------------------------

#: EXIF Orientation 标签号(0x0112);1 = 正常,2-8 = 需要翻转/旋转。
_EXIF_ORIENTATION_TAG = 0x0112


class NormalizedImage(NamedTuple):
    """规范化后的解码结果(策略 v1 的产物,字段自文档化)。"""

    image: Any  # PIL.Image.Image,已按 EXIF 转置、完整 load
    actual_format: str | None  # PIL 探测的真实格式(PNG/JPEG/WEBP…)
    exif_orientation_applied: bool  # EXIF 方向标签要求了翻转/旋转(含 180°)
    had_alpha: bool  # 源模式携带 alpha(RGBA/LA/PA/P+transparency)


def _decode_and_normalize(image_bytes: bytes) -> NormalizedImage | None:
    """完整解码并按策略 v1 规范化;失败 → None(decode_failed 由调用方产出)。

    Image.load() 强制完整解码——PIL 惰性解码会把截断错误推迟到像素访问,
    只 open 不 load 会漏判截断文件。EXIF 是否生效按**方向标签值**判定
    (而非转置前后尺寸):180°(tag=3)与镜像类(tag=2/4/5/7)不改变尺寸,
    按尺寸比较会漏报 exif_orientation_applied。
    """
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(image_bytes)) as image:
            actual_format = image.format
            had_alpha = image.mode in ("RGBA", "LA", "PA") or (
                image.mode == "P" and "transparency" in image.info
            )
            orientation = image.getexif().get(_EXIF_ORIENTATION_TAG, 1)
            transposed = ImageOps.exif_transpose(image)
            transposed.load()
    except Exception:  # noqa: BLE001 — 一切解码异常统一归 decode_failed
        return None
    return NormalizedImage(
        image=transposed,
        actual_format=actual_format,
        exif_orientation_applied=orientation != 1,
        had_alpha=had_alpha,
    )


def _normalize_source_bytes(image_bytes: bytes | None) -> bytes | None:
    """对输入字节做策略 v1 规范化(EXIF 转置)后无损重编码(PNG);失败原样返回。

    适配入口专用:让新旧路径对同一输入消费完全相同的统计字节。PNG 无损
    重编码不会扰动直方图;解码失败时原样返回——后续 decode_failed 判定
    不受规范化影响。注意:返回的是规范化后的产物字节,报告 metrics
    (image_width/image_height/直方图)描述的是它而非源字节——这正是策略
    v1「像素检查看到用户视角的图」的语义。
    """
    if not image_bytes:
        return image_bytes
    normalized = _decode_and_normalize(image_bytes)
    if normalized is None:
        return image_bytes
    if not normalized.exif_orientation_applied:
        return image_bytes
    buffer = io.BytesIO()
    save_image = (
        normalized.image
        if normalized.image.mode in ("RGB", "L", "RGBA", "P")
        else normalized.image.convert("RGB")
    )
    save_image.save(buffer, format="PNG")
    return buffer.getvalue()


def _histogram_stats(image: Any) -> tuple[int, float, float] | None:
    """内存图像的灰度直方图统计:convert("L") 后走共享统计核
    ``quality._histogram_core_stats``(与旧 checker 字节路径同一实现)。

    不经过字节重编码:JPEG 源重编码会把二次压缩噪声带进直方图,破坏与
    exif_transpose 基准的一致性;convert("L") 的 alpha 展平语义与旧
    checker 对 RGBA/LA/P+transparency 源的行为完全相同。
    """
    from app.domains.rendering.quality import _histogram_core_stats

    return _histogram_core_stats(image.convert("L").histogram())


def _is_accessible_url(url: str) -> bool:
    """访问验证口径(与旧 _is_public_url 相同):http/https + 非空 host。"""
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _format_consistency_issue(
    *,
    declared_mime: str | None,
    declared_extension: str | None,
    actual_format: str | None,
) -> QualityIssueV1 | None:
    """声明 MIME 与扩展名**各自**都必须与实际格式一致(§6.2「MIME、扩展名
    和真实格式一致」是三项互相印证,不是任一命中即放行)。

    任一可识别声明 ≠ 实际 → mismatch(扩展名蒙对不能为错误 MIME 脱罪);
    不可识别声明(未知 mime/扩展名)不参与判定;全部声明缺失 → None
    (UNKNOWN 语义,§2.4),由 metrics 如实记录。
    """
    if actual_format is None:
        return None
    declared_any = False
    mismatched: list[str] = []
    for field, raw, table in (
        ("declared_mime", declared_mime, _MIME_TO_FORMAT),
        ("declared_extension", declared_extension, _EXTENSION_TO_FORMAT),
    ):
        if not raw:
            continue
        mapped = table.get(raw.strip().lower())
        if mapped is None:
            continue
        declared_any = True
        if mapped != actual_format:
            mismatched.append(field)
    if not declared_any or not mismatched:
        return None
    return _error(
        error_codes.QUALITY_TECHNICAL_FORMAT_MISMATCH,
        evidence={
            "declared_mime": str(declared_mime),
            "declared_extension": str(declared_extension),
            "actual_format": actual_format,
            "mismatched_fields": mismatched,
        },
        message=(
            f"声明格式(mime={declared_mime!r}, ext={declared_extension!r})"
            f"与实际格式 {actual_format} 不一致"
        ),
    )


def _error(
    code: str,
    *,
    evidence: dict[str, Any],
    message: str,
    metric: str | None = None,
    value: float | None = None,
    threshold: float | None = None,
) -> QualityIssueV1:
    return QualityIssueV1(
        code=code,
        severity=SEVERITY_ERROR,
        decision=DECISION_FAIL,
        metric=metric,
        value=value,
        threshold=threshold,
        evidence=evidence,
        message=message,
    )


def _assemble(
    *,
    issues: list[QualityIssueV1],
    metrics: list[QualityMetricV1],
    quality_config: dict[str, Any],
    asset_content_hash: str | None,
) -> QualityReportV1:
    """汇总裁决与报告装配(唯一出口,保证 decision 口径只有一处)。

    任一 error issue → FAIL;含 UNKNOWN issue(证据不足的引擎兜底)且无
    error → UNKNOWN;否则 PASS。metric 级 UNKNOWN(留痕 hash/声明缺失等
    单项证据不足)只如实记录,不参与裁决——§5.3「UNKNOWN 表示证据不足
    而非失败」。Q1 的 input 只有 asset_content_hash 与
    quality_config_hash 两个分量;Q0 的四个输入 hash 由合并报告时带入
    (本报告留空键,合并语义 = 各规则填自己的分量)。
    """
    if any(issue.severity == SEVERITY_ERROR for issue in issues):
        decision = DECISION_FAIL
    elif any(issue.decision == DECISION_UNKNOWN for issue in issues):
        decision = DECISION_UNKNOWN
    else:
        decision = DECISION_PASS
    return QualityReportV1(
        decision=decision,
        rule_versions={"q1_technical": RULE_VERSION_Q1_TECHNICAL},
        input_hashes={
            "asset_content_hash": asset_content_hash or "",
            "quality_config_hash": _canonical_json_sha256(quality_config),
        },
        metrics=tuple(metrics),
        issues=tuple(issues),
    )
