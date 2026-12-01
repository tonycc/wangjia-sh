"""产品有效期计算与查询条件工具（各业务域共享同一口径）。"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import or_

from app.domains.material.models import MaterialProduct

BUSINESS_TIMEZONE = ZoneInfo("Asia/Shanghai")


def current_business_date() -> date:
    """返回当前业务日期（Asia/Shanghai）。"""
    return datetime.now(BUSINESS_TIMEZONE).date()


def is_product_expired(valid_until: date | None, *, today: date | None = None) -> bool:
    """过了有效期日期（不含当日）即判定为过期；未设置有效期视为长期有效。"""
    if valid_until is None:
        return False
    return valid_until < (today or current_business_date())


def product_not_expired_clause(today: date | None = None):
    """SQLAlchemy 过滤条件：仅保留未设置有效期或仍在有效期内的产品。"""
    ref_date = today or current_business_date()
    return or_(
        MaterialProduct.valid_until.is_(None),
        MaterialProduct.valid_until >= ref_date,
    )
