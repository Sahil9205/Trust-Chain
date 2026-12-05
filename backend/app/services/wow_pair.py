"""Search for one pair of similar held-out applicants that illustrates the learning loop.

    case A   approved under the old version, defaulted, and the miss is attributed to an
             evidence failure (any class but IRREDUCIBLE_RISK);
    case B   another applicant who also defaulted, whom the new version refers or
             rejects, and whose true features are close to A's.

"Close" is a standardised Euclidean distance over the true risk features of at most
`MAX_DISTANCE`. The search reports every criterion of its best candidate. When no pair
meets all of them it says so and says why; the criteria are never loosened to produce one.

The pair is an illustration. It says nothing about aggregate performance, which is what
the held-out metrics are for.

The search reads the true values and outcomes of the held-out cohort from the simulator's
records, in memory, to describe cases after the fact. It writes nothing to the audit log
and nothing it finds reaches a learning step.
"""

import math
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.audit.store import EventStore
from app.domain.base import DomainPack
from app.domain.registry import domain_pack_for
from app.engine.pipeline import trace_id_for
from app.learning.attribution import attribute_miss
from app.models.learning import Attribution, AttributionClass, Outcome
from app.models.params import Params
from app.models.trace import DecisionLabel, DecisionTrace
from app.services.bootstrap import ParamsNotFoundError, active_params, load_params
from app.services.decisions import get_trace
from app.sim.cohorts import HELD_OUT_COHORT, CohortRecord, load_cohort

# Two applicants further apart than this are not called similar. With four standardised
# features, 1.0 is one standard deviation in a single feature or half of one in each.
MAX_DISTANCE = 1.0

CRITERIA = (
    "a_approved_by_old_version",
    "a_defaulted",
    "a_attributed_to_evidence",
    "b_defaulted",
    "b_referred_or_rejected_by_new_version",
    "b_similar_to_a",
)


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class WowCase(_Result):
    application_id: str
    outcome: Outcome
    old_trace_id: str
    new_trace_id: str
    old_label: DecisionLabel
    new_label: DecisionLabel
    old_p_cal: float | None
    new_p_cal: float | None
    # The risk features computed from the applicant's true values.
    true_features: dict[str, float]


class WowCandidate(_Result):
    """One case A with the closest case B, and which criteria the two meet."""

    case_a: WowCase
    # None when no defaulted applicant was referred or rejected by the new version.
    case_b: WowCase | None
    distance: float | None
    attribution: Attribution
    criteria: dict[str, bool]

    @property
    def qualifies(self) -> bool:
        return all(self.criteria.values())


class WowPairSearch(_Result):
    old_version: str
    new_version: str
    max_distance: float
    # How many applicants could play each part.
    approved_and_defaulted: int
    attributed_to_evidence: int
    defaulted_and_caught: int
    # The pair, when one meets every criterion; otherwise None and the reason.
    pair: WowCandidate | None
    reason: str | None
    # The candidate that came closest, shown when there is no pair.
    best_candidate: WowCandidate | None


def find_wow_pair(
    records: Sequence[CohortRecord],
    old_traces: Sequence[DecisionTrace],
    new_traces: Sequence[DecisionTrace],
    old_params: Params,
) -> WowPairSearch:
    """Search `records` (the held-out cohort) for the pair described in the module text.

    `old_traces` and `new_traces` are the decisions of those applicants under the old and
    the new parameter version; `old_params` is the old version, needed to attribute the
    misses it made.
    """
    if not records:
        raise ValueError("the search needs at least one applicant")
    domain = domain_pack_for(old_params.policy_pack)
    old = {trace.application_id: trace for trace in old_traces}
    new = {trace.application_id: trace for trace in new_traces}
    by_id = {record.application.application_id: record for record in records}
    undecided = sorted(by_id.keys() - (old.keys() & new.keys()))
    if undecided:
        raise ValueError(f"applications without a decision under both versions: {undecided[:5]}")

    features = {
        application_id: _true_features(record, domain) for application_id, record in by_id.items()
    }
    scales = _scales(list(features.values()), domain.feature_names)

    def case(application_id: str) -> WowCase:
        record, before, after = by_id[application_id], old[application_id], new[application_id]
        return WowCase(
            application_id=application_id,
            outcome=record.outcome,
            old_trace_id=before.trace_id,
            new_trace_id=after.trace_id,
            old_label=before.stages.decision.label,
            new_label=after.stages.decision.label,
            old_p_cal=before.stages.calibration.p_cal,
            new_p_cal=after.stages.calibration.p_cal,
            true_features=features[application_id],
        )

    defaulted = [
        application_id
        for application_id, record in by_id.items()
        if record.outcome is Outcome.DEFAULTED
    ]
    approved = [
        application_id
        for application_id in defaulted
        if old[application_id].stages.decision.label is DecisionLabel.APPROVE
    ]
    caught = [
        application_id
        for application_id in defaulted
        if new[application_id].stages.decision.label is not DecisionLabel.APPROVE
    ]

    candidates = []
    for a in approved:
        attribution = attribute_miss(old[a], by_id[a].truth.values(), by_id[a].outcome, old_params)
        distances = [
            (_distance(features[a], features[b], scales, domain.feature_names), b)
            for b in caught
            if b != a
        ]
        comparable = [item for item in distances if math.isfinite(item[0])]
        distance, b = min(comparable) if comparable else (None, None)
        candidates.append(
            WowCandidate(
                case_a=case(a),
                case_b=case(b) if b is not None else None,
                distance=distance,
                attribution=attribution,
                criteria={
                    "a_approved_by_old_version": True,
                    "a_defaulted": True,
                    "a_attributed_to_evidence": attribution.attribution_class
                    is not AttributionClass.IRREDUCIBLE_RISK,
                    "b_defaulted": b is not None,
                    "b_referred_or_rejected_by_new_version": b is not None,
                    "b_similar_to_a": distance is not None and distance <= MAX_DISTANCE,
                },
            )
        )

    qualifying = [candidate for candidate in candidates if candidate.qualifies]
    pair = min(qualifying, key=_closeness) if qualifying else None
    # Closest to qualifying: most criteria met, an evidence failure before an irreducible
    # miss, then the smallest distance.
    best = (
        max(
            candidates,
            key=lambda item: (
                sum(item.criteria.values()),
                item.criteria["a_attributed_to_evidence"],
                -_closeness(item),
            ),
        )
        if candidates and pair is None
        else None
    )
    return WowPairSearch(
        old_version=old_params.version,
        new_version=new_traces[0].params_version,
        max_distance=MAX_DISTANCE,
        approved_and_defaulted=len(approved),
        attributed_to_evidence=sum(
            item.criteria["a_attributed_to_evidence"] for item in candidates
        ),
        defaulted_and_caught=len(caught),
        pair=pair,
        reason=None if pair else _reason(candidates, len(caught)),
        best_candidate=best,
    )


def wow_pair_from_store(
    store: EventStore,
    records: Sequence[CohortRecord],
    old_params: Params,
    new_version: str,
) -> WowPairSearch:
    """The same search on the decisions stored in the audit log."""
    ids = [record.application.application_id for record in records]
    old_traces = [
        get_trace(store, trace_id_for(application_id, old_params.version)) for application_id in ids
    ]
    new_traces = [
        get_trace(store, trace_id_for(application_id, new_version)) for application_id in ids
    ]
    return find_wow_pair(records, old_traces, new_traces, old_params)


def wow_pair_for_log(store: EventStore, cohorts_dir: Path) -> WowPairSearch:
    """The search for the newest parameter version in the log against its parent, on the
    held-out cohort in `cohorts_dir`.

    Raises `LookupError` when the log holds no learned version, or when the held-out
    cohort was not decided under both versions.
    """
    new_params = active_params(store)
    if new_params.parent_version is None:
        raise ParamsNotFoundError(
            f"The audit log holds only version {new_params.version}: there is no learned "
            "version to compare it with. Run the 'experiment' command first."
        )
    old_params = load_params(store, new_params.parent_version)
    records = load_cohort(cohorts_dir / f"{HELD_OUT_COHORT}.jsonl")
    return wow_pair_from_store(store, records, old_params, new_params.version)


def _true_features(record: CohortRecord, domain: DomainPack) -> dict[str, float]:
    return domain.features(record.application, record.truth.values())


def _scales(rows: Sequence[dict[str, float]], names: Sequence[str]) -> dict[str, float]:
    """Standard deviation of each feature over the cohort; 1 for a feature that does not
    vary or that an applicant lacks, so it never divides by zero."""
    scales = {}
    for name in names:
        values = [row[name] for row in rows if name in row]
        mean = sum(values) / len(values) if values else 0.0
        variance = sum((value - mean) ** 2 for value in values) / len(values) if values else 0.0
        scales[name] = math.sqrt(variance) or 1.0
    return scales


def _distance(
    a: dict[str, float], b: dict[str, float], scales: dict[str, float], names: Sequence[str]
) -> float:
    """Standardised Euclidean distance. A feature either applicant lacks makes the two
    incomparable: infinitely far apart."""
    if any(name not in a or name not in b for name in names):
        return math.inf
    return math.sqrt(sum(((a[name] - b[name]) / scales[name]) ** 2 for name in names))


def _closeness(candidate: WowCandidate) -> float:
    return math.inf if candidate.distance is None else candidate.distance


def _reason(candidates: Sequence[WowCandidate], caught: int) -> str:
    """Why no candidate qualifies, naming the first criterion that nobody meets."""
    if not candidates:
        return "No applicant approved under the old version defaulted."
    evidence = [item for item in candidates if item.criteria["a_attributed_to_evidence"]]
    if not evidence:
        if len(candidates) == 1:
            return (
                "1 applicant approved under the old version defaulted, and that miss is "
                "attributed to IRREDUCIBLE_RISK: it is not an evidence failure."
            )
        return (
            f"{len(candidates)} applicants approved under the old version defaulted, and "
            "every one of those misses is attributed to IRREDUCIBLE_RISK: none is an "
            "evidence failure."
        )
    failures = f"Evidence failures among the defaulted approvals: {len(evidence)} of "
    failures += f"{len(candidates)}."
    nearest = min(_closeness(item) for item in evidence)
    if caught == 0 or math.isinf(nearest):
        return (
            f"{failures} But there is no other defaulted applicant that the new version "
            "refers or rejects."
        )
    return (
        f"{failures} But the closest defaulted applicant that the new version refers or "
        f"rejects is at distance {nearest:.2f}, beyond the limit of {MAX_DISTANCE:.2f}."
    )
