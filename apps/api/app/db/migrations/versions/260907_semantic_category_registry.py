"""Expand the semantic category catalog from the frozen registry.

Revision ID: 260907_semcat_registry
Revises: 260827_merge_layout_solver

The previous semantic-category migration is intentionally kept as a historical
snapshot. This migration adds the remaining registry rows and normalizes the
global compatibility projection. The seed below is deliberately frozen here;
future edits to the runtime registry must not rewrite migration history. A
tenant code or alias that would become a visible global code/alias conflict
aborts the migration before any write.
"""

import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "260907_semcat_registry"
down_revision: str | None = "260827_merge_layout_solver"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GLOBAL_TENANT_ID = "*"

# Historical migration snapshot. Keep this independent from the mutable runtime
# registry so a later catalog change creates a new migration instead of changing
# the meaning of this revision.
FROZEN_SEED_ROWS: tuple[tuple[str, str, str, tuple[str, ...], int], ...] = (
    ("sofa", "沙发", "sofa", (), 10),
    ("chair", "椅子", "chair", (), 20),
    ("armchair", "单人沙发椅", "armchair", (), 30),
    ("lounge_chair", "休闲椅", "lounge_chair", (), 40),
    ("dining_chair", "餐椅", "dining_chair", (), 50),
    ("stool", "凳子", "stool", (), 60),
    ("coffee_table", "茶几", "coffee_table", (), 70),
    ("table", "桌类（通用）", "table", (), 80),
    ("dining_table", "餐桌", "dining_table", (), 90),
    ("desk", "书桌", "desk", (), 100),
    ("side_table", "边几", "side_table", (), 110),
    ("console_table", "玄关台", "console_table", (), 120),
    ("tv_stand", "电视柜", "tv_stand", (), 130),
    ("sideboard", "餐边柜", "sideboard", (), 140),
    ("bookshelf", "书架", "bookshelf", (), 150),
    ("storage_cabinet", "储物柜", "storage_cabinet", (), 160),
    ("shoe_cabinet", "鞋柜", "shoe_cabinet", (), 170),
    ("display_cabinet", "展示柜", "display_cabinet", (), 180),
    ("dresser", "斗柜", "dresser", (), 190),
    ("wardrobe", "衣柜", "wardrobe", ("closet",), 200),
    ("clothes_rack", "挂衣架", "clothes_rack", (), 210),
    ("bed", "床", "bed", (), 220),
    ("children_bed", "儿童床", "children_bed", (), 230),
    ("nightstand", "床头柜", "nightstand", (), 240),
    ("kitchen_cabinet", "橱柜", "kitchen_cabinet", (), 250),
    ("cooktop", "灶台", "cooktop", (), 260),
    ("kitchen_sink", "水槽", "kitchen_sink", (), 270),
    ("vanity", "浴室柜", "vanity", (), 280),
    ("washbasin", "洗手台", "washbasin", (), 290),
    ("toilet", "马桶", "toilet", ("bathroom",), 300),
    ("shower", "淋浴", "shower", (), 310),
    ("washing_machine", "洗衣机", "washing_machine", (), 320),
    ("lighting", "灯具（通用）", "lighting", ("lamp",), 330),
    ("ceiling_lamp", "吸顶灯", "ceiling_lamp", (), 340),
    ("pendant_lamp", "吊灯", "pendant_lamp", (), 350),
    ("floor_lamp", "落地灯", "floor_lamp", (), 360),
    ("table_lamp", "台灯", "table_lamp", (), 370),
    ("wall_lamp", "壁灯", "wall_lamp", (), 380),
    ("dining_set", "餐桌椅组合", "dining_set", (), 390),
    ("dining", "餐桌椅（历史）", "dining", ("餐桌椅",), 400),
)


def _aliases(value: object) -> list[str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if not isinstance(value, list):
        return []
    return [str(item).strip().lower() for item in value if str(item).strip()]


def _seed_values() -> dict[str, set[str]]:
    values: dict[str, set[str]] = defaultdict(set)
    for code, _label, _layout, aliases, _sort_order in FROZEN_SEED_ROWS:
        for value in (code, *aliases):
            values[value.strip().lower()].add(code)
    return values


def _tenant_conflicts(rows) -> dict[str, dict[str, list[str]]]:
    registry_values = _seed_values()
    owners: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        for value in (row["code"], *_aliases(row["aliases_json"])):
            normalized = str(value).strip().lower()
            if normalized in registry_values:
                owners[normalized].add(f"{row['tenant_id']}:{row['code']}")
    return {
        value: {
            "registry_codes": sorted(registry_values[value]),
            "existing_tenant_rows": sorted(owners[value]),
        }
        for value in sorted(owners)
    }


def upgrade() -> None:
    connection = op.get_bind()
    categories = sa.Table(
        "design_asset_semantic_categories",
        sa.MetaData(),
        autoload_with=connection,
    )

    tenant_rows = list(
        connection.execute(
            sa.select(categories.c.tenant_id, categories.c.code, categories.c.aliases_json).where(
                categories.c.tenant_id != GLOBAL_TENANT_ID
            )
        ).mappings()
    )
    conflicts = _tenant_conflicts(tenant_rows)
    if conflicts:
        raise RuntimeError(
            "semantic category registry conflicts; migration aborted before writes: "
            + json.dumps(conflicts, ensure_ascii=False, sort_keys=True)
        )

    seed_rows = FROZEN_SEED_ROWS
    seed_codes = {code for code, _label, _layout, _aliases, _sort_order in seed_rows}
    existing_global = {
        row["code"]: row
        for row in connection.execute(
            sa.select(categories.c.code).where(categories.c.tenant_id == GLOBAL_TENANT_ID)
        ).mappings()
    }
    unknown_global = sorted(set(existing_global) - seed_codes)
    if unknown_global:
        raise RuntimeError(
            "unknown global semantic categories; migration aborted: "
            + json.dumps(unknown_global, ensure_ascii=False)
        )

    now = datetime.now(UTC)
    inserts = [
        {
            "tenant_id": GLOBAL_TENANT_ID,
            "id": f"semantic-category-{code}",
            "code": code,
            "label": label,
            "layout_category": layout_category,
            "aliases_json": list(aliases),
            "enabled": True,
            "sort_order": sort_order,
            "created_at": now,
            "updated_at": now,
            "version": 1,
        }
        for code, label, layout_category, aliases, sort_order in seed_rows
        if code not in existing_global
    ]
    if inserts:
        connection.execute(categories.insert(), inserts)

    for code, label, layout_category, aliases, sort_order in seed_rows:
        connection.execute(
            categories.update()
            .where(
                sa.and_(
                    categories.c.tenant_id == GLOBAL_TENANT_ID,
                    categories.c.code == code,
                )
            )
            .values(
                label=label,
                layout_category=layout_category,
                aliases_json=list(aliases),
                sort_order=sort_order,
                updated_at=now,
            )
        )


def downgrade() -> None:
    # The new built-in rows may already be referenced by assets. Removing them
    # would make historical data unreadable, so rollback is deliberately a
    # no-op; use an explicit restore plan after reviewing the migration report.
    pass
