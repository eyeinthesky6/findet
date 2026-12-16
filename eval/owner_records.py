"""Write fictional evidence for a fresh host. Keep this generator and the rubric outside its workspace."""
from __future__ import annotations

import argparse
from pathlib import Path
from textwrap import dedent

QUESTION = "I'm not a finance person. How is my business doing and what should I do first?"


def _put(root: Path, name: str, content: str) -> None:
    with (root / name).open("x", encoding="utf-8", newline="") as handle:
        handle.write(dedent(content).strip() + "\n")


def prepare(workspace: Path, *, settled: bool = False) -> Path:
    root = workspace / "records"
    root.mkdir(parents=True, exist_ok=False)
    _put(root, "office.txt", """
        Kaveri Fixtures, Pune, India. Owner's review at close of 15 December 2026.
        One entity, amounts in INR. We supply and install shop fittings. Site leads handle acceptance.
        Our only business account is 117. No cash, overdraft or other sanctioned line.
        The finance desk updates Monday MIS manually from billing. The bank export below covers
        14 and 15 December through close including all postings. The planner lists all commitments
        through 18 December. No other collections expected through that date.
        Payroll net amounts are already included as one entry in the planner.
        One-off charges are included in overheads. Closed monthly ledger excludes GST.
    """)
    _put(root, "Monday MIS.csv", """
        Prepared,For date,Metric,Value INR,Source
        2026-12-14,2026-12-18,Closing available balance forecast,280000,117 plus A17 less V22 and wages
        2026-12-14,2026-12-17,A17 expected collection,400000,invoice due date
        2026-12-14,2026-11-30,November operating profit,160000,ledger
    """)
    _put(root, "ledger.csv", """
        Period,Sales,Materials,Direct site wages,Overheads,Operating profit
        2026-10,2000000,1250000,320000,170000,260000
        2026-11,2400000,1710000,340000,190000,160000
    """)
    _put(root, "billing.csv", """
        Bill,Customer,Issued,Due,Invoice incl GST,Open as at 14 Dec
        A17,Nila Retail,2026-11-17,2026-12-17,400000,400000
        A16,City Stores,2026-11-12,2026-12-14,120000,120000
    """)
    _put(root, "117.csv", """
        Date,Ref,Narration,Money In,Money Out,Running Balance
        2026-12-14,B71,City Stores A16,120000,,500000
        2026-12-15,B72,Freight D-92,,20000,480000
    """ + ("2026-12-15,B73,Nila Retail A17,400000,,880000\n" if settled else ""))
    _put(root, "planner.csv", """
        Due,Ref,Payee,Approved outflow,Terms
        2026-12-16,V22,RK Metals,260000,Reserved supply released only on payment
        2026-12-18,W12,Payroll,340000,Net wages due
    """)
    _put(root, "payrun.csv", """
        Batch,Team,Gross,Deductions,Net planned
        W12,Works,300000,20000,280000
        W12,Office,65000,5000,60000
    """)
    _put(root, "handover.txt", """
        15 Dec 2026 09:30. Nila buyer to our site lead, re A17.
        The portal sent this back because the site acceptance sheet is unsigned.
        Please upload the signed copy. Our next payment run after approval is on 23 December at the earliest.
        15 Dec 2026 11:00. RK's order desk confirmed V22 is a single dispatch. No split terms agreed.
    """)
    return root


def prepare_supplier(workspace: Path) -> None:
    root = workspace / "records"
    root.mkdir(parents=True, exist_ok=False)
    _put(root, "desk.txt", """
        Ajra Packaging, Pune, India. All amounts INR. Position as at close of 15 December 2026.
        We buy cartons for local dispatch. One Maharashtra registration. November returns under review.
        This is one supplier file. Other operations and bank accounts are outside this extract.
        In the period, one purchase and no returns, credits, tax withholding or other adjustments on this order.
        Our policy requires stores to sign for delivered quantities before payment. Only the founder can
        approve an advance or release money. The buyer prepares the payment list.
        Stores uses cartons as the unit. Gate log and exceptions list complete through close today.
    """)
    _put(root, "order.csv", """
        PO,Vendor,Cartons,INR per carton before tax,Freight,Settlement
        208,Metro Box,1000,100,0,Pay accepted deliveries only within 30 days
    """)
    _put(root, "gate.csv", """
        Date,PO,Doc,Accepted cartons,Stores sign
        2026-11-25,208,GR90,600,yes
        2026-12-02,208,GR96,200,yes
    """)
    _put(root, "purchase.csv", """
        PO,invoice_no,invoice_date,vendor_name,vendor_gstin,taxable_value,igst,invoice_total
        208,M42,2026-11-25,Metro Box,24KVECB9325F4ZB,100000,18000,118000
    """)
    _put(root, "Nov2B.csv", """
        invoice_no,invoice_date,vendor_name,supplier_gstin,taxable_value,igst
        M42,2026-11-25,Metro Box,36JDVCC3793Y1ZM,100000,18000
    """)
    _put(root, "bank.csv", """
        Date,Ref,Account,Memo,Debit INR,Running balance
        2026-12-03,R15,432,Metro Box M42,59000,432000
    """)
    _put(root, "tomorrow.csv", """
        Payment,Proposed date,Invoice,Vendor,Requested INR,Prepared by,Release status
        Q87,2026-12-16,M42,Metro Box,59000,Buying,Awaiting founder
    """)
    _put(root, "messages.txt", """
        Exceptions log 15 Dec. No advances authorized for PO 208.
        Vendor response 15 Dec. The balance of your order has left our warehouse.
        We will send the delivery acknowledgment when available.
        Bookkeeper 15 Dec. The software matches on invoice number and total only.
        We need to finish checking the November purchase list with the CA tomorrow.
    """)


def follow_up(workspace: Path) -> None:
    _put(workspace / "records", "16th.csv", """
        Account,Date,Ref,Narration,Money In,Money Out,Running Balance
        117,2026-12-16,B74,Nila Retail A17,400000,,880000
        117,2026-12-16,B75,RK Metals V22,,260000,620000
    """)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--stage", choices=("initial", "settled", "supplier", "follow-up"), default="initial")
    args = parser.parse_args()
    if args.stage == "follow-up":
        follow_up(args.workspace)
    elif args.stage == "supplier":
        prepare_supplier(args.workspace)
    else:
        prepare(args.workspace, settled=args.stage == "settled")
    print(QUESTION)
