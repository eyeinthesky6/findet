import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import worker, { FeedbackInbox } from "../tools/feedback_worker.mjs";

const key = "maintainer-test-key-long-enough-for-auth";
const example = {
  policy_version: 2, report_id: "a".repeat(32), release: "1.6.3", area: "mapping",
  change: "mapped_input", reason: "new_source_format", role: "finance",
};

function start() {
  const db = new DatabaseSync(":memory:");
  const storage = {
    sql: {
      exec(sql, ...params) {
        if (/^CREATE TABLE/.test(sql)) {
          db.exec(sql);
          return;
        }
        const statement = db.prepare(sql);
        return { toArray: () => statement.all(...params), one: () => statement.get(...params) };
      },
    },
    transactionSync(run) {
      db.exec("BEGIN IMMEDIATE");
      try {
        const result = run();
        db.exec("COMMIT");
        return result;
      } catch (error) {
        db.exec("ROLLBACK");
        throw error;
      }
    },
  };
  // Durable Object exec executes writes immediately, even when the cursor is unused.
  const execute = storage.sql.exec;
  storage.sql.exec = (sql, ...params) => {
    if (/^\s*(INSERT|UPDATE)/.test(sql) && !sql.includes("RETURNING")) {
      db.prepare(sql).run(...params);
      return;
    }
    return execute(sql, ...params);
  };
  const object = new FeedbackInbox({ storage });
  const env = { MAINTAINER_KEY: key, INBOX: { idFromName: () => "one", get: () => object } };
  return (route, body, auth = false) => worker.fetch(new Request("https://feedback.example.org" + route, {
    method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json", ...(auth ? { Authorization: "Bearer " + key } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  }), env);
}

test("private intake ack, grouped claims, and idempotent issue receipt", async () => {
  const request = start();
  assert.equal((await request("/v1/maintainer/recent")).status, 404);
  assert.equal((await request("/v1/reports", { ...example, private_note: "extra" })).status, 400);
  assert.equal((await request("/v1/reports", { ...example, release: "1.6.3\n" })).status, 400);
  assert.equal((await request("/v1/reports", example)).status, 201);
  assert.equal((await request("/v1/reports", example)).status, 200);
  assert.equal((await request("/v1/reports", { ...example, role: "founder" })).status, 409);
  assert.equal((await request("/v1/reports", { ...example, report_id: "b".repeat(32), role: "founder" })).status, 201);
  assert.equal((await request("/v1/reports", { ...example, report_id: "c".repeat(32), policy_version: 1 })).status, 201);
  const { group } = await (await request("/v1/maintainer/claim", {}, true)).json();
  assert.deepEqual(Object.keys(group.fields), ["release", "area", "change", "reason"]);
  assert.equal((await (await request("/v1/maintainer/claim", {}, true)).json()).group, null);
  const receipt = { group_key: group.group_key, marker: group.marker, state: "linked",
    issue_url: "https://github.com/eyeinthesky6/findet/issues/42" };
  assert.equal((await request("/v1/maintainer/result", { ...receipt, issue_url: "https://example.org/42" }, true)).status, 400);
  assert.equal((await request("/v1/maintainer/result", receipt, true)).status, 200);
  assert.equal((await request("/v1/maintainer/result", receipt, true)).status, 200);
  const { reports } = await (await request("/v1/maintainer/recent", undefined, true)).json();
  assert.deepEqual(reports.map((report) => report.status), ["private", "linked", "linked"]);
  assert.equal(reports[1].reports_in_group, 2);
  assert.equal(reports[2].issue_url, receipt.issue_url);
});
