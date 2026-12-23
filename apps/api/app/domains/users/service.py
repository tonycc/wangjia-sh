import re
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import desc, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.logging import log_event
from app.core.privacy import hash_phone, mask_phone
from app.core.runtime_config import get_effective_config
from app.core.security import create_session_token
from app.db import models as db_models
from app.domains.floorplans.schemas import FloorPlanSnapshot
from app.domains.leads.schemas import ConsultLead
from app.domains.plan_web.models import UserPlan
from app.domains.quotas.schemas import QuotaSummary
from app.domains.rendering.schemas import RenderJobListItem, RenderJobStatus, RenderSceneStatus
from app.domains.styles.schemas import StyleTemplate
from app.domains.users.phone_lock import lock_phone
from app.domains.users.schemas import (
    AuthSession,
    CurrentUser,
    UserDetail,
    UserListItem,
    UserPage,
)


class UserNotFoundError(Exception):
    pass


class UserService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def wechat_login(self, openid: str) -> AuthSession:
        user = self._get_or_create_by_openid(openid)
        return AuthSession(
            user_id=user.id,
            session_token=create_session_token(user.id),
            phone_bound=self._is_phone_bound(user),
        )

    def bind_wechat_phone(self, user_id: str, phone: str) -> CurrentUser:
        phone_hash = hash_phone(phone, get_settings().phone_hash_secret)
        lock_phone(self.db_session, phone_hash)
        website_user_id = self.db_session.scalar(
            select(db_models.User.id).where(db_models.User.login_phone_hash == phone_hash)
        )
        # 按 ID 顺序加锁，两人互相绑定对方的登录手机号时不会死锁。
        users = {
            user.id: user
            for user in self.db_session.scalars(
                select(db_models.User)
                .where(db_models.User.id.in_({user_id, website_user_id} - {None}))
                .order_by(db_models.User.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }
        user = users.get(user_id)
        if user is None:
            raise UserNotFoundError(user_id)
        website_user = users.get(website_user_id) if website_user_id else None
        user.phone = phone
        user.phone_hash = phone_hash
        if (
            website_user is not None
            and website_user.id != user.id
            and website_user.openid is None
            and website_user.login_phone_hash == phone_hash
            and user.login_phone_hash is None
        ):
            self._merge_website_user(website_user, user)
        self.db_session.commit()
        self.db_session.refresh(user)
        return self._to_current_user(user)

    def _merge_website_user(self, website_user: db_models.User, user: db_models.User) -> None:
        """先在网站注册、后在小程序绑定同一手机号时，把网站账号并入当前微信用户。"""
        phone_hash = website_user.login_phone_hash
        # login_phone_hash 唯一，须先清空再写入。
        website_user.login_phone_hash = None
        self.db_session.flush()
        user.login_phone_hash = phone_hash
        # 方案随网站账号级联删除，须先转走；合并后允许超过每人的份数上限。
        self.db_session.execute(
            update(UserPlan)
            .where(UserPlan.user_id == website_user.id)
            .values(user_id=user.id)
            .execution_options(synchronize_session=False)
        )
        self.db_session.delete(website_user)
        self.db_session.flush()
        log_event("user.website_account.merged", user_id=user.id, merged_user_id=website_user.id)

    def search_users(self, *, keyword: str, page: int, page_size: int) -> UserPage:
        statement = select(db_models.User)
        keyword = keyword.strip()
        if keyword:
            statement = statement.where(
                or_(
                    db_models.User.id.icontains(keyword, autoescape=True),
                    db_models.User.openid.icontains(keyword, autoescape=True),
                    *self._phone_filters(keyword),
                )
            )
        total = self.db_session.scalar(select(func.count()).select_from(statement.subquery())) or 0
        users = self.db_session.scalars(
            statement.order_by(desc(db_models.User.created_at), db_models.User.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return UserPage(
            items=[
                UserListItem(
                    id=user.id,
                    openid=user.openid,
                    phone=self._masked_phone(user),
                    created_at=user.created_at,
                    updated_at=user.updated_at,
                )
                for user in users
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    @staticmethod
    def _phone_filters(keyword: str) -> list:
        """只能按完整号码或页面上可见的前 3 位、后 4 位搜索，避免逐位试出打码部分。"""
        column = db_models.User.phone
        if masked := re.fullmatch(r"(\d{3})\*{4}(\d{4})", keyword):
            return [column.like(f"{masked[1]}____{masked[2]}")]
        if re.fullmatch(r"\d{11}", keyword):
            return [column == keyword]
        if re.fullmatch(r"\d{1,4}", keyword):
            filters = [column.like(f"%{keyword}")]
            if len(keyword) <= 3:
                filters.append(column.like(f"{keyword}%"))
            return filters
        return []

    def list_users(self) -> list[CurrentUser]:
        users = self.db_session.scalars(
            select(db_models.User).order_by(desc(db_models.User.created_at))
        ).all()
        return [self._to_current_user(user) for user in users]

    def get_user_detail(self, user_id: str) -> UserDetail:
        user = self.get_user(user_id)
        cfg = get_effective_config(self.db_session)
        quota = self._get_today_quota(
            user_id,
            cfg.daily_free_quota,
        )
        jobs = self.db_session.scalars(
            select(db_models.RenderJob)
            .where(db_models.RenderJob.user_id == user_id)
            .order_by(desc(db_models.RenderJob.created_at))
            .limit(5)
            .options(
                selectinload(db_models.RenderJob.floor_plan_snapshot),
                selectinload(db_models.RenderJob.style_template),
                selectinload(db_models.RenderJob.scenes),
            )
        ).all()
        leads = self.db_session.scalars(
            select(db_models.ConsultLead)
            .where(db_models.ConsultLead.user_id == user_id)
            .order_by(desc(db_models.ConsultLead.created_at))
            .limit(5)
        ).all()
        return UserDetail(
            id=user.id,
            openid=user.openid,
            phone=self._masked_phone(user),
            phone_bound=self._is_phone_bound(user),
            quota=quota,
            recent_render_jobs=[self._to_render_job_list_item(job) for job in jobs],
            recent_leads=[self._to_consult_lead(lead) for lead in leads],
        )

    def get_user(self, user_id: str) -> db_models.User:
        user = self.db_session.get(db_models.User, user_id)
        if user is None:
            raise UserNotFoundError(user_id)
        return user

    def _get_or_create_by_openid(self, openid: str) -> db_models.User:
        user = self.db_session.scalar(
            select(db_models.User).where(db_models.User.openid == openid)
        )
        if user is None:
            user = db_models.User(id=str(uuid4()), openid=openid)
            self.db_session.add(user)
            self.db_session.commit()
            self.db_session.refresh(user)

        return user

    def _to_current_user(self, user: db_models.User) -> CurrentUser:
        # 旧版用户列表要求 openid 是字符串，网站用户返回空字符串。
        return CurrentUser(id=user.id, openid=user.openid or "", phone=self._masked_phone(user))

    @staticmethod
    def _masked_phone(user: db_models.User) -> str | None:
        return mask_phone(user.phone) if user.phone is not None else None

    def _is_phone_bound(self, user: db_models.User) -> bool:
        return user.phone_hash is not None or user.phone is not None

    def _to_render_job_list_item(self, job: db_models.RenderJob) -> RenderJobListItem:
        scenes = sorted(job.scenes, key=lambda scene: scene.room_type)
        completed_scene_count = sum(
            scene.status == RenderSceneStatus.SUCCEEDED.value for scene in scenes
        )
        failed_scene_count = sum(
            scene.status == RenderSceneStatus.FAILED.value for scene in scenes
        )
        return RenderJobListItem(
            id=job.id,
            status=RenderJobStatus(job.status),
            floor_plan_snapshot=self._to_floorplan_snapshot(job.floor_plan_snapshot),
            style_template=self._to_style_template(job.style_template),
            completed_scene_count=completed_scene_count,
            failed_scene_count=failed_scene_count,
            failure_summary=job.failure_summary,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def _to_floorplan_snapshot(
        self,
        floorplan: db_models.FloorPlanSnapshot | None,
    ) -> FloorPlanSnapshot | None:
        if floorplan is None:
            return None
        return FloorPlanSnapshot(
            id=floorplan.id,
            source_plan_id=floorplan.source_plan_id,
            city=floorplan.city,
            community_name=floorplan.community_name,
            name=floorplan.name,
            area_square_meters=float(floorplan.area_square_meters),
            room_summary=floorplan.room_summary,
            raw_snapshot_url=floorplan.raw_snapshot_url,
        )

    def _to_style_template(
        self,
        style_template: db_models.StyleTemplate | None,
    ) -> StyleTemplate | None:
        if style_template is None:
            return None
        return StyleTemplate(
            id=style_template.id,
            code=style_template.code,
            name=style_template.name,
            description=style_template.description,
            enabled=style_template.enabled,
            prompt_config=style_template.prompt_config,
        )

    def _to_consult_lead(self, lead: db_models.ConsultLead) -> ConsultLead:
        return ConsultLead(
            id=lead.id,
            user_id=lead.user_id,
            render_job_id=lead.render_job_id,
            plan_snapshot_id=lead.floor_plan_snapshot_id,
            style_template_id=lead.style_template_id,
            phone=mask_phone(lead.phone),
            contact_name=lead.contact_name,
            city=lead.city,
            note=lead.note,
            status=lead.status,
        )

    def _get_today_quota(self, user_id: str, daily_limit: int) -> QuotaSummary:
        quota_date = datetime.now(UTC).date()
        entries = self.db_session.scalars(
            select(db_models.DailyQuotaLedger).where(
                db_models.DailyQuotaLedger.user_id == user_id,
                db_models.DailyQuotaLedger.quota_date == quota_date,
                db_models.DailyQuotaLedger.delta < 0,
            )
        ).all()
        used = abs(sum(entry.delta for entry in entries))
        return QuotaSummary(
            daily_limit=daily_limit,
            used=used,
            remaining=max(daily_limit - used, 0),
        )
