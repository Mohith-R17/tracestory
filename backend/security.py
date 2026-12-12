"""Single-workspace API keys and PostgreSQL-backed shared admission limits."""
from datetime import timedelta
import hashlib
import hmac
import logging
import os
from uuid import uuid4
from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import HTTPBearer
from sqlalchemy.orm import sessionmaker
from starlette.responses import JSONResponse
from backend.config import integer
from backend.database import get_db
from backend.messaging.outbox import insert_once, utcnow
from backend.models import AccessBudget, RequestLease

logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


def configured_keys():
    values = os.getenv("TRACESTORY_API_KEYS", os.getenv("TRACESTORY_API_KEY", ""))
    return [key.strip() for key in values.split(",") if key.strip()]


def local_allowed(host):
    return os.getenv("TRACESTORY_LOCAL_MODE") == "1" and (host in {"127.0.0.1", "::1"} or
        (host == "testclient" and os.getenv("TRACESTORY_TESTING") == "1"))


def access_configured(host):
    keys = configured_keys()
    return all(len(key.encode()) >= 32 for key in keys) if keys else local_allowed(host)


def authenticate(headers, host):
    keys = configured_keys()
    if not keys and local_allowed(host):
        return "workspace"
    if not keys or any(len(key.encode()) < 32 for key in keys):
        raise HTTPException(503, "Service access is not configured")
    authorization = headers.get("authorization", "")
    token = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    alternate = headers.get("x-api-key", "")
    if token and alternate and token != alternate:
        raise HTTPException(401, "Invalid credentials", headers={"WWW-Authenticate": "Bearer"})
    token = token or alternate
    if not token or len(token.encode()) > 4096:
        raise HTTPException(401, "API key required", headers={"WWW-Authenticate": "Bearer"})
    supplied = hashlib.sha256(token.encode()).digest()
    matches = [hmac.compare_digest(supplied, hashlib.sha256(key.encode()).digest()) for key in keys]
    if not any(matches):
        raise HTTPException(401, "Invalid credentials", headers={"WWW-Authenticate": "Bearer"})
    return "workspace"  # keys rotate access to one shared workspace; no tenant isolation is claimed


class AuthenticationMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (scope["path"] == "/api" or scope["path"].startswith("/api/")) and scope["method"] != "OPTIONS":
            from starlette.datastructures import Headers
            host = scope.get("client", ("", 0))[0]
            try:
                principal = authenticate(Headers(scope=scope), host)
            except HTTPException as exc:
                return await JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                                          headers=exc.headers)(scope, receive, send)
            scope.setdefault("state", {})["principal"] = principal
        await self.app(scope, receive, send)


def protected(request: Request, _credentials=Security(bearer), db=Depends(get_db)):
    principal = getattr(request.state, "principal", None)
    if not principal:
        principal = authenticate(request.headers, request.client.host if request.client else "")
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    lease_id, now = str(uuid4()), utcnow()
    try:
        with factory() as quota:
            insert_once(quota, AccessBudget, dict(principal=principal, window_started_at=now, requests=0), ["principal"])
            budget = quota.query(AccessBudget).filter_by(principal=principal).with_for_update().one()
            quota.query(RequestLease).filter(RequestLease.principal == principal, RequestLease.expires_at <= now).delete(synchronize_session=False)
            if now >= budget.window_started_at + timedelta(seconds=60):
                budget.window_started_at, budget.requests = now, 0
            if budget.requests >= integer("AUTH_RATE_LIMIT_PER_MINUTE", 600):
                remaining = max(1, int((budget.window_started_at + timedelta(seconds=60) - now).total_seconds()))
                raise HTTPException(429, "Request rate limit exceeded", headers={"Retry-After": str(remaining)})
            if quota.query(RequestLease).filter_by(principal=principal).count() >= integer("AUTH_MAX_CONCURRENT_REQUESTS", 20):
                raise HTTPException(429, "Concurrent request limit exceeded", headers={"Retry-After": "1"})
            budget.requests += 1
            quota.add(RequestLease(lease_id=lease_id, principal=principal,
                expires_at=now + timedelta(seconds=integer("AUTH_LEASE_SECONDS", 180))))
            quota.commit()
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Access budget unavailable type=%s", type(exc).__name__)
        raise HTTPException(503, "Request admission temporarily unavailable") from None
    try:
        yield
    finally:
        try:
            with factory() as quota:
                quota.query(RequestLease).filter_by(lease_id=lease_id).delete(synchronize_session=False)
                quota.commit()
        except Exception as exc:
            logger.warning("Request lease cleanup deferred type=%s", type(exc).__name__)
