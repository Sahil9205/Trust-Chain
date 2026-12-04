import hashlib
import re
from pathlib import Path

import pytest

from app import cli
from app.config import Settings

# `seed`, `experiment` and `demo` are forwarded by the task runner; `decide` takes an argument.
NOT_BUILT_YET = [["experiment"], ["demo"], ["decide", "H-0001"]]


@pytest.fixture
def cli_settings(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Make the CLI use default settings instead of a developer's `.env`."""
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    return settings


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
