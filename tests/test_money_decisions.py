"""Development-only integrity, release order and independent financial expectations."""
from __future__ import annotations

import csv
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
                "docs/MONEY-MOVEMENT-PILOT.md", "docs/audit/2026-12-28-money-decisions.md",
                "docs/audit/2026-12-28-business-intake.md"})
    package = set(skill_package.runtime_names([*skill_package.local_names(ROOT), *dev]))
    assert not dev & package
    assert {"SKILL.md", "references/routine-review.md", "references/business-discovery.md",
            "references/continuity.md"} <= package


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
    for step in ("wheel", "kite", "kite-short", "kite-split", "blank", "solo", "site", "mail", "repair", "return"):
        prompts[step] = replay.stage(tmp_path / step, step)
        assert not list((tmp_path / step / "records").iterdir())
    assert len(set(prompts.values())) == len(prompts)
    assert all(prompts[step].endswith(replay.KITE) for step in prompts if step.startswith("kite"))


def test_company_intake_keeps_the_first_review_blind_and_preserves_its_note(tmp_path: Path) -> None:
    folder = tmp_path / "shop"
    prompt = replay.stage(folder, "linen")
    records = folder / "records"
    assert {p.name for p in records.iterdir()} == {"shop.md"}
    original = (records / "shop.md").read_bytes()
    assert "J19" not in prompt and b"J19" not in original and b"Q17" not in original
    note = folder / "private" / "first.md"
    note.write_bytes(b"Check J17 before billing")
    assert "17 December" in replay.stage(folder, "terms")
    assert note.read_bytes() == b"Check J17 before billing"
    assert (records / "shop.md").read_bytes() == original
    assert {p.name for p in records.iterdir()} == {"shop.md", "terms.md"}
    assert "Q17" in (records / "terms.md").read_text(encoding="utf-8")
    replay.verify(folder, "terms")


def test_five_businesses_have_separate_replies_and_complete_handoffs() -> None:
    trial = ROOT / "eval" / "five_businesses"
    replies = trial / "replies"
    cases = ("acorn", "basil", "cedar", "dune", "ember")
    with (replies / "usage.txt").open(encoding="utf-8", newline="") as src:
        usage = list(csv.DictReader(src))
    assert len(usage) == 39
    assert len({(r["business"], r["label"], r["session"]) for r in usage}) == len(usage)
    third = (trial / "third.txt").read_text(encoding="utf-8").split("\n\n---\n\n")
    for case, update in zip(cases, third, strict=True):
        first, second = (trial / f"{case}.md").read_text(encoding="utf-8").split("\n\n---\n\n")
        assert all(block.lower().startswith(case) for block in (first, second, update))
        conditions = set()
        for label in ("X", "Y"):
            rows = [r for r in usage if r["business"] == case and r["label"] == label]
            assert [r["session"] for r in rows] == ["1", "2", "3"]
            assert len({r["condition"] for r in rows}) == 1
            conditions.add(rows[0]["condition"])
            record = (replies / f"{case}-{label}.txt").read_text(encoding="utf-8")
            _, one, two, three = record.split("=== Session ")
            for part in (one, two):
                assert part.count("<handoff>") == part.count("</handoff>") == 1
                assert part.split("<handoff>")[1].split("</handoff>")[0].strip()
            assert three.startswith("3 ===") and "<handoff>" not in three
        assert conditions == {"plain", "findet"}
    for row in usage:
        if row["business"] in cases:
            continue
        label = row["label"]
        file = "probe.txt" if row["business"] == "cedar-probe" else f"repeat-{label[0]}.txt"
        assert f"=== {label} ===" in (replies / file).read_text(encoding="utf-8")
    dev = {p.relative_to(ROOT).as_posix() for p in trial.rglob("*") if p.is_file()}
    dev.add("docs/audit/2026-12-28-five-businesses.md")
    assert dev.isdisjoint(skill_package.runtime_names([*skill_package.local_names(ROOT), *dev]))


def test_ordinary_owner_warning_and_clearing_evidence_stay_separate() -> None:
    trial = ROOT / "eval" / "ordinary_owner"
    number, report, cleared, phone, service = (trial / "inputs.txt").read_text(encoding="utf-8").split("\n\n---\n\n")
    assert number.partition("\n")[2] == report.partition("\n")[2]
    assert cleared.startswith(report + "\n\n") and "28 Nov" not in report and "28 Nov" in cleared
    assert "P1" not in phone and "K1" in service
    question, close, orders, desk = (trial / "shop.txt").read_text(encoding="utf-8").split("\n---\n")
    assert "refund" not in question.lower() and "W9" not in close
    assert "W9" in orders and "W9" in desk
    for case, count in enumerate((4, 4, 4, 6, 4, 3), start=1):
        replies = (trial / "replies" / f"{case}.txt").read_text(encoding="utf-8")
        assert replies.count(f"=== {case}") == count
    dev = {p.relative_to(ROOT).as_posix() for p in trial.rglob("*") if p.is_file()}
    package = set(skill_package.runtime_names([*skill_package.local_names(ROOT), *dev]))
    assert dev.isdisjoint(package)
    assert {"SKILL.md", "references/department-reviews.md"} <= package
