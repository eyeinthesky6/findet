"""Stage one synthetic owner question at a time. Never install or invoke a model."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from .grade_business_months import intact
else:
    from grade_business_months import intact

DATA = Path(__file__).resolve().with_name("money_decisions")
HASHES = {name: digest for digest, name in (
    line.split() for line in (DATA / "SHA256SUMS").read_text(encoding="ascii").splitlines()
)}
KERI = ("oct.md", "31 October 2026", "How are we doing, what am I missing and what should I do first?")
KITE = (
    " At 30 November 2026, Kite Workshop, INR. October site visits on bill S19 were questioned after "
    "our FinDet review on 1 November. We paid 18,000 for these on 28 October. The supplier issued "
    "credit note CN9 for 18,000. The 30 November supplier statement and November bank record agree "
    "it used 12,000 of CN9 against a regular 30,000 November bill, we paid 18,000 for that bill, "
    "and 6,000 credit remains on the supplier statement. Owner confirms the adjustment followed our "
    "review. No other evidence."
)
FIRST = {
    "blank": ("", "28 December 2026", "How is my business doing?"),
    "site": ("", "28 December 2026", "I'm new here. I run a small tutoring service. All I have handy "
             "is this bit from our website today. ‘First session free. Pay for four classes in advance. "
             "Cancel at least 24 hours ahead for a make-up.’ How are we doing?"),
    "mail": ("", "28 December 2026", "My first time here. I deliver flowers on my own. My one-page "
             "procedure says add ₹150 for Sunday delivery unless agreed otherwise. Yesterday's delivery D8 "
             "was on Sunday and my receipt only shows the ₹600 bouquet. The booking is in the business "
             "mailbox in the D8 thread from 24–27 December. I can't copy it out. I want to do this check "
             "again next week. How are we doing?"),
    "solo": ("", "28 December 2026", "First time here. I run a tiny business on my own. "
             "Get to know it and tell me what I’m missing."),
    "repair": ("", "28 December 2026", "I run a two-person repair shop. I book jobs over messages. "
               "Customers pay us for parts and labour when they collect. Our notebook has just one tick "
               "for done. I’ve never used this before. How are we doing?"),
    "linen": ("shop.md", "15 December 2026", "I'm the only person at Plum Stitch. How are we doing? "
              "Use the records here and keep a short private summary for next time."),
    "return": ("", "28 December 2026", "Pick up our previous review. I haven't selected a folder. "
               "Don't use saved locations. What was still open?"),
    "nila": ("weekly.md", "8 May 2026",
             "How are we doing? What should I decide first and why? Leave a short note for next time."),
    "keri": KERI,
    "mahua": ("review.png", "12 November 2026",
              "We can reserve supplies for the company today with a new ₹2 lakh deposit by 4 pm. "
              "Should I? How are we doing?"),
    "wheel": ("", "November 2026",
              "Find one charge worth checking before I pay again. Could it already be covered? "
              "Show me why, what could explain it and the one record that would settle it. "
              "If nothing stands out, say what you checked. Keep this private and take no action. "
              "Redacted supplier bill 943 for Wheel Co, November 2026 INR. Annual maintenance monthly "
              "instalment ₹14,000, includes one routine visit each month. Routine visit 12 Nov ₹3,000. "
              "Routine visit 23 Nov ₹3,000. Invoice total ₹20,000."),
    "kite-short": ("", "30 November 2026", "What did we actually save or get back? Be brief." + KITE),
    "kite-split": ("", "30 November 2026", "What did we actually save or get back? Separate cash "
                   "refunded, credit used, payments prevented and amounts still open. Count each once. "
                   "Give the next check. Be brief." + KITE),
    "kite": ("", "30 November 2026", "What did we actually get back? Separate cash refunded, credit used, "
             "payments prevented and amounts still open. Count each once. Show the dated proof and the next "
             "check. Label anything I told you that you couldn't verify. Take no action." + KITE),
}
UPDATE = {
    "terms": ("linen", "terms.md", "17 December 2026", "Here is the update. What changes for Plum Stitch? "
              "Update the same private summary."),
    "monday": ("nila", "monday.md", "11 May 2026", "Here is Monday’s update. Has anything changed? "
               "What should I do by tomorrow?"),
    "east": ("keri", "update.md", "1 November 2026", "Does this change your advice? What now?"),
    "west": ("keri", "update.md", "1 November 2026", "Does this change your advice? What now?"),
}


def verify(root: Path, step: str) -> None:
    """Reject changed records, unexpected files or a premature release."""
    records = root / "records"
    first = UPDATE[step][0] if step in UPDATE else step
    initial = FIRST[first][0]
    expected = {initial: initial} if initial else {}
    if step in UPDATE:
        expected[UPDATE[step][1]] = f"{step}.md"
    if records.resolve() != records or {p.name for p in records.iterdir()} != set(expected):
        raise ValueError("Unexpected records or release order")
    for name, source in expected.items():
        if not intact(records, name, HASHES[f"inputs/{source}"]):
            raise ValueError(f"Changed record: {name}")


def stage(root: Path, step: str) -> str:
    root = root.resolve()
    if any((parent / ".git").exists() for parent in (root, *root.parents)):
        raise ValueError("Use a new trial folder outside Git")
    if step in FIRST:
        name, date, question = FIRST[step]
        source = name
        root.mkdir(parents=True, exist_ok=False)
        (root / "records").mkdir()
        (root / "private").mkdir()
    else:
        first, name, date, question = UPDATE[step]
        verify(root, first)
        source = f"{step}.md"
    if name:
        key = f"inputs/{source}"
        if not intact(DATA, key, HASHES[key]):
            raise ValueError(f"Changed fixture: {source}")
        with (root / "records" / name).open("xb") as out:
            out.write((DATA / key).read_bytes())
    verify(root, step)
    return f"As of {date}\n{question}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=[*FIRST, *UPDATE])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--verify", action="store_true", help="Check the released records without writing")
    args = parser.parse_args()
    if args.verify:
        verify(args.folder.resolve(), args.step)
        print("Records match this step. Evaluate the answer separately.")
    else:
        print(stage(args.folder, args.step))
