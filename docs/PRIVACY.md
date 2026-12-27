# FinDet privacy

FinDet has no accounts and no service that holds your financial records.

## Your records

FinDet's calculations run where your AI app runs its commands. FinDet saves its working files, case history and company notes in the folder you choose, and does not send them to its maker. It does not change your original files.

The AI app you use, such as Claude or Codex, reads parts of your records so it can answer you. That app's own terms and privacy policy cover this.

## Reports to FinDet's maker

If you request feedback the skill asks whether it may report how things went. Until you say yes, it sends nothing. Your answer is kept on your computer.

| Sent, if you agree | Example |
| --- | --- |
| FinDet version | 1.6.1 |
| Kind of task | cash, payroll or tax |
| How it went | worked, broken, wrong answer or incomplete |
| Kind of local change, if FinDet made one | mapped input |
| Broad role | founder or finance |
| App and system | Claude, Windows |
| Place in FinDet's own code and kind of error | `verify_checks.py:120`, `KeyError` |
| Random number for your copy, and for each report | `3f2a9c0b71de` |

Reports never contain your figures, names, file names, records or words. The random number shows whether two reports came from the same copy. It is not made from your name, email or computer.

Reports go to `findet-feedback.6edroid.workers.dev`, a private inbox run by FinDet's maker on Cloudflare. Like any website, Cloudflare handles your internet address to receive the report. FinDet's inbox does not store it. A problem can be listed on [FinDet's public GitHub page](https://github.com/eyeinthesky6/findet/issues). A public entry shows only the version, kind of task, kind of change, what went wrong and the place in FinDet's code.

To stop, tell FinDet to stop sharing feedback. Reports that have not been sent are cancelled. Reports already sent stay in the inbox.

## Checking for new versions

When you install FinDet as a plugin, your AI app checks for new versions. A copy made with FinDet's own installer checks GitHub at most once a day, if you chose that. Neither check includes your records.

## Questions

Ask on [FinDet's GitHub page](https://github.com/eyeinthesky6/findet/issues). It is public, so leave out company details.
