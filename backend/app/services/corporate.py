"""
Precision AI - Corporate domain policy & employee provisioning helpers.
"""

import secrets
import string
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.catalog import AllowedDomain


def generate_temp_password(length: int = 14) -> str:
    """Generate a random temporary password satisfying the password complexity rules."""
    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits
    special = "!@#$%&*"
    chars = [
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(special),
    ]
    pool = upper + lower + digits + special
    chars += [secrets.choice(pool) for _ in range(max(8, length) - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def email_domain(email: str) -> str:
    return email.strip().lower().rsplit("@", 1)[-1]


async def active_corporate_domains(db: AsyncSession) -> list[str]:
    settings = get_settings()
    if settings.ALLOWED_EMAIL_DOMAINS.strip():
        return [d.strip().lower().lstrip("@") for d in settings.ALLOWED_EMAIL_DOMAINS.split(",") if d.strip()]
    rows = (await db.execute(
        select(AllowedDomain.domain).where(AllowedDomain.is_active.is_(True)).order_by(AllowedDomain.domain)
    )).scalars().all()
    return [d.lower() for d in rows]


async def is_corporate_email_allowed(db: AsyncSession, email: str, *, enforce_db_domains: bool = True) -> tuple[bool, list[str]]:
    """Verify the email address belongs to an approved corporate domain."""
    settings = get_settings()
    env_domains = [d.strip().lower().lstrip("@") for d in settings.ALLOWED_EMAIL_DOMAINS.split(",") if d.strip()]
    if env_domains:
        domains = env_domains
    elif settings.APP_ENV == "test" and not enforce_db_domains:
        return True, []
    else:
        domains = await active_corporate_domains(db)
    if not domains:
        return True, []
    return email_domain(email) in domains, domains


def sso_ready() -> bool:
    s = get_settings()
    return bool(s.SSO_ENABLED and s.SSO_CLIENT_ID.strip() and s.SSO_ISSUER_URL.strip())
