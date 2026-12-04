# Trace money across systems

Use a money map the way you use a code map. Start at a bank debit, customer receipt, invoice, payroll line or refund and follow its references into the other records. Keep the structured map in the existing case. Mermaid gives the owner a short view of the stages and gaps. The JSON retains the record IDs, source rows and relationship checks the agent can use for follow-up.

## What else flows with money

| What moves or changes | Example stages | Decision it supports |
| --- | --- | --- |
| **Commitments and permissions** | Quote, order, contract, approval, amendment | Who agreed to pay what, on which terms, and under what authority? |
| **Goods, work and value** | Receipt, timesheet, job completion, asset or service use | Did the business receive the goods, work or access for which it paid? |
| **Money out and back** | Supplier payout, processor settlement, incoming bank credit, refund, deduction recovery | What moved, when, to whom, and what actually came back? |
| **Changes and records** | Credit note, reversal, GL posting, approval log or memo | What changed, what source shows it, and has a promised correction reached the bank? |

Start with one high-value flow. It can be as simple as a ledger invoice with a bank or processor reference. Add approvals, delivery, credits and actual recovery where evidence exists. Use the business flow model already prepared for `propose_hypotheses.py`. Add a few trace stages to the same flow. Omit stages that do not apply. An applicable stage with evidence pending can be declared without an evidence ID.

## Connect the records

1. Discover authorized exports and snapshots through the existing [connected evidence workflow](connected-evidence-and-public-research.md). Confirm company, period and source owner. Register originals or bounded exports in the existing case. Use `map_table.py` for structured tables. For relevant text, emails and PDFs, use the [document intake workflow](hypothesis-driven-investigation.md#prepare-and-run-a-document-backed-check) to locate and verify the exact underlying record. A registered trace snapshot should identify its original message, document or system. The map cites the registered rows.
2. Record each stage's source type and exact keys. Use an authoritative transaction, agreement, PO line, claim, batch or allocation ID. Name the evidence for the key relationship in the case when the key is an approved crosswalk. Use separate entity scopes. Specify `entity_field` if an export includes multiple entities. With it omitted, confirm the whole source belongs to this flow's entity.
3. Declare the expected relationship. A single invoice might have several payment records. A single payment might settle multiple invoices. Use remittance or allocations as an intermediate stage when a simple relationship cannot represent it. Use specialized matching for allocations, conversions, adjustments, amounts, currency and settlement math. The map does not add amounts across stages.
4. Trace both directions. A link can have exact row matches and still have gaps. Check unmatched rows, blank keys, ambiguous cardinalities, currency differences and missing sources. Check normal timing and documented exceptions first. A stage can represent an ERP clearing, a scheduled payment or a bank transaction. Use `cash_out` or `cash_in` for the movement evidence in the scope of the case. Use `record` for ERP evidence of posting or clearing. Proof of who acted, whether independent approval existed, and whether cash moved still comes from the relevant originals.

### Small model example

```json
{
  "business": "Example company",
  "flows": [
    {
      "id": "supplier-spend",
      "entity_id": "CO",
      "workflow": "payments",
      "scope": "April supplier payments",
      "process": "The team approves a bill and pays it by bank transfer.",
      "trace_stages": [
        {"id": "invoices", "label": "Supplier invoices", "kind": "obligation",
         "evidence_id": "E-001", "id_field": "invoice_id", "currency_field": "currency", "amount_field": "amount"},
        {"id": "payments", "label": "Bank debits", "kind": "cash_out",
         "evidence_id": "E-002", "id_field": "payment_id", "currency_field": "currency", "amount_field": "amount"}
      ],
      "trace_links": [
        {"from": "payments", "to": "invoices", "keys": {"invoice_ref": "invoice_id"},
         "cardinality": "many_to_one", "relationship": "settles",
         "question": "Which remittance or invoice establishes what this bank debit paid?"}
      ]
    }
  ]
}
```

Use the actual registered evidence IDs in the case. Supported kinds are `obligation`, `approval`, `delivery`, `cash_out`, `cash_in`, `adjustment`, `control` and `record`. A stage can supply `date_field`, `amount_field` and `currency_field` for the trace. When both stages have a currency field, links also require equal currencies. Fix a confirmed mapping error on a working copy. Use the native matching checks with independently authorized allocations when a link crosses currencies.

```powershell
python "<SKILL_DIR>/scripts/money_map.py" --case-dir "<case-dir>" --model "<case-dir>/working/business-model.json" --out "working/money-map.json" --mermaid-out "working/money-map.mmd" --trace "supplier-spend/payments/PAY-1"
```

Use `--task-id` if the map supports an existing case task. The map lists links and a few example gaps per relationship. The trace returns the records connected to the selected ID, their original row locators and the recorded links. A dotted Mermaid arrow means an incomplete comparison or missing evidence. Arrows describe the selected record relationship. Use neutral labels and role names for diagrams that may be shared.

Run the matching, operational or other native checks that can decide what went wrong. Record material open questions, deadlines and exact source needs in the case. The FinDet Report includes the map run in audit coverage. The map helps choose and interpret checks, including when other joins are unavailable.

For a supplier credit, follow links to the original invoice, any later invoice or offset, and bank refunds. Use [the supplier credit follow-up](vendor-payments.md#follow-a-supplier-credit-through-to-settlement) to check whether the credit is still owed and update the same item as evidence arrives.

## What we learned from existing work

- **REA accounting** separates economic resources, events and actors. It explains why an invoice, physical delivery, approval and payout need distinct records. [McCarthy's REA paper](https://home.business.utah.edu/actme/7410/McCarthy-82.pdf)
- **OCEL 2.0** lets events relate to several objects. It is a useful model for partial deliveries, split payments and grouped settlements. Use a scoped export for process mining when it answers a specific timing or process question. [OCEL 2.0](https://www.ocel-standard.org/)
- **W3C PROV** distinguishes original sources and derived information. FinDet keeps these details in the existing evidence manifest and case journal. [W3C provenance model](https://www.w3.org/TR/prov-dm/)
- **Anthropic's open Finance plugin** is a reference for close, reconciliation, variance and audit-support skills. Borrow the useful workflow ideas, especially explicit source roles and follow-up. Use FinDet's existing numerical checks and scoped case workflow for results. [Finance plugin](https://github.com/anthropics/knowledge-work-plugins/blob/main/finance/README.md) · [Apache 2.0 license](https://github.com/anthropics/knowledge-work-plugins/blob/main/finance/LICENSE)
- **PM4Py** can analyze discovered process variants from compatible event logs. Consider it as a separate trial if a customer has the event history and needs conformance analysis, with the deployment license decided at that point. FinDet's money map uses standard Python and the existing workspace. [PM4Py](https://processintelligence.solutions/pm4py)
