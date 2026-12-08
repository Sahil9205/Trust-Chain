# TrustChain AI — Three-minute demo script

Exact sequence for the recorded video and for a live walkthrough. All numbers spoken
must match what is on screen; they come from the live API (or fixtures), never from memory.

Pitch / recording scripts (not core product docs): [`presentation/`](presentation/).

**Setup before recording:** from a fresh clone, `python scripts/tasks.py demo` (or
`.\tasks.ps1 demo`). Wait until http://localhost:3000 loads. No API key. Use the
browser at 1280×720 or wider.

**Honesty line (say once, early):** every applicant and outcome is synthetic; the
numbers describe the simulator, not a real loan book.

---

## Minute 0:00–0:40 — Overview

1. Open `/`.
2. Point at the KPI cards: ECE and Brier for v0 → v1, bad-approval rate, referral rate.
3. Say: learning did **not** improve the held-out result. ECE is essentially unchanged
   (interval includes zero); Brier is worse (interval excludes zero). We report that
   as measured — the system audits itself, including when learning hurts.
4. Glance at decision distribution and audit status (chain ok, event count).

## Minute 0:40–1:20 — A decision with conflict

1. Open `/decisions`. Search or scroll to **`ROHAN-1`** (fixture / hand-made case) or,
   on a live experiment database, any held-out id that shows a conflict indicator —
   prefer an id with `has_conflict` true from the table.
2. Open the decision. On Summary: label (typically REFER_TO_HUMAN for Rohan), `p_cal`,
   evidence confidence, reasons with refs.
3. Switch to **Evidence graph**: show the tenure conflict (self-declared 36 months vs employer).
4. Switch to **Trace**: one scroll through stages so the viewer sees the full record.
5. Switch to **Counterfactuals**: show the tenure lever (employer confirms 36 → APPROVE)
   and note it is marked hypothetical when it invents evidence.
   (Optional: switch to **Replay & integrity** to re-run the deterministic pipeline from stored inputs.)

## Minute 1:20–2:00 — Learning and limits

1. Open `/learning`.
2. Say: v1 updates source reliabilities from a random verification audit and fits
   isotonic calibration on cohort L. Held-out H was never used for fitting.
3. Point at the reliability diagram / learning curve as shown.
4. Say: no illustration “wow-pair” qualified — every v0 approve-that-defaulted miss
   was attributed to irreducible risk, not an evidence failure. We show the
   aggregates instead of inventing a story.

## Minute 2:00–2:40 — Audit chain

1. Open `/audit`.
2. Show verify → ok, head hash, event count. Optionally say the CLI can pin that hash
   with `verify --expect <hash>` so a full consistent rewrite is caught later.
3. If the API is in `APP_ENV=dev` and the tamper control is visible: run tamper on the
   head, verify again, show the first broken seq. Say: tamper-**evident**, not
   tamper-proof — a full consistent rewrite needs an external head-hash anchor.
4. If prod / deployed: skip tamper; say the endpoint is disabled when `APP_ENV=prod`.

## Minute 2:40–3:00 — Close

1. Back to `/` or the Rohan decision.
2. One sentence: deterministic engine decides; LLM only extracts, judges text, explains.
3. Mention: clone → `python scripts/tasks.py demo` → same UI; video link in the README.

---

## If the live DB has no ROHAN-1

After demo data is up, submit the Rohan case via `POST /api/applications` using the
payload in `frontend/lib/fixtures/decision_detail.json` (application `ROHAN-1`), then
`POST /api/decisions/ROHAN-1/run`. Or narrate on any H-id with a conflict flag from
`/decisions`.
