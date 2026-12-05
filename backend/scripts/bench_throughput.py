"""Measure decisions per second for the pure pipeline and pipeline plus persistence.

Run from `backend/` after `python -m app.cli seed` (needs cohort H, and S for v0):

    python scripts/bench_throughput.py

Prints machine info and two rates. Record the measured figures in
`docs/ARCHITECTURE.md` only after they have been observed on this machine.
"""

from __future__ import annotations

import platform
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.audit.store import SqliteEventStore
from app.config import get_settings
from app.engine.pipeline import run_pipeline
from app.models.claim import Claim
from app.services.bootstrap import bootstrap_v0, ensure_v0
from app.services.decisions import run_decision, submit_application
from app.sim.cohorts import load_cohort

WARMUP = 5
SAMPLES = 50


def _machine_line() -> str:
    return (
        f"{platform.system()} {platform.release()} | "
        f"{platform.processor() or platform.machine()} | "
        f"Python {platform.python_version()}"
    )


def _rebase(record_application, record_claims, new_id: str):
    application = record_application.model_copy(update={"application_id": new_id})
    claims = tuple(
        Claim.create(
            application_id=new_id,
            attribute=claim.attribute,
            unit=claim.unit,
            source_id=claim.source_id,
            source_type=claim.source_type,
            observed_at=claim.observed_at,
            raw_ref=claim.raw_ref,
            value=claim.value,
            text_value=claim.text_value,
        )
        for claim in record_claims
    )
    return application, claims


def _rate(seconds: list[float]) -> float:
    mean = statistics.mean(seconds)
    return 0.0 if mean <= 0 else 1.0 / mean


def bench_pure(records, params) -> tuple[float, float]:
    times: list[float] = []
    for record in records[:WARMUP]:
        run_pipeline(record.application, record.claims, params, use_graph=False)
    for record in records[WARMUP : WARMUP + SAMPLES]:
        start = time.perf_counter()
        run_pipeline(record.application, record.claims, params, use_graph=False)
        times.append(time.perf_counter() - start)
    return _rate(times), statistics.median(times)


def bench_persisted(records, db_path: Path, settings) -> tuple[float, float]:
    for suffix in ("", "-wal", "-shm"):
        path = db_path if suffix == "" else db_path.with_name(db_path.name + suffix)
        path.unlink(missing_ok=True)
    store = SqliteEventStore(db_path)
    ensure_v0(store, settings)
    times: list[float] = []
    for i, record in enumerate(records[: WARMUP + SAMPLES]):
        application, claims = _rebase(record.application, record.claims, f"BENCH-{i:04d}")
        submit_application(store, application, claims)
        start = time.perf_counter()
        run_decision(store, application.application_id)
        elapsed = time.perf_counter() - start
        if i >= WARMUP:
            times.append(elapsed)
    for suffix in ("", "-wal", "-shm"):
        path = db_path if suffix == "" else db_path.with_name(db_path.name + suffix)
        path.unlink(missing_ok=True)
    return _rate(times), statistics.median(times)


def main() -> int:
    settings = get_settings()
    h_path = settings.cohorts_dir / "H.jsonl"
    s_path = settings.cohorts_dir / "S.jsonl"
    if not h_path.exists() or not s_path.exists():
        print("Cohort files missing. Run: python -m app.cli seed", file=sys.stderr)
        return 1

    records = load_cohort(h_path)[: WARMUP + SAMPLES]
    params = bootstrap_v0(settings, created_at=datetime(2026, 1, 1, tzinfo=UTC))

    pure_rate, pure_median = bench_pure(records, params)
    persist_rate, persist_median = bench_persisted(
        records, settings.data_dir / "_bench_persist.db", settings
    )

    print(f"machine: {_machine_line()}")
    print(f"warmup: {WARMUP}  samples: {SAMPLES}")
    print(f"pure pipeline:     {pure_rate:.1f} decisions/s  (median {pure_median * 1000:.1f} ms)")
    print(
        f"pipeline + store:  {persist_rate:.1f} decisions/s  "
        f"(median {persist_median * 1000:.1f} ms)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
