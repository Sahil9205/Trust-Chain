"""Command-line entry point: `python -m app.cli <command>`.

`seed` and `decide` are implemented. The other commands are registered now, so the task
runner and the documentation stay stable, and each is filled in by the phase that builds it.
"""

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from app import __version__
from app.config import REPO_ROOT, get_settings
from app.domain.base import PolicyPackError
from app.domain.loan import LoanDomainPack
from app.models.trace import DecisionLabel, DecisionTrace
from app.services.bootstrap import bootstrap_v0
from app.services.decisions import (
    ApplicationNotFoundError,
    decide,
    find_engine_input,
    load_engine_inputs,
)
from app.sim.cohorts import COHORTS, CohortSpec, CohortSummary, build_cohort, save_cohort, summarize
from app.sim.generator import SimConfig, solve_b0

# command -> phase that implements it
PENDING_COMMANDS: dict[str, int] = {"experiment": 4, "demo": 8}

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_NOT_IMPLEMENTED = 2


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
        help="decide one application (prints its trace) or a cohort, under parameter version v0",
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
    decide_parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="directory holding cohorts/ (default: the DATA_DIR setting)",
    )

    for name, phase in PENDING_COMMANDS.items():
        subparsers.add_parser(name, help=f"not implemented until Phase {phase}")
    return parser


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


def run_decide(
    application_id: str | None,
    cohort: str | None,
    limit: int | None,
    summary: bool,
    data_dir: Path | None,
) -> int:
    settings = get_settings()
    if data_dir is not None:
        settings = settings.model_copy(update={"data_dir": data_dir})
    try:
        # Until the event store exists (Phase 3), v0 is rebuilt from cohort S on each run.
        params = bootstrap_v0(settings)
        if application_id is not None:
            item = find_engine_input(settings.cohorts_dir, application_id)
            print(decide(item.application, item.claims, params).model_dump_json(indent=2))
            return EXIT_OK

        assert cohort is not None  # argparse requires an application id or --cohort
        inputs = load_engine_inputs(settings.cohorts_dir, cohort)[:limit]
        traces = [decide(item.application, item.claims, params) for item in inputs]
    except (PolicyPackError, FileNotFoundError, ApplicationNotFoundError) as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED

    if summary:
        print(_format_decisions(traces))
    else:
        for trace in traces:
            print(trace.model_dump_json())
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    args, _extra = build_parser().parse_known_args(argv)
    if args.command == "seed":
        return run_seed(args.size, args.data_dir)
    if args.command == "decide":
        return run_decide(args.application_id, args.cohort, args.n, args.summary, args.data_dir)

    phase = PENDING_COMMANDS[args.command]
    print(f"'{args.command}' is not implemented until Phase {phase}.", file=sys.stderr)
    return EXIT_NOT_IMPLEMENTED


if __name__ == "__main__":
    raise SystemExit(main())
