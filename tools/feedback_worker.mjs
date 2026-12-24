const ROUTE = "/v1/reports";
const ADMIN = "/v1/maintainer/";
const SHEET = "/v1/sheet/sync";
const MAX_BYTES = 1024;
const MAX_SHEET_BYTES = 64 * 1024;
const ISSUE = /^https:\/\/github\.com\/eyeinthesky6\/findet\/issues\/[1-9][0-9]*(?![\s\S])/;
const HEX_32 = /^[a-f0-9]{32}(?![\s\S])/;
const HEX_64 = /^[a-f0-9]{64}(?![\s\S])/;
const FIELDS = ["release", "area", "change", "reason"];
const CATEGORIES = {
  area: new Set(["intake", "mapping", "evidence", "checks", "close", "reporting", "tracking", "installer", "other",
    "first_review", "cash", "profit", "payables", "receivables", "payroll", "tax", "planning"]),
  change: new Set(["mapped_input", "repaired_data", "added_tracker", "added_local_tool", "corrected_calculation", "improved_report", "other", "none"]),
  reason: new Set(["new_source_format", "missing_mapping", "tool_gap", "workflow_gap", "calculation_defect", "report_clarity", "other",
    "worked", "broken", "wrong_answer", "incomplete", "unclear", "missing_feature", "slow"]),
  role: new Set(["founder", "finance", "operations", "practitioner", "unspecified"]),
};
// Policy 3 adds how the work went. None of these can hold a message, a path or a record.
const DETAIL = {
  copy: /^[a-f0-9]{12}(?![\s\S])/, host: /^(claude|codex|other)(?![\s\S])/, system: /^(windows|mac|linux|other)(?![\s\S])/,
  where: /^((checks\/)?[a-z0-9_]{1,60}\.py:[1-9][0-9]{0,4})?(?![\s\S])/, failure: /^([A-Z][A-Za-z]{2,47})?(?![\s\S])/,
};
const LIMITS = { dailyReports: 200, totalReports: 10_000, dailyIssues: 5, receiptLimit: 25 };

function reply(data, status = 200) {
  return Response.json(data, { status, headers: { "Cache-Control": "no-store" } });
}

function exact(value, keys) {
  return value && typeof value === "object" && Object.keys(value).length === keys.length
    && keys.every((key) => Object.hasOwn(value, key));
}

function normalizedReport(value) {
  const detailed = value?.policy_version === 3;
  const keys = ["policy_version", "report_id", ...FIELDS, "role", ...(detailed ? Object.keys(DETAIL) : [])];
  if (!exact(value, keys) || ![1, 2, 3].includes(value.policy_version)
      || (detailed && Object.entries(DETAIL).some(([key, form]) => typeof value[key] !== "string" || !form.test(value[key])))
      || typeof value.report_id !== "string" || !HEX_32.test(value.report_id)
      || typeof value.release !== "string" || !/^[0-9]{1,3}(?:\.[0-9]{1,3}){2}(?:-rc\.[0-9]{1,4})?(?![\s\S])/.test(value.release)
      || Object.entries(CATEGORIES).some(([key, choices]) => !choices.has(value[key]))) return null;
  return Object.fromEntries(keys.map((key) => [key, value[key]]));
}

// The review sheet has four text columns. Show the copy beside its version, and the place beside the change.
function sheetFields(report) {
  const shown = Object.fromEntries(FIELDS.map((key) => [key, report[key]]));
  if (report.policy_version === 3) {
    shown.release = `${report.release} · copy ${report.copy} · ${report.host} · ${report.system}`;
    if (report.where) shown.change = `${report.where} ${report.failure}`.trim();
  }
  return shown;
}

async function readSmallJson(request, limit = MAX_BYTES) {
  if (request.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/json" || !request.body) {
    return { status: 400 };
  }
  if (Number(request.headers.get("Content-Length")) > limit) return { status: 413 };
  const reader = request.body.getReader();
  const bytes = new Uint8Array(limit);
  let length = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (length + value.byteLength > limit) {
        await reader.cancel();
        return { status: 413 };
      }
      bytes.set(value, length);
      length += value.byteLength;
    }
    return { value: JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, length))) };
  } catch {
    return { status: 400 };
  } finally {
    reader.releaseLock();
  }
}

async function sha256(text) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
}

async function maintainerAuthorized(request, key) {
  if (typeof key !== "string" || key.length < 32) return false;
  const auth = request.headers.get("Authorization");
  if (!auth?.startsWith("Bearer ") || auth.length > 256) return false;
  const [left, right] = await Promise.all([sha256(auth.slice(7)), sha256(key)]);
  let difference = 0;
  for (let i = 0; i < left.length; i++) difference |= left[i] ^ right[i];
  return difference === 0;
}

async function sheetAuthorized(request, expected) {
  if (typeof expected !== "string" || !HEX_64.test(expected)) return false;
  const auth = request.headers.get("Authorization");
  if (!auth?.startsWith("Bearer ") || auth.length > 256) return false;
  const result = await sha256(auth.slice(7));
  let difference = 0;
  for (let i = 0; i < result.length; i++) {
    difference |= result[i] ^ Number.parseInt(expected.slice(i * 2, i * 2 + 2), 16);
  }
  return difference === 0;
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path === "/healthz" && request.method === "GET") return reply({ status: "ok" });
    const routes = new Map([["confirming", "GET"], ["recent", "GET"], ["claim", "POST"], ["result", "POST"]]);
    const maintainerRoute = path.startsWith(ADMIN) && routes.get(path.slice(ADMIN.length)) === request.method;
    if (maintainerRoute && !(await maintainerAuthorized(request, env.MAINTAINER_KEY))) return reply({ error: "Not found" }, 404);
    const intake = path === ROUTE && request.method === "POST";
    const sheet = path === SHEET && request.method === "POST";
    if (sheet && !(await sheetAuthorized(request, env.SHEET_SYNC_DIGEST))) return reply({ error: "Not found" }, 404);
    if (!intake && !maintainerRoute && !sheet) return reply({ error: "Not found" }, 404);
    let body;
    if (intake || sheet || path === ADMIN + "result") {
      const parsed = await readSmallJson(request, sheet ? MAX_SHEET_BYTES : MAX_BYTES);
      if (parsed.status) return reply({ accepted: false }, parsed.status);
      const value = intake ? normalizedReport(parsed.value) : parsed.value;
      if (!value) return reply({ accepted: false }, 400);
      body = JSON.stringify(value);
    }
    // Only normalized reports or authenticated operator requests reach the storage object.
    const target = env.INBOX.get(env.INBOX.idFromName("feedback-v1"));
    return target.fetch(new Request(request.url, { method: request.method, body }));
  },
};

export class FeedbackInbox {
  constructor(state) {
    this.state = state;
    this.sql = state.storage.sql;
    this.sql.exec(`CREATE TABLE IF NOT EXISTS reports (
      id TEXT PRIMARY KEY, payload TEXT NOT NULL, received_at TEXT NOT NULL, group_key TEXT);
      CREATE INDEX IF NOT EXISTS by_received ON reports(received_at);
      CREATE INDEX IF NOT EXISTS by_group ON reports(group_key);
      CREATE TABLE IF NOT EXISTS issue_groups (
        group_key TEXT PRIMARY KEY, fields TEXT NOT NULL, state TEXT NOT NULL, marker TEXT,
        attempted_at TEXT, issue_url TEXT);
      CREATE INDEX IF NOT EXISTS by_state ON issue_groups(state, attempted_at);
      CREATE TABLE IF NOT EXISTS sheet_reviews (id TEXT PRIMARY KEY, reviewed_at TEXT NOT NULL);
      CREATE INDEX IF NOT EXISTS sheet_review_time ON sheet_reviews(reviewed_at);`);
  }

  async receive(report) {
    const payload = JSON.stringify(report);
    const fields = Object.fromEntries(FIELDS.map((key) => [key, report[key]]));
    if (report.where) Object.assign(fields, { where: report.where, failure: report.failure });
    // A report that all went well stays in the private inbox.
    const group = report.policy_version >= 2 && report.reason !== "worked"
      ? Array.from(await sha256(JSON.stringify(fields)), (byte) => byte.toString(16).padStart(2, "0")).join("")
      : null;
    const now = new Date().toISOString();
    const cutoff = new Date(Date.now() - 86_400_000).toISOString();
    return this.state.storage.transactionSync(() => {
      const existing = this.sql.exec("SELECT payload FROM reports WHERE id = ?", report.report_id).toArray()[0];
      if (existing) {
        return existing.payload === payload
          ? reply({ accepted: true, report_id: report.report_id })
          : reply({ accepted: false }, 409);
      }
      const count = this.sql.exec("SELECT COUNT(*) AS total FROM reports").one().total;
      const today = this.sql.exec("SELECT COUNT(*) AS total FROM reports WHERE received_at > ?", cutoff).one().total;
      if (count >= LIMITS.totalReports || today >= LIMITS.dailyReports) return reply({ accepted: false }, 429);
      if (group) {
        this.sql.exec("INSERT OR IGNORE INTO issue_groups (group_key, fields, state) VALUES (?, ?, 'pending')",
          group, JSON.stringify(fields));
      }
      this.sql.exec("INSERT INTO reports VALUES (?, ?, ?, ?)", report.report_id, payload, now, group);
      return reply({ accepted: true, report_id: report.report_id }, 201);
    });
  }

  claim() {
    const now = new Date().toISOString();
    const cutoff = new Date(Date.now() - 86_400_000).toISOString();
    const reviewCutoff = new Date(Date.now() - 3_600_000).toISOString();
    return this.state.storage.transactionSync(() => {
      const count = this.sql.exec(`SELECT COUNT(*) AS total FROM issue_groups
        WHERE attempted_at > ? AND state IN ('confirming', 'linked')`, cutoff).one().total;
      if (count >= LIMITS.dailyIssues) return reply({ group: null });
      const next = this.sql.exec(`SELECT g.group_key, g.fields FROM issue_groups g
        WHERE g.state IN ('pending', 'retry') AND EXISTS (
          SELECT 1 FROM sheet_reviews a JOIN reports r ON r.id = a.id
          WHERE r.group_key = g.group_key AND a.reviewed_at >= ?
        ) ORDER BY g.rowid LIMIT 1`, reviewCutoff).toArray()[0];
      if (!next) return reply({ group: null });
      const marker = crypto.randomUUID().replaceAll("-", "");
      this.sql.exec(`UPDATE issue_groups SET state = 'confirming', marker = ?, attempted_at = ?
        WHERE group_key = ?`, marker, now, next.group_key);
      return reply({ group: { ...next, fields: JSON.parse(next.fields), marker, attempted_at: now } });
    });
  }

  syncReviews(request) {
    if (!exact(request, ["after", "ready"]) || !Number.isSafeInteger(request.after)
        || request.after < 0 || !Array.isArray(request.ready) || request.ready.length > 500
        || request.ready.some((id) => typeof id !== "string" || !HEX_32.test(id))) {
      return reply({ accepted: false }, 400);
    }
    const now = new Date().toISOString();
    return this.state.storage.transactionSync(() => {
      this.sql.exec("DELETE FROM sheet_reviews");
      for (const id of new Set(request.ready)) {
        // Only the original, public-eligible report identifies which group can be published.
        this.sql.exec(`INSERT INTO sheet_reviews SELECT id, ? FROM reports WHERE id = ?
          AND rowid <= ? AND group_key IS NOT NULL`, now, id, request.after);
      }
      const rows = this.sql.exec(`SELECT r.rowid AS cursor, r.id AS report_id, r.received_at,
        r.payload, g.issue_url FROM reports r LEFT JOIN issue_groups g ON g.group_key = r.group_key
        WHERE r.rowid > ? AND (r.group_key IS NOT NULL OR json_extract(r.payload, '$.reason') = 'worked') ORDER BY r.rowid LIMIT ?`, request.after, LIMITS.receiptLimit).toArray();
      const linked = this.sql.exec(`SELECT r.id AS report_id, g.issue_url FROM sheet_reviews a
        JOIN reports r ON r.id = a.id JOIN issue_groups g ON g.group_key = r.group_key
        WHERE g.issue_url IS NOT NULL`).toArray();
      const reports = rows.map(({ payload, ...row }) => ({ ...row, ...sheetFields(JSON.parse(payload)) }));
      return reply({ reports, linked, cursor: rows.at(-1)?.cursor ?? request.after });
    });
  }

  saveResult(result) {
    if (!exact(result, ["group_key", "marker", "state", "issue_url"])
        || typeof result.group_key !== "string" || !HEX_64.test(result.group_key)
        || typeof result.marker !== "string" || !HEX_32.test(result.marker)
        || !(result.state === "linked" && typeof result.issue_url === "string" && ISSUE.test(result.issue_url)
          || result.state === "retry" && result.issue_url === null)) return reply({ accepted: false }, 400);
    const rows = this.sql.exec(`UPDATE issue_groups SET state = ?, issue_url = ?
      WHERE group_key = ? AND marker = ? AND state = 'confirming' RETURNING group_key`,
    result.state, result.issue_url, result.group_key, result.marker).toArray();
    if (rows.length) return reply({ accepted: true });
    const previous = this.sql.exec("SELECT state, issue_url FROM issue_groups WHERE group_key = ? AND marker = ?",
      result.group_key, result.marker).toArray()[0];
    return previous?.state === result.state && previous.issue_url === result.issue_url
      ? reply({ accepted: true }) : reply({ accepted: false }, 409);
  }

  async fetch(request) {
    const path = new URL(request.url).pathname;
    if (path === ROUTE) return this.receive(await request.json());
    if (path === SHEET) return this.syncReviews(await request.json());
    if (path === ADMIN + "claim") return this.claim();
    if (path === ADMIN + "result") return this.saveResult(await request.json());
    if (path === ADMIN + "confirming") return reply({ groups: this.sql.exec(
      "SELECT group_key, marker, attempted_at FROM issue_groups WHERE state = 'confirming' ORDER BY attempted_at LIMIT ?",
      LIMITS.receiptLimit).toArray() });
    if (path === ADMIN + "recent") return reply({ reports: this.sql.exec(`SELECT r.id AS report_id, r.received_at,
      COALESCE(g.state, 'private') AS status, g.issue_url,
      (SELECT COUNT(*) FROM reports WHERE group_key = r.group_key) AS reports_in_group
      FROM reports r LEFT JOIN issue_groups g ON r.group_key = g.group_key ORDER BY r.rowid DESC LIMIT ?`,
    LIMITS.receiptLimit).toArray() });
    return reply({ error: "Not found" }, 404);
  }
}
