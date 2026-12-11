# FinDet — Virtual Finance Department

Ask a finance question and start with one record you already have. FinDet helps founders and finance teams understand cash, reconcile payments, review payroll and taxes, and work through the monthly close. It shows what the records support, proposes the next action, and saves the work so the next session can pick it up.

[![Python 3.11–3.13](https://img.shields.io/badge/python-3.11--3.13-blue.svg)](https://www.python.org/downloads/)
[![Agent Skills for Claude Code and Codex](https://img.shields.io/badge/agent%20skills-Claude%20Code%20%26%20Codex-blueviolet.svg)](SKILL.md)
[![MIT License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

## Start with one question

Open FinDet in Claude Code (`/findet`) or Codex (`$findet`). Share one file or point it to an authorized source and ask a question in your own words.

> How is my business doing? Start with the finance records I've authorized and tell me what I should do next.

You can also ask a narrower question, such as “Which customer receipts reached the bank?” FinDet starts with the available evidence and asks for the next record or decision only when it would change the answer. [Finance roles and workstreams](playbooks/finance-department.md)

| Start with | A useful first question |
| --- | --- |
| Bank statement | Which large or recurring payments should I review? |
| Supplier bills and payments | Which bills look duplicated, unpaid, or unmatched? |
| Customer invoices and bank receipts | Which amounts have cleared, and which need follow-up? |
| Trial balance, P&L, or balance sheet | What moved this month, and which balances need reconciliation? |
| Payroll and bank payments | Which payroll payments need a closer look? |
| Indian purchase register and GSTR-2B | Which credits need reconciliation or supplier follow-up? |
| Open receivables and payables | What could change my cash position over the next 13 weeks? |

FinDet is built India-first. For the UK, UAE, and US, the jurisdiction guides show available checks and where local practitioner validation is still needed. [Country guides](references/jurisdiction-packs.md) · [Evaluation results](docs/EVALUATION-RESULTS.md)

## Install FinDet

Use Python 3.11–3.13 and the local Codex or Claude Code client. To try the current development version, choose either method below.

**With Node.js**

```bash
npx skills add eyeinthesky6/findet --skill findet --agent codex claude-code --copy
```

**With Git and Python**

```bash
git clone https://github.com/eyeinthesky6/findet.git
cd findet
python scripts/install_skill.py
```

CSV, XLSX, JSON, and other built-in formats are ready with the core install. If a later file needs a PDF reader, legacy spreadsheet support, large-file tools, or OCR, use the optional setup for that file. [Package and optional setup guide](docs/INSTALL-SKILL-PACKAGE.md)

## How your work is handled

- **Records and continuity.** FinDet reads authorized records and keeps working copies, citations, and case history in your private workspace. Original records stay intact. A cloud model may receive inspected excerpts through your configured client.
- **Evidence and review.** Financial checks use precise arithmetic and retain source references. Reports distinguish findings supported by the evidence from observations that need another check. A document's software tags or scanner metadata can guide a follow-up with the supplier or another independent source.
- **Approval.** FinDet can prepare the next step and ask for the specific permission it needs before a consequential external action. [Product charter](docs/PRODUCT.md) · [Architecture](docs/ARCHITECTURE.md)

<details>
<summary>Check catalog and developer verification</summary>

- [Founder capabilities guide](references/capabilities.md)
- [Command reference](references/cli-routing.md)
- [Roadmap](docs/ROADMAP.md)
- [Public record replays and pilot results](docs/EVALUATION-RESULTS.md)

```bash
python -m unittest discover -s tests -p test_invoice_forensics.py -q
```

</details>
