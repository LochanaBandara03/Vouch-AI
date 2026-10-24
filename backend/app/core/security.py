from dataclasses import dataclass
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from psycopg_pool import ConnectionPool

from app.core.config import get_settings
from app.core.db import get_pool

bearer = HTTPBearer(auto_error=False)
# Allow for small clock differences between this machine and Supabase.
CLOCK_LEEWAY_SECONDS = 30
PENDING_DETAIL = "Your account is waiting for admin approval"
_jwks: PyJWKClient | None = None


@dataclass
class CurrentUser:
    id: UUID
    email: str | None
    role: str
    org_id: UUID
    status: str = "active"
    requested_role: str | None = None


def _decode(token: str) -> dict:
    global _jwks
    settings = get_settings()
    if settings.supabase_jwt_secret:
        return jwt.decode(token, settings.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated", leeway=CLOCK_LEEWAY_SECONDS)
    if _jwks is None:
        headers = {"apikey": settings.supabase_publishable_key} if settings.supabase_publishable_key else None
        _jwks = PyJWKClient(f"{settings.supabase_url}/auth/v1/.well-known/jwks.json", headers=headers)
    key = _jwks.get_signing_key_from_jwt(token).key
    return jwt.decode(token, key, algorithms=["ES256", "RS256"], audience="authenticated", leeway=CLOCK_LEEWAY_SECONDS)


def get_any_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    pool: ConnectionPool = Depends(get_pool),
) -> CurrentUser:
    """Authenticate, including accounts that are still pending. Only /me uses this."""
    if creds is None:
        raise HTTPException(401, "Missing bearer token")
    try:
        claims = _decode(creds.credentials)
    except jwt.PyJWTError as exc:
        raise HTTPException(401, f"Invalid token: {exc}") from exc

    # The role comes from profiles, not the token, so changes apply immediately.
    with pool.connection() as conn:
        row = conn.execute(
            "select id, email, role, org_id, status, requested_role from profiles where id = %s",
            (claims["sub"],),
        ).fetchone()
    if row is None:
        raise HTTPException(401, "No profile for this user")
    return CurrentUser(id=row["id"], email=row["email"], role=row["role"], org_id=row["org_id"],
                       status=row["status"], requested_role=row["requested_role"])


def get_current_user(user: CurrentUser = Depends(get_any_user)) -> CurrentUser:
    """The single gate for every route except /me: pending accounts are refused."""
    if user.status != "active":
        raise HTTPException(403, PENDING_DETAIL)
    return user


def require_role(*roles: str):
    def dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(403, f"Requires role: {', '.join(roles)}")
        return user

    return dependency
