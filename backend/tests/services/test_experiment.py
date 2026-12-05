"""The experiment on reduced cohorts (S 300, L 80, H 40), run once per session by the
`small_experiment` fixture in `conftest`."""

import json
import subprocess
from pathlib import Path

import pytest

from app.audit.store import SqliteEventStore
from app.config import Settings
from app.models.events import EventType
from app.services import experiment
from app.services.decisions import replay
from app.services.experiment import (
    AUDIT_SEED,
    BOOTSTRAP_SEED,
    LogNotEmptyError,
    ResultFileError,
    code_state,
    load_result,
    reliability_history,
    run_experiment,
    write_result,
)
from app.sim.cohorts import cohort_of
from tests.conftest import SMALL_COHORT_SIZES, SmallExperiment

LEARNING, HELD_OUT = SMALL_COHORT_SIZES["L"], SMALL_COHORT_SIZES["H"]
AUDITS = 24  # 30% of 80
VARIANTS = {"v0", "v1", "calibration_only", "reliability_only"}
RESULT_KEYS = {
    "meta",
    "cohorts",
    "params",
    "h_metrics",
    "h_diffs",
    "reliability_diagram",
    "learning_curve",
    "attribution",
    "reliability_history",
    "wow_pair",
    "diagnostics",
}


def test_experiment_smoke(small_experiment: SmallExperiment, tmp_path: Path) -> None:
    result = small_experiment.result
    path = tmp_path / "nested" / "experiment.json"

    write_result(result, path)

    content = path.read_bytes()
    document = json.loads(content)
    assert set(document) == RESULT_KEYS
    # The same bytes on every platform, and a file that reads back as what was written.
    assert content.endswith(b"}\n") and b"\r" not in content
    assert load_result(path) == result

    meta = document["meta"]
    assert meta["cohort_sizes"] == SMALL_COHORT_SIZES
    assert meta["cohort_seeds"] == {"S": 5011, "L": 5023, "H": 5039}
    assert (meta["audit_seed"], meta["bootstrap_seed"]) == (AUDIT_SEED, BOOTSTRAP_SEED)
    assert meta["bootstrap_resamples"] == 40
    assert "synthetic" in meta["caveat"] and "shadow mode" in meta["caveat"]
    assert set(document["h_metrics"]) == set(document["reliability_diagram"]) == VARIANTS
    assert set(document["h_diffs"]) == VARIANTS - {"v0"}
    assert all(len(bins) == 10 for bins in document["reliability_diagram"].values())
    for differences in document["h_diffs"].values():
        assert differences["ece"]["resamples"] == differences["brier"]["resamples"] == 40
    # 300 outcomes were asked for and 80 exist: the curve stops at what it has.
    assert [point["outcomes"] for point in document["learning_curve"]] == [0, 25, 80]
    assert meta["learning_curve_points"] == [0, 25, 80]


def test_every_step_of_the_experiment_is_in_the_audit_log(
    small_experiment: SmallExperiment,
) -> None:
    result, store = small_experiment.result, small_experiment.store
    misses = result.attribution.misses.numerator

    counts = {event_type: store.count(event_type) for event_type in EventType}

    assert counts == {
        EventType.PARAMS_UPDATED: 2,  # v0 and v1
        EventType.APPLICATION_RECEIVED: LEARNING + HELD_OUT,
        # L under v0; H under v0 and under v1.
        EventType.DECISION_MADE: LEARNING + 2 * HELD_OUT,
        EventType.OUTCOME_RECORDED: LEARNING,
        # The random audit, and one investigation per confident miss.
        EventType.VERIFICATION_RECORDED: AUDITS + misses,
        EventType.ATTRIBUTION_COMPUTED: misses,
    }
    assert result.meta.events_in_log == store.count() == sum(counts.values())
    verification = store.verify()
    assert (verification.ok, verification.checked) == (True, store.count())
    assert result.attribution.outcomes == LEARNING
    assert sum(item.share.numerator for item in result.attribution.by_class) == misses


def test_h_not_used_for_fitting(small_experiment: SmallExperiment) -> None:
    calls = small_experiment.learn_calls

    # The learning step itself, the two ablations and the three learning-curve points.
    assert len(calls) == 6
    for outcome_ids, audit_ids in calls:
        assert {cohort_of(application_id) for application_id in outcome_ids} == {"L"}
        assert {cohort_of(application_id) for application_id in audit_ids} <= {"L"}
    assert max(len(outcome_ids) for outcome_ids, _ in calls) == LEARNING

    # Nor did any outcome or true value of the held-out cohort enter the log.
    store = small_experiment.store
    for event_type in (EventType.OUTCOME_RECORDED, EventType.VERIFICATION_RECORDED):
        ids = [event.payload["application_id"] for event in store.iter_events(event_type)]
        assert {cohort_of(application_id) for application_id in ids} == {"L"}
    attributed = [
        event.payload["attribution"]["application_id"]
        for event in store.iter_events(EventType.ATTRIBUTION_COMPUTED)
    ]
    assert all(cohort_of(application_id) == "L" for application_id in attributed)


def test_stored_decisions_and_in_memory_scoring_tell_the_same_story(
    small_experiment: SmallExperiment,
) -> None:
    # v0 and v1 are measured on the decisions stored in the log; the learning curve
    # learns and scores in memory. Learning from nothing must give v0's numbers and
    # learning from everything v1's.
    result = small_experiment.result
    start, *_, end = result.learning_curve

    assert start.ece.point == pytest.approx(result.h_metrics["v0"].ece)
    assert start.brier.point == pytest.approx(result.h_metrics["v0"].brier)
    assert (end.outcomes, end.audits) == (LEARNING, AUDITS)
    assert end.ece.point == pytest.approx(result.h_metrics["v1"].ece)
    assert end.brier.point == pytest.approx(result.h_metrics["v1"].brier)
    assert end.calibration == result.params.v1.calibration.method == "isotonic"


def test_result_describes_both_parameter_versions(small_experiment: SmallExperiment) -> None:
    params = small_experiment.result.params

    assert (params.v0.version, params.v0.parent_version, params.v0.seq) == ("v0", None, 1)
    assert (params.v1.version, params.v1.parent_version) == ("v1", "v0")
    assert params.v0.calibration.method == "identity"
    assert (params.v0.calibration.knots, params.v0.calibration.bins) == ((), ())
    assert (params.diff.outcomes_used, params.diff.audits_used) == (LEARNING, AUDITS)
    # The bins of the fitted calibration account for every outcome it was fitted on.
    calibration = params.v1.calibration
    assert sum(item.outcomes for item in calibration.bins) == calibration.outcomes
    assert (calibration.bins[0].above, calibration.bins[-1].up_to) == (None, None)

    changes = {(item.source_type, item.attribute): item for item in params.diff.reliabilities}
    before = {(item.source_type, item.attribute): item for item in params.v0.reliabilities}
    for after in params.v1.reliabilities:
        key = (after.source_type, after.attribute)
        assert after.alpha == pytest.approx(before[key].alpha + changes[key].correct)
        assert after.beta == pytest.approx(before[key].beta + changes[key].wrong)
        assert after.ci_lo <= after.mean <= after.ci_hi
    assert sum(item.correct + item.wrong for item in changes.values()) > 0


def test_reliability_history_follows_the_versions_in_the_log(
    small_experiment: SmallExperiment,
) -> None:
    result = small_experiment.result

    history = reliability_history(small_experiment.store)

    assert history == result.reliability_history
    assert len(history) == len(result.params.v0.reliabilities)
    changes = {
        (item.source_type, item.attribute): item for item in result.params.diff.reliabilities
    }
    for item in history:
        first, second = item.points
        change = changes[(item.source_type, item.attribute)]
        assert (first.version, first.audited_correct, first.audited_wrong) == ("v0", 0, 0)
        assert (second.version, second.audited_correct, second.audited_wrong) == (
            "v1",
            change.correct,
            change.wrong,
        )
        assert (first.mean, second.mean) == pytest.approx((change.mean_before, change.mean_after))


def test_diagnostics_cover_each_cohort_and_the_wow_pair_states_its_outcome(
    small_experiment: SmallExperiment,
) -> None:
    result = small_experiment.result
    diagnostics = result.diagnostics

    assert set(diagnostics.v0) == {"S", "L", "H"}
    assert diagnostics.v0["H"].ece == pytest.approx(result.h_metrics["v0"].ece)
    assert diagnostics.v0["L"].n == diagnostics.v1_on_learning_cohort.n <= LEARNING
    assert diagnostics.calibration_cross_validation.folds == 5
    for name, info in result.cohorts.items():
        assert (info.size, info.repaid + info.defaulted) == (SMALL_COHORT_SIZES[name],) * 2
        assert info.default_rate == pytest.approx(info.defaulted / info.size)

    search = result.wow_pair
    assert (search.old_version, search.new_version) == ("v0", "v1")
    # Either a pair, or the reason there is none. Never neither, never both.
    assert (search.pair is None) == (search.reason is not None)


def test_decisions_under_the_learned_version_replay_from_the_log(
    small_experiment: SmallExperiment,
) -> None:
    # The fitted calibration is stored as plain numbers in the v1 snapshot; a decision
    # made with it must be recomputable from the log alone.
    store = small_experiment.store
    under_v1 = [
        event.payload["trace_id"]
        for event in store.iter_events(EventType.DECISION_MADE)
        if event.payload["params_version"] == "v1"
    ]
    assert len(under_v1) == HELD_OUT

    results = [replay(store, trace_id) for trace_id in under_v1[:10]]

    assert all(result.match and result.params_version == "v1" for result in results)


def test_experiment_starts_from_an_empty_log_only(small_experiment: SmallExperiment) -> None:
    store = small_experiment.store
    events = store.count()

    with pytest.raises(LogNotEmptyError, match=f"already holds {events} events"):
        run_experiment(store, small_experiment.settings)

    assert store.count() == events


def test_experiment_without_cohorts_writes_nothing(
    store: SqliteEventStore, settings: Settings, tmp_path: Path
) -> None:
    nowhere = settings.model_copy(update={"data_dir": tmp_path / "empty"})

    with pytest.raises(FileNotFoundError, match="seed"):
        run_experiment(store, nowhere)

    assert store.count() == 0


def test_code_state_reports_the_commit_and_uncommitted_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = {"rev-parse": "0123abc", "status": ""}
    monkeypatch.setattr(experiment, "_git", lambda command, *_: answers[command])
    assert code_state() == ("0123abc", False)

    answers["status"] = " M backend/app/cli.py"
    assert code_state() == ("0123abc", True)


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError("git is not installed"),
        subprocess.CalledProcessError(128, "git"),
        subprocess.TimeoutExpired("git", 30),
    ],
)
def test_code_state_outside_a_git_checkout_is_unknown_not_an_error(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def fail(*_: str) -> str:
        raise failure

    monkeypatch.setattr(experiment, "_git", fail)

    assert code_state() == (None, None)


def test_missing_result_file_says_how_to_create_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="Run the 'experiment' command first"):
        load_result(tmp_path / "experiment.json")


def test_result_file_of_another_format_is_refused_whole(
    small_experiment: SmallExperiment, tmp_path: Path
) -> None:
    document = json.loads(small_experiment.result.model_dump_json())
    del document["h_metrics"]["v1"]["brier"]
    path = tmp_path / "experiment.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    # A report with a number missing is not printed with a gap: the file is refused.
    with pytest.raises(ResultFileError, match=r"1 fields are missing or invalid"):
        load_result(path)
