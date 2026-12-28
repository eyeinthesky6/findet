"""Replay one required check on invented records only. No model, writes or live access."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from checks.vendors import check_vendor_beneficiaries

DATA = HERE / "six_closes"


def inventory(records: Path, through: int) -> dict[str, str]:
    if through not in range(4, 10):
        raise ValueError("Use a month from 4 to 9")
    expected = {}
    for line in (DATA / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, name = line.split()
        if int(name[:2]) <= through:
            expected[name] = digest
    if {int(name[:2]) for name in expected} != set(range(4, through + 1)):
        raise ValueError("Incomplete month inventory")
    for month in range(4, through + 1):
        folder = records / f"{month:02d}"
        names = {f"{month:02d}/{p.name}" for p in folder.iterdir()}
        if names != {n for n in expected if n.startswith(folder.name + "/")}:
            raise ValueError(f"Missing or unexpected evidence in {folder.name}")
    for name, digest in expected.items():
        path = records / name
        if path.resolve() != records.resolve() / name or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Changed evidence: {name}")
    return expected


def review(through: int, records: Path = DATA / "records") -> dict[str, Any]:
    sources = inventory(records, through)

    def rows(source: str) -> list[dict[str, Any]]:
        result = []
        for name in sorted(sources):
            if name.endswith("/" + source + ".tab"):
                with (records / name).open(encoding="utf-8", newline="") as file:
                    for index, row in enumerate(csv.DictReader(file, delimiter="\t"), 2):
                        result.append(dict(row, _source_file="records/" + name, _source_row=index))
        return result

    vendors, payments, payroll = rows("vendors"), rows("bank"), rows("payroll")
    report = check_vendor_beneficiaries(vendors, payments, employees=payroll, default_currency="INR")
    if report.get("check") != "vendors" or not isinstance(report.get("findings"), list):
        raise ValueError("Missing check result")
    return {
        "month": through, "input_hashes": sources, "check": report["check"], "version": report["version"],
        "rows": [len(vendors), len(payments), len(payroll)],
        "staff_coverage": "excerpt" if payroll else "unavailable",
        "result_sha256": hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest(),
        "coverage_limits": report["coverage_limitations"],
        "leads": [{"kind": issue["kind"], "vendors": issue.get("vendor_ids"),
                   "observation": issue.get("calculation"), "evidence": issue.get("citations")}
                  for issue in report["findings"]],
        "scope": "Beneficiary check only. Matched spend is not a loss. Review exceptions independently.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, choices=range(4, 10), required=True)
    print(json.dumps(review(parser.parse_args().through), ensure_ascii=False, indent=2))
