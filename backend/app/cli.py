"""Command-line entry point: `python -m app.cli <command>`.

`seed` is implemented. The other commands are registered now, so the task runner and the
documentation stay stable, and each is filled in by the phase that builds it.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from app import __version__
from app.config import REPO_ROOT, get_settings
from app.domain.base import PolicyPackError
from app.domain.loan import LoanDomainPack
from app.sim.cohorts import COHORTS, CohortSpec, CohortSummary, build_cohort, save_cohort, summarize
from app.sim.generator import SimConfig, solve_b0

# command -> phase that implements it
PENDING_COMMANDS: dict[str, int] = {"decide": 2, "experiment": 4, "demo": 8}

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


def main(argv: Sequence[str] | None = None) -> int:
    args, _extra = build_parser().parse_known_args(argv)
    if args.command == "seed":
        return run_seed(args.size, args.data_dir)

    phase = PENDING_COMMANDS[args.command]
    print(f"'{args.command}' is not implemented until Phase {phase}.", file=sys.stderr)
    return EXIT_NOT_IMPLEMENTED


if __name__ == "__main__":
    raise SystemExit(main())
