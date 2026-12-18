"""Optional Windows scheduler smoke test. Only synthetic records and an isolated Hermes home."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_finance_close import _case, _run
from test_finance_operations import _approve, _dashboard


def main() -> None:
    hermes = shutil.which("hermes")
    if not hermes:
        raise SystemExit("Hermes is not installed.")
    temp = Path(tempfile.gettempdir()).resolve()
    home = Path(os.environ["HERMES_HOME"]).resolve()
    if home.parent != temp or not home.name.startswith("findet-hermes-isolation-"):
        raise SystemExit("Choose a dedicated temporary Hermes profile for this test.")

    def cron(*args: str) -> str:
        process = subprocess.run([hermes, *args], check=False, capture_output=True,
                                 encoding="utf-8", errors="replace", cwd=home, timeout=300)
        if process.returncode:
            raise RuntimeError((process.stderr + process.stdout)[-650:])
        return process.stdout.strip()

    if Path(cron("config", "path").splitlines()[-1]).resolve() != home / "config.yaml":
        raise SystemExit("Hermes did not select the isolated profile.")
    if (home / "cron/jobs.json").exists():
        raise SystemExit("Use a clean isolated profile without existing jobs.")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        os.environ["FINDET_WORKSPACE"] = str(root)
        case = _case(root, "2026-04")
        inbox = root / "inbox"
        inbox.mkdir()
        for month in ("2026-04", "2026-05"):
            _dashboard(inbox / month, month)
        _, approval = _approve(case, inbox, "--role", "finance-systems")
        workflow = _run("finance_operations.py", "enroll", "--case-dir", case, "--approval-ref", approval)["workflow_id"]
        spec = _run("finance_operations.py", "schedule-spec", "--workflow-id", workflow)
        script = home / "scripts/findet_test.py"
        script.parent.mkdir(exist_ok=True)
        result = root / "receipt.json"
        script.write_text("import subprocess, pathlib\n"
                          f"data = subprocess.check_output({spec['argv']!r}, cwd={str(root)!r})\n"
                          f"pathlib.Path({str(result)!r}).write_bytes(data)\n", encoding="utf-8")
        job = None
        try:
            cron("cron", "create", "every 15m", "--name", "findet-isolated", "--script", script.name,
                 "--no-agent", "--deliver", "local", "--failure-deliver", "local", "--repeat", "1")
            jobs = json.loads((home / "cron/jobs.json").read_text(encoding="utf-8"))
            job, = jobs["jobs"] if isinstance(jobs, dict) else jobs
            if job["name"] != "findet-isolated" or not job["no_agent"] or job["deliver"] != "local":
                raise RuntimeError("Unexpected scheduling policy")
            print("Verified local script-only job", flush=True)
            print(cron("cron", "run", job["id"])[-180:], flush=True)
            print(cron("cron", "tick")[-200:], flush=True)
            if not result.is_file():
                raise RuntimeError("Missing FinDet receipt")
            work = json.loads(result.read_bytes())["work"]
            observed = [(row["period"], row["status"]) for row in work]
            if observed != [("2026-04", "advanced"), ("2026-05", "advanced")]:
                raise RuntimeError(str(observed))
            print(observed)
        finally:
            _run("finance_operations.py", "pause", "--workflow-id", workflow)
            if job is not None and job.get("name") == "findet-isolated":
                cron("cron", "remove", job["id"])
            script.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
