from __future__ import annotations

from pathlib import Path

import pytest

from scripts.run_q3_shadow_pilot import (
    Q3PilotRunError,
    _FakeQualityAdapter,
    _positive_price,
    _read_cases,
)


def test_pilot_manifest_expands_to_exactly_thirty_fixture_backed_outputs() -> None:
    manifest = Path(__file__).resolve().parents[2] / "eval/manifests/q3-pilot-30-v1.json"

    cases = _read_cases(manifest)

    assert len(cases) == 30
    assert len({(case.case_id, case.output_index) for case in cases}) == 30
    assert all(case.fixture_path.exists() for case in cases)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        (0, False),
        ("0", False),
        ({"per_image": 0}, False),
        ({"per_image": "0.02"}, True),
        ("0.01", True),
    ],
)
def test_real_pilot_cost_gate_rejects_zero_or_missing_prices(value: object, expected: bool) -> None:
    assert _positive_price(value) is expected


def test_pilot_manifest_rejects_the_wrong_output_count(tmp_path: Path) -> None:
    manifest = tmp_path / "pilot.json"
    manifest.write_text(
        '{"schema_version":"eval-manifest-v1","cases":[]}', encoding="utf-8"
    )

    with pytest.raises(Q3PilotRunError, match="30"):
        _read_cases(manifest)


def test_fake_quality_adapter_returns_a_receipted_q3_result() -> None:
    request = type("Request", (), {"images": (1, 2, 3, 4)})()

    result = _FakeQualityAdapter().evaluate(request)

    assert result.report.decision == "PASS"
    assert result.response_hash
