#!/usr/bin/env python3
"""手动将内置 29 类 2D 家具幂等同步到数据库中全部租户。

用法（在 apps/api 下）：
  uv run python scripts/sync_builtin_plan_furniture.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import models as _models  # noqa: E402, F401
from app.db.session import SessionLocal  # noqa: E402
from app.domains.plan_furniture.seed import seed_builtin_plan_furniture  # noqa: E402


def main() -> int:
    db = SessionLocal()
    try:
        created = seed_builtin_plan_furniture(db)
        db.commit()
        print(f"同步完成，本次新增内置 2D 家具记录：{created} 条")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
