"""guard SHADOW-001 schema after historical revision provenance audit

Revision ID: 260723_shadow_001_reconcile
Revises: 260722_shadow_001
Create Date: 2026-07-23
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260723_shadow_001_reconcile"
down_revision: str | None = "260722_shadow_001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RUN_COLUMNS = (
    ("id", "VARCHAR(36)", False),
    ("tenant_id", "VARCHAR(64)", False),
    ("status", "VARCHAR(32)", False),
    ("config_json", "JSON", False),
    ("config_hash", "VARCHAR(64)", False),
    ("sample_window_end_at", "TIMESTAMP", True),
    ("started_at", "TIMESTAMP", True),
    ("sealed_at", "TIMESTAMP", True),
    ("created_by", "VARCHAR(64)", True),
    ("report_object_path", "VARCHAR(512)", True),
    ("report_hash", "VARCHAR(64)", True),
    ("decision", "VARCHAR(16)", True),
    ("decision_reasons_json", "JSON", True),
    ("summary_json", "JSON", True),
    ("isolation_verified", "BOOLEAN", False),
    ("isolation_violated", "BOOLEAN", False),
    ("isolation_evidence_hash", "VARCHAR(64)", True),
    ("fixture_regression_pass_rate", "NUMERIC(5, 4)", True),
    ("fixture_regression_report_hash", "VARCHAR(64)", True),
    ("created_at", "TIMESTAMP", False),
    ("updated_at", "TIMESTAMP", False),
)
_CASE_COLUMNS = (
    ("id", "VARCHAR(36)", False),
    ("run_id", "VARCHAR(36)", False),
    ("tenant_id", "VARCHAR(64)", False),
    ("render_job_id", "VARCHAR(36)", True),
    ("render_scene_id", "VARCHAR(36)", False),
    ("scene_spec_snapshot_id", "VARCHAR(36)", False),
    ("snapshot_hash", "VARCHAR(64)", False),
    ("idempotency_key", "VARCHAR(64)", False),
    ("status", "VARCHAR(32)", False),
    ("room_type", "VARCHAR(64)", True),
    ("ineligible_reason", "VARCHAR(64)", True),
    ("terminal_reason", "VARCHAR(64)", True),
    ("ai_attempt_id", "VARCHAR(36)", True),
    ("ai_asset_id", "VARCHAR(36)", True),
    ("ai_success", "BOOLEAN", True),
    ("ai_duration_ms", "INTEGER", True),
    ("ai_cost", "NUMERIC(12, 6)", True),
    ("ai_cost_unknown", "BOOLEAN", False),
    ("ai_evidence_json", "JSON", True),
    ("pbr_render_attempt_id", "VARCHAR(36)", True),
    ("pbr_quality_attempt_id", "VARCHAR(36)", True),
    ("pbr_asset_id", "VARCHAR(36)", True),
    ("pbr_quality_report_hash", "VARCHAR(64)", True),
    ("pbr_structure_passed", "BOOLEAN", True),
    ("pbr_success", "BOOLEAN", True),
    ("pbr_duration_ms", "INTEGER", True),
    ("pbr_gpu_seconds", "NUMERIC(12, 3)", True),
    ("pbr_cost", "NUMERIC(12, 6)", True),
    ("pbr_cost_unknown", "BOOLEAN", False),
    ("pbr_evidence_json", "JSON", True),
    ("queued_at", "TIMESTAMP", True),
    ("terminal_at", "TIMESTAMP", True),
    ("case_duration_ms", "INTEGER", True),
    ("blind_eval_score_json", "JSON", True),
    ("created_at", "TIMESTAMP", False),
    ("updated_at", "TIMESTAMP", False),
)

EXPECTED_SIGNATURES = {
    "shadow_evaluation_runs": {
        "columns": _RUN_COLUMNS,
        "primary_key": ("id",),
        "checks": (
            "ck_shadow_eval_runs_decision",
            "ck_shadow_eval_runs_status",
        ),
        "indexes": (
            ("ix_shadow_eval_runs_tenant_id", ("tenant_id",), False),
            ("ix_shadow_eval_runs_tenant_config", ("tenant_id", "config_hash"), False),
            (
                "uq_shadow_eval_runs_active_tenant_config",
                ("tenant_id", "config_hash"),
                True,
            ),
        ),
        "unique_constraints": (),
        "foreign_keys": (),
        "required_defaults": {
            "isolation_verified": "false",
            "isolation_violated": "false",
        },
        "required_check_sql_fragments": {
            "ck_shadow_eval_runs_decision": ("decision", "GO", "EXTEND", "NO_GO"),
            "ck_shadow_eval_runs_status": (
                "status",
                "DRAFT",
                "SAMPLE_FROZEN",
                "EVALUATING",
                "SEALED",
                "CANCELLED",
            ),
        },
        "required_partial_index_sql": {
            "uq_shadow_eval_runs_active_tenant_config": (
                "DRAFT",
                "SAMPLE_FROZEN",
                "EVALUATING",
            )
        },
    },
    "shadow_evaluation_cases": {
        "columns": _CASE_COLUMNS,
        "primary_key": ("id",),
        "checks": (
            "ck_shadow_eval_cases_ai_cost_unknown",
            "ck_shadow_eval_cases_pbr_cost_unknown",
            "ck_shadow_eval_cases_status",
        ),
        "indexes": (
            ("ix_shadow_eval_cases_tenant_id", ("tenant_id",), False),
            ("ix_shadow_eval_cases_run_status", ("run_id", "status"), False),
        ),
        "unique_constraints": (
            ("uq_shadow_eval_cases_idempotency_key", ("idempotency_key",)),
            (
                "uq_shadow_eval_cases_run_scene_snapshot",
                ("run_id", "render_scene_id", "snapshot_hash"),
            ),
        ),
        "foreign_keys": (
            (("ai_asset_id",), "render_assets", ("id",)),
            (("ai_attempt_id",), "render_attempts", ("id",)),
            (("pbr_asset_id",), "render_assets", ("id",)),
            (("pbr_quality_attempt_id",), "render_attempts", ("id",)),
            (("pbr_render_attempt_id",), "render_attempts", ("id",)),
            (("render_job_id",), "render_jobs", ("id",)),
            (("render_scene_id",), "render_scenes", ("id",)),
            (("run_id",), "shadow_evaluation_runs", ("id",)),
            (("scene_spec_snapshot_id",), "scene_spec_snapshots", ("id",)),
        ),
        "required_defaults": {
            "ai_cost_unknown": "true",
            "pbr_cost_unknown": "true",
        },
        "required_check_sql_fragments": {
            "ck_shadow_eval_cases_ai_cost_unknown": ("ai_cost_unknown", "ai_cost"),
            "ck_shadow_eval_cases_pbr_cost_unknown": ("pbr_cost_unknown", "pbr_cost"),
            "ck_shadow_eval_cases_status": (
                "status",
                "DISCOVERED",
                "INELIGIBLE",
                "READY",
                "PBR_QUEUED",
                "PBR_RUNNING",
                "COMPLETE",
                "FAILED_SHADOW",
                "CANCELLED",
            ),
        },
        "required_partial_index_sql": {},
    },
}


def _signature_hash(signature: dict) -> str:
    payload = json.dumps(
        signature,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _get_index_definitions(bind, table_name: str) -> dict[str, str]:
    if bind.dialect.name != "postgresql":
        return {}
    rows = bind.execute(
        sa.text(
            """
            select indexname, indexdef
            from pg_indexes
            where schemaname = current_schema() and tablename = :table_name
            order by indexname
            """
        ),
        {"table_name": table_name},
    )
    return {row.indexname: row.indexdef for row in rows}


def _collect_table_signature(bind, table_name: str) -> dict:
    inspector = sa.inspect(bind)
    columns = inspector.get_columns(table_name)
    indexes = inspector.get_indexes(table_name)
    uniques = inspector.get_unique_constraints(table_name)
    foreign_keys = inspector.get_foreign_keys(table_name)
    check_getter = getattr(inspector, "get_check_constraints", None)
    checks = check_getter(table_name) if callable(check_getter) else []
    primary_key = inspector.get_pk_constraint(table_name)
    return {
        "columns": tuple(
            (column["name"], str(column["type"]), bool(column["nullable"]))
            for column in columns
        ),
        "primary_key": tuple(primary_key.get("constrained_columns") or ()),
        "defaults": {
            column["name"]: (column.get("default") or "")
            for column in columns
            if column["name"] in EXPECTED_SIGNATURES[table_name]["required_defaults"]
        },
        "checks": {
            constraint["name"]: " ".join(
                (constraint.get("sqltext") or "").lower().split()
            )
            for constraint in checks
            if constraint.get("name")
        },
        "indexes": tuple(
            sorted(
                (
                    index["name"],
                    tuple(index.get("column_names") or ()),
                    bool(index.get("unique")),
                )
                for index in indexes
                if index.get("name") and not index.get("duplicates_constraint")
            )
        ),
        "unique_constraints": tuple(
            sorted(
                (constraint["name"], tuple(constraint.get("column_names") or ()))
                for constraint in uniques
                if constraint.get("name")
            )
        ),
        "foreign_keys": tuple(
            sorted(
                (
                    tuple(foreign_key["constrained_columns"]),
                    foreign_key["referred_table"],
                    tuple(foreign_key.get("referred_columns") or ()),
                )
                for foreign_key in foreign_keys
            )
        ),
        "index_definitions": _get_index_definitions(bind, table_name),
    }


def _validate_table_signature(table_name: str, signature: dict) -> None:
    expected = EXPECTED_SIGNATURES[table_name]
    errors: list[str] = []
    actual_checks = tuple(sorted(signature["checks"]))
    expected_checks = tuple(sorted(expected["checks"]))
    expected_indexes = tuple(sorted(expected["indexes"]))
    actual_uniques = tuple(sorted(signature["unique_constraints"]))
    expected_uniques = tuple(sorted(expected["unique_constraints"]))
    actual_indexes = tuple(sorted(signature["indexes"]))
    actual_foreign_keys = tuple(sorted(signature["foreign_keys"]))
    expected_foreign_keys = tuple(sorted(expected["foreign_keys"]))
    if tuple(signature["columns"]) != tuple(expected["columns"]):
        errors.append(
            f"columns mismatch: actual={signature['columns']} expected={expected['columns']}"
        )
    if tuple(signature["primary_key"]) != tuple(expected["primary_key"]):
        errors.append(
            f"primary key mismatch: actual={signature['primary_key']} "
            f"expected={expected['primary_key']}"
        )
    if actual_checks != expected_checks:
        errors.append(
            f"checks mismatch: actual={actual_checks} expected={expected_checks}"
        )
    if actual_indexes != expected_indexes:
        errors.append(
            f"indexes mismatch: actual={actual_indexes} expected={expected_indexes}"
        )
    if actual_uniques != expected_uniques:
        errors.append(
            "unique constraints mismatch: "
            f"actual={actual_uniques} "
            f"expected={expected_uniques}"
        )
    if actual_foreign_keys != expected_foreign_keys:
        errors.append(
            f"foreign keys mismatch: actual={actual_foreign_keys} "
            f"expected={expected_foreign_keys}"
        )
    for column_name, expected_default_fragment in expected["required_defaults"].items():
        actual_default = (signature["defaults"].get(column_name) or "").lower()
        if expected_default_fragment not in actual_default:
            errors.append(
                f"default mismatch for {table_name}.{column_name}: "
                f"actual={signature['defaults'].get(column_name)!r} "
                f"expected fragment={expected_default_fragment!r}"
            )
    for check_name, required_fragments in expected["required_check_sql_fragments"].items():
        check_sql = signature["checks"].get(check_name, "")
        missing = [
            fragment
            for fragment in required_fragments
            if fragment.lower() not in check_sql
        ]
        if missing:
            errors.append(
                f"check mismatch for {check_name}: missing fragments {missing!r} "
                f"in {check_sql!r}"
            )
    for index_name, required_fragments in expected["required_partial_index_sql"].items():
        index_sql = signature["index_definitions"].get(index_name, "")
        missing = [fragment for fragment in required_fragments if fragment not in index_sql]
        if missing:
            errors.append(
                f"partial index mismatch for {index_name}: missing fragments {missing!r} "
                f"in {index_sql!r}"
            )
    if errors:
        raise RuntimeError(
            f"Unknown shadow schema for {table_name}; "
            f"signature_hash={_signature_hash(signature)}; errors={' | '.join(errors)}"
        )


def upgrade() -> None:
    bind = op.get_bind()
    for table_name in ("shadow_evaluation_runs", "shadow_evaluation_cases"):
        signature = _collect_table_signature(bind, table_name)
        _validate_table_signature(table_name, signature)


def downgrade() -> None:
    # Reconciliation guard only: never drop or rewrite existing shadow tables on downgrade.
    return None
