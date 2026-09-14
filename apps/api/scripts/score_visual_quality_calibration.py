"""校验视觉质量样例矩阵并输出离线校准摘要。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domains.rendering.visual_quality_calibration import (
    build_visual_quality_calibration_summary,
)  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("eval/manifests/render-visual-quality-calibration-v1.json"),
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    api_root = Path(__file__).resolve().parents[1]
    repository_root = api_root.parents[1]
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    summary = build_visual_quality_calibration_summary(
        manifest,
        repository_root=repository_root,
    )
    rendered = json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
