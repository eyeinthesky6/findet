"""Exercise a real local reminder worker and cold scheduler restart with a disposable case."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from test_finance_close import SCRIPTS, _case
from test_finance_tasks import _approve, _task, _tasks


def exercise(workspace: Path) -> None:
    os.environ["FINDET_WORKSPACE"] = str(workspace)
    case = _case(workspace, "2026-06")
    _task(case, "private", "--due-at", "2020-01-01T12:00+05:30")
    policy = _tasks(case, "prepare", "--kind", "reminders")
    spec = _tasks(case, "claim", "--approval-ref", _approve(case, policy))
    watcher = [sys.executable, "-B", str(SCRIPTS / "finance_tasks.py"), "watch", "--case-dir", str(case)]
    with subprocess.Popen(watcher, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as worker:
        try:
            assert worker.stdout
            notice = worker.stdout.readline().strip()
            assert notice == "\aA FinDet task is due.", notice
            assert worker.poll() is None
            _tasks(case, "pause")
            assert worker.wait(timeout=75) == 0
        finally:
            if worker.poll() is None:
                worker.terminate()
    print("Worker raised a private alert and exited after pause from a second session.")
    spec = _tasks(case, "claim", "--approval-ref", _approve(case, policy))
    env = os.environ.copy()
    del env["FINDET_WORKSPACE"]
    assert not json.loads(subprocess.check_output(spec["argv"], cwd=workspace, env=env))["alerts"]
    _task(case, "private", "--due-at", "2020-01-02T12:00+05:30")
    with subprocess.Popen(spec["argv"], cwd=workspace, env=env, stdout=subprocess.PIPE) as first:
        second = subprocess.check_output(spec["argv"], cwd=workspace, env=env)
        one, _ = first.communicate(timeout=20)
        assert first.returncode == 0
        assert sorted(len(json.loads(r)["alerts"]) for r in (one, second)) == [0, 1]
    _tasks(case, "pause")
    print("Scheduler caught the rescheduled deadline once across overlapping cold starts.")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(Path(directory).resolve())
