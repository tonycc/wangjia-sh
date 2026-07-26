"""Q2 图像伪影 shadow 规则(阶段 B1 / Task B1.5,设计 §6.3、§5.2/§5.3)。

Q2 回答「成图内容本身有没有可解释的伪影」:线框泄漏、严重过曝、严重
欠曝、异常边框、图像损坏(局部伪影)。§6.3 首版只实现可解释、可构造
正负样本的规则;§6.3 末段与设计 §14 决定 B1 阶段 Q2 新规则**全部
shadow**:阈值 INITIAL 未校准(``Q2_THRESHOLDS_V1``),只写报告,绝不
进入 hard gate,绝不抛 ``QualityCheckError``(``evaluate_q2_artifacts``
对缺字节/坏字节都以「无像素基准,规则留空」返回,见下)。

与旧 hard check 的边界(§6.2,逐条冻结):
- 线框泄漏**归属 Q2**;pipeline 不在资产落库前硬拒绝，确保 shadow 质量链
  能读取真实产物并留下报告。``looks_like_wireframe_leak`` 的检测语义仍由
  tests/domains/test_wireframe_leak.py 钉住;本模块只在证据区记录旧启发式对同一字节的判定
  (``legacy_heuristic_triggered``,不做像素重解码之外的任何行为干预),
  供 B1.8 与线上 hard gate 命中日志对比,后续经评测决定是否替换旧启发式;
- 严格解码失败的整图截断/坏字节**属 Q1**(quality_technical_decode_failed),
  Q2 不重复裁决:``evaluate_q2_artifacts`` 只做严格解码,失败即「无像素
  基准」,metrics/issues 留空、decision=PASS 并记 engine_relaxed_decode=0;
- Q2「图像损坏」因此**精确定义为局部伪影**(新码
  ``quality_technical_corruption``):宽容解码(LOAD_TRUNCATED_IMAGES)
  后的**解码填充**——大面积统一色带/色块(PIL 截断填充为 RGB 黑,
  灰度源为 0),以及自然图极罕见的**非边框大面积统一色块**(局部解码
  失败/错位填充的可解释代理)。探测器与阈值见下方规则 (e)。

五条规则共用同一份规范化像素(L 灰度 + RGB,EXIF 转置后),全部输出
metrics(校准基质,B1.8),阈值越过才出 issue;issues 一律
severity=error / decision=FAIL → 报告 decision FAIL,但 shadow 模式下
没有任何消费者据此拦截(§14 决定 #2/#3)。

(a) 线框泄漏(``RULE_VERSION_Q2_WIREFRAME``):
- 细线像素 = 与旧启发式同族的谷值+邻域稀疏判据(谷值阈值/邻域 delta/
  邻居上限从 ``Q2_THRESHOLDS_V1`` 读,初值与旧启发式同),掩膜按谷值
  方向拆分为水平走向/垂直走向两份;
- 连通区域 = 合并掩膜 8 邻域 flood fill(metrics 记全部区域数与显著
  区域数);**显著区域** = 像素数 ≥ wireframe_min_region_pixels 的区域,
  覆盖率按显著区域的 bbox 并集计;同向细线计数 = 行/列内最长掩膜段
  (允许 ≤1px 缺口桥接)长度 ≥16px 且段内掩膜占比 ≥50% 的条数,
  取水平/垂直两向的较大者;
- 检出判据(全部满足才出 issue):细线掩膜像素数 ≥ min_thin_pixels、
  同向细线条数 ≥ min_directional_lines、覆盖率 > local 阈值——
  「成束同向长线」闸把「满屏细噪声但无线」的自然图挡在门外(噪声
  只产生碎点段;真实线框哪怕局部一簇也是成束长线);
- 分类:**覆盖率 > global 阈值 → 只出 quality_wireframe_leak_global;
  否则出 quality_wireframe_leak_local**(global 抑制 local,取最强一条,
  码多重集合不双计;两条码同 metric/阈值,只有 code 不同)。

(b)(c) 曝光(``RULE_VERSION_Q2_EXPOSURE``):灰度直方图一次统计——
高光裁切比例(≥ highlight_clip_level)、阴影裁切比例(≤ shadow_clip_level)、
亮度均值(0-255)、动态范围(p1-p99 亮度跨度);过曝/欠曝各只在裁切
比例超阈时出一条 issue,共用 metric 名(单测语料中互斥,见测试钉住)。

(d) 异常边框(``RULE_VERSION_Q2_BORDER``):四边各自从外向内测**统一
色带**(逐行/列与 edge 代表色——最外条带像素 RGB 均值——的各通道差
≤ border_color_tolerance 即延展),metrics 记每边带宽/覆盖率/代表色 RGB;
任一边「min_band_px ≤ 带宽 < 边深 且 覆盖率 ≥ min_band_coverage」→ 一条
quality_technical_abnormal_border(bbox = 该边色带矩形,object_id=边名)。
**整幅统一色不归边框规则**(评审 Important #2):带宽 == 边深说明整幅
同色,那是纯色图而非「边框」——裁决归 Q1 blank(variance/single_color
有自己的阈值口径,两规则不重叠;metrics 仍如实记录全深带宽,B1.8
校准据此可区分「真边框」与「整幅纯色」)。
**与规则 (e) 的归属纪律**:贴边统一色带一律归边框规则(可能正是
letterbox 内容),统一色块探测器扫描前剔除四边各 max(16, min_band_px)
像素——同一边缘伪影绝不双码。

(e) 图像损坏(``RULE_VERSION_Q2_CORRUPTION``):宽容解码相对严格解码
成功 → engine_relaxed_decode=1(局部解码失败事实留痕);对扫描区
(剔除边缘带后)做 16px 网格化,格内灰度极差 ≤ flat_cell_range 且
均值偏离全局 ≥ flat_deviation_min 的格子记「异色统一格」,其 8 邻域
连通分量面积 ≥ min_block_cells → 一条 quality_technical_corruption
(bbox = 分量像素包围盒)。已知局限(如实记录):均匀墙面/天空等
真实平整区域若偏离全局均值也可能命中——shadow 语义下这正是待
B1.8 用标注集校准/改进的误报面,阈值因此偏严(默认 32 格 = 扫描区
1/8 起报)。

规范化策略:复用 Q1 策略 v1 的私有实现
(``q1_technical._decode_and_normalize``——EXIF 转置、ICC 弃用、
load 强制完整解码),Q2 不发明第二份规范化口径;EXIF 旋转的图两条
报告路径看到同一像素基准。

版本纪律(计划 §4.3「对每条规则记录算法版本和阈值版本」):
- ``rule_versions`` 携带 6 个键:``q2_artifacts``(规则包整体) +
  ``q2_artifacts_thresholds`` + 每条规则的算法版本;
- 每条 issue 的 evidence 记 ``rule_version`` 与 ``threshold_version``;
- 任一算法口径或阈值语义变化 → 对应常量升版,绝不在 v1 上原地改义。

阈值来源纪律:``quality_config`` 快照(``build_quality_config_snapshot``
同形)**有键则用快照值,缺键回退 ``Q2_THRESHOLDS_V1`` 默认**——
quality-v1 快照本就不含 Q2 键(B1.5 不改 config_freeze,版本不升),
回退路径即当前生产路径;快照带齐全部 Q2 键时报告随快照变化
(quality_config_hash 进 canonical 文档,阈值漂移可审计)。

纯函数边界(§2.2):不 import Session、不持 renderer/storage;输入全部
物化值。确定性:同 bytes + 同快照 → 同 report_hash(flood fill 与网格
扫描全部按行优先固定序,区域输出按 (size, bbox) 排序)。
"""

import hashlib
import math
from typing import Any

from app.domains.rendering import error_codes
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    SEVERITY_ERROR,
    QualityIssueV1,
    QualityMetricV1,
    QualityReportV1,
    canonical_json_sha256,
)
from app.domains.rendering.quality_rules.q1_technical import _decode_and_normalize

#: 全链唯一 canonical JSON SHA-256 helper(B1.6 装配收敛):模块内别名保留,
#: 语义由 quality_report.canonical_json_sha256 单点冻结(UTF-8 原文)。
_canonical_json_sha256 = canonical_json_sha256

#: 规则包整体版本(canonical 文档 rule_versions["q2_artifacts"] 的值,
#: §5.3 示例口径);包内任一规则算法/阈值语义变化时与对应常量一起升。
RULE_VERSION_Q2_ARTIFACTS = "q2-artifacts-v1"
RULE_VERSION_Q2_WIREFRAME = "q2-wireframe-v1"
RULE_VERSION_Q2_EXPOSURE = "q2-exposure-v1"
RULE_VERSION_Q2_BORDER = "q2-border-v1"
RULE_VERSION_Q2_CORRUPTION = "q2-corruption-v1"

#: 阈值集版本:INITIAL,未校准(shadow-only,§6.3 末段);标注集校准后升版
#: 替换初值,旧报告凭版本号可解释。
Q2_THRESHOLD_VERSION_V1 = "q2-thresholds-v1"

#: 线框 issue 产出开关（评审后降级，2026-07-27）：线框规则在 2048² 写实图上把
#: 护墙板分缝/木地板纹理/条纹织物误判为线框（误杀率过高）。未经标注集校准前，
#: 线框只记录 metrics、不产出 issue——不经 ``_merge_reports`` 进 FAIL、不进
#: 阶段 C 恢复决策矩阵。校准阈值并升 ``RULE_VERSION_Q2_WIREFRAME`` 后改回 True。
Q2_WIREFRAME_EMIT_ISSUE = False

#: 阈值初值(全部带语义注释;进入报告证据的正是这套值,改值即升
#: Q2_THRESHOLD_VERSION)。INITIAL 取「明显伪影才报」的偏严口径——
#: shadow 阶段宁可漏报也要控制误报面,校准数据回来前不为召回付误杀成本。
Q2_THRESHOLDS_V1: dict[str, float | int] = {
    # --- 线框泄漏 ---
    # 细线判据(与旧启发式同族同初值):谷值两侧落差、同类邻域 delta、
    # 「细」邻居计数上限(1..max 之间才算细线)。
    "wireframe_valley_drop": 18,
    "wireframe_like_delta": 12,
    "wireframe_max_like_neighbors": 4,
    # 出 issue 的最低条件:细线掩膜像素数(384 基准下与旧启发式 700
    # 同量纲)+ 同向细线条数(见下行)+ 覆盖率超过 local 阈值;
    # > global 阈值升级为 global 分类。
    "wireframe_min_thin_pixels": 256,
    "wireframe_local_min_coverage": 0.005,
    "wireframe_global_min_coverage": 0.30,
    # 显著连通区域(成线才算泄漏,孤立噪声点不成线)的区域像素数下限,
    # 用于覆盖率与证据;检出本身不要求显著区域——见下行同向线判据。
    "wireframe_min_region_pixels": 64,
    # 检出的结构性闸:全图至少 N 条同向细线(一条线 = 最长掩膜段
    # ≥16px 且段内掩膜占比 ≥50%——与谷值判据在噪声背景下 ~1/2 的
    # 理论命中率同阶:真线的段命中率达到该自然水平,噪声簇的命中
    # 率被段内要求压到 1/2 以下)。墙边/家具棱等少量合理长线低于
    # 线数闸;成束线框(≥N 条同向)才报。
    "wireframe_min_directional_lines": 8,
    # --- 曝光 ---
    "highlight_clip_level": 250,  # 高光裁切亮度级(≥)
    "shadow_clip_level": 5,  # 阴影裁切亮度级(≤)
    "overexposed_clip_ratio": 0.25,  # 高光裁切比例阈值(严格大于才报)
    "underexposed_clip_ratio": 0.35,  # 阴影裁切比例阈值(严格大于才报)
    # --- 异常边框 ---
    "border_color_tolerance": 4,  # 统一色带判定:与 edge 代表色的通道差上限
    "border_min_band_px": 12,  # 出 issue 的最小带宽(相对 384 基准 ~3%)
    "border_min_band_coverage": 0.98,  # 色带沿边覆盖率(允许极少中断)
    # --- 图像损坏 ---
    "corruption_cell_px": 16,  # 网格边长(整除不齐的余边像素不计)
    "corruption_flat_cell_range": 3,  # 统一格:格内灰度极差上限
    "corruption_flat_deviation_min": 12,  # 异色格:格均值偏离全局均值下限
    "corruption_min_block_cells": 32,  # 出 issue 的最小连通格数(16px 格)
}

#: 线框细线掩膜的分析基准(与旧启发式 384 同尺寸,保证 legacy 指标与
#: 新指标描述同一分辨率的同一图,可比;阈值量纲注释均以此基准)。
_Q2_ANALYZE_SIZE = 384

#: 曝光直方图分位数(动态范围 p1-p99,§6.3;直方图取整百分位,确定)。
_EXPOSURE_P_LOW = 0.01
_EXPOSURE_P_HIGH = 0.99

#: 统一色块探测器的剔边上界:max(此值, border_min_band_px)。
_CORRUPTION_EDGE_GUARD_CAP = 16

#: 线框连通区域证据输出的最大条数(报告体积纪律;超出部分只进计数)。
_WIREFRAME_MAX_EVIDENCE_REGIONS = 8

#: 同向细线计数的最小连续段长(384 基准 ~4%):短于此的掩膜段视为碎点,
#: 不构成「一条线」;算法口径常数(非阈值),改动随 RULE_VERSION_Q2_WIREFRAME 升版。
_MIN_DIRECTIONAL_SEGMENT = 16

#: 线段内掩膜占比下限(干净长线 vs 碎点簇的区分面;0.5 与谷值判据在
#: 均匀噪声下 ~1/2 的理论命中率同阶——真线段命中率达到自然水平,
#: 噪声簇段内命中率被压在其下)。
#: 算法口径常数(非阈值),改动随 RULE_VERSION_Q2_WIREFRAME 升版。
_DIRECTIONAL_FILL = 0.5

#: 线段内允许桥接的最大缺口(抗 1px 断裂;谷值判据本身要求邻域连贯,
#: 缺口放宽过大会把碎点簇拼成"线")。
#: 算法口径常数(非阈值),改动随 RULE_VERSION_Q2_WIREFRAME 升版。
_DIRECTIONAL_GAP = 1

#: 边框四条边的固定顺序(metrics/证据按此序,canonical 排序只发生在外层)。
_BORDER_EDGES = ("top", "bottom", "left", "right")


def evaluate_q2_artifacts(
    *,
    image_bytes: bytes | None,
    quality_config: dict[str, Any],
) -> QualityReportV1:
    """对单份渲染产物评估 Q2 图像伪影,产出确定性 shadow 报告(纯函数)。

    输入:产物字节(PNG/JPEG 等 PIL 可解码格式)与质量配置快照。无字节/
    空字节/严格解码失败 → 「无像素基准」报告(metrics/issues 留空,
    decision=PASS):缺失与整图解码失败的裁决属 Q0/Q1,Q2 不级联、
    不重复,绝不抛异常(shadow 纪律)。

    阈值读取:快照有键用快照值、缺键回退 ``Q2_THRESHOLDS_V1``(见模块
    docstring 阈值来源纪律)。
    """
    issues: list[QualityIssueV1] = []
    metrics: list[QualityMetricV1] = []
    thresholds = _resolve_thresholds(quality_config)

    asset_content_hash = (
        hashlib.sha256(image_bytes).hexdigest() if image_bytes else ""
    )

    if image_bytes:
        normalized = _decode_and_normalize(image_bytes)
    else:
        normalized = None
    if normalized is None:
        # 无像素基准:不产出任何 Q2 结论(Q1 已裁决 decode_failed / 空字节)。
        return _assemble(
            issues=issues,
            metrics=metrics,
            quality_config=quality_config,
            asset_content_hash=asset_content_hash,
        )

    gray, rgb, analyze_scale = _analysis_planes(normalized.image)

    _wireframe_rule(
        gray=gray,
        analyze_scale=analyze_scale,
        image_bytes=image_bytes,
        thresholds=thresholds,
        issues=issues,
        metrics=metrics,
    )
    _exposure_rule(
        gray=gray,
        analyze_scale=analyze_scale,
        thresholds=thresholds,
        issues=issues,
        metrics=metrics,
    )
    _border_rule(
        rgb=rgb,
        analyze_scale=analyze_scale,
        thresholds=thresholds,
        issues=issues,
        metrics=metrics,
    )
    _corruption_rule(
        gray=gray,
        rgb=rgb,
        analyze_scale=analyze_scale,
        image_bytes=image_bytes,
        thresholds=thresholds,
        issues=issues,
        metrics=metrics,
    )

    return _assemble(
        issues=issues,
        metrics=metrics,
        quality_config=quality_config,
        asset_content_hash=asset_content_hash,
    )


# ---------------------------------------------------------------------------
# 规则 (a):线框泄漏(连通区域 + 覆盖率 + local|global)
# ---------------------------------------------------------------------------


def _wireframe_rule(
    *,
    gray: Any,
    analyze_scale: tuple[float, float],
    image_bytes: bytes,
    thresholds: dict[str, float | int],
    issues: list[QualityIssueV1],
    metrics: list[QualityMetricV1],
) -> None:
    valley_drop = int(thresholds["wireframe_valley_drop"])
    like_delta = int(thresholds["wireframe_like_delta"])
    max_like = int(thresholds["wireframe_max_like_neighbors"])
    min_thin = int(thresholds["wireframe_min_thin_pixels"])
    local_min = float(thresholds["wireframe_local_min_coverage"])
    global_min = float(thresholds["wireframe_global_min_coverage"])
    min_region = int(thresholds["wireframe_min_region_pixels"])
    min_lines = int(thresholds["wireframe_min_directional_lines"])

    width, height = gray.size
    total = width * height
    pixels = _plane_pixels(gray)
    masks = _thin_line_masks(
        pixels,
        width=width,
        height=height,
        valley_drop=valley_drop,
        like_delta=like_delta,
        max_like=max_like,
    )
    combined, h_mask, v_mask = masks
    mask_total = sum(1 for row in combined for flagged in row if flagged)
    components = _connected_components(combined)
    significant = [region for region in components if region[0] >= min_region]
    significant.sort(key=lambda region: (-region[0], region[1]))

    density = mask_total / total if total else 0.0
    largest_region_px = significant[0][0] if significant else 0
    coverage = _bbox_union_coverage([region[1] for region in significant], total)
    h_lines, v_lines = _directional_line_counts(
        h_mask=h_mask, v_mask=v_mask, width=width, height=height
    )
    directional_lines = max(h_lines, v_lines)
    legacy_triggered = _legacy_wireframe_verdict(image_bytes)
    thin_ok = mask_total >= min_thin
    lines_ok = directional_lines >= min_lines

    metrics.extend(
        [
            QualityMetricV1(name="wireframe_num_regions", value=float(len(components))),
            QualityMetricV1(
                name="wireframe_num_significant_regions", value=float(len(significant))
            ),
            QualityMetricV1(name="wireframe_thin_line_density", value=density),
            QualityMetricV1(
                name="wireframe_largest_region_px", value=float(largest_region_px)
            ),
            QualityMetricV1(
                name="wireframe_directional_lines", value=float(directional_lines)
            ),
            QualityMetricV1(
                name="wireframe_coverage",
                value=coverage,
                decision=(
                    DECISION_FAIL
                    if (thin_ok and lines_ok and coverage > local_min)
                    else DECISION_PASS
                ),
                threshold=local_min,
            ),
            QualityMetricV1(
                name="wireframe_legacy_heuristic_triggered",
                value=1.0 if legacy_triggered else 0.0,
            ),
        ]
    )
    if not (thin_ok and lines_ok and coverage > local_min):
        return
    # 降级（Q2_WIREFRAME_EMIT_ISSUE=False）：metrics 已记录，线框不产出 issue。
    if not Q2_WIREFRAME_EMIT_ISSUE:
        return

    classification = "global" if coverage > global_min else "local"
    code = (
        error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL
        if classification == "global"
        else error_codes.QUALITY_WIREFRAME_LEAK_LOCAL
    )
    largest_bbox = significant[0][1]
    issues.append(
        QualityIssueV1(
            code=code,
            severity=SEVERITY_ERROR,
            decision=DECISION_FAIL,
            metric="wireframe_coverage",
            value=coverage,
            threshold=global_min if classification == "global" else local_min,
            bbox=_scale_bbox(largest_bbox, analyze_scale),
            evidence={
                "rule_version": RULE_VERSION_Q2_WIREFRAME,
                "threshold_version": Q2_THRESHOLD_VERSION_V1,
                "classification": classification,
                "num_regions": len(components),
                "num_significant_regions": len(significant),
                "thin_line_pixels": mask_total,
                "thin_line_density": density,
                "horizontal_lines": h_lines,
                "vertical_lines": v_lines,
                "coverage": coverage,
                "largest_region_px": largest_region_px,
                "largest_region_bbox": list(_scale_bbox(largest_bbox, analyze_scale)),
                "legacy_heuristic_triggered": legacy_triggered,
                "top_regions": [
                    {
                        "px": region_px,
                        "bbox": list(_scale_bbox(region_bbox, analyze_scale)),
                    }
                    for region_px, region_bbox in significant[:_WIREFRAME_MAX_EVIDENCE_REGIONS]
                ],
            },
            message=(
                f"疑似线框泄漏({classification}):{len(significant)} 个显著细线连通区域,"
                f"同向细线 {directional_lines} 条,覆盖率 {coverage:.4f}"
            ),
        )
    )


def _thin_line_masks(
    pixels: list[int],
    *,
    width: int,
    height: int,
    valley_drop: int,
    like_delta: int,
    max_like: int,
) -> tuple[list[list[bool]], list[list[bool]], list[list[bool]]]:
    """谷值细线掩膜(与旧启发式同族判据,阈值参数化)→ (合并, 水平, 垂直)。

    像素被判为细线当且仅当:水平或垂直方向上是相对两侧(±2)的谷值
    (两侧均比它亮 ≥ valley_drop),且 3×3 邻域内亮度相近(≤ like_delta)
    的邻居数在 1..max_like 之间——实心块内部邻居全相近、孤立噪声无
    相近邻居,都被排除,只剩细描边。水平/垂直掩膜分开返回:水平掩膜
    命中的是「上下有谷」的**水平走向**细线,垂直掩膜同理;同向线计数
    (``_directional_line_counts``)依赖这个方向归属。
    """
    combined = [[False] * width for _ in range(height)]
    h_mask = [[False] * width for _ in range(height)]
    v_mask = [[False] * width for _ in range(height)]
    for y in range(2, height - 2):
        row = y * width
        for x in range(2, width - 2):
            value = pixels[row + x]
            h_valley = (
                pixels[row + x - 2] - value >= valley_drop
                and pixels[row + x + 2] - value >= valley_drop
            )
            v_valley = (
                pixels[(y - 2) * width + x] - value >= valley_drop
                and pixels[(y + 2) * width + x] - value >= valley_drop
            )
            if not (h_valley or v_valley):
                continue
            like = 0
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    if abs(pixels[(y + dy) * width + (x + dx)] - value) <= like_delta:
                        like += 1
            if 1 <= like <= max_like:
                combined[y][x] = True
                if v_valley:
                    # 上下谷 → 线沿水平走向。
                    h_mask[y][x] = True
                if h_valley:
                    # 左右谷 → 线沿垂直走向。
                    v_mask[y][x] = True
    return combined, h_mask, v_mask


def _directional_line_counts(
    *,
    h_mask: list[list[bool]],
    v_mask: list[list[bool]],
    width: int,
    height: int,
) -> tuple[int, int]:
    """同向细线计数:(水平线数, 垂直线数)。

    一条线 = 行(列)内最长掩膜段(允许 ≤ ``_DIRECTIONAL_GAP`` 的缺口
    桥接)长度 ≥ ``_MIN_DIRECTIONAL_SEGMENT`` 且**段内掩膜占比** ≥
    ``_DIRECTIONAL_FILL``。0.5 的占比与谷值判据在均匀噪声背景下
    ~1/2 的理论命中率同阶:真实细线(描边 1-2px、3×3 内同类邻居
    恒在 1..4)段内命中率达到该自然水平,而噪声的碎点簇段内命中率
    被占比要求压到其下——「成束长线」与「满屏细噪声」由此可分,
    无需对连通区域大小一刀切(局部密集线框簇的每条线同样可数)。

    已知保守口径(评审 Minor #4):每行/列只取**最长一段**计数——
    同一行内两条不相交的同向线只记一条。低估方向(宁漏勿滥),与
    shadow 阶段控制误报面的取向一致;如需精确计数,升
    RULE_VERSION_Q2_WIREFRAME 时改为逐段计数并重基线夹具。
    """

    def _count_lines(mask: list[list[bool]], *, horizontal: bool) -> int:
        outer = height if horizontal else width
        inner = width if horizontal else height
        lines = 0
        for outer_index in range(outer):
            best_start = -1
            best_end = -1
            start = -1
            last_flag = -1

            def flagged(inner_index: int, _outer: int = outer_index) -> bool:
                if horizontal:
                    return mask[_outer][inner_index]
                return mask[inner_index][_outer]

            for inner_index in range(inner):
                if flagged(inner_index):
                    if start < 0:
                        start = inner_index
                    last_flag = inner_index
                elif start >= 0 and inner_index - last_flag > _DIRECTIONAL_GAP:
                    if last_flag - start + 1 > best_end - best_start + 1:
                        best_start, best_end = start, last_flag
                    start = -1
            if start >= 0 and last_flag - start + 1 > best_end - best_start + 1:
                best_start, best_end = start, last_flag
            if best_start < 0:
                continue
            span = best_end - best_start + 1
            flagged_in_span = sum(
                1 for inner_index in range(best_start, best_end + 1) if flagged(inner_index)
            )
            if span >= _MIN_DIRECTIONAL_SEGMENT and flagged_in_span >= span * _DIRECTIONAL_FILL:
                lines += 1
        return lines

    return (
        _count_lines(h_mask, horizontal=True),
        _count_lines(v_mask, horizontal=False),
    )


def _connected_components(mask: list[list[bool]]) -> list[tuple[int, tuple[int, int, int, int]]]:
    """8 邻域 flood fill → [(像素数, (x, y, w, h))](未过滤,行优先扫描序)。"""
    height = len(mask)
    width = len(mask[0]) if height else 0
    visited = [[False] * width for _ in range(height)]
    components: list[tuple[int, tuple[int, int, int, int]]] = []
    for start_y in range(height):
        for start_x in range(width):
            if not mask[start_y][start_x] or visited[start_y][start_x]:
                continue
            stack = [(start_x, start_y)]
            visited[start_y][start_x] = True
            size = 0
            min_x = max_x = start_x
            min_y = max_y = start_y
            while stack:
                x, y = stack.pop()
                size += 1
                min_x = min(min_x, x)
                max_x = max(max_x, x)
                min_y = min(min_y, y)
                max_y = max(max_y, y)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx, ny = x + dx, y + dy
                        if (
                            0 <= nx < width
                            and 0 <= ny < height
                            and mask[ny][nx]
                            and not visited[ny][nx]
                        ):
                            visited[ny][nx] = True
                            stack.append((nx, ny))
            components.append((size, (min_x, min_y, max_x - min_x + 1, max_y - min_y + 1)))
    return components


def _bbox_union_coverage(bboxes: list[tuple[int, int, int, int]], total: int) -> float:
    """全部区域 bbox 并集面积 / 总面积(覆盖率按外接框计,版本化口径)。"""
    if not bboxes or total <= 0:
        return 0.0
    min_x = min(bbox[0] for bbox in bboxes)
    min_y = min(bbox[1] for bbox in bboxes)
    max_x = max(bbox[0] + bbox[2] for bbox in bboxes)
    max_y = max(bbox[1] + bbox[3] for bbox in bboxes)
    return ((max_x - min_x) * (max_y - min_y)) / total


def _legacy_wireframe_verdict(image_bytes: bytes) -> bool:
    """旧 pipeline hard check 对同一字节的判定(只读,纳入证据供兼容回归)。

    放在函数内 import:旧启发式模块(quality.py)同时承载 ORM 相关的
    QualityChecker 协议与 BasicQualityChecker,顶层 import 会让纯规则包
    在加载期拖入 db models;且本调用只做只读像素判定,失败按 False
    留痕(与旧启发式「解码失败不拦交付」同语义)。
    """
    from app.domains.rendering.quality import looks_like_wireframe_leak

    return looks_like_wireframe_leak(image_bytes)


# ---------------------------------------------------------------------------
# 规则 (b)(c):严重过曝 / 严重欠曝(直方图一次统计)
# ---------------------------------------------------------------------------


def _exposure_rule(
    *,
    gray: Any,
    analyze_scale: tuple[float, float],
    thresholds: dict[str, float | int],
    issues: list[QualityIssueV1],
    metrics: list[QualityMetricV1],
) -> None:
    del analyze_scale  # 曝光为全局统计,无空间输出(签名与兄弟规则对齐)
    highlight_level = int(thresholds["highlight_clip_level"])
    shadow_level = int(thresholds["shadow_clip_level"])
    over_ratio_threshold = float(thresholds["overexposed_clip_ratio"])
    under_ratio_threshold = float(thresholds["underexposed_clip_ratio"])

    histogram = gray.histogram()
    total = sum(histogram)
    if total == 0:
        return
    highlight_clip = sum(histogram[highlight_level:]) / total
    shadow_clip = sum(histogram[: shadow_level + 1]) / total
    mean = sum(value * count for value, count in enumerate(histogram)) / total
    p_low = _histogram_percentile(histogram, total, _EXPOSURE_P_LOW)
    p_high = _histogram_percentile(histogram, total, _EXPOSURE_P_HIGH)
    dynamic_range = float(p_high - p_low)

    metrics.extend(
        [
            QualityMetricV1(name="exposure_highlight_clip_ratio", value=highlight_clip),
            QualityMetricV1(name="exposure_shadow_clip_ratio", value=shadow_clip),
            QualityMetricV1(name="exposure_luminance_mean", value=mean),
            QualityMetricV1(name="exposure_dynamic_range", value=dynamic_range),
        ]
    )
    if highlight_clip > over_ratio_threshold:
        issues.append(
            QualityIssueV1(
                code=error_codes.QUALITY_TECHNICAL_OVEREXPOSED,
                severity=SEVERITY_ERROR,
                decision=DECISION_FAIL,
                metric="exposure_highlight_clip_ratio",
                value=highlight_clip,
                threshold=over_ratio_threshold,
                evidence={
                    "rule_version": RULE_VERSION_Q2_EXPOSURE,
                    "threshold_version": Q2_THRESHOLD_VERSION_V1,
                    "highlight_clip_level": highlight_level,
                    "luminance_mean": mean,
                    "dynamic_range": dynamic_range,
                },
                message=(
                    f"严重过曝:高光(≥{highlight_level})裁切比例 "
                    f"{highlight_clip:.4f} > {over_ratio_threshold}"
                ),
            )
        )
    if shadow_clip > under_ratio_threshold:
        issues.append(
            QualityIssueV1(
                code=error_codes.QUALITY_TECHNICAL_UNDEREXPOSED,
                severity=SEVERITY_ERROR,
                decision=DECISION_FAIL,
                metric="exposure_shadow_clip_ratio",
                value=shadow_clip,
                threshold=under_ratio_threshold,
                evidence={
                    "rule_version": RULE_VERSION_Q2_EXPOSURE,
                    "threshold_version": Q2_THRESHOLD_VERSION_V1,
                    "shadow_clip_level": shadow_level,
                    "luminance_mean": mean,
                    "dynamic_range": dynamic_range,
                },
                message=(
                    f"严重欠曝:阴影(≤{shadow_level})裁切比例 "
                    f"{shadow_clip:.4f} > {under_ratio_threshold}"
                ),
            )
        )


def _histogram_percentile(histogram: list[int], total: int, fraction: float) -> int:
    """直方图百分位亮度级(计数 >= ceil(total*fraction) 的第一个亮度)。"""
    target = max(1, math.ceil(total * fraction))
    cumulative = 0
    for value, count in enumerate(histogram):
        cumulative += count
        if cumulative >= target:
            return value
    return len(histogram) - 1


# ---------------------------------------------------------------------------
# 规则 (d):异常边框(四边统一色带)
# ---------------------------------------------------------------------------


def _border_rule(
    *,
    rgb: Any,
    analyze_scale: tuple[float, float],
    thresholds: dict[str, float | int],
    issues: list[QualityIssueV1],
    metrics: list[QualityMetricV1],
) -> None:
    tolerance = int(thresholds["border_color_tolerance"])
    min_band = int(thresholds["border_min_band_px"])
    min_coverage = float(thresholds["border_min_band_coverage"])

    width, height = rgb.size
    pixels = _plane_pixels(rgb)
    edge_stats = {
        edge: _edge_band(
            pixels,
            width=width,
            height=height,
            edge=edge,
            tolerance=tolerance,
        )
        for edge in _BORDER_EDGES
    }

    for edge in _BORDER_EDGES:
        band_px, coverage, color = edge_stats[edge]
        depth = height if edge in ("top", "bottom") else width
        issue_triggered = (
            min_band <= band_px < depth and coverage >= min_coverage
        )
        metrics.extend(
            [
                QualityMetricV1(
                    name=f"border_{edge}_band_px",
                    value=float(band_px),
                    decision=(
                        DECISION_FAIL if issue_triggered else DECISION_PASS
                    ),
                    threshold=float(min_band),
                ),
                QualityMetricV1(
                    name=f"border_{edge}_band_coverage", value=coverage
                ),
                QualityMetricV1(name=f"border_{edge}_band_r", value=float(color[0])),
                QualityMetricV1(name=f"border_{edge}_band_g", value=float(color[1])),
                QualityMetricV1(name=f"border_{edge}_band_b", value=float(color[2])),
            ]
        )

    for edge in _BORDER_EDGES:
        band_px, coverage, color = edge_stats[edge]
        depth = height if edge in ("top", "bottom") else width
        if not (min_band <= band_px < depth) or coverage < min_coverage:
            # band_px == depth(整幅统一色):不是「边框」——纯色整图的裁决
            # 归 Q1 blank(variance/single_color 阈值),metrics 如实记录带宽,
            # issue 抑制(评审 Important #2;B1.8 校准时注意两规则不重叠)。
            continue
        bbox = _edge_band_bbox(edge=edge, band_px=band_px, width=width, height=height)
        issues.append(
            QualityIssueV1(
                code=error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER,
                severity=SEVERITY_ERROR,
                decision=DECISION_FAIL,
                metric=f"border_{edge}_band_px",
                value=float(band_px),
                threshold=float(min_band),
                bbox=_scale_bbox(bbox, analyze_scale),
                object_id=edge,
                evidence={
                    "rule_version": RULE_VERSION_Q2_BORDER,
                    "threshold_version": Q2_THRESHOLD_VERSION_V1,
                    "edge": edge,
                    "band_px": band_px,
                    "band_coverage": coverage,
                    "band_color_rgb": [color[0], color[1], color[2]],
                    "color_tolerance": tolerance,
                    "min_band_coverage": min_coverage,
                },
                message=(
                    f"异常边框({edge}):统一色带宽 {band_px}px,"
                    f"覆盖率 {coverage:.4f},颜色 RGB{color}"
                ),
            )
        )


def _edge_band(
    pixels: list[tuple[int, int, int]],
    *,
    width: int,
    height: int,
    edge: str,
    tolerance: int,
) -> tuple[int, float, tuple[int, int, int]]:
    """单边统一色带测量:从外向内,逐行/列要求**全部**像素与 edge 代表色
    各通道差 ≤ tolerance;遇首个不符行/列即停。返回 (带宽px, 覆盖率, 代表色)。

    覆盖率 = 属于色带的像素数 / 该边总长(带宽 × 完整行/列长);带宽由
    「整行/列统一」决定,因此覆盖率在出 issue 口径下恒为 1.0——保留
    独立字段是为部分中断的放宽口径留出版本演进位(届时只升版本,
    不改字段语义)。
    """
    if edge in ("top", "bottom"):
        length, depth = width, height

        def line_pixels(index: int) -> list[tuple[int, int, int]]:
            y = index if edge == "top" else height - 1 - index
            base = y * width
            return pixels[base : base + width]

    else:
        length, depth = height, width

        def line_pixels(index: int) -> list[tuple[int, int, int]]:
            x = index if edge == "left" else width - 1 - index
            return [pixels[row * width + x] for row in range(height)]

    if length == 0 or depth == 0:
        return 0, 0.0, (0, 0, 0)
    edge_line = line_pixels(0)
    color = (
        sum(pixel[0] for pixel in edge_line) // length,
        sum(pixel[1] for pixel in edge_line) // length,
        sum(pixel[2] for pixel in edge_line) // length,
    )
    band = 0
    for index in range(depth):
        if all(
            abs(pixel[channel] - color[channel]) <= tolerance
            for pixel in line_pixels(index)
            for channel in range(3)
        ):
            band += 1
        else:
            break
    covered = sum(
        1
        for index in range(band)
        for pixel in line_pixels(index)
        if all(abs(pixel[channel] - color[channel]) <= tolerance for channel in range(3))
    )
    coverage = covered / (band * length) if band else 0.0
    return band, coverage, color


def _edge_band_bbox(
    *, edge: str, band_px: int, width: int, height: int
) -> tuple[int, int, int, int]:
    if edge == "top":
        return (0, 0, width, band_px)
    if edge == "bottom":
        return (0, height - band_px, width, band_px)
    if edge == "left":
        return (0, 0, band_px, height)
    return (width - band_px, 0, band_px, height)


# ---------------------------------------------------------------------------
# 规则 (e):图像损坏(局部伪影:宽容解码留痕 + 异色统一块)
# ---------------------------------------------------------------------------


def _corruption_rule(
    *,
    gray: Any,
    rgb: Any,
    analyze_scale: tuple[float, float],
    image_bytes: bytes,
    thresholds: dict[str, float | int],
    issues: list[QualityIssueV1],
    metrics: list[QualityMetricV1],
) -> None:
    del rgb  # 统一块按灰度判定(填充色带与色块在灰度上同样成立)
    guard_cap = _CORRUPTION_EDGE_GUARD_CAP
    guard = max(guard_cap, int(thresholds["border_min_band_px"]))
    cell = int(thresholds["corruption_cell_px"])
    flat_range = int(thresholds["corruption_flat_cell_range"])
    deviation_min = int(thresholds["corruption_flat_deviation_min"])
    min_block_cells = int(thresholds["corruption_min_block_cells"])

    relaxed = _relaxed_decode_ok(image_bytes)
    width, height = gray.size
    pixels = _plane_pixels(gray)
    total = width * height
    global_mean = sum(pixels) / total if total else 0.0

    cols = max(0, (width - 2 * guard) // cell)
    rows = max(0, (height - 2 * guard) // cell)
    flat = [[False] * cols for _ in range(rows)]
    flat_cells = 0
    for row_index in range(rows):
        for col_index in range(cols):
            values = [
                pixels[(guard + row_index * cell + dy) * width + guard + col_index * cell + dx]
                for dy in range(cell)
                for dx in range(cell)
            ]
            if max(values) - min(values) > flat_range:
                continue
            if abs((sum(values) / len(values)) - global_mean) < deviation_min:
                continue
            flat[row_index][col_index] = True
            flat_cells += 1

    components = _connected_components(flat)
    components = [component for component in components if component[0] >= min_block_cells]
    components.sort(key=lambda component: (-component[0], component[1]))
    num_blocks = len(components)

    metrics.extend(
        [
            QualityMetricV1(
                name="corruption_engine_relaxed_decode",
                value=1.0 if relaxed else 0.0,
            ),
            QualityMetricV1(
                name="corruption_flat_block_cells", value=float(flat_cells)
            ),
            QualityMetricV1(
                name="corruption_flat_blocks", value=float(num_blocks)
            ),
            QualityMetricV1(
                name="corruption_largest_block_cells",
                value=float(components[0][0]) if components else 0.0,
                decision=DECISION_FAIL if components else DECISION_PASS,
                threshold=float(min_block_cells),
            ),
        ]
    )
    if not components:
        return
    cells_count, (cx, cy, cw, ch) = components[0]
    block_bbox = (guard + cx * cell, guard + cy * cell, cw * cell, ch * cell)
    issues.append(
        QualityIssueV1(
            code=error_codes.QUALITY_TECHNICAL_CORRUPTION,
            severity=SEVERITY_ERROR,
            decision=DECISION_FAIL,
            metric="corruption_largest_block_cells",
            value=float(cells_count),
            threshold=float(min_block_cells),
            bbox=_scale_bbox(block_bbox, analyze_scale),
            evidence={
                "rule_version": RULE_VERSION_Q2_CORRUPTION,
                "threshold_version": Q2_THRESHOLD_VERSION_V1,
                "engine_relaxed_decode": relaxed,
                "flat_cells": flat_cells,
                "num_blocks": num_blocks,
                "largest_block_cells": cells_count,
                "largest_block_bbox": list(_scale_bbox(block_bbox, analyze_scale)),
                "edge_guard_px": guard,
                "cell_px": cell,
            },
            message=(
                f"疑似图像损坏:{num_blocks} 个异色统一块"
                f"(最大 {cells_count} 格,宽容解码={relaxed})"
            ),
        )
    )


def _relaxed_decode_ok(image_bytes: bytes) -> bool:
    """宽容解码探测:LOAD_TRUNCATED_IMAGES 下能完整取到像素 → True。

    严格解码已过(调用方保证)而宽容解码失败的情形 = 截断之外的局部
    解码失败(坏块/坏扫描段)——这一**事实**本身留痕
    (corruption_engine_relaxed_decode),伪影定位交给统一块探测器。

    线程注意(评审 Minor #5):``ImageFile.LOAD_TRUNCATED_IMAGES`` 是
    进程级全局开关,本函数在 try/finally 内临时翻转——Q2 评测设计
    上由单 worker 串行消费(B1.6 shadow 任务),与旧启发式/其他 PIL
    调用方并发时,对方可能观察到短暂的宽容模式(与旧
    ``looks_like_wireframe_leak`` 自身「解码失败不拦交付」语义相容,
    不改变任何硬闸结论);若未来并行评测多资产,需把该探测收敛到
    独立解码通道再升版本。
    """
    import io

    try:
        from PIL import Image, ImageFile

        ImageFile.LOAD_TRUNCATED_IMAGES = True
        try:
            with Image.open(io.BytesIO(image_bytes)) as image:
                image.load()
        finally:
            ImageFile.LOAD_TRUNCATED_IMAGES = False
    except Exception:  # noqa: BLE001 — 宽容解码失败即「局部解码失败」事实
        return False
    return True


# ---------------------------------------------------------------------------
# 共享内部件(全部纯函数;口径演进随对应 RULE_VERSION 升版)
# ---------------------------------------------------------------------------


def _plane_pixels(image: Any) -> list[Any]:
    """像素平面物化为行优先 list(唯一取数口)。

    Pillow 12.2 起 ``getdata`` 弃用;``get_flattened_data`` 是其后继但
    旧版 Pillow 不存在——按能力探测,语义相同(行优先、全通道展开)。
    """
    get_flattened = getattr(image, "get_flattened_data", None)
    if get_flattened is not None:
        return list(get_flattened())
    return list(image.getdata())  # noqa: PD901 — Pillow < 12.2 回退路径


def _resolve_thresholds(quality_config: dict[str, Any]) -> dict[str, float | int]:
    """快照覆盖默认:快照有键用快照值,缺键回退 ``Q2_THRESHOLDS_V1``。"""
    return {
        key: quality_config.get(key, default)
        for key, default in Q2_THRESHOLDS_V1.items()
    }


def _analysis_planes(image: Any) -> tuple[Any, Any, tuple[float, float]]:
    """规范化图像 → (分析灰度图, 分析 RGB 图, (x_scale, y_scale))。

    分析基准 384(与旧线框启发式同尺寸):细线判据、边框/色块阈值都
    按此基准定标;``thumbnail`` 只对超基准图缩放且**保持宽高比**——
    非方图源的两轴缩放比例不同(4096×512 → x 轴缩 8 倍而 y 轴不缩),
    因此返回逐轴比例,bbox 还原按轴独立换算(评审 Important #1)。

    重采样口径由 uv.lock 锁定的 Pillow 构建钉住(评审 Minor #3):
    BILINEAR 重采样与解码器输出在 Pillow 升级后可能逐像素变化——
    Pillow bump 时必须重基线 Q2 全部夹具断言(与计划中 B1.6 的
    Pillow 跟进项同一口径)。
    """
    from PIL import Image

    gray = image.convert("L")
    rgb = image.convert("RGB")
    gray.thumbnail((_Q2_ANALYZE_SIZE, _Q2_ANALYZE_SIZE), Image.Resampling.BILINEAR)
    rgb.thumbnail((_Q2_ANALYZE_SIZE, _Q2_ANALYZE_SIZE), Image.Resampling.BILINEAR)
    scale = (
        gray.size[0] / image.size[0] if image.size[0] else 1.0,
        gray.size[1] / image.size[1] if image.size[1] else 1.0,
    )
    return gray, rgb, scale


def _scale_bbox(
    bbox: tuple[int, int, int, int], scale: tuple[float, float]
) -> tuple[float, float, float, float]:
    """分析坐标系 bbox → 原图像素坐标(scale = (x 轴, y 轴) 分析/原比例,
    各轴独立——thumbnail 保宽高比,非方图源两轴比例不同)。"""
    x_scale, y_scale = scale
    if x_scale <= 0 or y_scale <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    return (
        bbox[0] / x_scale,
        bbox[1] / y_scale,
        bbox[2] / x_scale,
        bbox[3] / y_scale,
    )


def _assemble(
    *,
    issues: list[QualityIssueV1],
    metrics: list[QualityMetricV1],
    quality_config: dict[str, Any],
    asset_content_hash: str,
) -> QualityReportV1:
    """汇总裁决与报告装配(唯一出口;任一 error issue → FAIL,否则 PASS)。

    Q2 是「有像素基准才说话」的规则包:无 UNKNOWN 裁决路径(证据不足
    = 无像素基准,整图问题属 Q1,报告留空 PASS,不编造 UNKNOWN)。
    rule_versions 固定 6 键(包 + 阈值版本 + 四条规则算法版本)——版本
    全景只在这里登记一次,演进时升对应常量。
    """
    decision = (
        DECISION_FAIL
        if any(issue.severity == SEVERITY_ERROR for issue in issues)
        else DECISION_PASS
    )
    return QualityReportV1(
        decision=decision,
        rule_versions={
            "q2_artifacts": RULE_VERSION_Q2_ARTIFACTS,
            "q2_artifacts_border": RULE_VERSION_Q2_BORDER,
            "q2_artifacts_corruption": RULE_VERSION_Q2_CORRUPTION,
            "q2_artifacts_exposure": RULE_VERSION_Q2_EXPOSURE,
            "q2_artifacts_thresholds": Q2_THRESHOLD_VERSION_V1,
            "q2_artifacts_wireframe": RULE_VERSION_Q2_WIREFRAME,
        },
        input_hashes={
            "asset_content_hash": asset_content_hash,
            "quality_config_hash": _canonical_json_sha256(quality_config),
        },
        metrics=tuple(metrics),
        issues=tuple(issues),
    )
