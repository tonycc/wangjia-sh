"""夹具采集(OPT1-9):酷家乐结构 → 剥离身份字段 → 落 eval/fixtures/。

两种来源:DB 缓存(kujiale_structures,无需凭据)或实时 adapter。夹具只取几何四字段
(rooms/walls/openings/elements),身份信息(plan_id/城市/小区名)在 FloorPlanSnapshot 侧,
不带即脱敏;alias 由人工指定、不回写 plan_id。正式基线夹具提交 git(纯文本 JSON,量小)。

    # 枚举缓存户型(含分层提示:房间数/凹形房间数/开口数)
    uv run python scripts/build_eval_fixture.py --list

    # 从缓存建夹具(推荐)
    uv run python scripts/build_eval_fixture.py --from-cache \\
        --plan-id <id> --alias lshape-3br-01 --layout l_shape

    # 从实时 adapter 建(需酷家乐凭据)
    uv run python scripts/build_eval_fixture.py --plan-id <id> --alias a1 --layout convex
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import assert_fixture_desensitized, fixture_to_spatial_model  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"
LAYOUTS = ("convex", "l_shape", "u_shape", "complex")


def _is_convex(polygon: list) -> bool:
    n = len(polygon)
    if n < 4:
        return True
    sign = 0
    for i in range(n):
        a, b, c = polygon[i], polygon[(i + 1) % n], polygon[(i + 2) % n]
        cross = (b.x - a.x) * (c.y - b.y) - (b.y - a.y) * (c.x - b.x)
        if abs(cross) < 1e-9:
            continue
        s = 1 if cross > 0 else -1
        if sign == 0:
            sign = s
        elif s != sign:
            return False
    return True


def _geometry_from_cache(structure) -> dict:
    return {
        "rooms": structure.rooms or [],
        "walls": structure.walls or [],
        "openings": structure.openings or [],
        "elements": structure.elements or [],
    }


def _list_cache(session) -> None:
    from sqlalchemy import select

    from app.db import models as db_models

    rows = session.scalars(select(db_models.KujialeStructure)).all()
    if not rows:
        print("缓存为空(kujiale_structures 无行)")
        return
    print(f"{'plan_id':24} rooms concave openings  (分层提示:concave>0 偏 l/u/complex)")
    for structure in rows:
        try:
            model = fixture_to_spatial_model(_geometry_from_cache(structure))
            concave = sum(1 for room in model.rooms if not _is_convex(room.polygon))
            print(
                f"{structure.plan_id:24} {len(model.rooms):5} {concave:7} {len(model.openings):8}"
            )
        except Exception as error:  # noqa: BLE001 — 列举时坏数据不中断其余
            print(f"{structure.plan_id:24} 构建失败: {type(error).__name__}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a desensitized eval fixture")
    parser.add_argument("--list", action="store_true", help="枚举缓存户型并退出")
    parser.add_argument("--from-cache", action="store_true", help="从 DB 缓存建(无需凭据)")
    parser.add_argument("--plan-id")
    parser.add_argument("--alias")
    parser.add_argument("--layout", choices=LAYOUTS)
    parser.add_argument("--rooms-summary", default="")
    args = parser.parse_args()

    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        if args.list:
            _list_cache(session)
            return

        if not (args.plan_id and args.alias and args.layout):
            parser.error("需 --plan-id/--alias/--layout(或 --list 枚举)")

        if args.from_cache:
            from sqlalchemy import select

            from app.db import models as db_models

            structure = session.scalar(
                select(db_models.KujialeStructure).where(
                    db_models.KujialeStructure.plan_id == args.plan_id
                )
            )
            if structure is None:
                raise SystemExit(f"缓存中无 plan_id={args.plan_id} 的结构")
            geometry = _geometry_from_cache(structure)
            source = "kujiale_cache"
        else:
            from app.core.runtime_config import get_effective_config
            from app.integrations.kujiale.factory import build_kujiale_adapter

            adapter = build_kujiale_adapter(get_effective_config(session))
            mesh = adapter.get_structure_mesh(args.plan_id)
            geometry = {
                "rooms": mesh.roomInfoList, "walls": mesh.wallProfile,
                "openings": mesh.holeInfoList, "elements": mesh.elementMeshInfoList,
            }
            source = "kujiale_real"
    finally:
        session.close()

    fixture = {
        "alias": args.alias,
        "strata": {"layout": args.layout, "rooms_summary": args.rooms_summary},
        "meta": {"source": source, "built_at": datetime.now(UTC).isoformat()},
        **geometry,
    }
    assert_fixture_desensitized(fixture)  # 采集期即断言,防止上游字段泄漏身份
    # 二次确认:构建后至少一个语义有效房间(否则夹具无评测价值)
    if not fixture_to_spatial_model(fixture).rooms:
        raise SystemExit(f"plan_id={args.plan_id} 构建后无有效房间,拒绝写入")

    target = FIXTURES_DIR / f"{args.alias}.json"
    target.write_text(
        json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[eval] fixture -> {target}")


if __name__ == "__main__":
    main()
