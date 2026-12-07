"""Command-line entry point: `python -m app.cli <command>`.

`seed`, `decide`, `verify`, `replay`, `experiment`, `report`, `wow-pair`,
`export-contract` and `demo` are implemented.
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from app import __version__
from app.audit.store import SqliteEventStore, StoreError
from app.config import REPO_ROOT, Settings, get_settings
from app.domain.base import PolicyPackError
from app.domain.loan import LoanDomainPack
from app.models.events import EventType
from app.models.trace import DecisionLabel, DecisionTrace, ReplayResult
from app.report import format_report, format_wow_pair
from app.services.bootstrap import ensure_v0
from app.services.contract import export_contract
from app.services.decisions import (
    ApplicationConflictError,
    ApplicationNotFoundError,
    EngineInput,
    find_engine_input,
    load_engine_inputs,
    replay,
    run_decision,
    submit_application,
)
from app.services.experiment import (
    BOOTSTRAP_RESAMPLES,
    FAST_BOOTSTRAP_RESAMPLES,
    RESULT_FILE_NAME,
    ExperimentConfig,
    LogNotEmptyError,
    load_result,
    run_experiment,
    write_result,
)
from app.services.wow_pair import wow_pair_for_log
from app.sim.cohorts import COHORTS, CohortSpec, CohortSummary, build_cohort, save_cohort, summarize
from app.sim.generator import SimConfig, solve_b0

DATABASE_FILE_NAME = "trustchain.db"
RESULTS_DIR_NAME = "results"
# SQLite keeps these next to a database in WAL mode.
DATABASE_SIDE_FILES = ("-wal", "-shm")

EXIT_OK = 0
EXIT_FAILED = 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="TrustChain AI tasks")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    seed = subparsers.add_parser(
        "seed", help="generate the synthetic cohorts S, L and H and print their statistics"
    )
    seed.add_argument(
        "--size",
        type=_positive_int,
        default=None,
        help="applicants per cohort, for a quick run (default: 800 / 300 / 300)",
    )
    seed.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="directory to write cohorts/ into (default: the DATA_DIR setting)",
    )

    decide_parser = subparsers.add_parser(
        "decide",
        help=(
            "decide one application (prints its trace) or a cohort under the active "
            "parameter version, and store the result in the audit log"
        ),
    )
    target = decide_parser.add_mutually_exclusive_group(required=True)
    target.add_argument("application_id", nargs="?", help="for example H-0001")
    target.add_argument("--cohort", choices=sorted(COHORTS), help="decide a whole cohort")
    decide_parser.add_argument(
        "--n", type=_positive_int, default=None, help="with --cohort: only the first N applicants"
    )
    decide_parser.add_argument(
        "--summary",
        action="store_true",
        help="with --cohort: print a table and label counts instead of one trace per line",
    )
    _add_location_arguments(decide_parser)

    verify_parser = subparsers.add_parser(
        "verify", help="check the hash chain of the audit log from the first event to the last"
    )
    verify_parser.add_argument(
        "--expect",
        metavar="HASH",
        default=None,
        help=(
            "fail if the current head hash differs from this value (an external anchor; "
            "catches a full consistent rewrite that plain verify cannot see)"
        ),
    )
    _add_location_arguments(verify_parser)

    replay_parser = subparsers.add_parser(
        "replay",
        help="recompute a stored decision from its recorded inputs and compare with the log",
    )
    replay_target = replay_parser.add_mutually_exclusive_group(required=True)
    replay_target.add_argument("trace_id", nargs="?", help="for example trc_2945e6beb719f9ce")
    replay_target.add_argument("--all", action="store_true", help="replay every stored decision")
    _add_location_arguments(replay_parser)

    experiment = subparsers.add_parser(
        "experiment",
        help=(
            "run the learning experiment from an empty audit log: decide cohort L, learn "
            "from its outcomes, measure on held-out cohort H, write the result file"
        ),
    )
    experiment.add_argument(
        "--fast",
        action="store_true",
        help=(
            f"{FAST_BOOTSTRAP_RESAMPLES} bootstrap resamples instead of {BOOTSTRAP_RESAMPLES}, "
            "for development"
        ),
    )
    experiment.add_argument(
        "--bootstrap",
        type=_positive_int,
        default=None,
        help="number of bootstrap resamples (overrides --fast)",
    )
    experiment.add_argument(
        "--reset",
        action="store_true",
        help="delete the existing audit log first; without it a log that holds events is refused",
    )
    experiment.add_argument("--out", type=Path, default=None, help=_RESULT_FILE_HELP)
    _add_location_arguments(experiment)

    report = subparsers.add_parser(
        "report", help="print the summary of an experiment result file without running anything"
    )
    report.add_argument("--results", type=Path, default=None, help=_RESULT_FILE_HELP)
    report.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help=f"read the result file from {RESULTS_DIR_NAME}/ inside this directory",
    )

    wow_pair = subparsers.add_parser(
        "wow-pair",
        help=(
            "search the held-out decisions in the audit log for the illustration pair and "
            "print which criteria the best candidate meets"
        ),
    )
    _add_location_arguments(wow_pair)

    export = subparsers.add_parser(
        "export-contract",
        help=(
            "write docs/openapi.json and docs/fixtures/*.json from a seeded demo database, "
            "and copy the fixtures into frontend/lib/fixtures/"
        ),
    )
    export.add_argument(
        "--docs-dir",
        type=Path,
        default=None,
        help="directory for openapi.json and fixtures/ (default: <repo>/docs)",
    )
    export.add_argument(
        "--frontend-fixtures",
        type=Path,
        default=None,
        help="copy fixtures here (default: <repo>/frontend/lib/fixtures)",
    )

    demo = subparsers.add_parser(
        "demo",
        help=(
            "prepare the demo database: seed cohorts if missing, run the experiment on a "
            "fresh audit log, print the report and the chain head hash"
        ),
    )
    demo.add_argument(
        "--full",
        action="store_true",
        help=(
            f"{BOOTSTRAP_RESAMPLES} bootstrap resamples (default is --fast with "
            f"{FAST_BOOTSTRAP_RESAMPLES}). Point estimates match; intervals are tighter."
        ),
    )
    demo.add_argument(
        "--size",
        type=_positive_int,
        default=None,
        help="applicants per cohort when seeding (default: 800 / 300 / 300)",
    )
    demo.add_argument(
        "--skip-experiment",
        action="store_true",
        help="reuse an existing audit log and results file; only verify the chain",
    )
    _add_location_arguments(demo)
    return parser


_RESULT_FILE_HELP = (
    f"result file (default: {RESULT_FILE_NAME} in the RESULTS_DIR setting, or in "
    f"{RESULTS_DIR_NAME}/ inside --data-dir when that is given)"
)


def _add_location_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="directory holding cohorts/ and the database (default: the DATA_DIR setting)",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help=(
            "audit log database file (default: the DB_PATH setting, or "
            f"{DATABASE_FILE_NAME} inside --data-dir when that is given)"
        ),
    )


def _positive_int(text: str) -> int:
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be a positive whole number")
    return value


def _percent(share: float) -> str:
    return f"{share:.1%}"


def _display_path(path: Path) -> str:
    """Relative to the repository when inside it, so output does not depend on the machine."""
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def _format_cohort(
    spec: CohortSpec, summary: CohortSummary, domain: LoanDomainPack, path: Path, sha256: str
) -> str:
    severity = {rule.id: rule.severity.value for rule in domain.policy.rules}
    availability = "  ".join(
        f"{source.value} {_percent(share)}" for source, share in summary.availability.items()
    )
    noise = "  ".join(f"{name} {_percent(share)}" for name, share in summary.noise_events.items())
    rules = "  ".join(
        f"{rule_id} {_percent(share)} ({severity[rule_id]})"
        for rule_id, share in summary.rule_failures.items()
    )
    return "\n".join(
        [
            f"Cohort {spec.name} ({spec.purpose}): {summary.size} applicants, seed {spec.seed}",
            f"  default rate           {_percent(summary.default_rate)}",
            f"  source availability    {availability}",
            f"  noise events           {noise}",
            f"  fails rule on truth    {rules}",
            f"  fails any HARD rule    {_percent(summary.any_hard_rule_failure)}",
            f"  file                   {_display_path(path)}",
            f"  sha256                 {sha256}",
        ]
    )


def run_seed(size: int | None, data_dir: Path | None) -> int:
    settings = get_settings()
    try:
        domain = LoanDomainPack.from_file(settings.policy_pack_path)
    except PolicyPackError as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED

    config = SimConfig()
    cohorts_dir = (data_dir / "cohorts") if data_dir is not None else settings.cohorts_dir
    print(
        f"Policy pack {domain.policy.pack_id}. Default-model intercept b0 = {solve_b0(config)} "
        f"(solved for an expected default rate of {_percent(config.target_default_rate)})."
    )
    for spec in COHORTS.values():
        records = build_cohort(spec, config, size)
        path = cohorts_dir / f"{spec.name}.jsonl"
        sha256 = save_cohort(records, path)
        print()
        print(_format_cohort(spec, summarize(records, domain), domain, path, sha256))
    return EXIT_OK


def _format_decisions(traces: Sequence[DecisionTrace]) -> str:
    """A table with one row per decision, then how often each label occurs."""
    header = ("application", "label", "p_cal", "confidence", "conflicts", "missing")
    rows = [header]
    for trace in traces:
        stages = trace.stages
        p_cal = stages.calibration.p_cal
        conflicts = [
            conflict.attribute.value + (" (ambiguous)" if conflict.ambiguous else "")
            for conflict in stages.conflicts
        ]
        rows.append(
            (
                trace.application_id,
                stages.decision.label.value,
                "n/a" if p_cal is None else f"{p_cal:.3f}",
                f"{stages.evidence_confidence.score:.3f}",
                ", ".join(conflicts) or "-",
                ", ".join(item.id for item in stages.missing) or "-",
            )
        )
    widths = [max(len(row[column]) for row in rows) for column in range(len(header))]
    lines = [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]

    counts = Counter(trace.stages.decision.label for trace in traces)
    versions = ", ".join(sorted({trace.params_version for trace in traces}))
    lines.append("")
    lines.append(f"Label counts ({len(traces)} decisions, params {versions}):")
    lines.extend(
        f"  {label.value:<15}{counts[label]:>5}  {_percent(counts[label] / len(traces))}"
        for label in DecisionLabel
    )
    return "\n".join(lines)


def _settings_for(data_dir: Path | None, db: Path | None) -> Settings:
    """Settings with the command-line locations applied. With only `--data-dir`, the
    database and the results go inside that directory, so one flag moves everything."""
    settings = get_settings()
    if data_dir is not None:
        settings = settings.model_copy(
            update={
                "data_dir": data_dir,
                "db_path": data_dir / DATABASE_FILE_NAME,
                "results_dir": data_dir / RESULTS_DIR_NAME,
            }
        )
    if db is not None:
        settings = settings.model_copy(update={"db_path": db})
    return settings


def _existing_store(settings: Settings) -> SqliteEventStore:
    """The audit log, for commands that only read it. Opening a path that does not exist
    would create an empty database and then report on that, which would mislead."""
    if not settings.db_path.exists():
        raise FileNotFoundError(
            f"No audit log at {_display_path(settings.db_path)}. "
            "Decide an application first (the 'decide' command)."
        )
    return SqliteEventStore(settings.db_path)


def _decide_and_store(store: SqliteEventStore, item: EngineInput) -> DecisionTrace:
    submit_application(store, item.application, item.claims)
    return run_decision(store, item.application.application_id)


def run_decide(
    application_id: str | None,
    cohort: str | None,
    limit: int | None,
    summary: bool,
    data_dir: Path | None,
    db: Path | None,
) -> int:
    settings = _settings_for(data_dir, db)
    try:
        if application_id is not None:
            inputs = [find_engine_input(settings.cohorts_dir, application_id)]
        else:
            assert cohort is not None  # argparse requires an application id or --cohort
            inputs = load_engine_inputs(settings.cohorts_dir, cohort)[:limit]
        store = SqliteEventStore(settings.db_path)
        # Version 0 is trained and stored the first time; later runs read it from the log.
        ensure_v0(store, settings)
        traces = [_decide_and_store(store, item) for item in inputs]
    except (
        PolicyPackError,
        FileNotFoundError,
        ApplicationNotFoundError,
        ApplicationConflictError,
        StoreError,
    ) as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED

    if application_id is not None:
        print(traces[0].model_dump_json(indent=2))
    elif summary:
        print(_format_decisions(traces))
    else:
        for trace in traces:
            print(trace.model_dump_json())
    return EXIT_OK


def run_verify(data_dir: Path | None, db: Path | None, expect: str | None = None) -> int:
    settings = _settings_for(data_dir, db)
    try:
        result = _existing_store(settings).verify()
    except (FileNotFoundError, StoreError) as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED

    lines = [f"ok: {str(result.ok).lower()}", f"events checked: {result.checked}"]
    if result.ok:
        lines.append(f"head hash: {result.last_good_hash}")
    else:
        assert result.reason is not None
        lines.append(f"first broken seq: {result.first_broken_seq}")
        lines.append(f"reason: {result.reason.value}")
        lines.append(f"last good hash: {result.last_good_hash}")
    print("\n".join(lines))
    if not result.ok:
        return EXIT_FAILED
    if expect is not None and result.last_good_hash != expect:
        print(
            f"head hash does not match --expect:\n"
            f"  expected: {expect}\n"
            f"  actual:   {result.last_good_hash}",
            file=sys.stderr,
        )
        return EXIT_FAILED
    if expect is not None:
        print("expect: matched")
    return EXIT_OK


def _format_replay(result: ReplayResult) -> str:
    lines = [
        f"trace: {result.trace_id} (params {result.params_version})",
        f"match: {str(result.match).lower()}",
        f"stored hash:   {result.stored_hash}",
        f"replayed hash: {result.replayed_hash}",
    ]
    lines.extend(
        f"  differs at {item.path}: stored {json.dumps(item.stored)}, "
        f"replayed {json.dumps(item.replayed)}"
        for item in result.diff
    )
    return "\n".join(lines)


def run_replay(trace_id: str | None, data_dir: Path | None, db: Path | None) -> int:
    settings = _settings_for(data_dir, db)
    try:
        store = _existing_store(settings)
        if trace_id is not None:
            result = replay(store, trace_id)
            print(_format_replay(result))
            return EXIT_OK if result.match else EXIT_FAILED

        # --all: every stored decision, oldest first.
        results = [
            replay(store, event.payload["trace_id"])
            for event in store.iter_events(EventType.DECISION_MADE)
        ]
    except (FileNotFoundError, StoreError, LookupError) as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED

    mismatches = [result for result in results if not result.match]
    for result in mismatches:
        print(_format_replay(result))
    print(f"replayed: {len(results)}")
    print(f"matched: {len(results) - len(mismatches)}")
    print(f"mismatched: {len(mismatches)}")
    return EXIT_OK if not mismatches else EXIT_FAILED


def _delete_database(path: Path) -> None:
    """Remove an audit log and the files SQLite keeps beside it."""
    for file in (path, *(path.with_name(path.name + suffix) for suffix in DATABASE_SIDE_FILES)):
        file.unlink(missing_ok=True)


def _progress(message: str) -> None:
    """Progress goes to stderr, so stdout holds the report and nothing else."""
    print(message, file=sys.stderr, flush=True)


def run_experiment_command(
    fast: bool,
    bootstrap: int | None,
    reset: bool,
    out: Path | None,
    data_dir: Path | None,
    db: Path | None,
) -> int:
    settings = _settings_for(data_dir, db)
    out = out or settings.results_dir / RESULT_FILE_NAME
    resamples = bootstrap or (FAST_BOOTSTRAP_RESAMPLES if fast else BOOTSTRAP_RESAMPLES)
    try:
        # Checked before the database is touched: a run that cannot start leaves nothing.
        missing = [
            _display_path(path)
            for path in (settings.cohorts_dir / f"{name}.jsonl" for name in COHORTS)
            if not path.exists()
        ]
        if missing:
            raise FileNotFoundError(
                f"Cohort files not found: {', '.join(missing)}. Run the 'seed' command first."
            )
        if reset:
            _delete_database(settings.db_path)
        elif settings.db_path.exists() and (events := SqliteEventStore(settings.db_path).count()):
            raise FileExistsError(
                f"The audit log at {_display_path(settings.db_path)} already holds {events} "
                "events. The experiment starts from an empty log: pass --reset to delete "
                "this one, or --db to write to another file."
            )
        store = SqliteEventStore(settings.db_path)
        result = run_experiment(
            store, settings, ExperimentConfig(bootstrap_resamples=resamples), _progress
        )
        write_result(result, out)
        verification = store.verify()
    except (
        PolicyPackError,
        FileNotFoundError,
        FileExistsError,
        StoreError,
        LookupError,
        LogNotEmptyError,
    ) as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED

    print(format_report(result))
    print()
    print(f"Result file: {_display_path(out)}")
    print(f"Audit log: {_display_path(settings.db_path)}")
    print(f"Audit chain ok: {str(verification.ok).lower()} ({verification.checked} events checked)")
    return EXIT_OK if verification.ok else EXIT_FAILED


def run_report(results: Path | None, data_dir: Path | None) -> int:
    path = results or _settings_for(data_dir, None).results_dir / RESULT_FILE_NAME
    try:
        result = load_result(path)
    except (FileNotFoundError, ValueError) as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED
    print(format_report(result))
    return EXIT_OK


def run_wow_pair(data_dir: Path | None, db: Path | None) -> int:
    settings = _settings_for(data_dir, db)
    try:
        search = wow_pair_for_log(_existing_store(settings), settings.cohorts_dir)
    except (FileNotFoundError, StoreError, LookupError, ValueError) as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED
    # Not finding a pair is a result, not a failure: the search ran and says what it saw.
    print(format_wow_pair(search))
    return EXIT_OK


def run_demo(
    full: bool,
    size: int | None,
    skip_experiment: bool,
    data_dir: Path | None,
    db: Path | None,
) -> int:
    """Seed if needed, run the experiment on a fresh log, print the report and head hash.

    `python scripts/tasks.py demo` calls this, then starts the API and the UI.
    """
    settings = _settings_for(data_dir, db)
    missing = [
        settings.cohorts_dir / f"{name}.jsonl"
        for name in COHORTS
        if not (settings.cohorts_dir / f"{name}.jsonl").exists()
    ]
    if missing:
        _progress(f"Seeding cohorts ({len(missing)} file(s) missing)...")
        code = run_seed(size, data_dir)
        if code != EXIT_OK:
            return code

    if skip_experiment:
        result_path = settings.results_dir / RESULT_FILE_NAME
        if not settings.db_path.exists() or not result_path.exists():
            print(
                "Nothing to reuse: need both the audit log and "
                f"{_display_path(result_path)}. Omit --skip-experiment to build them.",
                file=sys.stderr,
            )
            return EXIT_FAILED
        code = run_verify(data_dir, db, expect=None)
        if code != EXIT_OK:
            return code
        print()
        print(f"Result file: {_display_path(result_path)}")
        print(f"Audit log: {_display_path(settings.db_path)}")
        print("Demo data is ready. Start the UI with: python scripts/tasks.py demo")
        return EXIT_OK

    use_fast = not full
    _progress(
        f"Running experiment ({'fast' if use_fast else 'full'} bootstrap) on a fresh audit log..."
    )
    code = run_experiment_command(
        fast=use_fast,
        bootstrap=None,
        reset=True,
        out=None,
        data_dir=data_dir,
        db=db,
    )
    if code != EXIT_OK:
        return code
    print()
    print("Demo data is ready. Start the UI with: python scripts/tasks.py demo")
    print("(Or open http://localhost:3000 if the task runner already started the servers.)")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    if extra:
        # A mistyped option must not be dropped silently: `experiment --bootstap 50`
        # would otherwise run with the default and look as if it had obeyed.
        parser.error(f"unrecognized arguments: {' '.join(extra)}")
    if args.command == "seed":
        return run_seed(args.size, args.data_dir)
    if args.command == "decide":
        return run_decide(
            args.application_id, args.cohort, args.n, args.summary, args.data_dir, args.db
        )
    if args.command == "verify":
        return run_verify(args.data_dir, args.db, args.expect)
    if args.command == "replay":
        return run_replay(args.trace_id, args.data_dir, args.db)
    if args.command == "experiment":
        return run_experiment_command(
            args.fast, args.bootstrap, args.reset, args.out, args.data_dir, args.db
        )
    if args.command == "report":
        return run_report(args.results, args.data_dir)
    if args.command == "wow-pair":
        return run_wow_pair(args.data_dir, args.db)
    if args.command == "export-contract":
        return run_export_contract(args.docs_dir, args.frontend_fixtures)
    if args.command == "demo":
        return run_demo(args.full, args.size, args.skip_experiment, args.data_dir, args.db)
    parser.error(f"unhandled command: {args.command}")
    return EXIT_FAILED


def run_export_contract(docs_dir: Path | None, frontend_fixtures: Path | None) -> int:
    try:
        written = export_contract(docs_dir=docs_dir, frontend_fixtures_dir=frontend_fixtures)
    except (OSError, StoreError, ValueError, PolicyPackError) as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED
    openapi = written.get("openapi")
    fixtures = [
        path for key, path in written.items() if not key.startswith("frontend") and key != "openapi"
    ]
    print(f"Wrote {openapi}")
    print(f"Wrote {len(fixtures)} fixtures under {(docs_dir or REPO_ROOT / 'docs') / 'fixtures'}")
    frontend = frontend_fixtures or REPO_ROOT / "frontend" / "lib" / "fixtures"
    print(f"Copied fixtures to {frontend}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
