# Finance source notices

## Procedure sources

FinDet adaptations, modified from the linked upstream revisions. These are rewritten procedures and selected extracts. We combined overlapping work, changed examples and added cross-checks. We removed vendor-specific execution steps, mandatory connectors, fixed calendars, default thresholds and assumptions about approval or filing authority. These references need no third-party installation. Use only the relevant section.

| Upstream source | What FinDet uses | Where to inspect the adaptation |
| --- | --- | --- |
| [Anthropic Finance](https://github.com/anthropics/knowledge-work-plugins/tree/cda82fc853026cda5cfac488ea6d931cf5c89859/finance/skills) | `journal-entry-prep`, `reconciliation`, `financial-statements`, `close-management` | [Close, journals, reconciliations and statements](books-and-close.md) |
| Anthropic Finance | `variance-analysis`, `audit-support` | [Variance bridge](performance-and-strategy.md#explain-profit-and-cash) and [control sampling](investigation-and-controls.md#test-the-control-and-draft-the-sop) |
| [Anthropic Financial Analysis](https://github.com/anthropics/financial-services/tree/18162e3e891fc005e5e44523e392e73a1a202da8/plugins/vertical-plugins/financial-analysis/skills) | `audit-xls`, `clean-data-xls`, `3-statement-model` | [Spreadsheet review](books-and-close.md#audit-a-spreadsheet-before-relying-on-it) and [linked model](performance-and-strategy.md#build-a-usable-model) |
| Anthropic Financial Analysis | `competitive-analysis`, `dcf-model` | [Competitive evidence](performance-and-strategy.md#evaluate-customers-and-demand) and [investment assumptions](performance-and-strategy.md#decide-on-an-investment) |
| [Anthropic Private Equity](https://github.com/anthropics/financial-services/tree/18162e3e891fc005e5e44523e392e73a1a202da8/plugins/vertical-plugins/private-equity/skills) | `portfolio-monitoring`, `unit-economics`, `returns-analysis` | [Customer contribution, monitoring and returns](performance-and-strategy.md) |
| Anthropic Private Equity | `dd-checklist`, `dd-meeting-prep`, `ic-memo`, `value-creation-plan` | [Diligence, investment recommendation and measured follow-up](performance-and-strategy.md#challenge-and-follow-through) |
| Open Money | `finance-context`, `close-calendar`, `daily-close-status`, `fixed-asset-check` | [Takeover, close calendar, status and fixed assets](books-and-close.md) |
| Open Money | `invoice-intake-coding`, `three-way-match`, `vendor-onboarding-check`, `payment-prioritisation`, `vendor-statement-reconciliation`, `daily-cash-position` | [Daily cash, payment selection and bill reconciliation](payments-and-people.md) |
| Open Money | `gst-input-credit-check`, `tds-deduction-advisor`, `msme-payment-watch`, `expense-gst-capture` | [Questions and evidence for the accountant](payments-and-people.md#indian-evidence-for-the-accountant) |
| Open Money | `expense-policy-checker`, `card-reconciliation`, `travel-per-diem-audit`, `duplicate-claim-finder`, `receipt-claim-review`, `reimbursement-batch-prep`, `expense-policy-drafter` | [Expenses, travel, advances and reimbursements](payments-and-people.md#payroll-and-employee-spending) |
| Open Money | `budget-burn-alert`, `finance-controls-health-check` | [Committed spend](performance-and-strategy.md#explain-profit-and-cash) and [controls](investigation-and-controls.md) |
| Open Money | `duplicate-invoice-detector`, `approval-routing`, `close-readiness-scorecard`, `flux-analysis-explainer`, `journal-entry-review`, `accruals-prepaids`, `intercompany-reconciliation`, `cutoff-check`, `audit-trail-pack`, `13-week-cash-forecast` | [Earlier edited procedures](finance-procedures.md) |
| Finic | `hunting.md`, `fraud-patterns.md`, `output-conventions.md` | [Search for new patterns, alternative explanations and investigation handoff](investigation-and-controls.md) |
| Finic | `triage.md`, `investigation.md`, `linkage-attributes.md` | [Earlier investigation selections](finance-procedures.md#linkage-attributes) |

Additional adaptations at the same revisions cover [Open Money intercompany and reversal testing](tests-cash.md#reconcile-two-companies-before-combining-them), [Anthropic unit economics and retention](tests-performance.md#did-growth-improve-the-economics), [Finic prior-case searches](tests-investigation.md#find-a-genuinely-new-exposure) and [Anthropic control design and operation](tests-investigation.md#test-whether-a-control-actually-works). Examples and decision tests have been rewritten for smaller businesses. Use only the authorized company's history. No upstream connector, fixed date, rate or execution privilege is inherited.

The Open Money and Finic revisions and MIT notices follow. The OpenFPA attribution concerns the separate historical toolkit only. The portable skill contains no OpenFPA code.

## Department procedures and handoffs

The following parts of [department reviews](department-reviews.md) adapt the pinned revisions above and below. FinDet uses the method with the owner's actual policy and source evidence. The agent selects the appropriate test. No upstream agents, connectors, threshold defaults or filing actions run here.

| Source procedure | Adaptation in FinDet |
| --- | --- |
| Open Money `close-readiness-scorecard`, `accruals-prepaids` | [Controller](department-reviews.md#controller) checks estimate roll-forward, double recognition and what still prevents closing. |
| Open Money `13-week-cash-forecast` | [Treasury](department-reviews.md#treasury) tests the intraweek low. [Planning](department-reviews.md#planning) preserves the prior forecast and explains misses. |
| Open Money `duplicate-invoice-detector`, `approval-routing` | [Payables](department-reviews.md#payables) groups one obligation across invoices. [Controls](department-reviews.md#controls) checks the effective delegation. FinDet independently requires actual bank proof before calling a duplicate paid. |
| Open Money `audit-trail-pack`, Anthropic Finance `reconciliation` | [CA and CS](department-reviews.md#ca-cs) tracks partial evidence by request. [Tax](department-reviews.md#tax), [payroll](department-reviews.md#payroll) and [collections](department-reviews.md#receivables) carry the unresolved difference to independent settlement evidence. |
| Finic `hunting.md`, `linkage-attributes.md` and Anthropic Finance `audit-support` | [Controls](department-reviews.md#controls) tests concentration against ordinary activity and retests the original population separately from new links. |
| Anthropic Private Equity `unit-economics`, `value-creation-plan` and Finance `variance-analysis` | [Commercial](department-reviews.md#commercial) compares displaced work. [Analytics](department-reviews.md#analytics) separates losses from expansion. [Strategy](department-reviews.md#strategy) sets a measurable hurdle. The [CFO](department-reviews.md#cfo) weighs value, liquidity and authority separately. |
| Anthropic Financial Analysis `audit-xls` | [Finance systems](department-reviews.md#finance-systems) checks formula continuity, boundaries, hardcoded values and affected decisions. |

## Business model procedures

[Investigation index](business-models.md). The procedures adapt selected methods, change examples and tests, and leave all access and action decisions with the host and owner. No upstream connector or client data is required.

- [Anthropic small business month-end prep](https://github.com/anthropics/knowledge-work-plugins/blob/main/small-business/skills/month-end-prep/SKILL.md), file revision `6eaef1246dd01eaed428eb7516d554ed2d6a5dbe`, Apache 2.0 below. Adapted processor-to-bank reconciliation, coverage of empty exports and source fallbacks for [marketplaces](model-marketplace.md) and [food service](model-restaurant.md). Combine with [Stripe payout definitions](https://docs.stripe.com/reports/payout-reconciliation) when applicable. Preserve failed, manual and pending transfers separately.
- [Miron Briley's menu engineer](https://github.com/miron-tech/restaurant-claude-skills/blob/main/.claudeskills/menu-engineer-SKILL.md), file revision `3dab840457da1fa47bf9240dc94c697c1bcc37f0`. Adapted mix versus contribution in [restaurants](model-restaurant.md), adding capacity and waste tests. No fixed target uplift. MIT notice below.
- Reuse the previously credited Anthropic variance, Open Money three-way match, close and duplicate controls, and Finic alternative explanations with the [existing process packs](../playbooks/process-reviews.md#choose-the-comparison). For [service work](model-services.md), [manufacturing](model-manufacturing.md) and [distribution](model-distribution.md) see ERPNext [invoicing from time](https://docs.frappe.io/erpnext/sales-invoice-from-timesheet), [scrap and process loss](https://docs.frappe.io/erpnext/scrap-management) and [pricing rules](https://docs.frappe.io/erpnext/pricing-rule). For [retail](model-retail.md) compare [Shopify inventory metrics](https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/default-reports/inventory-reports) with the seller's stock definitions.
- [Subscriptions](model-subscriptions.md) draw on [RevenueCat cohort eligibility](https://www.revenuecat.com/docs/dashboard-and-metrics/charts/subscription-retention-chart) and [Stripe asynchronous metering](https://docs.stripe.com/billing/subscriptions/usage-based/recording-usage-api). Check actual platform semantics and buyer terms.
- For [construction](model-construction.md) compare [AIA progress payment guidance](https://help.aiacontracts.com/hc/en-us/articles/1500009308242-Instructions-G702-1992-Application-and-Certificate-for-Payment) with local contract terms. For [claims](model-healthcare.md) consult the applicable payer's documentation. Use [fleet utilization guidance](https://afdc.energy.gov/conserve/rightsizing) to inform [logistics](model-logistics.md). These are research references. Local agreements and rules govern.

### Menu engineer notice

```text
MIT License

Copyright (c) 2026 Miron Briley

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## [bankopen/finance-skills](https://github.com/bankopen/finance-skills/tree/8cbec39ce6c121c8d91cd637e8e09f2ba812e5f4)

Revision `8cbec39ce6c121c8d91cd637e8e09f2ba812e5f4`. Edited selections of ten SKILL.md procedures in finance-procedures.md, named after their upstream folders.

MIT License

Copyright (c) 2026 Open Financial Technologies Private Limited

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## [finic-ai/fraud-investigation-skills](https://github.com/finic-ai/fraud-investigation-skills/tree/03aa5eb9d107ea893d47e1a0569715eab9d5314d)

Revision `03aa5eb9d107ea893d47e1a0569715eab9d5314d`. Selections from references/linkage-attributes.md, triage.md and investigation.md in finance-procedures.md.

MIT License

Copyright (c) 2026 Finic

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USAGE OR OTHER DEALINGS IN
THE SOFTWARE.

## [JeffBrines/openfpa](https://github.com/JeffBrines/openfpa/tree/2b41a9e8691cd2b70b9fd08bcb2a88fdab3a30a3)

Revision `2b41a9e8691cd2b70b9fd08bcb2a88fdab3a30a3`. Adapted pyfpa/backtest/score.py extract_lines for the forecast variance summary in department_analysis.py. Decimal arithmetic, explicit missing observations and the FinDet field names replace the data frame interface.

MIT License

Copyright (c) 2026 Guiderail

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Apache License for adapted Anthropic materials

The Anthropic Small Business, Finance, Financial Analysis and Private Equity adaptations in this package are modified from the sources listed above. See [knowledge-work-plugins licence](https://github.com/anthropics/knowledge-work-plugins/blob/cda82fc853026cda5cfac488ea6d931cf5c89859/LICENSE) and [financial-services licence](https://github.com/anthropics/financial-services/blob/18162e3e891fc005e5e44523e392e73a1a202da8/LICENSE). The following licence text applies to the upstream materials.

```text
                                 Apache License
                           Version 2.0, January 2004
                        http://www.apache.org/licenses/

   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION

   1. Definitions.

      "License" shall mean the terms and conditions for use, reproduction,
      and distribution as defined by Sections 1 through 9 of this document.

      "Licensor" shall mean the copyright owner or entity authorized by
      the copyright owner that is granting the License.

      "Legal Entity" shall mean the union of the acting entity and all
      other entities that control, are controlled by, or are under common
      control with that entity. For the purposes of this definition,
      "control" means (i) the power, direct or indirect, to cause the
      direction or management of such entity, whether by contract or
      otherwise, or (ii) ownership of fifty percent (50%) or more of the
      outstanding shares, or (iii) beneficial ownership of such entity.

      "You" (or "Your") shall mean an individual or Legal Entity
      exercising permissions granted by this License.

      "Source" form shall mean the preferred form for making modifications,
      including but not limited to software source code, documentation
      source, and configuration files.

      "Object" form shall mean any form resulting from mechanical
      transformation or translation of a Source form, including but
      not limited to compiled object code, generated documentation,
      and conversions to other media types.

      "Work" shall mean the work of authorship, whether in Source or
      Object form, made available under the License, as indicated by a
      copyright notice that is included in or attached to the work
      (an example is provided in the Appendix below).

      "Derivative Works" shall mean any work, whether in Source or Object
      form, that is based on (or derived from) the Work and for which the
      editorial revisions, annotations, elaborations, or other modifications
      represent, as a whole, an original work of authorship. For the purposes
      of this License, Derivative Works shall not include works that remain
      separable from, or merely link (or bind by name) to the interfaces of,
      the Work and Derivative Works thereof.

      "Contribution" shall mean any work of authorship, including
      the original version of the Work and any modifications or additions
      to that Work or Derivative Works thereof, that is intentionally
      submitted to Licensor for inclusion in the Work by the copyright owner
      or by an individual or Legal Entity authorized to submit on behalf of
      the copyright owner. For the purposes of this definition, "submitted"
      means any form of electronic, verbal, or written communication sent
      to the Licensor or its representatives, including but not limited to
      communication on electronic mailing lists, source code control systems,
      and issue tracking systems that are managed by, or on behalf of, the
      Licensor for the purpose of discussing and improving the Work, but
      excluding communication that is conspicuously marked or otherwise
      designated in writing by the copyright owner as "Not a Contribution."

      "Contributor" shall mean Licensor and any individual or Legal Entity
      on behalf of whom a Contribution has been received by Licensor and
      subsequently incorporated within the Work.

   2. Grant of Copyright License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      copyright license to reproduce, prepare Derivative Works of,
      publicly display, publicly perform, sublicense, and distribute the
      Work and such Derivative Works in Source or Object form.

   3. Grant of Patent License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      (except as stated in this section) patent license to make, have made,
      use, offer to sell, sell, import, and otherwise transfer the Work,
      where such license applies only to those patent claims licensable
      by such Contributor that are necessarily infringed by their
      Contribution(s) alone or by combination of their Contribution(s)
      with the Work to which such Contribution(s) was submitted. If You
      institute patent litigation against any entity (including a
      cross-claim or counterclaim in a lawsuit) alleging that the Work
      or a Contribution incorporated within the Work constitutes direct
      or contributory patent infringement, then any patent licenses
      granted to You under this License for that Work shall terminate
      as of the date such litigation is filed.

   4. Redistribution. You may reproduce and distribute copies of the
      Work or Derivative Works thereof in any medium, with or without
      modifications, and in Source or Object form, provided that You
      meet the following conditions:

      (a) You must give any other recipients of the Work or
          Derivative Works a copy of this License; and

      (b) You must cause any modified files to carry prominent notices
          stating that You changed the files; and

      (c) You must retain, in the Source form of any Derivative Works
          that You distribute, all copyright, patent, trademark, and
          attribution notices from the Source form of the Work,
          excluding those notices that do not pertain to any part of
          the Derivative Works; and

      (d) If the Work includes a "NOTICE" text file as part of its
          distribution, then any Derivative Works that You distribute must
          include a readable copy of the attribution notices contained
          within such NOTICE file, excluding those notices that do not
          pertain to any part of the Derivative Works, in at least one
          of the following places: within a NOTICE text file distributed
          as part of the Derivative Works; within the Source form or
          documentation, if provided along with the Derivative Works; or,
          within a display generated by the Derivative Works, if and
          wherever such third-party notices normally appear. The contents
          of the NOTICE file are for informational purposes only and
          do not modify the License. You may add Your own attribution
          notices within Derivative Works that You distribute, alongside
          or as an addendum to the NOTICE text from the Work, provided
          that such additional attribution notices cannot be construed
          as modifying the License.

      You may add Your own copyright statement to Your modifications and
      may provide additional or different license terms and conditions
      for use, reproduction, or distribution of Your modifications, or
      for any such Derivative Works as a whole, provided Your use,
      reproduction, and distribution of the Work otherwise complies with
      the conditions stated in this License.

   5. Submission of Contributions. Unless You explicitly state otherwise,
      any Contribution intentionally submitted for inclusion in the Work
      by You to the Licensor shall be under the terms and conditions of
      this License, without any additional terms or conditions.
      Notwithstanding the above, nothing herein shall supersede or modify
      the terms of any separate license agreement you may have executed
      with Licensor regarding such Contributions.

   6. Trademarks. This License does not grant permission to use the trade
      names, trademarks, service marks, or product names of the Licensor,
      except as required for reasonable and customary use in describing the
      origin of the Work and reproducing the content of the NOTICE file.

   7. Disclaimer of Warranty. Unless required by applicable law or
      agreed to in writing, Licensor provides the Work (and each
      Contributor provides its Contributions) on an "AS IS" BASIS,
      WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
      implied, including, without limitation, any warranties or conditions
      of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A
      PARTICULAR PURPOSE. You are solely responsible for determining the
      appropriateness of using or redistributing the Work and assume any
      risks associated with Your exercise of permissions under this License.

   8. Limitation of Liability. In no event and under no legal theory,
      whether in tort (including negligence), contract, or otherwise,
      unless required by applicable law (such as deliberate and grossly
      negligent acts) or agreed to in writing, shall any Contributor be
      liable to You for damages, including any direct, indirect, special,
      incidental, or consequential damages of any character arising as a
      result of this License or out of the use or inability to use the
      Work (including but not limited to damages for loss of goodwill,
      work stoppage, computer failure or malfunction, or any and all
      other commercial damages or losses), even if such Contributor
      has been advised of the possibility of such damages.

   9. Accepting Warranty or Additional Liability. While redistributing
      the Work or Derivative Works thereof, You may choose to offer,
      and charge a fee for, acceptance of support, warranty, indemnity,
      or other liability obligations and/or rights consistent with this
      License. However, in accepting such obligations, You may act only
      on Your own behalf and on Your sole responsibility, not on behalf
      of any other Contributor, and only if You agree to indemnify,
      defend, and hold each Contributor harmless for any liability
      incurred by, or claims asserted against, such Contributor by reason
      of your accepting any such warranty or additional liability.

   END OF TERMS AND CONDITIONS

   APPENDIX: How to apply the Apache License to your work.

      To apply the Apache License to your work, attach the following
      boilerplate notice, with the fields enclosed by brackets "[]"
      replaced with your own identifying information. (Don't include
      the brackets!)  The text should be enclosed in the appropriate
      comment syntax for the file format. We also recommend that a
      file or class name and description of purpose be included on the
      same "printed page" as the copyright notice for easier
      identification within third-party archives.

   Copyright [yyyy] [name of copyright owner]

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.
```
