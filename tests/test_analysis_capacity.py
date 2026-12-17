"""Local trials use synthetic records, never a network or a live cloud account."""

from pathlib import Path
import json
import shutil
import sys
from types import SimpleNamespace

from pytest_support import pytest

from test_finance_close import SCRIPTS, _run

sys.path.insert(0, str(SCRIPTS))
import analysis_capacity as resources
import extract_optional
from finmath import FinDataError


def test_low_memory_disk_unknown_and_oversized_jobs_are_held(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    source = tmp_path / "large.csv"
    with source.open("wb") as stream:
        stream.truncate(20 * resources.MIB)
    monkeypatch.setattr(resources, "_available_mib", lambda: 120)
    assert resources.capacity([source])["status"] == "hold"
    with (pytest.raises(FinDataError, match="Available memory"),
          extract_optional._bounded_connection(None, [source], "", None)):
        pytest.fail("Should not start a local engine")
    monkeypatch.setattr(resources, "_available_mib", lambda: None)
    assert resources.capacity([source])["status"] == "hold"
    with pytest.raises(FinDataError, match="headroom"):
        resources.check_intake([source])
    monkeypatch.setattr(resources, "_available_mib", lambda: 1024)
    tightened = resources.capacity([], ceiling={"scratch_mib": 0, "memory_mib": 128, "threads": 1, "seconds": 5})
    assert tightened["limits"] == {"scratch_mib": 0, "memory_mib": 128, "threads": 1, "seconds": 5}
    assert resources.capacity([], ceiling={"memory_mib": 9999})["limits"]["memory_mib"] == 256
    with pytest.raises(FinDataError, match="positive"):
        resources.capacity([], ceiling={"threads": 0})
    with pytest.raises(FinDataError, match="headroom"):
        resources.check_intake([], ocr=True)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: SimpleNamespace(free=200 * resources.MIB))
    assert "disk" in resources.capacity([])["reasons"][0]
    monkeypatch.setattr(shutil, "disk_usage", lambda _: SimpleNamespace(free=1024 * resources.MIB))
    assert resources.capacity([source] * 10)["status"] == "hold"


def test_duckdb_executes_with_limits_and_preserves_totals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    duckdb = pytest.importorskip("duckdb")
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    source = tmp_path / "ledger.csv"
    source.write_text("line,posted,amount,currency\n" + "".join(
        f"{i},2026-12-01,2.50,INR\n" for i in range(30000)), encoding="utf-8")
    probe = _run("extract_optional.py", "capacity", "--input", source)
    assert probe["input_bytes"] == source.stat().st_size
    assert probe["status"] == "within_limits"
    with extract_optional._bounded_connection(duckdb, [source], "", None) as (con, plan):
        assert con.execute("SELECT current_setting('threads')").fetchone()[0] == plan["limits"]["threads"]
    profile = _run("extract_optional.py", "duckdb-profile", "--input", source, "--date-col", "posted", "--amount-col", "amount")
    assert profile["row_count"] == 30000 and profile["monthly_summary"][0]["total_amount"] == "75000.00"
    path = tmp_path / "slice.json"
    result = _run("extract_optional.py", "duckdb-query", "--table", f"src={source}", "--out", path,
                  "--sql", "SELECT line FROM src ORDER BY line", "--limit", "513",
                  "--threads", "1", "--scratch-mib", "0", "--seconds", "15")
    assert result["truncated"] and result["rows_returned"] == 513
    rows = json.loads(path.read_text(encoding="utf-8"))
    assert rows[-1]["line"] == 512
    assert result["capacity"]["limits"]["threads"] == 1 and result["capacity"]["limits"]["scratch_mib"] == 0
    assert result["capacity"]["limits"]["memory_mib"] <= 512
    original = path.read_bytes()
    error = _run("extract_optional.py", "duckdb-query", "--table", f"src={source}", "--out", path,
                 "--sql", "SELECT repeat('x', 1000) AS sample FROM src", expected=2)
    assert "too large" in error["error"] and path.read_bytes() == original


def test_deadline_interrupts_job_and_closes_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    interrupted = threading.Event()
    closed = threading.Event()
    connection = SimpleNamespace(execute=lambda *args: None, close=closed.set, interrupt=interrupted.set)
    monkeypatch.setattr(extract_optional, "capacity", lambda *a: {"status": "within_limits", "limits": {
        "seconds": 0.01, "memory_mib": 128, "scratch_mib": 0, "threads": 1}})
    with (pytest.raises(FinDataError, match="resource limit"),
          extract_optional._bounded_connection(SimpleNamespace(connect=lambda path: connection), [], "", None)):
        assert interrupted.wait(2)
    assert closed.is_set()
