"""Offline retrieval trial. Run python -B eval/history_search.py in a development checkout.

Compare the existing FinDetStateStore.recall with disposable SQLite FTS5 candidate IDs.
Only synthetic records in a private temporary database. No production writes or network.
Require unique intended hits, no wrong-company or later-period results, and fewer lookup
milliseconds on repeated rare terms. Use punctuation and partial identifiers to challenge
parity. No billing, authorization, factual verification or settlement may use search rank.
Keep existing recall for exact history. If a candidate fails, discard the index at exit.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from state_store import FinDetStateStore, stable_hash


def exercise(root: Path) -> None:
    store = FinDetStateStore(root)
    scope = {"entity_id": "Unit", "currency": "INR", "jurisdiction": "IN"}
    key = stable_hash(scope)
    cases = ("Maker", "Other")
    for company in cases:
        store.upsert_company(company_id=company, name=company, default_currency="INR")
    with store._connect() as con:
        # Bulk load for search timings only. The case/permission lifecycle is tested separately.
        samples = []
        for i in range(120):
            period = f"{2016+i//12}-{1+i%12:02}"
            for j in range(100):
                token = f"ref{i:03}{j:02}"
                suffix = {0: " INV-042", 1: " INV/042", 2: " INV-0420"}.get(j, "") if i == 0 else ""
                event = json.dumps({"kind": "lesson", "text": "Check supplier renewal " + token + suffix})
                for company in cases:
                    samples.append((company, key, f"supplier/{j}", i+1, company+period, period, event, period+"-28"))
        con.executemany("INSERT INTO finance_history VALUES(?,?,?,?,?,?,?,?)", samples)
    print("SQLite", sqlite3.sqlite_version, "rows", len(samples))
    size = store.db_path.stat().st_size
    with store._connect() as con:
        start = perf_counter()
        try:
            con.execute("CREATE VIRTUAL TABLE trial USING fts5(topic, event_json)")
        except sqlite3.OperationalError as exc:
            if "no such module: fts5" not in str(exc):
                raise
            print("FTS5 unavailable. Existing lookup remains usable.")
            return
        con.execute("INSERT INTO trial(rowid,topic,event_json) SELECT rowid,topic,event_json FROM finance_history")
    print("FTS build ms", round(1000*(perf_counter()-start), 2), "extra bytes", store.db_path.stat().st_size - size)

    def lookup(text: str, cutoff: str, indexed: bool) -> list[tuple[str, int, str]]:
        if not indexed:
            return [(r["topic"], r["revision"], r["case_id"]) for r in
                    store.recall("Maker", {**scope, "period": cutoff}, search=text)]
        with store._connect() as con:
            rows = con.execute("""SELECT h.topic, h.revision, h.case_id FROM trial
                JOIN finance_history h ON h.rowid=trial.rowid
                WHERE trial MATCH ? AND h.company_id=? AND h.scope_key=? AND h.period<=?
                ORDER BY h.rowid DESC LIMIT 10""", ('"' + text.replace('"', '""') + '"', "Maker", key, cutoff))
            return [(r[0], r[1], r[2]) for r in rows]

    times: dict[bool, list[float]] = {True: [], False: []}
    for turn in range(12):
        for mode in (bool(turn%2), not bool(turn%2)):
            start = perf_counter()
            found = lookup("ref02308", "2025-12", mode)
            times[mode].append((perf_counter()-start)*1000)
            if found != [("supplier/8", 24, "Maker2017-12")] or lookup("ref02308", "2017-11", mode):
                raise AssertionError("Incorrect record or scope")
    print("median ms, scan / FTS", *(round(median(times[m]), 2) for m in (False, True)))
    for term in ("INV-042", "ref0230"):
        print(term, "scan / FTS topics", *[[r[0] for r in lookup(term, "2025-12", m)] for m in (False, True)])


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        os.environ["FINDET_WORKSPACE"] = folder
        exercise(Path(folder))
