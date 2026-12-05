import hashlib
import json
from datetime import timedelta
from pathlib import Path

import pytest

from app.domain.loan import LoanDomainPack
from app.models.application import Application
from app.models.claim import Attribute, Claim, SourceType
from app.models.learning import Outcome
from app.sim.cohorts import (
    COHORTS,
    HELD_OUT_COHORT,
    CohortRecord,
    build_cohort,
    cohort_of,
    load_cohort,
    save_cohort,
    summarize,
)
from app.sim.generator import ApplicantTruth
from tests.conftest import AS_OF

SMALL = 60


@pytest.fixture(scope="module")
def full_cohorts() -> dict[str, list[CohortRecord]]:
    """The three cohorts exactly as the `seed` command generates them."""
    return {name: build_cohort(spec) for name, spec in COHORTS.items()}


def test_held_out_cohort_is_the_last_one_generated() -> None:
    # The cohort that is never fitted on must be one that exists, and the one whose
    # applications arrive after everything the system learned from.
    assert HELD_OUT_COHORT in COHORTS
    assert COHORTS[HELD_OUT_COHORT].first_as_of == max(
        spec.first_as_of for spec in COHORTS.values()
    )
    assert cohort_of("H-0001") == HELD_OUT_COHORT
    assert cohort_of("L-0300") == "L"


def test_cohort_reproducible(tmp_path: Path) -> None:
    first = build_cohort(COHORTS["S"], size=SMALL)
    second = build_cohort(COHORTS["S"], size=SMALL)

    assert first == second
    # Same content must mean the same file, byte for byte: the gate compares file hashes.
    assert save_cohort(first, tmp_path / "a.jsonl") == save_cohort(second, tmp_path / "b.jsonl")
    assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()


def test_cohorts_are_different_people() -> None:
    # If two cohorts shared a seed, the held-out cohort would be a copy of the training data.
    assert len({spec.seed for spec in COHORTS.values()}) == len(COHORTS)

    learning = build_cohort(COHORTS["L"], size=SMALL)
    held_out = build_cohort(COHORTS["H"], size=SMALL)
    assert [record.truth for record in learning] != [record.truth for record in held_out]


def test_cohort_sizes_and_ids(full_cohorts: dict[str, list[CohortRecord]]) -> None:
    assert {name: len(records) for name, records in full_cohorts.items()} == {
        "S": 800,
        "L": 300,
        "H": 300,
    }
    for name, records in full_cohorts.items():
        ids = [record.application.application_id for record in records]
        assert ids == [f"{name}-{number:04d}" for number in range(1, len(records) + 1)]
        # The learning service refuses the held-out cohort by reading the cohort off the id.
        assert {cohort_of(application_id) for application_id in ids} == {name}
        # Every claim belongs to the application it is filed under.
        assert all(
            claim.application_id == record.application.application_id
            for record in records
            for claim in record.claims
        )


def test_default_rate_in_band(full_cohorts: dict[str, list[CohortRecord]]) -> None:
    # The specification asks for a default rate of 10-20% in the generated data.
    for name, records in full_cohorts.items():
        rate = sum(record.outcome is Outcome.DEFAULTED for record in records) / len(records)
        assert 0.10 <= rate <= 0.20, f"cohort {name}: default rate {rate:.3f}"


def test_cohorts_follow_each_other_in_time(full_cohorts: dict[str, list[CohortRecord]]) -> None:
    # History, then learning, then held-out: the system never learns from the future.
    def span(name: str) -> tuple:
        dates = [record.application.as_of for record in full_cohorts[name]]
        return min(dates), max(dates)

    assert span("S")[1] < span("L")[0]
    assert span("L")[1] < span("H")[0]


def test_engine_inputs_contain_no_truth() -> None:
    truth_names = set(ApplicantTruth.model_fields) | {"truth", "outcome"}

    # Structurally: neither model the engine receives has a field for a true value or an outcome.
    assert not truth_names & set(Application.model_fields)
    assert not truth_names & set(Claim.model_fields)

    # In the data: ground truth sits only under its own two keys of a cohort record.
    for record in build_cohort(COHORTS["H"], size=SMALL):
        line = json.loads(record.model_dump_json())
        assert set(line) == {"application", "claims", "truth", "outcome"}
        engine_input = json.dumps([line["application"], line["claims"]])
        assert "DEFAULTED" not in engine_input
        assert "REPAID" not in engine_input
        assert "outcome" not in engine_input


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    records = build_cohort(COHORTS["L"], size=SMALL)
    path = tmp_path / "nested" / "L.jsonl"

    sha256 = save_cohort(records, path)
    content = path.read_bytes()

    assert load_cohort(path) == records
    assert sha256 == hashlib.sha256(content).hexdigest()
    assert content.count(b"\n") == SMALL
    # Windows line ends would give the same cohort a different hash on another machine.
    assert b"\r" not in content


def test_loading_a_missing_cohort_says_how_to_create_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="seed"):
        load_cohort(tmp_path / "S.jsonl")


def test_size_must_be_positive() -> None:
    with pytest.raises(ValueError):
        build_cohort(COHORTS["S"], size=0)


def _record(
    number: int,
    *,
    truth: ApplicantTruth,
    amount: float,
    tenor_months: int,
    outcome: Outcome,
    claims: list[tuple[SourceType, Attribute, float, int]],
) -> CohortRecord:
    """A hand-written record. Claims are (source, attribute, value, age in days)."""
    application = Application(
        application_id=f"X-{number:04d}",
        requested_amount=amount,
        tenor_months=tenor_months,
        annual_rate=0,  # interest-free, so the new EMI is amount / tenor
        as_of=AS_OF,
    )
    return CohortRecord(
        application=application,
        claims=tuple(
            Claim.create(
                application_id=application.application_id,
                attribute=attribute,
                value=value,
                unit="",
                source_id=source_type.value.lower(),
                source_type=source_type,
                observed_at=AS_OF - timedelta(days=age_days),
                raw_ref="",
            )
            for source_type, attribute, value, age_days in claims
        ),
        truth=truth,
        outcome=outcome,
    )


def test_summarize_counts_by_hand(loan_domain: LoanDomainPack) -> None:
    income, tenure, score, emi = (
        Attribute.MONTHLY_INCOME,
        Attribute.TENURE_MONTHS,
        Attribute.BUREAU_SCORE,
        Attribute.EXISTING_EMI,
    )
    records = [
        # Passes every rule: new EMI 180,000 / 36 = 5,000, so the EMI ratio is
        # (10,000 + 5,000) / 50,000 = 0.30; loan-to-income 180,000 / 50,000 = 3.6.
        # Declares only half of the existing EMI.
        _record(
            1,
            truth=ApplicantTruth(
                monthly_income=50_000, tenure_months=24, bureau_score=700, existing_emi=10_000
            ),
            amount=180_000,
            tenor_months=36,
            outcome=Outcome.REPAID,
            claims=[
                (SourceType.SELF_DECLARED, income, 50_000, 0),
                (SourceType.SELF_DECLARED, tenure, 24, 0),
                (SourceType.SELF_DECLARED, emi, 5_000, 0),
                (SourceType.SALARY_SLIP, income, 50_500, 10),
                (SourceType.EMPLOYER_VERIFICATION, tenure, 24, 2),
                (SourceType.BUREAU_API, score, 705, 10),
                (SourceType.BUREAU_API, emi, 10_100, 10),
            ],
        ),
        # Breaks every rule: EMI ratio 25,000 / 20,000 = 1.25; score 600; tenure 6;
        # loan-to-income 300,000 / 20,000 = 15. Inflates income and tenure, forged slip,
        # stale bureau report. No existing EMI, so nothing to understate.
        _record(
            2,
            truth=ApplicantTruth(
                monthly_income=20_000, tenure_months=6, bureau_score=600, existing_emi=0
            ),
            amount=300_000,
            tenor_months=12,
            outcome=Outcome.DEFAULTED,
            claims=[
                (SourceType.SELF_DECLARED, income, 30_000, 0),
                (SourceType.SELF_DECLARED, tenure, 18, 0),
                (SourceType.SELF_DECLARED, emi, 0, 0),
                (SourceType.SALARY_SLIP, income, 26_000, 5),
                (SourceType.BUREAU_API, score, 640, 200),
                (SourceType.BUREAU_API, emi, 0, 200),
            ],
        ),
        # Breaks only the SOFT tenure rule: EMI ratio 10,000 / 40,000 = 0.25; score 750;
        # loan-to-income 3. Honest, and has neither slip nor employer confirmation.
        _record(
            3,
            truth=ApplicantTruth(
                monthly_income=40_000, tenure_months=6, bureau_score=750, existing_emi=0
            ),
            amount=120_000,
            tenor_months=12,
            outcome=Outcome.REPAID,
            claims=[
                (SourceType.SELF_DECLARED, income, 40_000, 0),
                (SourceType.SELF_DECLARED, tenure, 6, 0),
                (SourceType.SELF_DECLARED, emi, 0, 0),
                (SourceType.BUREAU_API, score, 750, 0),
                (SourceType.BUREAU_API, emi, 0, 0),
            ],
        ),
    ]

    summary = summarize(records, loan_domain)

    assert summary.size == 3
    assert summary.default_rate == pytest.approx(1 / 3)
    assert summary.availability == pytest.approx(
        {
            SourceType.SELF_DECLARED: 1,
            SourceType.SALARY_SLIP: 2 / 3,
            SourceType.ITR: 0,
            SourceType.EMPLOYER_VERIFICATION: 1 / 3,
            SourceType.BUREAU_API: 1,
        }
    )
    assert summary.noise_events == pytest.approx(
        {
            "self_income_inflated": 1 / 3,
            "self_tenure_inflated": 1 / 3,
            # Only applicant 1 has an existing EMI to understate, and does.
            "self_emi_understated": 1,
            # Two slips, one forged.
            "slip_forged": 1 / 2,
            "bureau_stale": 1 / 3,
        }
    )
    assert summary.rule_failures == pytest.approx(
        {"emi_ratio": 1 / 3, "bureau_score": 1 / 3, "tenure_months": 2 / 3, "loan_to_income": 1 / 3}
    )
    # Applicant 3 fails a rule, but not a HARD one.
    assert summary.any_hard_rule_failure == pytest.approx(1 / 3)


def test_summarize_needs_records(loan_domain: LoanDomainPack) -> None:
    with pytest.raises(ValueError):
        summarize([], loan_domain)
