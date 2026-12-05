"""Shared helpers for HTTP route tests: temporary settings and a TestClient."""

from pathlib import Path

from app.config import REPO_ROOT, Settings
from app.sim.cohorts import COHORTS, build_cohort, save_cohort

SHIPPED_POLICY_PACK = REPO_ROOT / "policy_packs" / "loan_v1.yaml"


def api_settings(tmp_path: Path, *, app_env: str = "dev") -> Settings:
    data = tmp_path / "data"
    results = tmp_path / "results"
    data.mkdir(parents=True, exist_ok=True)
    results.mkdir(parents=True, exist_ok=True)
    return Settings(
        _env_file=None,
        app_env=app_env,  # type: ignore[arg-type]
        llm_provider="mock",
        data_dir=data,
        db_path=data / "trustchain.db",
        results_dir=results,
        policy_pack_path=SHIPPED_POLICY_PACK,
    )


def seed_tiny_cohorts(
    settings: Settings, *, size_s: int = 8, size_l: int = 6, size_h: int = 4
) -> None:
    settings.cohorts_dir.mkdir(parents=True, exist_ok=True)
    for name, size in (("S", size_s), ("L", size_l), ("H", size_h)):
        save_cohort(build_cohort(COHORTS[name], size=size), settings.cohorts_dir / f"{name}.jsonl")
