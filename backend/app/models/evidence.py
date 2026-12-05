"""How much a source is trusted, and the edges of the evidence graph."""

from enum import StrEnum
from functools import lru_cache
from typing import Self

from pydantic import BaseModel, ConfigDict, Field

# The inverse of the regularised incomplete beta function, which is the quantile function
# of the Beta distribution: betaincinv(a, b, q) is what scipy.stats.beta.ppf(q, a, b)
# computes. Imported from scipy.special because scipy.stats takes seconds to import.
from scipy.special import betaincinv

from app.models.claim import Attribute, SourceType


@lru_cache(maxsize=4096)
def _beta_interval(alpha: float, beta: float, level: float) -> tuple[float, float]:
    """Equal-tailed interval of Beta(alpha, beta). Cached: every decision under one
    parameter version asks for the same few distributions, and the quantile is slow."""
    tail = (1 - level) / 2
    low = betaincinv(alpha, beta, tail)
    high = betaincinv(alpha, beta, 1 - tail)
    return float(low), float(high)


class Reliability(BaseModel):
    """Trust in one source type for one attribute, as a Beta(alpha, beta) distribution.

    alpha counts claims found correct and beta claims found wrong (plus the prior's
    pseudo-counts), so the mean is the estimated probability that a claim is correct.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_type: SourceType
    attribute: Attribute
    alpha: float = Field(gt=0, allow_inf_nan=False)
    beta: float = Field(gt=0, allow_inf_nan=False)

    @property
    def mean(self) -> float:
        return self.alpha / (self.alpha + self.beta)

    def credible_interval(self, level: float = 0.95) -> tuple[float, float]:
        """Equal-tailed credible interval for the probability that a claim is correct."""
        if not 0 < level < 1:
            raise ValueError("level must be between 0 and 1")
        return _beta_interval(self.alpha, self.beta, level)

    @classmethod
    def from_prior(
        cls, source_type: SourceType, attribute: Attribute, mean: float, pseudo_counts: float
    ) -> Self:
        """A prior belief stated as a mean worth `pseudo_counts` imaginary observations."""
        if not 0 < mean < 1:
            raise ValueError("prior mean must be strictly between 0 and 1")
        if pseudo_counts <= 0:
            raise ValueError("pseudo_counts must be positive")
        return cls(
            source_type=source_type,
            attribute=attribute,
            alpha=mean * pseudo_counts,
            beta=(1 - mean) * pseudo_counts,
        )


class EdgeType(StrEnum):
    SUPPORTS = "SUPPORTS"
    CONTRADICTS = "CONTRADICTS"
    DERIVED_FROM = "DERIVED_FROM"
    SATISFIES = "SATISFIES"
    VIOLATES = "VIOLATES"


class EvidenceEdge(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    src_id: str
    dst_id: str
    type: EdgeType
