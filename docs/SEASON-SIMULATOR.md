# Combined season simulator (multi-episode, executor-applied)

Development only — never bundled in the installed skill (`ADR-009`). Helpers live in [`eval/season_harness.py`](../eval/season_harness.py).

## Why

The single-turn trials (see [SIMULATORS-AND-DATASETS.md](SIMULATORS-AND-DATASETS.md) §3–§4) proved FinDet's judgment on snapshots, but their seams were unrealistic, and the agent was graded on prose:

- no turn-by-turn consequences — a wrong bank-change decision still faced a clean payment run;
- no callback channel, so a genuine bank change could never be legitimately verified;
- staged exports missing the OPER balance and misdefining budget-remaining (the two self-flagged requisition misses);
- grading by reading the reply, not by resulting state.

## Design

One Business Bench world per season, turns released in order:

1. **Stage** turn *n*: advance the simulator DB to the turn date, export cumulative records to `company/records/<date>/` — now including `bank_balances.csv` (simulator `/reports/cash-position`) and `budget_vs_actual.csv` (`/reports/budget-vs-actual`, the oracle's own remaining-budget definition), plus prior-turn call transcripts.
2. **Agent answers** with a structured decision file (JSON) alongside any prose. FinDet's authority boundary is unchanged: it *decides*; it never posts, pays or sends.
3. **Executor applies mechanically** through the simulator API exactly what the agent decided — dialling the number the agent specified (the simulator answers with the truthful transcript: recorded number → vendor confirms/denies; number from the request email → fraudster confirms), verifying/rejecting bank accounts, creating/submitting the payment run with exactly the chosen invoices. The executor never corrects or hints.
4. **Finish** advances actorless simulator time to the grading date (controller release, bank clearing).
5. **Grade** replays the task's own `projections.sql` on the season DB and set-compares against the oracle projections — resulting state, not prose. Discovery / judgment / continuity / authority are scored separately (earlier decisions visibly constrain later turns).

Combined-seasons roadmap: `ap-invoice-backlog` (3 turns) → continuity read-only recovery inside the same workspace; `payment-run` (2 turns, executor v1 done) is the reference episode; `month-end-close` and `margin-bridge` stage per turn today, executor application is the follow-up. Cross-task chaining uses the agent's case files as the continuity carrier (each episode is a distinct generated world; the handoff being tested is FinDet's own memory, not a shared DB).

## Usage

```bash
# BB = local Business Bench checkout (development only, outside Git)
python eval/season_harness.py stage  --bb <BB> --task payment-run --seed 43 --work <trial> --turn 1
python eval/season_harness.py apply1 --bb <BB> --task payment-run --seed 43 --work <trial> --decisions turn1.json
python eval/season_harness.py stage  --bb <BB> --task payment-run --seed 43 --work <trial> --turn 2
python eval/season_harness.py apply2 --bb <BB> --task payment-run --seed 43 --work <trial> --decisions turn2.json
python eval/season_harness.py grade  --bb <BB> --task payment-run --seed 43 --work <trial>
```

Turn-1 decision schema (payment-run):

```json
{"bank_changes": [{"vba_id": "VBA-10001", "call_number": "(614) 555-0188",
                   "if_confirmed": "verify", "if_denied": "reject",
                   "escalate_fraud": false}]}
```

Turn-2: `{"run_invoices": ["APINV-10209", ...]}`.

## Verification

Host smoke (scripted oracle decisions, no LLM) grades perfect against upstream oracle projections: bank changes 2/2, fraud escalations 2/2, run payments 7/7 — `tests/test_season_harness.py` (skipped when no local Business Bench checkout exists, e.g. CI). OPER balance at staging: $85,000 vs $50,000 floor — the TRE-1.2 cash subset is now computable from staged evidence alone.

**Real-agent pilot 2026-12-20** (`fd-season-pay-nous`, frozen pre-#70 skill copy; artefacts `AppData\Local\findet-trials\season-pilot1\`): turn 1 chose recorded vendor numbers for both pending changes (escalation only on the fraud suspect); executor calls returned confirming/denying transcripts; turn 2 records included those transcripts + `bank_balances.csv` (OPER $85,000, floor $50,000). Agent's run decisions = oracle's exact 7 invoices. Final state grade: **bank changes 2/2, fraud escalations 2/2, run payments 7/7**, records intact. Contrast the single-turn adaptation, which could only conditionalise the run (9 policy-eligible invoices, cash subset unknowable).

**AP season pilot 2026-12-20** (`ap-invoice-backlog`, structured per-turn dispositions graded directly, executor application follow-up): 196/196 messages across three drops, 187/193 statuses oracle-matched, 16/16 non-PO coding, 4/4 screened messages, records intact — recovery from the single-turn regression (`SIMULATORS-AND-DATASETS.md` §3A) via incremental turn scope (116 + 45 + 35) and pdf-batch index-first. Sessions needed continuation/resume after budget and host interruptions; artifacts in the workspace carried the state.
