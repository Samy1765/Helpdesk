"""Tests for database-backed external service status & online outage news integration."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.models.catalog import ExternalService
from app.services import outage_news
from tests.conftest import login

API = "/api/v1"


async def test_matching_services_reads_from_db(db):
    outlook = await outage_news.matching_services(db, "Outlook desktop keeps showing disconnected")
    assert [s.key for s in outlook] == ["outlook"]
    slack_zoom = await outage_news.matching_services(db, "Slack and Zoom both fail to load")
    assert [s.key for s in slack_zoom] == ["slack", "zoom"]
    gw = await outage_news.matching_services(db, "Google Drive returns 502 error")
    assert [s.key for s in gw] == ["google_workspace"]


def test_parse_news_rss_filters_relevant_outage_headlines():
    now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    recent_pub = (now - timedelta(hours=6)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    old_pub = (now - timedelta(days=20)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Microsoft Outlook outage hits users across India - Tech News</title>
        <link>https://example.com/outlook-outage</link>
        <pubDate>{recent_pub}</pubDate>
        <source>Tech News</source>
      </item>
      <item>
        <title>Microsoft launches new Outlook theme - Design Blog</title>
        <link>https://example.com/theme</link>
        <pubDate>{recent_pub}</pubDate>
        <source>Design Blog</source>
      </item>
      <item>
        <title>Old Outlook disruption from last month - Archive</title>
        <link>https://example.com/old</link>
        <pubDate>{old_pub}</pubDate>
        <source>Archive</source>
      </item>
    </channel></rss>"""
    items = outage_news.parse_news_rss(xml, ["outlook", "microsoft 365"], now=now)
    assert len(items) == 1
    assert items[0]["title"] == "Microsoft Outlook outage hits users across India"
    assert items[0]["source"] == "Tech News"
    assert items[0]["hours_ago"] == 6.0


async def test_check_text_for_outages_persists_news_in_db(db, monkeypatch):
    now = datetime.now(timezone.utc)
    pub = (now - timedelta(hours=3)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    sample_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><item>
      <title>Global Outlook outage leaves users unable to open webmail - Daily Herald</title>
      <link>https://example.com/news</link>
      <pubDate>{pub}</pubDate>
      <source>Daily Herald</source>
    </item></channel></rss>"""

    async def fake_get(self, url, **kwargs):
        return httpx.Response(200, text=sample_xml, request=httpx.Request("GET", url))

    monkeypatch.setattr("httpx.AsyncClient.get", fake_get)
    res = await outage_news.check_text_for_outages(db, "Outlook won't load today", category="Email", force=True)
    assert res["has_active_outage"] is True
    assert res["has_recent_news"] is True
    assert res["disrupted_services"][0]["key"] == "outlook"
    assert "Daily Herald" in res["summary"]

    svc = (await db.execute(select(ExternalService).where(ExternalService.key == "outlook"))).scalar_one()
    assert svc.last_status == "news_reported"
    assert len(svc.news_items) == 1
    assert svc.news_items[0].source == "Daily Herald"


async def test_external_status_solutions_and_starters_endpoints(client):
    h = await login(client, "johndoe", "Employee@123")
    r_ext = await client.get(f"{API}/incidents/external-status", headers=h)
    assert r_ext.status_code == 200
    assert "services" in r_ext.json()

    r_sol = await client.get(f"{API}/knowledge/solutions", headers=h)
    assert r_sol.status_code == 200
    sols = r_sol.json()
    assert isinstance(sols, list) and len(sols) >= 1
    assert all(s["problem_description"] is None for s in sols)

    r_st = await client.get(f"{API}/meta/chat-starters", headers=h)
    assert r_st.status_code == 200
    assert len(r_st.json()) >= 4
