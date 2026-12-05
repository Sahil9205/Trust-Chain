"""The personal-loan domain: units, the EMI formula and the features that rules and the
risk model are computed from."""

from collections.abc import Mapping
from pathlib import Path
from typing import Self

from app.domain.base import PolicyPackError, load_policy_pack, within_tolerance
from app.models.application import Application
from app.models.claim import Attribute
from app.models.policy import PolicyPack

ATTRIBUTE_UNITS: dict[Attribute, str] = {
    Attribute.MONTHLY_INCOME: "INR/month",
    Attribute.TENURE_MONTHS: "months",
    Attribute.BUREAU_SCORE: "points",
    Attribute.EXISTING_EMI: "INR/month",
    Attribute.EMPLOYMENT_TYPE: "",
}

TOTAL_EMI_RATIO = "total_emi_ratio"
BUREAU_SCORE = "bureau_score"
TENURE_MONTHS = "tenure_months"
LOAN_TO_INCOME = "loan_to_income"

# Order matters: it is the column order of the risk model.
FEATURE_NAMES: tuple[str, ...] = (TOTAL_EMI_RATIO, BUREAU_SCORE, TENURE_MONTHS, LOAN_TO_INCOME)

# The attributes each feature is computed from. Used to link resolved values to the rules
# they decide in the evidence graph.
FEATURE_INPUTS: dict[str, tuple[Attribute, ...]] = {
    TOTAL_EMI_RATIO: (Attribute.MONTHLY_INCOME, Attribute.EXISTING_EMI),
    BUREAU_SCORE: (Attribute.BUREAU_SCORE,),
    TENURE_MONTHS: (Attribute.TENURE_MONTHS,),
    LOAN_TO_INCOME: (Attribute.MONTHLY_INCOME,),
}


def compute_emi(principal: float, annual_rate: float, tenor_months: int) -> float:
    """Equated monthly instalment of a fully amortising loan.

    EMI = P * r * (1 + r)^n / ((1 + r)^n - 1) with r the monthly rate; P / n when r is 0.
    """
    if principal <= 0:
        raise ValueError("principal must be positive")
    if tenor_months <= 0:
        raise ValueError("tenor_months must be positive")
    if annual_rate < 0:
        raise ValueError("annual_rate must not be negative")

    monthly_rate = annual_rate / 12
    if monthly_rate == 0:
        return principal / tenor_months
    growth = (1 + monthly_rate) ** tenor_months
    return principal * monthly_rate * growth / (growth - 1)


class LoanDomainPack:
    """Implements `DomainPack` for unsecured personal loans."""

    feature_names: tuple[str, ...] = FEATURE_NAMES

    def __init__(self, policy: PolicyPack) -> None:
        unknown = sorted({rule.feature for rule in policy.rules} - set(FEATURE_NAMES))
        if unknown:
            raise PolicyPackError(
                f"Policy pack {policy.pack_id!r} has rules on features the loan domain does not "
                f"compute: {unknown}. Known features: {list(FEATURE_NAMES)}."
            )
        self.policy = policy

    @classmethod
    def from_file(cls, path: Path) -> Self:
        return cls(load_policy_pack(path))

    def new_emi(self, application: Application) -> float:
        return compute_emi(
            application.requested_amount, application.annual_rate, application.tenor_months
        )

    def within_tolerance(self, attribute: Attribute, a: float, b: float) -> bool:
        return within_tolerance(self.policy.tolerances[attribute], a, b)

    def feature_inputs(self, feature: str) -> tuple[Attribute, ...]:
        return FEATURE_INPUTS[feature]

    def features(
        self, application: Application, values: Mapping[Attribute, float]
    ) -> dict[str, float]:
        income = values.get(Attribute.MONTHLY_INCOME)
        existing_emi = values.get(Attribute.EXISTING_EMI)
        features: dict[str, float] = {}

        # Ratios to income are undefined without a positive income.
        if income is not None and income > 0:
            if existing_emi is not None:
                features[TOTAL_EMI_RATIO] = (existing_emi + self.new_emi(application)) / income
            features[LOAN_TO_INCOME] = application.requested_amount / income
        if Attribute.BUREAU_SCORE in values:
            features[BUREAU_SCORE] = values[Attribute.BUREAU_SCORE]
        if Attribute.TENURE_MONTHS in values:
            features[TENURE_MONTHS] = values[Attribute.TENURE_MONTHS]
        return features
