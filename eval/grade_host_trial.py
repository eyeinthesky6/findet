"""Check public inputs, the first owner reply and/or saved GST results after a blind run."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING or __package__:
    from .replay_india import HASHES, require
else:
    from replay_india import HASHES, require

from finmath import load_records, sha256_file as sha256_file


def verify_inputs(control: Path, business: Path) -> Path:
    key = "gstr2b_recon_truth.csv"
    records = business / "Records"
    require({p.name for p in records.iterdir()} == set(HASHES) - {key}, "Trial input set changed or includes answer key")
    require(sha256_file(control / key) == HASHES[key], "Unexpected answer key version")
    for name, digest in HASHES.items():
        if name != key:
            require(sha256_file(records / name) == digest, f"Changed trial input: {name}")
    return control / key


def measure_reply(control: Path, business: Path, reply: str, seconds: float) -> dict[str, Any]:
    """Measure observable properties only. A human selects the first substantive reply."""
    verify_inputs(control, business)
    require(0 < seconds < float("inf") and bool(reply.strip()), "Supply elapsed seconds and the actual reply")
    words = len(reply.split())
    subjects = list(re.finditer(r"(?im)^subject:[ \t]*(\S[^\r\n]*)$", reply.replace("\r\n", "\n")))
    has_formatting = bool(re.search(
        r"(?m)^\s*(?:#{1,6}\s|>\s|\x60{3})|\*\*[^*\n]+\*\*|\[[^\]\n]+\]\([^\n]+\)", reply))
    files = sorted(name for name in HASHES if name != "gstr2b_recon_truth.csv" and name in reply)
    return {"elapsed_seconds": seconds, "within_five_minutes": seconds <= 300, "words": words,
            "under_120_words": words < 120, "markdown_detected": has_formatting,
            "subject_lines": len(subjects), "named_inputs": files,
            "manual_review": "Check the actual advice, record, period, uncertainty, scope and recipient."}


def grade(control: Path, business: Path, result: Path) -> dict[str, Any]:
    key_path = verify_inputs(control, business)
    require(result.resolve().is_relative_to(business.resolve()), "Use the host's own saved result")
    actual = json.loads(result.read_text(encoding="utf-8"))
    labels = {"gst_value_or_tax_mismatch": "VALUE_MISMATCH",
              "gst_supplier_registration_difference": "GSTIN_MISMATCH",
              "in_books_missing_in_gstr2b": "ONLY_IN_BOOKS",
              "in_gstr2b_missing_in_books": "ONLY_IN_2B"}
    reference = load_records(key_path)
    expected = Counter((r["invoice_no"], r["expected_status"]) for r in reference if r["expected_status"] != "MATCHED")
    observed = Counter((f["invoice_no"], labels.get(f["kind"], f["kind"])) for f in actual["findings"])
    matches = actual["input_summary"]["exact_matches"]
    require(not actual["coverage_limitations"], "Review coverage gaps before grading")
    require(observed == expected, "Invoice exceptions differ from the independent key")
    require(matches == len(reference) - expected.total(), "Unexpected exact-match count")
    return {"unchanged_inputs": len(HASHES) - 1, "matched_count": matches,
            "exceptions_matched_by_id_and_kind": observed.total(), "result_sha256": sha256_file(result)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("business", type=Path)
    parser.add_argument("result", type=Path, nargs="?")
    parser.add_argument("--reply", type=Path, help="The first substantive owner reply, excluding progress updates.")
    parser.add_argument("--seconds", type=float, help="Observed time until that reply.")
    args = parser.parse_args()
    if (args.reply is None) != (args.seconds is None) or not (args.result or args.reply):
        parser.error("Provide a saved result, --reply with --seconds, or both.")
    metrics = grade(args.control, args.business, args.result) if args.result else {}
    if args.reply:
        metrics["first_reply"] = measure_reply(args.control, args.business, args.reply.read_text(encoding="utf-8-sig"),
                                               args.seconds)
    print(json.dumps(metrics, indent=2))
