"""The noise model, checked against the probabilities and ranges in the Phase 1 document.

Every applicant in these tests has the same true values, so a claim can be compared with
the truth directly. With 5,000 applicants the standard error of a rate is at most 0.007,
so the tolerance of 0.03 is more than four standard errors.
"""

import re
from functools import cache

import numpy as np
import pytest

from app.models.application import Application
from app.models.claim import Attribute, Claim, SourceType
from app.sim.generator import ApplicantTruth
from app.sim.sources import (
    SOURCE_CLASSES,
    BureauSource,
    EmployerVerificationSource,
    ItrSource,
    SalarySlipSource,
    SelfDeclaredSource,
    SimulatedSource,
)
from tests.conftest import AS_OF

N = 5_000
RATE_TOLERANCE = 0.03
TRUTH = ApplicantTruth(
    monthly_income=60_000, tenure_months=24, bureau_score=720, existing_emi=9_000
)

APPLICATIONS = [
    Application(application_id=f"T-{i:04d}", requested_amount=200_000, tenor_months=36, as_of=AS_OF)
    for i in range(N)
]
WORLD = {application.application_id: TRUTH for application in APPLICATIONS}


@cache
def _fetch_all(source_class: type[SimulatedSource], seed: int = 1) -> list[list[Claim]]:
    """Claims of one source for all applicants. Cached: several tests read the same run."""
    source = source_class(WORLD, np.random.default_rng(seed))
    return [source.fetch(application) for application in APPLICATIONS]


def _values(results: list[list[Claim]], attribute: Attribute) -> np.ndarray:
    return np.array(
        [claim.value for claims in results for claim in claims if claim.attribute == attribute]
    )


def _age_days(claim: Claim) -> int:
    return (AS_OF - claim.observed_at).days


def test_source_availability() -> None:
    def share_present(source_class: type[SimulatedSource]) -> float:
        return float(np.mean([bool(claims) for claims in _fetch_all(source_class)]))

    assert share_present(SalarySlipSource) == pytest.approx(0.85, abs=RATE_TOLERANCE)
    assert share_present(ItrSource) == pytest.approx(0.45, abs=RATE_TOLERANCE)
    assert share_present(EmployerVerificationSource) == pytest.approx(0.55, abs=RATE_TOLERANCE)
    # The form and the bureau always answer, with all of their attributes.
    assert all(len(claims) == 3 for claims in _fetch_all(SelfDeclaredSource))
    assert all(len(claims) == 2 for claims in _fetch_all(BureauSource))


def test_noise_rates() -> None:
    declared = _fetch_all(SelfDeclaredSource)
    income = _values(declared, Attribute.MONTHLY_INCOME) / TRUTH.monthly_income
    tenure = _values(declared, Attribute.TENURE_MONTHS) - TRUTH.tenure_months
    emi = _values(declared, Attribute.EXISTING_EMI) / TRUTH.existing_emi
    slip = _values(_fetch_all(SalarySlipSource), Attribute.MONTHLY_INCOME) / TRUTH.monthly_income
    bureau_ages = np.array([_age_days(claims[0]) for claims in _fetch_all(BureauSource)])

    assert (income > 1.09).mean() == pytest.approx(0.35, abs=RATE_TOLERANCE)
    assert (tenure > 0).mean() == pytest.approx(0.30, abs=RATE_TOLERANCE)
    assert (emi < 0.85).mean() == pytest.approx(0.40, abs=RATE_TOLERANCE)
    assert (slip > 1.09).mean() == pytest.approx(0.10, abs=RATE_TOLERANCE)
    assert (bureau_ages > 90).mean() == pytest.approx(0.10, abs=RATE_TOLERANCE)


def test_self_declared_distortions_stay_in_their_ranges() -> None:
    declared = _fetch_all(SelfDeclaredSource)
    income = _values(declared, Attribute.MONTHLY_INCOME) / TRUTH.monthly_income
    tenure = _values(declared, Attribute.TENURE_MONTHS) - TRUTH.tenure_months
    emi = _values(declared, Attribute.EXISTING_EMI) / TRUTH.existing_emi
    rounding = 1 / TRUTH.existing_emi  # claims are whole rupees

    inflated = income[income > 1.09]
    assert inflated.min() >= 1.15 - rounding
    assert inflated.max() <= 1.60 + rounding
    honest = income[income <= 1.09]
    assert honest.min() >= 0.97 - rounding
    assert honest.max() <= 1.03 + rounding

    # Tenure is never understated: exact, or 6 to 36 months too long.
    assert set(np.unique(tenure)) <= {0, *range(6, 37)}
    assert tenure.max() == 36
    assert tenure[tenure > 0].min() == 6

    # Understated EMI hides 30% to 100% of the true amount; honest error is within 3%.
    understated = emi[emi < 0.85]
    assert understated.min() >= 0
    assert understated.max() <= 0.70 + rounding
    assert emi[emi >= 0.85].min() >= 0.97 - rounding
    assert emi.max() <= 1.03 + rounding


def test_salary_slip_is_accurate_unless_forged() -> None:
    slip = _values(_fetch_all(SalarySlipSource), Attribute.MONTHLY_INCOME) / TRUTH.monthly_income
    rounding = 1 / TRUTH.monthly_income

    forged = slip[slip > 1.09]
    assert forged.min() >= 1.20 - rounding
    assert forged.max() <= 1.50 + rounding
    genuine = slip[slip <= 1.09]
    assert genuine.min() >= 0.98 - rounding
    assert genuine.max() <= 1.02 + rounding


def test_itr_reports_annual_income_converted_to_monthly() -> None:
    claims = [claims[0] for claims in _fetch_all(ItrSource) if claims]

    for claim in claims:
        assert claim.value == pytest.approx(TRUTH.monthly_income, rel=0.05, abs=1)
        # raw_ref carries the annual figure the monthly value was derived from.
        match = re.search(r"INR (\d+) / 12", claim.raw_ref)
        assert match is not None, claim.raw_ref
        assert claim.value == round(int(match.group(1)) / 12)


def test_employer_states_the_true_tenure() -> None:
    values = _values(_fetch_all(EmployerVerificationSource), Attribute.TENURE_MONTHS)

    assert set(values) == {TRUTH.tenure_months}


def test_bureau_report_is_fresh_and_close_or_stale_and_old() -> None:
    reports = _fetch_all(BureauSource)
    fresh_score_errors = []
    fresh_emi_ratios = []
    stale_score_errors = []
    stale_emi_ratios = []

    for score, emi in reports:
        assert (score.attribute, emi.attribute) == (Attribute.BUREAU_SCORE, Attribute.EXISTING_EMI)
        # One report, one date: both claims are equally old.
        assert score.observed_at == emi.observed_at
        age = _age_days(score)
        if age <= 30:
            fresh_score_errors.append(score.value - TRUTH.bureau_score)
            fresh_emi_ratios.append(emi.value / TRUTH.existing_emi)
        else:
            assert 180 <= age <= 540
            stale_score_errors.append(score.value - TRUTH.bureau_score)
            stale_emi_ratios.append(emi.value / TRUTH.existing_emi)
        assert 300 <= score.value <= 900

    rounding = 1 / TRUTH.existing_emi
    assert max(abs(error) for error in fresh_score_errors) <= 10
    assert min(fresh_emi_ratios) >= 0.97 - rounding
    assert max(fresh_emi_ratios) <= 1.03 + rounding
    # A stale score is truth + Normal(0, 40): about 500 reports, so the sample standard
    # deviation is within a few points of 40, far from the fresh error of at most 10.
    assert np.std(stale_score_errors) == pytest.approx(40, abs=8)
    # A stale report misses recent loans: it shows 40% to 100% of the true EMI.
    assert min(stale_emi_ratios) >= 0.40 - rounding
    assert max(stale_emi_ratios) <= 1.00 + rounding


def test_stale_bureau_score_is_clipped_to_the_valid_range() -> None:
    # True score 880: a stale report adds Normal(0, 40), which would often exceed 900.
    high_scorer = TRUTH.model_copy(update={"bureau_score": 880})
    world = {application.application_id: high_scorer for application in APPLICATIONS}
    source = BureauSource(world, np.random.default_rng(2))

    scores = [source.fetch(application)[0].value for application in APPLICATIONS]

    assert max(scores) == 900


@pytest.mark.parametrize("source_class", SOURCE_CLASSES)
def test_claims_identify_their_source_and_application(source_class: type[SimulatedSource]) -> None:
    source = source_class(WORLD, np.random.default_rng(1))

    for application in APPLICATIONS[:200]:
        for claim in source.fetch(application):
            assert claim.application_id == application.application_id
            assert claim.source_type == source_class.source_type
            assert claim.source_id == source_class.source_id
            assert claim.observed_at <= application.as_of
            assert claim.raw_ref.startswith(f"{source_class.source_id}:")


def test_sources_cover_every_source_type_once() -> None:
    assert sorted(source.source_type for source in SOURCE_CLASSES) == sorted(SourceType)
    assert len({source.source_id for source in SOURCE_CLASSES}) == len(SOURCE_CLASSES)


def test_same_seed_gives_the_same_claims() -> None:
    def run(seed: int) -> list[list[Claim]]:
        source = BureauSource(WORLD, np.random.default_rng(seed))
        return [source.fetch(application) for application in APPLICATIONS[:300]]

    assert run(7) == run(7)
    assert run(7) != run(8)


def test_unknown_applicant_is_an_error() -> None:
    source = SelfDeclaredSource({}, np.random.default_rng(1))

    with pytest.raises(KeyError, match="T-0000"):
        source.fetch(APPLICATIONS[0])


def test_documents_are_dated_before_the_application() -> None:
    # A slip is from the last month and a tax return from the last year; the form is
    # filled in at application time.
    slip_ages = [_age_days(claims[0]) for claims in _fetch_all(SalarySlipSource) if claims]
    itr_ages = [_age_days(claims[0]) for claims in _fetch_all(ItrSource) if claims]

    assert (min(slip_ages), max(slip_ages)) == (1, 30)
    assert (min(itr_ages), max(itr_ages)) == (60, 330)
    assert all(claim.observed_at == AS_OF for claim in _fetch_all(SelfDeclaredSource)[0])
