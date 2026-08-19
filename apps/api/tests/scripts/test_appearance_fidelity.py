"""M4-5 商品保真评测核心库测试：确定性、辅助指标、评审行、一致率。"""

from __future__ import annotations

import io

from PIL import Image

from scripts.appearance_fidelity import (
    CELL_PX,
    FidelityCase,
    FidelityRef,
    build_fidelity_sheet_image,
    case_content_hash,
    color_histogram_correlation,
    fidelity_rate,
    mse_similarity,
    review_rows,
)


def _img(color: tuple[int, int, int], size=(64, 64), fmt="PNG") -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _case() -> FidelityCase:
    return FidelityCase(
        case_alias="gen-fam01-living",
        output_bytes=_img((120, 120, 120)),
        refs=(
            FidelityRef("s2", "茶几", "contact_sheet", _img((30, 180, 30), fmt="WEBP")),
            FidelityRef("s1", "沙发", "primary", _img((200, 30, 30), fmt="WEBP")),
        ),
    )


def test_sheet_image_deterministic_and_order_independent() -> None:
    case = _case()
    a = build_fidelity_sheet_image(case)
    # 反转 refs 顺序——内部按 slot_id 排序，拼图应不变
    reversed_case = FidelityCase(
        case_alias=case.case_alias,
        output_bytes=case.output_bytes,
        refs=tuple(reversed(case.refs)),
    )
    b = build_fidelity_sheet_image(reversed_case)
    assert a == b
    assert a[:8] == b"\x89PNG\r\n\x1a\n"
    # 尺寸 = cols*CELL × rows*CELL；3 格 → 2x2
    with Image.open(io.BytesIO(a)) as img:
        assert img.size == (2 * CELL_PX, 2 * CELL_PX)


def test_color_hist_corr_identical_is_one() -> None:
    x = _img((10, 200, 90))
    assert abs(color_histogram_correlation(x, x) - 1.0) < 1e-6


def test_color_hist_corr_differs_for_different_colors() -> None:
    red = _img((255, 0, 0))
    green = _img((0, 255, 0))
    # 不同纯色直方图相关性应低于同色
    same = color_histogram_correlation(red, red)
    diff = color_histogram_correlation(red, green)
    assert same > diff


def test_mse_similarity_identical_is_one() -> None:
    x = _img((50, 60, 70))
    assert abs(mse_similarity(x, x) - 1.0) < 1e-6


def test_review_rows_sorted_with_metrics_and_blank_score() -> None:
    rows = review_rows(_case())
    assert [r["slot_id"] for r in rows] == ["s1", "s2"]  # slot_id 字典序
    for r in rows:
        assert r["score"] == ""  # 留白待人工评
        assert r["note"] == ""
        assert r["case_alias"] == "gen-fam01-living"
        float(r["color_hist_corr"])  # 可解析
        float(r["mse_sim"])
    # delivery_kind 透传（主推/sheet 标注供评审）
    assert rows[0]["delivery_kind"] == "primary"
    assert rows[1]["delivery_kind"] == "contact_sheet"


def test_fidelity_rate_counts_only_scored() -> None:
    rows = [
        {"score": "1"}, {"score": "0"}, {"score": ""}, {"score": "1"},
    ]
    # 已评 3 行，命中 2 → 2/3
    assert abs(fidelity_rate(rows) - (2 / 3)) < 1e-9


def test_fidelity_rate_none_when_unscored() -> None:
    assert fidelity_rate([{"score": ""}, {"score": ""}]) is None


def test_case_content_hash_deterministic() -> None:
    case = _case()
    h1 = case_content_hash(case)
    reversed_case = FidelityCase(
        case_alias=case.case_alias,
        output_bytes=case.output_bytes,
        refs=tuple(reversed(case.refs)),
    )
    h2 = case_content_hash(reversed_case)
    assert h1 == h2  # 顺序无关（内部排序）
    assert len(h1) == 64
