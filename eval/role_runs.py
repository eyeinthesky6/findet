"""Run each installed department in isolation using fresh cases for the same fictional month."""

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from test_company_year import _plan
from test_finance_close import _case, _run

# Each expectation comes from the underlying fixture, independent of the chosen scope.
CHECKS = {
    "cfo": "cash",
    "controller": "inventory",
    "treasury": "expense_channels",
    "payables": "supplier_payments",
    "receivables": "collections",
    "payroll": "payroll",
    "tax": "purchase_gst",
    "ca-cs": "controller",
    "analytics": "profitability",
    "commercial": "collections",
    "planning": "profitability",
    "strategy": "profitability",
    "controls": "procurement",
    "finance-systems": "dashboard_review",
}


def exercise(root: Path, *, brief: bool = False) -> None:
    target = root / "skills"
    _run("install_skill.py", "--target", "codex", "--copy", "--codex-dir", target)
    scripts = target / "findet" / "scripts"
    runner = str(scripts / "finance_department.py")
    assert set(_run(runner, "catalog")["roles"]) == set(CHECKS)
    for role, check in CHECKS.items():
        workspace = root / role
        workspace.mkdir()
        os.environ["FINDET_WORKSPACE"] = str(workspace)
        case = _case(workspace, "2025-04")
        plan = _plan(workspace, case, 10_000_000, 40_000_000, "")
        output = _run(runner, "run", "--case-dir", case, "--plan", plan, "--role", role, *(["--brief"] if brief else []))
        result = json.loads(Path(output["receipt"]).read_text(encoding="utf-8"))
        if brief:
            assert output["preview_only"] and output["status"] == result["status"]
            assert output["warning_count"] == len(result["report"]["review"]["warnings"])
            assert output["task_error_count"] == len(result["task_errors"])
            assert sum(output["attention_by_workstream"].values()) == len(result["attention"])
            assert output["roles"][role] == result["roles"][role]["workstreams"]
            sizes = [len(json.dumps(item)) for item in (output, result)]
            assert sizes[0] * 2 < sizes[1]
            print(role, "index/full bytes", sizes, flush=True)
        else:
            assert output == result
        assert list(result["roles"]) == [role] and not result["task_errors"], result["task_errors"]
        review = result["roles"][role]["owner_review"]
        assert review["goal"] and review["tradeoff"]
        assert review["report_status"] == "reviewed", (role, result["report"])
        assert review["question"] and review["investigate"] and review["follow_up"] and review["challenge"]
        if brief and role in ("ca-cs", "analytics", "commercial"):
            assert output["review_limits"][role] == result["roles"][role]["review_limit"]
        assert all(review["actions"][key] for key in ("owner_choice", "team_work", "prepare", "verify_outcome", "decision_test", "handoff"))
        assert not any(item["status"] == "error" for item in review["needs_attention"]), review["needs_attention"]
        transfer = result["roles"][role]["handover"]
        assert transfer["from_role"] == role and transfer["handoff"] and not transfer["repair_first"]
        assert [item["workstream"] for item in transfer["open"]] == [item["workstream"] for item in review["needs_attention"]]
        stream = result["workstreams"][check]
        assert stream.get("answer"), (role, check, stream)
        lead, = [row for row in review["needs_attention"] + review["checked"] if row["workstream"] == check]
        assert Path(lead["source"]).is_file() and stream["receipt"]["path"] == lead["source"]
        assert lead["checked_summary"] == stream["answer"]
        assert lead["source_sha256"] == stream["receipt"]["sha256"]
        if stream.get("findings"):
            assert lead.get("check") and lead in review["needs_attention"]
        assert output["receipt"] == result["receipt"]
        resumed = _run(str(scripts / "finance_operations.py"), "next")
        assert Path(resumed["workspace_memory"]["active_case"]["case_dir"]).resolve() == case.resolve()
        saved = resumed["handoff"]["department_history"]
        assert saved["roles"][role]["last_checked_at"] and role not in saved["without_completed_checks"]
        detail = _run(runner, "history", "--case-dir", case, "--role", role)["roles"][role]["checks"][check]
        assert detail["last_checked_at"] and detail["next_due_at"] and detail["receipt"] == output["receipt"]
        assert review["pattern_test"]
        agenda = _run(str(scripts / "finance_tasks.py"), "agenda", "--case-dir", case)
        assert not agenda["reminders_enabled"] and not agenda["handoffs"]
        if lead in review["needs_attention"]:
            assert lead["task_id"] in {item["id"] for item in agenda["items"]}
        warnings = result["report"]["review"]["warnings"]
        print(role, check, stream["status"], "open", len(agenda["items"]),
              "warnings", [w.get("gap_kind", w["kind"]) for w in warnings], flush=True)
        assert all(w["kind"] == "disclosed_open_gap" for w in warnings), warnings


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(Path(directory).resolve(), brief="--brief" in sys.argv[1:])
