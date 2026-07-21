"""RENDER-001 step 9: blind gallery export is deterministic and sealed."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.export_blind_pbr_gallery import export_gallery
from scripts.renderer_spike.metrics import DEFAULT_SCHEDULE_SEED


def _write_fake_run(root: Path) -> None:
    cas = root / "cas" / "by-hash"
    cas.mkdir(parents=True)
    digests = {
        ("blender", "living-rect-openings"): "aa" * 32,
        ("three", "living-rect-openings"): "bb" * 32,
        ("blender", "living-l-shape"): "cc" * 32,
        ("three", "living-l-shape"): "dd" * 32,
    }
    rows = []
    for i, ((cand, fix), digest) in enumerate(digests.items()):
        (cas / digest).write_bytes(f"png-{cand}-{fix}".encode())
        rows.append(
            {
                "event": "run_result",
                "phase": "formal",
                "concurrency": 1,
                "ok": True,
                "repeat_index": 0,
                "candidate_id": cand,
                "fixture_id": fix,
                "run_id": f"r-{i}",
                "package_content_hash": "0" * 64,
                "cas_files": {"pbr_base.png": digest},
            }
        )
    (root / "metrics.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n",
        encoding="utf-8",
    )


def test_blind_gallery_seed_stable(tmp_path: Path) -> None:
    run = tmp_path / "run"
    _write_fake_run(run)
    out_a = tmp_path / "out-a"
    out_b = tmp_path / "out-b"
    a = export_gallery(run_root=run, out_root=out_a, seed=DEFAULT_SCHEDULE_SEED)
    export_gallery(run_root=run, out_root=out_b, seed=DEFAULT_SCHEDULE_SEED)
    assert a["panel_count"] == 4
    reveal_a = json.loads((out_a / "reveal-key.json").read_text(encoding="utf-8"))
    reveal_b = json.loads((out_b / "reveal-key.json").read_text(encoding="utf-8"))
    assert reveal_a["panels"] == reveal_b["panels"]
    index = json.loads((out_a / "gallery-index.json").read_text(encoding="utf-8"))
    # Public index must not leak candidate ids.
    blob = json.dumps(index)
    assert "blender" not in blob
    assert "three" not in blob
    assert (out_a / "scores-template.csv").is_file()
    assert (out_a / "gallery" / "S01.png").is_file()
