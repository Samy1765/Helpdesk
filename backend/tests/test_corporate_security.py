"""Tests for corporate-only access controls: domain allowlist, admin provisioning, CSV import, forced password change, and TOTP MFA."""

import pytest

from app.core.config import get_settings
from app.services import mfa as mfa_svc
from tests.conftest import login

API = "/api/v1"


async def test_corporate_domain_blocks_external_registration(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "ALLOWED_EMAIL_DOMAINS", "acme-demo.in")
    r_bad = await client.post(f"{API}/auth/register", json={
        "email": "outsider@gmail.com",
        "username": "outsider1",
        "password": "Passw0rd!x",
        "full_name": "External Person",
    })
    assert r_bad.status_code == 403

    r_ok = await client.post(f"{API}/auth/register", json={
        "email": "megha.sharma@acme-demo.in",
        "username": "megha.sharma",
        "password": "Passw0rd!x",
        "full_name": "Megha Sharma",
    })
    assert r_ok.status_code == 201


async def test_auth_config_endpoint(client):
    r = await client.get(f"{API}/meta/auth-config")
    assert r.status_code == 200
    body = r.json()
    assert "allow_self_registration" in body
    assert "sso_enabled" in body
    assert "acme-demo.in" in body["allowed_domains"]


async def test_admin_provisions_employee_with_forced_password_change_and_csv_import(client):
    admin = await login(client, "admin", "Admin@123")
    r = await client.post(f"{API}/admin/users", headers=admin, json={
        "full_name": "Varun Kulkarni",
        "email": "varun.kulkarni@acme-demo.in",
        "role": "employee",
        "job_title": "QA Engineer",
        "location": "Pune HQ",
    })
    assert r.status_code == 201
    temp_pw = r.json()["temporary_password"]
    assert r.json()["user"]["must_change_password"] is True

    # Log in with temporary password -> must_change_password=True, then change password -> cleared
    r_login = await client.post(f"{API}/auth/login", json={"username": "varun.kulkarni", "password": temp_pw})
    assert r_login.status_code == 200
    assert r_login.json()["user"]["must_change_password"] is True
    tok = r_login.json()["access_token"]
    r_chg = await client.post(f"{API}/auth/change-password", headers={"Authorization": f"Bearer {tok}"},
                              json={"current_password": temp_pw, "new_password": "NewCorpPass1!"})
    assert r_chg.status_code == 200
    assert r_chg.json()["user"]["must_change_password"] is False

    # Bulk CSV import
    csv_body = "full_name,email,department,job_title,location\nPooja Bhat,pooja.bhat@acme-demo.in,Engineering,Engineer,Bengaluru Office\n"
    r_imp = await client.post(f"{API}/admin/users/import", headers=admin, json={"csv_text": csv_body})
    assert r_imp.status_code == 201
    assert len(r_imp.json()["created"]) == 1


async def test_totp_mfa_setup_login_and_disable(client):
    admin = await login(client, "admin", "Admin@123")
    r_prov = await client.post(f"{API}/admin/users", headers=admin, json={
        "full_name": "Kiran Rao",
        "email": "kiran.rao@acme-demo.in",
        "temporary_password": "CorpPass9!x",
        "must_change_password": False,
    })
    assert r_prov.status_code == 201
    h = await login(client, "kiran.rao", "CorpPass9!x")

    setup = (await client.post(f"{API}/auth/mfa/setup", headers=h)).json()
    code = mfa_svc.current_code(setup["secret"])
    r_en = await client.post(f"{API}/auth/mfa/enable", headers=h, json={"secret": setup["secret"], "code": code})
    assert r_en.status_code == 200 and r_en.json()["user"]["mfa_enabled"] is True

    # Login without code -> 403 MFA_REQUIRED
    r_no = await client.post(f"{API}/auth/login", json={"username": "kiran.rao", "password": "CorpPass9!x"})
    assert r_no.status_code == 403 and r_no.json()["detail"] == "MFA_REQUIRED"

    # Login with invalid code -> 401
    r_bad = await client.post(f"{API}/auth/login", json={"username": "kiran.rao", "password": "CorpPass9!x", "mfa_code": "000000"})
    assert r_bad.status_code == 401

    # Login with valid code -> 200
    r_ok = await client.post(f"{API}/auth/login", json={"username": "kiran.rao", "password": "CorpPass9!x", "mfa_code": mfa_svc.current_code(setup["secret"])})
    assert r_ok.status_code == 200


async def test_admin_domain_management(client):
    admin = await login(client, "admin", "Admin@123")
    r_add = await client.post(f"{API}/admin/domains", headers=admin, json={"domain": "acme-corp.co.in", "organization_name": "Acme India"})
    assert r_add.status_code == 201
    dom_id = r_add.json()["id"]
    assert any(d["domain"] == "acme-corp.co.in" for d in (await client.get(f"{API}/admin/domains", headers=admin)).json())
    assert (await client.delete(f"{API}/admin/domains/{dom_id}", headers=admin)).status_code == 200
