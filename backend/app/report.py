"""Plain-text summary of an experiment result, as the command line prints it.

Every number shown is read from the result; nothing is computed or rounded into a
different statement here. A rate that does not exist (nothing in its denominator) is
shown as "n/a", never as zero.
"""

from collections.abc import Sequence

from app.learning.metrics import BootstrapEstimate, Rate
from app.services.experiment import BASELINE, ExperimentResult
from app.services.wow_pair import WowCandidate, WowCase, WowPairSearch

NOT_AVAILABLE = "n/a"


def format_report(result: ExperimentResult) -> str:
    sections = [
        _header(result),
        _held_out_metrics(result),
        _differences(result),
        _parameters(result),
        _learning_curve(result),
        _attribution(result),
        _diagnostics(result),
        format_wow_pair(result.wow_pair),
        f"Caveat: {result.meta.caveat}",
    ]
    return "\n\n".join(sections)


def format_wow_pair(search: WowPairSearch) -> str:
    lines = [
        f"Illustration pair on the held-out cohort ({search.old_version} against "
        f"{search.new_version}; similar means a distance of at most {search.max_distance:.2f})",
        f"  approved by {search.old_version} and defaulted: {search.approved_and_defaulted}; "
        f"of those, evidence failures: {search.attributed_to_evidence}; "
        f"defaulted and held back by {search.new_version}: {search.defaulted_and_caught}",
    ]
    if search.pair is not None:
        lines.append("  Found a pair that meets every criterion:")
        lines.extend(_candidate(search.pair))
    else:
        lines.append(f"  No pair found. {search.reason}")
        if search.best_candidate is not None:
            lines.append("  Closest candidate:")
            lines.extend(_candidate(search.best_candidate))
    return "\n".join(lines)


# --- Sections ------------------------------------------------------------------------


def _header(result: ExperimentResult) -> str:
    meta = result.meta
    commit = NOT_AVAILABLE if meta.code_commit is None else meta.code_commit[:7]
    if meta.code_dirty:
        commit += " plus uncommitted changes"
    cohorts = ", ".join(
        f"{name} {info.size} ({info.purpose}, {_percent(info.default_rate)} defaulted)"
        for name, info in result.cohorts.items()
    )
    seeds = ", ".join(f"{name} {seed}" for name, seed in meta.cohort_seeds.items())
    return "\n".join(
        [
            "TrustChain AI experiment (synthetic data; see the caveat at the end)",
            f"  generated {meta.generated_at.isoformat(timespec='seconds')} "
            f"in {meta.duration_seconds:.1f} s, code {commit}, "
            f"{meta.events_in_log} events in the audit log",
            f"  cohorts: {cohorts}",
            f"  seeds: cohorts {seeds}; audit {meta.audit_seed} "
            f"({_percent(meta.audit_share)} of the learning cohort); "
            f"bootstrap {meta.bootstrap_seed} ({meta.bootstrap_resamples} resamples)",
        ]
    )


def _held_out_metrics(result: ExperimentResult) -> str:
    rows = [
        (
            "variant",
            "n",
            "ECE",
            "adaptive ECE",
            "Brier",
            "log loss",
            "AUC",
            "approve",
            "refer",
            "reject",
            "bad approvals",
            "good rejections",
        )
    ]
    for name, metrics in result.h_metrics.items():
        rates = metrics.rates
        rows.append(
            (
                name,
                str(metrics.n),
                f"{metrics.ece:.4f}",
                f"{metrics.adaptive_ece:.4f}",
                f"{metrics.brier:.4f}",
                f"{metrics.log_loss:.4f}",
                NOT_AVAILABLE if metrics.auc is None else f"{metrics.auc:.4f}",
                str(rates.approval.numerator),
                str(rates.referral.numerator),
                str(rates.rejection.numerator),
                _rate(rates.bad_approval),
                _rate(rates.good_rejection),
            )
        )
    size = next(iter(result.h_metrics.values())).rates.n
    title = (
        f"Held-out cohort: {size} applicants. Probability metrics are over the n applicants "
        "with a probability; lower is better except for AUC."
    )
    notes = [
        "  bad approvals: defaulted among the approved; good rejections: repaid among the rejected",
    ]
    return "\n".join([title, *_table(rows), *notes])


def _differences(result: ExperimentResult) -> str:
    rows = [("variant", "metric", "difference", "95% interval", "interval excludes zero")]
    for name, differences in result.h_diffs.items():
        for label, estimate in (
            ("ECE", differences.ece),
            ("adaptive ECE", differences.adaptive_ece),
            ("Brier", differences.brier),
        ):
            rows.append(
                (
                    name,
                    label,
                    f"{estimate.point:+.4f}",
                    f"[{estimate.ci_lo:+.4f}, {estimate.ci_hi:+.4f}]",
                    _verdict(estimate),
                )
            )
    resamples = result.meta.bootstrap_resamples
    title = (
        f"Difference from {BASELINE} on the held-out cohort (variant minus {BASELINE}; "
        f"negative is better). Paired bootstrap, {resamples} resamples."
    )
    return "\n".join([title, *_table(rows)])


def _parameters(result: ExperimentResult) -> str:
    diff = result.params.diff
    rows = [("source", "attribute", "mean before", "mean after", "audited correct", "wrong")]
    rows.extend(
        (
            change.source_type.value,
            change.attribute.value,
            f"{change.mean_before:.3f}",
            f"{change.mean_after:.3f}",
            str(change.correct),
            str(change.wrong),
        )
        for change in diff.reliabilities
    )
    calibration = result.params.v1.calibration
    fitted = (
        f"fitted on {calibration.outcomes} outcomes ({calibration.repaid} repaid), "
        f"{len(calibration.knots)} knots, {len(calibration.bins)} interval bins"
        if diff.calibration_note is None
        else diff.calibration_note
    )
    return "\n".join(
        [
            f"What learning changed ({diff.parent_version} -> {diff.version}), from "
            f"{diff.outcomes_used} outcomes and {diff.audits_used} random audits",
            *_table(rows),
            f"  calibration: {diff.calibration_before} -> {diff.calibration_after}; {fitted}",
        ]
    )


def _learning_curve(result: ExperimentResult) -> str:
    rows = [("outcomes", "audits", "calibration", "ECE", "95% interval", "Brier", "95% interval")]
    rows.extend(
        (
            str(point.outcomes),
            str(point.audits),
            point.calibration,
            f"{point.ece.point:.4f}",
            f"[{point.ece.ci_lo:.4f}, {point.ece.ci_hi:.4f}]",
            f"{point.brier.point:.4f}",
            f"[{point.brier.ci_lo:.4f}, {point.brier.ci_hi:.4f}]",
        )
        for point in result.learning_curve
    )
    title = "Learning curve: held-out ECE and Brier after learning from the first k outcomes"
    return "\n".join([title, *_table(rows)])


def _attribution(result: ExperimentResult) -> str:
    breakdown = result.attribution
    lines = [
        f"Attribution of confident misses in the learning cohort: {_rate(breakdown.misses)} "
        "of the recorded outcomes",
        f"  defaulted at P(repay) >= {result.meta.miss_high:.2f}: "
        f"{breakdown.defaulted_despite_high_probability}; "
        f"repaid at P(repay) <= {result.meta.miss_low:.2f}: "
        f"{breakdown.repaid_despite_low_probability}",
    ]
    rows = [("class", "misses", "share")]
    rows.extend(
        (
            item.attribution_class.value,
            str(item.share.numerator),
            NOT_AVAILABLE if item.share.value is None else _percent(item.share.value),
        )
        for item in breakdown.by_class
    )
    lines.extend(_table(rows))
    if breakdown.by_culprit:
        culprits = [("class", "culprit attribute", "source", "misses")]
        culprits.extend(
            (
                item.attribution_class.value,
                item.attribute.value,
                item.source_type.value,
                str(item.count),
            )
            for item in breakdown.by_culprit
        )
        lines.extend(_table(culprits))
    return "\n".join(lines)


def _diagnostics(result: ExperimentResult) -> str:
    diagnostics = result.diagnostics
    rows = [("version on cohort", "n", "mean predicted", "share repaid", "ECE", "Brier")]
    rows.extend(
        (
            f"{BASELINE} on {name}",
            str(fit.n),
            f"{fit.mean_predicted:.4f}",
            f"{fit.share_repaid:.4f}",
            f"{fit.ece:.4f}",
            f"{fit.brier:.4f}",
        )
        for name, fit in diagnostics.v0.items()
    )
    fitted_on = diagnostics.v1_on_learning_cohort
    rows.append(
        (
            f"{result.params.v1.version} on L (fitted on it)",
            str(fitted_on.n),
            f"{fitted_on.mean_predicted:.4f}",
            f"{fitted_on.share_repaid:.4f}",
            f"{fitted_on.ece:.4f}",
            f"{fitted_on.brier:.4f}",
        )
    )
    lines = ["Diagnostics (measurement only; nothing here is used for fitting)", *_table(rows)]

    validation = diagnostics.calibration_cross_validation
    if validation is None:
        lines.append("  calibration cross-validation: too few outcomes")
    else:
        lines.append(
            f"  calibration cross-validated on the learning cohort alone ({validation.folds} "
            f"folds, n = {validation.raw.n}):"
        )
        lines.extend(
            _table(
                [
                    ("", "ECE", "Brier", "log loss"),
                    (
                        "no calibration",
                        f"{validation.raw.ece:.4f}",
                        f"{validation.raw.brier:.4f}",
                        f"{validation.raw.log_loss:.4f}",
                    ),
                    (
                        "fitted on the other folds",
                        f"{validation.fitted.ece:.4f}",
                        f"{validation.fitted.brier:.4f}",
                        f"{validation.fitted.log_loss:.4f}",
                    ),
                ],
                indent="    ",
            )
        )
    return "\n".join(lines)


# --- Internals -------------------------------------------------------------------------


def _candidate(candidate: WowCandidate) -> list[str]:
    attribution = candidate.attribution
    culprit = (
        ""
        if attribution.culprit_attribute is None or attribution.culprit_source_type is None
        else f", culprit {attribution.culprit_attribute.value} "
        f"from {attribution.culprit_source_type.value}"
    )
    lines = [
        f"    case A  {_case(candidate.case_a)}",
        f"            attribution {attribution.attribution_class.value}{culprit} "
        f"(P used {attribution.p_used:.3f}, with the truth {attribution.p_oracle:.3f})",
    ]
    if candidate.case_b is None or candidate.distance is None:
        lines.append("    case B  none")
    else:
        lines.append(f"    case B  {_case(candidate.case_b)}")
        lines.append(f"            distance from A {candidate.distance:.2f}")
    lines.extend(
        f"    [{'x' if met else ' '}] {criterion}" for criterion, met in candidate.criteria.items()
    )
    return lines


def _case(case: WowCase) -> str:
    return (
        f"{case.application_id} {case.outcome.value}: "
        f"{case.old_label.value} at {_probability(case.old_p_cal)} "
        f"-> {case.new_label.value} at {_probability(case.new_p_cal)}"
    )


def _probability(value: float | None) -> str:
    return NOT_AVAILABLE if value is None else f"{value:.3f}"


def _percent(share: float) -> str:
    return f"{share:.1%}"


def _rate(rate: Rate) -> str:
    share = NOT_AVAILABLE if rate.value is None else _percent(rate.value)
    return f"{rate.numerator}/{rate.denominator} ({share})"


def _verdict(estimate: BootstrapEstimate) -> str:
    if not estimate.excludes_zero:
        return "no"
    return "yes, better" if estimate.ci_hi < 0 else "yes, worse"


def _table(rows: Sequence[Sequence[str]], indent: str = "  ") -> list[str]:
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    return [
        indent
        + "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]
