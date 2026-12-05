"""Measuring parameter versions against observed outcomes.

A cohort is scored (every applicant decided, in memory or from stored traces), and the
scores are turned into the metrics of `app.learning.metrics`, differences between two
versions with bootstrap intervals, a learning curve and the attribution breakdown.

Outcomes are read from the simulator's records here, for measurement only. Nothing in
this module fits or tunes anything; the learning curve calls `learn` with the same
learning-cohort inputs the real learning step uses and only then looks at the held-out
cohort.
"""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field

from app.engine.calibrate import calibrate, fit_calibration
from app.engine.pipeline import raw_probability, run_pipeline
from app.learning.learn import Audit, ShadowRecord, learn
from app.learning.metrics import (
    BootstrapEstimate,
    DecisionRates,
    Rate,
    ReliabilityBin,
    adaptive_calibration_error,
    auc,
    bootstrap_metric,
    brier_score,
    decision_rates,
    expected_calibration_error,
    log_loss,
    paired_bootstrap_difference,
    reliability_bins,
)
from app.models.claim import Attribute, SourceType
from app.models.learning import Attribution, AttributionClass, Outcome
from app.models.params import Params
from app.models.trace import DecisionLabel, DecisionTrace
from app.sim.cohorts import CohortRecord

DEFAULT_FOLDS = 5


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ScoredCase(NamedTuple):
    """One applicant as a parameter version decided them, next to what happened."""

    application_id: str
    label: DecisionLabel
    p_cal: float | None
    outcome: Outcome


class Bootstrap(NamedTuple):
    """How to resample: the number of resamples and the seed of the generator."""

    resamples: int
    seed: int


# --- Scoring -----------------------------------------------------------------------


def score_cohort(params: Params, records: Sequence[CohortRecord]) -> list[ScoredCase]:
    """Decide every applicant under `params` in memory. Nothing is stored."""
    cases = []
    for record in records:
        stages = run_pipeline(record.application, record.claims, params, use_graph=False)
        cases.append(
            ScoredCase(
                record.application.application_id,
                stages.decision.label,
                stages.calibration.p_cal,
                record.outcome,
            )
        )
    return cases


def cases_from_traces(
    traces: Sequence[DecisionTrace], records: Sequence[CohortRecord]
) -> list[ScoredCase]:
    """Stored decisions next to the outcomes of their applicants, in record order."""
    by_application = {trace.application_id: trace for trace in traces}
    if len(by_application) != len(traces):
        raise ValueError("more than one trace for the same application")
    cases = []
    for record in records:
        application_id = record.application.application_id
        if application_id not in by_application:
            raise ValueError(f"no trace for application {application_id!r}")
        stages = by_application[application_id].stages
        cases.append(
            ScoredCase(
                application_id, stages.decision.label, stages.calibration.p_cal, record.outcome
            )
        )
    return cases


# --- Metrics of one version ----------------------------------------------------------


class ProbabilityMetrics(_Result):
    # Applicants with a probability; the metrics below are over these.
    n: int = Field(ge=1)
    ece: float
    adaptive_ece: float
    brier: float
    log_loss: float
    # None when every outcome was the same.
    auc: float | None


class VariantMetrics(ProbabilityMetrics):
    # Decided applicants whose probability could not be computed; in no probability metric.
    unscored: int = Field(ge=0)
    rates: DecisionRates


class CohortFit(ProbabilityMetrics):
    """The probability metrics next to the two averages they summarise: when the mean
    prediction equals the share repaid, the version is calibrated in aggregate."""

    mean_predicted: float
    share_repaid: float


def cohort_fit(cases: Sequence[ScoredCase]) -> CohortFit:
    probabilities, repaid = _scored(cases)
    return CohortFit(
        **probability_metrics(probabilities, repaid).model_dump(),
        mean_predicted=sum(probabilities) / len(probabilities),
        share_repaid=sum(repaid) / len(repaid),
    )


def probability_metrics(
    probabilities: Sequence[float], repaid: Sequence[bool]
) -> ProbabilityMetrics:
    return ProbabilityMetrics(
        n=len(probabilities),
        ece=expected_calibration_error(probabilities, repaid),
        adaptive_ece=adaptive_calibration_error(probabilities, repaid),
        brier=brier_score(probabilities, repaid),
        log_loss=log_loss(probabilities, repaid),
        auc=auc(probabilities, repaid),
    )


def variant_metrics(cases: Sequence[ScoredCase]) -> VariantMetrics:
    """Every metric of one version on one cohort. The decision rates are over all
    applicants; the probability metrics over those that have a probability."""
    probabilities, repaid = _scored(cases)
    return VariantMetrics(
        **probability_metrics(probabilities, repaid).model_dump(),
        unscored=len(cases) - len(probabilities),
        rates=decision_rates([case.label for case in cases], [case.outcome for case in cases]),
    )


def reliability_diagram(cases: Sequence[ScoredCase]) -> tuple[ReliabilityBin, ...]:
    """Ten equal-width bins of the calibrated probability against the share repaid."""
    probabilities, repaid = _scored(cases)
    return reliability_bins(probabilities, repaid)


# --- Differences between two versions --------------------------------------------------


class MetricDifferences(_Result):
    """Candidate minus baseline on the same applicants. Lower is better for all three
    metrics, so a negative difference means the candidate is better."""

    n: int
    ece: BootstrapEstimate
    adaptive_ece: BootstrapEstimate
    brier: BootstrapEstimate


def bootstrap_rows(size: int, bootstrap: Bootstrap) -> NDArray[np.int64]:
    """Row numbers of each resample: `resamples` rows of `size` draws with replacement."""
    if size < 1 or bootstrap.resamples < 1:
        raise ValueError("the bootstrap needs at least one row and one resample")
    generator = np.random.default_rng(bootstrap.seed)
    return generator.integers(0, size, size=(bootstrap.resamples, size))


def compare_variants(
    baseline: Sequence[ScoredCase], candidate: Sequence[ScoredCase], bootstrap: Bootstrap
) -> MetricDifferences:
    """Paired bootstrap of the calibration and Brier differences. Both versions must have
    scored the same applicants in the same order; applicants without a probability under
    either version are left out of both."""
    if [case.application_id for case in baseline] != [case.application_id for case in candidate]:
        raise ValueError("the two versions were not scored on the same applicants")
    pairs = [
        (old.p_cal, new.p_cal, old.outcome is Outcome.REPAID)
        for old, new in zip(baseline, candidate, strict=True)
        if old.p_cal is not None and new.p_cal is not None
    ]
    if not pairs:
        raise ValueError("no applicant has a probability under both versions")
    old_p = [pair[0] for pair in pairs]
    new_p = [pair[1] for pair in pairs]
    repaid = [pair[2] for pair in pairs]
    rows = bootstrap_rows(len(pairs), bootstrap)
    return MetricDifferences(
        n=len(pairs),
        ece=paired_bootstrap_difference(expected_calibration_error, old_p, new_p, repaid, rows),
        adaptive_ece=paired_bootstrap_difference(
            adaptive_calibration_error, old_p, new_p, repaid, rows
        ),
        brier=paired_bootstrap_difference(brier_score, old_p, new_p, repaid, rows),
    )


# --- Learning curve ----------------------------------------------------------------------


class ReliabilityMean(_Result):
    source_type: SourceType
    attribute: Attribute
    mean: float


class LearningCurvePoint(_Result):
    """The held-out result of learning from the first `outcomes` outcomes only."""

    outcomes: int = Field(ge=0)
    audits: int = Field(ge=0)
    calibration: str
    ece: BootstrapEstimate
    brier: BootstrapEstimate
    reliabilities: tuple[ReliabilityMean, ...]


def learning_curve(
    parent: Params,
    shadow_records: Sequence[ShadowRecord],
    audits: Sequence[Audit],
    held_out: Sequence[CohortRecord],
    points: Sequence[int],
    bootstrap: Bootstrap,
    created_at: datetime,
) -> tuple[LearningCurvePoint, ...]:
    """For each k in `points`: learn from the first k outcomes (and the audits among
    them), then measure ECE and Brier on the held-out cohort with bootstrap intervals.

    Points beyond the number of outcomes available are dropped, so a reduced run never
    reports a point it did not have the data for.
    """
    curve = []
    for k in sorted({point for point in points if 0 <= point <= len(shadow_records)}):
        result = learn(parent, shadow_records, audits, created_at=created_at, k=k)
        probabilities, repaid = _scored(score_cohort(result.params, held_out))
        rows = bootstrap_rows(len(probabilities), bootstrap)
        curve.append(
            LearningCurvePoint(
                outcomes=result.diff.outcomes_used,
                audits=result.diff.audits_used,
                calibration=result.params.calibration.method,
                ece=bootstrap_metric(expected_calibration_error, probabilities, repaid, rows),
                brier=bootstrap_metric(brier_score, probabilities, repaid, rows),
                reliabilities=tuple(
                    ReliabilityMean(
                        source_type=item.source_type, attribute=item.attribute, mean=item.mean
                    )
                    for item in result.params.reliabilities
                ),
            )
        )
    return tuple(curve)


# --- Would the calibration hold on outcomes it was not fitted on? ---------------------------


class CalibrationCrossValidation(_Result):
    """The fitted calibration against no calibration, on the learning cohort alone.

    The outcomes are split into folds by position; each fold is calibrated by a curve
    fitted on the other folds. `fitted` is therefore an estimate of how the calibration
    does on applicants it has not seen, made without touching the held-out cohort.
    """

    folds: int
    raw: ProbabilityMetrics
    fitted: ProbabilityMetrics


def cross_validate_calibration(
    params: Params, shadow_records: Sequence[ShadowRecord], folds: int = DEFAULT_FOLDS
) -> CalibrationCrossValidation | None:
    """Cross-validate the calibration fit on the raw probabilities `params` gives the
    shadow-decided applicants. None when there are fewer scored applicants than folds."""
    scored = [
        (p_raw, record.outcome is Outcome.REPAID)
        for record in shadow_records
        if (p_raw := raw_probability(record.application, record.claims, params)) is not None
    ]
    if folds < 2 or len(scored) < folds:
        return None
    raw = [p_raw for p_raw, _ in scored]
    repaid = [outcome for _, outcome in scored]

    held_out_predictions = list(raw)
    for fold in range(folds):
        training = [item for index, item in enumerate(scored) if index % folds != fold]
        curve = fit_calibration([p for p, _ in training], [y for _, y in training])
        for index in range(fold, len(scored), folds):
            held_out_predictions[index] = calibrate(raw[index], curve).p_cal
    return CalibrationCrossValidation(
        folds=folds,
        raw=probability_metrics(raw, repaid),
        fitted=probability_metrics(held_out_predictions, repaid),
    )


# --- Attribution breakdown ---------------------------------------------------------------


class ClassShare(_Result):
    attribution_class: AttributionClass
    # Misses of this class over all misses.
    share: Rate


class CulpritCount(_Result):
    attribution_class: AttributionClass
    attribute: Attribute
    source_type: SourceType
    count: int


class AttributionBreakdown(_Result):
    """What the confident misses of a cohort were attributed to."""

    # Applicants with a recorded outcome, and the confident misses among them.
    outcomes: int
    misses: Rate
    defaulted_despite_high_probability: int
    repaid_despite_low_probability: int
    # Every class, including those with no miss and including IRREDUCIBLE_RISK.
    by_class: tuple[ClassShare, ...]
    by_culprit: tuple[CulpritCount, ...]


def attribution_breakdown(
    attributions: Sequence[Attribution], outcomes: int
) -> AttributionBreakdown:
    classes = Counter(item.attribution_class for item in attributions)
    culprits = Counter(
        (item.attribution_class, item.culprit_attribute, item.culprit_source_type)
        for item in attributions
        if item.culprit_attribute is not None and item.culprit_source_type is not None
    )
    defaulted = sum(item.outcome is Outcome.DEFAULTED for item in attributions)
    return AttributionBreakdown(
        outcomes=outcomes,
        misses=Rate.of(len(attributions), outcomes),
        defaulted_despite_high_probability=defaulted,
        repaid_despite_low_probability=len(attributions) - defaulted,
        by_class=tuple(
            ClassShare(
                attribution_class=attribution_class,
                share=Rate.of(classes[attribution_class], len(attributions)),
            )
            for attribution_class in AttributionClass
        ),
        by_culprit=tuple(
            CulpritCount(
                attribution_class=attribution_class,
                attribute=attribute,
                source_type=source_type,
                count=count,
            )
            for (attribution_class, attribute, source_type), count in sorted(
                culprits.items(), key=lambda item: (-item[1], item[0])
            )
        ),
    )


# --- Internals -------------------------------------------------------------------------


def _scored(cases: Sequence[ScoredCase]) -> tuple[list[float], list[bool]]:
    """Probabilities and outcomes (True = repaid) of the cases that have a probability."""
    scored = [case for case in cases if case.p_cal is not None]
    if not scored:
        raise ValueError("no applicant has a probability to evaluate")
    return [case.p_cal for case in scored], [case.outcome is Outcome.REPAID for case in scored]
