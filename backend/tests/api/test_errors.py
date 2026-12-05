"""Structured API error body shape."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.errors import ApiError, ErrorResponse, register_exception_handlers
from app.main import create_app
from tests.api.helpers import api_settings


def test_api_error_json_shape(tmp_path: Path, clean_env: None) -> None:
    settings = api_settings(tmp_path)
    app = create_app(settings)

    @app.get("/boom")
    def boom() -> None:
        raise ApiError(404, "demo_missing", "not here", {"id": "x"})

    response = TestClient(app).get("/boom")
    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"] == {
        "code": "demo_missing",
        "message": "not here",
        "details": {"id": "x"},
    }
    ErrorResponse.model_validate(body)


def test_validation_error_is_400_with_code(tmp_api) -> None:
    _settings, client, _store = tmp_api
    response = client.post("/api/applications", json={"generate": True})
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] in {"validation_error", "bad_request"}
    assert "message" in error
    assert "details" in error


def test_register_exception_handlers_is_idempotent_enough() -> None:
    # Calling twice must not crash; FastAPI replaces handlers by exception type.
    app = FastAPI()
    register_exception_handlers(app)
    register_exception_handlers(app)
