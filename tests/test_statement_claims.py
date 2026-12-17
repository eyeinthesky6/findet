"""The gate must check the statement relation, even when every number occurs in evidence."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _run


def _preview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, list[str]]:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    folder = tmp_path / "statements"
    folder.mkdir()
    source = folder / "Performance.csv"
    source.write_text("company,scope,metric,unit,3m_2024-03-31,3m_2023-03-31,6m_2024-03-31,6m_2023-03-31\n"
                      "Harbour,Group,Service fees,GBP thousand,125,100,225,250\n"
                      "Harbour,Group,Other fees,GBP thousand,125,100,225,250\n"
                      "Harbour,Group,Customers,people,100,80,90,60\n"
                      "Branch,Unit,Rent,GBP thousand,50,25,50,0\n", encoding="utf8")
    original = source.read_bytes()
    result = _run("statement_review.py", "--input", folder)
    assert source.read_bytes() == original
    assert len(result["preview"]) == 5 and "Performance.csv" in result["not_fully_compared"]
    return source, list(result["preview"])


def test_brief_statement_preview_pages_and_routes_other_tables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    source = tmp_path / "report.csv"
    cmd = ("statement_review.py", "--input", source, "--brief")
    source.write_text("line,amount\nSales,17\n")
    assert "--tie" in _run(*cmd)["next"]
    source.write_text("company,scope,metric,unit,3m_2024-03-31,3m_2023-03-31\n" +
                      "".join(f"Shop,Unit,Fee {n},GBP,21,11\n" for n in range(10)))
    first = _run(*cmd)
    assert len(first["preview"]) == first["next_offset"] == 8
    last = _run(*cmd, "--offset", "8")
    assert len(last["preview"]) == 2 and last["next_offset"] is None
    assert _run(*cmd, "--pick", *last["preview"], expected=1)["error"]
    assert not (tmp_path / "findet-cases").exists()


def _save(source: Path, keys: list[str], expected: int = 0) -> dict[str, Any]:
    return _run("statement_review.py", "--input", source.parent, "--pick", *keys,
                "--request", "How are we doing?", "--action", "Check whether the change will last.", expected=expected)


def test_explicit_columns_recheck_original_cells_and_periods(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, _ = _preview(tmp_path, monkeypatch)
    raw = source.read_text().splitlines()
    headers = ["Organisation", "Division", "Name", "Units", "March 24", "March 23", "Half 24", "Half 23"]
    mapping = dict(zip(headers, raw[0].split(",")))
    source.write_text("\n".join([",".join(headers), *raw[1:]]))
    original = source.read_bytes()
    args = ("statement_review.py", "--input", source)
    unmapped = _run(*args)
    assert not unmapped["preview"]
    assert unmapped["unmapped_headers"] == {source.name: headers}
    assert "--confirmed-columns" in unmapped["next"]
    mapped = (*args, "--confirmed-columns", json.dumps(mapping))
    preview = _run(*mapped)["preview"]
    assert len(preview) == 5
    reviewed = _run(*mapped, "--pick", *list(preview)[:2], "--request", "How are we doing?",
                    "--action", "Verify whether the change will last.")
    assert reviewed["passed"] and reviewed["checked"]["statement_comparisons"] == 2
    assert source.read_bytes() == original
    assert _run(*args, "--confirmed-columns", json.dumps({**mapping, "March 24": "3m_2023-03-31"}), expected=1)["error"]
    assert _run("statement_review.py", "--bind-case", reviewed["case_dir"], "--business", "Harbour Group",
                "--company-id", "Harbour", "--entity-id", "Harbour", "--jurisdiction", "UK")["proposal"]["status"] == "linked"

    # Company-scoped confirmed mapping persists in SQLite and applies to later periods without leaking across companies.
    reused_brief = _run("statement_review.py", "--input", source.parent, "--company-id", "Harbour", "--brief")
    assert len(reused_brief["preview"]) == 5
    assert not _run("statement_review.py", "--input", source.parent, "--company-id", "Other", "--brief")["preview"]
    next_folder = tmp_path / "next_period"
    next_folder.mkdir()
    followup_src = next_folder / "Performance_Q2.csv"
    followup_src.write_text(
        ",".join(headers) + "\n"
        "Harbour,Group,Advisory fees,GBP thousand,150,120,260,220\n",
        encoding="utf8",
    )
    followup_preview = _run("statement_review.py", "--input", next_folder, "--company-id", "Harbour", "--brief")
    assert len(followup_preview["preview"]) == 2
    followup_saved = _run(
        "statement_review.py", "--input", next_folder, "--company-id", "Harbour",
        "--entity-id", "Harbour", "--jurisdiction", "UK",
        "--pick", *list(followup_preview["preview"]),
        "--request", "Did advisory fees grow?", "--action", "Track retention on advisory retainers.",
    )
    assert followup_saved["passed"] and followup_saved["checked"]["statement_comparisons"] == 2
    assert followup_saved["proposal"]["status"] == "linked" and followup_saved["proposal"]["decision_id"]
    assert _run("statement_review.py", "--input", next_folder, "--company-id", "Harbour")["preview"] == followup_preview["preview"]


def test_interim_bridge_validates_scope_additivity_units_and_both_periods(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    inputs = tmp_path / "input"
    inputs.mkdir()

    def write(name: str, duration: str, month: str, body: str) -> None:
        (inputs / name).write_text(
            f"company,scope,metric,unit,{duration}_2026-{month},{duration}_2025-{month}\n" + body, encoding="utf8")

    write("control.csv", "3m", "09-30", "Desk,East,Net movement,GBP,24,16\n")
    write("later.csv", "6m", "09-30", "Desk,East,Transfers,GBP,48,40\nDesk,East,Returns,GBP,-8,-9\n")
    write("early.csv", "3m", "06-30", "Desk,East,Transfers,GBP,19,20\nDesk,East,Returns,GBP,-3,-5\n")
    args = ("statement_review.py", "--input", inputs)
    choices = _run(*args)["preview"]
    selected = next(k for k, v in choices.items() if "Net movement" in v)
    base = (*args, "--bridge", selected, "--flow", "later.csv:2", "early.csv:2")
    assert _run(*base)["status"] == "unexplained_difference"
    assert _run(*base, "--flow", "later.csv:2", "early.csv:2", expected=1)["error"]
    paired = (*base, "--flow", "later.csv:3", "early.csv:3")
    result = _run(*paired)
    assert result["status"] == "reconciled" and [p["change"] for p in result["components"]] == ["9", "-1"]
    case = Path(_save(inputs / "control.csv", [selected])["case_dir"])
    save = (*paired, "--bridge-case", case, "--action", "Confirm the timing of the transfers.")
    assert "Register" in _run(*save, expected=1)["error"]
    for file in ("early.csv", "later.csv"):
        _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", inputs / file,
             "--source-owner", "Desk", "--period", "2026-09-30", "--independence", "unverified")
    _run("case_manager.py", "report", "--case-dir", case)
    checked = _run(*save)
    assert checked["passed"] and checked["checked"]["statement_comparisons"] == 3
    assert "change GBP 9" in checked["answer"]
    (case / "working" / "wrong.txt").write_text(checked["answer"].replace("change GBP 9", "change GBP 8"), encoding="utf8")
    assert not _run("review_report.py", "--case-dir", case, "--finish", "--summary-file",
                    "working/wrong.txt", expected=1)["passed"]
    for window, month, company, unit in [("3m", "03-31", "Desk", "GBP"), ("at", "06-30", "Desk", "GBP"),
                                          ("3m", "06-30", "Other", "GBP"), ("3m", "06-30", "Desk", "USD")]:
        write("early.csv", window, month, f"{company},East,Transfers,{unit},19,20\nDesk,East,Returns,GBP,-3,-5\n")
        assert _run(*paired, expected=1)["error"]


def test_follow_up_preserves_unsent_draft_and_detects_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, keys = _preview(tmp_path, monkeypatch)
    result = _save(source, keys[:1])
    command = ("statement_review.py", "--prepare-case", result["case_dir"], "--draft",
               "Please confirm which client renewals were collected.", "--verify", "Match bank receipts.")
    draft = _run(*command)["draft"]
    assert _run("finance_operations.py", "next", "--brief")["handoff"]["questions"][0]["question"] == "How are we doing?"
    assert _run("workspace_memory.py", "recent")["runs"][0]["action"] == "prepare_brief"
    for _ in range(2):
        resumed = _run("finance_operations.py", "next", "--brief", "--resume")
        assert len(resumed["handoff"]["questions"]) == 1 and resumed["handoff"]["draft"] == draft
    path = Path(draft["file"])
    assert draft["status"] == "unsent" and "bank receipts" in path.read_text(encoding="utf8")
    assert _run(*command)["draft"] == draft
    assert _run("finance_operations.py", "next", "--brief")["handoff"]["draft"] == draft
    path.write_text("Owner edits", encoding="utf8")
    assert "edited draft" in _run(*command, expected=1)["error"]
    assert _run("finance_operations.py", "next", "--brief")["handoff"]["draft"] == {"status": "review_required"}
    assert path.read_text(encoding="utf8") == "Owner edits"
    source.write_text(source.read_text().replace("125", "126"))
    assert "changed" in _run(*command, expected=1)["error"]


def test_snapshot_scope_and_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, keys = _preview(tmp_path, monkeypatch)
    assert "company" in _save(source, [keys[0], keys[-1]], 1)["error"]
    result = _save(source, keys[:2])
    assert result["passed"] and result["checked"]["statement_comparisons"] == 2
    assert result["checked"]["summary_amounts"] == 4
    owner = Path(result["owner_file"])
    assert owner.read_text(encoding="utf8").strip() == result["answer"]
    assert "up 25.0%" in result["answer"] and "down 10.0%" in result["answer"]
    assert "Resume" in _save(source, keys[:2], 1)["error"]
    source.write_text(source.read_text().replace("125", "126"))
    assert "current preview" in _save(source, keys[:2], 1)["error"]
    assert not _run("review_report.py", "--case-dir", result["case_dir"], "--finish",
                    "--summary-file", "working/answer.txt", expected=1)["passed"]


def test_prose_requires_exact_direction_period_and_metric(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, keys = _preview(tmp_path, monkeypatch)
    result = _save(source, keys[:1])
    case = Path(result["case_dir"])
    draft = case / "working" / "answer.txt"
    prose = ("Quarterly service fees rose 25% to GBP 125 thousand from GBP 100 thousand. "
             "Six-month service fees fell 10%. Performance.csv:2")
    args = ("review_report.py", "--case-dir", case, "--finish", "--summary-file", "working/answer.txt")
    draft.write_text(prose)
    checked = _run(*args)
    assert checked["passed"] and checked["checked"]["statement_comparisons"] == 2
    for bad in (prose.replace("125 thousand from GBP 100", "100 thousand from GBP 125"),
                prose.replace("25%", "250%"), prose.replace("fell", "grew"),
                prose.replace(":2", ":3"), prose.replace(":2", ":4"),
                prose.replace("thousand", "million"), prose.replace("GBP", "USD"),
                prose.replace("Six-month", "Quarterly"),
                result["answer"].replace("2024-03-31", "2023-03-31")):
        draft.write_text(bad)
        refused = _run(*args, expected=1)
        assert "statement_claim_mismatch" in {err["kind"] for err in refused["errors"]}
        assert "owner_file" not in refused
        assert Path(checked["owner_file"]).read_text() == prose


def test_quarter_does_not_borrow_half_year_cash_or_unrelated_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    folder = tmp_path / "financials"
    folder.mkdir()
    (folder / "Cash.tsv").write_text(
        "company\tmetric\tunit\t6m_2025-06-30\t6m_2024-06-30\n"
        "Orchard\tOperating cash flow\tEUR million\t180\t130\n"
        "Orchard\tNet capital expenditure\tEUR million\t-30\t-10\n")
    (folder / "KPI.csv").write_text(
        "company,metric,unit,3m_2025-06-30,3m_2024-06-30\n"
        "Orchard,Days outstanding,days,40,50\n"
        "Orchard,Free cash flow,EUR million,40,50\n")
    preview = _run("statement_review.py", "--input", folder)["preview"]
    keys = [k for k, line in preview.items() if "Free cash flow" in line]
    assert len(keys) == 2
    result = _save(folder / "Cash.tsv", keys)
    case = Path(result["case_dir"])
    draft = case / "working" / "answer.txt"
    prose = ("Quarterly free cash flow fell 20% to EUR 40 million from EUR 50 million. "
             "Six-month free cash flow grew 25%. KPI.csv:3, Cash.tsv:2, Cash.tsv:3")
    args = ("review_report.py", "--case-dir", case, "--summary-file", "working/answer.txt", "--finish")
    draft.write_text(prose)
    assert _run(*args)["checked"]["statement_comparisons"] == 2
    for bad in (prose.replace("20%", "25%"), prose.replace("KPI.csv:3", "KPI.csv:2"),
                prose.replace("40 million from EUR 50", "50 million from EUR 40"),
                prose.replace(", Cash.tsv:3", "")):
        draft.write_text(bad)
        assert not _run(*args, expected=1)["passed"]
