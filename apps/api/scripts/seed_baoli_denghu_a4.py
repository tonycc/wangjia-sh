#!/usr/bin/env python3
"""显式 CLI：导入保利灯湖宸曜 A4 项目交标材料清单。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 允许 `python scripts/seed_baoli_denghu_a4.py` 从 apps/api 运行。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.material.seed_baoli_denghu_a4 import (  # noqa: E402
    seed_baoli_denghu_a4_materials,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed Baoli Denghu A4 material catalog")
    parser.add_argument(
        "--tenant-id",
        default=DEFAULT_TENANT_ID,
        help=f"tenant id (default: {DEFAULT_TENANT_ID})",
    )
    args = parser.parse_args()

    session = SessionLocal()
    try:
        result = seed_baoli_denghu_a4_materials(session, tenant_id=args.tenant_id)
        print(
            "seed complete: "
            f"categories={result['categories']} "
            f"brands={result['brands']} "
            f"products={result['products']} "
            f"skus={result['skus']} "
            f"migrated_brands={result['migrated_brands']} "
            f"migrated_categories={result['migrated_categories']} "
            f"migrated_category_products={result['migrated_category_products']} "
            f"migrated_products={result['migrated_products']} "
            f"migrated_skus={result['migrated_skus']} "
            f"removed_legacy_categories={result['removed_legacy_categories']} "
            f"removed_legacy_tags={result['removed_legacy_tags']} "
            f"cleared_descriptions={result['cleared_descriptions']} "
            f"removed_project_category={result['removed_project_category']} "
            f"skipped={result['skipped']} "
            f"rows={result['rows']} "
            f"tenant_id={args.tenant_id}"
        )
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
