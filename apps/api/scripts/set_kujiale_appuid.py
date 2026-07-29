#!/usr/bin/env python3
"""安全写入指定租户的酷家乐 AppUID。

默认只预检；必须显式传入 ``--apply`` 才会提交。脚本只修改
``admin_configs.value_json["kujiale_appuid"]``，保留现有模式、App Key、
App Secret 和其他字段。生产环境应在 API 容器内运行，使 ``SessionLocal``
自动使用容器已有的生产数据库连接。
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

# 允许 `python scripts/set_kujiale_appuid.py` 从 apps/api 运行。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.runtime_config import invalidate_cache  # noqa: E402
from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402


class KujialeAppuidUpdateError(ValueError):
    """目标配置不存在或不满足安全写入条件。"""


@dataclass(frozen=True)
class KujialeAppuidUpdateResult:
    applied: bool
    changed: bool
    previous_configured: bool
    tenant_id: str


def _normalize_appuid(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise KujialeAppuidUpdateError("AppUID 不能为空")
    if len(normalized) > 256:
        raise KujialeAppuidUpdateError("AppUID 长度不能超过 256 个字符")
    if any(character.isspace() for character in normalized):
        raise KujialeAppuidUpdateError("AppUID 不能包含空白字符")
    return normalized


def set_kujiale_appuid(
    session: Session,
    *,
    tenant_id: str,
    appuid: str,
    apply: bool,
) -> KujialeAppuidUpdateResult:
    """预检或更新单个租户现有的酷家乐配置。"""

    normalized = _normalize_appuid(appuid)
    row = session.scalar(
        select(db_models.AdminConfig)
        .where(
            db_models.AdminConfig.tenant_id == tenant_id,
            db_models.AdminConfig.key == "kujiale",
        )
        .with_for_update()
    )
    if row is None:
        raise KujialeAppuidUpdateError(
            f"租户 {tenant_id!r} 不存在 kujiale 配置；请先通过管理端配置 App Key/Secret"
        )

    current = dict(row.value_json or {})
    if current.get("kujiale_mode") != "real":
        raise KujialeAppuidUpdateError("酷家乐模式不是 real，拒绝写入生产 AppUID")
    if not current.get("kujiale_app_key") or not current.get("kujiale_app_secret"):
        raise KujialeAppuidUpdateError("现有 App Key/Secret 不完整，拒绝写入 AppUID")

    previous = current.get("kujiale_appuid")
    changed = previous != normalized
    if apply and changed:
        current["kujiale_appuid"] = normalized
        row.value_json = current
        session.commit()
        invalidate_cache(tenant_id)
    else:
        session.rollback()

    return KujialeAppuidUpdateResult(
        applied=apply,
        changed=changed,
        previous_configured=bool(previous),
        tenant_id=tenant_id,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Safely set Kujiale AppUID in an existing tenant config",
    )
    parser.add_argument(
        "--tenant-id",
        default=DEFAULT_TENANT_ID,
        help=f"目标租户（默认：{DEFAULT_TENANT_ID}）",
    )
    parser.add_argument(
        "--appuid",
        default=os.environ.get("KUJIALE_APPUID"),
        help="要写入的 AppUID；也可通过 KUJIALE_APPUID 环境变量提供",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="实际提交；省略时仅执行预检",
    )
    args = parser.parse_args()
    if args.appuid is None:
        parser.error("必须通过 --appuid 或 KUJIALE_APPUID 提供 AppUID")

    session = SessionLocal()
    try:
        result = set_kujiale_appuid(
            session,
            tenant_id=args.tenant_id,
            appuid=args.appuid,
            apply=args.apply,
        )
    except KujialeAppuidUpdateError as error:
        session.rollback()
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    finally:
        session.close()

    mode = "APPLIED" if result.applied else "DRY_RUN"
    print(
        f"{mode}: tenant_id={result.tenant_id} "
        f"previous_configured={result.previous_configured} "
        f"changed={result.changed}"
    )
    if result.applied:
        print("数据库已更新；请重启生产 API 和 Celery 进程以清除各进程内配置缓存。")
    else:
        print("预检通过，数据库未修改；确认后追加 --apply。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
