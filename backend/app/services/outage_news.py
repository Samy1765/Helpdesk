"""
Precision AI - Database-backed External Service Status & Online Outage News Monitor.

All monitored cloud services and fetched outage news items live in PostgreSQL/SQLite
(`external_services` and `external_outage_news`). Nothing is hard-coded in application logic.
"""

from __future__ import annotations

import asyncio
import email.utils
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import quote_plus

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.database import utcnow
from app.models.catalog import ExternalOutageNews, ExternalService

logger = get_logger(__name__)

OUTAGE_TERMS = (
    "outage", "down", "disruption", "disruptions", "offline", "degraded", "incident",
    "glitch", "not working", "experiencing issues", "connectivity issue", "service issue",
    "warns more disruptions", "apologized for disruption",
)
REQUEST_HEADERS = {
    "User-Agent": "PrecisionHelpdesk/1.0 (+internal-service-status-check)",
    "Accept": "application/json, application/xml, application/rss+xml, text/xml;q=0.9",
}


def _as_aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _rss_url(query: str) -> str:
    return f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en"


def _parse_pubdate(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def parse_news_rss(xml_text: str, title_terms: list[str] | tuple[str, ...], *,
                   now: Optional[datetime] = None, max_age_days: int = 7) -> list[dict[str, Any]]:
    """Extract relevant outage/disruption news items from Google News RSS XML."""
    ref_now = now or datetime.now(timezone.utc)
    cutoff = ref_now - timedelta(days=max_age_days)
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    terms = [t.lower() for t in title_terms]
    items: list[dict[str, Any]] = []
    for item in root.findall(".//item"):
        raw_title = (item.findtext("title") or "").strip()
        if not raw_title:
            continue
        source = (item.findtext("source") or "").strip()
        headline = raw_title
        if source and headline.endswith(f" - {source}"):
            headline = headline[: -(len(source) + 3)].strip()
        low = headline.lower()
        if not any(term in low for term in terms):
            continue
        if not any(term in low for term in OUTAGE_TERMS):
            continue
        pub_dt = _parse_pubdate(item.findtext("pubDate"))
        if pub_dt and pub_dt < cutoff:
            continue
        hours_ago = round(max(0.0, (ref_now - pub_dt).total_seconds() / 3600), 1) if pub_dt else None
        items.append({
            "title": headline,
            "source": source or "Online news",
            "published_at": pub_dt,
            "hours_ago": hours_ago,
            "url": (item.findtext("link") or "").strip(),
        })
    items.sort(key=lambda x: x["hours_ago"] if x["hours_ago"] is not None else 9999.0)
    return items[:3]


def _parse_official_status(status_kind: Optional[str], data: Any, *,
                           now: Optional[datetime] = None) -> tuple[bool, Optional[str]]:
    ref_now = now or datetime.now(timezone.utc)
    if status_kind == "statuspage" and isinstance(data, dict):
        status_info = data.get("status") or {}
        indicator = str(status_info.get("indicator") or "none").lower()
        description = str(status_info.get("description") or "").strip()
        incidents = [i for i in (data.get("incidents") or []) if i.get("status") not in ("resolved", "postmortem")]
        if incidents:
            first = incidents[0]
            return True, f"{first.get('name') or description or 'Active vendor incident'}"
        if indicator not in ("none", ""):
            return True, description or f"Status indicator: {indicator}"
        return False, description or "Operational"

    if status_kind == "slack" and isinstance(data, dict):
        st = str(data.get("status") or "ok").lower()
        active = data.get("active_incidents") or []
        if st != "ok" or active:
            title = active[0].get("title") if active and isinstance(active[0], dict) else f"Slack status: {st}"
            return True, str(title)
        return False, "Operational"

    if status_kind == "google_workspace" and isinstance(data, list):
        active_titles = []
        for inc in data[:10]:
            if not isinstance(inc, dict):
                continue
            if not inc.get("end"):
                active_titles.append(inc.get("external_desc") or "Active Google Workspace incident")
        if active_titles:
            return True, str(active_titles[0])
        for inc in data[:5]:
            end_raw = inc.get("end") if isinstance(inc, dict) else None
            if end_raw:
                try:
                    end_dt = datetime.fromisoformat(str(end_raw).replace("Z", "+00:00"))
                    if ref_now - end_dt <= timedelta(hours=24):
                        return False, f"Recently resolved incident: {inc.get('external_desc') or 'Google Workspace'}"
                except ValueError:
                    pass
        return False, "Operational"

    return False, None


def _serialize_service(svc: ExternalService, *, now: Optional[datetime] = None) -> dict[str, Any]:
    ref_now = now or utcnow()
    news_out = []
    for n in sorted(svc.news_items or [], key=lambda x: _as_aware(x.published_at) or _as_aware(x.fetched_at) or ref_now, reverse=True):
        pub = _as_aware(n.published_at)
        hours_ago = round(max(0.0, (ref_now - pub).total_seconds() / 3600), 1) if pub else None
        news_out.append({
            "title": n.title,
            "source": n.source,
            "published_at": pub.isoformat() if pub else None,
            "hours_ago": hours_ago,
            "url": n.url or "",
        })
    status = svc.last_status or ("news_reported" if news_out else "operational")
    has_24h_news = any((n.get("hours_ago") is not None and n["hours_ago"] <= 24.0) for n in news_out)
    active_now = (status == "outage") or (has_24h_news and any(
        w in n["title"].lower() for n in news_out for w in ("outage", "down", "disruption", "offline", "not working")
    ))
    checked = _as_aware(svc.last_checked_at)
    return {
        "key": svc.key,
        "label": svc.label,
        "status": status,
        "active_now": active_now,
        "is_disrupted": (status == "outage") or bool(news_out),
        "official_summary": svc.official_summary,
        "news": news_out,
        "summary": svc.last_summary or f"{svc.label}: no active outage or recent outage news found",
        "checked_at": checked.isoformat() if checked else None,
    }


async def _fetch_service_live(svc: ExternalService, client: httpx.AsyncClient) -> tuple[bool, Optional[str], list[dict[str, Any]]]:
    official_down = False
    official_summary: Optional[str] = None
    news: list[dict[str, Any]] = []
    try:
        tasks = [client.get(_rss_url(svc.news_query))]
        if svc.status_url:
            tasks.append(client.get(svc.status_url))
        responses = await asyncio.gather(*tasks, return_exceptions=True)

        rss_resp = responses[0]
        if isinstance(rss_resp, httpx.Response) and rss_resp.status_code == 200:
            news = parse_news_rss(rss_resp.text, svc.title_terms or [])

        if svc.status_url and len(responses) > 1:
            st_resp = responses[1]
            if isinstance(st_resp, httpx.Response) and st_resp.status_code == 200:
                try:
                    official_down, official_summary = _parse_official_status(svc.status_kind, st_resp.json())
                except ValueError:
                    pass
    except Exception as exc:
        logger.debug("outage_news_check_failed", service=svc.key, error=type(exc).__name__)
    return official_down, official_summary, news


async def refresh_services(db: AsyncSession, services: list[ExternalService], *, refresh: bool = False) -> list[dict[str, Any]]:
    settings = get_settings()
    ttl = timedelta(seconds=max(30, settings.EXTERNAL_OUTAGE_CACHE_SECONDS))
    now = utcnow()

    stale = [
        svc for svc in services
        if refresh or svc.last_checked_at is None or (now - (_as_aware(svc.last_checked_at) or now)) >= ttl
    ]
    if stale:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=True, headers=REQUEST_HEADERS) as client:
            fetched = await asyncio.gather(*(_fetch_service_live(s, client) for s in stale))
        for svc, (official_down, official_summary, news) in zip(stale, fetched):
            if official_down:
                status = "outage"
                summary = f"{svc.label} official status reports an active issue: {official_summary}"
            elif news:
                status = "news_reported"
                top = news[0]
                age = f"{int(round(top['hours_ago']))}h ago" if top.get("hours_ago") is not None else "recently"
                summary = f"{svc.label}: online news ({top['source']}, {age}) reported \"{top['title']}\""
            else:
                status = "operational"
                summary = f"{svc.label}: no active outage or recent outage news found"

            svc.last_status = status
            svc.official_summary = official_summary
            svc.last_summary = summary
            svc.last_checked_at = now
            await db.execute(delete(ExternalOutageNews).where(ExternalOutageNews.service_id == svc.id))
            new_rows = [
                ExternalOutageNews(
                    service_id=svc.id, title=n["title"][:500], source=n["source"][:150],
                    url=n["url"][:1000], published_at=n["published_at"], fetched_at=now,
                )
                for n in news
            ]
            if new_rows:
                db.add_all(new_rows)
            await db.flush()
            await db.refresh(svc, ["news_items"])

    return [_serialize_service(svc, now=now) for svc in services]


async def matching_services(db: AsyncSession, text: str, category: Optional[str] = None) -> list[ExternalService]:
    """Identify monitored external services stored in the database that match the ticket text/category."""
    rows = (await db.execute(
        select(ExternalService).where(ExternalService.is_active.is_(True)).order_by(ExternalService.id)
    )).unique().scalars().all()
    low = (text or "").lower()
    matched = [s for s in rows if any(kw.lower() in low for kw in (s.keywords or []))]
    if not matched and category:
        matched = [s for s in rows if category in (s.default_categories or [])]
    return matched[:3]


async def check_text_for_outages(db: AsyncSession, text: str, *, category: Optional[str] = None,
                                 force: bool = False) -> dict[str, Any]:
    settings = get_settings()
    if not force and (not settings.EXTERNAL_OUTAGE_NEWS_ENABLED or settings.APP_ENV == "test"):
        return {
            "enabled": False,
            "checked_services": [],
            "disrupted_services": [],
            "has_active_outage": False,
            "has_recent_news": False,
            "summary": "External outage & news check skipped in current environment",
        }

    specs = await matching_services(db, text, category=category)
    if not specs:
        return {
            "enabled": True,
            "checked_services": [],
            "disrupted_services": [],
            "has_active_outage": False,
            "has_recent_news": False,
            "summary": "No external cloud service mentioned in ticket",
        }

    results = await refresh_services(db, specs, refresh=force)
    disrupted = [r for r in results if r["is_disrupted"]]
    has_active = any(r["active_now"] for r in disrupted)
    has_recent = bool(disrupted)
    if disrupted:
        summary = " | ".join(r["summary"] for r in disrupted)
    else:
        summary = "Checked " + ", ".join(s.label for s in specs) + ": no active outage or recent outage news"

    return {
        "enabled": True,
        "checked_services": [s.label for s in specs],
        "disrupted_services": disrupted,
        "has_active_outage": has_active,
        "has_recent_news": has_recent,
        "summary": summary,
    }


async def get_external_service_overview(db: AsyncSession, refresh: bool = False) -> dict[str, Any]:
    settings = get_settings()
    if not settings.EXTERNAL_OUTAGE_NEWS_ENABLED or settings.APP_ENV == "test":
        return {"enabled": False, "services": []}

    specs = list((await db.execute(
        select(ExternalService).where(
            ExternalService.is_active.is_(True), ExternalService.show_on_dashboard.is_(True)
        ).order_by(ExternalService.id)
    )).unique().scalars().all())
    results = await refresh_services(db, specs, refresh=refresh)
    return {"enabled": True, "services": results}
