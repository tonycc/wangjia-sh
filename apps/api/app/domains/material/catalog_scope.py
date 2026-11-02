from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.brand_party.models import BrandParty, BrandPartyAccount
from app.domains.identity.dependencies import CurrentSubject


def resolve_catalog_owner(db: Session, subject: CurrentSubject) -> str | None:
    """品牌方账号只看自己的品牌和产品；平台物料权限保持全量。"""
    if (
        "material:own:write" not in subject.permissions
        or "material:write" in subject.permissions
    ):
        return None
    if not subject.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "CATALOG_SCOPE_DENIED", "message": "品牌方账号未绑定可用的品牌方"},
        )
    party_id = db.scalar(
        select(BrandParty.id)
        .join(BrandPartyAccount, BrandPartyAccount.brand_party_id == BrandParty.id)
        .where(
            BrandPartyAccount.identity_user_id == subject.identity_user_id,
            BrandPartyAccount.tenant_id == subject.tenant_id,
            BrandPartyAccount.status == "active",
            BrandPartyAccount.deleted_at.is_(None),
            BrandParty.tenant_id == subject.tenant_id,
            BrandParty.status == "active",
            BrandParty.deleted_at.is_(None),
        )
    )
    if party_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "CATALOG_SCOPE_DENIED", "message": "品牌方账号未绑定可用的品牌方"},
        )
    return party_id
