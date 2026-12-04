"""What every domain shares: loading a policy pack, the rules for comparing values, and the
two interfaces a domain plugs into (`DomainPack`, `SourceAdapter`).

Apart from `load_policy_pack`, which reads one YAML file, everything here is pure.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

import yaml
from pydantic import ValidationError

from app.models.application import Application
from app.models.claim import Attribute, Claim, SourceType
from app.models.evidence import Reliability
from app.models.policy import Comparison, PolicyPack, PolicyRule, Tolerance, ToleranceKind


class PolicyPackError(ValueError):
    """The policy pack is missing, unreadable or inconsistent."""


def load_policy_pack(path: Path) -> PolicyPack:
    """Read and validate a policy pack. Fails with the file name and the reason."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise PolicyPackError(f"Cannot read policy pack {path}: {error}") from error
    except yaml.YAMLError as error:
        raise PolicyPackError(f"Policy pack {path} is not valid YAML: {error}") from error

    if not isinstance(raw, dict):
        raise PolicyPackError(f"Policy pack {path} must be a YAML mapping.")
    try:
        return PolicyPack.model_validate(raw)
    except ValidationError as error:
        raise PolicyPackError(f"Policy pack {path} is invalid:\n{error}") from error


def value_difference(tolerance: Tolerance, a: float, b: float) -> float:
    """Distance between two values in the tolerance's own terms.

    The relative form divides by the larger magnitude, so it is symmetric and stays in
    [0, 1] for non-negative values. Two zeros are identical (difference 0).
    """
    gap = abs(a - b)
    if tolerance.kind is ToleranceKind.ABSOLUTE:
        return gap
    scale = max(abs(a), abs(b))
    return 0.0 if scale == 0 else gap / scale


def within_tolerance(tolerance: Tolerance, a: float, b: float) -> bool:
    """True when the two values agree. A difference equal to the tolerance still agrees."""
    return value_difference(tolerance, a, b) <= tolerance.value


def rule_satisfied(rule: PolicyRule, value: float) -> bool:
    """True when `value` passes the rule. A value equal to the threshold passes."""
    if rule.op is Comparison.LE:
        return value <= rule.threshold
    return value >= rule.threshold


def initial_reliabilities(pack: PolicyPack) -> list[Reliability]:
    """The pack's priors as Beta distributions, one per (source type, attribute) it declares."""
    return [
        Reliability.from_prior(source_type, attribute, source.prior_mean, pack.prior_pseudo_counts)
        for source_type, source in pack.sources.items()
        for attribute in source.attributes
    ]


class DomainPack(Protocol):
    """What the decision pipeline needs from a domain. A new domain implements this
    and ships a policy pack; the pipeline itself does not change."""

    policy: PolicyPack
    # Features the risk model is fitted on, in column order.
    feature_names: tuple[str, ...]

    def new_emi(self, application: Application) -> float:
        """The periodic payment the requested terms imply."""
        ...

    def within_tolerance(self, attribute: Attribute, a: float, b: float) -> bool:
        """Do two claimed values of an attribute agree?"""
        ...

    def feature_inputs(self, feature: str) -> tuple[Attribute, ...]:
        """The attributes a feature is computed from (it also uses the application terms)."""
        ...

    def features(
        self, application: Application, values: Mapping[Attribute, float]
    ) -> dict[str, float]:
        """Features used by policy rules and the risk model. A feature whose inputs are
        missing is left out, which is how a rule becomes "not applicable"."""
        ...


class SourceAdapter(Protocol):
    """One place evidence comes from. The simulator provides five; a production system
    would wrap a bureau API, an HR system or a document parser behind the same method."""

    source_type: SourceType

    def fetch(self, application: Application) -> list[Claim]:
        """Claims this source makes about the application. Empty when it has nothing."""
        ...
