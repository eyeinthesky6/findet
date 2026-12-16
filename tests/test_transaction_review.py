"""A real CLI restart must recover the work from the case, without host memory."""
import json
import subprocess
import sys
from typing import Any
from pathlib import Path

from test_finance_close import _run


def _data(tmp_path, monkeypatch):
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    path = tmp_path / "dispatch.csv"
    path.write_text('day,region,fee,weight,waybill,flag\n'
                    '2025-04-01,"S, East",60,2,X,N\n2025-04-02,"S, East",40,3,Y,N\n'
                    '2025-05-03,"S, East",45,4,Z,N\n2025-05-03,"S, East",0,1,Z,Y\n')
    return path


def _review(path):
    cmd = ("transaction_review.py", "--input", path, "--date", "day", "--periods", "2025-04", "2025-05",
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


def test_owner_review_replay_and_resume(tmp_path, monkeypatch):
    path = _data(tmp_path, monkeypatch)
    cmd = _review(path)
    result = _run(*cmd)
    assert result["checked"]["transaction_facts"] == 1
    case = Path(result["case_dir"])
    assert _run(*cmd)["open_task"] == result["open_task"]
    assert len(json.loads((case / "tasks.json").read_text())["tasks"]) == 2
    assert "Can we reconcile" in Path(result["unsent_draft"]).read_text(encoding="utf8")
    handoff = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert handoff["last_decision_outcome"] is None
    assert handoff["questions"][0]["status"] == "proposed"
    assert "(-10.00%)" in handoff["questions"][0]["facts"][0]
    assert handoff["items"][0]["draft"]["status"] == "unsent"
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


def test_conditional_counts_and_scope(tmp_path, monkeypatch):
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


def test_new_version_requires_fresh_review(tmp_path, monkeypatch):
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


def test_dedicated_intake_persists_only_the_turn_and_recovers_after_interrupt(tmp_path, monkeypatch):
    case = Path(_run(*_review(_data(tmp_path, monkeypatch)))["case_dir"])
    question = "Is there room to expand?"
    event: dict[str, Any] = {"profile": "work", "hook_event_name": "pre_llm_call", "session_id": "thread",
             "extra": {"platform": "cli", "user_message": question, "turn_id": "ref",
                       "conversation_history": ["never-store-this"]}}
    script = Path(__file__).parents[1] / "scripts" / "host_request.py"

    def capture(data):
        proc = subprocess.run([sys.executable, "-B", str(script), "--case-id", case.name, "--hermes-profile", "work"],
                              input=json.dumps(data), capture_output=True, text=True, check=True)
        return json.loads(proc.stdout)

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


def test_cumulative_review_matches_keys_and_distinguishes_old_from_new_differences(tmp_path, monkeypatch):
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    files = [tmp_path / name for name in ("first.csv", "second.csv", "third.csv")]
    header = "item,period,total,currency\n"
    files[0].write_text(header + "Fee,3,10,USD\nCost,2,5,USD\nNet,1,,USD\n")
    files[1].write_text(header + "Cost,1,6,USD\nFee,2,14,USD\n")
    files[2].write_text(header + "Fee,-1,13,USD\nCost,3,9,USD\n")
    cmd = ("transaction_review.py", "--input", files[0], "--also", files[1], "--also", files[2],
           "--roll-forward", "B", "C", "A")
    preview = _run(*cmd)
    assert (preview["comparisons"], preview["differences"], preview["rows_without_cumulative"]) == (6, 2, 1)
    facts = preview["facts"]
    assert "USD 13 vs 11" in list(facts.values())[1]
    assert any("USD 13 vs 13" in value for value in facts.values())
    result = _run(*cmd, "--pick", *list(facts)[:2], "--request", "Is the issue resolved?",
                  "--action", "Check the earlier difference.", "--challenge", "Possibly a correction.",
                  "--verify", "Inspect journals.")
    assert result["checked"]["transaction_facts"] == 2
    for row, reason in (("Fee,3,9,USD", "Repeated"), ("Other,3,9,USD", "missing"), ("Cost,3,9,GBP", "currency")):
        files[2].write_text(header + "Fee,-1,13,USD\n" + row + "\n")
        assert reason in _run(*cmd, expected=1)["error"]


def test_signed_components_and_monthly_carry_are_replayed_from_both_sources(tmp_path, monkeypatch):
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    earlier, later = tmp_path / "earlier.csv", tmp_path / "later.csv"
    earlier.write_text('item,period,currency,ytd\n"Fees, gross",120,USD,\nCosts,80,USD,\nProfit,-40,USD,-40\n')
    later.write_text("item,period,currency,ytd\nProfit,15,USD,55\n")
    cmd = ("transaction_review.py", "--input", earlier, "--also", later,
           "--tie", "B4=B2-B3", "--tie", "B.D2=A.D4+B.B2")
    facts = _run(*cmd)["facts"]
    assert "USD -40 vs 40" in list(facts.values())[0]
    assert "USD 55 vs -25" in list(facts.values())[1]
    save = (*cmd, "--pick", *facts, "--business", "Studio 2024 Limited", "--request", "Can I rely on the results?",
            "--action", "Reconcile Studio 2024 Limited, Part 4.", "--challenge", "Possible restatement.",
            "--verify", "Obtain the signed ledger.", "--wait-for", "Correction")
    result = _run(*save)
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


def test_unbound_finding_survives_without_a_task_or_a_decision(tmp_path, monkeypatch):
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


def test_new_source_cannot_silently_fork_a_case_or_grant_folder_access(tmp_path, monkeypatch):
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
