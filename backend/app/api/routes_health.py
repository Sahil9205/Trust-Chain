"""Health check."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__
from app.api.deps import SettingsDep
from app.config import AppEnv, LLMProvider

router = APIRouter(prefix="/api", tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    env: AppEnv
    llm_provider: LLMProvider


@router.get("/health", response_model=HealthResponse)
def health(settings: SettingsDep) -> HealthResponse:
    return HealthResponse(
        version=__version__,
        env=settings.app_env,
        llm_provider=settings.llm_provider,
    )
