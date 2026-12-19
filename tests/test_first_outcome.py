import json
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import review_report  # noqa: E402
import discover  # noqa: E402
from finmath import FinDataError
from export_excel import write_multi_sheet_xlsx  # noqa: E402
from test_finance_close import _case, _run  # noqa: E402


def test_taskboard_accepts_only_omitted_trailing_blanks() -> None:
    rows = [["Task", "Owner", "Due", "Result"], ["Collect", "", "Friday", ""]]
    assert review_report._task_rows_match(rows, [rows[0], ["Collect", "", "Friday"]])
    for changed in (["Collect", "Friday"], ["Collect", "", "Monday"],
                    ["Collect", ""], [*rows[1], "extra"], ["Collect", "", "Friday", "done"]):
        assert not review_report._task_rows_match(rows, [rows[0], changed])
    assert not review_report._task_rows_match(rows, rows[:1])


def test_authorized_subfolders_keep_period_paths_without_descending_into_hidden_folders(tmp_path: Path) -> None:
    for folder in ("old", "new", ".private", "new/deeper"):
        target = tmp_path / folder
        target.mkdir()
        (target / "summary.csv").write_text("item,amount\nSecret,12\n")
    plain = discover.inspect_sources(inputs=[tmp_path], brief=True)
    assert all("deferred" in p for p in plain["files"])
    scoped = discover.inspect_sources(inputs=[tmp_path], brief=True, nested=True)
    assert {p["file"] for p in scoped["files"] if "rows" in p} == {"old/summary.csv", "new/summary.csv"}
    assert "Secret" not in str(scoped)


def test_first_look_isolates_bad_inputs_and_does_not_dump_values(tmp_path: Path) -> None:
    bad = tmp_path / "broken.json"
    bad.write_text("{")
    table = tmp_path / "records.csv"
    data = "party,total,tax\nPrivate,12345,1\nPrivate,67890,3\nPrivate,12345,1\n"
    table.write_text(data)
    result = discover.inspect_sources(inputs=[bad, table], brief=True)
    assert result["files"][0]["deferred"]
    assert result["files"][1]["repeat_leads"] == [
        {"columns": ["total", "tax"], "same_value_rows": 2, "examples": (2, 4)}]
    assert "Private" not in str(result) and "12345" not in str(result)
    assert table.read_text() == data
    assert discover.inspect_sources(inputs=[table])["files"][0]["sample_rows"][0]["party"] == "Private"
    assert discover.inspect_sources(inputs=[table] * 21, brief=True)["file_limit_reached"]


def test_first_look_routes_nested_exports_and_isolates_invalid_rows(tmp_path: Path) -> None:
    gst = tmp_path / "original.json"
    gst.write_text('{"data":{"docdata":{"b2b":[{"ctin":"DEMO","inv":[{"inum":"A-1","txval":150}]}]}}}')
    invalid = tmp_path / "invalid.json"
    invalid.write_text('[1,2]')
    unrelated = tmp_path / "other.json"
    unrelated.write_text('{"payments":[]}')
    packets = discover.inspect_sources(inputs=[invalid, unrelated, gst], brief=True)["files"]
    assert packets[0]["deferred"] and packets[1]["deferred"]
    assert packets[2]["format"] == "GSTR-2B" and packets[2]["documents"] == 1


def test_brief_shows_disjoint_and_matching_exports_without_exposing_keys(tmp_path: Path) -> None:
    current, other, master = [tmp_path / name for name in ("current.csv", "other.csv", "master.csv")]
    current.write_text("ref,party\nA01,Private\nA01,Private\nA02,\n")
    other.write_text("ref,party\nB01,Unknown\nB02,\n")
    master.write_text("party\nPrivate\n")
    brief = discover.inspect_sources(inputs=[current, other, master], brief=True)
    assert "Private" not in str(brief) and "Unknown" not in str(brief) and "A01" not in str(brief)
    disjoint, connected, unrelated = brief["scope_check"]["pairs"]
    assert disjoint["files"] == ["1/current.csv", "2/other.csv"]
    assert disjoint["columns"][0] == {"field": "ref", "left": 2, "right": 2, "shared": 0}
    assert connected["columns"] == [{"field": "party", "left": 1, "right": 1, "shared": 1}]
    assert unrelated["columns"][0]["shared"] == 0


def test_compare_shows_later_credit_and_keeps_other_fields_private(tmp_path: Path) -> None:
    source = tmp_path / "events.csv"
    source.write_text("ref,when,status,personal\nA,2026-02-02,billed,Private\n"
                      "B,2026-02-29,billed,Private\n\nA,2026-05,credited,Private\n"
                      ",01/05/26,unknown,Private\n")
    brief = discover.inspect_sources(inputs=[source], brief=True)["files"][0]
    assert brief["observed_months"] == [{"column": "when", "first": "2026-02", "last": "2026-05",
                                         "distinct": 2, "unparsed_or_blank": 2,
                                         "month_counts": {"2026-05": 1, "2026-02": 1}}]
    result = _run("discover.py", "compare", "--input", source, "--row", "2", "--match", "ref",
                  "--show", "when,status")
    assert result["matched"] == 2 and result["examined"] == 4 and result["omitted"] == 0
    assert result["rows"][1] == {"row": 5, "cells": {"ref": "A", "when": "2026-05", "status": "credited"}}
    assert "Private" not in str(result)
    for row in (0, 1, 4, 99):
        with pytest.raises(FinDataError, match="first data row is 2") as err:
            discover.compare_rows(source, row=row, match=["ref"], show=["status"])
        assert "Private" not in str(err.value)
    with pytest.raises(FinDataError, match="blank matching field"):
        discover.compare_rows(source, row=6, match=["ref"], show=["status"])
    with pytest.raises(FinDataError, match="exact column names"):
        discover.compare_rows(source, row=2, match=["unknown"], show=["status"])


def test_compare_limits_and_rejects_duplicate_headers(tmp_path: Path) -> None:
    src = tmp_path / "sample.csv"
    src.write_text("ref,REF,note\n1,2,ok\n")
    with pytest.raises(FinDataError, match="Duplicate"):
        discover.compare_rows(src, row=2, match=["ref"], show=["note"])
    src.write_text("ref,note\n" + "1,short\n" * 20 + "1," + "x" * 200 + "\n")
    result = discover.compare_rows(src, row=22, match=["ref"], show=["note"])
    assert result["rows"][0]["row"] == 22 and result["truncated_cells"]
    assert result["omitted"] == 5 and len(result["rows"]) == 16


def test_compare_requires_the_right_sheet(tmp_path: Path) -> None:
    src = tmp_path / "events.xlsx"
    write_multi_sheet_xlsx(src, [
        ("Old", [["ref", "state"], ["A", "pending"]]),
        ("Latest", [["ref", "state"], ["A", "paid"]]),
    ])
    with pytest.raises(FinDataError, match="sheet"):
        discover.compare_rows(src, row=2, match=["ref"], show=["state"])
    result = discover.compare_rows(src, row=2, match=["ref"], show=["state"], sheet="Latest")
    assert result["sheet"] == "Latest" and result["rows"][0]["cells"]["state"] == "paid"


def test_owner_text_only_after_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-05")
    draft = case / "working" / "answer.txt"
    draft.write_text("Check the supplier credit before placing the next order.\nSource credit.csv:2\n"
                     "The settlement evidence is still missing.\n", encoding="utf-8")
    source = tmp_path / "credit.csv"
    source.write_text("entity_id,period,currency,jurisdiction,amount,scale\nIN-MAKER,2026-05,INR,IN,4300,1\n"
                      "IN-MAKER,2026-04,INR,IN,4300,1\nIN-MAKER,2026-05,,IN,4300,1\n"
                      "IN-MAKER,2026-05,INR,IN,4300,lakh\n")
    _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source, "--period", "2026-05",
         "--source-owner", "Supplier", "--independence", "unverified")
    flags = ("review_report.py", "--case-dir", case, "--finish", "--allow-open-tasks", "--summary-file")
    assert not _run(*flags, source, expected=1)["passed"]
    assert not _run(*flags, "working/answer.txt", "--no-log", expected=1)["passed"]
    result = _run(*flags, "working/answer.txt")
    output = Path(result["owner_file"])
    original = draft.read_bytes()
    assert output.parent == case / "reports" and output.read_bytes() == original
    def latest_owner_file() -> dict[str, Any]:
        run = _run("workspace_memory.py", "recent", "--artifact", "owner_answer")["runs"][0]
        answer = next(item for item in run["artifacts"] if item["kind"] == "owner_answer")
        assert isinstance(answer, dict)
        return answer
    assert latest_owner_file() == {"kind": "owner_answer", "path": str(output), "status": "located"}
    # Recreate an older workspace whose index has the review but only links the draft.
    with closing(sqlite3.connect(tmp_path / ".findet-memory" / "index.sqlite3")) as conn, conn:
        run_id, stored = conn.execute("SELECT id, artifacts FROM runs WHERE action='review_report'").fetchone()
        previous = [item for item in json.loads(stored) if item["kind"] != "owner_answer"]
        conn.execute("UPDATE runs SET artifacts=? WHERE id=?", (json.dumps(previous), run_id))
    missing = _run("workspace_memory.py", "recent", "--artifact", "owner_answer")
    assert not missing["runs"] and missing["status"] == "artifact_not_found"
    output.write_bytes(b"x" * len(original))
    _run("workspace_memory.py", "reindex", "--case-dir", case)
    assert latest_owner_file()["status"] == "changed"
    output.write_bytes(original)
    assert latest_owner_file()["status"] == "located"
    _run("workspace_memory.py", "reindex", "--case-dir", case)
    assert len(_run("workspace_memory.py", "recent", "--artifact", "owner_answer")["runs"]) == 1
    assert Path(result["report_path"]).is_file() and result["checked"]["summary_citations"] == 1
    draft.write_text("Collect INR 12345678. Source credit.csv:2")
    failed = _run(*flags, draft, expected=1)
    assert "owner_file" not in failed and output.read_bytes() == original
    assert list(output.parent.glob("owner-*.txt")) == [output]
    # Recover the approved output in another workspace with no shared SQLite index.
    moved = tmp_path / "destination"
    copied = moved / "findet-cases" / case.name
    shutil.copytree(case, copied)
    monkeypatch.setenv("FINDET_WORKSPACE", str(moved))
    _run("workspace_memory.py", "reindex", "--case-dir", copied)
    local = copied / output.relative_to(case)
    assert latest_owner_file() == {"kind": "owner_answer", "path": str(local), "status": "located"}
    local.write_bytes(b"x" * len(original))
    assert latest_owner_file()["status"] == "changed"
    assert output.read_bytes() == original
    # Older cases used absolute paths. Rebuild their index against this copy only.
    history = copied / "investigation-log.jsonl"
    entries = [json.loads(line) for line in history.read_text(encoding="utf-8").splitlines()]
    receipt = next(item for item in entries if item.get("owner_file"))
    assert receipt["owner_file"] == output.relative_to(case).as_posix()
    receipt["owner_file"] = str(output)
    legacy = tmp_path / "legacy"
    restored = legacy / copied.relative_to(moved)
    shutil.copytree(copied, restored)
    (restored / history.name).write_text("".join(json.dumps(item) + "\n" for item in entries), encoding="utf-8")
    monkeypatch.setenv("FINDET_WORKSPACE", str(legacy))
    before_reindex = _run("finance_operations.py", "next", "--brief")
    assert before_reindex["index_status"] == "temporary_from_journal"
    assert before_reindex["handoff"]["latest_checked_answer"]["status"] == "review_required"
    assert not (legacy / ".findet-memory" / "index.sqlite3").exists()
    _run("workspace_memory.py", "reindex", "--case-dir", restored)
    assert latest_owner_file()["status"] == "changed"
    assert Path(latest_owner_file()["path"]).is_relative_to(restored)
    restored_answer = restored / output.relative_to(case)
    restored_answer.write_bytes(original)
    handoff = _run("finance_operations.py", "next", "--brief", "--recover")["handoff"]
    assert handoff["latest_checked_answer"]["file"] == str(restored_answer)
    restored_answer.write_bytes(b"x" * len(original))
    assert _run("finance_operations.py", "next", "--brief")["handoff"]["latest_checked_answer"]["status"] == "review_required"
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    quote = "Source amount INR 4300 [credit.csv:2 | amount]"
    draft.write_text(quote)
    assert _run(*flags, draft)["checked"]["summary_amounts"] == 1
    for wrong in ("USD 4300", "INR -4300", "INR 4301"):
        draft.write_text(quote.replace("INR 4300", wrong))
        assert not _run(*flags, draft, expected=1)["passed"]
    for ref in ("3 | amount", "4 | amount", "5 | amount", "2 | balance"):
        draft.write_text(quote.replace("2 | amount", ref))
        assert not _run(*flags, draft, expected=1)["passed"]
    for text, error in (("## Next steps", "owner_text_format"), ("Pay 350,000", "ambiguous_owner_number")):
        draft.write_text(text)
        assert error in {e["kind"] for e in _run(*flags, draft, expected=1)["errors"]}
    draft.write_bytes(original)
    output.write_text("Owner edit")
    assert "changed" in _run(*flags, draft, expected=1)["error"]
    assert output.read_text() == "Owner edit"
