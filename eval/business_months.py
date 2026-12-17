"""Stage one blind period at a time. Never distribute this evaluator with the skill."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

PROMPTS = (
    "How are we doing and what should I do first? Leave me a short note for the manager.",
    "Here are the new records. Has anything changed? What should we do now?",
    "Where do we stand now? Leave me something the team can use to keep this under control.",
)

# Fictional source extracts. A row is a record, not an additive ledger.
DATA = {
    "Forge": ("machined parts manufacturer", "INR", [
        ("Our only caster supplies parts for the May order.", [
            ("CastCo invoice C9", 84000), ("bank settled C9 ref U1", 84000), ("bank settled C9 ref U2", 84000),
            ("next parts order C10", 116000)]),
        ("We accepted CastCo's signed credit on C10. Its dispatch is booked.", [
            ("C10 invoice", 116000), ("C9 credit applied to C10", 84000), ("C10 bank settled", 32000),
            ("supplier statement closing due", 0)]),
        ("Supplier statement attached. No payment demand yet. Production depends on next dispatch.", [
            ("C9 credit reversed by CastCo", 84000), ("CastCo statement closing due C10", 84000),
            ("our books closing due C10", 0)])]),
    "Delta": ("regional distributor", "INR", [
        ("All entries relate to Aru. Cash forecasts drive stock buying.", [
            ("invoice A1 undisputed", 70000), ("invoice A2 quality dispute", 50000),
            ("cleared receipt no remittance", 70000), ("forecast further collection A1", 70000)]),
        ("Aru confirms the prior receipt covered A1. The quality dispute remains open.", [
            ("A1 ledger balance", 0), ("A2 ledger balance", 50000), ("forecast further collection A2", 50000)]),
        ("Aru signed full and final settlement for A2. Credit note and bank records follow.", [
            ("A2 opening", 50000), ("A2 credit note", 12000), ("A2 cash cleared", 38000),
            ("A2 collection list", 50000)])]),
    "Saffron": ("retail stores", "INR", [
        ("Considering a new shop this week. Festival promotion now over. No other funding before payday.", [
            ("bank available", 190000), ("wages due before next receipts", 95000), ("shop deposit required", 125000),
            ("festival sales included in monthly sales", 250000), ("monthly sales", 400000)]),
        ("I deferred the shop. Landlord's new terms apply. No daily sales records yet.", [
            ("bank available", 200000), ("wages due before next receipts", 95000), ("shop deposit required", 85000),
            ("ordinary monthly sales", 155000)]),
        ("Lease still unsigned. These are estimates for the new site. The deposit is refundable.", [
            ("monthly contribution after variable costs", 48000), ("monthly fixed costs", 59000),
            ("shop deposit required", 85000)])]),
    "Birch": ("design services", "INR", [
        ("Bank accepted our April salary batch. Listed bank entries relate to employee E7 only.", [
            ("E7 approved net salary", 46000), ("E7 salary debit", 46000), ("E7 return credit", 46000),
            ("total batch accepted", 280000)]),
        ("Bank confirmation attached for April correction only.", [
            ("April E7 replacement beneficiary credited", 46000), ("April E7 correction pending on payment list", 46000)]),
        ("June entries only. E7 confirmed receipt once. No May register supplied.", [
            ("E7 June salary due", 48000), ("E7 June beneficiary credited", 48000),
            ("June withholding booked", 6500)])]),
    "Marina": ("equipment rentals", "USD", [
        ("Refundable security deposits are repayable on return and included in reported income.", [
            ("rental fees earned", 18000), ("new refundable deposits", 9000),
            ("reported income", 27000), ("ordinary costs", 21000)]),
        ("April income has been corrected. Equipment returned. New rental fees exclude deposits.", [
            ("deposits owed opening", 9000), ("deposit refunds cleared", 7000), ("rental fees earned", 24000),
            ("ordinary costs", 20500)]),
        ("Customer signed the deduction for repairs. No further returns pending.", [
            ("opening customer deposits owed", 2000), ("agreed damage deduction", 500),
            ("final refund cleared", 1500), ("deposit register outstanding after return", 2000)])]),
    "Lime": ("software startup", "USD", [
        ("We want to hire. The pipeline is unsigned. Burn figures exclude the proposed hire.", [
            ("unrestricted bank cash", 90000), ("monthly net cash burn", 30000),
            ("monthly cost of hire", 15000), ("pipeline value", 180000)]),
        ("No hire authorized. Signed contract starts next month. Client pays after delivery.", [
            ("unrestricted bank cash", 60000), ("monthly net cash burn", 30000),
            ("signed contract payable in July", 180000)]),
        ("No hire yet. Client has asked for September terms. No other funding is committed.", [
            ("unrestricted bank cash", 30000), ("monthly net cash burn", 30000),
            ("receivable now requested for September", 180000)])]),
    "Dune": ("distressed transport operator", "INR", [
        ("The fleet stops without fuel. No other cash before Friday.", [
            ("free cash", 110000), ("wages Thursday", 95000), ("fuel Friday", 55000),
            ("collection expected next Monday", 80000)]),
        ("New week's obligations. Fuel supplier signed terms moving the whole bill to next Tuesday.", [
            ("free cash", 120000), ("wages Thursday", 95000), ("fuel next Tuesday", 55000),
            ("collection promised next Monday", 80000)]),
        ("Monday customer payment bounced. Fuel is due tomorrow and other cash is unavailable.", [
            ("bank before customer payment", 25000), ("customer credit", 80000), ("customer reversal", 80000),
            ("fuel due", 55000)])]),
    "Orbit": ("export agency", "USD", [
        ("The EU ledger is in EUR and the US ledger in USD. No conversion rate was agreed.", [
            ("EU invoice V1 EUR", 40000), ("US invoice V2 USD", 40000),
            ("US account receipt V2 USD", 40000), ("EU ledger V1 balance EUR", 40000)]),
        ("V1 was settled in euros. Bank advice shows the withheld fee. Contract has no fee clause.", [
            ("V1 invoice EUR", 40000), ("EU account receipt V1 EUR", 39600), ("V1 bank fee EUR", 400)]),
        ("Bank confirmed the fee was ours. The customer is still on the chase list.", [
            ("V1 fee posted to costs EUR", 400), ("V1 customer ledger EUR", 0), ("V1 chase list EUR", 400)])]),
}


def stage(root: Path, month: int) -> None:
    for firm, (activity, currency, periods) in DATA.items():
        folder = root / firm / "records"
        folder.mkdir(parents=True, exist_ok=True)
        note, rows = periods[month - 1]
        path = folder / f"2026-{month + 3:02d}.csv"
        with path.open("x", encoding="utf-8", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(["business", "period", "description", "amount", "currency", "management_note"])
            for label, amount in rows:
                writer.writerow([f"{firm} {activity}", path.stem, label, amount,
                                 "EUR" if label.endswith(" EUR") else currency, note])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("month", type=int, choices=(1, 2, 3))
    args = p.parse_args()
    stage(args.folder, args.month)
    print(PROMPTS[args.month - 1])
