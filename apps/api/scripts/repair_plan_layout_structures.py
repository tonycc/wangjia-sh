#!/usr/bin/env python3
"""让已保存的运营户型布局重新匹配本地结构，默认只读统计。

在 apps/api 下执行，沿用当前 .env 的数据库配置：
    .venv/bin/python scripts/repair_plan_layout_structures.py
确认统计结果后追加 --apply 写入。可重复执行，已校正的户型不会再次改动。

每个户型以最近更新的布局为准：找到它保存时对应的结构快照，统一格式后写回本地结构，
再把该布局的结构哈希改为与之一致。布局内容、版本和更新时间都不变，也不删除任何布局。
其余布局保留原哈希；只有占用了目标哈希的旧布局会换成不匹配任何结构的哈希。
找不到对应快照或快照无效的户型跳过并列入报告。每个户型单独提交，中断后重新执行即可。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import FloorPlanSnapshot, StructureSnapshot  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.floorplans.openings import canonical_openings  # noqa: E402
from app.domains.floorplans.room_contours import canonical_room_contours  # noqa: E402
from app.domains.floorplans.service import FloorPlanService, lock_plan_structure  # noqa: E402
from app.domains.ops_plan_layouts.models import OpsPlanLayout  # noqa: E402
from app.domains.ops_plan_layouts.service import StructureHash  # noqa: E402
from app.integrations.kujiale.cache import KujialeCache  # noqa: E402
from app.integrations.kujiale.schemas import KujialeStructureMesh  # noqa: E402


def repair_plan_layout_structures(db: Session, *, apply: bool = False) -> dict[str, Any]:
    """统计并可选校正；写入时每个户型单独提交，避免长时间占用行锁。"""
    plan_ids = db.scalars(
        select(OpsPlanLayout.kujiale_plan_id).distinct().order_by(OpsPlanLayout.kujiale_plan_id)
    ).all()
    plans = []
    for plan_id in plan_ids:
        plans.append(_repair_plan(db, plan_id, apply=apply))
        if apply:
            db.commit()
    return {
        "mode": "apply" if apply else "dry-run",
        "plan_count": len(plans),
        "layout_count": sum(len(plan["layouts"]) for plan in plans),
        "duplicate_plan_count": sum(len(plan["layouts"]) > 1 for plan in plans),
        "repair_count": sum(plan["status"] == "repair" for plan in plans),
        "unchanged_count": sum(plan["status"] == "unchanged" for plan in plans),
        "skipped_count": sum(plan["status"] == "skipped" for plan in plans),
        "plans": plans,
    }


def _repair_plan(db: Session, plan_id: str, *, apply: bool) -> dict[str, Any]:
    if apply:
        lock_plan_structure(db, plan_id)
    statement = (
        select(OpsPlanLayout)
        .where(OpsPlanLayout.kujiale_plan_id == plan_id)
        .order_by(OpsPlanLayout.updated_at.desc(), OpsPlanLayout.id.desc())
    )
    if apply:
        statement = statement.with_for_update()
    rows = list(db.scalars(statement))
    report: dict[str, Any] = {
        "plan_id": plan_id,
        "layouts": [
            {
                "layout_id": row.id,
                "structure_hash": row.structure_content_hash,
                "furniture_count": len((row.payload or {}).get("furniture") or {}),
                "updated_at": row.updated_at.isoformat(),
            }
            for row in rows
        ],
    }
    if not rows:
        return {**report, "status": "skipped", "reason": "layout_deleted"}
    current = rows[0]
    structure = _source_snapshot(db, current)
    if structure is None:
        return {**report, "status": "skipped", "reason": "snapshot_not_found"}
    mesh = KujialeStructureMesh(
        plan_id=plan_id,
        roomInfoList=canonical_room_contours(structure.rooms),
        wallProfile=structure.walls or [],
        holeInfoList=canonical_openings(structure.openings),
        elementMeshInfoList=structure.element_mesh_summary or [],
    )
    if not FloorPlanService._usable_structure(mesh):
        return {**report, "status": "skipped", "reason": "snapshot_invalid"}
    target = StructureHash.from_structure(structure).digest
    occupant = next((row for row in rows[1:] if row.structure_content_hash == target), None)

    cache = KujialeCache(db)
    update_structure = cache.get_structure(plan_id) != mesh
    update_hash = current.structure_content_hash != target
    report.update(
        current_layout_id=current.id,
        source_snapshot_id=structure.id,
        target_hash=target,
        update_structure=update_structure,
        update_hash=update_hash,
        superseded_layout_id=occupant.id if occupant else None,
        status="repair" if update_structure or update_hash else "unchanged",
    )
    if apply and update_structure:
        cache.save_structure(plan_id, mesh)
    if apply and occupant:
        # 先让出目标哈希，避免触发唯一约束。
        _set_hash(db, occupant.id, _superseded_hash(occupant.id))
    if apply and update_hash:
        _set_hash(db, current.id, target)
    return report


def _superseded_hash(layout_id: str) -> str:
    return hashlib.sha256(f"superseded:{layout_id}".encode()).hexdigest()[:16]


def _set_hash(db: Session, layout_id: str, digest: str) -> None:
    db.execute(
        update(OpsPlanLayout)
        .where(OpsPlanLayout.id == layout_id)
        # 显式保留更新时间，否则 onupdate 会改变“最近更新”的判断依据。
        .values(structure_content_hash=digest, updated_at=OpsPlanLayout.updated_at)
    )


def _source_snapshot(db: Session, layout: OpsPlanLayout) -> StructureSnapshot | None:
    """布局保存时对应的快照；同一结构有多份时取最近一份。"""
    snapshots = db.scalars(
        select(StructureSnapshot)
        .join(StructureSnapshot.floor_plan_snapshot)
        .where(FloorPlanSnapshot.source_plan_id == layout.kujiale_plan_id)
        .order_by(StructureSnapshot.created_at.desc(), StructureSnapshot.id.desc())
    ).all()
    for snapshot in snapshots:
        if layout.structure_content_hash in (
            StructureHash.from_structure_as_stored(snapshot).digest,
            StructureHash.from_structure(snapshot).digest,
        ):
            return snapshot
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="提交写入；默认仅统计")
    args = parser.parse_args(argv)
    try:
        with SessionLocal() as db:
            if not args.apply and db.get_bind().dialect.name == "postgresql":
                db.execute(text("SET TRANSACTION READ ONLY"))
            report = repair_plan_layout_structures(db, apply=args.apply)
            if not args.apply:
                db.rollback()
    except Exception as exc:
        # 数据库异常可能包含连接信息或 SQL 参数，不直接输出异常内容。
        print(f"校正中断，当前户型已回滚，可重新执行（{type(exc).__name__}）", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
