"""Ground truth of the synthetic world: who the applicants really are and who defaults.

The default model is the one fixed by the challenge specification:

    total_emi_ratio = (existing_emi + new_emi) / income
    logit_default   = b0 + 5.0 * max(0, total_emi_ratio - 0.30)
                         + 0.015 * (700 - bureau_score)
                         + 0.8 * (tenure_months < 12)
                         + noise,                    noise ~ Normal(0, 0.5)
    P(default)      = sigmoid(logit_default)

`noise` is irreducible: no amount of evidence predicts it. `b0` is not typed in; it is
solved so that the expected default rate equals `SimConfig.target_default_rate`.

The attribute distributions are design choices of this project (the specification fixes
only the income median and the bureau-score distribution). They are in `SimConfig`.
"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from numpy.typing import ArrayLike, NDArray
from pydantic import BaseModel, ConfigDict, Field
from scipy.special import expit

from app.domain.loan import compute_emi
from app.models.claim import Attribute

# Default model coefficients (specification section 13.2).
EMI_RATIO_KNEE = 0.30
EMI_RATIO_WEIGHT = 5.0
SCORE_PIVOT = 700
SCORE_WEIGHT = 0.015
SHORT_TENURE_MONTHS = 12
SHORT_TENURE_WEIGHT = 0.8
NOISE_SD = 0.5

SCORE_MIN = 300
SCORE_MAX = 900

# The sample b0 is solved on. Fixed, and separate from every cohort seed.
B0_SAMPLE_SIZE = 20_000
B0_SEED = 20_261_213


class SimConfig(BaseModel):
    """Distributions of the true applicant attributes and of the loan terms requested."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Monthly income: lognormal around the median, clipped.
    income_median: float = 55_000
    income_sigma: float = 0.5
    income_min: float = 15_000
    income_max: float = 500_000
    # Months in the current job: gamma. With shape 1.5 and scale 24, about 20% are below 12.
    tenure_shape: float = 1.5
    tenure_scale: float = 24
    tenure_max: int = 480
    # Bureau score: normal, clipped to the valid range.
    score_mean: float = 700
    score_sd: float = 60
    # Existing EMI: none with this probability, otherwise income * Beta(a, b).
    no_existing_emi_prob: float = 0.35
    existing_emi_beta_a: float = 2
    existing_emi_beta_b: float = 8
    # Loan terms. The amount is income * (min + (max - min) * Beta(a, b)), rounded to INR 1,000.
    # Beta(1, 3) puts most requests at a few months of income with a thin tail up to 14, and
    # the tenor weights favour 3-5 years. Both were chosen so that about a third of applicants
    # break a HARD rule on their true values; with uniform draws it was well over half.
    amount_multiple_min: float = 1
    amount_multiple_max: float = 14
    amount_multiple_beta_a: float = 1
    amount_multiple_beta_b: float = 3
    tenors: tuple[int, ...] = (12, 24, 36, 48, 60)
    tenor_weights: tuple[float, ...] = (0.05, 0.15, 0.30, 0.25, 0.25)
    annual_rate: float = 0.14
    # The expected default rate b0 is solved for. The specification asks for 10-20%.
    target_default_rate: float = Field(default=0.15, gt=0, lt=1)


# Employment types the NLI judge and the notes generator know about.
EMPLOYMENT_TYPES: tuple[str, ...] = (
    "permanent",
    "contract",
    "temporary",
    "intern",
    "freelance",
    "consultant",
)


class ApplicantTruth(BaseModel):
    """True attribute values of one applicant. Never passed to the engine."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    monthly_income: float
    tenure_months: int
    bureau_score: int
    existing_emi: float
    # Free-text attribute used by the NLI judge (D19). Default keeps older cohort files loadable.
    employment_type: str = "permanent"

    def values(self) -> dict[Attribute, float]:
        """The true value of every numeric attribute, keyed the way claims and features are."""
        return {
            Attribute.MONTHLY_INCOME: self.monthly_income,
            Attribute.TENURE_MONTHS: float(self.tenure_months),
            Attribute.BUREAU_SCORE: float(self.bureau_score),
            Attribute.EXISTING_EMI: self.existing_emi,
        }


@dataclass(frozen=True)
class TruthBatch:
    """True attributes and requested terms of `n` applicants, as arrays of length `n`."""

    monthly_income: NDArray[np.float64]
    tenure_months: NDArray[np.int64]
    bureau_score: NDArray[np.int64]
    existing_emi: NDArray[np.float64]
    requested_amount: NDArray[np.float64]
    tenor_months: NDArray[np.int64]
    new_emi: NDArray[np.float64]

    @property
    def total_emi_ratio(self) -> NDArray[np.float64]:
        return (self.existing_emi + self.new_emi) / self.monthly_income


def sample_truth_batch(rng: np.random.Generator, n: int, config: SimConfig) -> TruthBatch:
    income = config.income_median * np.exp(rng.normal(0, config.income_sigma, n))
    income = np.round(np.clip(income, config.income_min, config.income_max), -2)

    tenure = np.rint(rng.gamma(config.tenure_shape, config.tenure_scale, n))
    tenure = np.minimum(tenure, config.tenure_max).astype(np.int64)

    score = np.rint(rng.normal(config.score_mean, config.score_sd, n))
    score = np.clip(score, SCORE_MIN, SCORE_MAX).astype(np.int64)

    has_existing_emi = rng.random(n) >= config.no_existing_emi_prob
    emi_share = rng.beta(config.existing_emi_beta_a, config.existing_emi_beta_b, n)
    existing_emi = np.round(np.where(has_existing_emi, income * emi_share, 0.0), -1)

    spread = config.amount_multiple_max - config.amount_multiple_min
    position = rng.beta(config.amount_multiple_beta_a, config.amount_multiple_beta_b, n)
    multiple = config.amount_multiple_min + spread * position
    amount = np.maximum(np.round(income * multiple, -3), 1_000.0)
    tenor = rng.choice(np.array(config.tenors), size=n, p=np.array(config.tenor_weights))

    # The same scalar function the engine will use, so truth and engine agree on the EMI.
    new_emi = np.array(
        [
            compute_emi(float(principal), config.annual_rate, int(months))
            for principal, months in zip(amount, tenor, strict=True)
        ]
    )
    return TruthBatch(
        monthly_income=income,
        tenure_months=tenure,
        bureau_score=score,
        existing_emi=existing_emi,
        requested_amount=amount,
        tenor_months=tenor.astype(np.int64),
        new_emi=new_emi,
    )


def default_logit(
    total_emi_ratio: ArrayLike,
    bureau_score: ArrayLike,
    tenure_months: ArrayLike,
    b0: float,
    noise: ArrayLike = 0.0,
) -> NDArray[np.float64]:
    """The specification's ground-truth formula. Works on scalars and on arrays."""
    return (
        b0
        + EMI_RATIO_WEIGHT * np.maximum(0.0, np.asarray(total_emi_ratio) - EMI_RATIO_KNEE)
        + SCORE_WEIGHT * (SCORE_PIVOT - np.asarray(bureau_score))
        + SHORT_TENURE_WEIGHT * (np.asarray(tenure_months) < SHORT_TENURE_MONTHS)
        + np.asarray(noise)
    )


def default_probability(batch: TruthBatch, b0: float, noise: ArrayLike) -> NDArray[np.float64]:
    """P(default) per applicant. `expit` is a numerically stable sigmoid."""
    logit = default_logit(batch.total_emi_ratio, batch.bureau_score, batch.tenure_months, b0, noise)
    return expit(logit)


@lru_cache(maxsize=8)
def solve_b0(config: SimConfig) -> float:
    """Intercept at which the expected default rate equals `config.target_default_rate`.

    Bisection on a fixed sample. The expected rate (mean probability) rises strictly with
    b0, so the root is unique. Rounded so the value is stable across platforms.
    """
    rng = np.random.default_rng(B0_SEED)
    batch = sample_truth_batch(rng, B0_SAMPLE_SIZE, config)
    noise = rng.normal(0, NOISE_SD, B0_SAMPLE_SIZE)

    low, high = -30.0, 30.0
    for _ in range(60):
        middle = (low + high) / 2
        if default_probability(batch, middle, noise).mean() < config.target_default_rate:
            low = middle
        else:
            high = middle
    return round((low + high) / 2, 6)
