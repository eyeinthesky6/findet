/** @OnlyCurrentDoc */

const FINDET_SYNC = "https://findet-feedback.6edroid.workers.dev/v1/sheet/sync";
const FINDET_TAB = "Inbox";
const FINDET_COLUMNS = ["Received (UTC)", "Release", "Area", "Change", "Reason", "Review", "GitHub issue", "Report ID"];
const FINDET_READY = "Ready for GitHub";
const FINDET_KEY = "findetSheetKey";
const FINDET_CURSOR = "findetSheetCursor";

function installFinDetReview() {
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(FINDET_TAB);
  requireFinDetHeaders_(sheet);
  sheet.setFrozenRows(1);
  sheet.hideColumns(8);
  sheet.getRange(2, 6, sheet.getMaxRows() - 1, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(["New", FINDET_READY, "Skip", "Published"], true)
      .setAllowInvalid(false).build(),
  );
  const props = PropertiesService.getScriptProperties();
  if (!props.getProperty(FINDET_KEY)) {
    props.setProperty(FINDET_KEY, (Utilities.getUuid() + Utilities.getUuid()).replace(/-/g, ""));
  }
  if (!ScriptApp.getProjectTriggers().some((trigger) => trigger.getHandlerFunction() === "syncFinDetReview")) {
    ScriptApp.newTrigger("syncFinDetReview").timeBased().everyMinutes(15).create();
  }
  showFinDetReviewDigest();
}

function showFinDetReviewDigest() {
  const key = PropertiesService.getScriptProperties().getProperty(FINDET_KEY);
  if (!key) throw new Error("Install the FinDet Sheet review first.");
  const digest = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, key, Utilities.Charset.UTF_8)
    .map((byte) => (byte & 255).toString(16).padStart(2, "0")).join("");
  console.log("FinDet Sheet connection digest " + digest);
}

function requireFinDetHeaders_(sheet) {
  if (!sheet || sheet.getRange(1, 1, 1, FINDET_COLUMNS.length).getDisplayValues()[0]
    .some((name, index) => name !== FINDET_COLUMNS[index])) {
    throw new Error("The Inbox tab must retain the FinDet header row.");
  }
}

function syncFinDetReview() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10_000)) return;
  try {
    const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(FINDET_TAB);
    requireFinDetHeaders_(sheet);
    const props = PropertiesService.getScriptProperties();
    const key = props.getProperty(FINDET_KEY);
    if (!key) throw new Error("Install the FinDet Sheet review first.");
    const after = Number(props.getProperty(FINDET_CURSOR) || "0");
    if (!Number.isSafeInteger(after) || after < 0) throw new Error("Invalid feedback cursor.");
    const count = sheet.getLastRow() - 1;
    const rows = count ? sheet.getRange(2, 6, count, 3).getDisplayValues() : [];
    const byReport = new Map();
    const ready = [];
    rows.forEach(([status, issue, reportId], i) => {
      if (!/^[a-f0-9]{32}$/.test(reportId)) return;
      byReport.set(reportId, i + 2);
      if (!issue && status === FINDET_READY) ready.push(reportId);
    });
    const response = UrlFetchApp.fetch(FINDET_SYNC, {
      method: "post",
      contentType: "application/json",
      headers: { Authorization: "Bearer " + key },
      payload: JSON.stringify({ after, ready }),
      muteHttpExceptions: true,
      followRedirects: false,
    });
    if (response.getResponseCode() !== 200) throw new Error("FinDet inbox sync did not succeed.");
    const result = JSON.parse(response.getContentText());
    if (!Array.isArray(result.reports) || !Array.isArray(result.linked)
        || !Number.isSafeInteger(result.cursor) || result.cursor < after) throw new Error("Invalid FinDet inbox response.");
    const append = [];
    for (const report of result.reports) {
      if (byReport.has(report.report_id)) continue;
      const issue = issueLink_(report.issue_url);
      append.push([report.received_at, report.release, report.area, report.change, report.reason,
        issue ? "Published" : "New", issue, report.report_id]);
    }
    if (append.length) {
      const first = sheet.getLastRow() + 1;
      const extra = first + append.length - 1 - sheet.getMaxRows();
      if (extra > 0) sheet.insertRowsAfter(sheet.getMaxRows(), extra);
      sheet.getRange(first, 1, append.length, FINDET_COLUMNS.length).setValues(append);
    }
    for (const item of result.linked) {
      const row = byReport.get(item.report_id);
      const issue = issueLink_(item.issue_url);
      if (row && issue) sheet.getRange(row, 6, 1, 2).setValues([["Published", issue]]);
    }
    SpreadsheetApp.flush();
    props.setProperty(FINDET_CURSOR, String(result.cursor));
    console.log("FinDet review sync completed. " + append.length + " new reports.");
  } finally {
    lock.releaseLock();
  }
}

function issueLink_(value) {
  return typeof value === "string" && /^https:\/\/github\.com\/eyeinthesky6\/findet\/issues\/[1-9][0-9]*$/.test(value)
    ? value : "";
}
