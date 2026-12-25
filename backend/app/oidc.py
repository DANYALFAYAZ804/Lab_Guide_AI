"""OIDC SSO (university IdP) - real Authorization Code flow, gated by env.

Enable by setting OIDC_ISSUER + OIDC_CLIENT_ID + OIDC_CLIENT_SECRET (the
university IdP's discovery document at {issuer}/.well-known/openid-configuration
supplies the endpoints; nothing is hardcoded per-provider). Optional:
OIDC_REDIRECT_URI (derived from the request when unset), OIDC_DEFAULT_ROLE
(student), OIDC_ADMIN_GROUP (IdP group claim that maps to platform_admin),
FRONTEND_URL (browser redirect target after callback).

Until configured, /api/auth/oidc/status reports enabled=false and the login
endpoint returns 503 - no fake SSO. Network helpers (fetch_discovery,
fetch_jwks, exchange_code) are module-level so tests can stub the IdP.
"""
import os
import secrets
import time

import jwt as pyjwt

from .auth import ALGORITHM, SECRET

_cache: dict = {}


def _env(name, default=None):
    return os.environ.get(name) or default


def oidc_enabled() -> bool:
    return bool(_env("OIDC_ISSUER") and _env("OIDC_CLIENT_ID") and _env("OIDC_CLIENT_SECRET"))


def oidc_status() -> dict:
    return {"enabled": oidc_enabled(), "issuer": _env("OIDC_ISSUER"),
            "client_id": _env("OIDC_CLIENT_ID")}


def fetch_discovery(issuer: str) -> dict:
    if issuer not in _cache:
        import httpx
        r = httpx.get(f"{issuer.rstrip('/')}/.well-known/openid-configuration", timeout=10)
        r.raise_for_status()
        _cache[issuer] = r.json()
    return _cache[issuer]


def fetch_jwks(jwks_uri: str) -> dict:
    import httpx
    r = httpx.get(jwks_uri, timeout=10)
    r.raise_for_status()
    return r.json()


def exchange_code(token_endpoint: str, code: str, redirect_uri: str) -> dict:
    import httpx
    r = httpx.post(token_endpoint, timeout=15, data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
        "client_id": _env("OIDC_CLIENT_ID"), "client_secret": _env("OIDC_CLIENT_SECRET")})
    r.raise_for_status()
    return r.json()


def create_state() -> tuple[str, str]:
    """Returns (state_jwt, nonce). The JWT itself is the CSRF state token."""
    nonce = secrets.token_urlsafe(16)
    now = int(time.time())
    state = pyjwt.encode({"type": "oidc-state", "nonce": nonce, "iat": now, "exp": now + 600},
                         SECRET, algorithm=ALGORITHM)
    return state, nonce


def decode_state(state: str) -> dict:
    payload = pyjwt.decode(state, SECRET, algorithms=[ALGORITHM])
    if payload.get("type") != "oidc-state":
        raise ValueError("not an SSO state token")
    return payload


def verify_id_token(id_token: str, jwks: dict, issuer: str, client_id: str, nonce: str) -> dict:
    """Verify signature (JWKS), iss/aud/exp, and the login nonce. Raises on any failure."""
    header = pyjwt.get_unverified_header(id_token)
    kid = header.get("kid")
    keys = jwks.get("keys", [])
    jwk = next((k for k in keys if k.get("kid") == kid), keys[0] if len(keys) == 1 else None)
    if jwk is None:
        raise ValueError("no matching JWKS key for token kid")
    pubkey = pyjwt.PyJWK(jwk).key
    claims = pyjwt.decode(id_token, pubkey, algorithms=["RS256"], audience=client_id,
                          issuer=issuer, options={"require": ["exp", "iss", "aud"]})
    if nonce and claims.get("nonce") != nonce:
        raise ValueError("OIDC nonce mismatch")
    return claims


def upsert_sso_user(db, claims: dict):
    """Find-or-create the local user from verified claims. Returns (user, error)."""
    from .auth import hash_password
    from .models import Role, User
    email = (claims.get("email") or "").lower()
    if not email:
        return None, "IdP returned no email claim"
    user = db.query(User).filter(User.email == email).first()
    if user and not user.is_active:
        return None, "account is deactivated - contact an administrator"
    admin_group = _env("OIDC_ADMIN_GROUP")
    groups = claims.get("groups") or []
    if isinstance(groups, str):
        groups = [groups]
    if not user:
        user = User(email=email,
                    full_name=claims.get("name") or claims.get("preferred_username") or "",
                    password_hash=hash_password(secrets.token_urlsafe(32)),  # unusable; SSO-only
                    preferred_language="en")
        db.add(user)
        db.flush()
        role = db.query(Role).filter(Role.name == (_env("OIDC_DEFAULT_ROLE") or "student")).first()
        user.roles = [role] if role else []
    elif claims.get("name"):
        user.full_name = claims["name"]
    if admin_group and admin_group in groups:
        role = db.query(Role).filter(Role.name == "platform_admin").first()
        if role and role not in user.roles:
            user.roles = list(user.roles) + [role]
    db.commit()
    return user, None
