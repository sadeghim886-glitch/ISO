"""Authentication (Keycloak JWT), role checks, and tenant-scoped DB sessions."""
import uuid
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from config import settings
from db import SessionLocal
from models import AppUser

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    sub: str
    org_id: str
    roles: frozenset
    name: str = ""
    email: str = ""


@lru_cache
def _jwks() -> PyJWKClient:
    url = settings.kc_jwks_url or f"{settings.kc_issuer}/protocol/openid-connect/certs"
    return PyJWKClient(url, cache_keys=True)


def current_user(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> Principal:
    """Sync dependency (JWKS fetch is blocking) → runs in FastAPI's threadpool."""
    if settings.auth_disabled:
        return Principal("dev-user", settings.dev_org_id,
                         frozenset(settings.dev_roles.split(",")), "Dev User", "dev@example.local")
    if creds is None:
        raise HTTPException(401, "Missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    try:
        key = _jwks().get_signing_key_from_jwt(creds.credentials).key
        claims = jwt.decode(creds.credentials, key, algorithms=["RS256"],
                            audience=settings.kc_audience, issuer=settings.kc_issuer,
                            options={"require": ["exp", "iss", "sub"]})
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    org = claims.get(settings.org_claim)
    try:
        uuid.UUID(str(org))
    except ValueError:
        raise HTTPException(403, f"Token has no valid '{settings.org_claim}' claim")
    roles = frozenset(claims.get("realm_access", {}).get("roles", []))
    return Principal(claims["sub"], str(org), roles,
                     claims.get("name") or claims.get("preferred_username", ""), claims.get("email", ""))


@dataclass
class Ctx:
    db: Session
    user: Principal
    uid: uuid.UUID            # app_user.id

    @property
    def org(self) -> uuid.UUID:
        return uuid.UUID(self.user.org_id)


def ctx(*roles: str):
    """Dependency factory: role check + a session whose transaction carries app.org_id (RLS).
    Handlers that write MUST call ctx.db.commit() once, at the end (set_config is transaction-local)."""
    def dep(user: Principal = Depends(current_user)):
        if roles and not user.roles.intersection(roles):
            raise HTTPException(403, f"Requires one of roles: {', '.join(roles)}")
        db = SessionLocal()
        try:
            db.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": user.org_id})
            u = db.scalar(select(AppUser).where(AppUser.idp_subject == user.sub))
            if u is None:                                   # just-in-time provisioning
                u = AppUser(organization_id=uuid.UUID(user.org_id), idp_subject=user.sub,
                            full_name=user.name or user.sub, email=user.email or None)
                db.add(u)
                db.flush()
            yield Ctx(db, user, u.id)
        finally:
            db.rollback()                                   # no-op after commit; safe for reads/errors
            db.close()
    return dep
