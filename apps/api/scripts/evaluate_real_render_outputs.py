import argparse
import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.core.config import get_settings  # noqa: E402
from app.domains.rendering.live_evaluation import (  # noqa: E402
    DEFAULT_EVALUATION_CASES,
    evaluate_render_result,
    write_evaluation_report,
)
from app.integrations.ai_render.base import AiRenderRequest  # noqa: E402
from app.workers.tasks import build_ai_renderer  # noqa: E402


def main() -> None:
    args = parse_args()
    base_settings = get_settings()
    api_key = (base_settings.openai_api_key or "").strip().strip("\"'“”‘’")
    if not api_key:
        raise SystemExit("AI_INTERIOR_OPENAI_API_KEY is required for real render evaluation")

    settings = base_settings.model_copy(
        update={"ai_renderer_mode": "openai", "openai_api_key": api_key}
    )
    expected_width, expected_height = parse_image_size(settings.openai_image_size)
    output_dir = args.output_dir or Path(
        tempfile.mkdtemp(prefix="wangjia-sh-o15-render-eval-")
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    renderer = build_ai_renderer(settings)
    job_id = f"o15-eval-{uuid4()}"
    cases = list(DEFAULT_EVALUATION_CASES[: args.max_cases])
    records = []
    for case in cases:
        result = renderer.render_scene(
            AiRenderRequest(
                job_id=job_id,
                scene_id=case.case_id,
                room_type=case.room_type,
                style_code=case.style_code,
                layout_constraints=list(case.layout_constraints),
            )
        )
        image_path = output_dir / f"{case.case_id}{image_extension(result.mime_type)}"
        if result.image_bytes:
            image_path.write_bytes(result.image_bytes)
        records.append(
            evaluate_render_result(
                case=case,
                result=result,
                image_path=image_path,
                expected_width=expected_width,
                expected_height=expected_height,
            )
        )

    report = write_evaluation_report(
        output_dir=output_dir,
        generated_at=datetime.now(UTC),
        records=records,
    )
    print(
        json.dumps(
            {
                "output_dir": str(output_dir.resolve()),
                "report_json": str(report.json_path.resolve()),
                "report_markdown": str(report.markdown_path.resolve()),
                "total": len(records),
                "passed": sum(1 for record in records if record.passed),
                "failed": sum(1 for record in records if not record.passed),
                "results": [
                    {
                        "case_id": record.case_id,
                        "image_path": str(record.image_path),
                        "mime_type": record.mime_type,
                        "dimensions": f"{record.width}x{record.height}",
                        "size_bytes": record.size_bytes,
                        "provider_request_id": record.provider_request_id,
                        "layout_constraint_count": len(record.layout_constraints),
                        "passed": record.passed,
                    }
                    for record in records
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a small real-image render evaluation report."
    )
    parser.add_argument(
        "--max-cases",
        type=int,
        default=2,
        help="Maximum number of built-in evaluation cases to run.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory for generated images and reports. Defaults to a temp directory.",
    )
    args = parser.parse_args()
    if args.max_cases < 1:
        raise SystemExit("--max-cases must be at least 1")
    if args.max_cases > len(DEFAULT_EVALUATION_CASES):
        raise SystemExit(f"--max-cases cannot exceed {len(DEFAULT_EVALUATION_CASES)}")
    return args


def parse_image_size(value: str) -> tuple[int, int]:
    separator = "x" if "x" in value else "*"
    if separator not in value:
        return 1024, 1024
    width, height = value.split(separator, maxsplit=1)
    try:
        return int(width), int(height)
    except ValueError:
        return 1024, 1024


def image_extension(mime_type: str) -> str:
    normalized = mime_type.split(";", maxsplit=1)[0].strip().lower()
    if normalized == "image/png":
        return ".png"
    if normalized == "image/webp":
        return ".webp"
    if normalized in {"image/jpeg", "image/jpg"}:
        return ".jpg"
    return ".bin"


if __name__ == "__main__":
    main()
