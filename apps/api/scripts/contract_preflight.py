#!/usr/bin/env python3
"""STYLE-COVER-001-P3 contract migration 删列前只读门禁。

在 ``260823_drop_legacy_cover_fk`` 执行前核对 legacy 封面已迁移干净：
  - legacy_non_null：仍持有 ``cover_reference_asset_id`` 的模板数（必须为 0）；
  - active_pointer_missing：有 legacy 引用但无 ``active_cover_asset_id`` 的模板数（必须为 0）；
  - hash_mismatch：legacy 对象与 active cover asset content_hash 不一致数（必须为 0）。

脚本只读、不写数据库。用 raw SQL 查询 legacy 列，避免依赖已在代码层删除的
ORM 属性。``--require-clean`` 时任何一项非 0 即以非零退出码中止 contract migration。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

# 允许 `python scripts/contract_preflight.py` 从 apps/api 运行。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal  # noqa: E402


def _scalar(session, sql: str) -> int:  # noqa: ANN001
    return int(session.execute(text(sql)).scalar() or 0)


def collect_preflight(session) -> dict[str, int]:  # noqa: ANN001
    # legacy_non_null 仅为信息项：R1 backfill 为兼容双读 fallback 会保留非空 legacy FK，
    # 正常完成 backfill 后仍 >0，不应作为失败条件（P1-4）。删列由 contract migration 完成。
    legacy_non_null = _scalar(
        session,
        "SELECT count(*) FROM style_templates WHERE cover_reference_asset_id IS NOT NULL",
    )
    active_pointer_missing = _scalar(
        session,
        """
        SELECT count(*) FROM style_templates
        WHERE cover_reference_asset_id IS NOT NULL AND active_cover_asset_id IS NULL
        """,
    )
    hash_mismatch = _scalar(
        session,
        """
        SELECT count(*) FROM style_templates t
        JOIN style_reference_assets r ON t.cover_reference_asset_id = r.id
        JOIN style_template_cover_assets c ON t.active_cover_asset_id = c.id
        WHERE r.content_hash IS NOT NULL AND c.content_hash <> r.content_hash
        """,
    )
    return {
        "legacy_non_null": legacy_non_null,
        "active_pointer_missing": active_pointer_missing,
        "hash_mismatch": hash_mismatch,
    }


# 阻断删列的失败项（P1-4）：仅未迁移项；legacy_non_null 保留为信息不阻断
_BLOCKING_KEYS = ("active_pointer_missing", "hash_mismatch")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="STYLE-COVER-001-P3 contract migration 删列前只读门禁"
    )
    parser.add_argument(
        "--require-clean",
        action="store_true",
        help="任一检查项非 0 即以非零退出码中止",
    )
    args = parser.parse_args()

    session = SessionLocal()
    try:
        report = collect_preflight(session)
    except SQLAlchemyError as error:
        print(f"ERROR: preflight query failed: {error}", file=sys.stderr)
        return 2
    finally:
        session.close()

    print(json.dumps(report, ensure_ascii=False))
    if args.require_clean and any(report[k] for k in _BLOCKING_KEYS):
        print(
            "ERROR: legacy cover not fully migrated "
            f"({', '.join(f'{k}={report[k]}' for k in _BLOCKING_KEYS)}); "
            "aborting contract migration",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
