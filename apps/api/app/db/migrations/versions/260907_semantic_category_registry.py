"""Expand the semantic category catalog from the frozen registry.

Revision ID: 260907_semantic_category_registry
Revises: 260827_merge_layout_solver

The previous semantic-category migration is intentionally kept as a historical
snapshot. This migration adds the remaining registry rows and normalizes the
global compatibility projection. A tenant code or alias that would become a
visible global code/alias conflict aborts the migration before any write.
"""

import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

from app.domains.design_assets.category_registry import registry_seed_rows

revision: str = "260907_semantic_category_registry"
down_revision: str | None = "260827_merge_layout_solver"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GLOBAL_TENANT_ID = "*"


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
    for code, _label, _layout, aliases, _sort_order in registry_seed_rows():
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

    seed_rows = registry_seed_rows()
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
            "aliases_json": aliases,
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
                aliases_json=aliases,
                enabled=True,
                sort_order=sort_order,
                updated_at=now,
            )
        )


def downgrade() -> None:
    # The new built-in rows may already be referenced by assets. Removing them
    # would make historical data unreadable, so rollback is deliberately a
    # no-op; use an explicit restore plan after reviewing the migration report.
    pass
