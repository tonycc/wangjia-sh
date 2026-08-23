from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import models as db_models


class StyleReferenceAssetRepository:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def get(self, *, tenant_id: str, asset_id: str) -> db_models.StyleReferenceAsset | None:
        return self.db_session.scalar(
            select(db_models.StyleReferenceAsset).where(
                db_models.StyleReferenceAsset.id == asset_id,
                db_models.StyleReferenceAsset.tenant_id == tenant_id,
            )
        )

    def list_for_template(
        self,
        *,
        tenant_id: str,
        style_template_id: str,
        room_family: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[db_models.StyleReferenceAsset]:
        query = select(db_models.StyleReferenceAsset).where(
            db_models.StyleReferenceAsset.tenant_id == tenant_id,
            db_models.StyleReferenceAsset.style_template_id == style_template_id,
        )
        if room_family is not None:
            query = query.where(
                db_models.StyleReferenceAsset.room_family == room_family
            )
        query = query.order_by(
            db_models.StyleReferenceAsset.room_family,
            db_models.StyleReferenceAsset.revision.desc(),
            db_models.StyleReferenceAsset.id,
        )
        if limit is not None:
            query = query.limit(limit).offset(offset)
        return list(self.db_session.scalars(query).all())

    def next_revision(
        self,
        *,
        tenant_id: str,
        style_template_id: str,
        room_family: str,
    ) -> int:
        current = self.db_session.scalar(
            select(func.max(db_models.StyleReferenceAsset.revision)).where(
                db_models.StyleReferenceAsset.tenant_id == tenant_id,
                db_models.StyleReferenceAsset.style_template_id == style_template_id,
                db_models.StyleReferenceAsset.room_family == room_family,
            )
        )
        return int(current or 0) + 1

    def eligible_for_room(
        self,
        *,
        tenant_id: str,
        style_template_id: str,
        room_family: str,
    ) -> list[db_models.StyleReferenceAsset]:
        rows = self.db_session.scalars(
            select(db_models.StyleReferenceAsset)
            .where(
                db_models.StyleReferenceAsset.tenant_id == tenant_id,
                db_models.StyleReferenceAsset.style_template_id == style_template_id,
                db_models.StyleReferenceAsset.room_family.in_([room_family, "all"]),
                db_models.StyleReferenceAsset.status == "active",
            )
            .order_by(
                (db_models.StyleReferenceAsset.room_family == room_family).desc(),
                db_models.StyleReferenceAsset.revision.desc(),
                db_models.StyleReferenceAsset.id,
            )
        ).all()
        return list(rows)

    def add(self, row: db_models.StyleReferenceAsset) -> None:
        self.db_session.add(row)

    def delete(self, row: db_models.StyleReferenceAsset) -> None:
        self.db_session.delete(row)
