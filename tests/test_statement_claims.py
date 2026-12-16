"""The gate must check the statement relation, even when every number occurs in evidence."""
from pathlib import Path

from test_finance_close import _run


def _preview(tmp_path, monkeypatch):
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


def _save(source, keys, expected=0):
    return _run("statement_review.py", "--input", source.parent, "--pick", *keys,
                "--request", "How are we doing?", "--action", "Check whether the change will last.", expected=expected)


def test_snapshot_scope_and_replay(tmp_path, monkeypatch):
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


def test_prose_requires_exact_direction_period_and_metric(tmp_path, monkeypatch):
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


def test_quarter_does_not_borrow_half_year_cash_or_unrelated_rows(tmp_path, monkeypatch):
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
