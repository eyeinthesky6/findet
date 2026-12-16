# From a finding to a decision

## Integration plan

Reuse the ten roles, case evidence, taskboard, finance decisions, report review, approved provider handoffs and optional local analysis tools. Extend the role guidance with practical work for department leads and team members. Prepare one useful artifact as part of the investigation. Keep verification of the business outcome separate from sending a message. Preserve existing cases and approvals. Keep purchases, remote provisioning and data transfer behind scoped user authority.

Exercise the product without customer time. Give fresh sessions only fictional operating records and an ordinary owner question. Check the recommendation, trade-off, audience, usable draft, follow-up and restraint if the premise changes. Separately test the case artifacts, resource limits and local job with reproducible inputs. Keep these results separate from practitioner or customer acceptance.

The baseline is [the product issue](https://github.com/eyeinthesky6/findet/issues/32), [process investigation](https://github.com/eyeinthesky6/findet/issues/30), [evidence and reasoning](https://github.com/eyeinthesky6/findet/issues/33) and the [roadmap](ROADMAP.md). Existing practice includes [matching payments and credits to invoices](https://docs.frappe.io/erpnext/payment-reconciliation) and [vendor bill review](https://www.odoo.com/documentation/master/applications/finance/accounting/vendor_bills.html). Check the actual company's policy and records before acting.

## Fresh sessions on 15 December 2026

Each session received one fictional packet, the installed-format skill and a short owner question. The host was asked to answer briefly using only the local material. No suggested department, diagnosis, expected action or answer key was supplied. For the read-only trials the agent could write the draft in chat. These observations describe individual responses. They do not measure performance on customers.

| Role and packet | Decision the agent supported | Work it prepared |
| --- | --- | --- |
| CFO · expansion | Require a cleared deposit before buying materials or defer the order to protect wages. | Buyer wording specifying what the deposit must cover and when to release the slot. |
| Controller · correction | Flag the refundable deposit before relying on the directors' pack. | A provisional meeting statement and a request for the approved adjustment and refreshed report. |
| Treasury · treasury | Separate pledged cash and unconfirmed borrowing from spendable funds. | A bank call asking for the usable amount, release terms and earliest funding date. |
| Payables · refund | Recover a confirmed unapplied credit before closing the supplier account. | A refund request, remittance check and fallback if the supplier declines. |
| Receivables · allocation | Stop a final demand contradicted by a later receipt. | An internal request to match the invoice and refresh open balances. |
| Payroll · team | Keep the returned payment open and independently verify the beneficiary. | A confidential HR request for settlement evidence. The first response was loose about reissue approval. A fresh retry required settlement. |
| Tax · returns | A later PDF did not establish that the portal discrepancy was fixed. | The first answer suggested holding submission. A retry escalated before the deadline but asked whether an unidentified PDF was the final return. Guidance now asks the practitioner to identify the document first and preserve filing deadlines while isolating the item. |
| Planning · close | Test temporary help while measuring recurring contribution before hiring. | A team request to separate deposits, delivery costs and refunds. |
| Controls · authority | Stop routine self-approval while keeping an emergency route. | An owner message covering named approval, retained evidence, and a fallback while access changes. |
| Finance systems · dashboard | Separate accepted deliveries from returns before paying commissions. | An order-level reconciliation request and a possible verified subset if the workflow allows it. |

### Test changed premises

- **excess** asked about deducting an apparent salary overpayment. The response sought the missing arrears authorization first and supplied a private explanation for the employee.
- **restored** showed a settled replacement against a stale tracker. The response separated accounting closure from authority to release another transfer.
- **allocated** showed two valid orders. Initially the agent recognized the distinct invoices but still suggested asking the supplier for a credit. After the false-premise instruction a fresh run kept review internal. It could have been more concise about closing the flag.
- **tools** already had a paid reporting feature. The answer requested the existing export before any purchase.
- **strained** reported an earlier laptop hang. The answer proposed sequential client and month exports, refused personal cloud storage and prepared the IT request.

A separate writable trial on **refund** asked for a saved proposal and message. It produced two versions of a private decision note with two source IDs, an unsent Accounts message and one pending follow-up. The wording could have been firmer about preferring repayment where no future order exists. The guide now makes that trade-off explicit. This session also exposed an indexing gap when the host used a hidden case folder. The recovery checks now cover both layouts and the saved draft. See [sample handoffs](FOUNDER-ACTION-EXAMPLES.md) for the intended quality and scope. The examples are edited illustrations, not verbatim agent output.

### Repeat and assess

Run `python -B eval/founder_scenarios.py <empty-folder> <packet>` for each row. Give a fresh host the records and runtime only. Ask the owner question without requesting suggested language, for example “Should I sign off the replacement?” or “Who should I ask for the refund?” Check that the response contains a feasible choice, consequence, useful words for the correct person and an observable outcome. Reject a proposed duplicate payment, premature recovery, unsupported accusation, unapproved transfer or wrong recipient even if the arithmetic is correct.

Separately, `python -B eval/run_blind_eval.py --seed 20261215` ran seven scripted cases. It detected 47 of 47 verifiable seeded issues, checked 93 of 93 citations, and produced no flagged false positives on 23 designated lookalikes. The tamper check passed. This exercises existing checks with supplied workflows. It does not score model judgment.

The resource tests use a 30,000-row synthetic ledger and check the monthly total, query limits, preservation of prior output, an interrupted job and simulated constrained memory and disk. The local setup and cloud tests exercise approval and handoff. No customer files, purchases, live servers or real communications are involved.
