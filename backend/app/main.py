"""FastAPI application factory.

Run with: uvicorn app.main:create_app --factory
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import (
    routes_applications,
    routes_audit,
    routes_decisions,
    routes_health,
    routes_learning,
    routes_metrics,
)
from app.api.errors import register_exception_handlers
from app.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    app = FastAPI(
        title="TrustChain AI",
        version=__version__,
        description="Self-auditing decision engine for personal-loan underwriting. Synthetic data.",
    )
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    app.include_router(routes_health.router)
    app.include_router(routes_applications.router)
    app.include_router(routes_decisions.router)
    app.include_router(routes_learning.router)
    app.include_router(routes_metrics.router)
    app.include_router(routes_audit.router)
    return app
