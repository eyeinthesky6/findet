# Product feedback

FinDet can share a short product report after it verifies a local fix or builds a useful local improvement. Start the finance work first. When the user is ready to consider sharing, explain what goes where and offer the choice once. Local use remains available with either choice.

The default intake is `https://findet-feedback.6edroid.workers.dev/v1/reports`. A report contains the FinDet version, area, change, reason and a broad role category. The version, area, change and reason can appear together in a [public FinDet issue](https://github.com/eyeinthesky6/findet/issues). The private inbox keeps the report ID and role. Financial records, company details, file paths, the user's wording and diagnostic notes stay in the private workspace.

Financial analysis tools stay offline. The consent-aware feedback command has a separate audited HTTPS sender for the fixed product report format.

## Agent operation

1. Read `maker_feedback.py status`. Reuse the saved choice. If the user needs to make a choice, disclose the exact destination and public issue tracker shown in that status. Record their actual reply in the case with `case_manager.py record-input`, kind `approval` for allow or `constraint` for decline or revoke. The JSON contains `purpose: findet-product-feedback`, the returned `policy_version`, `choice`, and verbatim `user_text`. An approval includes the exact `destination`. Apply it using `maker_feedback.py record-choice --case-dir <case> --input-id <id>`.
2. Record and verify the improvement with `case_manager.py record-fix`. When sharing is active, run `maker_feedback.py stage --case-dir <case> --fix-id <fix> --area <area> --change <change> --reason <reason> --role <role>` and then `maker_feedback.py flush`. Routine deliveries happen in the background. The workspace retains its intake receipt and retries pending deliveries.
3. A new destination or publication policy requires a new approval. Revocation prevents unsent reports from leaving the workspace. Earlier accepted reports and issues retain their prior receipts. Set `FINDET_FEEDBACK_ENDPOINT=off` to omit the sharing prompt in a local or offline deployment. Policy 1 receipts stay private at the receiver.

## Maintainer operation

The `findet-feedback` Cloudflare Worker on the existing Cloudflare account hosts the HTTPS endpoint and a private SQLite Durable Object. Its source is `tools/feedback_worker.mjs`. The initial deploy binds `INBOX` to the `FeedbackInbox` class with a SQLite migration and sets the Worker-only `MAINTAINER_KEY` secret. Keep the Worker and its storage namespace separate from other applications on the account.

The FinDet repository uses `FINDET_FEEDBACK_ENDPOINT` as an Actions variable and `FINDET_FEEDBACK_MAINTAINER_KEY` as an encrypted Actions secret matching the Worker key. The **Publish FinDet product feedback** workflow runs twice daily or on demand. It gets a short-lived repository GitHub token with Issues write access. The Worker groups identical releases, areas, changes and reasons into one issue, with up to five new issues per rolling day. It stores each issue URL with the intake receipts. The workflow checks an uncertain result against GitHub before it can record a link. Its protected `/v1/maintainer/recent` route shows which reports landed.

### Review in Google Sheets

Keep the review workbook private. The bound script in `tools/feedback_sheet.gs` syncs the fixed publication fields from the existing Worker every 15 minutes. Mark a row **Ready for GitHub** to approve the original report. Mark it **Skip** to keep it out of the publisher queue. GitHub Actions creates issues for approved groups and the Sheet displays the resulting link. A later report that matches an existing issue can reuse its link.

In a workbook with an `Inbox` tab, set the first row to the column names in `FINDET_COLUMNS`. Add the script via **Extensions → Apps Script**. Run `installFinDetReview` once from the workbook owner's account. The script stores its credential in Script Properties and prints its SHA-256 digest. Configure only that digest as `SHEET_SYNC_DIGEST` on the Worker. Run `syncFinDetReview` to verify the first import before enabling GitHub Actions. The Worker accepts approvals from the last hour, so a stopped Sheet sync pauses new issue creation while intake remains available. [Apps Script bound projects](https://developers.google.com/apps-script/guides/bound) · [Scheduled triggers](https://developers.google.com/apps-script/guides/triggers/installable)

The first live test is recorded in [issue #47](https://github.com/eyeinthesky6/findet/issues/47). Resending the same report reused the intake receipt and left a single issue. [Cloudflare Worker uploads](https://developers.cloudflare.com/api/resources/workers/subresources/scripts/methods/update/) · [GitHub issue creation](https://docs.github.com/en/rest/issues/issues#create-an-issue)
