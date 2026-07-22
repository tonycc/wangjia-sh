from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import psycopg
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import make_url

from app.core.config import get_settings

_ROOT = Path(__file__).resolve().parents[2]
_ALEMBIC_INI = _ROOT / "alembic.ini"


def _load_module():
    file_path = (
        _ROOT
        / "app"
        / "db"
        / "migrations"
        / "versions"
        / "260723_shadow_001_schema_reconcile.py"
    )
    spec = importlib.util.spec_from_file_location("shadow_reconcile_migration", file_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def migration_module():
    return _load_module()


def _alembic_config() -> Config:
    config = Config(str(_ALEMBIC_INI))
    config.set_main_option("script_location", str(_ROOT / "app" / "db" / "migrations"))
    return config


def _upgrade(revision: str) -> None:
    get_settings.cache_clear()
    command.upgrade(_alembic_config(), revision)


def _postgres_server_url() -> str:
    url = make_url(get_settings().database_url)
    return url.set(drivername="postgresql", database="postgres").render_as_string(
        hide_password=False
    )


def _postgres_database_url(database_name: str) -> str:
    url = make_url(get_settings().database_url)
    return url.set(database=database_name).render_as_string(hide_password=False)


def _current_revision(database_url: str) -> str:
    engine = sa.create_engine(database_url)
    try:
        with engine.connect() as connection:
            return connection.execute(
                sa.text("select version_num from alembic_version")
            ).scalar_one()
    finally:
        engine.dispose()


@pytest.fixture
def postgres_database(monkeypatch: pytest.MonkeyPatch):
    admin_url = _postgres_server_url()
    try:
        with psycopg.connect(admin_url, connect_timeout=1):
            pass
    except psycopg.Error:
        pytest.skip("local PostgreSQL not available")

    database_name = f"shadow_reconcile_{uuid.uuid4().hex[:8]}"
    database_url = _postgres_database_url(database_name)
    with psycopg.connect(admin_url, autocommit=True) as admin_connection:
        with admin_connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
            )
    monkeypatch.setenv("AI_INTERIOR_DATABASE_URL", database_url)
    get_settings.cache_clear()
    try:
        yield {"database_name": database_name, "database_url": database_url}
    finally:
        get_settings.cache_clear()
        with psycopg.connect(admin_url, autocommit=True) as admin_connection:
            with admin_connection.cursor() as cursor:
                cursor.execute(
                    "select pg_terminate_backend(pid) from pg_stat_activity "
                    "where datname = %s",
                    (database_name,),
                )
                cursor.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {}").format(
                        sql.Identifier(database_name)
                    )
                )


def _known_signature(module, table_name: str) -> dict:
    expected = module.EXPECTED_SIGNATURES[table_name]
    return {
        "columns": tuple(expected["columns"]),
        "primary_key": tuple(expected["primary_key"]),
        "defaults": {
            key: f"'{value}'::boolean"
            for key, value in expected["required_defaults"].items()
        },
        "checks": {
            name: " ".join(
                fragment.lower()
                for fragment in expected["required_check_sql_fragments"][name]
            )
            for name in expected["checks"]
        },
        "indexes": tuple(expected["indexes"]),
        "unique_constraints": tuple(expected["unique_constraints"]),
        "foreign_keys": tuple(expected["foreign_keys"]),
        "index_definitions": {
            key: " ".join(("CREATE INDEX", key, *value))
            for key, value in expected["required_partial_index_sql"].items()
        },
    }


def test_validate_runs_signature_accepts_known_schema(migration_module):
    signature = _known_signature(migration_module, "shadow_evaluation_runs")
    migration_module._validate_table_signature("shadow_evaluation_runs", signature)


def test_validate_cases_signature_accepts_known_schema(migration_module):
    signature = _known_signature(migration_module, "shadow_evaluation_cases")
    migration_module._validate_table_signature("shadow_evaluation_cases", signature)


def test_validate_signature_rejects_missing_column(migration_module):
    signature = _known_signature(migration_module, "shadow_evaluation_cases")
    signature["columns"] = tuple(
        column for column in signature["columns"] if column[0] != "snapshot_hash"
    )
    with pytest.raises(RuntimeError, match="Unknown shadow schema"):
        migration_module._validate_table_signature("shadow_evaluation_cases", signature)


def test_validate_signature_rejects_column_type_or_nullability_drift(migration_module):
    signature = _known_signature(migration_module, "shadow_evaluation_runs")
    columns = list(signature["columns"])
    report_hash_index = next(
        index for index, column in enumerate(columns) if column[0] == "report_hash"
    )
    columns[report_hash_index] = ("report_hash", "VARCHAR(32)", False)
    signature["columns"] = tuple(columns)
    with pytest.raises(RuntimeError, match="columns mismatch"):
        migration_module._validate_table_signature("shadow_evaluation_runs", signature)


def test_validate_signature_rejects_primary_key_index_or_foreign_key_drift(
    migration_module,
):
    run_signature = _known_signature(migration_module, "shadow_evaluation_runs")
    run_signature["primary_key"] = ("tenant_id",)
    with pytest.raises(RuntimeError, match="primary key mismatch"):
        migration_module._validate_table_signature(
            "shadow_evaluation_runs", run_signature
        )

    case_signature = _known_signature(migration_module, "shadow_evaluation_cases")
    case_signature["indexes"] = (
        ("ix_shadow_eval_cases_tenant_id", ("tenant_id",), False),
        ("ix_shadow_eval_cases_run_status", ("status", "run_id"), False),
    )
    with pytest.raises(RuntimeError, match="indexes mismatch"):
        migration_module._validate_table_signature(
            "shadow_evaluation_cases", case_signature
        )

    foreign_key_signature = _known_signature(
        migration_module, "shadow_evaluation_cases"
    )
    foreign_key_signature["foreign_keys"] = tuple(
        foreign_key
        for foreign_key in foreign_key_signature["foreign_keys"]
        if foreign_key[0] != ("scene_spec_snapshot_id",)
    )
    with pytest.raises(RuntimeError, match="foreign keys mismatch"):
        migration_module._validate_table_signature(
            "shadow_evaluation_cases", foreign_key_signature
        )


def test_validate_signature_rejects_missing_partial_index_guard(migration_module):
    signature = _known_signature(migration_module, "shadow_evaluation_runs")
    signature["index_definitions"] = {
        "uq_shadow_eval_runs_active_tenant_config": (
            "CREATE UNIQUE INDEX uq_shadow_eval_runs_active_tenant_config "
            "ON shadow_evaluation_runs (tenant_id, config_hash)"
        )
    }
    with pytest.raises(RuntimeError, match="partial index mismatch"):
        migration_module._validate_table_signature("shadow_evaluation_runs", signature)


def test_reconcile_upgrade_accepts_known_postgresql_schema(postgres_database):
    _upgrade("260722_shadow_001")
    _upgrade("260723_shadow_001_reconcile")
    assert (
        _current_revision(postgres_database["database_url"])
        == "260723_shadow_001_reconcile"
    )


def test_reconcile_upgrade_rejects_drifted_postgresql_schema(postgres_database):
    _upgrade("260722_shadow_001")
    engine = sa.create_engine(postgres_database["database_url"])
    try:
        with engine.begin() as connection:
            connection.execute(
                sa.text("DROP INDEX uq_shadow_eval_runs_active_tenant_config")
            )
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match="Unknown shadow schema"):
        _upgrade("260723_shadow_001_reconcile")

    assert _current_revision(postgres_database["database_url"]) == "260722_shadow_001"


@pytest.mark.parametrize(
    ("sql", "expected_error"),
    [
        (
            "ALTER TABLE shadow_evaluation_runs "
            "ALTER COLUMN report_hash TYPE varchar(32)",
            "columns mismatch",
        ),
        (
            "ALTER TABLE shadow_evaluation_cases "
            "ALTER COLUMN snapshot_hash DROP NOT NULL",
            "columns mismatch",
        ),
    ],
)
def test_reconcile_upgrade_rejects_physical_column_drift(
    postgres_database, sql, expected_error
):
    _upgrade("260722_shadow_001")
    engine = sa.create_engine(postgres_database["database_url"])
    try:
        with engine.begin() as connection:
            connection.execute(sa.text(sql))
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match=expected_error):
        _upgrade("260723_shadow_001_reconcile")

    assert _current_revision(postgres_database["database_url"]) == "260722_shadow_001"
