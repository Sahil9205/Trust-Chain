import hashlib
import re
from pathlib import Path

import pytest

from app import cli
from app.audit.store import SqliteEventStore, tamper_payload
from app.config import Settings
from app.models.events import EventType
from app.models.trace import DecisionTrace

NOT_BUILT_YET = [["experiment"], ["demo"]]

SEED_SIZE = 60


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


@pytest.mark.parametrize("argv", NOT_BUILT_YET)
def test_command_that_is_not_built_yet_fails_loudly(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    # A stub that returned 0 would let `make experiment` look successful while doing nothing.
    assert cli.main(argv) != 0
    assert "not implemented until Phase" in capsys.readouterr().err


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
