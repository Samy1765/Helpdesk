"""
Precision AI - Seed data (synthetic; no real personal information).

  python -m app.database.seed               # reference data + KB + history (+ demo company) + live simulation
  python -m app.database.seed --no-simulate # skip replaying live reports through the agent
  python -m app.database.seed --demo        # force the demo company on (default: SEED_DEMO_DATA)

Idempotent: reference data is upserted by natural key; tickets are only seeded into an empty DB.
The "live" reports are replayed through the real chat/agent pipeline, so the agent runs, incidents,
duplicates and LLM-usage metrics shown on dashboards are produced by the system itself.
"""

import argparse
import asyncio
import json
import re
from datetime import date, timedelta

from sqlalchemy import func, select

from app.core.config import PROJECT_DIR, get_settings
from app.core.logging import setup_logging
from app.core.security import hash_password
from app.database import async_session_factory, utcnow
from app.database.demo import demo_accounts, seed_demo_company
from app.models import (
    AllowedDomain, ChatPrompt, ClassificationIntent, Department, ExternalService, KnowledgeDocument, MonitoredEndpoint,
    Role, SolutionConfidence, Ticket, TicketCategory, TicketEscalation, TicketSolution, TicketStatus, User,
)
from app.services import knowledge, tickets as ticket_svc
from app.services.classification import detect_intent, extract_entities
from app.vector_store import get_index_manager

DATA = PROJECT_DIR / "data"
# Fictional company used by every seeded account and address (reserved for demos; not a real organisation)
DEMO_DOMAIN = "acme-demo.in"

ROLES = {
    "employee": ("Employee - submits and tracks own tickets", {"tickets": "own"}),
    "it_support": ("IT support agent - manages assigned and escalated tickets", {"tickets": "queue", "knowledge": "curate"}),
    "admin": ("Administrator - full access, analytics and user management", {"all": True}),
}

# (name, code, description, is_support_team)
DEPARTMENTS = [
    ("Service Desk", "SERVICE_DESK", "First-line IT service desk (fallback queue)", True),
    ("Network Team", "NETWORK", "Network, Wi-Fi and VPN infrastructure", True),
    ("Identity & Access Team", "IAM", "Accounts, passwords, MFA and access", True),
    ("Email & Collaboration Team", "EMAIL", "Exchange, Outlook, Teams", True),
    ("Database Team", "DATABASE", "Database administration", True),
    ("Hardware Support", "HARDWARE", "Laptops, peripherals and repairs", True),
    ("Security Team", "SECURITY", "Security operations and incident response", True),
    ("Server Operations", "SERVER_OPS", "Servers, hosting and application platforms", True),
    ("Software Support", "SOFTWARE", "Application support and licensing", True),
    ("Print Services", "PRINT", "Printers and scanning", True),
    ("Finance", "BU_FINANCE", "Business unit", False),
    ("Engineering", "BU_ENGINEERING", "Business unit", False),
    ("Product Design", "BU_DESIGN", "Business unit", False),
    ("Sales", "BU_SALES", "Business unit", False),
    ("Human Resources", "BU_HR", "Business unit", False),
]

CATEGORY_DEPARTMENT = {
    "VPN": "NETWORK", "Network": "NETWORK", "Password": "IAM", "Email": "EMAIL", "Database": "DATABASE",
    "Hardware": "HARDWARE", "Security": "SECURITY", "Server": "SERVER_OPS", "Software": "SOFTWARE", "Printer": "PRINT",
}
CATEGORY_DESCRIPTIONS = {
    "VPN": "Remote access / VPN connectivity", "Network": "Wi-Fi, wired and internet connectivity",
    "Password": "Passwords, lockouts and MFA", "Email": "Email, Outlook, calendar and Teams",
    "Database": "Database access and performance", "Hardware": "Laptops, monitors and peripherals",
    "Security": "Phishing, malware and suspicious activity", "Server": "Server and hosted service outages",
    "Software": "Installation, licensing and application errors", "Printer": "Printing and scanning",
}

# username, full name, role, department code, job title, location, password
USERS = [
    ("admin", "Morgan Admin", "admin", "SERVICE_DESK", "IT Operations Manager", "Pune HQ", "Admin@123"),
    ("itsupport", "Alex Kumar", "it_support", "NETWORK", "Network Engineer", "Bengaluru Office", "Support@123"),
    ("iam.agent", "Rohan Deshmukh", "it_support", "IAM", "Identity Engineer", "Pune HQ", "Support@123"),
    ("mail.agent", "Meenakshi Sundaram", "it_support", "EMAIL", "Messaging Engineer", "Bengaluru Office", "Support@123"),
    ("hw.agent", "Vikramaditya Joshi", "it_support", "HARDWARE", "Hardware Technician", "Pune HQ", "Support@123"),
    ("sec.agent", "Tanya Kulkarni", "it_support", "SECURITY", "Security Analyst", "Bengaluru Office", "Support@123"),
    ("dba.agent", "Sandeep Tiwari", "it_support", "DATABASE", "Database Administrator", "Pune HQ", "Support@123"),
    ("ops.agent", "Karthik Subramanian", "it_support", "SERVER_OPS", "Site Reliability Engineer", "Chennai Plant", "Support@123"),
    ("app.agent", "Shreya Banerjee", "it_support", "SOFTWARE", "Application Support Analyst", "Bengaluru Office", "Support@123"),
    ("print.agent", "Pranav Gokhale", "it_support", "PRINT", "Print Services Technician", "Pune HQ", "Support@123"),
    ("desk.agent", "Aditi Chawla", "it_support", "SERVICE_DESK", "Service Desk Analyst", "Hyderabad Hub", "Support@123"),
    ("aarav.sharma", "Aarav Sharma", "it_support", "SERVICE_DESK", "Service Desk Engineer", "Bengaluru Office", "Support@123"),
    ("johndoe", "John Doe", "employee", "BU_ENGINEERING", "Software Engineer", "NYC Campus", "Employee@123"),
    ("arivera", "Alex Rivera", "employee", "BU_DESIGN", "Staff Product Designer", "NYC Campus", "Employee@123"),
    ("schen", "Sarah Chen", "employee", "BU_ENGINEERING", "Backend Engineer", "Core Infra", "Employee@123"),
    ("dmiller", "David Miller", "employee", "BU_FINANCE", "Payroll Specialist", "Payroll Ops", "Employee@123"),
    ("pnair", "Priya Nair", "employee", "BU_SALES", "Account Executive", "Remote", "Employee@123"),
    ("jokafor", "Joy Okafor", "employee", "BU_HR", "HR Partner", "HQ", "Employee@123"),
    ("lgarcia", "Luis Garcia", "employee", "BU_DESIGN", "UX Researcher", "NYC Campus", "Employee@123"),
    ("tbrooks", "Tessa Brooks", "employee", "BU_FINANCE", "Financial Analyst", "HQ", "Employee@123"),
    ("mkim", "Min Kim", "employee", "BU_ENGINEERING", "Data Engineer", "Remote", "Employee@123"),
    ("rpatel", "Ravi Patel", "employee", "BU_SALES", "Sales Engineer", "HQ", "Employee@123"),
    ("hsingh", "Harper Singh", "employee", "BU_HR", "Recruiter", "HQ", "Employee@123"),
    ("ewhite", "Elena White", "employee", "BU_FINANCE", "Accountant", "HQ", "Employee@123"),
    ("fzhang", "Felix Zhang", "employee", "BU_FINANCE", "Controller", "HQ", "Employee@123"),
    ("gadams", "Grace Adams", "employee", "BU_FINANCE", "Accounts Payable Lead", "HQ", "Employee@123"),
    ("kwright", "Kai Wright", "employee", "BU_ENGINEERING", "QA Engineer", "Remote", "Employee@123"),
    ("bcooper", "Blair Cooper", "employee", "BU_SALES", "Sales Manager", "HQ", "Employee@123"),
    ("diya.desai", "Diya Desai", "employee", "BU_ENGINEERING", "Frontend Engineer", "Pune HQ", "Employee@123"),
    ("kabir.verma", "Kabir Verma", "employee", "BU_DESIGN", "Product Designer", "Bengaluru Office", "Employee@123"),
    ("anushka.nair", "Anushka Nair", "employee", "BU_FINANCE", "Finance Analyst", "Mumbai Office", "Employee@123"),
    ("siddharth.rao", "Siddharth Rao", "employee", "BU_SALES", "Solutions Consultant", "Hyderabad Hub", "Employee@123"),
    ("neha.chatterjee", "Neha Chatterjee", "employee", "BU_HR", "People Operations Partner", "Pune HQ", "Employee@123"),
]


def parse_front_matter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if not m:
        return {}, text
    meta = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
    return {k.strip(): v.strip() for k, v in meta.items()}, m.group(2).strip()


async def seed_reference(db, demo_users: bool = True) -> dict:
    catalog = json.loads((DATA / "seed" / "reference_catalog.json").read_text(encoding="utf-8"))
    cat_keywords = catalog.get("category_keywords", {})

    roles = {}
    for name, (desc, perms) in ROLES.items():
        role = (await db.execute(select(Role).where(Role.name == name))).scalar_one_or_none()
        if role is None:
            role = Role(name=name, description=desc, permissions=perms)
            db.add(role)
        roles[name] = role
    depts = {}
    for name, code, desc, support in DEPARTMENTS:
        d = (await db.execute(select(Department).where(Department.code == code))).scalar_one_or_none()
        if d is None:
            d = Department(name=name, code=code, description=desc, is_support_team=support,
                           escalation_email=f"{code.lower().replace('_', '-')}@{DEMO_DOMAIN}" if support else None)
            db.add(d)
        depts[code] = d
    await db.flush()
    for cat, dept_code in CATEGORY_DEPARTMENT.items():
        c = (await db.execute(select(TicketCategory).where(TicketCategory.name == cat))).unique().scalar_one_or_none()
        if c is None:
            db.add(TicketCategory(name=cat, description=CATEGORY_DESCRIPTIONS[cat], department_id=depts[dept_code].id,
                                  keywords=cat_keywords.get(cat, [cat.lower()])))
    await db.flush()
    cats = {c.name: c for c in (await db.execute(select(TicketCategory))).unique().scalars()}

    # Classification intents (database-backed rules)
    existing_intents = set((await db.execute(select(ClassificationIntent.name))).scalars().all())
    for idx, row in enumerate(catalog.get("intents", [])):
        if row["name"] in existing_intents or row["category"] not in cats:
            continue
        db.add(ClassificationIntent(
            name=row["name"], category_id=cats[row["category"]].id, label=row["label"],
            patterns=row["patterns"], priority_order=idx, is_active=True,
        ))

    # External cloud services (database-backed outage/news monitoring)
    existing_services = set((await db.execute(select(ExternalService.key))).scalars().all())
    for svc in catalog.get("external_services", []):
        if svc["key"] in existing_services:
            continue
        db.add(ExternalService(
            key=svc["key"], label=svc["label"], keywords=svc["keywords"], title_terms=svc["title_terms"],
            news_query=svc["news_query"], status_kind=svc.get("status_kind"), status_url=svc.get("status_url"),
            default_categories=svc.get("default_categories", []),
            show_on_dashboard=svc.get("show_on_dashboard", True), is_active=True,
        ))

    # Chat intake & starter prompts
    existing_prompts = set((await db.execute(select(ChatPrompt.kind, ChatPrompt.key))).all())
    for p in catalog.get("chat_prompts", []):
        if (p["kind"], p["key"]) in existing_prompts:
            continue
        db.add(ChatPrompt(
            kind=p["kind"], key=p["key"], prompt_text=p["prompt_text"],
            quick_replies=p.get("quick_replies", []), sort_order=p.get("sort_order", 0), is_active=True,
        ))

    # Monitored internal endpoints (from service_catalog.json if present)
    svc_path = DATA / "service_catalog.json"
    if svc_path.exists():
        existing_ep = set((await db.execute(select(MonitoredEndpoint.name))).scalars().all())
        for ep in json.loads(svc_path.read_text(encoding="utf-8")).get("services", []):
            if ep["name"] in existing_ep:
                continue
            db.add(MonitoredEndpoint(
                name=ep["name"], label=ep["label"], probe_type=ep.get("type", "tcp"),
                host=ep.get("host"), port=ep.get("port"), url=ep.get("url"),
                categories=ep.get("categories", []), enabled=ep.get("enabled", True),
            ))

    # Corporate email domains
    existing_domains = set((await db.execute(select(AllowedDomain.domain))).scalars().all())
    for dom in catalog.get("allowed_domains", []):
        dname = dom["domain"].strip().lower()
        if dname in existing_domains:
            continue
        db.add(AllowedDomain(domain=dname, organization_name=dom.get("organization_name"), is_active=True))

    users = {}
    for username, full, role, dept, title, loc, pw in (USERS if demo_users else []):
        u = (await db.execute(select(User).where(User.username == username))).unique().scalar_one_or_none()
        if u is None:
            u = User(username=username, email=f"{username}@{DEMO_DOMAIN}", full_name=full, role=roles[role],
                     department=depts[dept], job_title=title, location=loc, password_hash=hash_password(pw))
            db.add(u)
        users[username] = u
    await db.flush()
    return {"users": users, "categories": cats, "departments": depts}


async def seed_knowledge(db, cats: dict, admin: User | None) -> int:
    """IT runbooks from data/knowledge (upsert by title: re-running adds new articles, never duplicates)."""
    existing = set((await db.execute(select(KnowledgeDocument.title))).scalars().all())
    n = 0
    for path in sorted((DATA / "knowledge").glob("*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
        title = meta.get("title", path.stem)
        if title in existing:
            continue
        cat = cats.get(meta.get("category", ""))
        reviewed = date.fromisoformat(meta["last_reviewed"]) if meta.get("last_reviewed") else None
        await knowledge.create_document(db, title=title, content=body, category_id=cat.id if cat else None,
                                        doc_type=meta.get("doc_type", "runbook"), last_reviewed=reviewed,
                                        created_by=admin.id if admin else None, index=False)
        n += 1
    return n


async def seed_verified_solutions(db, ref: dict) -> int:
    """Human-verified fixes linked to the runbooks: reused by the agent with no LLM call (level L3)."""
    spec = json.loads((DATA / "seed" / "verified_solutions.json").read_text(encoding="utf-8"))["solutions"]
    existing = set((await db.execute(select(TicketSolution.title))).scalars().all())
    users, cats, now = ref["users"], ref["categories"], utcnow()
    n = 0
    for row in spec:
        if row["title"] in existing:
            continue
        engineer = users.get(row["verified_by"]) or users.get("admin")
        sol = await knowledge.create_solution(
            db, title=row["title"], problem=row["problem"], symptoms=row.get("symptoms"),
            solution="Verified fix: " + ". ".join(row["steps"]) + ".", steps=row["steps"],
            category_id=cats[row["category"]].id, intent=row.get("intent"), confidence_level=row["level"],
            source="admin" if row["level"] == SolutionConfidence.ADMIN_VERIFIED else "it_support",
            root_cause=row.get("root_cause"), automated_actions=row.get("automated_actions", []),
            created_by=engineer.id if engineer else None, verified_by=engineer.id if engineer else None, index=False)
        sol.created_at = sol.verified_at = now - timedelta(days=row.get("days_ago", 90))
        sol.times_used, sol.times_successful = row.get("times_used", 1), row.get("times_successful", 1)
        sol.times_failed = sol.times_used - sol.times_successful
        n += 1
    return n


async def seed_history(db, ref: dict) -> int:
    if (await db.execute(select(func.count(Ticket.id)))).scalar():
        return 0
    spec = json.loads((DATA / "seed" / "historical_tickets.json").read_text(encoding="utf-8"))["tickets"]
    users, cats = ref["users"], ref["categories"]
    group_solution: dict = {}
    staff_by_dept = {u.department_id: u for u in users.values() if u.role_name == "it_support"}
    now = utcnow()
    intent_rows = list((await db.execute(select(ClassificationIntent).order_by(ClassificationIntent.priority_order))).scalars())
    intents_map = {i.name: i.label for i in intent_rows}
    for row in sorted(spec, key=lambda r: -r["days_ago"]):
        cat = cats[row["category"]]
        user = users[row["user"]]
        text = f"{row['title']}. {row['description']}"
        created = now - timedelta(days=row["days_ago"], hours=3)
        detected_intent = detect_intent(text, cat.name, intent_rows)
        ticket = await ticket_svc.create_ticket(
            db, user=user, title=row["title"], description=row["description"], category_id=cat.id,
            intent=detected_intent, sub_category=None, entities=extract_entities(text),
            ai_confidence=0.9, classification_method="rules", system_priority=row["priority"],
            priority_confidence=0.9, priority_reason="historical import", status=TicketStatus.NEW,
            source="historical_import")
        ticket.sub_category = intents_map.get(ticket.intent) if ticket.intent else None
        ticket.created_at = created
        res = row.get("resolution")
        if res is None:
            ticket.status = row.get("status", TicketStatus.ESCALATED)
            ticket.department_id = cat.department_id
            db.add(TicketEscalation(ticket_id=ticket.id, department_id=cat.department_id, reason="Historical escalation",
                                    package={"ticket_id": ticket.ticket_number, "summary": ticket.title}))
            continue
        ticket.status = TicketStatus.RESOLVED
        ticket.resolved_at = created + timedelta(hours=row["hours_to_resolve"])
        agent_user = staff_by_dept.get(cat.department_id)
        if res.get("reuse_of"):
            sol = group_solution[res["reuse_of"]]
            sol.times_used += 1
            sol.times_successful += 1
            ticket.resolved_by_ai = True
            ticket.resolution_summary = f"Resolved with {sol.title} (reused knowledge SOL-{sol.id})"
            continue
        ticket.assigned_to = agent_user.id if agent_user else None
        ticket.department_id = cat.department_id
        ticket.resolved_by_ai = res["source"] == "agent"
        ticket.resolution_summary = res["summary"]
        sol = await knowledge.create_solution(
            db, title=ticket.title, problem=ticket.description, solution=res["summary"],
            steps=res.get("steps") or knowledge.steps_from_text(res["summary"]), category_id=cat.id,
            intent=ticket.intent, confidence_level=res["level"], source=res["source"], ticket_id=ticket.id,
            root_cause=res.get("root_cause"), automated_actions=res.get("automated_actions", []),
            created_by=agent_user.id if agent_user else None,
            verified_by=agent_user.id if agent_user and res["level"] in ("human_verified", "admin_verified") else None,
            index=False)
        sol.created_at = ticket.resolved_at or created
        sol.times_used, sol.times_successful = 1, 1
        group_solution[row.get("group", ticket.ticket_number)] = sol
    return len(spec)


async def simulate_live_reports() -> list[str]:
    """Replay employee reports through the real chat + agent pipeline, one request per message."""
    from app.services import chat as chat_svc
    from app.tools.executor import decide
    from app.models import AgentAction

    spec = json.loads((DATA / "seed" / "live_reports.json").read_text(encoding="utf-8"))["reports"]
    log = []
    for rep in spec:
        async with async_session_factory() as db:
            user = (await db.execute(select(User).where(User.username == rep["user"]))).unique().scalar_one()
            await chat_svc.new_conversation(db, user)
            reply = await chat_svc.handle_message(db, user, rep["message"], user_priority=rep.get("user_priority"),
                                                  client_env={"platform": "Win32", "language": "en-US"})
            answers = list(rep.get("answers", []))
            guard = 0
            while reply.stage == "clarifying" and guard < 4:
                guard += 1
                answer = answers.pop(0) if answers else (reply.quick_replies[0] if reply.quick_replies else "Just me")
                reply = await chat_svc.handle_message(db, user, answer)
            await db.commit()
            if rep.get("approve") and reply.ticket_id:
                for a in (await db.execute(select(AgentAction).where(AgentAction.ticket_id == reply.ticket_id,
                                                                     AgentAction.status == "pending_approval"))).unique().scalars():
                    await decide(db, a, user, True)
                await db.commit()
            for fb in rep.get("feedback", []):
                if reply.stage != "agent" or not reply.quick_replies:
                    break
                reply = await chat_svc.handle_message(db, user, fb)
                await db.commit()
            ticket = await db.get(Ticket, reply.ticket_id) if reply.ticket_id else None
            log.append(f"  {rep['user']:<9} -> {ticket.ticket_number if ticket else '-':<10} "
                       f"{ticket.status if ticket else reply.stage:<16} {rep['message'][:60]}")
    return log


async def main(simulate: bool, demo: bool) -> None:
    setup_logging()
    settings = get_settings()
    async with async_session_factory() as db:
        ref = await seed_reference(db)
        await db.commit()
        docs = await seed_knowledge(db, ref["categories"], ref["users"]["admin"])
        sols = await seed_verified_solutions(db, ref)
        hist = await seed_history(db, ref)
        company = await seed_demo_company(db, ref) if demo else None
        await db.commit()
        report = await get_index_manager().rebuild_all(db)
    print(f"Reference data ready. Knowledge docs added: {docs}. Verified solutions added: {sols}. "
          f"Historical tickets added: {hist}.")
    if company is not None:
        print("Demo company (Acme Demo Industries): " + (
            "already present, nothing added" if company.get("skipped") else
            ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in sorted(company.items()))))
    print(f"FAISS indexes rebuilt from the database: {report}")

    if simulate and hist:
        settings.AGENT_TOOLS_ENABLED = False  # deterministic, offline-friendly seeding
        print("Replaying live reports through the chat + agent pipeline:")
        for line in await simulate_live_reports():
            print(line)

    async with async_session_factory() as db:
        users = list((await db.execute(select(User))).unique().scalars().all())
        total = (await db.execute(select(func.count(Ticket.id)))).scalar()
    print(f"\nTickets in the database: {total}")
    print("Demo accounts (local demo only; change these passwords anywhere else):")
    for line in demo_accounts(users):
        print(line)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-simulate", action="store_true", help="skip replaying live reports through the agent")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--demo", dest="demo", action="store_true", default=None,
                       help="add the fictional demo company (default: SEED_DEMO_DATA)")
    group.add_argument("--no-demo", dest="demo", action="store_false")
    args = parser.parse_args()
    asyncio.run(main(simulate=not args.no_simulate,
                     demo=get_settings().SEED_DEMO_DATA if args.demo is None else args.demo))
