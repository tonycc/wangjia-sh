from pathlib import Path

import pytest

from scripts.score_eval_vlm import (
    agreement,
    build_judge_prompt,
    fill_opening_rows,
    fill_scene_row,
    parse_judgement,
    room_index_map,
    scene_image_paths,
)


def test_parse_judgement_plain_json() -> None:
    text = (
        '{"openings":[{"recalled":1,"orientation":"right"}],'
        '"false_generated":2,"fidelity":4,"aesthetics":3}'
    )
    parsed = parse_judgement(text)
    assert parsed["openings"] == [{"recalled": 1, "orientation": "right"}]
    assert parsed["false_generated"] == 2
    assert parsed["fidelity"] == 4
    assert parsed["aesthetics"] == 3


def test_parse_judgement_tolerates_markdown_fence_and_noise() -> None:
    text = '这是判断:\n```json\n{"openings":[{"recalled":"yes","orientation":"LEFT"}]}\n```\n'
    parsed = parse_judgement(text)
    # 归一化 truthy + 小写
    assert parsed["openings"] == [{"recalled": 1, "orientation": "left"}]


def test_parse_judgement_invalid_orientation_becomes_absent() -> None:
    parsed = parse_judgement('{"openings":[{"recalled":0,"orientation":"沙发"}]}')
    assert parsed["openings"] == [{"recalled": 0, "orientation": "absent"}]


def test_parse_judgement_raises_without_json() -> None:
    with pytest.raises(ValueError, match="no JSON"):
        parse_judgement("模型拒答,无 JSON")


def test_fill_opening_rows_recall_and_orientation() -> None:
    rows = [
        {"expected_orientation": "right"},
        {"expected_orientation": "left"},
        {"expected_orientation": "front"},
    ]
    judged = [
        {"recalled": 1, "orientation": "right"},   # 召回且方位对
        {"recalled": 1, "orientation": "right"},   # 召回但方位错(期望 left)
        {"recalled": 0, "orientation": "absent"},  # 未召回
    ]
    fill_opening_rows(rows, judged)
    assert (rows[0]["recalled_final"], rows[0]["orientation_ok_final"]) == (1, 1)
    assert (rows[1]["recalled_final"], rows[1]["orientation_ok_final"]) == (1, 0)
    assert (rows[2]["recalled_final"], rows[2]["orientation_ok_final"]) == (0, 0)
    assert rows[0]["observed_norm_x_final"] == ""  # VLM 不给精确坐标


def test_fill_scene_row() -> None:
    row: dict = {}
    fill_scene_row(row, {"false_generated": 1, "fidelity": 5, "aesthetics": 4})
    assert row["false_generated_final"] == 1
    assert row["fidelity_final"] == 5
    assert row["aesthetics_final"] == 4


def test_agreement_computes_recall_and_orientation_match() -> None:
    human = [
        {"fixture_alias": "f", "room_id": "r", "repeat_index": "0", "opening_id": "o1",
         "recalled_a": "1", "orientation_ok_a": "1"},
        {"fixture_alias": "f", "room_id": "r", "repeat_index": "0", "opening_id": "o2",
         "recalled_a": "1", "orientation_ok_a": "0"},
    ]
    vlm = [
        {"fixture_alias": "f", "room_id": "r", "repeat_index": "0", "opening_id": "o1",
         "recalled_final": "1", "orientation_ok_final": "1"},   # 全一致
        {"fixture_alias": "f", "room_id": "r", "repeat_index": "0", "opening_id": "o2",
         "recalled_final": "0", "orientation_ok_final": "0"},   # 召回不一致,方位一致
    ]
    result = agreement(human, vlm)
    assert result["compared"] == 2
    assert result["recall_agreement"] == 0.5
    assert result["orientation_agreement"] == 1.0


def test_build_judge_prompt_style_and_openings() -> None:
    expected = [{"kind": "door", "expected_orientation": "right"}]
    semantic = build_judge_prompt("semantic", expected)
    assert "蓝色块=门" in semantic
    assert "door" in semantic and "right" in semantic
    lineart = build_judge_prompt("lineart", expected)
    assert "线框" in lineart


def test_room_index_map_matches_enumerate_order() -> None:
    mapping = room_index_map("sample-convex-01")
    assert mapping == {"living": 0}


def test_score_run_fills_csvs_with_mocked_vlm(tmp_path, monkeypatch) -> None:
    import argparse
    import csv
    import json

    from scripts import score_eval_vlm
    from scripts.eval_lib import OPENING_SCORE_COLUMNS, SCENE_SCORE_COLUMNS

    run = tmp_path / "run"
    (run).mkdir()
    (run / "run.json").write_text(json.dumps({"control_style": "semantic"}), encoding="utf-8")
    # sample-convex-01 的 room "living" 在场景序 0
    alias, room = "sample-convex-01", "living"

    def _csv(path, cols, rows):
        with open(path, "w", newline="", encoding="utf-8") as h:
            w = csv.DictWriter(h, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, "") for c in cols})

    _csv(run / "scores-openings.csv", OPENING_SCORE_COLUMNS, [
        {"fixture_alias": alias, "room_id": room, "repeat_index": "0",
         "opening_id": "d1", "kind": "door", "expected_orientation": "right"},
        {"fixture_alias": alias, "room_id": room, "repeat_index": "0",
         "opening_id": "w1", "kind": "window", "expected_orientation": "left"},
    ])
    _csv(run / "scores-scenes.csv", SCENE_SCORE_COLUMNS, [
        {"fixture_alias": alias, "room_id": room, "repeat_index": "0"},
    ])
    # dummy 控制图 + 产出图
    for kind in ("control-maps", "scenes"):
        d = run / "assets" / "render-jobs" / f"{alias}-r0" / kind / f"{alias}-r0-s0"
        d.mkdir(parents=True)
        (d / "1.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    monkeypatch.setattr(
        score_eval_vlm, "call_vlm",
        lambda *a, **k: '{"openings":[{"recalled":1,"orientation":"right"},'
        '{"recalled":0,"orientation":"absent"}],"false_generated":1,"fidelity":4,"aesthetics":5}',
    )
    args = argparse.Namespace(
        run=str(run), out=str(run), vlm_endpoint="x", vlm_model="m", vlm_api_key="k",
        sleep=0.0, retries=0,
    )
    score_eval_vlm.score_run(args)

    scored = list(csv.DictReader(open(run / "scores-openings-vlm.csv", encoding="utf-8")))
    assert scored[0]["recalled_final"] == "1" and scored[0]["orientation_ok_final"] == "1"
    assert scored[1]["recalled_final"] == "0" and scored[1]["orientation_ok_final"] == "0"
    scene = list(csv.DictReader(open(run / "scores-scenes-vlm.csv", encoding="utf-8")))
    assert scene[0]["fidelity_final"] == "4" and scene[0]["false_generated_final"] == "1"


def test_scene_image_paths() -> None:
    control, render = scene_image_paths(Path("runs/L2"), "cache-l-3r-01", 0, 2)
    assert control == Path(
        "runs/L2/assets/render-jobs/cache-l-3r-01-r0/control-maps/cache-l-3r-01-r0-s2/1.png"
    )
    assert render == Path(
        "runs/L2/assets/render-jobs/cache-l-3r-01-r0/scenes/cache-l-3r-01-r0-s2/1.png"
    )
