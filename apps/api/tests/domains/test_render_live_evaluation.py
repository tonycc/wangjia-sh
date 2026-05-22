import json
from datetime import UTC, datetime

from app.domains.rendering.live_evaluation import (
    RenderEvaluationCase,
    evaluate_render_result,
    write_evaluation_report,
)
from app.integrations.ai_render.base import AiRenderResult


def test_live_evaluation_writes_json_and_markdown_report(tmp_path) -> None:
    image_path = tmp_path / "living-room-modern-minimal.png"
    image_path.write_bytes(b"fake-image-bytes")
    case = RenderEvaluationCase(
        case_id="living-room-modern-minimal",
        room_type="living_room",
        style_code="modern_minimal",
        label="Living room modern minimal",
        layout_constraints=(
            "Keep 5 structural wall segment(s) as hard room boundaries.",
            "Preserve opening layout: 1 door(s), 1 window(s), 1 opening(s).",
        ),
    )

    record = evaluate_render_result(
        case=case,
        result=AiRenderResult(
            image_url="token-plan://images/request-001",
            image_bytes=b"fake-image-bytes",
            mime_type="image/png",
            width=1024,
            height=1024,
            provider_request_id="request-001",
        ),
        image_path=image_path,
        expected_width=1024,
        expected_height=1024,
    )

    report = write_evaluation_report(
        output_dir=tmp_path,
        generated_at=datetime(2026, 5, 20, 12, 0, tzinfo=UTC),
        records=[record],
    )

    assert record.passed is True
    assert report.json_path == tmp_path / "report.json"
    assert report.markdown_path == tmp_path / "report.md"

    payload = json.loads(report.json_path.read_text())
    assert payload["generated_at"] == "2026-05-20T12:00:00+00:00"
    assert payload["results"][0]["case_id"] == "living-room-modern-minimal"
    assert payload["results"][0]["passed"] is True
    assert payload["results"][0]["layout_constraints"] == [
        "Keep 5 structural wall segment(s) as hard room boundaries.",
        "Preserve opening layout: 1 door(s), 1 window(s), 1 opening(s).",
    ]
    assert payload["results"][0]["checks"][0]["name"] == "image_file_saved"

    markdown = report.markdown_path.read_text()
    assert "Real Render Evaluation Report" in markdown
    assert "Manual review checklist" in markdown
    assert "Living room modern minimal" in markdown
    assert "Floor-plan constraints" in markdown
    assert "Keep 5 structural wall segment(s)" in markdown


def test_live_evaluation_collects_failed_checks(tmp_path) -> None:
    case = RenderEvaluationCase(
        case_id="bad-asset",
        room_type="living_room",
        style_code="modern_minimal",
        label="Bad asset",
    )

    record = evaluate_render_result(
        case=case,
        result=AiRenderResult(
            image_url="token-plan://images/missing-provider-id",
            image_bytes=None,
            mime_type="application/octet-stream",
            width=512,
            height=1024,
            provider_request_id="",
        ),
        image_path=tmp_path / "missing.png",
        expected_width=1024,
        expected_height=1024,
    )

    failed_check_names = [check.name for check in record.checks if not check.passed]

    assert record.passed is False
    assert failed_check_names == [
        "image_file_saved",
        "image_bytes_present",
        "mime_type_supported",
        "dimensions_match",
        "provider_request_id_present",
    ]
