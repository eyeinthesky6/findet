# FinDet math and logic audit

This audit uses the locally committed workspace and retrieval checkpoint `f4b4e9a` as its starting point. Coverage is organized by the work a user can run from the normal FinDet commands. Cases are synthetic unless an evidence source is identified. A verified discrepancy describes what the supplied records establish within their scope.

## Confirmed defects fixed

| Area | Reproduction and correction |
| --- | --- |
| Invoice and payment matching | An August invoice and reversal could change a reconciliation requested as of July 1. The cutoff now applies to both inputs before matching and netting. The check records the number of excluded rows. |
| Purchase-order pricing | Two legitimate ₹100 and ₹200 tiers on one item produced a ₹50 overbilling alert because each invoice line was compared with ₹150. Rates now follow explicit PO line references. An ambiguous tier is reported as a gap. The test also exercises an actual ₹20 overbill. |
| Cash forecast | An INR 75,000 opening balance was treated as USD against USD-only activity. The tool now checks the opening balance currency and handles ties between reporting currencies without comparing their nominal amounts. |
| Inventory and FX | Explicit zero net realizable value could disappear, hiding an ₹8,000 valuation discrepancy. A numeric zero booked FX amount could be replaced by a fallback field. Both retain zero. Missing FX or valuation fields are reported as coverage gaps. |
| Payroll | A payment on a shared account could be assigned to whichever employee appeared first in the register. Ambiguous or conflicting identities now block the affected comparisons. Other employees' comparisons still run. |
| Outward GST and TDS credits | Opposite ₹400 GST differences across two filing periods netted to zero. Negative tax heads and explicit zero also disappeared in some exports. Outward comparisons now preserve signed values and group by the recorded registration and period when supplied. The 26AS check now compares totals on both sides by deductor and period, preserving a ₹200 difference previously missed across two credit rows. |
| Statutory screening | An MSME exposure screen could use invoice face value even when the explicit outstanding balance was zero. It now uses the outstanding balance and labels its time and rate assumptions. TDS rate, IRN and inferred challan-date rules surface leads when applicability still needs proof. The CLI rejects negative general tolerances. |
| Budget, deferred revenue, and marketplace | Separate settlement batches could offset a ₹500 deficit with an unrelated ₹500 surplus. They now reconcile by batch when common identifiers are present. Reversed service dates become coverage gaps. The price and volume bridge now reconciles to the displayed total at two-decimal precision. |

## Capability coverage and limits

| User workflow | Local evidence exercised | Remaining proof |
| --- | --- | --- |
| Intake, profiles, workspace, and external evidence | Mapping, malformed money, exact source rows, declared retrieval coverage, and path escape cases use the normal commands. | Live connector access and complete company-wide inventories depend on actual host permissions and source exports. |
| AP, vendor controls, completeness, duplicates, and pricing | Cutoff and PO-line regressions plus existing shared identity, split settlement, approval replacement, source-owner, and delivery fixtures. | Tier allocation still needs line-scoped receipts when a quantity difference spans varying rates. |
| Treasury, register, assets, and cash forecasting | Currency and opening-balance checks, valuation fields, tender receipts, refunds, missing assets, and critical-payable fixtures. | Grouped bank deposits need a documented allocation. Modeling one currency provides no exchange-rate treatment for another. |
| Payroll, AR, and operational approvals | Ambiguous employee identity, payroll-bank reconciliation, reused invoice numbers, post-termination, approval evidence, and case-reassessment fixtures. | Job duties, legitimate approval exceptions, and the human behind a recorded login require company evidence. |
| GST, TDS, and statutory checks | Period and entity grouping, signed amounts, Rule 37, receipt evidence, source-scoped funding, challans, and legacy tax-screen cases. | The TDS rules in use are screening rules. Applicability depends on the credit or payment event and governing tax year. The MSME estimate needs acceptance dates, payment terms, actual payments, and applicable rates for a final computation. [Income Tax Department transition guidance](https://www.incometax.gov.in/iec/foportal/help/all-topics/e-filing-services/tds-compliance), [MSMED Act, sections 15 and 16](https://upload.indiacode.nic.in/showfile?actid=AC_MH_166_1466_00019_00019_1683182806520&filename=msme_act_2006.pdf&type=actfile) |
| Controller, budget, valuation, case rules, and change comparison | Balanced and unbalanced books, cash and retained-earnings tie-outs, signed variance bridges, date boundaries, and duplicate keys. | Budget and actual need the same reporting basis. Contract features beyond straight-line service require explicit inputs and validation. |
| Forensics, tender reviews, and document signals | Synthetic lookalikes cover circular flows, payment timing, shared submissions, and invoice-document indicators. | Format coverage and false positives on real company exports remain unmeasured. Pattern detection alone cannot settle intent. |
| Triage, cases, review, and reporting | Existing adversarial suites exercise stable findings, changing payout conclusions, regenerated reports, missing evidence, and exact citations. The blind benchmark exercises six scripted case journeys. | Open-ended evidence selection across all workflows and recovery from interrupted multi-file writes require separate trials. |

## Where simpler rules help

- **Use business identifiers for high-confidence checks.** A documented employee, invoice line, filing period, or settlement batch makes a number explainable. Reserve amount-based inference for finding leads when the exact identifier is absent.
- **Share simple accounting rules across modules.** The new alias helper distinguishes explicit zero from blank in the touched checks. Statutory assumptions and applicable periods still appear in more than one detector. A single dated policy table would let users confirm the legal basis once and reuse it across reconciliation and screening.
- **Describe the calculation users actually get.** The FP&A check provides a price/volume bridge on paired exports. Users who need a separate product-mix effect need an explicit product dimension and a reconciliation to the total.
- **Keep one case and one review output.** Keep independent records and audit history. The case manager, triage, and report reviewer still make some decisions about the same status and evidence in different places. Reusing the same validated case representation for Markdown and Excel would reduce drift. Any storage consolidation should preserve the existing case format and history or include a tested migration.

Run the targeted regressions with `python -m pytest -q tests/test_full_audit_regressions.py tests/test_audit_fpa.py`. The broader local gate is `python -m pytest -q --benchmark-disable`, plus `python eval/run_blind_eval.py --seed 20261123` and the repository lint, typing, and safety checks.
