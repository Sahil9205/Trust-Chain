"""The five simulated evidence sources and their noise model.

Each source sees the applicant's true values and reports them through its own distortion:
applicants overstate income and tenure and understate debt, a share of salary slips is
forged, and the bureau sometimes returns a stale report. A source can also have nothing
(the applicant uploaded no slip, the employer did not answer).

The probabilities and ranges below come from the challenge specification, except the
stale-bureau details and the "honest" error bands, which are this project's choices (D14).
The engine is never told which claims are distorted; it has to infer it.
"""

from collections.abc import Mapping
from datetime import timedelta
from typing import ClassVar

import numpy as np

from app.domain.loan import ATTRIBUTE_UNITS
from app.models.application import Application
from app.models.claim import Attribute, Claim, SourceType
from app.sim.generator import SCORE_MAX, SCORE_MIN, ApplicantTruth

# SELF_DECLARED
SELF_INCOME_INFLATION_PROB = 0.35
SELF_INCOME_INFLATION_RANGE = (1.15, 1.60)
SELF_TENURE_INFLATION_PROB = 0.30
SELF_TENURE_INFLATION_MONTHS = (6, 36)
SELF_EMI_UNDERSTATEMENT_PROB = 0.40
SELF_EMI_UNDERSTATEMENT_RANGE = (0.30, 1.00)
SELF_HONEST_ERROR = 0.03

# SALARY_SLIP
SLIP_AVAILABILITY = 0.85
SLIP_FORGERY_PROB = 0.10
SLIP_FORGERY_RANGE = (1.20, 1.50)
SLIP_HONEST_ERROR = 0.02
SLIP_MAX_AGE_DAYS = 30

# ITR
ITR_AVAILABILITY = 0.45
ITR_ERROR = 0.05
ITR_AGE_DAYS = (60, 330)

# EMPLOYER_VERIFICATION
EMPLOYER_AVAILABILITY = 0.55
EMPLOYER_MAX_AGE_DAYS = 7

# BUREAU_API
BUREAU_STALE_PROB = 0.10
BUREAU_FRESH_SCORE_ERROR = 10
BUREAU_FRESH_EMI_ERROR = 0.03
BUREAU_FRESH_MAX_AGE_DAYS = 30
BUREAU_STALE_AGE_DAYS = (180, 540)
BUREAU_STALE_SCORE_SD = 40
BUREAU_STALE_EMI_RANGE = (0.40, 1.00)


class SimulatedSource:
    """Base of the simulated adapters. Implements `app.domain.base.SourceAdapter`.

    `world` is the ground truth by application id. It stays inside the adapter, the same
    way a real bureau's database stays inside the bureau.
    """

    source_type: ClassVar[SourceType]
    source_id: ClassVar[str]
    availability: ClassVar[float] = 1.0

    def __init__(self, world: Mapping[str, ApplicantTruth], rng: np.random.Generator) -> None:
        self._world = world
        self._rng = rng

    def fetch(self, application: Application) -> list[Claim]:
        truth = self._world.get(application.application_id)
        if truth is None:
            raise KeyError(f"The simulated world has no applicant {application.application_id!r}.")
        if self._rng.random() >= self.availability:
            return []
        return self._observe(application, truth)

    def _observe(self, application: Application, truth: ApplicantTruth) -> list[Claim]:
        raise NotImplementedError

    def _claim(
        self,
        application: Application,
        attribute: Attribute,
        value: float,
        raw_ref: str,
        age_days: int = 0,
    ) -> Claim:
        return Claim.create(
            application_id=application.application_id,
            attribute=attribute,
            value=float(value),
            unit=ATTRIBUTE_UNITS[attribute],
            source_id=self.source_id,
            source_type=self.source_type,
            observed_at=application.as_of - timedelta(days=age_days),
            raw_ref=raw_ref,
        )

    def _text_claim(
        self,
        application: Application,
        attribute: Attribute,
        text_value: str,
        raw_ref: str,
        age_days: int = 0,
    ) -> Claim:
        return Claim.create(
            application_id=application.application_id,
            attribute=attribute,
            text_value=text_value,
            unit=ATTRIBUTE_UNITS[attribute],
            source_id=self.source_id,
            source_type=self.source_type,
            observed_at=application.as_of - timedelta(days=age_days),
            raw_ref=raw_ref,
        )

    def _jitter(self, value: float, relative_error: float) -> float:
        """`value` with a uniform relative error of at most `relative_error`, in whole rupees."""
        return float(round(value * self._rng.uniform(1 - relative_error, 1 + relative_error)))

    def _age(self, low: int, high: int) -> int:
        """Whole days in [low, high]."""
        return int(self._rng.integers(low, high + 1))


class SelfDeclaredSource(SimulatedSource):
    """The application form. Always present, and the least trustworthy source."""

    source_type = SourceType.SELF_DECLARED
    source_id = "application_form"

    def _observe(self, application: Application, truth: ApplicantTruth) -> list[Claim]:
        rng = self._rng

        if rng.random() < SELF_INCOME_INFLATION_PROB:
            income = float(round(truth.monthly_income * rng.uniform(*SELF_INCOME_INFLATION_RANGE)))
        else:
            income = self._jitter(truth.monthly_income, SELF_HONEST_ERROR)

        tenure = truth.tenure_months
        if rng.random() < SELF_TENURE_INFLATION_PROB:
            low, high = SELF_TENURE_INFLATION_MONTHS
            tenure += int(rng.integers(low, high + 1))

        if rng.random() < SELF_EMI_UNDERSTATEMENT_PROB:
            hidden_share = rng.uniform(*SELF_EMI_UNDERSTATEMENT_RANGE)
            existing_emi = float(round(truth.existing_emi * (1 - hidden_share)))
        else:
            existing_emi = self._jitter(truth.existing_emi, SELF_HONEST_ERROR)

        return [
            self._claim(
                application, Attribute.MONTHLY_INCOME, income, "application_form:monthly_income"
            ),
            self._claim(
                application, Attribute.TENURE_MONTHS, tenure, "application_form:months_in_job"
            ),
            self._claim(
                application, Attribute.EXISTING_EMI, existing_emi, "application_form:existing_emi"
            ),
        ]


class SalarySlipSource(SimulatedSource):
    """Latest salary slip. Usually accurate, sometimes forged upwards."""

    source_type = SourceType.SALARY_SLIP
    source_id = "salary_slip"
    availability = SLIP_AVAILABILITY

    def _observe(self, application: Application, truth: ApplicantTruth) -> list[Claim]:
        rng = self._rng
        if rng.random() < SLIP_FORGERY_PROB:
            income = float(round(truth.monthly_income * rng.uniform(*SLIP_FORGERY_RANGE)))
        else:
            income = self._jitter(truth.monthly_income, SLIP_HONEST_ERROR)

        age_days = self._age(1, SLIP_MAX_AGE_DAYS)
        month = (application.as_of - timedelta(days=age_days)).strftime("%Y-%m")
        return [
            self._claim(
                application,
                Attribute.MONTHLY_INCOME,
                income,
                f"salary_slip:{month} net pay",
                age_days,
            )
        ]


class ItrSource(SimulatedSource):
    """Income-tax return. States annual income; the claim is the monthly equivalent."""

    source_type = SourceType.ITR
    source_id = "itr"
    availability = ITR_AVAILABILITY

    def _observe(self, application: Application, truth: ApplicantTruth) -> list[Claim]:
        annual = self._jitter(truth.monthly_income * 12, ITR_ERROR)
        age_days = self._age(*ITR_AGE_DAYS)
        return [
            self._claim(
                application,
                Attribute.MONTHLY_INCOME,
                float(round(annual / 12)),
                f"itr:annual income INR {annual:.0f} / 12",
                age_days,
            )
        ]


class EmployerVerificationSource(SimulatedSource):
    """Employer HR confirmation of the joining date. Exact when it answers."""

    source_type = SourceType.EMPLOYER_VERIFICATION
    source_id = "employer_hr"
    availability = EMPLOYER_AVAILABILITY

    def _observe(self, application: Application, truth: ApplicantTruth) -> list[Claim]:
        age_days = self._age(0, EMPLOYER_MAX_AGE_DAYS)
        return [
            self._claim(
                application,
                Attribute.TENURE_MONTHS,
                truth.tenure_months,
                "employer_hr:joining date confirmation",
                age_days,
            )
        ]


class BureauSource(SimulatedSource):
    """Credit bureau report: score and existing EMI obligations.

    A stale report is old and wrong in both attributes at once, and says how old it is
    through `observed_at`. That date is the only hint the engine gets.
    """

    source_type = SourceType.BUREAU_API
    source_id = "bureau_api"

    def _observe(self, application: Application, truth: ApplicantTruth) -> list[Claim]:
        rng = self._rng
        if rng.random() < BUREAU_STALE_PROB:
            age_days = self._age(*BUREAU_STALE_AGE_DAYS)
            score = truth.bureau_score + rng.normal(0, BUREAU_STALE_SCORE_SD)
            existing_emi = float(round(truth.existing_emi * rng.uniform(*BUREAU_STALE_EMI_RANGE)))
        else:
            age_days = self._age(0, BUREAU_FRESH_MAX_AGE_DAYS)
            error = BUREAU_FRESH_SCORE_ERROR
            score = truth.bureau_score + int(rng.integers(-error, error + 1))
            existing_emi = self._jitter(truth.existing_emi, BUREAU_FRESH_EMI_ERROR)

        score = min(max(round(score), SCORE_MIN), SCORE_MAX)
        report_date = (application.as_of - timedelta(days=age_days)).date().isoformat()
        return [
            self._claim(
                application,
                Attribute.BUREAU_SCORE,
                score,
                f"bureau_api:report dated {report_date}, score",
                age_days,
            ),
            self._claim(
                application,
                Attribute.EXISTING_EMI,
                existing_emi,
                f"bureau_api:report dated {report_date}, active EMI obligations",
                age_days,
            ),
        ]


# The order fixes which random stream each source gets (see `sim.cohorts`): append only.
SOURCE_CLASSES: tuple[type[SimulatedSource], ...] = (
    SelfDeclaredSource,
    SalarySlipSource,
    ItrSource,
    EmployerVerificationSource,
    BureauSource,
)
