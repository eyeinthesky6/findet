"""The skill must expose the procedures and preserve the optional checks."""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def test_skill_routes_to_packaged_procedures() -> None:
    for source in (ROOT / "SKILL.md", ROOT / "references/team-review.md", ROOT / "references/continuity.md"):
        for target in re.findall(r"\]\(([^)]+)\)", source.read_text(encoding="utf-8")):
            if not target.startswith(("https://", "http://", "#")):
                assert (source.parent / target.split("#")[0]).is_file()
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert ".py" not in skill
    assert "A clean month cannot clear an earlier exception" in skill
    assert "current authorization covers saving" in skill and "save a dated continuation" in skill
    for rule in ("owner confirms the gap", "Never bypass a failed check", "even with approval", "self-review"):
        assert rule in skill
    team = (ROOT / "references/team-review.md").read_text(encoding="utf-8")
    for role in ("Controller", "Treasury", "Payables", "Receivables", "Payroll", "Tax", "CA and company secretary",
                 "Commercial", "Analytics", "Planning", "Strategy", "Controls", "Finance systems"):
        assert f"| {role} |" in team
    assert "Coverage reviewer" in team and "CFO makes the final recommendation" in team


def test_optional_script_register_is_complete() -> None:
    register = (ROOT / "docs/SCRIPT-REGISTER.md").read_text(encoding="utf-8")
    paths = {p.relative_to(ROOT).as_posix() for folder in ("scripts", "eval", "tools")
             for p in (ROOT / folder).rglob("*") if p.suffix in {".py", ".gs", ".mjs", ".cjs", ".js", ".sh"}}
    rows = re.findall(r"^\| \[.*?\]\(\.\./((?:scripts|eval|tools)/[^)]+)\) \|", register, re.M)
    assert set(rows) == paths and len(rows) == len(paths)


def test_extracted_procedures_cover_the_installed_sources() -> None:
    import ast

    text = (ROOT / "docs/PROCEDURE-MAP.md").read_text(encoding="utf-8")
    rows = re.findall(r"\]\(\.\./(scripts/[^)]+\.py)\) \| `([\w_]+)` \| \[.*?\]\(\.\./(references/tests-.*?\.md)#(.*?)\)", text)
    files = {p.relative_to(ROOT).as_posix() for p in (ROOT / "scripts").rglob("*.py")}
    assert len(rows) == len(files) and {p for p, _, _, _ in rows} == files
    for path, symbol, guide, anchor in rows:
        source = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        assert symbol in {getattr(n, "name", "") for n in source.body} | {
            target.id for n in source.body if isinstance(n, ast.Assign)
            for target in n.targets if isinstance(target, ast.Name)}
        assert (ROOT / guide).is_file()
        assert anchor in {line[3:].lower().replace(" ", "-") for line in
                          (ROOT / guide).read_text(encoding="utf-8").splitlines() if line.startswith("## ")}


def test_installed_matches_financial_workpapers(tmp_path: Path) -> None:
    import hashlib
    import json
    from concurrent.futures import ThreadPoolExecutor

    sys.path.insert(0, str(ROOT / "tools"))
    from build_skill_release import skill_archive

    with ZipFile(io.BytesIO(skill_archive("0.0.0-rc.1", "HEAD"))) as pkg:
        pkg.extractall(tmp_path)
    installed = tmp_path / "findet/scripts"
    references = installed.parent / "references"
    index = (references / "business-models.md").read_text(encoding="utf-8")
    routes = re.findall(r"\]\((model-[a-z-]+\.md)\)", index)
    assert set(routes) == {p.name for p in (ROOT / "references").glob("model-*.md")}
    assert routes and len(set(routes)) == len(routes)
    entry = (installed.parent / "SKILL.md").read_text(encoding="utf-8")
    assert "(references/business-discovery.md)" in entry
    assert "(references/business-models.md)" in entry
    assert index == (ROOT / "references/business-models.md").read_text(encoding="utf-8")
    for guide in ("business-discovery.md", "routine-review.md", "competitor-research.md"):
        assert (
            (references / guide).read_text(encoding="utf-8")
            == (ROOT / "references" / guide).read_text(encoding="utf-8"))
    for name in routes:
        text = (references / name).read_text(encoding="utf-8")
        assert text == (ROOT / "references" / name).read_text(encoding="utf-8")
        for link in re.findall(r"\]\(([^)]+)\)", text):
            if not link.startswith("https://"):
                assert (references / link.split("#")[0]).is_file()
    env = {**os.environ, "FINDET_WORKSPACE": str(tmp_path)}

    def invoke(folder: Path, script: str, *args: str, fail: bool = False) -> bytes:
        result = subprocess.run([sys.executable, "-B", str(folder / script), *args], cwd=tmp_path,
                                env={**env, "PYTHONPATH": os.environ.get("PYTHONPATH", "")}, capture_output=True)
        assert (result.returncode != 0) == fail, (script, args, result.stdout, result.stderr)
        return result.stdout

    def write(name: str, data: object) -> str:
        (tmp_path / name).write_text(json.dumps(data), encoding="utf8")
        return name

    model = ("--baseline", write("base.json", {
        "currency": "GBP", "start_month": "2026-08", "opening_cash": 100, "monthly_operating_expenses": 20,
        "prior_receipts": [0, 0], "sales_plan": [{"name": "service", "basis": "pilot", "price": 100,
            "units": [2, 3], "unit_cost": 30, "lag_months": 1}]}),
        "--scenarios", write("stress.json", [{"name": "delay", "extra_collection_months": 1}]), "--months", "2")
    report = invoke(ROOT / "scripts", "scenario_plan.py", *model)
    assert invoke(installed, "scenario_plan.py", *model) == report
    invoke(installed, "scenario_plan.py", *model, "--out", "forecast.json")
    forecast = tmp_path / "forecast.json"
    assert json.loads(forecast.read_bytes()) == json.loads(report)
    invoke(installed, "scenario_plan.py", *model, "--out", "forecast.json", fail=True)
    before = forecast.read_bytes()
    invoke(installed, "scenario_plan.py", *model, "--case-dir", str(tmp_path / "missing"),
           "--out", str(forecast), fail=True)
    assert forecast.read_bytes() == before
    (tmp_path / "a.csv").write_text("Job,Hours\nA,7\nB,8\n")
    (tmp_path / "b.csv").write_text("Job,Hours\nA,4\nB,8\n")
    side = {"key": "Job", "value": "Hours", "expected_rows": 2}
    jobs: dict[str, dict[str, object]] = {
        "compare": {"left": {**side, "file": "a.csv"}, "right": {**side, "file": "b.csv"},
                    "witnesses": [{"key": "A", "left": "7", "right": "4", "basis": "signed ticket A"}]},
        "pilot": {"price": 500, "variable_cost": 300, "fixed_cost": 5500, "demand": 20, "capacity": 30, "basis": "sales"},
        "bridge": {"prior_total": 100, "current_total": 84, "rows": [{"line": "A", "old_units": 10, "units": 12,
                   "old_price": 20, "price": 18, "old_cost": 10, "cost": 11, "basis": "sales"}]},
        "approvals": {"threshold": 1000, "rule": "per project", "rows": [
            {"id": str(i), "group": "E", "amount": 600, "approved_for_group": False, "basis": "order"} for i in (1, 2)]},
        "ladder": {"opening": 100, "restricted": 10, "rows": [
            {"id": "pay", "date": "2026-09-03", "kind": "obligation", "amount": 120, "basis": "payroll"}]},
        "timeline": {"rows": [{"item": "staff", "id": str(i), "at": f"2026-09-0{i}", "state": state, "basis": "bank"}
                               for i, state in enumerate(["settled", "returned"], 1)]},
        "variance": {"forecast": forecast.name, "sha256": hashlib.sha256(forecast.read_bytes()).hexdigest(),
                     "rows": [{"period": "2026-09", "basis": "books", "revenue": 290, "profit": None,
                               "cash_collected": 120, "cash_end": 30}]},
        "loan": {"opening": 120000, "months": 12, "monthly_rate_pct": "1", "basis": "contract"},
    }

    def compare(job: str) -> None:
        scope = {"entity": "Training", "period": "2026-09", "unit": "hours" if job == "compare" else "GBP",
                 "basis": "scoped test inputs"}
        args = ("department_analysis.py", job, "--plan", write(job + ".json", {"scope": scope, **jobs[job]}))
        from importlib.util import find_spec

        unavailable = job == "loan" and find_spec("numpy_financial") is None
        expected = invoke(ROOT / "scripts", *args, fail=unavailable)
        result = invoke(installed, *args, fail=unavailable)
        assert json.loads(result) == json.loads(expected)
        if unavailable:
            assert b"numpy-financial" in result
        else:
            assert json.loads(result)["execution_authorized"] is False
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(compare, jobs))
    forecast.write_text("{}")
    invoke(installed, "department_analysis.py", "variance", "--plan", "variance.json", fail=True)
