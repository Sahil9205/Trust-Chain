"""Shared FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, Request

from app.audit.store import SqliteEventStore
from app.config import Settings
from app.llm.client import LLMClient, get_llm_client


def get_app_settings(request: Request) -> Settings:
    """Settings the application was created with (see `create_app`)."""
    return request.app.state.settings


def get_event_store(settings: Annotated[Settings, Depends(get_app_settings)]) -> SqliteEventStore:
    return SqliteEventStore(settings.db_path)


def get_llm(settings: Annotated[Settings, Depends(get_app_settings)]) -> LLMClient:
    return get_llm_client(settings)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
StoreDep = Annotated[SqliteEventStore, Depends(get_event_store)]
LLMDep = Annotated[LLMClient, Depends(get_llm)]
