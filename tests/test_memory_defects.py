"""Saved work that is corrected, moved, shared between chats or named in another language stays usable and stays checked."""
from __future__ import annotations

import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import case_manager as cases  # noqa: E402
import quick_answer  # noqa: E402
import review_report  # noqa: E402
from finance_operations import FinanceOperations  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402
from test_finance_close import _run  # noqa: E402

SCOPE = {"entity_id": "acme", "currency": "GBP", "jurisdiction": "UK", "period": "2026-07"}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: Any) -> Path:
    (tmp_path / "ws").mkdir()
    (tmp_path / "records").mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path / "ws"))
    _table(tmp_path)
    _table(tmp_path, "costs.csv", 5, 6)
    return tmp_path


def _table(home: Path, name: str = "sales.csv", *amounts: int, month: str = "2026-07") -> Path:
    path = home / "records" / name
    path.write_text("Date,Customer,Amount_INR\n" + "".join(
        f"{month}-{day:02d},Client {day},{amount}\n" for day, amount in enumerate(amounts or (1000, 2000), 3)), encoding="utf-8")
    return path


def _ask(home: Path, source: str = "sales.csv", question: str = "What were July sales?", business: str = "Example Traders",
         label: str = "Sales", month: str = "2026-07", answer: str = "") -> dict[str, Any]:
    return quick_answer.run({
        "question": question, "business": business, "period": month, "currency": "INR", "records": str(home / "records"),
        "figures": [{"label": label, "from": source, "sum": "Amount_INR"}], "answer": answer or f"The month's {label.lower()} were {{{label}}}."})


def _problems(result: dict[str, Any]) -> str:
    assert not result["passed"] and "owner_text" not in result, result
    return "\n".join(p["problem"] for p in result["fix_all_of_these"])


def _case(home: Path, name: str = "example-traders-2026-07") -> Path:
    return home / "ws" / "findet-cases" / name


def _evidence(case: Path) -> dict[str, dict[str, Any]]:
    return {e["evidence_id"]: e for e in cases.read_json(case / "evidence-manifest.json")["evidence"]}


def _register(case: Path, path: Path, *flags: str) -> dict[str, Any]:
    return cases.cmd_add_evidence(cases.build_parser().parse_args([
        "add-evidence", "--case-dir", str(case), "--file", str(path), "--authorize-file", "--period", "2026-07",
        "--source-owner", "Unconfirmed", "--independence", "unverified", *flags]))


def _scoped(home: Path) -> Path:
    case = home / "ws" / "findet-cases" / "acme-2026-07"
    cases.cmd_init(cases.build_parser().parse_args([
        "init", "--case-dir", str(case), "--case-id", case.name, "--title", "July", "--concern", "Cash", "--objective", "Cash",
        "--business", "Acme Ltd", "--period", "2026-07", "--authorized-root", str(home / "records"), "--store-dir", str(home / "ws"),
        "--company-id", "acme", "--scope-json", json.dumps(SCOPE)]))
    return case


# --- A record that was corrected --------------------------------------------------------------------------------------

def test_corrected_copy_lets_later_answers_pass_and_the_changed_file_stays_refused(home: Path) -> None:
    assert (first := _ask(home))["passed"], first
    _table(home, "sales.csv", 1000, 2500)
    assert "Registered evidence has changed" in str(pytest.raises(cases.CaseError, _ask, home).value)
    _table(home, "corrected.csv", 1000, 2500)
    result = _ask(home, "corrected.csv")
    assert result["passed"] and "3,500" in result["owner_text"], result
    assert any("sales.csv has changed" in note and "does not use it" in note for note in result["check"])
    # Other questions of the month carry on, also after the old file is gone.
    assert _ask(home, "costs.csv", "What were July costs?", label="Costs")["passed"]
    pytest.raises(cases.CaseError, _ask, home)
    (home / "records" / "sales.csv").unlink()
    assert _ask(home, "costs.csv", "What did we spend in July?", label="Costs")["passed"]
    assert not _ask(home)["passed"]


def test_replacement_is_linked_and_the_earlier_version_stays_on_record(home: Path) -> None:
    assert (first := _ask(home))["passed"], first
    old = _evidence(_case(home))["EV-001"]
    _table(home, "sales.csv", 1000, 2500)
    copy = _table(home, "corrected.csv", 1000, 2500)
    with pytest.raises(cases.CaseError, match="Say what was corrected"):
        _register(_case(home), copy, "--supersedes-evidence", "EV-001")
    reason = "The owner corrected the second sale."
    new = _register(_case(home), copy, "--supersedes-evidence", "EV-001", "--description", reason)
    saved = _evidence(_case(home))
    assert saved["EV-001"] == {**old, "superseded_by": new["evidence_id"]} and new["supersedes_evidence"] == "EV-001"
    logged = cases._read_jsonl(_case(home) / "investigation-log.jsonl")[-1]
    assert (logged["superseded_sha256"], logged["reason"]) == (old["sha256"], reason)
    result = _ask(home, "corrected.csv")
    assert result["passed"] and any("has a later version" in note for note in result["check"])
    pytest.raises(cases.CaseError, _ask, home)
    with pytest.raises(cases.CaseError, match="later version"):
        _register(_case(home), _table(home, "third.csv", 7), "--supersedes-evidence", "EV-001", "--description", reason)


def test_file_corrected_in_place_needs_a_stated_correction_and_a_second_change_is_caught(home: Path) -> None:
    assert (first := _ask(home))["passed"], first
    draft = next((_case(home) / "working").glob("answer-*.txt"))
    path = _table(home, "sales.csv", 1000, 2500)
    with pytest.raises(cases.CaseError, match="--corrected-version"):
        _register(_case(home), path)
    new = _register(_case(home), path, "--corrected-version", "--description", "Owner confirmed the second sale was 2,500.")
    assert new["evidence_id"] == "EV-002"
    # The old saved answer cannot be presented again. The new one can.
    old = review_report.review_case_deliverables(case_dir=_case(home), summary_file=str(draft), finish=True, allow_open_tasks=True)
    assert {"evidence_integrity", "figures_changed"} <= {e["kind"] for e in old["errors"]}
    assert "3,500" in _ask(home)["owner_text"]
    _table(home, "sales.csv", 1000, 9500)
    pytest.raises(cases.CaseError, _ask, home)


def test_running_file_may_gain_rows_but_not_change_earlier_ones(home: Path) -> None:
    assert (first := _ask(home))["passed"], first
    _table(home, "sales.csv", 1000, 2000, 700)
    result = _ask(home)
    assert result["passed"] and "3,700" in result["owner_text"]
    assert any("later version" in note for note in result["check"])
    assert cases._read_jsonl(_case(home) / "investigation-log.jsonl")
    assert [e.get("superseded_by") for e in _evidence(_case(home)).values()] == ["EV-002", None]
    _table(home, "sales.csv", 1000, 2001, 700, 50)
    pytest.raises(cases.CaseError, _ask, home)
    # More digits on the last line is a changed amount, not a new row.
    path = home / "records" / "open.csv"
    path.write_bytes(b"Date,Customer,Amount_INR\n2026-07-03,Client,100")
    assert _ask(home, "open.csv")["passed"]
    path.write_bytes(b"Date,Customer,Amount_INR\n2026-07-03,Client,1000")
    pytest.raises(cases.CaseError, _ask, home, "open.csv")


def test_replaced_version_is_not_a_stale_source_but_an_unexplained_change_is(home: Path) -> None:
    case = _scoped(home)
    path = _table(home)
    _register(case, path)

    def stale() -> Any:
        cases.sync_case_to_state_store(case)
        return FinDetStateStore(home / "ws").load_control_context("acme", include_source_details=False)["stale_source_count"]

    _table(home, "sales.csv", 1000, 2500)
    assert stale() == 1
    _register(case, path, "--corrected-version", "--description", "Owner confirmed the correction.")
    assert stale() == 0
    _table(home, "sales.csv", 1, 2)
    assert stale() == 1


# --- Names and the owner's own words ----------------------------------------------------------------------------------

def test_business_name_and_owner_words_are_not_findet_accusing_anyone(home: Path) -> None:
    assert _ask(home, business="Oak Forge Ltd")["passed"]
    assert _ask(home, question="My cashier may be stealing. What were July sales?")["passed"]
    assert (first := _ask(home))["passed"], first


def test_accusation_by_findet_is_still_refused(home: Path) -> None:
    question = "My cashier may be stealing. What were July sales?"
    assert _ask(home, question=question)["passed"]
    assert "accusatory" in _problems(_ask(home, answer="July sales were {Sales}. The cashier is stealing."))
    case = _case(home)
    report = next((case / "reports").glob("*-report.md"))
    clean = report.read_text(encoding="utf-8")
    for line in ("The cashier is stealing from the till.", question):
        report.write_text(clean + f"\n{line}\n", encoding="utf-8")
        checked = review_report.review_case_deliverables(case_dir=case, markdown_only=True, allow_open_tasks=True, log_review=False)
        assert "accusatory_language" in {e["kind"] for e in checked["errors"]}, line
    with pytest.raises(cases.CaseError, match="accusatory"):
        cases.upsert_task_record(case, task_id="x", title="Ask why the cashier is stealing", status="pending")


@pytest.mark.parametrize(("text", "business", "found"), [
    ("July sales at Oak Forge Ltd were 3,000.", "Oak Forge Ltd", ""),
    ("The forge used more gas in July.", "", ""),
    ("Income from forging work rose.", "", ""),
    ("The clerk may forge invoices.", "", "forge"),
    ("Forging Invoices is a risk here.", "Oak Forge Ltd", "Forging"),
    ("He may forge the approval.", "Oak Forge Ltd", "forge"),
    ("A kickback was paid in July.", "Kickback", "kickback"),
])
def test_forge_is_a_trade_or_a_name_unless_a_record_is_forged(text: str, business: str, found: str) -> None:
    assert cases.accusatory_term(text, business) == found


def test_companies_with_other_alphabets_do_not_share_an_id_or_a_case(home: Path) -> None:
    root, records = home / "ws", home / "records"

    def opened(business: str) -> Path:
        return cases.company_case(root, business, "2026-07", question="Sales?", records=records)

    names = ["株式会社山田", "مؤسسة النور", "Магазин 24", "Аптека 24", "Café Nord", "Example Traders"]
    folders = [opened(name) for name in names]
    assert len(set(folders)) == len(names) and folders[-1].name == "example-traders-2026-07"
    assert [opened(name) for name in names] == folders
    # An id that another company already has is not reused. The company that has it keeps it.
    FinDetStateStore(root).upsert_company(company_id="24", name="Магазин 24", default_currency="")
    assert cases.company_id_for("Магазин 24") == "24"
    assert cases.company_id_for("Аптека 24") not in {"24", "", cases.company_id_for("Больница 24")}
    assert cases.company_id_for("Example Traders") == "example-traders"


def test_case_folder_from_an_earlier_version_is_used_only_for_its_own_business(home: Path) -> None:
    root, records = home / "ws", home / "records"
    assert _ask(home, business="株式会社山田")["passed"]
    older = _case(home, "company-2026-07")
    if not older.exists():
        shutil.move(str(next((root / "findet-cases").glob("company-*"))), older)
    assert cases.company_case(root, "株式会社山田", "2026-07", question="Sales?", records=records) == older
    assert cases.company_case(root, "مؤسسة النور", "2026-07", question="Sales?", records=records) != older


# --- Moved work, several months and several chats ---------------------------------------------------------------------

def test_moved_workspace_keeps_its_checked_answers_and_an_edited_one_is_named(home: Path, monkeypatch: Any) -> None:
    assert (first := _ask(home))["passed"], first
    (home / "ws").rename(home / "moved")
    monkeypatch.setenv("FINDET_WORKSPACE", str(home / "moved"))
    assert _ask(home, question="What did we sell in July?")["passed"]
    case = home / "moved" / "findet-cases" / "example-traders-2026-07"
    saved = next(p for p in (case / "working").glob("answer-*.json") if "What were July sales?" in p.read_text(encoding="utf-8"))
    saved.write_bytes(saved.read_bytes().replace(b"3000.00", b"8000.00"))
    text = _problems(_ask(home, question="What did we sell in July?"))
    assert "edited after it was checked" in text and "'What were July sales?'" in text


def test_moved_company_store_is_used_again_and_nothing_is_half_written_before_that(home: Path, monkeypatch: Any) -> None:
    case = _scoped(home)
    cases.upsert_task_record(case, task_id="vat", title="Send VAT return", status="pending")
    (home / "ws").rename(home / "moved")
    root = home / "moved"
    monkeypatch.setenv("FINDET_WORKSPACE", str(root))
    case = root / "findet-cases" / "acme-2026-07"
    with pytest.raises(cases.CaseError, match="Nothing was changed"):
        cases.upsert_task_record(case, task_id="vat", title="Send VAT return", status="done", outcome="Filed")
    assert cases.read_json(case / "tasks.json")["tasks"][0]["status"] == "pending"
    assert cases.rebind_company_store(case, root) == "rebound" and cases.rebind_company_store(case, root) == ""
    cases.upsert_task_record(case, task_id="vat", title="Send VAT return", status="done", outcome="Filed")
    assert cases.read_json(case / "tasks.json")["tasks"][0]["status"] == "done"
    assert (FinDetStateStore(root).saved_case(case.name) or {})["case_dir"] == str(case.resolve())


def test_store_that_does_not_hold_this_case_is_never_adopted(home: Path, monkeypatch: Any) -> None:
    _scoped(home)
    root = home / "other"
    shutil.copytree(home / "ws" / "findet-cases", root / "findet-cases")
    monkeypatch.setenv("FINDET_WORKSPACE", str(root))
    FinDetStateStore(root).upsert_company(company_id="acme", name="Acme Ltd", default_currency="GBP")
    case = root / "findet-cases" / "acme-2026-07"
    before = (case / "evidence-manifest.json").read_bytes()
    assert cases.rebind_company_store(case, root) == "missing"
    assert (case / "evidence-manifest.json").read_bytes() == before


def test_next_continues_the_latest_month_of_one_business_and_shows_what_is_overdue(home: Path) -> None:
    for month in ("2026-05", "2026-06", "2026-07"):
        _table(home, "sales.csv", 1000, 2000, month=month)
        (home / "records" / "sales.csv").rename(home / "records" / f"{month}.csv")
        assert _ask(home, f"{month}.csv", f"What were sales in {month}?", month=month)["passed"]
    cases.upsert_task_record(_case(home, "example-traders-2026-06"), task_id="rent", title="Pay rent", status="pending", due_at="2026-08-05T09:00:00+05:30")
    view = FinanceOperations(home / "ws").context(brief=True)
    assert view["workspace_memory"]["active_case"]["period"] == "2026-07"
    assert view["handoff"]["latest_checked_answer"]
    history = view["handoff"]["department_history"]
    assert history["status"] == "not_tracked" and history["period"] == "2026-07"
    assert history["roles"] == {} and "run supported checks" in history["next"]
    assert [(i["id"], i["due"]) for i in view["handoff"]["items"]] == [("rent", True)]
    # A second business is still a question for the owner, with the newest month and the open work beside each name.
    assert _ask(home, "2026-07.csv", business="Oak Forge Ltd")["passed"]
    choice = FinanceOperations(home / "ws").context(brief=True)
    assert choice["status"] == "select_case"
    assert {(c["business"], c["period"], c["open_tasks"], c.get("next_deadline")) for c in choice["workspace_memory"]["cases"]} == {
        ("Example Traders", "2026-07", 1, "2026-08-05T09:00:00+05:30"), ("Oak Forge Ltd", "2026-07", 0, None)}


def test_two_chats_open_one_case_and_a_cut_short_start_is_finished(home: Path, monkeypatch: Any) -> None:
    root, records = home / "ws", home / "records"

    def opened(question: str, business: str = "Example Traders") -> Path:
        return cases.company_case(root, business, "2026-07", question=question, records=records)

    with ThreadPoolExecutor(4) as pool:
        assert len(set(pool.map(opened, ("a?", "b?", "c?", "d?")))) == 1
    write = cases._atomic_write_json

    def stops(path: Path, *rest: Any, **more: Any) -> None:
        if path.name == "evidence-manifest.json":
            raise OSError("power cut")
        write(path, *rest, **more)

    monkeypatch.setattr(cases, "_atomic_write_json", stops)
    pytest.raises(OSError, opened, "First question?", "Late Bakery")
    monkeypatch.setattr(cases, "_atomic_write_json", write)
    case = opened("Second question?", "Late Bakery")
    assert cases.read_json(case / "evidence-manifest.json")["case_meta"]["concern"] == "First question?"
    # A lost manifest in a case that already holds work is not rebuilt as if the case were new.
    assert _ask(home, business="Late Bakery")["passed"]
    journal = case / "investigation-log.jsonl"
    journal.write_text(journal.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")
    (case / "evidence-manifest.json").unlink()
    with pytest.raises(cases.CaseError, match="already contains"):
        opened("Third question?", "Late Bakery")


# --- Decisions and search ---------------------------------------------------------------------------------------------

def test_owner_can_change_a_no_to_a_yes_but_an_older_yes_cannot(home: Path) -> None:
    case = _scoped(home)
    source = _register(case, _table(home))["evidence_id"]
    proposed = ("finance_decisions.py", "propose", "--case-dir", case, "--key", "loan", "--title", "Take the loan", "--action", "Ask the bank",
                "--owner-role", "Owner", "--due-date", "2026-08-10", "--evidence-id", source)
    decision = _run(*proposed)["decision_id"]

    def said(status: str, note: str) -> str:
        return str(cases.record_user_input(case, kind="approval", request_key=note.replace(" ", "-").replace(",", ""), text=json.dumps(
            {"decision_id": decision, "status": status, "note": note}))["id"])

    def record(reference: str, expected: int = 0) -> dict[str, Any]:
        return _run("finance_decisions.py", "record", "--case-dir", case, "--approval-ref", reference, expected=expected)

    early_yes, no = said("accepted", "Yes"), said("rejected", "Not now")
    assert record(no)["status"] == "rejected"
    assert "declined this after" in record(early_yes, 2)["error"]
    again = _run(*proposed)
    assert again["decision_status"] == "rejected" and "changed their mind" in again["note"]
    assert record(said("accepted", "Changed my mind, go ahead"))["status"] == "accepted"
    assert _run(*proposed)["decision_status"] == "accepted"
    with FinDetStateStore(home / "ws")._connect() as conn:
        kept = [r[0] for r in conn.execute("SELECT user_decision FROM decision_outcomes WHERE decision_id=? ORDER BY rowid", (decision,))]
    assert kept[-2:] == ["rejected", "accepted"]


def test_search_ignores_capital_letters_in_every_alphabet(home: Path) -> None:
    case = _scoped(home)
    for topic, text in (("suppliers/a", "Überweisungen an Müller erst nach Lieferschein"), ("suppliers/b", "Поставщик Ромашка требует предоплату")):
        _run("finance_memory.py", "note", "--case-dir", case, "--topic", topic, "--kind", "proposal", "--text", text,
             "--owner", "Finance", "--next-check", "Next run")
    for word, count in (("überweisungen", 1), ("MÜLLER", 1), ("поставщик", 1), ("LIEFERSCHEIN", 1), ("аптека", 0)):
        assert len(_run("finance_memory.py", "recall", "--case-dir", case, "--search", word)["history"]) == count, word


# --- The whole path from a question, a rule or a reindex --------------------------------------------------------------

def test_rule_is_saved_in_any_script_and_never_shown_to_another_company(home: Path) -> None:
    def told(business: str, rule: str, said: str = "") -> dict[str, Any]:
        return quick_answer.run({
            "question": f"What were July sales? {said or rule}", "business": business, "period": "2026-07", "currency": "INR",
            "records": str(home / "records"), "answer": "July sales were {Sales}.", "remember": {"sales": rule},
            "figures": [{"label": "Sales", "from": "sales.csv", "sum": "Amount_INR"}]})

    english = "Never count gift cards as sales"
    for business in ("Магазин 24", "Ромашка", "Café Nord", "Acme Ltd"):
        assert told(business, english)["passed"], business
        assert _ask(home, business=business)["owner_rules"][0]["rule"] == english, business
    for business in ("Аптека 24", "株式会社山田"):
        other = _ask(home, business=business)
        assert other["passed"] and "owner_rules" not in other, business
    chinese = "以后现金只算银行余额"
    assert told("株式会社山田", chinese)["remembered"][0]["rule"] == chinese
    assert "not the owner's words" in _problems(told("株式会社山田", "以后现金不算银行余额", chinese))
    assert "copy the owner's sentence" in _problems(told("株式会社山田", "现金"))


def test_reindex_reconnects_a_moved_company_or_says_that_its_store_is_missing(home: Path, monkeypatch: Any) -> None:
    _scoped(home)
    (home / "ws").rename(home / "moved")
    root = home / "moved"
    monkeypatch.setenv("FINDET_WORKSPACE", str(root))
    assert _run("workspace_memory.py", "reindex")["cases"][0]["company_store"] == "rebound"
    assert Path(_run("finance_operations.py", "next", "--brief")["workspace_memory"]["active_case"]["store_dir"]) == root
    root.rename(home / "again")
    monkeypatch.setenv("FINDET_WORKSPACE", str(home / "again"))
    (home / "again" / "findet_state.sqlite3").rename(home / "elsewhere.sqlite3")
    found = _run("workspace_memory.py", "reindex")["cases"][0]
    assert found["company_store"] == "missing" and "not in this workspace" in found["warning"]


def test_replaced_file_does_not_keep_the_month_out_of_date(home: Path) -> None:
    assert _ask(home)["passed"]
    path = _table(home, "sales.csv", 1000, 2500)

    def alerts() -> int:
        return int(FinanceOperations(home / "ws").context(brief=True)["handoff"]["evidence_alerts"])

    assert alerts() == 1
    _register(_case(home), path, "--corrected-version", "--description", "Owner confirmed the correction.")
    assert alerts() == 0
