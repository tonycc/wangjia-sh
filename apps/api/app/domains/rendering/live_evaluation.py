from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.integrations.ai_render.base import AiRenderResult

SUPPORTED_IMAGE_MIME_TYPES = frozenset({"image/jpeg", "image/jpg", "image/png", "image/webp"})

MANUAL_REVIEW_CHECKLIST = (
    "Layout follows floor plan and control-map constraints when provided.",
    "Walls, doors, windows, and main openings are visually plausible.",
    "Room type and furniture choices match the requested scene.",
    "Style, materials, and color palette match the style code.",
    "No text, watermark, people, or obvious generation artifacts.",
    "Image is usable as a customer-facing preview.",
)


@dataclass(frozen=True)
class RenderEvaluationCase:
    case_id: str
    room_type: str
    style_code: str
    label: str
    layout_constraints: tuple[str, ...] = ()


@dataclass(frozen=True)
class RenderEvaluationCheck:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class RenderEvaluationRecord:
    case_id: str
    label: str
    room_type: str
    style_code: str
    image_url: str
    image_path: Path
    mime_type: str
    width: int
    height: int
    size_bytes: int
    provider_request_id: str
    layout_constraints: tuple[str, ...]
    checks: tuple[RenderEvaluationCheck, ...]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    def to_dict(self) -> dict:
        return {
            "case_id": self.case_id,
            "label": self.label,
            "room_type": self.room_type,
            "style_code": self.style_code,
            "image_url": self.image_url,
            "image_path": str(self.image_path),
            "mime_type": self.mime_type,
            "width": self.width,
            "height": self.height,
            "size_bytes": self.size_bytes,
            "provider_request_id": self.provider_request_id,
            "layout_constraints": list(self.layout_constraints),
            "passed": self.passed,
            "checks": [
                {"name": check.name, "passed": check.passed, "detail": check.detail}
                for check in self.checks
            ],
        }


@dataclass(frozen=True)
class RenderEvaluationReport:
    json_path: Path
    markdown_path: Path


DEFAULT_EVALUATION_CASES = (
    RenderEvaluationCase(
        case_id="living-room-modern-minimal",
        room_type="living_room",
        style_code="modern_minimal",
        label="Living room modern minimal",
        layout_constraints=(
            "Target room from floor plan: 客餐厅, type living_room, area 28.4 sqm, "
            "approximate footprint 6.4m x 5.2m.",
            "Keep 2 structural wall segment(s) as hard room boundaries.",
            "Preserve opening layout: 1 door(s), 1 window(s), 0 opening(s).",
            "Avoid covering fixed structural elements: 1 beam, 1 column.",
        ),
    ),
    RenderEvaluationCase(
        case_id="master-bedroom-warm-wood",
        room_type="master_bedroom",
        style_code="warm_wood",
        label="Master bedroom warm wood",
        layout_constraints=(
            "Target room from floor plan: 主卧, type bedroom, area 15.2 sqm.",
            "Keep 2 structural wall segment(s) as hard room boundaries.",
            "Preserve opening layout: 1 door(s), 1 window(s), 0 opening(s).",
            "Avoid covering fixed structural elements: 1 beam, 1 column.",
        ),
    ),
    RenderEvaluationCase(
        case_id="living-room-light-luxury",
        room_type="living_room",
        style_code="light_luxury",
        label="Living room light luxury",
        layout_constraints=(
            "Target room from floor plan: 客餐厅, type living_room, area 28.4 sqm, "
            "approximate footprint 6.4m x 5.2m.",
            "Keep 2 structural wall segment(s) as hard room boundaries.",
            "Preserve opening layout: 1 door(s), 1 window(s), 0 opening(s).",
            "Avoid covering fixed structural elements: 1 beam, 1 column.",
        ),
    ),
)


def evaluate_render_result(
    *,
    case: RenderEvaluationCase,
    result: AiRenderResult,
    image_path: Path,
    expected_width: int,
    expected_height: int,
) -> RenderEvaluationRecord:
    resolved_image_path = image_path.resolve()
    image_file_size = resolved_image_path.stat().st_size if resolved_image_path.exists() else 0
    size_bytes = image_file_size or (len(result.image_bytes) if result.image_bytes else 0)
    normalized_mime_type = result.mime_type.split(";", maxsplit=1)[0].strip().lower()
    checks = (
        RenderEvaluationCheck(
            name="image_file_saved",
            passed=image_file_size > 0,
            detail=f"saved file size: {image_file_size} bytes",
        ),
        RenderEvaluationCheck(
            name="image_bytes_present",
            passed=bool(result.image_bytes),
            detail=f"adapter returned {len(result.image_bytes) if result.image_bytes else 0} bytes",
        ),
        RenderEvaluationCheck(
            name="mime_type_supported",
            passed=normalized_mime_type in SUPPORTED_IMAGE_MIME_TYPES,
            detail=f"mime type: {result.mime_type}",
        ),
        RenderEvaluationCheck(
            name="dimensions_match",
            passed=result.width == expected_width and result.height == expected_height,
            detail=(
                f"actual dimensions: {result.width}x{result.height}, "
                f"expected: {expected_width}x{expected_height}"
            ),
        ),
        RenderEvaluationCheck(
            name="provider_request_id_present",
            passed=bool(result.provider_request_id.strip()),
            detail=f"provider request id: {result.provider_request_id or '<empty>'}",
        ),
    )
    return RenderEvaluationRecord(
        case_id=case.case_id,
        label=case.label,
        room_type=case.room_type,
        style_code=case.style_code,
        image_url=result.image_url,
        image_path=resolved_image_path,
        mime_type=result.mime_type,
        width=result.width,
        height=result.height,
        size_bytes=size_bytes,
        provider_request_id=result.provider_request_id,
        layout_constraints=case.layout_constraints,
        checks=checks,
    )


def write_evaluation_report(
    *,
    output_dir: Path,
    generated_at: datetime,
    records: list[RenderEvaluationRecord],
) -> RenderEvaluationReport:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "report.json"
    markdown_path = output_dir / "report.md"
    payload = {
        "generated_at": generated_at.isoformat(),
        "output_dir": str(output_dir.resolve()),
        "total": len(records),
        "passed": sum(1 for record in records if record.passed),
        "failed": sum(1 for record in records if not record.passed),
        "manual_review_checklist": list(MANUAL_REVIEW_CHECKLIST),
        "results": [record.to_dict() for record in records],
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown_path.write_text(
        _build_markdown_report(generated_at=generated_at, output_dir=output_dir, records=records),
        encoding="utf-8",
    )
    return RenderEvaluationReport(json_path=json_path, markdown_path=markdown_path)


def _build_markdown_report(
    *,
    generated_at: datetime,
    output_dir: Path,
    records: list[RenderEvaluationRecord],
) -> str:
    lines = [
        "# Real Render Evaluation Report",
        "",
        f"- Generated at: `{generated_at.isoformat()}`",
        f"- Output directory: `{output_dir.resolve()}`",
        f"- Total cases: `{len(records)}`",
        f"- Passed automatic checks: `{sum(1 for record in records if record.passed)}`",
        "",
        "## Results",
        "",
        "| Case | Room | Style | Size | Bytes | Auto checks | Image |",
        "| --- | --- | --- | --- | ---: | --- | --- |",
    ]
    for record in records:
        status = "PASS" if record.passed else "FAIL"
        lines.append(
            "| "
            f"{record.label} | "
            f"{record.room_type} | "
            f"{record.style_code} | "
            f"{record.width}x{record.height} | "
            f"{record.size_bytes} | "
            f"{status} | "
            f"`{record.image_path}` |"
        )

    lines.extend(["", "## Manual review checklist", ""])
    lines.extend(f"- [ ] {item}" for item in MANUAL_REVIEW_CHECKLIST)
    lines.extend(["", "## Floor-plan constraints", ""])
    for record in records:
        lines.append(f"### {record.label}")
        lines.append("")
        if record.layout_constraints:
            lines.extend(f"- {constraint}" for constraint in record.layout_constraints)
        else:
            lines.append("- No explicit layout constraints were attached.")
        lines.append("")
    lines.extend(["", "## Automatic check details", ""])
    for record in records:
        lines.append(f"### {record.label}")
        lines.append("")
        for check in record.checks:
            marker = "PASS" if check.passed else "FAIL"
            lines.append(f"- {marker} `{check.name}`: {check.detail}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
