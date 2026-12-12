"""
Precision AI - OpenID Connect (OIDC) Corporate Single Sign-On Helper.

Supports Microsoft Entra ID, Google Workspace, Okta, and any standard OIDC provider
configured via SSO_ISSUER_URL / SSO_CLIENT_ID / SSO_CLIENT_SECRET.
Uses PKCE (S256), signed state tokens, and strict issuer/audience/tenant validation.
Never auto-provisions external users: the verified email must match a pre-provisioned active user.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from typing import Any, Optional
from urllib.parse import urlencode

import httpx
import jwt

from app.core.config import get_settings
from app.core.security import create_access_token, decode_token

_DISCOVERY_CACHE: dict[str, dict[str, Any]] = {}


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


async def discover(issuer_url: str) -> dict[str, Any]:
    base = issuer_url.rstrip("/")
    if base in _DISCOVERY_CACHE:
        return _DISCOVERY_CACHE[base]
    url = f"{base}/.well-known/openid-configuration"
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(url)
        r.raise_for_status()
        doc = r.json()
    _DISCOVERY_CACHE[base] = doc
    return doc


async def authorization_url(redirect_uri: str) -> str:
    s = get_settings()
    doc = await discover(s.SSO_ISSUER_URL)
    verifier, challenge = _pkce_pair()
    nonce = secrets.token_urlsafe(24)
    state = create_access_token({"sub": "sso", "v": verifier, "n": nonce, "r": redirect_uri})
    params = {
        "client_id": s.SSO_CLIENT_ID,
        "response_type": "code",
        "scope": "openid email profile",
        "redirect_uri": redirect_uri,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{doc['authorization_endpoint']}?{urlencode(params)}"


async def exchange_and_verify(code: str, state_token: str, redirect_uri: str) -> dict[str, Any]:
    s = get_settings()
    state = decode_token(state_token, "access")
    verifier = state.get("v")
    expected_nonce = state.get("n")
    if not verifier or not expected_nonce:
        raise ValueError("Invalid SSO state")

    doc = await discover(s.SSO_ISSUER_URL)
    async with httpx.AsyncClient(timeout=10.0) as client:
        tok_resp = await client.post(
            doc["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": s.SSO_CLIENT_ID,
                "client_secret": s.SSO_CLIENT_SECRET,
                "code_verifier": verifier,
            },
        )
        tok_resp.raise_for_status()
        id_token = tok_resp.json().get("id_token")
        if not id_token:
            raise ValueError("Missing ID token from identity provider")

        jwks_resp = await client.get(doc["jwks_uri"])
        jwks_resp.raise_for_status()
        jwks = jwks_resp.json()

    header = jwt.get_unverified_header(id_token)
    kid = header.get("kid")
    key_data = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
    if key_data is None:
        raise ValueError("Signing key not found in identity provider JWKS")

    public_key = jwt.algorithms.RSAAlgorithm.from_jwk(key_data)
    claims = jwt.decode(
        id_token,
        public_key,
        algorithms=[header.get("alg", "RS256")],
        audience=s.SSO_CLIENT_ID,
        issuer=doc.get("issuer") or s.SSO_ISSUER_URL.rstrip("/"),
        options={"require": ["exp", "iss", "aud", "sub"]},
    )
    if claims.get("nonce") != expected_nonce:
        raise ValueError("SSO nonce mismatch")
    if s.SSO_ALLOWED_TENANT_ID.strip():
        tid = str(claims.get("tid") or "")
        if tid != s.SSO_ALLOWED_TENANT_ID.strip():
            raise ValueError("Tenant is not authorized for this corporate portal")

    email: Optional[str] = claims.get("email") or claims.get("preferred_username") or claims.get("upn")
    if not email or "@" not in email:
        raise ValueError("Identity provider did not supply a corporate email address")
    if claims.get("email_verified") is False:
        raise ValueError("Corporate email is not verified by the identity provider")
    return {"email": email.strip().lower(), "claims": claims}
