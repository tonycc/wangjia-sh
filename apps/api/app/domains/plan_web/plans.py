from datetime import UTC, datetime

from sqlalchemy import delete, desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import FloorPlanSnapshot, StructureSnapshot, User
from app.domains.plan_documents.schemas import PlanDocument
from app.domains.plan_web.models import UserPlan
from app.domains.plan_web.schemas import (
    PlanWebFloorPlan,
    UserPlanPage,
    UserPlanSaved,
    UserPlanView,
)

PAGE_SIZE = 12
MAX_PLANS_PER_USER = 50


class UserPlanNotFound(LookupError):
    pass


class UserPlanVersionConflict(Exception):
    pass


class UserPlanLimitReached(Exception):
    pass


class UserPlanSourceMismatch(Exception):
    pass


class UserPlanAccountGone(Exception):
    """保存途中账号被合并或注销。"""


class UserPlanService:
    """查询一律限定 user_id，别人的方案与不存在的方案没有区别。"""

    def __init__(self, db_session: Session, user: User) -> None:
        self.db_session = db_session
        self.user_id = user.id
        self.session_version = user.plan_web_session_version

    def list_plans(self, page: int) -> UserPlanPage:
        total = self._count()
        rows = self.db_session.execute(
            self._select_with_floor_plan()
            .order_by(desc(UserPlan.updated_at), UserPlan.id)
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        ).all()
        return UserPlanPage(
            items=[self._to_view(plan, floor_plan) for plan, floor_plan in rows],
            total=total,
            page=page,
            page_size=PAGE_SIZE,
        )

    def get_plan(self, plan_id: str) -> UserPlanView:
        row = self.db_session.execute(
            self._select_with_floor_plan().where(UserPlan.id == plan_id)
        ).one_or_none()
        if row is None:
            raise UserPlanNotFound(plan_id)
        return self._to_view(*row)

    def save_plan(
        self, plan_id: str, document: PlanDocument, expected_version: int | None
    ) -> UserPlanSaved:
        # 只存网页提交过的字段，重新打开时与保存前完全一致。
        content = document.model_dump(mode="json", exclude_unset=True)
        self._lock_account()
        plan = self.db_session.get(UserPlan, plan_id)
        if plan is None:
            if expected_version is not None:
                raise UserPlanNotFound(plan_id)
            plan = self._create(plan_id, document, content)
        elif plan.user_id != self.user_id:
            raise UserPlanNotFound(plan_id)
        elif plan.document != content:
            # 内容相同视为重试，直接返回当前版本。
            if plan.version != expected_version:
                raise UserPlanVersionConflict(plan_id)
            if plan.structure_snapshot_id != str(document.source.structureSnapshotId):
                raise UserPlanSourceMismatch(plan_id)
            self._check_source(document)
            plan.name = document.name
            plan.document = content
            plan.version += 1
            plan.updated_at = datetime.now(UTC)
        saved = UserPlanSaved(id=plan.id, version=plan.version, updated_at=plan.updated_at)
        self.db_session.commit()
        return saved

    def delete_plan(self, plan_id: str) -> None:
        self._lock_account()
        result = self.db_session.execute(
            delete(UserPlan).where(UserPlan.id == plan_id, UserPlan.user_id == self.user_id)
        )
        if result.rowcount != 1:
            raise UserPlanNotFound(plan_id)
        self.db_session.commit()

    def _create(self, plan_id: str, document: PlanDocument, content: dict) -> UserPlan:
        if self._count() >= MAX_PLANS_PER_USER:
            raise UserPlanLimitReached
        self._check_source(document)
        now = datetime.now(UTC)
        plan = UserPlan(
            id=plan_id,
            user_id=self.user_id,
            structure_snapshot_id=str(document.source.structureSnapshotId),
            name=document.name,
            document=content,
            version=1,
            created_at=now,
            updated_at=now,
        )
        try:
            with self.db_session.begin_nested():
                self.db_session.add(plan)
        except IntegrityError as error:
            # 同一用户的保存已依次执行，只可能是别人刚用了同一个 ID。
            raise UserPlanNotFound(plan_id) from error
        return plan

    def _lock_account(self) -> None:
        """锁定用户行：同一用户的保存依次执行，账号合并和注销期间则等到它们结束。"""
        user = self.db_session.scalar(
            select(User)
            .where(User.id == self.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            user is None
            or user.login_phone_hash is None
            or user.plan_web_session_version != self.session_version
        ):
            raise UserPlanAccountGone(self.user_id)

    def _check_source(self, document: PlanDocument) -> None:
        source_plan_id = self.db_session.scalar(
            select(FloorPlanSnapshot.source_plan_id)
            .join(FloorPlanSnapshot.structure_snapshots)
            .where(StructureSnapshot.id == str(document.source.structureSnapshotId))
        )
        if source_plan_id is None or source_plan_id != document.source.kujialePlanId:
            raise UserPlanSourceMismatch

    def _count(self) -> int:
        return (
            self.db_session.scalar(
                select(func.count()).select_from(UserPlan).where(UserPlan.user_id == self.user_id)
            )
            or 0
        )

    def _select_with_floor_plan(self):
        return (
            select(UserPlan, FloorPlanSnapshot)
            .join(StructureSnapshot, StructureSnapshot.id == UserPlan.structure_snapshot_id)
            .join(StructureSnapshot.floor_plan_snapshot)
            .where(UserPlan.user_id == self.user_id)
        )

    @staticmethod
    def _to_view(plan: UserPlan, floor_plan: FloorPlanSnapshot) -> UserPlanView:
        return UserPlanView(
            id=plan.id,
            version=plan.version,
            created_at=plan.created_at,
            updated_at=plan.updated_at,
            floor_plan=to_floor_plan(floor_plan),
            document=PlanDocument.model_validate(plan.document),
        )


def to_floor_plan(row: FloorPlanSnapshot) -> PlanWebFloorPlan:
    return PlanWebFloorPlan(
        source_plan_id=row.source_plan_id,
        city=row.city,
        community_name=row.community_name,
        name=row.name,
        area_square_meters=float(row.area_square_meters),
        room_summary=row.room_summary,
    )
