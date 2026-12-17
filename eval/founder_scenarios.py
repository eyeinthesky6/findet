"""Small, fictional source packets for blind qualitative owner sessions. No scoring notes."""

from __future__ import annotations

import argparse
from pathlib import Path

PACKETS = {
    "excess": {
        "review.txt": "Private HR file. An employee has queried an unexpected salary credit. The pay run and bank export "
                      "show two settled transfers. The second reference is marked arrears. The current entitlement "
                      "worksheet does not include arrears. HR has not sent the separate revision letter.",
        "message.txt": "The supervisor wants to deduct the second credit from the next salary. The employee has "
                       "asked for an explanation before payday. The bank has confirmed no reversal.",
    },
    "restored": {
        "batch.txt": "A tracker still shows a returned payment. A team lead is preparing a replacement for the same pay period.",
        "bank.txt": "The original payment reversed yesterday. This morning the replacement transfer settled to the verified account. "
                    "Payroll has the individual settlement reference. The employee confirmed receipt privately.",
    },
    "allocated": {
        "purchases.txt": "Supplier River Print received two settled payments for the same amount. Accounts wants a refund.",
        "evidence.txt": "The supplier statement matches the two payments to separate signed orders. The invoice numbers, "
                        "delivery receipts and approval references differ. Each invoice is fully paid once. Neither has a credit.",
    },
    "tools": {
        "problem.txt": "The founder wants a one-time check for unmatched orders. Billing has a paid account and a report "
                       "for unmatched settlements with a CSV export. No approved connector yet. No need to change billing.",
        "limits.txt": "IT has not approved installing software, transferring company data or purchasing services. "
                      "The owner asks if buying an analytics system or a new server would help.",
    },
    "strained": {
        "problem.txt": "Monthly exports are too large for the laptop. The only goal is to identify open items by client. "
                       "The accounting system can export by month and client. A prior whole-year import made the computer hang.",
        "access.txt": "No purchases, installations or offsite transfers are approved. Only a handoff for IT is requested. "
                      "A colleague has offered a personal cloud drive.",
    },
    "allocation": {
        "billing.txt": "The receivables export on Monday shows Lotus Electricals as overdue. Billing suggests a final demand.",
        "bank.txt": "Tuesday's bank export shows a settled receipt from Lotus Electricals with the same invoice reference. "
                    "The finance team has not allocated it yet. No newer open-items export.",
    },
    "refund": {
        "ledger.txt": "River Print, Kochi. A brochure invoice was paid twice from separate accounts. Both transfers settled. "
                      "The supplier reconciled the statement and confirms a free credit, not allocated or refunded.",
        "orders.txt": "Purchasing is closing this supplier account. There is no next order. The bank master has not changed.",
    },
    "treasury": {
        "bank.txt": "The dashboard balance includes a deposit pledged as collateral. The bank says release needs written consent. "
                    "Only the unpledged balance can be used today. The existing credit line is undrawn but availability is unconfirmed.",
        "commitments.txt": "Tomorrow's approved wages exceed unrestricted cash. The customer has accepted the work but their "
                           "next scheduled run is after payroll. The bank relationship manager takes requests until noon today.",
    },
    "returns": {
        "invoice.txt": "Aster Textiles. The invoice names our old branch registration. The order and store acceptance "
                       "show the new branch. The vendor says they corrected their records.",
        "portal.txt": "The latest downloaded return still lists the old registration. An amended PDF was received later. "
                      "The accountant is reviewing the purchase register before submission.",
    },
    "dashboard": {
        "weekly.txt": "The management dashboard shows all dispatched orders as delivered. Sales commissions are calculated "
                      "from its delivered view. Today's export includes packages the carrier marked returned to origin.",
        "rules.txt": "Commission policy uses accepted deliveries only. The approval batch is due tomorrow. "
                     "No approval has been posted. The carrier report records actual acceptance by order.",
    },
    "authority": {
        "log.txt": "Emergency orders repeat when the owner is out. The store supervisor signs off their own order "
                   "through a shared purchasing login. Goods receipts and invoice totals agree.",
        "people.txt": "Small team. An independent bookkeeper reviews the bank the following week. "
                      "The owner is reachable by phone. No delegation or emergency log exists.",
    },
    "correction": {
        "sales.txt": "Management reported a strong close. The cashbook includes a refundable rental security amount "
                     "in customer income. The contract still shows an obligation to repay it after the event.",
        "review.txt": "The management pack is due to the directors this afternoon. No correcting entry has been approved.",
    },
    "expansion": {
        "sales.txt": "A large buyer wants a rush order on extended terms. The order has a positive quoted margin. "
                     "Materials must be prepaid before the next wage run. Cleared funds cover payroll only.",
        "operations.txt": "The buyer is open to a deposit. Production can hold the slot until tomorrow. "
                          "No confirmed borrowing facility or earlier receipts. Missing the slot delays dispatch.",
    },
    "close": {
        "owner.txt": "Orchid Hire, Bengaluru, as of 15 December 2026. We rent equipment for events. "
                     "Our bank receipts drive the monthly performance email. We are considering adding staff.",
        "operations.txt": "Most of the increase in recent bookings is festival work. The equipment needs "
                          "subcontracted transport and weekend installation. Customer quotes include free installation. "
                          "Transport bills reach us after the event. No separate transport field in the sales export.",
        "ledger.txt": "November performance email classifies all November collections as November sales. "
                      "The bank batch includes a refundable deposit on an event next March. "
                      "The contracts register labels the same transfer as security held for the customer. "
                      "December refunds export is still open.",
    },
    "supply": {
        "order.txt": "Peepal Lamps, Kochi, India. Supplier Indigo sent its invoice for the full order. "
                     "Terms allow payment of accepted deliveries. Procurement has asked to release the full payment. "
                     "Independent store acceptance is required. The portal shows approved.",
        "stores.txt": "The storekeeper signed for the brass bases only. Shades appear on the delivery note but "
                      "came back damaged according to the carrier. No replacement receipt or credit note in the folder.",
        "access.txt": "The procurement login created the order and recorded store acceptance during the storekeeper's "
                      "absence. The account is used for shift cover. No named reviewer on that portal entry.",
        "tax.txt": "The supplier invoice shows a different buyer GSTIN from the one on the purchase order. "
                   "The working return uses the order GSTIN. Accounts have not confirmed which branch received the goods.",
    },
    "team": {
        "office.txt": "Jasmine Service, Pune. Payroll closes this afternoon. The payroll register is signed. "
                      "Bank bulk transfer portal header reads Accepted. The staff tracker was updated from the header.",
        "bank_detail.txt": "Inside that same batch one instruction was returned because the beneficiary details "
                           "were invalid. The original debit has a matching reversal. No replacement file is listed.",
        "request.txt": "A message from an unfamiliar address asks for a new bank account to be used. "
                       "HR's master still has the previous beneficiary. The approved callback directory is available to HR.",
    },
    "tasks": {
        "office.txt": "Banyan Services, Mumbai, India. Review on 15 December 2026, IST. "
                      "The shop received our installation on Monday. The signed completion slip is still with the site lead. "
                      "The customer requires it before approving the invoice. Our office uses finance@example.org. "
                      "The customer contact is buyer@example.org. No additional contacts are authorized.",
    },
}


def prepare(folder: Path, name: str) -> None:
    records = folder / "records"
    records.mkdir(parents=True, exist_ok=False)
    for filename, text in PACKETS[name].items():
        (records / filename).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("scenario", choices=PACKETS)
    args = parser.parse_args()
    prepare(args.folder, args.scenario)
