import re
from pathlib import Path

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

from app.db import models as _models  # noqa: F401
from app.db.base import Base
from app.domains.plan_furniture import constants as C
from app.domains.plan_furniture.models import PlanFurnitureItem
from app.domains.plan_furniture.seed import ensure_builtin_plan_furniture


def test_seed_skips_items_created_by_another_process(tmp_path: Path) -> None:
    """查询缺失项之后、写入之前，另一个进程已补建同一批内置家具。"""
    engine = create_engine(f"sqlite:///{tmp_path / 'seed.db'}")
    Base.metadata.create_all(engine, tables=[PlanFurnitureItem.__table__])
    expected = len(C.BUILTIN_CATEGORY_META_LIST)
    other_created: list[int] = []

    def seed_from_another_process(_conn, _cursor, statement, *_args) -> None:
        if statement.startswith("INSERT") and not other_created:
            other_created.append(0)
            with Session(engine) as other:
                other_created[0] = ensure_builtin_plan_furniture(other, "tenant-a")
                other.commit()

    event.listen(engine, "before_cursor_execute", seed_from_another_process)
    with Session(engine) as db:
        assert ensure_builtin_plan_furniture(db, "tenant-a") == 0
        db.commit()
        assert other_created == [expected]
        assert db.scalar(select(func.count()).select_from(PlanFurnitureItem)) == expected
        assert ensure_builtin_plan_furniture(db, "tenant-b") == expected


def test_builtin_sizes_match_plan_editor_catalog() -> None:
    catalog = (
        Path(__file__).resolve().parents[4] / "packages/plan-editor/src/internal/catalog.ts"
    ).read_text(encoding="utf-8")
    sizes = {
        code: (int(w), int(d), int(h))
        for code, w, d, h in re.findall(
            r'"([\w-]+)": \{[^\n]*?"sizes": \[\[(\d+), (\d+), (\d+)\]', catalog
        )
    }
    mismatched = {
        meta.code: (meta.default_width_mm, meta.default_depth_mm, meta.default_height_mm)
        for meta in C.BUILTIN_CATEGORY_META_LIST
        if sizes.get(meta.code)
        != (meta.default_width_mm, meta.default_depth_mm, meta.default_height_mm)
    }
    assert mismatched == {}
    assert C.CATALOG_EXTRA_CATEGORIES <= C.NO_3D_CATEGORIES
    assert C.CATALOG_EXTRA_CATEGORIES <= set(sizes)
