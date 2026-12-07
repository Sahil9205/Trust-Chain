import contextlib
import hashlib
import io
import re
from pathlib import Path
from typing import NamedTuple

import pytest

from app import cli
from app.audit.store import SqliteEventStore, tamper_payload
from app.config import Settings
from app.models.events import EventType
from app.models.trace import DecisionTrace
from app.report import format_report, format_wow_pair
from app.services.experiment import load_result

SEED_SIZE = 60
# Events of an experiment on cohorts of 60, before the misses are counted: version 0,
# 60 applications, decisions, outcomes and 18 audits for L, version 1, and for H 60
# applications and 60 decisions under each version.
EXPERIMENT_EVENTS_WITHOUT_MISSES = 1 + 60 + 60 + 60 + 18 + 1 + 60 + 60 + 60


@pytest.fixture
def cli_settings(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Make the CLI use default settings instead of a developer's `.env`."""
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def seeded(cli_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    """A data directory holding small cohorts S, L and H, as `seed` writes them."""
    assert cli.main(["seed", "--size", str(SEED_SIZE), "--data-dir", str(tmp_path)]) == 0
    capsys.readouterr()  # discard the seed report
    return tmp_path


class ExperimentRun(NamedTuple):
    data_dir: Path
    exit_code: int
    stdout: str
    stderr: str


@pytest.fixture(scope="module")
def experiment_run(tmp_path_factory: pytest.TempPathFactory) -> ExperimentRun:
    """`seed` then `experiment` on cohorts of 60, once for this file. The tests that use
    it only read what the run left behind."""
    data_dir = tmp_path_factory.mktemp("cli-experiment")
    stdout, stderr = io.StringIO(), io.StringIO()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cli, "get_settings", lambda: Settings(_env_file=None))
        with contextlib.redirect_stdout(io.StringIO()):
            assert cli.main(["seed", "--size", str(SEED_SIZE), "--data-dir", str(data_dir)]) == 0
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            exit_code = cli.main(["experiment", "--bootstrap", "20", "--data-dir", str(data_dir)])
    return ExperimentRun(data_dir, exit_code, stdout.getvalue(), stderr.getvalue())


def test_experiment_prints_the_table_and_writes_the_result(
    experiment_run: ExperimentRun,
) -> None:
    data_dir, exit_code, output, progress = experiment_run
    assert exit_code == 0

    # The acceptance gate: the held-out metrics of the four variants and the breakdown.
    table = output.split("Held-out cohort: 60 applicants")[1].split("Difference from v0")[0]
    for variant in ("v0", "v1", "calibration_only", "reliability_only"):
        assert re.search(rf"^  {variant}\s+\d+\s+0\.\d{{4}}", table, flags=re.MULTILINE)
    assert "Attribution of confident misses in the learning cohort" in output
    assert "IRREDUCIBLE_RISK" in output

    # The file written is the result that was printed, with the settings that were asked for.
    result = load_result(data_dir / "results" / "experiment.json")
    assert format_report(result) in output
    assert result.meta.bootstrap_resamples == 20
    assert result.meta.cohort_sizes == {"S": 60, "L": 60, "H": 60}

    # The last lines say where things are and that the log the run wrote verifies.
    store = SqliteEventStore(data_dir / "trustchain.db")
    events = EXPERIMENT_EVENTS_WITHOUT_MISSES + 2 * result.attribution.misses.numerator
    assert store.count() == result.meta.events_in_log == events
    assert output.splitlines()[-1] == f"Audit chain ok: true ({events} events checked)"
    # Progress is reported on stderr, so stdout can be redirected to a file as a report.
    assert [line[:3] for line in progress.splitlines()] == [f"{step}/8" for step in range(1, 9)]


def test_experiment_refuses_a_log_that_already_holds_events(
    cli_settings: Settings, experiment_run: ExperimentRun, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = experiment_run.data_dir
    store = SqliteEventStore(data_dir / "trustchain.db")
    events, head = store.count(), store.head().hash
    result_file = (data_dir / "results" / "experiment.json").read_bytes()

    assert cli.main(["experiment", "--fast", "--data-dir", str(data_dir)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"already holds {events} events" in captured.err
    assert "--reset" in captured.err
    # Nothing was appended to the log and the earlier result was not replaced.
    assert (store.count(), store.head().hash) == (events, head)
    assert (data_dir / "results" / "experiment.json").read_bytes() == result_file


def test_experiment_reset_starts_from_an_empty_log(
    seeded: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["decide", "--cohort", "H", "--n", "3", "--summary", "--data-dir", str(seeded)])
    database = seeded / "trustchain.db"
    assert SqliteEventStore(database).count() == 7
    out = tmp_path / "elsewhere" / "run.json"
    capsys.readouterr()

    arguments = ["experiment", "--reset", "--bootstrap", "20", "--data-dir", str(seeded)]
    assert cli.main([*arguments, "--out", str(out)]) == 0

    result = load_result(out)
    assert not (seeded / "results").exists()
    # The log holds this run and nothing of what was there before.
    store = SqliteEventStore(database)
    assert store.count() == result.meta.events_in_log
    assert (
        store.count() == EXPERIMENT_EVENTS_WITHOUT_MISSES + 2 * result.attribution.misses.numerator
    )
    assert store.verify().ok
    assert "Audit chain ok: true" in capsys.readouterr().out


def test_experiment_before_seeding_fails_and_leaves_nothing(
    cli_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["experiment", "--reset", "--data-dir", str(tmp_path)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "S.jsonl" in captured.err and "seed" in captured.err
    assert not (tmp_path / "trustchain.db").exists()
    assert not (tmp_path / "results").exists()


def test_experiment_reset_keeps_the_log_when_the_run_cannot_start(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["decide", "H-0001", "--data-dir", str(seeded)])
    (seeded / "cohorts" / "L.jsonl").unlink()

    assert cli.main(["experiment", "--reset", "--data-dir", str(seeded)]) == 1

    # --reset deletes the log only once the run is known to be able to start.
    assert SqliteEventStore(seeded / "trustchain.db").count() == 3


@pytest.mark.parametrize("resamples", ["0", "-10", "many"])
def test_experiment_rejects_a_resample_count_that_is_not_a_positive_number(
    cli_settings: Settings, resamples: str
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["experiment", "--bootstrap", resamples])

    assert exit_info.value.code != 0


@pytest.mark.parametrize(
    "argv", [["experiment", "--bootstap", "50"], ["verify", "--reset"], ["seed", "--fast"]]
)
def test_mistyped_option_is_rejected_not_ignored(cli_settings: Settings, argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)

    assert exit_info.value.code != 0


def test_report_prints_the_stored_result_without_running_anything(
    cli_settings: Settings, experiment_run: ExperimentRun, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = experiment_run.data_dir
    events = SqliteEventStore(data_dir / "trustchain.db").count()

    assert cli.main(["report", "--data-dir", str(data_dir)]) == 0
    by_data_dir = capsys.readouterr().out
    assert cli.main(["report", "--results", str(data_dir / "results" / "experiment.json")]) == 0

    assert capsys.readouterr().out == by_data_dir
    # The report of the stored file is the report the run printed, to the character.
    assert experiment_run.stdout.startswith(by_data_dir.rstrip("\n"))
    assert SqliteEventStore(data_dir / "trustchain.db").count() == events


def test_report_without_a_result_file_fails_with_a_readable_error(
    cli_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["report", "--data-dir", str(tmp_path)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "experiment.json" in captured.err and "'experiment' command" in captured.err


def test_report_of_a_file_that_is_not_a_result_fails_with_a_readable_error(
    cli_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    damaged = tmp_path / "experiment.json"
    damaged.write_text('{"meta": {}}', encoding="utf-8")

    assert cli.main(["report", "--results", str(damaged)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    # One sentence naming the file and the way out, not a page of validation errors.
    assert "experiment.json is not an experiment result" in captured.err
    assert len(captured.err.splitlines()) == 1


def test_wow_pair_searches_the_log_of_the_experiment(
    cli_settings: Settings, experiment_run: ExperimentRun, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = experiment_run.data_dir
    stored = load_result(data_dir / "results" / "experiment.json").wow_pair

    # Exit code 0 whether or not a pair exists: the search ran and reports what it saw.
    assert cli.main(["wow-pair", "--data-dir", str(data_dir)]) == 0

    # Searching the log again gives what the experiment stored in its result.
    assert capsys.readouterr().out.rstrip("\n") == format_wow_pair(stored)


def test_wow_pair_before_learning_fails_with_a_readable_error(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["decide", "--cohort", "H", "--n", "3", "--summary", "--data-dir", str(seeded)])
    capsys.readouterr()

    assert cli.main(["wow-pair", "--data-dir", str(seeded)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "v0" in captured.err


def test_verify_and_replay_accept_the_log_of_an_experiment(
    cli_settings: Settings, experiment_run: ExperimentRun, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = experiment_run.data_dir
    store = SqliteEventStore(data_dir / "trustchain.db")

    assert cli.main(["verify", "--data-dir", str(data_dir)]) == 0
    assert capsys.readouterr().out.splitlines()[:2] == [
        "ok: true",
        f"events checked: {store.count()}",
    ]

    # Every decision replays, including those made with the fitted calibration of v1.
    assert cli.main(["replay", "--all", "--data-dir", str(data_dir)]) == 0
    decisions = store.count(EventType.DECISION_MADE)
    assert decisions == 3 * SEED_SIZE
    assert capsys.readouterr().out.splitlines() == [
        f"replayed: {decisions}",
        f"matched: {decisions}",
        "mismatched: 0",
    ]


def test_demo_seeds_and_runs_a_fast_experiment(
    cli_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Small cohorts keep the gate fast; --full is for the committed results file.
    assert (
        cli.main(
            [
                "demo",
                "--size",
                str(SEED_SIZE),
                "--data-dir",
                str(tmp_path),
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Held-out cohort" in output
    assert (tmp_path / "results" / "experiment.json").is_file()
    assert (tmp_path / "trustchain.db").is_file()
    assert "Demo data is ready" in output


def test_demo_skip_experiment_reuses_an_existing_log(
    experiment_run: ExperimentRun, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["demo", "--skip-experiment", "--data-dir", str(experiment_run.data_dir)]) == 0
    out = capsys.readouterr().out
    assert "ok: true" in out
    assert "Demo data is ready" in out


def test_unknown_command_is_rejected() -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["no-such-command"])

    assert exit_info.value.code != 0


def test_seed_command_writes_cohorts(
    cli_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["seed", "--size", "25", "--data-dir", str(tmp_path)]) == 0
    first_output = capsys.readouterr().out

    printed_hashes = re.findall(r"sha256\s+([0-9a-f]{64})", first_output)
    assert len(printed_hashes) == 3
    for name, printed in zip(("S", "L", "H"), printed_hashes, strict=True):
        content = (tmp_path / "cohorts" / f"{name}.jsonl").read_bytes()
        assert content.count(b"\n") == 25
        # The hash shown is the hash of the file written, not of something else.
        assert printed == hashlib.sha256(content).hexdigest()

    # The acceptance gate: seeding again prints identical statistics and file hashes.
    assert cli.main(["seed", "--size", "25", "--data-dir", str(tmp_path)]) == 0
    assert capsys.readouterr().out == first_output


def test_seed_reports_every_statistic_the_gate_asks_for(
    cli_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["seed", "--size", "25", "--data-dir", str(tmp_path)])
    output = capsys.readouterr().out

    for name in ("S", "L", "H"):
        assert f"Cohort {name} " in output
    # One line of each kind per cohort (the header also mentions the target default rate).
    for label in ("default rate", "source availability", "noise events", "fails rule on truth"):
        assert len(re.findall(rf"^  {label} ", output, flags=re.MULTILINE)) == 3
    for rule_id in ("emi_ratio", "bureau_score", "tenure_months", "loan_to_income"):
        assert rule_id in output


def test_seed_with_a_broken_policy_pack_fails_with_a_readable_error(
    cli_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    broken = cli_settings.model_copy(update={"policy_pack_path": tmp_path / "missing.yaml"})
    monkeypatch.setattr(cli, "get_settings", lambda: broken)

    assert cli.main(["seed", "--size", "25", "--data-dir", str(tmp_path)]) == 1
    assert "missing.yaml" in capsys.readouterr().err
    assert not (tmp_path / "cohorts").exists()


@pytest.mark.parametrize("size", ["0", "-5", "many"])
def test_seed_rejects_a_size_that_is_not_a_positive_number(
    cli_settings: Settings, size: str
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["seed", "--size", size])

    assert exit_info.value.code != 0


def test_decide_prints_the_trace_of_one_application(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["decide", "H-0003", "--data-dir", str(seeded)]) == 0

    # The whole of stdout is one trace that passes the schema.
    trace = DecisionTrace.model_validate_json(capsys.readouterr().out)
    assert (trace.application_id, trace.params_version) == ("H-0003", "v0")
    assert {claim.application_id for claim in trace.stages.evidence} == {"H-0003"}


def test_decide_cohort_prints_one_trace_per_line(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["decide", "--cohort", "H", "--n", "4", "--data-dir", str(seeded)]) == 0

    traces = [
        DecisionTrace.model_validate_json(line) for line in capsys.readouterr().out.splitlines()
    ]
    assert [trace.application_id for trace in traces] == ["H-0001", "H-0002", "H-0003", "H-0004"]


def test_decide_summary_counts_are_computed_from_the_decisions(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = ["decide", "--cohort", "L", "--data-dir", str(seeded)]
    assert cli.main(arguments) == 0
    traces = [
        DecisionTrace.model_validate_json(line) for line in capsys.readouterr().out.splitlines()
    ]

    assert cli.main([*arguments, "--summary"]) == 0
    summary = capsys.readouterr().out

    # One table row per decision, showing that decision's own label.
    for trace in traces:
        row = re.search(rf"^{trace.application_id}\s+(\w+)", summary, flags=re.MULTILINE)
        assert row is not None
        assert row.group(1) == trace.stages.decision.label.value
    # The counts printed under the table are the counts of those labels.
    assert f"Label counts ({SEED_SIZE} decisions, params v0):" in summary
    printed = {
        label: int(count)
        for label, count in re.findall(r"^  (\w+)\s+(\d+)\s+[\d.]+%$", summary, flags=re.MULTILINE)
    }
    labels = [trace.stages.decision.label.value for trace in traces]
    assert printed == {
        label: labels.count(label) for label in ("APPROVE", "REFER_TO_HUMAN", "REJECT")
    }


def test_decide_before_seeding_fails_with_a_readable_error(
    cli_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["decide", "H-0001", "--data-dir", str(tmp_path)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "H.jsonl" in captured.err
    assert "seed" in captured.err
    # A failed command leaves no empty audit log behind.
    assert not (tmp_path / "trustchain.db").exists()


def test_decide_stores_each_decision_once(seeded: Path, capsys: pytest.CaptureFixture[str]) -> None:
    arguments = ["decide", "--cohort", "H", "--n", "5", "--data-dir", str(seeded)]
    assert cli.main(arguments) == 0
    first = capsys.readouterr().out
    store = SqliteEventStore(seeded / "trustchain.db")
    # Version 0, then an application and a decision for each of the five applicants.
    assert store.count() == 11
    assert store.count(EventType.PARAMS_UPDATED) == 1

    assert cli.main(arguments) == 0

    # The second run reads the stored decisions: same output, nothing appended.
    assert capsys.readouterr().out == first
    assert store.count() == 11
    printed = [DecisionTrace.model_validate_json(line) for line in first.splitlines()]
    assert [trace.integrity.seq for trace in printed] == [3, 5, 7, 9, 11]


def test_db_option_places_the_audit_log(seeded: Path, tmp_path: Path) -> None:
    database = tmp_path / "elsewhere" / "log.db"

    assert cli.main(["decide", "H-0001", "--data-dir", str(seeded), "--db", str(database)]) == 0

    assert SqliteEventStore(database).count(EventType.DECISION_MADE) == 1
    assert not (seeded / "trustchain.db").exists()


def test_verify_reports_an_intact_chain(seeded: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["decide", "--cohort", "H", "--n", "5", "--summary", "--data-dir", str(seeded)])
    capsys.readouterr()

    assert cli.main(["verify", "--data-dir", str(seeded)]) == 0

    head = SqliteEventStore(seeded / "trustchain.db").head()
    assert capsys.readouterr().out.splitlines() == [
        "ok: true",
        "events checked: 11",
        f"head hash: {head.hash}",
    ]


def test_verify_expect_matches_and_rejects_a_wrong_anchor(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["decide", "--cohort", "H", "--n", "3", "--summary", "--data-dir", str(seeded)])
    capsys.readouterr()
    head = SqliteEventStore(seeded / "trustchain.db").head()
    assert head is not None

    assert cli.main(["verify", "--data-dir", str(seeded), "--expect", head.hash]) == 0
    assert "expect: matched" in capsys.readouterr().out

    assert cli.main(["verify", "--data-dir", str(seeded), "--expect", "0" * 64]) == 1
    err = capsys.readouterr().err
    assert "does not match --expect" in err
    assert head.hash in err


def test_verify_names_the_first_broken_event_and_fails(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["decide", "--cohort", "H", "--n", "5", "--summary", "--data-dir", str(seeded)])
    capsys.readouterr()
    store = SqliteEventStore(seeded / "trustchain.db")
    tamper_payload(store, 4, store.get(4).payload | {"note": "edited afterwards"})

    # A non-zero exit code, so a script or CI job cannot miss a broken chain.
    assert cli.main(["verify", "--data-dir", str(seeded)]) == 1

    assert capsys.readouterr().out.splitlines() == [
        "ok: false",
        "events checked: 4",
        "first broken seq: 4",
        "reason: HASH_MISMATCH",
        f"last good hash: {store.get(3).hash}",
    ]


@pytest.mark.parametrize("command", [["verify"], ["replay", "--all"]])
def test_reading_commands_do_not_create_an_audit_log(
    cli_settings: Settings,
    command: list[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Reporting "ok: true, 0 events" for a path that never held a log would mislead.
    assert cli.main([*command, "--data-dir", str(tmp_path)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "No audit log" in captured.err
    assert not (tmp_path / "trustchain.db").exists()


def test_replay_of_one_stored_decision(seeded: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["decide", "H-0002", "--data-dir", str(seeded)])
    trace = DecisionTrace.model_validate_json(capsys.readouterr().out)

    assert cli.main(["replay", trace.trace_id, "--data-dir", str(seeded)]) == 0

    assert capsys.readouterr().out.splitlines() == [
        f"trace: {trace.trace_id} (params v0)",
        "match: true",
        f"stored hash:   {trace.decision_hash}",
        f"replayed hash: {trace.decision_hash}",
    ]


def test_replay_all_counts_what_it_replayed(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["decide", "--cohort", "L", "--n", "6", "--summary", "--data-dir", str(seeded)])
    capsys.readouterr()

    assert cli.main(["replay", "--all", "--data-dir", str(seeded)]) == 0

    assert capsys.readouterr().out.splitlines() == ["replayed: 6", "matched: 6", "mismatched: 0"]


def test_replay_shows_what_differs_and_fails(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["decide", "H-0002", "--data-dir", str(seeded)])
    trace = DecisionTrace.model_validate_json(capsys.readouterr().out)
    store = SqliteEventStore(seeded / "trustchain.db")
    # Events: params (1), application (2), decision (3). Raise the stored probability.
    payload = store.get(3).payload
    stored_p = payload["stages"]["risk"]["p_raw"]
    forged_p = round(1 - stored_p, 6)
    payload["stages"]["risk"]["p_raw"] = forged_p
    tamper_payload(store, 3, payload)

    assert cli.main(["replay", trace.trace_id, "--data-dir", str(seeded)]) == 1

    output = capsys.readouterr().out
    assert "match: false" in output
    assert f"differs at risk.p_raw: stored {forged_p}, replayed {stored_p}" in output


def test_replay_of_an_unknown_trace_fails_with_a_readable_error(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["decide", "H-0002", "--data-dir", str(seeded)])
    capsys.readouterr()

    assert cli.main(["replay", "trc_0000000000000000", "--data-dir", str(seeded)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "No decision 'trc_0000000000000000'" in captured.err


@pytest.mark.parametrize("arguments", [[], ["trc_0000000000000000", "--all"]])
def test_replay_needs_exactly_one_target(cli_settings: Settings, arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["replay", *arguments])

    assert exit_info.value.code != 0


def test_decide_unknown_application_fails_with_a_readable_error(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["decide", "H-9999", "--data-dir", str(seeded)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "No application 'H-9999'" in captured.err


@pytest.mark.parametrize("arguments", [[], ["H-0001", "--cohort", "H"], ["--cohort", "Q"]])
def test_decide_needs_exactly_one_valid_target(
    cli_settings: Settings, arguments: list[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["decide", *arguments])

    assert exit_info.value.code != 0
