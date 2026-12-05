"""Executable guard for Alembic migration graph integrity and ORM model alignment.

Replaces manual prose rules in AGENTS.md ("数据库变更约束"):
- Single Alembic head and single base (no branched migrations)
- Revision IDs fit within Postgres alembic_version.version_num (<= 32 chars)
- Every SQLAlchemy ORM table in Base.metadata has a corresponding table creation in migrations
"""

from __future__ import annotations

import ast
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.db import models as _models  # noqa: F401
from app.db.base import Base

API_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = API_ROOT / "alembic.ini"
VERSIONS_DIR = API_ROOT / "app/db/migrations/versions"
MAX_REVISION_LEN = 32


def _extract_created_tables_from_migration(path: Path) -> set[str]:
    """Extract table names created via op.create_table or same-file helper functions."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    created: set[str] = set()

    # Map local helper functions that forward a parameter into op.create_table(param, ...)
    helper_table_arg_index: dict[str, int] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            param_names = [arg.arg for arg in node.args.args]
            for child in ast.walk(node):
                if (
                    isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Attribute)
                    and child.func.attr == "create_table"
                    and child.args
                    and isinstance(child.args[0], ast.Name)
                    and child.args[0].id in param_names
                ):
                    helper_table_arg_index[node.name] = param_names.index(child.args[0].id)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "create_table"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            created.add(node.args[0].value)
        elif isinstance(node.func, ast.Name) and node.func.id in helper_table_arg_index:
            idx = helper_table_arg_index[node.func.id]
            if idx < len(node.args):
                arg_node = node.args[idx]
                if isinstance(arg_node, ast.Constant) and isinstance(arg_node.value, str):
                    created.add(arg_node.value)
    return created


def test_alembic_single_head_and_base() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    heads = script.get_heads()
    bases = script.get_bases()
    assert len(heads) == 1, f"Expected exactly 1 Alembic head, found: {heads}"
    assert len(bases) == 1, f"Expected exactly 1 Alembic base, found: {bases}"


def test_alembic_revision_ids_fit_version_column() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    too_long = [
        rev.revision for rev in script.walk_revisions() if len(rev.revision) > MAX_REVISION_LEN
    ]
    assert not too_long, f"Revision IDs exceed {MAX_REVISION_LEN} chars: {too_long}"


def test_all_orm_tables_are_created_in_migrations() -> None:
    created_tables: set[str] = set()
    for migration_file in sorted(VERSIONS_DIR.glob("*.py")):
        created_tables.update(_extract_created_tables_from_migration(migration_file))

    declared_tables = {
        name for name in Base.metadata.tables.keys() if not name.startswith("_test_")
    }
    missing = sorted(declared_tables - created_tables)
    assert not missing, (
        f"ORM tables missing from Alembic migrations: {missing}. "
        "Every SQLAlchemy model table must have a matching migration."
    )
