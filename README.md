# FinDet — Virtual Finance Department

Ask a finance question and start with one record you already have. FinDet helps founders and finance teams understand cash, reconcile payments, review payroll and taxes, and work through the monthly close. It shows what the records support, proposes the next action, and saves the work so the next session can pick it up.

[![Python 3.11–3.13](https://img.shields.io/badge/python-3.11--3.13-blue.svg)](https://www.python.org/downloads/)
[![Agent Skills for Claude Code and Codex](https://img.shields.io/badge/agent%20skills-Claude%20Code%20%26%20Codex-blueviolet.svg)](SKILL.md)
[![MIT License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

## Status

Beta. Tested on synthetic data, public company records, and simulated businesses. Not yet validated on a real company's consecutive monthly closes or reviewed by a founder or CA in a live engagement. Run it on copies of your records with a finance person reviewing the output. Published versions are on the [releases page](https://github.com/eyeinthesky6/findet/releases). UK, UAE, and US practitioner validation is open. See [candidate readiness notes](docs/audit/2026-12-16_candidate-readiness.txt).

## Start with one question

Open FinDet in Claude Code (`/findet`) or Codex (`$findet`). Share one file or point it to an authorized source and ask a question in your own words.

> How is my business doing? Start with the finance records I've authorized and tell me what I should do next.

You can also ask a narrower question, such as “Which customer receipts reached the bank?” FinDet starts with the available evidence and asks for the next record or decision only when it would change the answer. [Finance roles and workstreams](playbooks/finance-department.md)

| Start with | A useful first question |
| --- | --- |
| Bank statement | Which large or recurring payments should I review? |
| Supplier bills and payments | Which bills look duplicated, unpaid, or unmatched? |
| Customer invoices and bank receipts | Which amounts have cleared, and which need follow-up? |
| Agreement, board papers or accountant’s questions | What still needs confirmation from our CA or company secretary before we proceed? |
| Product, customer or branch performance | Would stopping a loss-making line actually save money? |
| Trial balance, P&L, or balance sheet | What moved this month, and which balances need reconciliation? |
| Payroll and bank payments | Which payroll payments need a closer look? |
| Indian purchase register and GSTR-2B | Which credits need reconciliation or supplier follow-up? |
| Open receivables and payables | What could change my cash position over the next 13 weeks? |

FinDet is built India-first. For the UK, UAE, and US, the jurisdiction guides show available checks and where local practitioner validation is still needed. [Country guides](references/jurisdiction-packs.md) · [Evaluation results](docs/EVALUATION-RESULTS.md)

## Follow up on a decision

> Find out why this invoice is still open. Draft the request for whoever can unblock it and remind me tomorrow afternoon to check again.

FinDet can keep the next step with its owner, deadline and supporting records. On your return it checks what changed and what still needs action. You can approve a specific email or calendar event through a connected account. If the account is unavailable, FinDet can leave a draft.

Ask “What should I say to the supplier?” or “Can I use this number in my meeting?” FinDet can prepare a [decision note, a conversation or a correction request](playbooks/from-finding-to-action.md). Ask for a quick look to get one action and the evidence behind it. You can save a reviewed answer as a plain text file and copy the suggested email. Sending needs separate approval.

For an unfamiliar analysis FinDet first checks what your current systems can answer. You choose whether to install a tool, use a subscription or authorize another machine. [How FinDet chooses tools](playbooks/analysis-options.md)

Local reminders and recurring checks are optional. They need an active computer and a running watcher or scheduled job. A saved task alone stays on your list. [Tasks and workflows](playbooks/tasks-and-workflows.md) · [Recurring finance checks](playbooks/recurring-finance-operations.md)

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
python scripts/install_skill.py --copy
```

The copy installer includes the operating guides and tools and leaves development notes and trial answers in the repository. To check existing copies without changing them, run `python scripts/install_skill.py --check-update --target all`. Compare each host’s `runtime_status` with the checkout. Restart the host after an update.

**Automatic updates.** Add `--updates automatic` to install new versions by themselves, `--updates notify` to only hear about them, or `--updates off` to stay on one version. Without the option FinDet asks you once. It checks GitHub at most once a day when you start a session, sends nothing about you or your records, and uses only FinDet’s published releases. The previous version is kept, so you can ask FinDet to go back. Copies made with `npx skills` are updated by running that command again. [How updates work](docs/INSTALL-SKILL-PACKAGE.md#automatic-updates)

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
