"""The printed summary, checked against the result it was printed from (the reduced
experiment of the `small_experiment` fixture)."""

import re

import pytest

from app.learning.metrics import BootstrapEstimate, Rate
from app.report import format_report, format_wow_pair
from app.services.experiment import ExperimentResult
from app.services.wow_pair import WowPairSearch
from tests.conftest import SmallExperiment


@pytest.fixture
def result(small_experiment: SmallExperiment) -> ExperimentResult:
    return small_experiment.result


def _row(report: str, first_cell: str) -> list[str]:
    """The cells of the first table row that starts with `first_cell`."""
    line = next(line for line in report.splitlines() if line.strip().startswith(first_cell))
    return re.split(r"\s{2,}", line.strip())


def _estimate(point: float, low: float, high: float) -> BootstrapEstimate:
    return BootstrapEstimate(
        point=point,
        mean=point,
        ci_lo=low,
        ci_hi=high,
        resamples=40,
        excludes_zero=low > 0 or high < 0,
    )


def test_report_shows_the_metrics_of_every_variant(result: ExperimentResult) -> None:
    report = format_report(result)

    section = report.split("Difference from v0")[0]
    for name, metrics in result.h_metrics.items():
        rates = metrics.rates
        assert _row(section, name)[:10] == [
            name,
            str(metrics.n),
            f"{metrics.ece:.4f}",
            f"{metrics.adaptive_ece:.4f}",
            f"{metrics.brier:.4f}",
            f"{metrics.log_loss:.4f}",
            "n/a" if metrics.auc is None else f"{metrics.auc:.4f}",
            str(rates.approval.numerator),
            str(rates.referral.numerator),
            str(rates.rejection.numerator),
        ]
    assert f"Held-out cohort: {result.cohorts['H'].size} applicants" in report
    assert report.endswith(f"Caveat: {result.meta.caveat}")
    assert "synthetic data" in report.splitlines()[0]


def test_report_states_each_difference_with_its_interval(result: ExperimentResult) -> None:
    report = format_report(result)

    section = report.split("Difference from v0")[1].split("What learning changed")[0]
    rows = [re.split(r"\s{2,}", line.strip()) for line in section.splitlines()]
    shown = {(cells[0], cells[1]): cells[2:4] for cells in rows if len(cells) == 5}
    for name, differences in result.h_diffs.items():
        for label, estimate in (
            ("ECE", differences.ece),
            ("adaptive ECE", differences.adaptive_ece),
            ("Brier", differences.brier),
        ):
            assert shown[(name, label)] == [
                f"{estimate.point:+.4f}",
                f"[{estimate.ci_lo:+.4f}, {estimate.ci_hi:+.4f}]",
            ]
    assert f"Paired bootstrap, {result.meta.bootstrap_resamples} resamples." in report


def test_report_says_whether_a_difference_is_distinguishable_from_zero(
    result: ExperimentResult,
) -> None:
    v1 = result.h_diffs["v1"].model_copy(
        update={
            "ece": _estimate(-0.0300, -0.0500, -0.0100),
            "adaptive_ece": _estimate(-0.0010, -0.0200, 0.0180),
            "brier": _estimate(0.0090, 0.0020, 0.0160),
        }
    )
    changed = result.model_copy(update={"h_diffs": {"v1": v1}})

    section = (
        format_report(changed).split("Difference from v0")[1].split("What learning changed")[0]
    )
    verdicts = {
        cells[1]: cells[-1]
        for cells in (re.split(r"\s{2,}", line.strip()) for line in section.splitlines())
        if cells[0] == "v1"
    }

    # A lower error is better, so an interval below zero is an improvement. An interval
    # that contains zero is reported as no detectable change, whatever the point says.
    assert verdicts == {"ECE": "yes, better", "adaptive ECE": "no", "Brier": "yes, worse"}


def test_a_rate_without_a_denominator_is_printed_as_not_available(
    result: ExperimentResult,
) -> None:
    v0 = result.h_metrics["v0"]
    nobody_approved = v0.rates.model_copy(update={"bad_approval": Rate.of(0, 0)})
    changed = result.model_copy(
        update={"h_metrics": {"v0": v0.model_copy(update={"rates": nobody_approved})}}
    )

    cells = _row(format_report(changed).split("Difference from v0")[0], "v0")

    # "0.0%" would read as a perfect record where there is no record at all.
    assert cells[10] == "0/0 (n/a)"


def test_report_shows_what_learning_changed_and_the_attribution(
    result: ExperimentResult,
) -> None:
    report = format_report(result)

    diff = result.params.diff
    assert (
        f"What learning changed (v0 -> v1), from {diff.outcomes_used} outcomes and "
        f"{diff.audits_used} random audits"
    ) in report
    section = report.split("What learning changed")[1].split("Learning curve")[0]
    rows = [re.split(r"\s{2,}", line.strip()) for line in section.splitlines()]
    shown = {(cells[0], cells[1]): cells[2:] for cells in rows if len(cells) == 6}
    for change in diff.reliabilities:
        assert shown[(change.source_type.value, change.attribute.value)] == [
            f"{change.mean_before:.3f}",
            f"{change.mean_after:.3f}",
            str(change.correct),
            str(change.wrong),
        ]
    assert "calibration: identity -> isotonic" in report

    breakdown = result.attribution
    attribution = report.split("Attribution of confident misses")[1].split("Diagnostics")[0]
    for item in breakdown.by_class:
        assert _row(attribution, item.attribution_class.value)[1] == str(item.share.numerator)
    assert f"{breakdown.misses.numerator}/{breakdown.misses.denominator}" in report

    curve = report.split("Learning curve")[1].split("Attribution of confident misses")[0]
    for point in result.learning_curve:
        cells = _row(curve, str(point.outcomes))
        assert cells[:4] == [
            str(point.outcomes),
            str(point.audits),
            point.calibration,
            f"{point.ece.point:.4f}",
        ]


def test_wow_pair_text_states_the_outcome_of_the_search(result: ExperimentResult) -> None:
    search = result.wow_pair

    text = format_wow_pair(search)

    assert text in format_report(result)
    assert f"approved by v0 and defaulted: {search.approved_and_defaulted}" in text
    if search.pair is None:
        assert f"No pair found. {search.reason}" in text
        assert "Found a pair" not in text
    else:
        assert "Found a pair that meets every criterion" in text
        assert "No pair found" not in text
    candidate = search.pair or search.best_candidate
    if candidate is not None:
        for criterion, met in candidate.criteria.items():
            assert f"[{'x' if met else ' '}] {criterion}" in text


def test_wow_pair_text_when_nobody_could_be_case_a() -> None:
    search = WowPairSearch(
        old_version="v0",
        new_version="v1",
        max_distance=1.0,
        approved_and_defaulted=0,
        attributed_to_evidence=0,
        defaulted_and_caught=3,
        pair=None,
        reason="No applicant approved under the old version defaulted.",
        best_candidate=None,
    )

    text = format_wow_pair(search)

    assert "No pair found. No applicant approved under the old version defaulted." in text
    assert "Closest candidate" not in text
    assert "case A" not in text
