"""Replay: recompute a stored decision from its recorded inputs and compare.

Given the application and claims that were recorded, the parameter version the decision
names, and the stored trace, the pure stages are run again. If the result is the same,
the stored decision is exactly what the engine computes from that evidence under those
parameters. If not, the differences are listed stage by stage.

Like every engine module this is a pure function: the caller loads the inputs, including
any NLI judgments rebuilt from the LLM cache outside this module (D23).
"""

from collections.abc import Sequence
from typing import Any

from app.engine.pipeline import compute_decision_hash, run_pipeline
from app.models.application import Application
from app.models.canonical import canonical_json
from app.models.claim import Claim
from app.models.params import Params
from app.models.trace import (
    DecisionTrace,
    DeterministicStages,
    ReplayDifference,
    ReplayResult,
)


def replay_trace(
    application: Application,
    claims: Sequence[Claim],
    params: Params,
    stored: DecisionTrace,
    *,
    nli_judgments: Sequence[tuple[str, str, str]] = (),
) -> ReplayResult:
    """Run the deterministic stages again and compare them with `stored`.

    `params` must be the version the stored trace names; anything else is a caller error
    and raises `ValueError`, because a comparison against other parameters says nothing.
    `claims` must already include any notes-extracted claims; `nli_judgments` are the
    cached text-contradiction results the original decision used.
    """
    if application.application_id != stored.application_id:
        raise ValueError(
            f"trace {stored.trace_id} is for application {stored.application_id!r}, "
            f"not {application.application_id!r}"
        )
    if params.version != stored.params_version:
        raise ValueError(
            f"trace {stored.trace_id} was decided under params {stored.params_version}, "
            f"not {params.version}"
        )

    replayed = run_pipeline(application, claims, params, nli_judgments=nli_judgments)
    diff = _differences(_deterministic(stored.stages), _deterministic(replayed))
    replayed_hash = compute_decision_hash(replayed)
    return ReplayResult(
        trace_id=stored.trace_id,
        params_version=stored.params_version,
        # Both must hold: the stored hash is reproduced, and the stored stages are what
        # that hash stands for.
        match=replayed_hash == stored.decision_hash and not diff,
        stored_hash=stored.decision_hash,
        replayed_hash=replayed_hash,
        diff=tuple(diff),
    )


def _deterministic(stages: DeterministicStages) -> dict[str, Any]:
    """The twelve hashed stages as JSON data (the explanation and LLM calls left out)."""
    return stages.model_dump(mode="json", include=set(DeterministicStages.model_fields))


def _differences(stored: dict[str, Any], replayed: dict[str, Any]) -> list[ReplayDifference]:
    found: list[ReplayDifference] = []
    for stage in DeterministicStages.model_fields:
        _compare(stage, stage, stored.get(stage), replayed.get(stage), found)
    return found


def _compare(
    stage: str, path: str, stored: Any, replayed: Any, found: list[ReplayDifference]
) -> None:
    """Walk two JSON values together and record every place where they differ."""
    if isinstance(stored, dict) and isinstance(replayed, dict):
        for key in sorted(stored.keys() | replayed.keys()):
            _compare(stage, f"{path}.{key}", stored.get(key), replayed.get(key), found)
    elif isinstance(stored, list) and isinstance(replayed, list):
        for index in range(max(len(stored), len(replayed))):
            _compare(
                stage,
                f"{path}[{index}]",
                stored[index] if index < len(stored) else None,
                replayed[index] if index < len(replayed) else None,
                found,
            )
    # Compared in canonical form, so a float that differs only beyond the sixth decimal
    # is not a difference here, exactly as it is not one for the decision hash.
    elif canonical_json(stored) != canonical_json(replayed):
        found.append(ReplayDifference(stage=stage, path=path, stored=stored, replayed=replayed))
