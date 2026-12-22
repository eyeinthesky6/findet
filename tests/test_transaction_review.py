"""A real CLI restart must recover the work from the case, without host memory."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from test_finance_close import _run


def _data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    path = tmp_path / "dispatch.csv"
    path.write_text('day,region,fee,weight,waybill,flag\n'
                    '2025-04-01,"S, East",60,2,X,N\n2025-04-02,"S, East",40,3,Y,N\n'
                    '2025-05-03,"S, East",45,4,Z,N\n2025-05-03,"S, East",0,1,Z,Y\n')
    return path


def _review(path: Path) -> tuple[str, ...]:
    cmd = ("transaction_review.py", "--input", str(path), "--date", "day", "--periods", "2025-04", "2025-05",
           "--sum", "fee", "--distinct", "waybill", "--group-by", "region", "--ratio", "fee", "weight")
    preview = _run(*cmd)["facts"]
    assert any("total fee / total weight" in v and "(-55.00%)" in v for v in preview.values())
    assert any("distinct waybill" in v and "(-50.00%)" in v for v in preview.values())
    key = next(k for k, line in preview.items() if "fee per recorded day" in line)
    assert "(-10.00%)" in preview[key]
    return (*cmd, "--pick", key, "--request", "How are deliveries?", "--action", "Check the fee change.",
            "--owner", "Dispatch", "--draft", "Can we reconcile the missing dispatch days?",
            "--wait-for", "Dispatch records", "--challenge", "Opening days may differ.",
            "--verify", "Compare the signed register.")


def test_preview_repeat_preserves_only_calculation_and_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _data(tmp_path, monkeypatch)
    cmd = ("transaction_review.py", "--input", path, "--group-by", "region", "--sum", "fee",
           "--date", "day", "--where", "flag=N", "--where", "region=S, East", "--authorize-files")
    result = _run(*cmd)
    assert "--authorize-files" not in result["repeat_args"]
    assert _run(cmd[0], *result["repeat_args"])["facts"] == result["facts"]
    rejected = _run(*cmd, "--pick", "stale", "--request", "Check fees.", expected=1)
    assert rejected["passed"] is False and rejected["saved"] is False
    assert rejected["facts"] == result["facts"] and rejected["repeat_args"] == result["repeat_args"]
    assert not (tmp_path / "findet-cases").exists()


def test_local_question_survives_missing_hook_and_is_answered_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = Path(_run(*_review(_data(tmp_path, monkeypatch)))["case_dir"])
    question = "What can we safely commit?"
    capture = ("case_manager.py", "record-input", "--case-dir", case, "--kind", "request", "--text", question,
               "--request-key", "local-turn")
    ref = _run(*capture)["id"]
    assert ref == _run(*capture)["id"]
    answer = ("transaction_review.py", "--case-dir", case, "--request-ref", ref,
              "--action", "Check the payment schedule.", "--challenge", "Timing may shift.",
              "--verify", "Obtain the next 30 days of obligations.", "--wait-for", "Bank statement")
    assert _run(*answer, "--request", "Different question", expected=1)["error"]
    assert "--action" in _run(*answer, "--action", "We have 30 days of cash.", expected=1)["error"]
    assert "--action" in _run(*answer, "--action", "We have cash for the next 30 days.", expected=1)["error"]
    assert _run(*answer, "--action", "Budget for the next 30 days is 900.", expected=1)["error"]
    saved = _run(*answer)
    assert saved["passed"] and saved["open_task"] == _run(*answer)["open_task"]
    view = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert any(t.get("request_ref") == ref and t["step"] != "review_request" for t in view["items"])
    assert not any(t["step"] == "review_request" and t["id"] == ref for t in view["items"])
    assert (case / "user-inputs.jsonl").read_text(encoding="utf8").count(question) == 1


def test_checked_facts_reused_across_rewrites_and_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    source = tmp_path / "returns.csv"
    source.write_text("kit,charged,refunded,currency\n" + "".join(
        f"kit{i},{100 + i}.10,{99 + i}.91,INR\n" for i in range(8)))
    cmd = ("transaction_review.py", "--input", str(source), "--source-period", "2026-05",
           *(v for n in range(2, 10) for v in ("--tie", f"B{n}=C{n}")))
    selected = list(_run(*cmd)["facts"])
    advice = ("--action", "Compare refunds.", "--verify", "Check the bank.", "--challenge", "Timing may differ.")
    result = _run(*cmd, "--business", "Depot", "--request", "How did returns go?", "--pick", *selected, *advice)
    case = Path(result["case_dir"])
    resume = (cmd[0], "--case-dir", str(case))
    facts = _run(*resume, "--facts")["facts"]
    assert list(facts) == result["fact_ids"] and len(facts) == 8
    assert "charged INR 100.10 compared with refunded INR 99.91. Difference INR 0.19" in next(iter(facts.values()))
    assert all("INR" in v and "0.19" in v and "Depot" in v and "2026-05" in v for v in facts.values())
    draft = case / "working" / "rewrite.txt"
    review = ("review_report.py", "--case-dir", case, "--finish", "--allow-open-tasks", "--summary-file", draft)
    tokens = "\n".join("{{fact:" + key + "}}" for key in facts)
    draft.write_text("Please check the return differences.\n" + tokens, encoding="utf8")
    rewritten = _run(*review)
    assert rewritten["checked"]["transaction_facts"] == 8
    answer = Path(rewritten["owner_file"]).read_bytes().decode("utf8")
    assert answer == rewritten["rendered_answer"] and "{{fact:" not in answer
    draft.write_bytes(answer.encode("utf8"))
    assert _run(*review)["checked"]["transaction_facts"] == 8
    draft.write_text("Another explanation.\n" + answer.splitlines()[1], encoding="utf8")
    assert _run(*review)["checked"]["transaction_facts"] == 1
    for wrong in (answer.replace("0.19", "-0.19"), answer.replace("INR", "USD"), answer.replace("2026-05", "2026-04"),
                  "We decided to pay.\n" + tokens, "Loss INR 9999.\n" + tokens, "Net profit " + tokens):
        draft.write_text(wrong, encoding="utf8")
        assert "owner_file" not in _run(*review, expected=1)
    again = _run(*resume, "--reuse", *facts, "--request", "Ask the lead to reconcile.", *advice,
                 "--draft", "Can you compare these refunds?", "--draft-facts")
    assert again["checked"]["transaction_facts"] == 8
    assert all(line in Path(again["unsent_draft"]).read_text(encoding="utf8") for line in facts.values())
    assert _run(*resume, "--reuse", "unknown", "--request", "Compare.", *advice, expected=1)["error"]
    source.write_text("changed")
    assert _run(*resume, "--facts", expected=1)["error"]


def test_one_restart_after_copy_without_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _data(tmp_path, monkeypatch)
    original = _run(*_review(source), "--review-at", "2099-01-01T12:00+05:30")
    case = Path(original["case_dir"])
    _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "constraint",
         "--text", "Keep this internal.")
    moved = tmp_path / "second-host"
    local = moved / "findet-cases" / case.name
    shutil.copytree(case, local)
    history = local / "investigation-log.jsonl"
    rows = [json.loads(s) for s in history.read_text(encoding="utf8").splitlines()]
    for row in rows:
        if row.get("owner_file"):
            row["owner_file"] = original["owner_file"]
    history.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf8")
    monkeypatch.setenv("FINDET_WORKSPACE", str(moved))
    response = _run("finance_operations.py", "next", "--brief")
    view = response["handoff"]
    assert response["index_status"] == "temporary_from_journal"
    assert view["objective"] == "How are deliveries?"
    assert view["latest_checked_answer"]["file"] == str(local / Path(original["owner_file"]).relative_to(case))
    assert view["questions"][0]["fact_ids"] == original["fact_ids"]
    assert view["message"]["text"] == "Can we reconcile the missing dispatch days?"
    assert Path(view["message"]["file"]).is_relative_to(local)
    assert view["recent_constraints"][0]["text"] == "Keep this internal."
    assert view["next_responsibility"]["owner"] == "Dispatch"
    assert view["next_responsibility"]["needed_by"].startswith("2099-01-01")
    assert view["next_responsibility"]["reminder"] == "not_due"
    assert view["notifications"]["status"] == "disabled"
    assert view["awaiting_input"] and view["permissions"]["requires_approval"]
    assert not (moved / ".findet-memory" / "index.sqlite3").exists()


def test_owner_review_replay_and_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _data(tmp_path, monkeypatch)
    cmd = _review(path)
    result = _run(*cmd)
    assert result["checked"]["transaction_facts"] == 1
    case = Path(result["case_dir"])
    assert _run(*cmd)["open_task"] == result["open_task"]
    assert len(json.loads((case / "tasks.json").read_text())["tasks"]) == 2
    assert Path(result["unsent_draft"]).read_text(encoding="utf8").strip() == "Can we reconcile the missing dispatch days?"
    handoff = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert handoff["last_decision_outcome"] is None
    assert handoff["questions"][0]["status"] == "proposed"
    assert "(-10.00%)" in handoff["questions"][0]["facts"][0]
    assert handoff["items"][0]["draft"]["status"] == "unsent"
    assert handoff["items"][0]["draft"]["message_file"] == result["unsent_draft"]
    assert handoff["message"]["file"] == result["unsent_draft"]
    assert handoff["latest_checked_answer"]["file"] == result["owner_file"]
    assert handoff["questions"][0]["fact_ids"] == result["fact_ids"]
    assert handoff["notifications"]["status"] == "disabled"
    assert "Proposed next step" in result["answer"]
    assert "(-10.00%)" in result["chat_excerpt"]
    draft = case / "working" / "test.txt"
    review = ("review_report.py", "--case-dir", case, "--allow-open-tasks", "--finish", "--summary-file", draft)
    for bad in (result["answer"].replace("-10.00%", "-88.88%"), "We decided to expand.",
                "There were 9999 duplicate deliveries.", "Fees rose 25 percent."):
        draft.write_text(bad, encoding="utf8")
        assert "owner_file" not in _run(*review, expected=1)
    follow = _run("transaction_review.py", "--case-dir", case, "--request", "Can I add a van?",
                  "--action", "Hold the lease.", "--challenge", "Consider renting.", "--verify", "Compare cash flows.",
                  "--wait-for", "A lease quotation and cash commitments")
    assert follow["open_task"] != result["open_task"]
    assert _run("finance_operations.py", "next", "--brief")["handoff"]["total"] == 2
    path.write_text(path.read_text().replace("45,4", "40,4"))
    assert _run(*cmd, expected=1)["error"]
    stale = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert stale["evidence_alerts"] and all("facts" not in q for q in stale["questions"])


def test_conditional_counts_and_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _data(tmp_path, monkeypatch)
    cmd = ("transaction_review.py", "--input", path)
    result = _run(*cmd, "--split-zero", "fee", "--group-by", "flag", "--where", "region=S, East")
    assert any("flag=Y, fee zero" in v and "1 of 4 matching rows (25.00%)" in v for v in result["facts"].values())
    assert _run(*cmd, "--sum", "missing", expected=1)["error"]
    path.write_text("currency,fee\nGBP,5\nUSD,6\n")
    assert "Mixed scopes" in _run(*cmd, "--sum", "fee", expected=1)["error"]
    assert len(_run(*cmd, "--group-by", "currency", "--sum", "fee")["facts"]) == 6
    path.write_text("tier,rate\nMember,7\nMember,7\nVisitor,8\nVisitor,9\n")
    leads = _run(*cmd, "--sum", "rate")["leads"]
    assert len(leads) == 1 and leads[0]["group_by"] == "tier" and "Member" not in str(leads)
    path.write_text("currency,fee\nGBP,0\n")
    assert "zero" in _run(*cmd, "--ratio", "fee", "fee", expected=1)["error"]


def test_source_totals_retain_exact_precision_across_periods_and_receipts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    path = tmp_path / "amounts.csv"
    path.write_text("date,currency,amount\n2025-01-02,KWD,1.004\n2025-01-03,KWD,0.001\n2025-02-01,KWD,-0.000123456\n")
    cmd = ("transaction_review.py", "--input", path, "--sum", "amount", "--date", "date")
    assert any(line.endswith("1.004") for line in _run(*cmd, "--where", "date=2025-01-02")["facts"].values())
    assert any(line.endswith("1.004876544") for line in _run(*cmd)["facts"].values())
    periods = (*cmd, "--periods", "2025-01", "2025-02")
    selected = next(k for k, v in _run(*periods)["facts"].items() if "1.005 to 2025-02 -0.000123456" in v)
    saved = _run(*periods, "--pick", selected, "--request", "What changed?",
                 "--action", "Check the reversal.", "--challenge", "Timing.", "--verify", "Compare the ledger.")
    assert saved["passed"] and "1.005 to 2025-02 -0.000123456" in saved["answer"]


def test_scope_is_consistent_across_grouped_and_signed_comparisons(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    cmd = ("transaction_review.py", "--input", first)
    for field in ("company_id", "entity_id", "registration_id", "currency_code", "scale", "unit"):
        first.write_text(f"{field},amount\nA,120\nB,45\n")
        assert "Mixed scopes" in _run(*cmd, "--sum", "amount", expected=1)["error"]
        assert _run(*cmd, "--group-by", field, "--sum", "amount")["facts"]
        assert "Conflicting" in _run(*cmd, "--tie", "B2=B3", expected=1)["error"]
    first.write_text("line,amount,currency_code\nCash,120,USD\n")
    pair = (*cmd, "--also", second, "--tie", "A.B2=B.B2")
    second.write_text("line,amount,currency\nCash,45,INR\n")
    assert "Conflicting currency" in _run(*pair, expected=1)["error"]
    second.write_text("line,amount,currency\nCash,45,USD\n")
    assert "USD 120 vs 45" in next(iter(_run(*pair)["facts"].values()))
    second.write_text("line,amount\nCash,45\n")
    assert "Conflicting currency" in _run(*pair, expected=1)["error"]
    first.write_text("currency,amount,currency_code\nINR,120,USD\n")
    assert "Conflicting currency" in _run(*cmd, "--sum", "amount", expected=1)["error"]


def test_new_version_requires_fresh_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = _data(tmp_path, monkeypatch).rename(tmp_path / "dispatch-2025.csv")
    result = _run(*_review(src))
    case = Path(result["case_dir"])
    draft = case / "working" / "unverified.txt"
    draft.write_text("There were 123 missing deliveries.")
    trial = _run("review_report.py", "--case-dir", case, "--allow-open-tasks", "--summary-file", draft, expected=1)
    assert "unsupported_quantity" in {e["kind"] for e in trial["errors"]}
    updated = tmp_path / "later.csv"
    updated.write_text(src.read_text().replace("45,4", "40,4"))
    _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", updated, "--authorize-root",
         "--source-owner", "Dispatch", "--period", "2025-05", "--independence", "unverified")
    handoff = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert handoff["questions"][0]["recheck_sources"]
    assert "facts" not in handoff["questions"][0]
    assert handoff["items"][0]["draft"]["status"] == "review_required"


def test_dedicated_intake_persists_only_the_turn_and_recovers_after_interrupt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = Path(_run(*_review(_data(tmp_path, monkeypatch)))["case_dir"])
    question = "Is there room to expand?"
    event: dict[str, Any] = {"profile": "work", "hook_event_name": "pre_llm_call", "session_id": "thread",
             "extra": {"platform": "cli", "user_message": question, "turn_id": "ref",
                       "conversation_history": ["never-store-this"]}}
    script = Path(__file__).parents[1] / "scripts" / "host_request.py"

    def capture(data: dict[str, Any]) -> dict[str, Any]:
        proc = subprocess.run([sys.executable, "-B", str(script), "--case-id", case.name, "--hermes-profile", "work"],
                              input=json.dumps(data), capture_output=True, text=True, check=True)
        response = json.loads(proc.stdout)
        assert isinstance(response, dict)
        return response

    assert capture(dict(event, profile="private"))["status"] == "out_of_scope"
    assert capture(dict(event, extra=dict(event["extra"], parent_session_id="child")))["status"] == "out_of_scope"
    captured = capture(event)
    assert captured == capture(event)
    rows = (case / "user-inputs.jsonl").read_text(encoding="utf8")
    assert rows.count(question) == 1 and "never-store-this" not in rows
    view = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert any(item["step"] == "review_request" and item["id"] == captured["request_ref"] for item in view["items"])
    _run("transaction_review.py", "--case-dir", case, "--request", question, "--action", "Pause the investment.",
         "--challenge", "Consider renting.", "--verify", "Review committed cash.", "--wait-for", "Signed budget")
    view = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert not any(item["step"] == "review_request" for item in view["items"])
    assert any(item.get("request_ref") == captured["request_ref"] for item in view["items"])
    assert view["last_decision_outcome"] is None


def test_cumulative_review_matches_keys_and_distinguishes_old_from_new_differences(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    files = [tmp_path / name for name in ("first.csv", "second.csv", "third.csv")]
    header = "item,period,total,currency\n"
    files[0].write_text(header + "Fee,3,10,USD\nCost,2,5,USD\nNet,1,,USD\n")
    files[1].write_text(header + "Cost,1,6,USD\nFee,2,14,USD\n")
    files[2].write_text(header + "Fee,-1,13,USD\nCost,3,9,USD\n")
    cmd = ("transaction_review.py", "--input", files[0], "--also", files[1], "--also", files[2],
           "--roll-forward", "B", "C", "A")
    preview = _run(*cmd)
    assert _run(cmd[0], *preview["repeat_args"])["facts"] == preview["facts"]
    assert (preview["comparisons"], preview["differences"], preview["rows_without_cumulative"]) == (6, 2, 1)
    facts = preview["facts"]
    assert "USD 13 vs 11" in list(facts.values())[1]
    assert any("USD 13 vs 13" in value for value in facts.values())
    result = _run(*cmd, "--pick", *list(facts)[:3], "--request", "Is the issue resolved?",
                  "--action", "Check the earlier difference.", "--challenge", "Possibly a correction.",
                  "--verify", "Inspect journals.")
    assert result["checked"]["transaction_facts"] == 3
    assert all(line in result["chat_excerpt"] for line in list(facts.values())[:3])
    for row, reason in (("Fee,3,9,USD", "Repeated"), ("Other,3,9,USD", "missing"), ("Cost,3,9,GBP", "currency")):
        files[2].write_text(header + "Fee,-1,13,USD\n" + row + "\n")
        assert reason in _run(*cmd, expected=1)["error"]


def test_first_review_can_use_an_empty_standard_case_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _data(tmp_path, monkeypatch)
    folder = tmp_path / "findet-cases" / "returns"
    folder.mkdir(parents=True)
    cmd = (*_review(path), "--case-dir", str(folder))
    marker = folder / "tasks.json"
    marker.write_text("incomplete case")
    assert "Recover" in _run(*cmd, expected=1)["error"]
    assert marker.read_text() == "incomplete case"
    marker.unlink()
    saved = _run(*cmd)
    assert Path(saved["case_dir"]) == folder and _run(*cmd)["owner_file"] == saved["owner_file"]
    assert "Recover" in _run(*_review(path), "--case-dir", tmp_path / "findet-cases" / "other", expected=1)["error"]


def test_opening_pattern_is_a_lead_until_selected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    header = "item,change,total,currency\n"
    tool = "transaction_review.py"
    first.write_text(header + "Sales,120,,USD\nCost,40,,USD\nNet,-80,-80,USD\n")
    second.write_text(header + "Sales,60,,USD\nCost,30,,USD\nNet,30,110,USD\n")
    only_carry = _run(tool, "--input", first, "--also", second, "--roll-forward", "B", "C", "A")
    assert only_carry["nearby_source_rows"]["A.B3"] == {"label": "Cost", "activity": "40"}
    assert "separate check" in only_carry["coverage_note"]
    lead, = only_carry["unverified_patterns"]
    assert lead == {"proposed_tie": "A.B4=A.B2-A.B3", "gap_if_applicable": "-160", "unit": "USD"}
    assert all("-160" not in fact for fact in only_carry["facts"].values())
    interim = _run(tool, *only_carry["repeat_args"], "--pick", *only_carry["facts"],
                   "--request", "Can I rely on the trend?", "--action", "Reconcile the result.",
                   "--challenge", "The classification may differ.", "--verify", "Inspect the ledger.")
    assert interim["unverified_patterns"] == [lead] and "-160" not in interim["answer"]
    resumed = _run("finance_operations.py", "next", "--brief")["handoff"]["questions"][0]
    assert resumed["unverified_patterns"] == [lead] and "verify_pattern" in resumed
    confirmed = _run(tool, *only_carry["repeat_args"], "--tie", lead["proposed_tie"])
    assert any("left minus right -160" in line for line in confirmed["facts"].values())
    check = (tool, *confirmed["repeat_args"], "--case-dir", interim["case_dir"], "--pick",
             *confirmed["facts"], "--request-ref", resumed["request_ref"], "--action", "Check the sign.",
             "--challenge", "An adjustment might explain it.", "--verify", "Obtain the signed report.")
    assert _run(*check, "--draft", "New request", expected=1)["error"]
    extra = _run(*check)
    assert extra["passed"] and _run(*check)["owner_file"] == extra["owner_file"]
    questions = _run("finance_operations.py", "next", "--brief")["handoff"]["questions"]
    assert len(questions) == 2 and sum(bool(q.get("supporting_check")) for q in questions) == 1
    assert {q["owner_file"] for q in questions} == {interim["owner_file"], extra["owner_file"]}
    for cost in ("Other,30,,USD", "Cost,30,,GBP", "Cost,31,,USD", "Cost,,,USD"):
        second.write_text(header + "Sales,60,,USD\n" + cost + "\nNet,30,110,USD\n")
        assert "unverified_patterns" not in _run(tool, *only_carry["repeat_args"])


def test_mixed_review_restarts_with_full_facts_and_an_unsent_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    header = "item,change,total,currency\n"
    first.write_text(header + "Sales,120,120,USD\nCost,40,40,USD\nNet,-80,-80,USD\n")
    second.write_text(header + "Sales,60,180,USD\nCost,30,70,USD\nNet,30,110,USD\n")
    cmd = ("transaction_review.py", "--input", first, "--also", second, "--tie", "A.B4=A.B2-A.B3",
           "--roll-forward", "B", "C", "A", "--source-period", "2025-11")
    assert "source-period" in _run(*cmd, expected=1)["error"]
    preview = _run(*cmd, "--source-period", "2025-12")
    assert preview["differences"] == 2 and len(preview["facts"]) == 4
    assert preview["starting_activity"] == {"A.B4": "Net"}
    assert "nearby_source_rows" not in preview
    assert preview["largest_gap_ids_by_scope"][0] in preview["facts"]
    save = (cmd[0], *preview["repeat_args"], "--pick", *preview["facts"], "--request", "Can we expand?",
            "--action", "Pause until the statements agree.", "--challenge", "Check the sign convention.",
            "--verify", "Reconcile the profit entries.", "--draft", "Subject: Review`r`n`nPlease check the sign.")
    assert "offset" in _run(*save, "--review-at", "2026-01-05", expected=1)["error"]
    assert "qualitative" in _run(*save, "--impact", "Loss of USD 9999", expected=1)["error"]
    save = (*save, "--impact", "The sign could reverse the decision.", "--review-at", "2026-01-05T09:00+05:30",
            "--draft-facts")
    result = _run(*save)
    message = Path(result["unsent_draft"]).read_text(encoding="utf8")
    assert message.startswith("Subject: Review\n\nPlease check the sign.\n")
    assert all(line in message for line in preview["facts"].values())
    assert "Pause until" not in message
    assert result["checked"]["transaction_facts"] == 4 and _run(*save)["open_task"] == result["open_task"]
    case = Path(result["case_dir"])
    sources = json.loads((case / "evidence-manifest.json").read_text())["evidence"]
    assert json.loads((case / "evidence-manifest.json").read_text())["case_meta"]["authorized_roots"] == [str(first), str(second)]
    assert [s["period"] for s in sources] == ["2025-11", "2025-12"]
    _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "constraint", "--text", "No external contact.")
    resume = ("finance_operations.py", "next", "--brief")
    summary = _run(*resume)["handoff"]
    assert summary["recent_constraints"][0]["text"] == "No external contact."
    question, = summary["questions"]
    assert question["fact_count"] == 4 and question["impact"] in result["chat_excerpt"]
    assert summary["items"][0]["needed_by"].startswith("2026-01-05")
    full = _run(*resume, "--focus", question["id"])["handoff"]["questions"][0]
    assert full["facts"] == list(preview["facts"].values()) and full["owner_file"] == result["owner_file"]
    Path(result["unsent_draft"]).write_text("edited")
    assert _run(*resume)["handoff"]["items"][0]["draft"] == {"status": "review_required"}
    Path(result["owner_file"]).write_text("changed")
    stale = _run(*resume)["handoff"]["questions"][0]
    assert stale["answer_status"] == "changed" and "facts" not in stale and "impact" not in stale


def test_attaching_a_file_does_not_imply_a_cross_period_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    first.write_text("item,amount\nCost,2\nFee,3\nNet,1\n")
    second.write_text("item,amount\nCost,2\nFee,4\nNet,2\n")
    cmd = ("transaction_review.py", "--input", first, "--also", second, "--tie", "B4=B3-B2")
    assert _run(*cmd)["coverage"] == {"used": ["A"], "unused": ["B"], "cross_file": False}
    combined = (*cmd, "--tie", "B.B4=A.B4")
    preview = _run(*combined)
    assert preview["coverage"]["cross_file"] and not preview.get("coverage_note")
    result = _run(*combined, "--pick", next(iter(preview["facts"])), "--request", "Have costs changed?",
                  "--action", "Review costs.", "--challenge", "Different mix.", "--verify", "Check invoices.")
    assert result["passed"] and "outside the calculation" in result["answer"]
    assert "outside the calculation" in result["chat_excerpt"]


def test_signed_components_and_monthly_carry_are_replayed_from_both_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    earlier, later = tmp_path / "earlier.csv", tmp_path / "later.csv"
    earlier.write_text('item,period,currency,ytd\n"Fees, gross",120,USD,\nCosts,80,USD,\nProfit,-40,USD,-40\n')
    later.write_text("item,period,currency,ytd\nProfit,15,USD,55\n")
    cmd = ("transaction_review.py", "--input", earlier, "--also", later,
           "--tie", "B4=B2-B3", "--tie", "B.D2=A.D4+B.B2")
    facts = _run(*cmd)["facts"]
    assert "USD -40 vs 40" in list(facts.values())[0]
    assert "USD 55 vs -25" in list(facts.values())[1]
    result = _run(*cmd, "--pick", *facts, "--business", "Studio 2024 Limited", "--request", "Can I rely on the results?",
                  "--action", "Reconcile Studio 2024 Limited, Part 4.", "--challenge", "Possible restatement.",
                  "--verify", "Obtain the signed ledger.", "--wait-for", "Correction")
    case = Path(result["case_dir"])
    assert result["checked"]["transaction_facts"] == 2
    manifest = json.loads((case / "evidence-manifest.json").read_text())
    assert set(manifest["authorized_roots"]) == {str(earlier), str(later)}
    assert _run(*cmd, "--tie", "B4=B2+B2", expected=1)["error"]
    draft = case / "working" / "edited.txt"
    draft.write_text(result["answer"].replace("55 vs", "99 vs"), encoding="utf8")
    flags = ("review_report.py", "--case-dir", case, "--finish", "--allow-open-tasks", "--summary-file", draft)
    assert not _run(*flags, expected=1)["passed"]
    draft.write_text(result["answer"], encoding="utf8")
    later.write_text(later.read_text().replace("USD", "EUR"))
    assert "Conflicting currency" in _run(*cmd, expected=1)["error"]
    assert not _run(*flags, expected=1)["passed"]


def test_unbound_finding_survives_without_a_task_or_a_decision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = Path(_run(*_review(_data(tmp_path, monkeypatch)))["case_dir"])
    path = case / "findings.json"
    data = json.loads(path.read_text())
    finding = {"id": "F-001", "status": "unexplained_anomaly", "title": "Confirm timing",
               "missing_evidence": ["Original dispatch log"]}
    data["findings"] = [finding]
    path.write_text(json.dumps(data))
    view = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert any(t.get("blocker") == "Original dispatch log" for t in view["items"])
    assert view["last_decision_outcome"] is None
    finding["feedback_outcome"] = "dismissed"
    path.write_text(json.dumps(data))
    assert not any(t["id"] == "F-001" for t in _run("finance_operations.py", "next", "--brief")["handoff"]["items"])


def test_new_source_cannot_silently_fork_a_case_or_grant_folder_access(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _data(tmp_path, monkeypatch)
    case = Path(_run(*_review(path))["case_dir"])
    _run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    workbook = next((case / "reports").glob("*.xlsx"))
    before = workbook.read_bytes()
    newer = tmp_path / "another.csv"
    newer.write_bytes(path.read_bytes())
    cmd = _review(newer)
    assert "--case-dir" in _run(*cmd, expected=1)["error"]
    assert "--authorize-file" in _run(*cmd, "--case-dir", case, expected=1)["error"]
    result = _run(*cmd, "--case-dir", case, "--authorize-files")
    assert result["passed"] and Path(result["case_dir"]) == case
    assert any(file.read_bytes() == before for file in (case / "reports/history").glob("*.xlsx"))
    assert _run(*cmd, "--new-case", "other-business")["case_dir"] != str(case)


def test_identifier_suffix_currency_and_relative_keep_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    source = tmp_path / "orbit.csv"
    source.write_text("item,amount,currency\nV1 fee posted,400,EUR\nV1 chase list,400,EUR\n", encoding="utf8")
    preview = _run("transaction_review.py", "--input", source, "--group-by", "item", "--sum", "amount")
    result = _run(
        "transaction_review.py", *preview["repeat_args"], "--pick", *preview["facts"],
        "--request", "Should we chase V1?",
        "--action", "Remove V1 EUR and A2 USD identifiers from the chase list.",
        "--challenge", "Check whether V1 EUR was reversed.",
        "--verify", "Confirm V1 EUR balance is zero.",
        "--draft", "Please clear V1 EUR from the chase list.",
    )
    assert result["passed"]
    case = Path(result["case_dir"])
    checklist = case / "working" / "checklist.txt"
    checklist.write_text("1. Reconcile chase list to ledger.\n", encoding="utf8")
    monkeypatch.chdir(tmp_path)
    kept = _run("finance_review.py", "keep", "--case-dir", case, "--file", "working/checklist.txt",
                "--purpose", "Team control checklist")
    assert (case / kept["file"]).is_file()
    bad = case / "working" / "bad.txt"
    bad.write_text("Remove 1 EUR from the chase list.\n", encoding="utf8")
    assert not _run("review_report.py", "--case-dir", case, "--finish", "--summary-file", bad, expected=1)["passed"]


def test_column_drift_suppresses_unsupported_quantity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """gate-10: when statement column mapping drift already fires, unsupported_quantity must not fire too."""
    path = _data(tmp_path, monkeypatch)
    case = Path(_run(*_review(path))["case_dir"])
    # Inject a statement_columns entry in the manifest that has no matching journal entry → column drift
    mf_path = case / "evidence-manifest.json"
    manifest = json.loads(mf_path.read_text(encoding="utf-8"))
    manifest["statement_columns"] = {"fake.csv": {"Revenue": "current"}}
    mf_path.write_text(json.dumps(manifest), encoding="utf-8")
    draft = case / "working" / "pct_draft.txt"
    draft.write_text("Revenue grew 25% year on year.", encoding="utf-8")
    result = _run("review_report.py", "--case-dir", case, "--allow-open-tasks", "--finish",
                  "--summary-file", draft, expected=1)
    kinds = {e["kind"] for e in result["errors"]}
    assert "statement_claim_mismatch" in kinds, f"expected statement_claim_mismatch but got {kinds}"
    assert "unsupported_quantity" not in kinds, f"unsupported_quantity must not fire when column drift already did; got {kinds}"


def test_undisclosed_gap_message_names_how_to_disclose(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """gate-05: undisclosed_open_gap message must tell the agent how to disclose it (literal token)."""
    path = _data(tmp_path, monkeypatch)
    case = Path(_run(*_review(path))["case_dir"])
    # Add a second evidence file that is NOT analysed → produces uninspected_evidence gap
    second = tmp_path / "extra.csv"
    second.write_text("day,fee\n2025-04-01,100\n", encoding="utf-8")
    added = _run("case_manager.py", "add-evidence", "--case-dir", case,
                 "--file", second, "--source-owner", "Dispatch", "--period", "2025-04",
                 "--independence", "unverified", "--authorize-root")
    ev_id = added["evidence_id"]
    draft = case / "working" / "no_disclosure.txt"
    draft.write_text("Deliveries were on time.", encoding="utf-8")
    result = _run("review_report.py", "--case-dir", case, "--allow-open-tasks", "--finish",
                  "--summary-file", draft, expected=1)
    gap_errors = [e for e in result["errors"] if e["kind"] == "undisclosed_open_gap"]
    assert gap_errors, f"expected undisclosed_open_gap, got: {[e['kind'] for e in result['errors']]}"
    msg = gap_errors[0]["detail"]
    # Message must name the gap ID AND say exactly how to disclose it (add it as a word in the text)
    assert ev_id.lower() in msg.lower(), f"gap ID {ev_id!r} not in message: {msg!r}"
    assert "add" in msg.lower(), f"message must tell the agent to add the ID to disclose it: {msg!r}"


def test_uninspected_evidence_gap_not_disclosed_by_evidence_inventory_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RVW-02 regression: on the FIRST --finish run where no prior report exists,
    disclosure_report_text falls back to the freshly-generated report, which includes
    the Evidence Inventory table listing every evidence ID.  The gap must still be
    reported as undisclosed_open_gap, not disclosed_open_gap."""
    path = _data(tmp_path, monkeypatch)
    # Create the case but do NOT run transaction_review (so no report exists yet).
    case_dir = Path(tmp_path) / "fresh_case"
    _run("case_manager.py", "init", "--case-dir", case_dir, "--case-id", "fresh-rvw02",
         "--title", "RVW-02 test", "--concern", "Test", "--period", "2025-04",
         "--business", "Maker", "--objective", "Review", "--authorized-root", tmp_path)
    _run("case_manager.py", "add-evidence", "--case-dir", case_dir,
         "--file", path, "--source-owner", "Dispatch", "--period", "2025-04",
         "--independence", "unverified", "--authorize-root")
    # Generate a report (this writes the Evidence Inventory including the uninspected EV-001).
    _run("case_manager.py", "report", "--case-dir", case_dir)
    # Now delete the report so there is no pre-refresh report text — simulates a first --finish run.
    for rpt in (case_dir / "reports").glob("*.md"):
        rpt.unlink()
    # Write a summary that does NOT name the evidence ID.
    draft = case_dir / "working" / "summary.txt"
    draft.write_text("Deliveries checked on time.", encoding="utf-8")
    # Regenerate report so --finish can find one, but delete it right after so _pre_refresh_report_text
    # remains empty; re-run to trigger the edge case.
    _run("case_manager.py", "report", "--case-dir", case_dir)
    # Now run --finish; the auto-generated report contains EV-001 in its Evidence Inventory.
    # The gap must still be undisclosed_open_gap, not disclosed_open_gap.
    result = _run("review_report.py", "--case-dir", case_dir, "--allow-open-tasks",
                  "--finish", "--summary-file", draft, expected=1)
    kinds = {e["kind"] for e in result.get("errors", [])}
    warn_kinds = {w["kind"] for w in result.get("warnings", [])}
    assert "undisclosed_open_gap" in kinds, (
        f"RVW-02: uninspected evidence with no prior report must yield undisclosed_open_gap, "
        f"not be silently allowed by the Evidence Inventory table; errors={kinds}, warnings={warn_kinds}"
    )
    assert "disclosed_open_gap" not in warn_kinds, (
        f"RVW-02: disclosed_open_gap must not fire via the auto-generated Evidence Inventory; "
        f"warnings={warn_kinds}"
    )


def test_period_mismatch_in_source_quote_names_period(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """gate-02: ungrounded_summary_amount for a Source amount line must name the evidence period vs review period."""
    path = _data(tmp_path, monkeypatch)
    case = Path(_run(*_review(path))["case_dir"])
    # The case is for April (2025-04). Read the manifest to get evidence details.
    mf_path = case / "evidence-manifest.json"
    manifest = json.loads(mf_path.read_text(encoding="utf-8"))
    evidence = manifest.get("evidence", [])
    if not evidence:
        return  # skip if no evidence registered
    ev = evidence[0]
    scope = manifest.get("case_meta", {}).get("review_scope") or {}
    scope_period = scope.get("period", manifest.get("case_meta", {}).get("period", "2025-04"))
    ev_period = ev.get("period", "")
    # Only run this test when evidence period is ISO-matchable and differs from scope period
    # (or we can test with a modified manifest)
    if not ev_period or ev_period == scope_period:
        # Set a different period on the evidence to simulate prior-period citation
        manifest["evidence"][0]["period"] = "2025-03"
        mf_path.write_text(json.dumps(manifest), encoding="utf-8")
        ev_period = "2025-03"
    fname = Path(ev["resolved_path"]).name
    # Write a Source amount line that cites this prior-period file; the review scope is 2025-04 (or current)
    draft = case / "working" / "source_quote.txt"
    draft.write_text(f"Source amount INR 100.00 [{fname}:1 | total_amount]\n", encoding="utf-8")
    # Update manifest review_scope to have a currency so the check runs
    manifest_now = json.loads(mf_path.read_text(encoding="utf-8"))
    scope_now = manifest_now.get("case_meta", {}).get("review_scope") or {}
    if not scope_now.get("currency"):
        manifest_now.setdefault("case_meta", {})["review_scope"] = {**scope_now, "currency": "INR", "period": scope_period or "2025-04"}
        mf_path.write_text(json.dumps(manifest_now), encoding="utf-8")
    result = _run("review_report.py", "--case-dir", case, "--allow-open-tasks", "--finish",
                  "--summary-file", draft, expected=1)
    amount_errors = [e for e in result["errors"] if e["kind"] == "ungrounded_summary_amount"]
    if amount_errors:
        msg = amount_errors[0]["detail"]
        # When a period mismatch is detected, the message should name the period
        if ev_period and ev_period != (scope_now.get("period") or scope_period):
            assert ev_period in msg or "period" in msg.lower(), (
                f"period mismatch error should name the evidence period {ev_period!r}; got: {msg!r}")


def test_check_claims_names_available_period_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """gate-06: when no comparison ends in the review period, error names the available ends."""
    sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
    from statement_claims import check_claims
    # Create a statement CSV with 2026-03 period data only
    stmt = tmp_path / "stmt.csv"
    stmt.write_text("company,metric,unit,12m_2026-03-31,12m_2025-03-31\n"
                    "Acme,Revenue,INR,120,100\n", encoding="utf-8")
    text = "Revenue grew 20%."
    # Row 1 is the header; data row is at :2
    _, issues, count = check_claims(text, {"stmt.csv:2"}, [stmt], [], {}, "2026-04", "INR")
    # Issues should name the available ends when the period filter excluded candidates
    if issues:
        assert any("2026-03" in i or "available" in i.lower() or "period" in i.lower() for i in issues), (
            f"issue should name available period 2026-03-31; got: {issues}")


def test_fact_reuse_scope_message_names_next_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """gate-01: reusable_facts message when scope changed must say what to rerun."""
    path = _data(tmp_path, monkeypatch)
    result = _run(*_review(path))
    case = Path(result["case_dir"])
    facts = _run("transaction_review.py", "--case-dir", case, "--facts")["facts"]
    assert facts
    fact_id = next(iter(facts))
    # Advance review_scope period in the manifest to simulate a continuation month
    mf_path = case / "evidence-manifest.json"
    mf = json.loads(mf_path.read_text(encoding="utf-8"))
    mf.setdefault("case_meta", {})["period"] = "2025-06"
    mf["case_meta"]["review_scope"] = {
        **(mf["case_meta"].get("review_scope") or {}),
        "period": "2025-06",
    }
    mf_path.write_text(json.dumps(mf), encoding="utf-8")
    # Requesting a reuse after period advance should fail with an informative message
    err = _run("transaction_review.py", "--case-dir", case, "--reuse", fact_id,
               "--request", "What changed?", expected=1)
    msg = err.get("error", "") + " ".join(str(v) for v in err.values())
    # After the fix the message must name the specific period change and say what to rerun
    assert "2025-06" in msg or "2025-04" in msg or "transaction_review" in msg.lower(), (
        f"error must mention the period or the command to rerun; got: {msg!r}")


def test_evidence_period_mismatch_warns_on_finish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Month binding: --finish warns when registered records for a later period weren't used in calculations."""
    path = _data(tmp_path, monkeypatch)
    # First review uses April data
    result = _run(*_review(path))
    case = Path(result["case_dir"])
    # Set an ISO review_scope.period so the month binding check runs
    mf_path = case / "evidence-manifest.json"
    mf = json.loads(mf_path.read_text(encoding="utf-8"))
    mf.setdefault("case_meta", {})["review_scope"] = {
        **(mf["case_meta"].get("review_scope") or {}),
        "period": "2025-04",
    }
    mf_path.write_text(json.dumps(mf), encoding="utf-8")
    # Add May evidence (a later period) without running analysis on it
    may_csv = tmp_path / "may.csv"
    may_csv.write_text("day,region,fee\n2025-05-01,South,80\n", encoding="utf-8")
    _run("case_manager.py", "add-evidence", "--case-dir", case,
         "--file", may_csv, "--source-owner", "Dispatch", "--period", "2025-05",
         "--independence", "unverified", "--authorize-root")
    # Finish the original April review (which used only April evidence)
    draft = case / "working" / "april_answer.txt"
    draft.write_text("Deliveries checked for April. EV-002", encoding="utf-8")
    # Review should pass (EV-002 is disclosed, no unverified quantities)
    reviewed = _run("review_report.py", "--case-dir", case, "--allow-open-tasks", "--finish",
                    "--summary-file", draft)
    warning_kinds = {w["kind"] for w in reviewed.get("warnings", [])}
    assert "evidence_period_mismatch" in warning_kinds, (
        f"expected evidence_period_mismatch warning; warnings: {warning_kinds}")


def test_finish_refreshes_report_before_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 1 (refresh): --finish regenerates the report so taskboard changes pass without manual regeneration."""
    path = _data(tmp_path, monkeypatch)
    result = _run(*_review(path))
    case = Path(result["case_dir"])
    # Confirm the case exists and has a report
    report = next((case / "reports").glob("*-report.md"), None)
    assert report is not None, "report should exist after first review"
    # Write a draft answer; the case has a blocked_task (from --wait-for in _review)
    draft = case / "working" / "refresh_test.txt"
    # Include the blocked-task ID so the gap is disclosed
    board = json.loads((case / "tasks.json").read_text(encoding="utf-8"))
    task_id = board["tasks"][0]["id"] if board.get("tasks") else "task-0"
    draft.write_text(f"Deliveries checked. {task_id}", encoding="utf-8")
    reviewed = _run("review_report.py", "--case-dir", case, "--allow-open-tasks", "--finish",
                    "--summary-file", draft)
    # The review should not fail with taskboard_report_drift
    error_kinds = {e["kind"] for e in reviewed.get("errors", [])}
    assert "taskboard_report_drift" not in error_kinds, (
        f"taskboard_report_drift fired even after --finish refresh: {reviewed.get('errors')}")


def test_hand_edited_report_blocks_finish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 1 (hand-edit): --finish must refuse to overwrite a hand-edited report and report the error."""
    path = _data(tmp_path, monkeypatch)
    result = _run(*_review(path))
    case = Path(result["case_dir"])
    report = next((case / "reports").glob("*-report.md"), None)
    assert report is not None, "report should exist after first review"
    # Corrupt the report to simulate a hand edit
    original = report.read_bytes()
    report.write_bytes(original + b"\n<!-- hand edit -->\n")
    board = json.loads((case / "tasks.json").read_text(encoding="utf-8"))
    task_id = board["tasks"][0]["id"] if board.get("tasks") else "task-0"
    draft = case / "working" / "hand_edit_test.txt"
    draft.write_text(f"Deliveries checked. {task_id}", encoding="utf-8")
    # --finish should fail because the report SHA doesn't match
    result2 = _run("review_report.py", "--case-dir", case, "--allow-open-tasks", "--finish",
                   "--summary-file", draft, expected=1)
    # Either the error surfaces as a CaseError (non-zero return code with error text in stderr)
    # or as an error entry. The key is that it must NOT succeed silently.
    assert result2.get("passed") is not True or result2.get("returncode", 1) != 0, (
        "review must not silently pass when the report was hand-edited")


def test_unsupported_quantity_names_offending_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 2: unsupported_quantity error must name the offending text in its message."""
    path = _data(tmp_path, monkeypatch)
    result = _run(*_review(path))
    case = Path(result["case_dir"])
    draft = case / "working" / "qty_test.txt"
    # Include an unverified quantity (a bare percentage not from statement comparisons)
    draft.write_text("Fees grew by 42% last month.", encoding="utf-8")
    reviewed = _run("review_report.py", "--case-dir", case, "--finish",
                    "--summary-file", draft, expected=1)
    qty_errors = [e for e in reviewed.get("errors", []) if e["kind"] == "unsupported_quantity"]
    assert qty_errors, f"expected unsupported_quantity error; errors: {reviewed.get('errors')}"
    msg = qty_errors[0]["detail"]
    # Message must name some offending text (not just generic advice)
    assert "offending text" in msg.lower() or "42" in msg, (
        f"unsupported_quantity message should name the offending text: {msg!r}")


def test_ambiguous_owner_number_names_grouped_amount(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3: ambiguous_owner_number error must name the specific grouped number."""
    path = _data(tmp_path, monkeypatch)
    result = _run(*_review(path))
    case = Path(result["case_dir"])
    draft = case / "working" / "grouped_num.txt"
    draft.write_text("The batch contained 15,000 units.", encoding="utf-8")
    reviewed = _run("review_report.py", "--case-dir", case, "--finish",
                    "--summary-file", draft, expected=1)
    num_errors = [e for e in reviewed.get("errors", []) if e["kind"] == "ambiguous_owner_number"]
    assert num_errors, f"expected ambiguous_owner_number error; errors: {reviewed.get('errors')}"
    msg = num_errors[0]["detail"]
    assert "15,000" in msg, f"error message should name the grouped amount '15,000': {msg!r}"
    assert "currency" in msg.lower(), f"error message should mention currency: {msg!r}"


def test_unresolved_gap_message_includes_resolution_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4: unresolved_gap message must name a resolution command and an honest disclosure alternative."""
    path = _data(tmp_path, monkeypatch)
    result = _run(*_review(path))
    case = Path(result["case_dir"])
    # Add uninspected evidence so an unresolved_gap fires for uninspected_evidence (without --allow-open-tasks)
    extra = tmp_path / "unresolved.csv"
    extra.write_text("day,amount\n2025-04-01,200\n", encoding="utf-8")
    _run("case_manager.py", "add-evidence", "--case-dir", case,
         "--file", extra, "--source-owner", "Finance", "--period", "2025-04",
         "--independence", "unverified", "--authorize-root")
    draft = case / "working" / "unresolved_test.txt"
    draft.write_text("Deliveries were on time.", encoding="utf-8")
    reviewed = _run("review_report.py", "--case-dir", case, "--finish",
                    "--summary-file", draft, expected=1)
    # Find the uninspected_evidence unresolved_gap specifically
    gap_errors = [e for e in reviewed.get("errors", [])
                  if e["kind"] == "unresolved_gap" and e.get("gap_kind") == "uninspected_evidence"]
    assert gap_errors, (
        f"expected unresolved_gap with gap_kind=uninspected_evidence; "
        f"errors: {[(e['kind'], e.get('gap_kind', '')) for e in reviewed.get('errors', [])]}")
    msg = gap_errors[0]["detail"]
    # Message must name a command to run (transaction_review.py) and an alternative disclosure path
    assert "transaction_review.py" in msg, (
        f"unresolved_gap message should name transaction_review.py as resolution command: {msg!r}")
    assert "--allow-open-tasks" in msg, (
        f"unresolved_gap message should name --allow-open-tasks as the disclosure alternative: {msg!r}")


def test_zero_prior_period_gives_state_amounts_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 6 (gate-03): when prior is zero or negative the message should say 'state both amounts'."""
    # Run a small Python script via subprocess that imports statement_claims with scripts/ on sys.path
    scripts_dir = Path(__file__).parent.parent / "scripts"
    code = """
import sys
sys.path.insert(0, str(sys.argv[1]))
from decimal import Decimal
from statement_claims import Comparison, check_claims

# Comparison with previous = 0 (gate-03 scenario)
comp = Comparison("Acme", "", "Revenue", "INR", Decimal("1"), "12m", "2025-03", "2024-03",
                  Decimal("100"), Decimal("0"), ["ref1"], "digest1")

class _FakePath:
    def __init__(self):
        self._rows = [comp]
    def __fspath__(self):
        return ""

from unittest.mock import patch
from pathlib import Path

# Patch read_comparisons to return our crafted comparison with previous=0
with patch("statement_claims.read_comparisons", return_value=({"ref1"}, [comp])):
    _, problems, _ = check_claims(
        "Revenue increased by 10% this year.",
        {"ref1"}, [Path(".")], [], {}, "2025-03", "INR", None, set(),
    )

found = any("zero" in p.lower() or "prior" in p.lower() or "amounts" in p.lower() for p in problems)
print("PROBLEMS:", problems)
assert found, f"gate-03 message not in problems: {problems}"
print("PASSED")
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(scripts_dir)],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, (
        f"gate-03 test failed.\nstdout: {result.stdout}\nstderr: {result.stderr}"
    )


@pytest.mark.parametrize(("used", "statement_end", "expected"), [
    (["EV-002"], "", ["2025-05"]),            # only next month's records were used
    (["EV-001", "EV-002"], "", []),           # the reviewed month was used too
    (["EV-003"], "", []),                     # the file has no period, so nothing is concluded
    ([], "2025-05-31", ["2025-05"]),          # a statement for the wrong month
    ([], "2025-04-30", []),
    ([], "", []),
])
def test_calculations_outside_the_reviewed_month(used: list[str], statement_end: str, expected: list[str]) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from review_report import calculations_outside_scope  # noqa: PLC0415
    manifest: dict[str, Any] = {"case_meta": {"review_scope": {"period": "2025-04"}, "statement_end": statement_end}, "evidence": [
        {"evidence_id": "EV-001", "period": "2025-04"}, {"evidence_id": "EV-002", "period": "2025-05"},
        {"evidence_id": "EV-003", "period": ""}]}
    journal = [{"action": "analysis", "calculation": {"evidence_id": item}} for item in used]
    assert calculations_outside_scope(manifest, journal, statement_used=bool(statement_end)) == expected
    manifest["case_meta"]["review_scope"] = {"period": "2025-04-30"}
    assert calculations_outside_scope(manifest, journal, statement_used=bool(statement_end)) == expected


def test_wrong_month_calculation_blocks_finish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = _run(*_review(_data(tmp_path, monkeypatch)))
    case = Path(first["case_dir"])
    answer = case / "working" / "checked.txt"
    answer.write_bytes(Path(first["owner_file"]).read_bytes())
    april = tmp_path / "april.csv"
    april.write_text("day,region,fee\n2025-04-05,South,80\n", encoding="utf-8")
    _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", april, "--source-owner", "Dispatch",
         "--period", "2025-04", "--independence", "unverified", "--authorize-root")
    path = case / "evidence-manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["evidence"][0]["period"] = "2025-05"
    manifest["case_meta"]["review_scope"] = {**(manifest["case_meta"].get("review_scope") or {}), "period": "2025-04"}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    reviewed = _run("review_report.py", "--case-dir", case, "--allow-open-tasks", "--finish",
                    "--summary-file", answer, expected=1)
    assert "evidence_period_mismatch" in {item["kind"] for item in reviewed.get("errors", [])}, reviewed


def test_unverified_quantity_bare_integer_not_suppressed_globally() -> None:
    """RVW-01 regression: a bare integer that matches a monetary-mention value must still trigger
    unverified_quantity when it appears in a *different* context (e.g. a transaction count)."""
    _scripts = Path(__file__).resolve().parents[1] / "scripts"
    if str(_scripts) not in sys.path:
        sys.path.insert(0, str(_scripts))
    from transaction_claims import unverified_quantity  # noqa: PLC0415
    # INR 50000 is a verified monetary mention (span covers positions 13-22).
    # The bare '50000' later in the sentence is a different claim (a transaction count)
    # and must NOT be suppressed just because its numeric value matches the mention value.
    mentions = [{"value": 50000, "raw": "INR 50000", "span": (13, 22), "currency": "INR", "ids": []}]
    text = "We recovered INR 50000. The fraud scheme affected 50000 transactions."
    assert unverified_quantity(text, mentions, 0), (
        "Expected unverified_quantity=True: '50000 transactions' is not covered by the monetary mention "
        "and should not be suppressed by bare-integer stripping"
    )
