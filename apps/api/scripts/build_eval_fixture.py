"""夹具采集(OPT1-9):经真实酷家乐 adapter 拉结构 → 剥离身份字段 → 落 eval/fixtures/。

    uv run python scripts/build_eval_fixture.py \\
        --plan-id <id> --alias lshape-3br-01 --layout l_shape

凭据取 runtime config（与生产同链路）。采集本身是运营动作（需人工在酷家乐选型），
本脚本是工具；正式基线夹具就位后提交 git（纯文本 JSON，量小、已脱敏）。
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import assert_fixture_desensitized  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"
LAYOUTS = ("convex", "l_shape", "u_shape", "complex")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a desensitized eval fixture")
    parser.add_argument("--plan-id", required=True)
    parser.add_argument("--alias", required=True)
    parser.add_argument("--layout", choices=LAYOUTS, required=True)
    parser.add_argument("--rooms-summary", default="")
    args = parser.parse_args()

    from app.core.runtime_config import get_effective_config
    from app.db.session import SessionLocal
    from app.integrations.kujiale.factory import build_kujiale_adapter

    session = SessionLocal()
    try:
        adapter = build_kujiale_adapter(get_effective_config(session))
        mesh = adapter.get_structure_mesh(args.plan_id)
    finally:
        session.close()

    # 只取几何四字段——身份信息(plan_id/城市/小区名)在 FloorPlanSnapshot 侧,不带即脱敏
    fixture = {
        "alias": args.alias,
        "strata": {"layout": args.layout, "rooms_summary": args.rooms_summary},
        "meta": {
            "source": "kujiale_real",
            "pulled_at": datetime.now(UTC).isoformat(),
        },
        "rooms": mesh.roomInfoList,
        "walls": mesh.wallProfile,
        "openings": mesh.holeInfoList,
        "elements": mesh.elementMeshInfoList,
    }
    assert_fixture_desensitized(fixture)  # 采集期即断言,防止上游字段泄漏身份

    target = FIXTURES_DIR / f"{args.alias}.json"
    target.write_text(
        json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[eval] fixture -> {target}")


if __name__ == "__main__":
    main()
