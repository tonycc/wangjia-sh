"""Reconcile legacy active design assets with the current delivery gate.

Revision ID: 260803_reconcile_design_asset_active_state
Revises: 260802_design_asset_ops

The versioning migration intentionally preserved the lifecycle of existing
assets. Some legacy rows were therefore left as ``active`` without the three
delivery LODs required by the operations workflow. This migration makes the
database state honest: incomplete assets return to ``draft`` and complete
assets receive a consistent active-version pointer.
"""

import math
import re
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "260803_reconcile_asset_state"
down_revision: str | None = "260802_design_asset_ops"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REQUIRED_PURPOSES = ("plan_2d", "preview", "render")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _positive(value: object) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and number > 0


def _valid_matrix(value: object) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 16
        and all(isinstance(item, int | float) and math.isfinite(float(item)) for item in value)
    )


def _valid_version(version: dict[str, object], lods: list[dict[str, object]]) -> bool:
    if version["quality_status"] != "passed":
        return False
    if not all(_positive(version[field]) for field in ("width_mm", "depth_mm", "height_mm")):
        return False
    if not str(version["source_uri"] or "").strip():
        return False
    if version["canonical_frame_version"] is None:
        return False
    if version["canonical_forward_axis"] not in {"+X", "-X", "+Z", "-Z"}:
        return False
    if not _valid_matrix(version["source_to_canonical_matrix_json"]):
        return False
    bounds = version["canonical_bounds_json"]
    if not isinstance(bounds, dict) or not {"min_m", "max_m"}.issubset(bounds):
        return False

    lod_by_purpose = {lod["purpose"]: lod for lod in lods}
    for purpose in _REQUIRED_PURPOSES:
        lod = lod_by_purpose.get(purpose)
        if lod is None or lod["quality_status"] != "passed":
            return False
        if not str(lod["object_path"] or "").strip():
            return False
        if not _SHA256_RE.fullmatch(str(lod["content_hash"] or "")):
            return False
        if not _positive(lod["byte_size"]):
            return False
    return True


def upgrade() -> None:
    connection = op.get_bind()
    metadata = sa.MetaData()
    assets = sa.Table("design_assets", metadata, autoload_with=connection)
    versions = sa.Table("design_asset_versions", metadata, autoload_with=connection)
    lods = sa.Table("design_asset_lods", metadata, autoload_with=connection)
    now = datetime.now(UTC)

    active_assets = connection.execute(
        sa.select(assets).where(
            assets.c.status == "active",
            assets.c.deleted_at.is_(None),
        )
    ).mappings()
    for asset in active_assets:
        version = None
        if asset["active_version_id"]:
            version = (
                connection.execute(
                    sa.select(versions).where(
                        versions.c.id == asset["active_version_id"],
                        versions.c.deleted_at.is_(None),
                    )
                )
                .mappings()
                .first()
            )
        if version is None:
            version = (
                connection.execute(
                    sa.select(versions)
                    .where(
                        versions.c.design_asset_id == asset["id"],
                        versions.c.content_version == asset["content_version"],
                        versions.c.deleted_at.is_(None),
                    )
                    .order_by(versions.c.created_at.desc())
                )
                .mappings()
                .first()
            )

        version_lods: list[dict[str, object]] = []
        if version is not None:
            version_lods = list(
                connection.execute(
                    sa.select(lods).where(
                        lods.c.design_asset_id == asset["id"],
                        lods.c.design_asset_version_id == version["id"],
                        lods.c.deleted_at.is_(None),
                    )
                ).mappings()
            )

        if version is not None and _valid_version(dict(version), version_lods):
            if asset["active_version_id"] != version["id"]:
                connection.execute(
                    assets.update()
                    .where(assets.c.id == asset["id"])
                    .values(active_version_id=version["id"], updated_at=now)
                )
            if version["status"] != "active":
                connection.execute(
                    versions.update()
                    .where(versions.c.id == version["id"])
                    .values(status="active", updated_at=now)
                )
            continue

        connection.execute(
            assets.update()
            .where(assets.c.id == asset["id"])
            .values(
                status="draft",
                active_version_id=None,
                quality_status="pending",
                updated_at=now,
            )
        )
        if version is not None:
            connection.execute(
                versions.update()
                .where(versions.c.id == version["id"])
                .values(status="draft", quality_status="pending", updated_at=now)
            )


def downgrade() -> None:
    # The previous lifecycle values cannot be reconstructed safely. Re-enabling
    # them would reintroduce the invalid active-without-delivery state.
    pass
