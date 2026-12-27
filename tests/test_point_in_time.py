"""Check the optional offline evaluator with synthetic data only."""

import importlib.util
from pathlib import Path
from unittest import skipUnless


@skipUnless(importlib.util.find_spec("duckdb"), "optional DuckDB evaluation")
def test_known_versions_and_later_settlements() -> None:
    import duckdb

    query = Path(__file__).resolve().parents[1] / "eval" / "point_in_time.sql"
    with duckdb.connect(":memory:") as db:
        db.execute(query.read_text(encoding="utf-8"))
        db.execute("SET TimeZone='UTC'")
        db.execute("""
            INSERT INTO review_dates
            SELECT 'a', t FROM generate_series(TIMESTAMPTZ '2026-01-01 00:00:00+00',
                TIMESTAMPTZ '2026-06-01 00:00:00+00', INTERVAL '1 month') AS dates(t);
            INSERT INTO evidence_versions VALUES
                ('a','GBP','bill','2025-12-01','2026-01-01',420,'initial'),
                ('a','GBP','bill','2025-12-01','2026-03-01',360,'amended'),
                ('a','GBP','cash','2026-02-01','2026-02-01 00:00:01+00',340,'bank'),
                ('a','GBP','cash','2026-02-01','2026-04-01',420,'bank2'),
                ('a','GBP','cash','2026-02-01','2026-05-01',NULL,'withdrawn'),
                ('a','GBP','cash','2026-06-01','2026-06-01',0,'confirmed_zero'),
                ('a','GBP','july','2026-07-01','2026-01-01',100,'commitment'),
                ('a','USD','cash','2026-01-01','2026-01-01',777,'other currency'),
                ('b','GBP','cash','2026-02-01','2026-02-01',999,'other company');
            INSERT INTO expectations VALUES
                ('a','2026-01-01','x','GBP','cash','2026-02-01',420),
                ('a','2026-01-01','y','GBP','cash','2026-02-01',340),
                ('a','2026-01-01','x','GBP','july','2026-07-01',100);
        """)
        assert db.execute("""
            SELECT ref, amount FROM known_evidence
            WHERE cutoff='2026-01-01' AND currency='GBP' ORDER BY ref
        """).fetchall() == [("bill", 420), ("july", 100)]
        assert db.execute("""
            SELECT amount FROM known_evidence WHERE cutoff='2026-03-01' AND ref='bill'
        """).fetchone() == (360,)
        assert db.execute("""
            SELECT status, difference FROM settlement_review
            WHERE arm='x' AND receipt_ref='cash' ORDER BY checked_at
        """).fetchall() == [
            ("pending", None), ("unverified", None), ("variance", -80),
            ("matched", 0), ("unverified", None), ("variance", -420),
        ]
        assert db.execute("""
            SELECT difference FROM settlement_review WHERE arm='y' AND checked_at='2026-03-01'
        """).fetchone() == (0,)
        assert db.execute("""
            SELECT count(observed) FROM settlement_review WHERE receipt_ref='july'
        """).fetchone() == (0,)
        try:
            db.execute("INSERT INTO evidence_versions SELECT * FROM evidence_versions LIMIT 1")
        except duckdb.ConstraintException:
            return
        raise AssertionError("Ambiguous evidence version was accepted")
