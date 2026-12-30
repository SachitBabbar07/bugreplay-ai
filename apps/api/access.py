"""Authenticate a demo session and scope its transaction to one owned project."""

import hmac
import re
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from typing import Annotated
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request, Response

from bugreplay.storage.schema import projects, sessions

from .contracts import Profile

PREFIX = "/api/v1"
COOKIE = "bugreplay_demo"
LIFETIME = timedelta(hours=1)
router = APIRouter()


def transaction(request: Request) -> Iterator[sa.Connection]:
    # Commit before sending success. Never hold an API transaction across a browser run.
    with request.app.state.engine.begin() as connection:
        yield connection


Database = Annotated[sa.Connection, Depends(transaction, scope="function")]


@dataclass(frozen=True)
class Principal:
    db: sa.Connection
    session_id: UUID
    profile: Profile

    @property
    def project_id(self) -> UUID:
        return self.profile.project_id


def _csrf(token: str) -> str:
    return hmac.digest(token.encode("ascii"), b"bugreplay-demo-csrf-v1", "sha256").hex()


def _lookup(request: Request, db: sa.Connection) -> Principal | None:
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch("[a-f0-9]{64}", token):
        return None
    query = (
        sa.select(sessions.c.id, sessions.c.expires_at, projects.c.id.label("project"))
        .join(projects, projects.c.owner_id == sessions.c.id)
        .where(
            sessions.c.token_hash == sha256(token.encode()).digest(),
            sessions.c.revoked_at.is_(None),
            sessions.c.expires_at > sa.func.clock_timestamp(),
        )
    )
    if request.method != "GET":
        # Serialize approval, edits, dispatch and revocation for this demo only.
        query = query.with_for_update(of=sessions)
    row = db.execute(query).one_or_none()
    if row is None:
        return None
    profile = Profile(project_id=row.project, expires_at=row.expires_at, csrf_token=_csrf(token))
    return Principal(db, row.id, profile)


def authenticate(request: Request, db: Database) -> Principal:
    owner = _lookup(request, db)
    if owner is None:
        raise HTTPException(401, "session_required")
    if request.method != "GET":
        supplied = request.headers.get("x-csrf-token", "").encode()
        if not hmac.compare_digest(supplied, owner.profile.csrf_token.encode()):
            raise HTTPException(403, "csrf_required")
    return owner


Owner = Annotated[Principal, Depends(authenticate, scope="function")]


@router.post("/sessions/demo", status_code=201)
def start(request: Request, response: Response, db: Database) -> Profile:
    if _lookup(request, db):
        raise HTTPException(409, "session_active")
    token = secrets.token_hex(32)
    session_id, project_id = uuid4(), uuid4()
    expires = db.scalar(
        sessions.insert()
        .values(
            id=session_id,
            token_hash=sha256(token.encode()).digest(),
            expires_at=sa.func.now() + LIFETIME,
        )
        .returning(sessions.c.expires_at)
    )
    db.execute(projects.insert().values(id=project_id, owner_id=session_id))
    response.set_cookie(
        COOKIE,
        token,
        path=PREFIX,
        httponly=True,
        samesite="strict",
        max_age=int(LIFETIME.total_seconds()),
        secure=request.url.scheme == "https",
    )
    return Profile(project_id=project_id, expires_at=expires, csrf_token=_csrf(token))


@router.get("/me")
def me(owner: Owner) -> Profile:
    return owner.profile


@router.delete("/sessions/current", status_code=204)
def logout(owner: Owner, response: Response) -> None:
    owner.db.execute(
        sessions.update().where(sessions.c.id == owner.session_id).values(revoked_at=sa.func.now())
    )
    response.delete_cookie(COOKIE, path=PREFIX, httponly=True, samesite="strict")
