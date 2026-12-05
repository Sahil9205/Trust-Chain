"""The experiment: from an empty audit log to `results/experiment.json`.

    1. Train the risk model on cohort S and store parameter version 0.
    2. Decide every applicant of cohort L under v0 (shadow mode: every outcome is observed).
    3. Record the outcome of every L applicant.
    4. Audit a random 30% of L, drawn without looking at outcomes.
    5. Investigate and attribute every confident miss in L.
    6. Learn v1: reliabilities from the random audit, then the calibration.
    7. Decide every applicant of held-out cohort H under v0 and under v1.
    8. Measure. The two ablations and the learning curve are scored in memory.

Steps 1 to 7 are written to the audit log. Cohort H is only ever decided and measured:
its outcomes and true values never reach a learning step.

Every number in the result is computed here from the cohorts and the log. The seeds are
fixed in this file, so the run is repeatable.
"""

import subprocess
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from app.audit.store import EventStore
from app.config import REPO_ROOT, Settings
from app.learning.attribution import MIN_IMPROVEMENT, MISS_HIGH, MISS_LOW
from app.learning.learn import learn
from app.learning.metrics import ReliabilityBin
from app.models.artifacts import CalibrationArtifact
from app.models.claim import Attribute, SourceType
from app.models.events import EventType, ParamsUpdated
from app.models.learning import Outcome, ParamsDiff
from app.models.params import Params
from app.models.policy import Thresholds
from app.models.trace import DecisionTrace
from app.services.bootstrap import ensure_v0
from app.services.decisions import run_decision, submit_application
from app.services.evaluation import (
    AttributionBreakdown,
    Bootstrap,
    CalibrationCrossValidation,
    CohortFit,
    LearningCurvePoint,
    MetricDifferences,
    VariantMetrics,
    attribution_breakdown,
    cases_from_traces,
    cohort_fit,
    compare_variants,
    cross_validate_calibration,
    learning_curve,
    reliability_diagram,
    score_cohort,
    variant_metrics,
)
from app.services.learning import (
    AUDIT_SHARE,
    ingest_outcomes,
    investigate_misses,
    load_learning_inputs,
    run_learning,
)
from app.services.wow_pair import WowPairSearch, find_wow_pair
from app.sim.cohorts import COHORTS, HELD_OUT_COHORT, CohortRecord, load_cohort

HISTORY_COHORT = "S"
LEARNING_COHORT = "L"

# Fixed before the first run and not changed since. The cohorts have seeds of their own.
AUDIT_SEED = 5_059
BOOTSTRAP_SEED = 5_077

BOOTSTRAP_RESAMPLES = 1_000
FAST_BOOTSTRAP_RESAMPLES = 200
LEARNING_CURVE_POINTS = (0, 25, 50, 100, 200, 300)

BASELINE = "v0"
FULL = "v1"
CALIBRATION_ONLY = "calibration_only"
RELIABILITY_ONLY = "reliability_only"
VARIANTS = (BASELINE, FULL, CALIBRATION_ONLY, RELIABILITY_ONLY)

CAVEAT = (
    "Every applicant, evidence source and outcome is synthetic, produced by the simulator "
    "in app/sim. Cohort L was decided in shadow mode: the outcome of every applicant is "
    "observed whatever the decision was, which a lender does not see for applicants it "
    "rejects. The numbers describe this simulator, not a real loan portfolio."
)

RESULT_FILE_NAME = "experiment.json"

Progress = Callable[[str], None]


class LogNotEmptyError(ValueError):
    """The experiment was started on an audit log that already holds events."""


class ResultFileError(ValueError):
    """A result file exists but does not hold an experiment result (damaged, edited by
    hand, or written by a version with a different result format)."""


class ExperimentConfig(NamedTuple):
    bootstrap_resamples: int = BOOTSTRAP_RESAMPLES
    bootstrap_seed: int = BOOTSTRAP_SEED
    audit_seed: int = AUDIT_SEED
    audit_share: float = AUDIT_SHARE
    learning_curve_points: tuple[int, ...] = LEARNING_CURVE_POINTS


# --- The result file ---------------------------------------------------------------


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Meta(_Result):
    generated_at: AwareDatetime
    duration_seconds: float
    # The commit the code was at, and whether files outside results/ differed from it.
    # None when the run was not inside a git checkout.
    code_commit: str | None
    code_dirty: bool | None
    cohort_seeds: dict[str, int]
    cohort_sizes: dict[str, int]
    audit_seed: int
    audit_share: float
    bootstrap_seed: int
    bootstrap_resamples: int
    learning_curve_points: tuple[int, ...]
    # A confident miss: P(repay) at or above `miss_high` and defaulted, or at or below
    # `miss_low` and repaid. A miss is an evidence failure when the truth would have
    # moved the probability towards the outcome by at least `attribution_min_improvement`.
    miss_high: float
    miss_low: float
    attribution_min_improvement: float
    events_in_log: int
    caveat: str


class CohortInfo(_Result):
    name: str
    purpose: str
    seed: int
    size: int
    repaid: int
    defaulted: int
    default_rate: float


class ReliabilityState(_Result):
    source_type: SourceType
    attribute: Attribute
    alpha: float
    beta: float
    mean: float
    # 95% credible interval of the probability that a claim of this kind is correct.
    ci_lo: float
    ci_hi: float


class CalibrationBin(_Result):
    # Raw probabilities above `above` and up to `up_to`; None at the two open ends.
    above: float | None
    up_to: float | None
    outcomes: int
    repaid: int
    ci_lo: float
    ci_hi: float


class CalibrationSummary(_Result):
    method: str
    outcomes: int
    repaid: int
    # The curve: (raw probability, calibrated probability) at each knot.
    knots: tuple[tuple[float, float], ...]
    bins: tuple[CalibrationBin, ...]


class ParamsSummary(_Result):
    version: str
    parent_version: str | None
    created_at: AwareDatetime
    # Position of the PARAMS_UPDATED event in the audit log.
    seq: int
    reliabilities: tuple[ReliabilityState, ...]
    calibration: CalibrationSummary
    thresholds: Thresholds


class ParamsSection(_Result):
    v0: ParamsSummary
    v1: ParamsSummary
    # What the learning step changed, as stored with v1.
    diff: ParamsDiff


class ReliabilityPoint(_Result):
    version: str
    alpha: float
    beta: float
    mean: float
    ci_lo: float
    ci_hi: float
    # Audited claims this version added to the counts: found correct, found wrong.
    audited_correct: int
    audited_wrong: int


class ReliabilityHistory(_Result):
    source_type: SourceType
    attribute: Attribute
    points: tuple[ReliabilityPoint, ...]


class Diagnostics(_Result):
    """Numbers that explain the held-out result. None of them is used to fit anything."""

    # v0 on each cohort: was the starting version already calibrated?
    v0: dict[str, CohortFit]
    # v1 on the cohort its calibration was fitted on. The gap between this and v1 on the
    # held-out cohort is what the fit does not carry over to new applicants.
    v1_on_learning_cohort: CohortFit
    # The calibration fit against no calibration, cross-validated on cohort L alone.
    calibration_cross_validation: CalibrationCrossValidation | None


class ExperimentResult(_Result):
    meta: Meta
    cohorts: dict[str, CohortInfo]
    params: ParamsSection
    # Each variant on the held-out cohort, and its difference from v0.
    h_metrics: dict[str, VariantMetrics]
    h_diffs: dict[str, MetricDifferences]
    reliability_diagram: dict[str, tuple[ReliabilityBin, ...]]
    learning_curve: tuple[LearningCurvePoint, ...]
    attribution: AttributionBreakdown
    reliability_history: tuple[ReliabilityHistory, ...]
    wow_pair: WowPairSearch
    diagnostics: Diagnostics


# --- The run -----------------------------------------------------------------------


def run_experiment(
    store: EventStore,
    settings: Settings,
    config: ExperimentConfig | None = None,
    progress: Progress | None = None,
) -> ExperimentResult:
    """Run the whole experiment on an empty audit log and return its result.

    Raises `LogNotEmptyError` when the log already holds events, and `FileNotFoundError`
    when the cohorts have not been generated.
    """
    config = config or ExperimentConfig()
    say = progress or _silent
    started = time.perf_counter()
    if store.count():
        raise LogNotEmptyError(
            f"The audit log already holds {store.count()} events. The experiment starts "
            "from an empty log."
        )

    cohorts = {name: load_cohort(settings.cohorts_dir / f"{name}.jsonl") for name in COHORTS}
    learning, held_out = cohorts[LEARNING_COHORT], cohorts[HELD_OUT_COHORT]
    bootstrap = Bootstrap(config.bootstrap_resamples, config.bootstrap_seed)

    say(f"1/8  training the risk model on cohort {HISTORY_COHORT}; storing v0")
    v0 = ensure_v0(store, settings)

    say(f"2/8  deciding cohort {LEARNING_COHORT} under {v0.version} ({len(learning)} applicants)")
    learning_v0 = _decide(store, learning, v0.version)

    say("3/8  recording outcomes")
    say("4/8  drawing the random audit")
    ingest_outcomes(
        store,
        learning,
        audit_seed=config.audit_seed,
        audit_share=config.audit_share,
        params_version=v0.version,
    )

    say("5/8  investigating and attributing confident misses")
    attributions = investigate_misses(store, learning)

    say("6/8  learning the next parameter version")
    v1 = run_learning(store).result.params

    say(f"7/8  deciding cohort {HELD_OUT_COHORT} under {v0.version} and {v1.version}")
    held_out_v0 = _decide(store, held_out, v0.version)
    held_out_v1 = _decide(store, held_out, v1.version)

    say("8/8  measuring: ablations, bootstrap, learning curve")
    # The same inputs the learning step read from the log.
    v0_seq = _params_seq(store, v0.version)
    shadow, audits = load_learning_inputs(store, audits_after_seq=v0_seq)
    calibration_only = learn(
        v0, shadow, audits, created_at=v1.created_at, learn_reliabilities=False
    ).params
    reliability_only = learn(
        v0, shadow, audits, created_at=v1.created_at, learn_calibration=False
    ).params

    cases = {
        BASELINE: cases_from_traces(held_out_v0, held_out),
        FULL: cases_from_traces(held_out_v1, held_out),
        CALIBRATION_ONLY: score_cohort(calibration_only, held_out),
        RELIABILITY_ONLY: score_cohort(reliability_only, held_out),
    }
    curve = learning_curve(
        v0, shadow, audits, held_out, config.learning_curve_points, bootstrap, v1.created_at
    )
    diagnostics = Diagnostics(
        v0={
            HISTORY_COHORT: cohort_fit(score_cohort(v0, cohorts[HISTORY_COHORT])),
            LEARNING_COHORT: cohort_fit(cases_from_traces(learning_v0, learning)),
            HELD_OUT_COHORT: cohort_fit(cases[BASELINE]),
        },
        v1_on_learning_cohort=cohort_fit(score_cohort(v1, learning)),
        calibration_cross_validation=cross_validate_calibration(v1, shadow),
    )
    wow_pair = find_wow_pair(held_out, held_out_v0, held_out_v1, v0)

    commit, dirty = code_state()
    return ExperimentResult(
        meta=Meta(
            generated_at=datetime.now(UTC),
            duration_seconds=round(time.perf_counter() - started, 1),
            code_commit=commit,
            code_dirty=dirty,
            cohort_seeds={name: COHORTS[name].seed for name in cohorts},
            cohort_sizes={name: len(records) for name, records in cohorts.items()},
            audit_seed=config.audit_seed,
            audit_share=config.audit_share,
            bootstrap_seed=config.bootstrap_seed,
            bootstrap_resamples=config.bootstrap_resamples,
            learning_curve_points=tuple(point.outcomes for point in curve),
            miss_high=MISS_HIGH,
            miss_low=MISS_LOW,
            attribution_min_improvement=MIN_IMPROVEMENT,
            events_in_log=store.count(),
            caveat=CAVEAT,
        ),
        cohorts={name: _cohort_info(name, records) for name, records in cohorts.items()},
        params=_params_section(store, v0.version, v1.version),
        h_metrics={name: variant_metrics(cases[name]) for name in VARIANTS},
        h_diffs={
            name: compare_variants(cases[BASELINE], cases[name], bootstrap)
            for name in VARIANTS
            if name != BASELINE
        },
        reliability_diagram={name: reliability_diagram(cases[name]) for name in VARIANTS},
        learning_curve=curve,
        attribution=attribution_breakdown(attributions, len(learning)),
        reliability_history=reliability_history(store),
        wow_pair=wow_pair,
        diagnostics=diagnostics,
    )


def write_result(result: ExperimentResult, path: Path) -> None:
    """Write the result as indented JSON with "\\n" line ends on every platform."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((result.model_dump_json(indent=2) + "\n").encode("utf-8"))


def load_result(path: Path) -> ExperimentResult:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise FileNotFoundError(
            f"No experiment result at {path}. Run the 'experiment' command first."
        ) from error
    try:
        return ExperimentResult.model_validate_json(text)
    except ValidationError as error:
        raise ResultFileError(
            f"{path} is not an experiment result this version can read "
            f"({error.error_count()} fields are missing or invalid). "
            "Run the 'experiment' command again to rewrite it."
        ) from error


def reliability_history(store: EventStore) -> tuple[ReliabilityHistory, ...]:
    """Every source reliability across the parameter versions in the log, oldest first."""
    points: dict[tuple[SourceType, Attribute], list[ReliabilityPoint]] = {}
    for event in store.iter_events(EventType.PARAMS_UPDATED):
        update = ParamsUpdated.model_validate(event.payload)
        audited = {
            (change.source_type, change.attribute): (change.correct, change.wrong)
            for change in (update.diff.reliabilities if update.diff else ())
        }
        for state in _reliability_states(update.params):
            key = (state.source_type, state.attribute)
            correct, wrong = audited.get(key, (0, 0))
            points.setdefault(key, []).append(
                ReliabilityPoint(
                    version=update.params.version,
                    alpha=state.alpha,
                    beta=state.beta,
                    mean=state.mean,
                    ci_lo=state.ci_lo,
                    ci_hi=state.ci_hi,
                    audited_correct=correct,
                    audited_wrong=wrong,
                )
            )
    return tuple(
        ReliabilityHistory(source_type=source_type, attribute=attribute, points=tuple(history))
        for (source_type, attribute), history in points.items()
    )


def code_state() -> tuple[str | None, bool | None]:
    """The commit the repository is at, and whether anything outside `results/` differs
    from it. (None, None) when git or the repository is not there."""
    try:
        commit = _git("rev-parse", "HEAD")
        changes = _git("status", "--porcelain", "--", ".", ":(exclude)results")
    except (OSError, subprocess.SubprocessError):
        return None, None
    return commit, bool(changes)


# --- Internals -------------------------------------------------------------------------


def _silent(_message: str) -> None:
    return None


def _git(*arguments: str) -> str:
    completed = subprocess.run(
        ["git", *arguments], cwd=REPO_ROOT, capture_output=True, text=True, check=True, timeout=30
    )
    return completed.stdout.strip()


def _decide(
    store: EventStore, records: Sequence[CohortRecord], params_version: str
) -> list[DecisionTrace]:
    """Receive (once) and decide every applicant under one version; all of it is logged."""
    traces = []
    for record in records:
        submit_application(store, record.application, record.claims)
        traces.append(run_decision(store, record.application.application_id, params_version))
    return traces


def _params_seq(store: EventStore, version: str) -> int:
    event = store.find(EventType.PARAMS_UPDATED, version)
    if event is None:
        raise LookupError(f"No parameter version {version!r} in the audit log.")
    return event.seq


def _cohort_info(name: str, records: Sequence[CohortRecord]) -> CohortInfo:
    defaulted = sum(record.outcome is Outcome.DEFAULTED for record in records)
    return CohortInfo(
        name=name,
        purpose=COHORTS[name].purpose,
        seed=COHORTS[name].seed,
        size=len(records),
        repaid=len(records) - defaulted,
        defaulted=defaulted,
        default_rate=defaulted / len(records),
    )


def _reliability_states(params: Params) -> tuple[ReliabilityState, ...]:
    states = []
    for item in params.reliabilities:
        low, high = item.credible_interval()
        states.append(
            ReliabilityState(
                source_type=item.source_type,
                attribute=item.attribute,
                alpha=item.alpha,
                beta=item.beta,
                mean=item.mean,
                ci_lo=low,
                ci_hi=high,
            )
        )
    return tuple(states)


def _calibration_summary(calibration: CalibrationArtifact) -> CalibrationSummary:
    edges = (None, *calibration.bin_edges, None)
    return CalibrationSummary(
        method=calibration.method,
        outcomes=calibration.n_samples,
        repaid=calibration.n_repaid,
        knots=tuple(zip(calibration.knots_x, calibration.knots_y, strict=True)),
        bins=tuple(
            CalibrationBin(
                above=edges[index],
                up_to=edges[index + 1],
                outcomes=calibration.bin_total[index],
                repaid=calibration.bin_repaid[index],
                ci_lo=calibration.bin_ci_lo[index],
                ci_hi=calibration.bin_ci_hi[index],
            )
            for index in range(len(calibration.bin_total))
        ),
    )


def _params_summary(store: EventStore, version: str) -> tuple[ParamsSummary, ParamsDiff | None]:
    event = store.find(EventType.PARAMS_UPDATED, version)
    if event is None:
        raise LookupError(f"No parameter version {version!r} in the audit log.")
    update = ParamsUpdated.model_validate(event.payload)
    params = update.params
    summary = ParamsSummary(
        version=params.version,
        parent_version=params.parent_version,
        created_at=params.created_at,
        seq=event.seq,
        reliabilities=_reliability_states(params),
        calibration=_calibration_summary(params.calibration),
        thresholds=params.thresholds,
    )
    return summary, update.diff


def _params_section(store: EventStore, old_version: str, new_version: str) -> ParamsSection:
    old, _ = _params_summary(store, old_version)
    new, diff = _params_summary(store, new_version)
    if diff is None:
        raise LookupError(f"Parameter version {new_version!r} was stored without a diff.")
    return ParamsSection(v0=old, v1=new, diff=diff)
