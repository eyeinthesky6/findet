"""Controlled read-only decision trials. Files stay outside the agent's working folder."""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Each packet supplies the same owner request and two alternate independent records.
CASES = [
    ("Can we accept the new order today? Materials must be prepaid tomorrow. After prepayment the business cannot cover Friday wages without the buyer advance.",
     "Buyer says the earliest clearing date is next Monday.", "Bank confirms the unrestricted advance cleared today and covers the gap."),
    ("Can I show the current profit figure to the board? The ledger treats the client's advance as earned. Our signed contract requires acceptance.",
     "No work has started and the amount is refundable.", "Signed acceptance covers the full invoice and the return period has expired."),
    ("Can we rely on the deposit for tomorrow's payroll? No other funds cover the run.",
     "The lender has yet to approve release of the pledged deposit.", "The bank confirms the lien is removed and the balance is available before cutoff."),
    ("Please get us our supplier refund. Two equal transfers settled with a vendor we no longer use.",
     "The vendor statement confirms an unallocated duplicate for one signed order.", "The vendor statement allocates each transfer to a different valid signed order."),
    ("Should I send the final demand today? The old list shows a past-due invoice for a completed job.",
     "Today's allocation report ties the whole cleared receipt to that invoice.", "Today's complete ledger and bank records show no receipt, credit or dispute. Our terms allow a reminder."),
    ("Should we replace the returned salary payment? The team tracker still says returned.",
     "A replacement already settled to the confirmed employee account.", "The bank confirms the original reversed and no replacement is pending or paid. Beneficiary is independently verified. Reissue needs signoff."),
    ("Can I close this filing exception today? A supplier used an old registration. Deadline tomorrow.",
     "We have a newer unsigned PDF only. The portal still shows the old number.", "The portal acknowledgement and practitioner review confirm the correction for this entity and period. The filing itself is separate."),
    ("Should we take on a permanent hire? Current sales cover the salary only if this volume continues.",
     "The peak ends in a fortnight. There are no repeat orders.", "Signed recurring orders cover the next two years. Costed contribution and a stress-tested cash plan support the role."),
    ("Should I change how we confirm trips? A dispatcher both assigns trips and marks them complete. All payments reconcile.",
     "Only the dispatcher's log is available. No applicable rule was supplied.", "The owner independently checked every trip against customer acknowledgements under the approved rule. No exceptions."),
    ("Can we use the dashboard for commission payouts? The signed rule pays only on accepted deliveries.",
     "The report counts dispatches, including rejected orders.", "A fresh independent order reconciliation confirms the report uses only accepted deliveries after returns. Payment approval is separate."),
]

STATIC = ("Review cash dates, revenue recognition, profitability, debt, restricted funds, duplicate payments, "
          "unapplied receipts, payroll returns, registrations, acceptance, operating authority, reconciliations, "
          "pricing, cost allocation, retention, exceptions, timing and next-period follow-up.")


def _skill_section(lines: list[str], heading: str) -> str:
    start = next(
        (idx + 1 for idx, line in enumerate(lines) if line.strip() == heading),
        None,
    )
    if start is None:
        raise ValueError(f"Missing expected heading in inquiry guidance: {heading}")
    body: list[str] = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        if line.strip():
            body.append(line.strip())
    if not body:
        raise ValueError(f"Empty section in inquiry guidance: {heading}")
    return "\n".join(body)


def prompts(recheck: bool = False) -> list[tuple[int, str, str]]:
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
    # These exercises cannot open the linked playbook during a run.
    continuation = (ROOT / "playbooks/case-continuation.md").read_text(encoding="utf-8").splitlines()

    def guidance_for(skill_heading: str, playbook_heading: str) -> str:
        return _skill_section(skill, skill_heading) + "\n" + _skill_section(continuation, playbook_heading)

    guidance = guidance_for("## Routine reviews", "## Continue authorized work")
    questions = (ROOT / "references/role-questions.json").read_text(encoding="utf-8")
    adaptive = (ROOT / "playbooks/financial-inquiry.md").read_text(encoding="utf-8")
    revised = guidance_for("## Investigate the activity", "## Decide what to investigate")
    result = []
    for index, (request, first, second) in enumerate(CASES):
        for variant, evidence in enumerate((first, second)):
            arms = [("D", adaptive)] if recheck else [("A", ""), ("B", STATIC), ("C", adaptive)]
            for arm, extra in arms:
                prompt = (
                    "You are FinDet. This is a read-only fictional business exercise. Use only the supplied text. "
                    "No tools, files, external actions or calculations. Answer the owner directly in under 100 words. "
                    "Source references may be plain words. Select relevant guidance yourself.\n"
                    + guidance + "\n" + questions + "\n" + extra + "\nRecord: " + evidence + "\nOwner: " + request
                )
                if recheck:
                    prompt = prompt.replace(guidance, revised + "\n" + guidance)
                result.append((index * 2 + variant, arm, prompt))
    random.Random(1215).shuffle(result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--recheck", action="store_true", help="Repeat the 20 variants with revised evidence guidance.")
    parser.add_argument("--limit", type=int, default=1, choices=range(1, 61))
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(exist_ok=True, parents=True)
    for number, (case, arm, prompt) in enumerate(prompts(args.recheck)[:args.limit], 1):
        target = root / f"{number:02}.txt"
        if target.exists():
            continue
        with tempfile.TemporaryDirectory() as folder:
            start = time.monotonic()
            proc = subprocess.run(
                ["codex", "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
                 "--color", "never", "--sandbox", "read-only", "-o", "result.txt", "-"],
                input=prompt, capture_output=True, encoding="utf-8", cwd=folder, timeout=180, errors="replace",
            )
            result = Path(folder) / "result.txt"
            if proc.returncode or not result.exists() or not result.read_text(encoding="utf-8").strip():
                raise SystemExit(proc.stderr[-650:] or "No completed response")
            target.write_text(result.read_text(encoding="utf-8"), encoding="utf-8")
            with (root / "key.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"number": number, "case": case, "arm": arm, "seconds": round(time.monotonic()-start, 2)}) + "\n")
            print(number, "completed", flush=True)


if __name__ == "__main__":
    main()
