"""Auth: PBKDF2-HMAC-SHA256 password hashing (stdlib), PyJWT HS256 tokens, RBAC."""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import get_db
from .models import User

SECRET = os.environ.get("JWT_SECRET", "dev-only-change-me-labs")
ALGORITHM = "HS256"
ACCESS_MINUTES = int(os.environ.get("ACCESS_TOKEN_MINUTES", "60"))
REFRESH_DAYS = int(os.environ.get("REFRESH_TOKEN_DAYS", "7"))
PBKDF2_ROUNDS = 600_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt, expected = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(dk.hex(), expected)
    except Exception:
        return False


def create_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id), "email": user.email, "type": "access",
        "jti": secrets.token_hex(16),
        "roles": [r.name for r in user.roles],
        "iat": int(now.timestamp()), "exp": int((now + timedelta(minutes=ACCESS_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, SECRET, algorithm=ALGORITHM)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_refresh_token(db, user: User):
    """Issue a rotating refresh token; only its hash is stored. Returns (token, record)."""
    from .models import RefreshToken
    now = datetime.now(timezone.utc)
    exp_dt = now + timedelta(days=REFRESH_DAYS)
    jti = secrets.token_hex(32)
    payload = {"sub": str(user.id), "email": user.email, "type": "refresh", "jti": jti,
               "iat": int(now.timestamp()), "exp": int(exp_dt.timestamp())}
    token = jwt.encode(payload, SECRET, algorithm=ALGORITHM)
    rec = RefreshToken(jti=jti, user_id=user.id, token_hash=_token_hash(token), expires_at=exp_dt)
    db.add(rec)
    return token, rec


def decode_refresh_token(db, token: str):
    """Validate a refresh token incl. revocation/rotation state. Raises ValueError."""
    from .models import RefreshToken
    payload = jwt.decode(token, SECRET, algorithms=[ALGORITHM])
    if payload.get("type") != "refresh":
        raise ValueError("not a refresh token")
    rec = db.query(RefreshToken).filter(RefreshToken.jti == payload.get("jti")).first()
    if not rec or rec.revoked or not hmac.compare_digest(rec.token_hash, _token_hash(token)):
        raise ValueError("refresh token revoked or unknown")
    if rec.expires_at is not None and rec.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise ValueError("refresh token expired")
    rec.revoked = True  # rotation: presented token is single-use
    return payload, rec


def revoke_refresh_token(db, token: str) -> bool:
    try:
        from .models import RefreshToken
        payload = jwt.decode(token, SECRET, algorithms=[ALGORITHM])
        rec = db.query(RefreshToken).filter(RefreshToken.jti == payload.get("jti")).first()
        if rec:
            rec.revoked = True
            return True
    except Exception:
        return False
    return False


def revoke_all_refresh_tokens(db, user_id) -> int:
    """Revoke every outstanding refresh token for a user (password reset)."""
    from .models import RefreshToken
    n = db.query(RefreshToken).filter(RefreshToken.user_id == user_id,
                                      RefreshToken.revoked == False).update({"revoked": True},
                                                                              synchronize_session=False)  # noqa: E712
    return n or 0


def issue_token_pair(db, user: User):
    access = create_token(user)
    refresh, _ = create_refresh_token(db, user)
    db.commit()
    return {"access_token": access, "refresh_token": refresh, "token_type": "bearer",
            "user": {"id": str(user.id), "email": user.email, "full_name": user.full_name,
                     "roles": [r.name for r in user.roles],
                     "preferred_language": user.preferred_language,
                     "department_id": str(user.department_id) if user.department_id else None,
                     "laboratory_id": str(user.laboratory_id) if user.laboratory_id else None}}


def decode_token(token: str) -> dict:
    return jwt.decode(token, SECRET, algorithms=[ALGORITHM])


def create_playback_token(video_id) -> str:
    """Short-lived signed URL token for <video>/<track> playback (browsers cannot
    send Authorization headers on media elements). Scoped to ONE video, 10 min."""
    now = datetime.now(timezone.utc)
    payload = {"sub": str(video_id), "type": "playback",
               "iat": int(now.timestamp()), "exp": int((now + timedelta(minutes=10)).timestamp())}
    return jwt.encode(payload, SECRET, algorithm=ALGORITHM)


def verify_playback_token(token: str, video_id) -> bool:
    try:
        payload = jwt.decode(token, SECRET, algorithms=[ALGORITHM])
        return payload.get("type") == "playback" and payload.get("sub") == str(video_id)
    except Exception:
        return False


bearer = HTTPBearer(auto_error=True)


def current_user(creds: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)) -> User:
    try:
        payload = decode_token(creds.credentials)
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    if payload.get("type") == "refresh":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token cannot be used as an access token")
    user = db.query(User).filter(User.id == payload.get("sub")).first()
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found or inactive")
    return user


bearer_optional = HTTPBearer(auto_error=False)


def current_user_optional(creds: HTTPAuthorizationCredentials = Depends(bearer_optional),
                          db: Session = Depends(get_db)):
    """User if a valid access token is present, else None (playback-token paths)."""
    if not creds:
        return None
    try:
        payload = decode_token(creds.credentials)
    except Exception:
        return None
    if payload.get("type") == "refresh":
        return None
    return db.query(User).filter(User.id == payload.get("sub")).first()


def require_roles(*roles):
    def dep(user: User = Depends(current_user)):
        mine = {r.name for r in user.roles}
        if not mine.intersection(roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requires one of: {', '.join(roles)}")
        return user
    return dep
