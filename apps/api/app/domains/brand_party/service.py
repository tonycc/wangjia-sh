import re
import secrets
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.domains.brand_party.models import BrandParty, BrandPartyAccount
from app.domains.brand_party.schemas import (
    BrandPartyAccountCreate,
    BrandPartyAccountResponse,
    BrandPartyCreate,
    BrandPartyDetailResponse,
    BrandPartyResponse,
    BrandPartyUpdate,
)
from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.identity.auth_service import hash_password
from app.domains.identity.models import (
    IdentityUser,
    RefreshToken,
    Role,
    TenantMembership,
    TenantMembershipRole,
    UserSession,
)

_PHONE_RE = re.compile(r"^1\d{10}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_BRAND_PARTY_ROLE = "brand-party"


class BrandPartyError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def login_blocked_by_brand_party(db: Session, identity_user_id: str) -> bool:
    row = db.execute(
        select(BrandPartyAccount.status, BrandParty.status)
        .join(BrandParty, BrandParty.id == BrandPartyAccount.brand_party_id)
        .where(
            BrandPartyAccount.identity_user_id == identity_user_id,
            BrandPartyAccount.deleted_at.is_(None),
            BrandParty.deleted_at.is_(None),
        )
    ).first()
    if row is None:
        return False
    account_status, party_status = row
    return account_status != "active" or party_status != "active"


class BrandPartyService:
    def __init__(self, db_session: Session) -> None:
        self.db = db_session
        self._audit = IdentityAuditService(db_session)

    def list_parties(
        self,
        tenant_id: str,
        *,
        keyword: str | None = None,
        status: str | None = None,
    ) -> list[BrandPartyResponse]:
        stmt = select(BrandParty).where(
            BrandParty.tenant_id == tenant_id,
            BrandParty.deleted_at.is_(None),
        )
        if status:
            stmt = stmt.where(BrandParty.status == status)
        if keyword:
            pattern = f"%{keyword.strip()}%"
            account_party_ids = select(BrandPartyAccount.brand_party_id).join(
                IdentityUser, IdentityUser.id == BrandPartyAccount.identity_user_id
            ).where(
                BrandPartyAccount.tenant_id == tenant_id,
                BrandPartyAccount.deleted_at.is_(None),
                or_(
                    IdentityUser.email.ilike(pattern),
                    IdentityUser.phone.ilike(pattern),
                    IdentityUser.display_name.ilike(pattern),
                ),
            )
            stmt = stmt.where(
                or_(
                    BrandParty.name.ilike(pattern),
                    BrandParty.contact_name.ilike(pattern),
                    BrandParty.id.in_(account_party_ids),
                )
            )
        parties = self.db.scalars(stmt.order_by(BrandParty.created_at.desc())).all()
        return [self._to_response(party) for party in parties]

    def get_party(self, tenant_id: str, party_id: str) -> BrandPartyDetailResponse:
        party = self._get_party(tenant_id, party_id)
        return self._to_detail(party)

    def create_party(
        self, tenant_id: str, data: BrandPartyCreate, subject
    ) -> tuple[BrandPartyDetailResponse, str]:
        self._validate_contact_phone(data.contact_phone)
        email, phone = self._parse_account(data.account)
        password = self._resolve_password(data.password)
        user = self._create_login_user(
            tenant_id,
            email=email,
            phone=phone,
            display_name=data.account_name.strip(),
            password=password,
            actor_id=subject.identity_user_id,
        )
        party = BrandParty(
            id=str(uuid4()),
            tenant_id=tenant_id,
            name=data.name.strip(),
            region=(data.region or "").strip() or None,
            contact_name=data.contact_name.strip(),
            contact_phone=data.contact_phone.strip(),
            description=(data.description or "").strip() or None,
            status="active",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db.add(party)
        self.db.flush()
        self._add_account(party, user, subject.identity_user_id)
        self._audit_action(subject, "brand_party.create", party.id)
        return self._to_detail(party), password

    def update_party(
        self, tenant_id: str, party_id: str, data: BrandPartyUpdate, subject
    ) -> BrandPartyDetailResponse:
        party = self._get_party(tenant_id, party_id)
        changes = data.model_dump(exclude_unset=True)
        if "contact_phone" in changes and changes["contact_phone"] is not None:
            self._validate_contact_phone(changes["contact_phone"])
        for field, value in changes.items():
            if isinstance(value, str):
                value = value.strip()
            if field in {"region", "description"} and not value:
                value = None
            if field in {"name", "contact_name", "contact_phone"} and not value:
                raise BrandPartyError("INVALID_BRAND_PARTY", "品牌方名称、联系人和联系电话不能为空")
            setattr(party, field, value)
        party.updated_by = subject.identity_user_id
        party.version += 1
        self.db.flush()
        self._audit_action(subject, "brand_party.update", party.id)
        return self._to_detail(party)

    def set_party_status(
        self, tenant_id: str, party_id: str, status: str, subject
    ) -> BrandPartyDetailResponse:
        party = self._get_party(tenant_id, party_id)
        party.status = status
        party.updated_by = subject.identity_user_id
        party.version += 1
        accounts = self._accounts(party.id)
        for account in accounts:
            user = self.db.get(IdentityUser, account.identity_user_id)
            if user is None:
                continue
            if status == "disabled":
                user.status = "disabled"
                self._revoke_sessions(user.id)
            elif account.status == "active":
                user.status = "active"
        self.db.flush()
        self._audit_action(subject, f"brand_party.{status}", party.id)
        return self._to_detail(party)

    def add_account(
        self, tenant_id: str, party_id: str, data: BrandPartyAccountCreate, subject
    ) -> tuple[BrandPartyAccountResponse, str]:
        party = self._get_party(tenant_id, party_id)
        if party.status != "active":
            raise BrandPartyError("BRAND_PARTY_DISABLED", "品牌方已停用，不能添加登录账号")
        email, phone = self._parse_account(data.account)
        password = self._resolve_password(data.password)
        user = self._create_login_user(
            tenant_id,
            email=email,
            phone=phone,
            display_name=data.display_name.strip(),
            password=password,
            actor_id=subject.identity_user_id,
            active=True,
        )
        account = self._add_account(party, user, subject.identity_user_id)
        self._audit_action(subject, "brand_party.account_create", account.id)
        return self._to_account(account, user), password

    def set_account_status(
        self, tenant_id: str, party_id: str, account_id: str, status: str, subject
    ) -> BrandPartyAccountResponse:
        party = self._get_party(tenant_id, party_id)
        account = self._get_account(party.id, account_id)
        if status == "active" and party.status != "active":
            raise BrandPartyError("BRAND_PARTY_DISABLED", "品牌方已停用，不能启用登录账号")
        account.status = status
        account.updated_by = subject.identity_user_id
        account.version += 1
        user = self.db.get(IdentityUser, account.identity_user_id)
        if user is not None:
            user.status = "active" if status == "active" else "disabled"
            if status == "disabled":
                self._revoke_sessions(user.id)
        self.db.flush()
        self._audit_action(subject, f"brand_party.account_{status}", account.id)
        return self._to_account(account, user)

    def reset_password(
        self, tenant_id: str, party_id: str, account_id: str, subject
    ) -> str:
        party = self._get_party(tenant_id, party_id)
        account = self._get_account(party.id, account_id)
        user = self.db.get(IdentityUser, account.identity_user_id)
        if user is None:
            raise BrandPartyError("ACCOUNT_NOT_FOUND", "登录账号不存在")
        password = self._generate_password()
        user.password_hash = hash_password(password)
        self._revoke_sessions(user.id)
        self.db.flush()
        self._audit_action(subject, "brand_party.password_reset", account.id)
        return password

    def _create_login_user(
        self,
        tenant_id: str,
        *,
        email: str | None,
        phone: str | None,
        display_name: str,
        password: str,
        actor_id: str,
        active: bool = True,
    ) -> IdentityUser:
        self._ensure_account_available(email, phone)
        user = IdentityUser(
            id=str(uuid4()),
            email=email,
            phone=phone,
            display_name=display_name,
            password_hash=hash_password(password),
            status="active" if active else "disabled",
        )
        self.db.add(user)
        self.db.flush()
        role = self._brand_party_role()
        membership = TenantMembership(
            id=str(uuid4()),
            tenant_id=tenant_id,
            identity_user_id=user.id,
            status="active",
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(membership)
        self.db.flush()
        self.db.add(
            TenantMembershipRole(
                id=str(uuid4()),
                membership_id=membership.id,
                role_id=role.id,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
        self.db.flush()
        return user

    def _add_account(
        self, party: BrandParty, user: IdentityUser, actor_id: str
    ) -> BrandPartyAccount:
        account = BrandPartyAccount(
            id=str(uuid4()),
            tenant_id=party.tenant_id,
            brand_party_id=party.id,
            identity_user_id=user.id,
            status="active",
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(account)
        self.db.flush()
        return account

    def _brand_party_role(self) -> Role:
        role = self.db.scalar(
            select(Role).where(
                Role.code == _BRAND_PARTY_ROLE,
                Role.tenant_id.is_(None),
                Role.deleted_at.is_(None),
            )
        )
        if role is None:
            raise BrandPartyError("ROLE_MISSING", "品牌方角色尚未初始化")
        return role

    def _ensure_account_available(self, email: str | None, phone: str | None) -> None:
        filters = []
        if email:
            filters.append(func.lower(IdentityUser.email) == email)
        if phone:
            filters.append(IdentityUser.phone == phone)
        existing = self.db.scalar(select(IdentityUser.id).where(or_(*filters)))
        if existing is not None:
            raise BrandPartyError("ACCOUNT_TAKEN", "这个登录账号已经配置给其他账号")

    def _get_party(self, tenant_id: str, party_id: str) -> BrandParty:
        party = self.db.scalar(
            select(BrandParty).where(
                BrandParty.id == party_id,
                BrandParty.tenant_id == tenant_id,
                BrandParty.deleted_at.is_(None),
            )
        )
        if party is None:
            raise BrandPartyError("BRAND_PARTY_NOT_FOUND", "品牌方不存在")
        return party

    def _get_account(self, party_id: str, account_id: str) -> BrandPartyAccount:
        account = self.db.scalar(
            select(BrandPartyAccount).where(
                BrandPartyAccount.id == account_id,
                BrandPartyAccount.brand_party_id == party_id,
                BrandPartyAccount.deleted_at.is_(None),
            )
        )
        if account is None:
            raise BrandPartyError("ACCOUNT_NOT_FOUND", "登录账号不存在")
        return account

    def _accounts(self, party_id: str) -> list[BrandPartyAccount]:
        return list(
            self.db.scalars(
                select(BrandPartyAccount)
                .where(
                    BrandPartyAccount.brand_party_id == party_id,
                    BrandPartyAccount.deleted_at.is_(None),
                )
                .order_by(BrandPartyAccount.created_at)
            ).all()
        )

    def _primary_account(self, party_id: str) -> str | None:
        accounts = self._accounts(party_id)
        chosen = next((item for item in accounts if item.status == "active"), None)
        chosen = chosen or (accounts[0] if accounts else None)
        if chosen is None:
            return None
        user = self.db.get(IdentityUser, chosen.identity_user_id)
        if user is None:
            return None
        return user.email or user.phone

    def _to_response(self, party: BrandParty) -> BrandPartyResponse:
        return BrandPartyResponse(
            id=party.id,
            name=party.name,
            region=party.region,
            contact_name=party.contact_name,
            contact_phone=party.contact_phone,
            description=party.description,
            status=party.status,
            primary_account=self._primary_account(party.id),
            created_at=party.created_at,
        )

    def _to_detail(self, party: BrandParty) -> BrandPartyDetailResponse:
        base = self._to_response(party)
        accounts = []
        for account in self._accounts(party.id):
            user = self.db.get(IdentityUser, account.identity_user_id)
            accounts.append(self._to_account(account, user))
        return BrandPartyDetailResponse(**base.model_dump(), accounts=accounts)

    def _to_account(
        self, account: BrandPartyAccount, user: IdentityUser | None
    ) -> BrandPartyAccountResponse:
        return BrandPartyAccountResponse(
            id=account.id,
            display_name=user.display_name if user else None,
            account=(user.email or user.phone) if user else "",
            status=account.status,
            last_login_at=user.last_login_at if user else None,
        )

    def _revoke_sessions(self, identity_user_id: str) -> None:
        now = datetime.now(UTC)
        session_ids = list(
            self.db.scalars(
                select(UserSession.id).where(
                    UserSession.identity_user_id == identity_user_id,
                    UserSession.revoked_at.is_(None),
                )
            ).all()
        )
        if not session_ids:
            return
        self.db.execute(
            update(UserSession)
            .where(UserSession.id.in_(session_ids))
            .values(revoked_at=now, revoked_reason="brand_party_disabled")
        )
        self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.session_id.in_(session_ids), RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    def _audit_action(self, subject, action: str, target_id: str) -> None:
        self._audit.record_event(
            subject_scope=SubjectScope.TENANT,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            action=action,
            result="success",
            trace_id="",
            tenant_id=subject.tenant_id,
            membership_id=subject.membership_id,
            target_type="brand_party",
            target_id=target_id,
        )

    @staticmethod
    def _validate_contact_phone(phone: str) -> None:
        if not _PHONE_RE.match(phone.strip()):
            raise BrandPartyError("INVALID_CONTACT_PHONE", "联系电话需要是 11 位手机号")

    @staticmethod
    def _parse_account(account: str) -> tuple[str | None, str | None]:
        value = account.strip()
        if _PHONE_RE.match(value):
            return None, value
        if _EMAIL_RE.match(value):
            return value.lower(), None
        raise BrandPartyError("INVALID_LOGIN_ACCOUNT", "登录账号需要是手机号或邮箱")

    @staticmethod
    def _resolve_password(password: str | None) -> str:
        if password is None or not password.strip():
            return BrandPartyService._generate_password()
        if len(password.strip()) < 6:
            raise BrandPartyError("INVALID_PASSWORD", "初始密码至少 6 位")
        return password.strip()

    @staticmethod
    def _generate_password() -> str:
        # 128 bits, shown once. Not a short prefixed numeric password.
        return secrets.token_urlsafe(16)
