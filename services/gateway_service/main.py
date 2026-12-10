"""API Gateway & Auth Microservice (Port 8000)."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
import httpx
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.core.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from ncert_platform.core.config import get_settings
from ncert_platform.db.base import get_db
from ncert_platform.db.models import User

settings = get_settings()
app = FastAPI(title="NCERT API Gateway", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AuthRequest(BaseModel):
    email: str
    password: str = Field(min_length=6)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "gateway_service"}


@app.post("/api/v1/auth/register")
async def register_user(req: AuthRequest, db: AsyncSession = Depends(get_db)) -> dict:
    existing = (await db.execute(select(User).where(User.email == req.email))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(email=req.email, role="teacher", password_hash=hash_password(req.password))
    db.add(user)
    await db.commit()
    await db.refresh(user)
    token = create_access_token(user.id, user.email, user.role)
    return {"access_token": token, "token_type": "bearer", "user": {"id": user.id, "email": user.email, "role": user.role}}


@app.post("/api/v1/auth/login")
async def login_user(req: AuthRequest, db: AsyncSession = Depends(get_db)) -> dict:
    user = (await db.execute(select(User).where(User.email == req.email))).scalar_one_or_none()
    if user is None or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_access_token(user.id, user.email, user.role)
    return {"access_token": token, "token_type": "bearer", "user": {"id": user.id, "email": user.email, "role": user.role}}


@app.get("/api/v1/auth/me")
async def auth_me(user: User = Depends(get_current_user)) -> dict:
    return {"id": user.id, "email": user.email, "role": user.role}


def _resolve_upstream(path: str) -> tuple[str, str]:
    if path.startswith("/textbooks") or path.startswith("/editions/") or path.startswith("/qa/") or path.endswith("/pages") or path.endswith("/extract"):
        return settings.ingestion_service_url, path
    if path.startswith("/search/hybrid"):
        return settings.rag_service_url, path.replace("/search/hybrid", "/search", 1)
    if path.startswith("/search") or path.startswith("/index") or path.startswith("/sync-postgres"):
        return settings.rag_service_url, path
    if path.startswith("/concepts") or path.endswith("/concepts"):
        return settings.knowledge_service_url, path
    if path.startswith("/pedagogy") or path.startswith("/methods") or path.startswith("/research"):
        return settings.pedagogy_service_url, path
    if path.startswith("/lessons"):
        return settings.planning_service_url, path
    raise HTTPException(status_code=404, detail=f"No microservice route for /api/v1{path}")


@app.api_route("/api/v1/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def proxy_api(subpath: str, request: Request) -> Response:
    base_url, target_path = _resolve_upstream(f"/{subpath}")
    url = f"{base_url}{target_path}"
    body = await request.body()
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.request(
            method=request.method,
            url=url,
            params=request.query_params,
            content=body,
            headers={"content-type": request.headers.get("content-type", "application/json")},
        )
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type"),
    )
