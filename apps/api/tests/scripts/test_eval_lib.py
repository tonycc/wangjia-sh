from pathlib import Path

import pytest

from app.domains.rendering.perspective import (
    _clip_camera_polygon_near,
    _clipped_opening_bbox,
)
from scripts.eval_lib import (
    FakeRenderer,
    LocalDirStorage,
    assert_fixture_desensitized,
    disagreement_rows,
    fixture_to_spatial_model,
    load_fixture,
    per_room_pass_rate,
    recall_rate_volatility,
    run_eval_batch,
    summarize_attempts,
    summarize_openings,
    visible_openings,
)

SAMPLE_FIXTURE = Path(__file__).resolve().parents[2] / "eval" / "fixtures" / "sample-convex-01.json"


def test_sample_fixture_is_desensitized() -> None:
    assert_fixture_desensitized(load_fixture(SAMPLE_FIXTURE))


def test_assert_fixture_desensitized_rejects_identity_field() -> None:
    with pytest.raises(ValueError, match="identity field"):
        assert_fixture_desensitized({"rooms": [{"plan_id": "kjl-123"}]})


def test_fixture_to_spatial_model_builds_room_and_openings() -> None:
    model = fixture_to_spatial_model(load_fixture(SAMPLE_FIXTURE))
    assert len(model.rooms) == 1
    assert len(model.rooms[0].polygon) == 4
    assert {opening.id for opening in model.openings} == {"d1", "w1"}


def test_visible_openings_on_far_walls_are_matched() -> None:
    model = fixture_to_spatial_model(load_fixture(SAMPLE_FIXTURE))
    room = model.rooms[0]
    visible = visible_openings(model, room, 1280, 1280)
    ids = {vo.id for vo in visible}
    assert ids == {"d1", "w1"}
    for vo in visible:
        assert 0.0 <= vo.norm_x <= 1.0
        assert 0.0 <= vo.norm_y <= 1.0
        assert vo.orientation in {"left", "front", "right"}


def test_visible_openings_is_deterministic() -> None:
    model = fixture_to_spatial_model(load_fixture(SAMPLE_FIXTURE))
    room = model.rooms[0]
    first = visible_openings(model, room, 1280, 1280)
    second = visible_openings(model, room, 1280, 1280)
    assert first == second


def test_visible_openings_min_width_threshold_filters_all() -> None:
    model = fixture_to_spatial_model(load_fixture(SAMPLE_FIXTURE))
    room = model.rooms[0]
    # 阈值调至 90% 画幅宽:无开口达标 → 匹配集为空(阈值门确实生效)
    assert visible_openings(model, room, 1280, 1280, min_width_frac=0.9) == []


def test_visible_openings_orientation_is_screen_relative() -> None:
    # 方位是屏幕相对(相机 forward 象限),非世界墙面——同一确定相机下值固定。
    # 样例:top 墙窗投影到画幅右侧(right),left 墙门投影到中央(front)。
    # (2026-07-13 camera_basis 手性修复:此前左手系基使全链路左右镜像,窗曾在 left)
    model = fixture_to_spatial_model(load_fixture(SAMPLE_FIXTURE))
    room = model.rooms[0]
    by_id = {vo.id: vo for vo in visible_openings(model, room, 1280, 1280)}
    assert by_id["w1"].orientation == "right"
    assert by_id["d1"].orientation == "front"
    assert by_id["w1"].wall_plane in {"left", "front", "right"}
    assert by_id["d1"].wall_plane in {"left", "front", "right"}


def test_edge_visible_opening_bbox_is_kept_when_raw_midpoint_is_outside() -> None:
    # 原投影中心 x=1320 已在 1280 画幅外，但 [1200,1280] 仍有 80px 可见；
    # Semantic 会画出这部分，Prompt 可见开口集合也必须保留。
    assert _clipped_opening_bbox(
        [1200, 1440, 1440, 1200],
        [100, 100, 900, 900],
        1280,
        1280,
    ) == (1200.0, 100.0, 1280.0, 900.0)


def test_opening_polygon_straddling_near_plane_keeps_visible_part() -> None:
    clipped = _clip_camera_polygon_near(
        [
            (-1.0, -1.0, -0.2),
            (1.0, -1.0, 1.0),
            (1.0, 1.0, 1.0),
            (-1.0, 1.0, -0.2),
        ],
        near=0.05,
    )
    assert len(clipped) == 4
    assert all(point[2] >= 0.05 for point in clipped)


# ---- scoring / summary ----


def _opening_row(**overrides) -> dict:
    row = {
        "fixture_alias": "f", "room_id": "r", "repeat_index": 0,
        "opening_id": "o", "expected_norm_x": 0.6, "expected_norm_y": 0.5,
        "recalled_final": "1", "orientation_ok_final": "1",
        "observed_norm_x_final": "0.6", "observed_norm_y_final": "0.5",
    }
    row.update(overrides)
    return row


def test_summarize_openings_metrics() -> None:
    rows = [
        _opening_row(observed_norm_x_final="0.62", observed_norm_y_final="0.48"),
        _opening_row(opening_id="o2", recalled_final="0"),
    ]
    summary = summarize_openings(rows)
    assert summary["opening_count"] == 2
    assert summary["recall_rate"] == 0.5
    assert summary["orientation_accuracy"] == 1.0
    assert summary["mean_position_error"] == pytest.approx(0.0283, abs=1e-3)


def test_per_room_pass_rate_requires_all_recalled_and_oriented() -> None:
    passing = [_opening_row(), _opening_row(opening_id="o2")]
    failing = [_opening_row(), _opening_row(opening_id="o2", recalled_final="0")]
    assert per_room_pass_rate(passing) == 1.0
    assert per_room_pass_rate(failing) == 0.0


def test_recall_rate_volatility_across_repeats() -> None:
    rows = [
        _opening_row(repeat_index=0, recalled_final="1"),
        _opening_row(repeat_index=1, recalled_final="0"),
    ]
    volatility = recall_rate_volatility(rows)
    assert volatility["min"] == 0.0
    assert volatility["max"] == 1.0
    assert volatility["mean"] == 0.5


def test_disagreement_rows_flags_scorer_mismatch() -> None:
    rows = [
        {"recalled_a": "1", "recalled_b": "1"},
        {"recalled_a": "1", "recalled_b": "0"},
    ]
    flagged = disagreement_rows(rows, [("recalled_a", "recalled_b")])
    assert len(flagged) == 1
    assert flagged[0]["recalled_b"] == "0"


def test_summarize_attempts_engineering_metrics() -> None:
    attempts = [
        {
            "status": "SUCCEEDED", "duration_ms": 100,
            "unit_price_snapshot_json": {"per_image": 0.04},
            "usage_json": {"image_count": 1},
        },
        {"status": "FAILED", "duration_ms": None},
    ]
    summary = summarize_attempts(attempts)
    assert summary["attempt_count"] == 2
    assert summary["success_rate"] == 0.5
    assert summary["p95_duration_ms"] == 100
    assert summary["mean_cost"] == pytest.approx(0.04)


def test_summarize_attempts_supports_token_pricing_for_quality_vlm() -> None:
    summary = summarize_attempts(
        [
            {
                "status": "SUCCEEDED",
                "duration_ms": 100,
                "unit_price_snapshot_json": {
                    "per_input_token": 0.0000012,
                    "per_output_token": 0.0000072,
                },
                "usage_json": {"input_tokens": 1_000, "output_tokens": 100},
            }
        ]
    )

    assert summary["mean_cost"] == pytest.approx(0.00192)


def test_local_dir_storage_relative_path_yields_file_uri(tmp_path, monkeypatch) -> None:
    # 相对 --out(用户实跑形态):as_uri 需绝对路径,put_bytes 须 resolve
    monkeypatch.chdir(tmp_path)
    storage = LocalDirStorage("runs/x/assets")
    stored = storage.put_bytes("render-jobs/j/control-maps/s/1.png", "image/png", b"x")
    assert stored.url.startswith("file://")
    assert (tmp_path / "runs/x/assets/render-jobs/j/control-maps/s/1.png").exists()


def test_retrying_renderer_succeeds_after_transient_failures() -> None:
    from app.integrations.ai_render.base import AiRenderError
    from scripts.eval_lib import RetryingRenderer

    class Flaky:
        def __init__(self) -> None:
            self.calls = 0

        def render_scene(self, request):
            self.calls += 1
            if self.calls < 3:
                raise AiRenderError("failed with status 429")
            return "ok"

    inner = Flaky()
    renderer = RetryingRenderer(inner, retries=3, pace_s=0.0, backoff_s=0.0)
    assert renderer.render_scene(object()) == "ok"
    assert inner.calls == 3  # 2 次失败 + 第 3 次成功


def test_retrying_renderer_raises_after_exhausting_retries() -> None:
    from app.integrations.ai_render.base import AiRenderError
    from scripts.eval_lib import RetryingRenderer

    class AlwaysFails:
        def render_scene(self, request):
            raise AiRenderError("failed with status 429")

    renderer = RetryingRenderer(AlwaysFails(), retries=2, pace_s=0.0, backoff_s=0.0)
    with pytest.raises(AiRenderError, match="429"):
        renderer.render_scene(object())


def test_run_eval_batch_fake_smoke(tmp_path) -> None:
    fixture = load_fixture(SAMPLE_FIXTURE)
    result = run_eval_batch(
        [fixture],
        FakeRenderer(),
        LocalDirStorage(tmp_path),
        repeats=2,
        model_snapshot={"protocol": "ali_multimodal", "model": "wan2.7-image-pro",
                        "unit_price": {"per_image": 0.04}},
    )

    # 1 房间 × 2 重复 = 2 attempts / 2 scene 行;2 可见开口 × 2 重复 = 4 opening 行
    assert len(result.attempts) == 2
    assert len(result.scene_rows) == 2
    assert len(result.opening_rows) == 4
    assert all(a["status"] == "SUCCEEDED" for a in result.attempts)
    # 产物落盘(控制图 + 生成图)
    assert list(tmp_path.rglob("*.png"))

    engineering = summarize_attempts(result.attempts)
    assert engineering["success_rate"] == 1.0
    assert engineering["mean_cost"] == pytest.approx(0.04)


@pytest.mark.parametrize("change", ["missing", "structure", "camera"])
def test_eval_rejects_missing_or_stale_frozen_input_before_render(tmp_path, change):
    fixture = load_fixture(SAMPLE_FIXTURE)
    if change == "missing":
        fixture.pop("frozen_scene_specs")
    elif change == "structure":
        fixture["rooms"][0]["area"] += 1
    else:
        fixture["cameras"]["living"]["fov_horizontal_deg"] += 1

    class MustNotRender:
        def render_scene(self, request):
            raise AssertionError("不一致的冻结输入不得提交模型")

    with pytest.raises(ValueError, match="frozen_scene_specs|不一致"):
        run_eval_batch([fixture], MustNotRender(), LocalDirStorage(tmp_path))
