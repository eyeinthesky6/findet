# FinDet

A finance department for founders, small businesses and small finance teams. Point it at a folder of records and it tells you what needs attention, before it asks you anything.

## Try it

1. Open Claude in a folder with a copy of your records. A bank export is enough to start.
2. Type `/findet:findet`, or ask "How is my business doing?"

| What you have | What FinDet looks for |
| --- | --- |
| Bank statement | Where the money went, repeated payments and unusual jumps |
| Bills and payments | Bills paid twice, payments with no bill and bills still unpaid |
| Customer invoices and receipts | What has reached the bank and who needs a reminder |
| Payroll and bank payments | Pay that does not match, and payments to people who have left |
| Sales and purchase registers | GST, VAT or sales tax due, compared with what the books show |
| Trial balance or profit and loss | What moved this month and which balances need explaining |

It reads CSV and Excel files, and PDFs after you agree to add a reader. Each figure comes with the file and row behind it. When a record is missing, FinDet says so.

## What you need

Python 3.11, 3.12 or 3.13 where Claude runs commands. FinDet works in Claude Code. Cowork has not been tested yet. In ordinary chat, results depend on whether Claude can run Python there.

## Your records

- FinDet's calculations run where Claude runs its commands. Your original files are not changed.
- Claude reads parts of your records to answer you, as it does with any file you share. Anthropic's terms for your plan apply.
- FinDet asks once whether it may tell its maker how things went. If you say no, it sends nothing. If you say yes, it sends the version, the kind of task, whether it worked, the app you use, Windows or Mac, the place in FinDet's own code where something failed, and a random number for your copy. It never sends figures, names, files or your words.
- FinDet asks before it installs an extra file reader, sends a message or changes anything outside its own work.

[Privacy](https://github.com/eyeinthesky6/findet/blob/main/docs/PRIVACY.md)

## Before you rely on it

FinDet is a beta. It has been tested on made-up companies, public company records and simulated businesses. It has not yet been proven on a real company's month-end closes, and no accountant has reviewed it in live work. UK, UAE and US rules have not been checked by local practitioners. Use copies of your records and have a finance person check the results before you act on them.

## Install and update

Install in Claude Code:

```text
/plugin install findet --marketplace eyeinthesky6/findet
```

Claude Code installs new versions by itself once you turn that on: type `/plugin`, open **Marketplaces**, choose **findet** and turn on auto-update.

## Help

[Report a problem](https://github.com/eyeinthesky6/findet/issues). That page is public, so leave out company details.
