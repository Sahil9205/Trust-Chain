"""Stage 1: record the terms the decision is made on and the instalment they imply."""

from app.domain.base import DomainPack
from app.models.application import Application
from app.models.trace import IntakeResult


def run_intake(application: Application, domain: DomainPack) -> IntakeResult:
    """The application terms and the new EMI.

    The terms themselves are validated by the `Application` model (amount above zero,
    tenor 12 to 60 months, rate between 0 and 1), so an invalid application never gets here.
    """
    return IntakeResult(
        requested_amount=application.requested_amount,
        tenor_months=application.tenor_months,
        annual_rate=application.annual_rate,
        as_of=application.as_of,
        new_emi=domain.new_emi(application),
    )
