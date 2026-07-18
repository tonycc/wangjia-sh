#!/usr/bin/env python3
"""显式 CLI：幂等导入小程序家具 GLB 为 draft DesignAsset（不访问 COS）。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 允许 `python scripts/seed_design_assets.py` 从 apps/api 运行
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.design_assets.seed import (  # noqa: E402
    SEED_FURNITURE_MODELS,
    seed_miniapp_furniture_design_assets,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Seed draft design assets from miniapp GLB registry",
    )
    parser.add_argument(
        "--tenant-id",
        default=DEFAULT_TENANT_ID,
        help=f"tenant id (default: {DEFAULT_TENANT_ID})",
    )
    args = parser.parse_args()

    session = SessionLocal()
    try:
        result = seed_miniapp_furniture_design_assets(
            session, tenant_id=args.tenant_id
        )
        skipped_soft = result.get("skipped_soft_deleted") or []
        skipped_non_seed = result.get("skipped_non_seed") or []
        print(
            f"seed complete: created_assets={result['assets']} "
            f"created_lods={result['lods']} "
            f"revived_assets={result.get('revived_assets', 0)} "
            f"revived_lods={result.get('revived_lods', 0)} "
            f"skipped_soft_deleted={len(skipped_soft)} "
            f"skipped_non_seed={len(skipped_non_seed)} "
            f"manifest_size={len(SEED_FURNITURE_MODELS)} "
            f"tenant_id={args.tenant_id}"
        )
        if skipped_soft:
            print(
                f"skipped soft-deleted non-draft seed codes: {', '.join(skipped_soft)}"
            )
        if skipped_non_seed:
            print(f"skipped non-seed identity codes: {', '.join(skipped_non_seed)}")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
