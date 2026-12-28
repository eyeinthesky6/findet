# FinDet — Virtual Finance Department

Ask a question or show FinDet the records you already use. It helps you spot missed revenue, avoidable spending, suspicious transactions and risks to cash. It explains what to do first and how to check whether it worked.

For example, your invoices and bank receipts might agree while completed jobs were never invoiced. FinDet can compare the work log with contract terms and bills, check for legitimate exclusions and prepare a list of items to follow up.

A question can be answered from the conversation alone. For deeper work the agent chooses suitable tools, starting with your existing software or spreadsheets. [See how it works](SKILL.md). It can prepare evidence for your accountant. It cannot certify compliance, file returns or change tax portal records.

[![Python 3.11–3.13](https://img.shields.io/badge/python-3.11--3.13-blue.svg)](https://www.python.org/downloads/)
[![Agent Skills for Claude Code and Codex](https://img.shields.io/badge/agent%20skills-Claude%20Code%20%26%20Codex-blueviolet.svg)](SKILL.md)
[![MIT License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

## Start with one question

Use [one FinDet skill](#install-findet) for quick questions, specialist reviews and [ongoing investigations](#company-history-and-earlier-installations). It can work with your existing books. The agent chooses which checks to run and explains what they show.

Open FinDet in Claude Code (`/findet`) or Codex (`$findet`). Ask in your own words. You can start with a sentence about your last sale, a link to your website or one record. FinDet can ask the first question if you’re unsure where to start.

**Am I paying twice for anything?** Try one redacted supplier bill or a recent payments report. Keep dates, amounts and consistent references visible. Use only information you can share with your AI provider.

> Find one charge worth checking before I pay again. Could it already be covered? Show me why, what could explain it and the one record that would settle it. If nothing stands out, say what you checked. Keep this private and take no action.

A repeated bill can still mean a single payment. [Check what actually came back or stayed unspent](docs/FOUNDER-TRIAL.md#did-we-get-any-money-back).

For a broader review, try this question.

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

FinDet is built India-first. For the UK, UAE, and US, the country guides show which checks are available. [Country guides](references/jurisdiction-packs.md) · [Evaluation results](docs/EVALUATION-RESULTS.md)

## Follow up on a decision

> Find out why this invoice is still open. Draft the request for whoever can unblock it and remind me tomorrow afternoon to check again.

With the optional toolkit FinDet can keep the next step with its owner, deadline and supporting records. On your return it checks what changed and what still needs action. You can approve a specific email or calendar event through a connected account. If the account is unavailable, FinDet can leave a draft.

Ask “What should I say to the supplier?” or “Can I use this number in my meeting?” FinDet can prepare a [decision note, a conversation or a correction request](playbooks/from-finding-to-action.md). Ask for a quick look to get one action and the evidence behind it. You can save a reviewed answer as a plain text file and copy the suggested email. Sending needs separate approval.

For an unfamiliar analysis FinDet first checks what your current systems can answer. You choose whether to install a tool, use a subscription or authorize another machine. [How FinDet chooses tools](playbooks/analysis-options.md)

Local reminders and recurring checks are optional. They need an active computer and a running watcher or scheduled job. A saved task alone stays on your list. [Tasks and workflows](playbooks/tasks-and-workflows.md) · [Recurring finance checks](playbooks/recurring-finance-operations.md)

## One skill that remembers the work

Ask “What did you check last month, what went wrong and what still needs attention?” For continuing reviews FinDet can keep [a dated work log](references/continuity.md#what-ran-last) alongside your report. It distinguishes an attempted check from an earlier completed result. The agent can [check one area or combine several](references/team-review.md#run-one-check-or-connect-several), compare the answers and bring you one recommendation. Earlier reviews without a log retain their original notes.

Open [SKILL.md](SKILL.md) and ask a question in your own words. Start with [one bank statement](references/statements-and-costs.md), follow [what actually happened in the business](references/operations.md), or [continue last month's review](references/review-note.md). The agent can read the relevant section of [books and close](references/books-and-close.md), [cash, payables and payroll](references/payments-and-people.md), [profit, planning and strategy](references/performance-and-strategy.md) or [investigations and controls](references/investigation-and-controls.md). See [which external skills were adapted](references/third-party-finance.md#procedure-sources).

For one question, the agent can read the record and check the answer directly. For ongoing work, authorize a private location once. The installed skill uses [case history, decisions and pending tasks](references/continuity.md) to pick up where it stopped. It checks what actually finished before trying again. A blocked save stays visible. A reminder requires a working host schedule and permission. Keep the same private workspace when switching hosts. Each month retains its own evidence and unresolved questions carry forward.

## Install FinDet

Install once. A simple question can be answered from the records you share. For a recurring review, give the agent access to the same private company folder each time.

See [what each department can do](docs/DEPARTMENT-CAPABILITIES.md) and [what the tools check](docs/SCRIPT-REGISTER.md). The plugin and local package use the same skill, specialist procedures and tools.

Published versions are on the [releases page](https://github.com/eyeinthesky6/findet/releases).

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

**Automatic updates.** Add `--updates automatic` to install new versions by themselves, `--updates notify` to only hear about them, or `--updates off` to stay on one version. Only enable checks by choice. When enabled the toolkit checks GitHub at most once a day when you start a session, sends nothing about you or your records, and uses only FinDet’s published releases. The previous version is kept, so you can ask FinDet to go back. Copies made with `npx skills` are updated by running that command again. [How updates work](docs/INSTALL-SKILL-PACKAGE.md#automatic-updates)

CSV, XLSX, JSON, and other built-in formats are ready with the core install. If a later file needs a PDF reader, legacy spreadsheet support, large-file tools, or OCR, use the optional setup for that file. [Package and optional setup guide](docs/INSTALL-SKILL-PACKAGE.md)

## Company history and earlier installations

> What did you check last time? Which problems are still open, and did we get the money back?

Keep your existing company folder and a private backup. Moving the skill moves no company data. Show the agent the same authorized folder when you return or switch hosts. It can use your existing workbook, read the saved case or [look up earlier dated notes](references/continuity.md#what-ran-last). A chat alone cannot guarantee memory.

A saved case keeps its evidence, checks, decisions and approvals. If you previously kept notes under `Finance history/<company>/`, retain all versions. The agent can consult those notes alongside a confirmed matching case. A note about a promised refund still needs a bank receipt before the agent counts the cash.

If you used an earlier instructions-only or reduced download, install the current skill in a clean location. Keep company records separate. Use the normal update procedure for an existing managed installation. Without Python the agent can still use your authorized tools and [finance procedures](references/team-review.md). It must tell you which saved records or checks it could not verify.

## How your work is handled

- **Records and continuity.** FinDet reads authorized records. With permission the toolkit keeps working copies, citations, and case history in your private workspace. Original records stay intact. A cloud model may receive inspected excerpts through your configured client.
- **Evidence and review.** Financial checks use precise arithmetic and retain source references. Reports distinguish findings supported by the evidence from observations that need another check. A document's software tags or scanner metadata can guide a follow-up with the supplier or another independent source.
- **Approval.** FinDet can prepare the next step and ask for the specific permission it needs before a consequential external action. [Product charter](docs/PRODUCT.md) · [Architecture](docs/ARCHITECTURE.md)

<details>
<summary>Check catalog and developer verification</summary>

- [Find a finance question, the team that handles it and the next check](references/capabilities.md#department-index)
- [Command reference](references/cli-routing.md)
- [Roadmap](docs/ROADMAP.md)
- [Public record replays and pilot results](docs/EVALUATION-RESULTS.md)

```bash
python -m unittest discover -s tests -p test_invoice_forensics.py -q
```

</details>
