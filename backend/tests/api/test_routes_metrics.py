"""Metrics endpoints read results/experiment.json (D17)."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.services.experiment import RESULT_FILE_NAME, write_result
from tests.api.helpers import api_settings
from tests.conftest import SmallExperiment


def test_metrics_endpoints(
    small_experiment: SmallExperiment, tmp_path: Path, clean_env: None
) -> None:
    settings = api_settings(tmp_path)
    write_result(small_experiment.result, settings.results_dir / RESULT_FILE_NAME)
    client = TestClient(create_app(settings))

    calibration = client.get("/api/metrics/calibration?version=v0")
    assert calibration.status_code == 200
    cal = calibration.json()
    assert cal["version"] == "v0"
    assert isinstance(cal["bins"], list) and len(cal["bins"]) == 10
    assert "ece" in cal and "brier" in cal

    summary = client.get("/api/metrics/summary")
    assert summary.status_code == 200
    summary_body = summary.json()
    assert "v0" in summary_body["h_metrics"]
    assert "v1" in summary_body["h_diffs"]
    assert "wow_pair" in summary_body
    assert "diagnostics" in summary_body

    curve = client.get("/api/metrics/learning-curve")
    assert curve.status_code == 200
    assert isinstance(curve.json()["points"], list)
    assert len(curve.json()["points"]) >= 1

    attribution = client.get("/api/metrics/attribution")
    assert attribution.status_code == 200
    assert "misses" in attribution.json()


def test_metrics_404_without_experiment(tmp_api) -> None:
    _settings, client, _store = tmp_api
    response = client.get("/api/metrics/summary")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "experiment_not_run"
