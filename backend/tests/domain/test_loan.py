from collections.abc import Callable
from typing import Any

import pytest

from app.domain.base import PolicyPackError
from app.domain.loan import FEATURE_NAMES, LoanDomainPack, compute_emi
from app.models.application import Application
from app.models.claim import Attribute
from app.models.policy import PolicyPack


def test_emi_known_value() -> None:
    # INR 100,000 at 12% a year for 12 months: r = 0.01, (1.01)^12 = 1.12682503,
    # EMI = 100,000 * 0.01 * 1.12682503 / 0.12682503 = 8,884.88.
    assert compute_emi(100_000, 0.12, 12) == pytest.approx(8_884.88, abs=0.005)


def test_emi_repays_the_loan_exactly() -> None:
    # The definition of an EMI: paying it every month leaves a zero balance at the end.
    principal, annual_rate, tenor_months = 500_000, 0.14, 36
    emi = compute_emi(principal, annual_rate, tenor_months)

    balance = float(principal)
    for _ in range(tenor_months):
        balance = balance * (1 + annual_rate / 12) - emi

    assert balance == pytest.approx(0, abs=0.01)


def test_emi_zero_rate() -> None:
    # Without interest the formula's denominator is zero; the instalment is principal / months.
    assert compute_emi(120_000, 0, 12) == 10_000


@pytest.mark.parametrize(
    ("principal", "annual_rate", "tenor_months"),
    [(0, 0.14, 36), (-1, 0.14, 36), (100_000, 0.14, 0), (100_000, -0.01, 36)],
)
def test_emi_rejects_invalid_terms(principal: float, annual_rate: float, tenor_months: int) -> None:
    with pytest.raises(ValueError):
        compute_emi(principal, annual_rate, tenor_months)


def test_features_from_complete_values(
    loan_domain: LoanDomainPack, make_application: Callable[..., Application]
) -> None:
    # Interest-free so the numbers can be checked by hand: 360,000 over 36 months is 10,000
    # a month; with 5,000 existing EMI on 50,000 income the ratio is 15,000 / 50,000.
    application = make_application(requested_amount=360_000, tenor_months=36, annual_rate=0)
    values = {
        Attribute.MONTHLY_INCOME: 50_000,
        Attribute.EXISTING_EMI: 5_000,
        Attribute.BUREAU_SCORE: 712,
        Attribute.TENURE_MONTHS: 30,
    }

    features = loan_domain.features(application, values)

    assert features == pytest.approx(
        {
            "total_emi_ratio": 0.30,
            "loan_to_income": 7.2,
            "bureau_score": 712,
            "tenure_months": 30,
        }
    )
    assert set(features) == set(FEATURE_NAMES)


@pytest.mark.parametrize(
    ("missing", "expected_features"),
    [
        # Without income neither ratio exists.
        (Attribute.MONTHLY_INCOME, {"bureau_score", "tenure_months"}),
        # Without existing EMI the total EMI is unknown, but loan-to-income is not.
        (Attribute.EXISTING_EMI, {"loan_to_income", "bureau_score", "tenure_months"}),
        (Attribute.BUREAU_SCORE, {"total_emi_ratio", "loan_to_income", "tenure_months"}),
        (Attribute.TENURE_MONTHS, {"total_emi_ratio", "loan_to_income", "bureau_score"}),
    ],
)
def test_features_leave_out_what_cannot_be_computed(
    loan_domain: LoanDomainPack,
    make_application: Callable[..., Application],
    missing: Attribute,
    expected_features: set[str],
) -> None:
    values: dict[Attribute, float] = {
        Attribute.MONTHLY_INCOME: 50_000,
        Attribute.EXISTING_EMI: 5_000,
        Attribute.BUREAU_SCORE: 712,
        Attribute.TENURE_MONTHS: 30,
    }
    del values[missing]

    assert set(loan_domain.features(make_application(), values)) == expected_features


def test_features_with_zero_income_do_not_divide_by_zero(
    loan_domain: LoanDomainPack, make_application: Callable[..., Application]
) -> None:
    values = {Attribute.MONTHLY_INCOME: 0, Attribute.EXISTING_EMI: 5_000}

    assert loan_domain.features(make_application(), values) == {}


def test_tolerance_comes_from_the_pack(loan_domain: LoanDomainPack) -> None:
    # Income: 15% relative. Tenure: 6 months absolute. Bureau score: 30 points absolute.
    # Existing EMI: 20% relative (10,000 vs 8,000 is exactly 20%).
    assert loan_domain.within_tolerance(Attribute.EXISTING_EMI, 10_000, 8_000)
    assert not loan_domain.within_tolerance(Attribute.EXISTING_EMI, 10_000, 7_900)
    assert loan_domain.within_tolerance(Attribute.MONTHLY_INCOME, 50_000, 42_500)
    assert not loan_domain.within_tolerance(Attribute.MONTHLY_INCOME, 50_000, 42_400)
    assert loan_domain.within_tolerance(Attribute.TENURE_MONTHS, 24, 30)
    assert not loan_domain.within_tolerance(Attribute.TENURE_MONTHS, 24, 31)
    assert loan_domain.within_tolerance(Attribute.BUREAU_SCORE, 700, 730)
    assert not loan_domain.within_tolerance(Attribute.BUREAU_SCORE, 700, 731)


def test_every_feature_names_the_attributes_it_is_computed_from(
    loan_domain: LoanDomainPack,
) -> None:
    # The evidence graph links resolved values to rules through this table. A feature
    # missing from it would break the graph for every rule on that feature.
    assert loan_domain.feature_names == FEATURE_NAMES
    assert loan_domain.feature_inputs("total_emi_ratio") == (
        Attribute.MONTHLY_INCOME,
        Attribute.EXISTING_EMI,
    )
    assert loan_domain.feature_inputs("loan_to_income") == (Attribute.MONTHLY_INCOME,)
    assert loan_domain.feature_inputs("bureau_score") == (Attribute.BUREAU_SCORE,)
    assert loan_domain.feature_inputs("tenure_months") == (Attribute.TENURE_MONTHS,)


def test_pack_with_a_rule_on_an_unknown_feature_is_rejected(
    policy_pack_data: dict[str, Any],
) -> None:
    # Such a rule could never be evaluated; it must fail at start-up, not be skipped silently.
    policy_pack_data["rules"][0]["feature"] = "debt_to_assets"
    pack = PolicyPack.model_validate(policy_pack_data)

    with pytest.raises(PolicyPackError, match="debt_to_assets"):
        LoanDomainPack(pack)
