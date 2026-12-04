from collections.abc import Callable

import pytest
from pydantic import ValidationError

from app.domain.loan import LoanDomainPack
from app.engine.intake import run_intake
from app.models.application import Application
from tests.conftest import AS_OF


def test_intake_computes_emi(
    make_application: Callable[..., Application], loan_domain: LoanDomainPack
) -> None:
    # 100,000 over 12 months at 12% a year: r = 0.01, (1.01)^12 = 1.126825,
    # EMI = 100000 * 0.01 * 1.126825 / 0.126825 = 8,884.88.
    application = make_application(requested_amount=100_000, tenor_months=12, annual_rate=0.12)

    intake = run_intake(application, loan_domain)

    assert intake.new_emi == pytest.approx(8_884.88, abs=0.01)
    assert (intake.requested_amount, intake.tenor_months, intake.annual_rate) == (100_000, 12, 0.12)
    # The decision's reference time is carried from the application, not read from a clock.
    assert intake.as_of == AS_OF


def test_intake_with_a_zero_rate_spreads_the_principal_evenly(
    make_application: Callable[..., Application], loan_domain: LoanDomainPack
) -> None:
    application = make_application(requested_amount=120_000, tenor_months=12, annual_rate=0)

    assert run_intake(application, loan_domain).new_emi == 10_000


@pytest.mark.parametrize("tenor_months", [11, 61])
def test_a_tenor_outside_12_to_60_never_reaches_intake(
    make_application: Callable[..., Application], tenor_months: int
) -> None:
    with pytest.raises(ValidationError, match="tenor_months"):
        make_application(tenor_months=tenor_months)
