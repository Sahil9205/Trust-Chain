"""Held-out metrics from `results/experiment.json` (D17)."""

from typing import Any

from fastapi import APIRouter, Query

from app.api.deps import SettingsDep
from app.api.errors import ApiError
from app.services.experiment import RESULT_FILE_NAME, ExperimentResult, load_result

router = APIRouter(prefix="/api/metrics", tags=["metrics"])


def _result(settings: SettingsDep) -> ExperimentResult:
    path = settings.results_dir / RESULT_FILE_NAME
    if not path.exists():
        raise ApiError(
            404,
            "experiment_not_run",
            f"No experiment result at {path}. Run the experiment command first.",
        )
    return load_result(path)


@router.get("/calibration")
def calibration(settings: SettingsDep, version: str = Query(default="v0")) -> dict[str, Any]:
    result = _result(settings)
    diagram = result.reliability_diagram.get(version)
    if diagram is None:
        raise ApiError(404, "version_not_found", f"No reliability diagram for {version!r}")
    metrics = result.h_metrics.get(version)
    return {
        "version": version,
        "bins": [bin.model_dump(mode="json") for bin in diagram],
        "ece": metrics.ece if metrics else None,
        "brier": metrics.brier if metrics else None,
    }


@router.get("/summary")
def summary(settings: SettingsDep) -> dict[str, Any]:
    result = _result(settings)
    return {
        "h_metrics": {
            name: metrics.model_dump(mode="json") for name, metrics in result.h_metrics.items()
        },
        "h_diffs": {name: diff.model_dump(mode="json") for name, diff in result.h_diffs.items()},
        "wow_pair": result.wow_pair.model_dump(mode="json"),
        "diagnostics": result.diagnostics.model_dump(mode="json"),
    }


@router.get("/learning-curve")
def learning_curve(settings: SettingsDep) -> dict[str, Any]:
    result = _result(settings)
    return {
        "points": [point.model_dump(mode="json") for point in result.learning_curve],
    }


@router.get("/attribution")
def attribution(settings: SettingsDep) -> dict[str, Any]:
    result = _result(settings)
    return result.attribution.model_dump(mode="json")
