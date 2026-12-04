from fastapi.testclient import TestClient

from app import __version__
from app.config import Settings
from app.main import create_app


def test_health_returns_ok_with_defaults(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": __version__,
        "env": "dev",
        "llm_provider": "mock",
    }


def test_health_reports_the_configured_mode_and_never_the_api_key(clean_env: None) -> None:
    """The UI reads `env` to decide whether to offer development-only features."""
    settings = Settings(
        _env_file=None,
        app_env="prod",
        llm_provider="anthropic",
        anthropic_api_key="sk-test-not-a-real-key",
    )

    response = TestClient(create_app(settings)).get("/api/health")

    assert response.json()["env"] == "prod"
    assert response.json()["llm_provider"] == "anthropic"
    assert "sk-test-not-a-real-key" not in response.text
