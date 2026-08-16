"""Deprecate design_asset_lods (single-artifact-table ASSET-ROOT-001, phase 1).

Code no longer reads or writes ``design_asset_lods``; the compile read side and
activation gate now read ``design_asset_artifacts`` directly. This revision only
records the deprecation in the migration chain. The physical table is kept for one
release cycle and dropped by the follow-up drop migration once no references remain.

Data note: rows that were projection copies of derivation artifacts need no
backfill (their source artifacts already exist). Seed-created rows with
``content_hash IS NULL`` (external-URI samples) have no artifact source and are
expected to disappear with the table; they are exempt from the artifact-parity check.

Revision ID: 260816_deprecate_design_asset_lods
Revises: 260814_design_model_ingestion
"""

from collections.abc import Sequence

revision: str = "260816_deprecate_design_asset_lods"
down_revision: str | None = "260814_design_model_ingestion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Intentionally a no-op: the table is retained for one release cycle while all
    # code references are removed. See module docstring.
    pass


def downgrade() -> None:
    pass
