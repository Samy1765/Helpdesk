"""
Precision AI - Pure-Python RFC 6238 TOTP Multi-Factor Authentication.
Works with Google Authenticator, Microsoft Authenticator, Authy, and 1Password.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote


def generate_secret() -> str:
    """Generate a 160-bit base32 secret compatible with all authenticator apps."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def provisioning_uri(secret: str, account_email: str, issuer: str = "Precision IT Service Desk") -> str:
    label = quote(f"{issuer}:{account_email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


def _totp_at(secret: str, counter: int) -> str:
    padded = secret.strip().upper().replace(" ", "")
    padded += "=" * ((8 - len(padded) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code_int:06d}"


def current_code(secret: str, *, for_time: int | None = None) -> str:
    ts = int(time.time()) if for_time is None else for_time
    return _totp_at(secret, ts // 30)


def verify_totp(secret: str, code: str, *, window: int = 1, for_time: int | None = None) -> bool:
    cleaned = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(cleaned) != 6 or not secret:
        return False
    ts = int(time.time()) if for_time is None else for_time
    counter = ts // 30
    try:
        return any(hmac.compare_digest(_totp_at(secret, counter + offset), cleaned) for offset in range(-window, window + 1))
    except Exception:
        return False
