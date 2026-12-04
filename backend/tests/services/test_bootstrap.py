from pathlib import Path

import pytest

from app.config import Settings
from app.domain.loan import LoanDomainPack
from app.models.artifacts import CalibrationArtifact, RiskModelArtifact
from app.models.params import Params
from app.models.policy import PolicyPack
from app.services.bootstrap import bootstrap_v0, build_params_v0, train_risk_model
from app.sim.cohorts import COHORTS, CohortRecord, build_cohort, save_cohort
from app.sim.generator import Outcome
from tests.conftest import AS_OF

SMALL = 120


def _settings_for(settings: Settings, data_dir: Path) -> Settings:
    return settings.model_copy(update={"data_dir": data_dir})


def test_params_v0_from_policy_pack(policy_pack: PolicyPack, risk_model: RiskModelArtifact) -> None:
    params = build_params_v0(policy_pack, risk_model, AS_OF)

    assert (params.version, params.parent_version, params.created_at) == ("v0", None, AS_OF)
    # One reliability per (source, attribute) the pack declares: 3 + 1 + 1 + 1 + 2.
    assert len(params.reliabilities) == 8
    for source_type, source in policy_pack.sources.items():
        for attribute in source.attributes:
            reliability = params.reliability_for(source_type, attribute)
            assert reliability.mean == pytest.approx(source.prior_mean)
            # Each prior is worth the pack's pseudo-count of observations.
            assert reliability.alpha + reliability.beta == pytest.approx(10)
    assert params.calibration == CalibrationArtifact(method="identity")
    assert params.thresholds == policy_pack.thresholds
    assert params.risk_model == risk_model
    # The pack itself is embedded, so replay does not depend on the YAML file.
    assert params.policy_pack == policy_pack


def test_risk_model_is_trained_on_true_values_and_outcomes(
    cohort_s: list[CohortRecord], loan_domain: LoanDomainPack, trained_params: Params
) -> None:
    model = trained_params.risk_model

    assert model.feature_names == loan_domain.feature_names
    assert model.n_samples == len(cohort_s) == 800
    assert model.n_repaid == sum(record.outcome is Outcome.REPAID for record in cohort_s)
    # The verified history is the truth, not what applicants and documents claimed.
    true_mean_score = sum(record.truth.bureau_score for record in cohort_s) / len(cohort_s)
    assert model.means[model.feature_names.index("bureau_score")] == pytest.approx(true_mean_score)
    # Fitting again gives the same numbers: version 0 is reproducible.
    assert train_risk_model(cohort_s, loan_domain) == model


def test_risk_model_trained_on_s_only(settings: Settings, tmp_path: Path) -> None:
    cohorts_dir = tmp_path / "cohorts"
    history = build_cohort(COHORTS["S"], size=SMALL)
    save_cohort(history, cohorts_dir / "S.jsonl")
    # L and H are present but unreadable: if bootstrap opened either, it would fail.
    (cohorts_dir / "L.jsonl").write_text("not a cohort\n", encoding="utf-8")
    (cohorts_dir / "H.jsonl").write_text("not a cohort\n", encoding="utf-8")

    params = bootstrap_v0(_settings_for(settings, tmp_path), created_at=AS_OF)

    assert params.version == "v0"
    assert params.created_at == AS_OF
    assert params.risk_model.n_samples == SMALL
    assert params.risk_model.n_repaid == sum(record.outcome is Outcome.REPAID for record in history)


def test_bootstrap_without_cohort_s_says_how_to_create_it(
    settings: Settings, tmp_path: Path
) -> None:
    # L and H exist; only the history is missing. They must not be used in its place.
    for name in ("L", "H"):
        save_cohort(build_cohort(COHORTS[name], size=SMALL), tmp_path / "cohorts" / f"{name}.jsonl")

    with pytest.raises(FileNotFoundError, match=r"S\.jsonl.*seed"):
        bootstrap_v0(_settings_for(settings, tmp_path))
