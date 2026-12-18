"""FastAPI application entrypoint for Redline GTM.

Run from the ``backend/`` directory::

    uvicorn app.main:app --reload

API layout
----------
- ``GET /health`` -> liveness probe (no database access required).
- ``/api/audits...`` -> router from ``app.routes.audits``. That module must
  expose ``router = APIRouter(prefix="/audits", tags=["audits"])``; this module
  mounts it under ``/api`` so endpoints resolve to ``/api/audits...``.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .config import get_settings
from .db import init_db
from .routes.audits import router as audits_router
from .schemas import HealthResponse


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize the SQLite schema before serving requests."""
    init_db()
    yield


def create_app() -> FastAPI:
    """Build the configured FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title="Redline GTM API",
        version=__version__,
        description=(
            "Adversarial, evidence-grounded GTM and positioning auditor. "
            "Separates verifiable claims from marketing fluff, enforces Gate 1 "
            "(Evidence Triage) and Gate 2 (Forced Positioning Trade-off) human "
            "judgment checkpoints, and synthesizes a final positioning brief."
        ),
        lifespan=lifespan,
        openapi_tags=[
            {
                "name": "audits",
                "description": (
                    "Create audits, run Gate 1 evidence triage, record Gate 2 "
                    "positioning decisions, and export final briefs."
                ),
            },
            {
                "name": "system",
                "description": "Liveness and runtime information.",
            },
        ],
    )

    allow_all = settings.cors_allow_all
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if allow_all else settings.cors_origins,
        allow_credentials=not allow_all,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(audits_router, prefix="/api")
    return application


app = create_app()


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health() -> HealthResponse:
    """Liveness probe; reports app version, env, and demo-mode flag."""
    settings = get_settings()
    return HealthResponse(
        version=__version__,
        env=settings.app_env,
        demo_mode=settings.demo_mode,
    )
