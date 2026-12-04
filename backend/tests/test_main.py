from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

CONSOLE = "https://console.example"


def _client(cors_origins: str) -> TestClient:
    return TestClient(create_app(Settings(_env_file=None, cors_origins=cors_origins)))


def test_cors_allows_only_the_configured_origins(clean_env: None) -> None:
    client = _client(f"{CONSOLE}, http://localhost:3000")

    configured = client.get("/api/health", headers={"Origin": CONSOLE})
    other = client.get("/api/health", headers={"Origin": "https://evil.example"})

    assert configured.headers["access-control-allow-origin"] == CONSOLE
    assert "access-control-allow-origin" not in other.headers


def test_cors_preflight_allows_a_json_post_from_the_console(clean_env: None) -> None:
    """The dashboard's action buttons send JSON POSTs, which browsers preflight."""
    preflight = _client(CONSOLE).options(
        "/api/health",
        headers={
            "Origin": CONSOLE,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == CONSOLE
    assert "POST" in preflight.headers["access-control-allow-methods"]
