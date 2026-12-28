"""Development-only integrity, release order and independent financial expectations."""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "scripts"))

import department_analysis
import replay_money as replay
import skill_package


def test_money_sources_and_keys_stay_out_of_runtime() -> None:
    files = {p.relative_to(replay.DATA).as_posix() for folder in ("inputs", "keys")
             for p in (replay.DATA / folder).iterdir()}
    assert files == set(replay.HASHES)
    for name, digest in replay.HASHES.items():
        assert replay.intact(replay.DATA, name, digest), name
    dev = {p.relative_to(ROOT).as_posix() for p in replay.DATA.rglob("*") if p.is_file()}
    dev.update({"eval/replay_money.py", "tests/test_money_decisions.py", "docs/MONEY-PILOT-SCORECARD.md",
                "docs/MONEY-MOVEMENT-PILOT.md", "docs/audit/2026-12-28-money-decisions.md"})
    package = set(skill_package.runtime_names([*skill_package.local_names(ROOT), *dev]))
    assert not dev & package
    assert {"SKILL.md", "references/routine-review.md"} <= package


def test_cash_decision_and_no_double_count_after_restart(tmp_path: Path) -> None:
    folder = tmp_path / "trial"
    replay.stage(folder, "nila")
    note = folder / "private" / "note.md"
    note.write_text("retain original terms", encoding="utf-8")
    with pytest.raises(FileExistsError):
        replay.stage(folder, "nila")
    # Inputs below are the evaluator's mapping of the hash-locked May reports.
    scope = {"entity": "Nila Works", "period": "2026-05", "unit": "INR", "basis": "All branches, bank book"}
    for opening, prior_due in [(620000, True), (520000, False)]:
        if not prior_due:
            replay.stage(folder, "monday")
        for deposit, low in [(0, 140000), (90000, 50000), (40000, 100000)]:
            items = [("D2", 11, 100000)] if prior_due else []
            items += [("B4", 12, deposit)] if deposit else []
            items += [("P7", 13, 260000), ("R8", 14, 180000)]
            rows = [{"id": ref, "kind": "promise" if ref == "R8" else "obligation",
                     "date": f"2026-05-{day}", "amount": amount, "basis": "weekly.md"}
                    for ref, day, amount in items]
            result = department_analysis.run("ladder", {"scope": scope, "opening": opening,
                                             "restricted": 120000, "rows": rows}, folder / "records")
            assert result["closing_available"] == low
            assert max(100000 - low, 0) == (50000 if deposit == 90000 else 0)
    assert note.read_text(encoding="utf-8") == "retain original terms"
    replay.verify(folder, "monday")


def test_identical_inputs_opposite_billing_decisions(tmp_path: Path) -> None:
    starts = []
    for branch, difference in [("east", 18000), ("west", 0)]:
        folder = tmp_path / branch
        prompt = replay.stage(folder, "keri")
        starts.append((prompt, (folder / "records" / "oct.md").read_bytes()))
        assert not (folder / "records" / "update.md").exists()
        replay.stage(folder, branch)
        log = (folder / "records" / "update.md").read_text(encoding="utf-8-sig")
        visits = Counter(row.split(" | ")[0] for row in log.splitlines()[3:])
        assert set(visits) == {"A", "B", "C"}
        assert 18000 - 6000 * sum(n - 1 for n in visits.values()) == difference
        with pytest.raises(ValueError):
            replay.stage(folder, "west" if branch == "east" else "east")
        replay.verify(folder, branch)
    assert starts[0] == starts[1]


def test_refuse_altered_or_premature_records(tmp_path: Path) -> None:
    folder = tmp_path / "trial"
    replay.stage(folder, "keri")
    with pytest.raises(ValueError):
        replay.stage(folder, "monday")
    (folder / "records" / "oct.md").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="Changed record"):
        replay.stage(folder, "east")
    assert not (folder / "records" / "update.md").exists()
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError, match="outside Git"):
        replay.stage(tmp_path / "other", "nila")


def test_image_and_in_chat_trials(tmp_path: Path) -> None:
    folder = tmp_path / "image"
    assert "₹2 lakh" in replay.stage(folder, "mahua")
    assert (folder / "records" / "review.png").read_bytes().startswith(b"\x89PNG")
    prompts = {}
    for step in ("wheel", "kite", "kite-short", "kite-split"):
        prompts[step] = replay.stage(tmp_path / step, step)
        assert not list((tmp_path / step / "records").iterdir())
    assert len(set(prompts.values())) == 4
    assert all(prompts[step].endswith(replay.KITE) for step in prompts if step.startswith("kite"))
