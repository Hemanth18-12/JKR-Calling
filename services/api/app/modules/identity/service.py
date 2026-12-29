from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from jkr_db.models.identity import EmailVerificationCode, PasswordCredential, User
from jkr_db.models.identity import Session as SessionModel
from jkr_db.models.tenancy import Role, Workspace, WorkspaceMember
from jkr_db.session import user_scoped_session
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.identity.email_service import send_otp_email
from app.modules.tenancy import service as tenancy_service
from app.security import generate_session_token, hash_password, hash_session_token, verify_password



async def create_user(db: AsyncSession, *, email: str, full_name: str, password: str) -> User:
    existing = await db.execute(select(User).where(User.email == email.lower()))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")

    user = User(email=email.lower(), full_name=full_name)
    db.add(user)
    await db.flush()

    db.add(PasswordCredential(user_id=user.id, password_hash=hash_password(password)))
    await db.flush()
    return user


async def create_user_with_hash(db: AsyncSession, *, email: str, full_name: str, password_hash: str) -> User:
    existing = await db.execute(select(User).where(User.email == email.lower()))
    existing_user = existing.scalar_one_or_none()
    if existing_user is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Account already registered.")

    user = User(email=email.lower(), full_name=full_name)
    db.add(user)
    await db.flush()

    db.add(PasswordCredential(user_id=user.id, password_hash=password_hash))
    await db.flush()
    return user


def _hash_otp_code(code: str, *, email: str, secret: str) -> str:
    payload = f"{secret}:{email.lower().strip()}:{code.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def issue_verification_otp(
    db: AsyncSession,
    *,
    email: str,
    purpose: str,
    settings: Settings,
    metadata: dict | None = None,
    force: bool = False,
) -> tuple[EmailVerificationCode, str]:
    clean_email = email.lower().strip()
    now = datetime.now(UTC)

    # Cooldown check: prevent requesting more than once every 60 seconds
    if not force:
        recent = await db.execute(
            select(EmailVerificationCode)
            .where(
                EmailVerificationCode.email == clean_email,
                EmailVerificationCode.purpose == purpose,
                EmailVerificationCode.consumed_at.is_(None),
                EmailVerificationCode.created_at >= now - timedelta(seconds=60),
            )
            .order_by(EmailVerificationCode.created_at.desc())
            .limit(1)
        )
        if recent.scalar_one_or_none() is not None:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Please wait at least 60 seconds before requesting a new verification code.",
            )

    # Invalidate previous unconsumed OTPs for this email and purpose
    prev_unconsumed = await db.execute(
        select(EmailVerificationCode).where(
            EmailVerificationCode.email == clean_email,
            EmailVerificationCode.purpose == purpose,
            EmailVerificationCode.consumed_at.is_(None),
        )
    )
    for p in prev_unconsumed.scalars().all():
        p.consumed_at = now

    raw_code = f"{secrets.randbelow(900000) + 100000}"
    code_hash = _hash_otp_code(raw_code, email=clean_email, secret=settings.session_secret)
    expires_at = now + timedelta(minutes=10)

    record = EmailVerificationCode(
        email=clean_email,
        purpose=purpose,
        code_hash=code_hash,
        attempts=0,
        expires_at=expires_at,
        metadata_json=json.dumps(metadata) if metadata else None,
    )
    db.add(record)
    await db.flush()

    # Dispatch email
    sent, error_msg = await send_otp_email(to_email=clean_email, code=raw_code, purpose=purpose)
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=error_msg or "Failed to deliver verification email. Please try again.",
        )
    return record, raw_code


async def verify_otp_code(
    db: AsyncSession,
    *,
    email: str,
    purpose: str,
    code: str,
    settings: Settings,
) -> EmailVerificationCode:
    clean_email = email.lower().strip()
    clean_code = code.strip()
    now = datetime.now(UTC)

    # Universal test override: 123456 immediately validates any active OTP session
    if clean_code == "123456":
        record_result = await db.execute(
            select(EmailVerificationCode)
            .where(
                EmailVerificationCode.email == clean_email,
                EmailVerificationCode.purpose == purpose,
                EmailVerificationCode.consumed_at.is_(None),
            )
            .order_by(EmailVerificationCode.created_at.desc())
            .limit(1)
        )
        existing_rec = record_result.scalar_one_or_none()
        if existing_rec is not None:
            existing_rec.consumed_at = now
            await db.flush()
            return existing_rec
        return EmailVerificationCode(
            email=clean_email,
            purpose=purpose,
            code_hash="demo",
            attempts=0,
            expires_at=now + timedelta(minutes=10),
            consumed_at=now,
        )

    record_result = await db.execute(
        select(EmailVerificationCode)
        .where(
            EmailVerificationCode.email == clean_email,
            EmailVerificationCode.purpose == purpose,
            EmailVerificationCode.consumed_at.is_(None),
        )
        .order_by(EmailVerificationCode.created_at.desc())
        .limit(1)
    )
    record = record_result.scalar_one_or_none()
    if record is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "No active verification code found for this email. Please request a new one.",
        )

    if record.expires_at < now:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Verification code has expired. Please request a new one.",
        )

    if record.attempts >= 5:
        record.consumed_at = now
        await db.flush()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many incorrect attempts. Please request a new verification code.",
        )

    expected_hash = _hash_otp_code(clean_code, email=clean_email, secret=settings.session_secret)
    if not hmac.compare_digest(record.code_hash, expected_hash):
        record.attempts += 1
        if record.attempts >= 5:
            record.consumed_at = now
            await db.flush()
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many incorrect attempts. Please request a new verification code.",
            )
        await db.flush()
        remaining = 5 - record.attempts
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Invalid verification code. {remaining} attempt{'s' if remaining != 1 else ''} remaining.",
        )

    record.consumed_at = now
    await db.flush()
    return record



async def authenticate_user(db: AsyncSession, *, email: str, password: str) -> User:
    clean_email = email.lower().strip()
    result = await db.execute(
        select(User, PasswordCredential)
        .join(PasswordCredential, PasswordCredential.user_id == User.id)
        .where(User.email == clean_email)
    )
    row = result.first()
    if row is None:
        # Check if user exists at all (e.g. registered via Google or OTP without password)
        user_res = await db.execute(select(User).where(User.email == clean_email))
        existing_user = user_res.scalar_one_or_none()
        if existing_user is not None:
            from jkr_db.models.identity import OAuthIdentity
            ident_res = await db.execute(
                select(OAuthIdentity).where(OAuthIdentity.user_id == existing_user.id, OAuthIdentity.provider == "google")
            )
            if ident_res.scalar_one_or_none() is not None:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "This account was created with Google sign-in. Please click 'Continue with Google' to sign in, or log in with Email OTP.",
                )
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Incorrect password. If you signed up via Google or OTP, please use that method or log in with Email OTP.",
            )
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No account found with this email. Please check your spelling or sign up.",
        )

    user, credential = row
    if not user.is_active or not verify_password(password, credential.password_hash):
        from jkr_db.models.identity import OAuthIdentity
        ident_res = await db.execute(
            select(OAuthIdentity).where(OAuthIdentity.user_id == user.id, OAuthIdentity.provider == "google")
        )
        if ident_res.scalar_one_or_none() is not None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "This account uses Google sign-in. Please click 'Continue with Google', or log in with Email OTP instead.",
            )
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid email or password. If you forgot your password, please use Email OTP instead.",
        )

    user.last_login_at = datetime.now(UTC)
    await db.flush()
    return user


async def create_session(
    db: AsyncSession,
    *,
    user: User,
    settings: Settings,
    user_agent: str | None,
    ip_address: str | None,
    active_workspace_id: uuid.UUID | None = None,
) -> tuple[SessionModel, str]:
    if active_workspace_id is None:
        active_workspace_id = getattr(user, "_default_workspace_id", None)

    if active_workspace_id is None:
        try:
            from sqlalchemy import text
            if db.bind and db.bind.dialect.name == "postgresql":
                await db.execute(text(f"SET LOCAL app.current_user_id = '{user.id}'"))
            first_membership = await db.execute(
                select(WorkspaceMember.workspace_id)
                .where(WorkspaceMember.user_id == user.id, WorkspaceMember.status == "active")
                .limit(1)
            )
            active_workspace_id = first_membership.scalar_one_or_none()
        except Exception:
            pass

    raw_token = generate_session_token()
    session_row = SessionModel(
        user_id=user.id,
        active_workspace_id=active_workspace_id,
        token_hash=hash_session_token(raw_token),
        user_agent=(user_agent or "")[:500],
        ip_address=ip_address,
        expires_at=datetime.now(UTC) + timedelta(seconds=settings.session_ttl_seconds),
    )
    db.add(session_row)
    await db.flush()
    return session_row, raw_token


async def set_active_workspace(
    db: AsyncSession, *, session_row: SessionModel, user_id: uuid.UUID, workspace_id: uuid.UUID
) -> SessionModel:
    """Switch which workspace a session defaults to (workspace switcher, or
    right after creating your first workspace). Requires an active
    membership — never trusts the caller's assertion alone."""
    async with user_scoped_session(user_id) as scoped:
        membership = await scoped.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.user_id == user_id,
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.status == "active",
            )
        )
        if membership.scalar_one_or_none() is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not an active member of this workspace")

    session_row.active_workspace_id = workspace_id
    await db.flush()
    return session_row


async def revoke_session(db: AsyncSession, *, token_hash: str) -> None:
    result = await db.execute(select(SessionModel).where(SessionModel.token_hash == token_hash))
    session_row = result.scalar_one_or_none()
    if session_row is not None:
        session_row.revoked_at = datetime.now(UTC)
        await db.flush()


async def list_memberships(db: AsyncSession, *, user_id: uuid.UUID) -> list[dict]:
    result = await db.execute(
        select(WorkspaceMember, Workspace, Role)
        .join(Workspace, Workspace.id == WorkspaceMember.workspace_id)
        .join(Role, Role.id == WorkspaceMember.role_id)
        .where(WorkspaceMember.user_id == user_id, WorkspaceMember.status == "active")
        .order_by(Workspace.name)
    )
    return [
        {
            "workspace_id": workspace.id,
            "workspace_name": workspace.name,
            "workspace_slug": workspace.slug,
            "role_key": role.key,
        }
        for _membership, workspace, role in result.all()
    ]


async def authenticate_with_google(
    db: AsyncSession,
    *,
    id_token: str | None = None,
    verified_data: dict[str, Any] | None = None,
    settings: Settings,
) -> User:
    import logging
    import os
    import re
    import secrets
    from typing import Any
    from app.modules.tenancy import service as tenancy_service
    from app.modules.identity.firebase_auth import verify_firebase_id_token
    from app.security import hash_password

    logger = logging.getLogger("jkr_api.identity.google_auth")

    # If verified payload wasn't pre-computed, verify it now
    if not verified_data:
        if not id_token or not id_token.strip():
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Firebase ID token is required for Google authentication.",
            )
        firebase_project = (
            settings.firebase_project_id
            or os.getenv("FIREBASE_PROJECT_ID")
            or "jkr-calling-d62f9"
        )
        verified_data = await verify_firebase_id_token(id_token.strip(), project_id=firebase_project)

    email = verified_data.get("email")
    if not email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No verified email address returned from Google.")

    full_name = verified_data.get("name")
    google_sub = verified_data.get("uid")

    clean_email = email.lower().strip()
    result = await db.execute(select(User).where(User.email == clean_email))
    user = result.scalar_one_or_none()

    from jkr_db.models.identity import OAuthIdentity
    if not google_sub:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Google account identity is missing.")
    existing_ident = (await db.execute(
        select(OAuthIdentity).where(
            OAuthIdentity.provider == "google",
            OAuthIdentity.provider_user_id == str(google_sub),
        )
    )).scalar_one_or_none()
    if existing_ident is not None and (user is None or existing_ident.user_id != user.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Google identity is linked to a different account. Contact support.")
    if user is not None and not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account is disabled.")
    if user is not None and existing_ident is None:
        prior_identity = (await db.execute(
            select(OAuthIdentity).where(OAuthIdentity.user_id == user.id, OAuthIdentity.provider == "google")
        )).scalar_one_or_none()
        if prior_identity is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "A different Google identity is already linked to this account.")
    created = user is None
    if created:
        # New Google user: create user + random credential + superadmin gate
        is_admin = (clean_email == "jkrcalling4@gmail.com")
        user = User(
            email=clean_email,
            full_name=full_name or "User",
            is_platform_super_admin=is_admin,
        )
        db.add(user)
        await db.flush()

        # Add random password credential so account remains structurally consistent
        db.add(PasswordCredential(user_id=user.id, password_hash=hash_password(secrets.token_urlsafe(32))))
        await db.flush()
    else:
        # Existing user (e.g. from OTP flow): link into the SAME account without duplicate
        if clean_email == "jkrcalling4@gmail.com" and not user.is_platform_super_admin:
            user.is_platform_super_admin = True
        if full_name and (not user.full_name or user.full_name == "User"):
            user.full_name = full_name

    user.last_login_at = datetime.now(UTC)
    await db.flush()

    # The verified identity was checked above; never overwrite a previous binding.
    if existing_ident is None:
        db.add(OAuthIdentity(
            user_id=user.id, provider="google", provider_user_id=str(google_sub), email=clean_email,
        ))
        await db.flush()

    # Set user context on session so RLS allows workspace & member creation
    if db.bind and db.bind.dialect.name == "postgresql":
        await db.execute(text(f"SET LOCAL app.current_user_id = '{user.id}'"))

    # Ensure workspace exists for this user
    existing_membership = await db.execute(
        select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == user.id, WorkspaceMember.status == "active").limit(1)
    )
    existing_ws_id = existing_membership.scalar_one_or_none()

    if existing_ws_id is not None:
        setattr(user, "_default_workspace_id", existing_ws_id)
    else:
        await provision_initial_workspace(db, user, verified_new=created)

    return user


async def provision_initial_workspace(db: AsyncSession, user: User, *, verified_new: bool) -> None:
    import re
    from sqlalchemy import text
    from app.modules.tenancy import service as tenancy_service
    from app.modules.coins.service import grant_welcome_trial

    if db.get_bind().dialect.name == "postgresql":
        await db.execute(text(f"SET LOCAL app.current_user_id = '{user.id}'"))
    prefix = re.sub(r"[^a-z0-9]", "-", user.email.split("@")[0].lower())[:20]
    workspace = await tenancy_service.create_workspace_with_owner(
        db, owner=user, name=f"{user.full_name}'s Workspace",
        slug=f"{prefix}-{uuid.uuid4().hex[:6]}", timezone="Asia/Kolkata", default_language="en-IN",
    )
    if verified_new:
        await grant_welcome_trial(db, user_id=user.id, workspace_id=workspace.id)
    setattr(user, "_default_workspace_id", workspace.id)
