"""
Precision AI - Administration: analytics, users, categories, system status, index maintenance, audit.
"""

import asyncio
import csv
import io
import re
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.serializers import iso, user_out
from app.core.config import get_settings
from app.core.deps import require_role
from app.core.security import hash_password
from app.database import get_db
from app.llm.router import available_tiers
from app.models.agent import AuditLog, LLMUsageLog
from app.models.catalog import AllowedDomain
from app.models.department import Department
from app.models.ticket import TicketCategory
from app.models.user import Role, User
from app.services import analytics, auth as auth_svc, corporate, tickets as ticket_svc
from app.vector_store import get_index_manager

router = APIRouter(prefix="/admin", tags=["Admin"])
admin_only = require_role("admin")
settings = get_settings()


class UserUpdate(BaseModel):
    role: Optional[Literal["employee", "it_support", "admin"]] = None
    is_active: Optional[bool] = None
    department_id: Optional[int] = None


class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    department_id: Optional[int] = None
    keywords: list[str] = Field(default_factory=list, max_length=60)


class UserCreateIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    email: EmailStr
    username: Optional[str] = Field(default=None, min_length=3, max_length=50)
    role: Literal["employee", "it_support", "admin"] = "employee"
    department_id: Optional[int] = None
    job_title: Optional[str] = Field(default=None, max_length=150)
    location: Optional[str] = Field(default=None, max_length=150)
    temporary_password: Optional[str] = Field(default=None, min_length=8, max_length=128)
    must_change_password: bool = True

    @field_validator("username")
    @classmethod
    def valid_username(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip().lower()
        if not re.fullmatch(r"[a-z0-9_.]+", v):
            raise ValueError("Username may contain letters, numbers, '.' and '_' only")
        return v


class BulkImportIn(BaseModel):
    csv_text: str = Field(min_length=5, max_length=200000)


class DomainIn(BaseModel):
    domain: str = Field(min_length=3, max_length=255)
    organization_name: Optional[str] = Field(default=None, max_length=255)

    @field_validator("domain")
    @classmethod
    def clean_domain(cls, v: str) -> str:
        d = v.strip().lower().lstrip("@")
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", d):
            raise ValueError("Enter a valid domain such as company.in")
        return d


@router.get("/analytics")
async def get_analytics(days: int = Query(30, ge=7, le=365), db: AsyncSession = Depends(get_db),
                        user: User = Depends(admin_only)):
    return await analytics.admin_analytics(db, days)


@router.get("/users")
async def list_users(db: AsyncSession = Depends(get_db), user: User = Depends(admin_only)):
    rows = (await db.execute(select(User).order_by(User.created_at.desc()))).unique().scalars().all()
    return [user_out(u) for u in rows]


@router.patch("/users/{user_id}")
async def update_user(user_id: int, data: UserUpdate, request: Request, db: AsyncSession = Depends(get_db),
                      admin: User = Depends(admin_only)):
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == admin.id and (data.role not in (None, "admin") or data.is_active is False):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot demote or deactivate yourself")
    changes = data.model_dump(exclude_unset=True)
    ip = request.client.host if request.client else None
    if "department_id" in changes and data.department_id is not None:
        dept = await db.get(Department, data.department_id)
        if dept is None or not dept.is_active:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown department")
    if data.role and data.role != target.role_name:
        role = (await db.execute(select(Role).where(Role.name == data.role))).scalar_one()
        await ticket_svc.audit(db, "role_changed", user_id=admin.id, resource_type="user", resource_id=target.id,
                               ip_address=ip, details={"from": target.role_name, "to": data.role})
        # authorisation reads the role from the database on every request, so the change applies immediately
        target.role_id = role.id
        target.role = role
    if data.is_active is not None and data.is_active != target.is_active:
        target.is_active = data.is_active
        action = "user_reactivated" if data.is_active else "user_deactivated"
        await ticket_svc.audit(db, action, user_id=admin.id, resource_type="user", resource_id=target.id, ip_address=ip)
        if not data.is_active:
            await auth_svc.revoke_user_sessions(db, target.id, "deactivated")
    if "department_id" in changes and data.department_id != target.department_id:
        await ticket_svc.audit(db, "user_department_changed", user_id=admin.id, resource_type="user",
                               resource_id=target.id, ip_address=ip,
                               details={"from": target.department_id, "to": data.department_id})
        target.department_id = data.department_id
    await db.flush()
    await db.refresh(target)
    return user_out(target)


@router.post("/categories", status_code=status.HTTP_201_CREATED)
async def create_category(data: CategoryIn, db: AsyncSession = Depends(get_db), admin: User = Depends(admin_only)):
    """Categories are data, not code: new ones are immediately used by the rule classifier."""
    if (await db.execute(select(TicketCategory).where(TicketCategory.name == data.name))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Category exists")
    cat = TicketCategory(name=data.name, description=data.description, department_id=data.department_id,
                         keywords=[k.lower().strip() for k in data.keywords if k.strip()])
    db.add(cat)
    await db.flush()
    await ticket_svc.audit(db, "category_created", user_id=admin.id, resource_type="category", resource_id=cat.id)
    return {"id": cat.id, "name": cat.name}


@router.get("/system")
async def system_status(user: User = Depends(admin_only)):
    return {
        "environment": settings.APP_ENV,
        "database": "sqlite" if settings.is_sqlite else "postgresql",
        "llm": {
            "small": {"provider": settings.LLM_SMALL_PROVIDER, "model": settings.tier_model("small")},
            "large": {"provider": settings.LLM_LARGE_PROVIDER, "model": settings.tier_model("large")},
            "available": await available_tiers(),
        },
        "vector_store": {"backend": "faiss", **get_index_manager().stats()},
        "thresholds": {
            "duplicate": settings.DUPLICATE_SIMILARITY_THRESHOLD, "solution_reuse": settings.SOLUTION_REUSE_THRESHOLD,
            "related": settings.RELATED_SIMILARITY_THRESHOLD, "kb_relevance": settings.KB_RELEVANCE_THRESHOLD,
            "incident": settings.INCIDENT_SIMILARITY_THRESHOLD,
        },
        "incident_window_minutes": settings.INCIDENT_WINDOW_MINUTES,
        "incident_min_tickets": settings.INCIDENT_MIN_TICKETS,
        "agent_max_attempts": settings.AGENT_MAX_ATTEMPTS,
        "diagnostic_tools_enabled": settings.AGENT_TOOLS_ENABLED,
    }


@router.post("/index/rebuild")
async def rebuild_index(db: AsyncSession = Depends(get_db), admin: User = Depends(admin_only)):
    report = await get_index_manager().rebuild_all(db)
    await ticket_svc.audit(db, "vector_index_rebuilt", user_id=admin.id, details=report)
    return report


@router.get("/audit-logs")
async def audit_logs(limit: int = Query(100, ge=1, le=500), db: AsyncSession = Depends(get_db),
                     user: User = Depends(admin_only)):
    rows = (await db.execute(select(AuditLog, User.full_name).outerjoin(User, AuditLog.user_id == User.id)
                             .order_by(AuditLog.id.desc()).limit(limit))).all()
    return [{"id": a.id, "action": a.action, "user": name, "resource_type": a.resource_type,
             "resource_id": a.resource_id, "details": a.details, "ip_address": a.ip_address,
             "created_at": iso(a.created_at)} for a, name in rows]


@router.get("/llm-calls")
async def llm_calls(limit: int = Query(50, ge=1, le=500), db: AsyncSession = Depends(get_db),
                    user: User = Depends(admin_only)):
    rows = (await db.execute(select(LLMUsageLog).order_by(LLMUsageLog.id.desc()).limit(limit))).scalars().all()
    return [{"id": r.id, "provider": r.provider, "model": r.model, "tier": r.tier, "purpose": r.purpose,
             "tokens": r.prompt_tokens + r.completion_tokens, "cost": r.estimated_cost, "cache_hit": r.cache_hit,
             "success": r.success, "error": r.error, "latency_ms": r.latency_ms, "ticket_id": r.ticket_id,
             "created_at": iso(r.created_at)} for r in rows]


@router.get("/departments")
async def departments(db: AsyncSession = Depends(get_db), user: User = Depends(admin_only)):
    rows = (await db.execute(select(Department).order_by(Department.name))).scalars().all()
    return [{"id": d.id, "name": d.name, "code": d.code, "is_support_team": d.is_support_team,
             "escalation_email": d.escalation_email} for d in rows]


async def _provision_user(db: AsyncSession, *, full_name: str, email: str, username: Optional[str],
                          role_name: str, department_id: Optional[int], job_title: Optional[str],
                          location: Optional[str], temp_pw: Optional[str],
                          must_change_password: bool) -> tuple[User, str]:
    clean_email = email.strip().lower()
    allowed, domains = await corporate.is_corporate_email_allowed(
        db, clean_email, enforce_db_domains=(settings.APP_ENV != "test")
    )
    if not allowed:
        hint = ", ".join(f"@{d}" for d in domains[:3])
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"Email domain must match an approved corporate domain ({hint})")
    uname = (username or clean_email.split("@", 1)[0]).strip().lower()
    uname = re.sub(r"[^a-z0-9_.]+", ".", uname).strip(".")[:50] or "employee"
    dup = (await db.execute(select(User.id).where(or_(User.email == clean_email, User.username == uname)))).first()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Email or username already exists ({clean_email})")
    if department_id is not None:
        dept = await db.get(Department, department_id)
        if dept is None or not dept.is_active:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown department")
    role = (await db.execute(select(Role).where(Role.name == role_name))).scalar_one()
    raw_pw = temp_pw or corporate.generate_temp_password()
    user = User(
        email=clean_email, username=uname,
        password_hash=await asyncio.to_thread(hash_password, raw_pw),
        full_name=full_name.strip(), role_id=role.id, department_id=department_id,
        job_title=job_title.strip() if job_title else None,
        location=location.strip() if location else None,
        is_active=True, must_change_password=must_change_password,
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user, raw_pw


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(data: UserCreateIn, request: Request, db: AsyncSession = Depends(get_db),
                      admin: User = Depends(admin_only)):
    user, temp_pw = await _provision_user(
        db, full_name=data.full_name, email=data.email, username=data.username,
        role_name=data.role, department_id=data.department_id, job_title=data.job_title,
        location=data.location, temp_pw=data.temporary_password,
        must_change_password=data.must_change_password,
    )
    ip = request.client.host if request.client else None
    await ticket_svc.audit(db, "user_created", user_id=admin.id, resource_type="user", resource_id=user.id,
                           ip_address=ip, details={"role": data.role, "email": user.email})
    return {"user": user_out(user), "temporary_password": temp_pw}


@router.post("/users/import", status_code=status.HTTP_201_CREATED)
async def import_users(data: BulkImportIn, request: Request, db: AsyncSession = Depends(get_db),
                       admin: User = Depends(admin_only)):
    reader = csv.DictReader(io.StringIO(data.csv_text.strip()))
    if not reader.fieldnames or not {"full_name", "email"} <= {f.strip().lower() for f in reader.fieldnames}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "CSV must include at least full_name and email columns")
    depts = {d.name.lower(): d.id for d in (await db.execute(select(Department))).scalars()}
    created: list[dict] = []
    skipped: list[dict] = []
    for line_no, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        full_name, email = row.get("full_name", ""), row.get("email", "")
        if not full_name or "@" not in email:
            skipped.append({"line": line_no, "email": email, "reason": "Missing full_name or valid email"})
            continue
        dept_id = depts.get(row.get("department", "").lower()) if row.get("department") else None
        role_name = row.get("role", "employee").lower() or "employee"
        if role_name not in ("employee", "it_support", "admin"):
            role_name = "employee"
        try:
            async with db.begin_nested():
                user, temp_pw = await _provision_user(
                    db, full_name=full_name, email=email, username=row.get("username") or None,
                    role_name=role_name, department_id=dept_id, job_title=row.get("job_title") or None,
                    location=row.get("location") or None, temp_pw=None, must_change_password=True,
                )
            created.append({"username": user.username, "email": user.email, "full_name": user.full_name,
                            "temporary_password": temp_pw})
        except HTTPException as exc:
            skipped.append({"line": line_no, "email": email, "reason": str(exc.detail)})

    ip = request.client.host if request.client else None
    await ticket_svc.audit(db, "users_bulk_imported", user_id=admin.id, resource_type="user",
                           ip_address=ip, details={"created": len(created), "skipped": len(skipped)})
    return {"created": created, "skipped": skipped}


@router.get("/domains")
async def list_domains(db: AsyncSession = Depends(get_db), admin: User = Depends(admin_only)):
    rows = (await db.execute(select(AllowedDomain).order_by(AllowedDomain.domain))).scalars().all()
    return [{"id": d.id, "domain": d.domain, "organization_name": d.organization_name,
             "is_active": d.is_active, "created_at": iso(d.created_at)} for d in rows]


@router.post("/domains", status_code=status.HTTP_201_CREATED)
async def add_domain(data: DomainIn, request: Request, db: AsyncSession = Depends(get_db),
                     admin: User = Depends(admin_only)):
    if (await db.execute(select(AllowedDomain.id).where(AllowedDomain.domain == data.domain))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Domain already configured")
    row = AllowedDomain(domain=data.domain, organization_name=data.organization_name, is_active=True)
    db.add(row)
    await db.flush()
    ip = request.client.host if request.client else None
    await ticket_svc.audit(db, "domain_added", user_id=admin.id, resource_type="allowed_domain",
                           resource_id=row.id, ip_address=ip, details={"domain": row.domain})
    return {"id": row.id, "domain": row.domain, "organization_name": row.organization_name,
            "is_active": row.is_active, "created_at": iso(row.created_at)}


@router.patch("/domains/{domain_id}")
async def toggle_domain(domain_id: int, active: bool, request: Request, db: AsyncSession = Depends(get_db),
                        admin: User = Depends(admin_only)):
    row = await db.get(AllowedDomain, domain_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Domain not found")
    row.is_active = active
    ip = request.client.host if request.client else None
    await ticket_svc.audit(db, "domain_updated", user_id=admin.id, resource_type="allowed_domain",
                           resource_id=row.id, ip_address=ip, details={"domain": row.domain, "is_active": active})
    return {"id": row.id, "domain": row.domain, "is_active": row.is_active}


@router.delete("/domains/{domain_id}")
async def delete_domain(domain_id: int, request: Request, db: AsyncSession = Depends(get_db),
                        admin: User = Depends(admin_only)):
    row = await db.get(AllowedDomain, domain_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Domain not found")
    domain = row.domain
    await db.delete(row)
    ip = request.client.host if request.client else None
    await ticket_svc.audit(db, "domain_removed", user_id=admin.id, resource_type="allowed_domain",
                           resource_id=domain_id, ip_address=ip, details={"domain": domain})
    return {"deleted": True}
