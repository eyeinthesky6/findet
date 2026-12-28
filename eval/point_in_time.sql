-- Evaluator only. Run once in an empty DuckDB connection. Times are UTC.
-- Each revision is a complete replacement for one scoped fact. Give separate
-- instalments distinct references, or supply a reconciled cumulative fact.
CREATE TEMP TABLE review_dates (
    company VARCHAR NOT NULL,
    cutoff TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (company, cutoff)
);

CREATE TEMP TABLE evidence_versions (
    company VARCHAR NOT NULL,
    currency VARCHAR NOT NULL,
    ref VARCHAR NOT NULL,
    effective_at TIMESTAMPTZ NOT NULL,
    available_at TIMESTAMPTZ NOT NULL,
    amount DECIMAL(24,6), -- NULL explicitly withdraws an earlier observation
    source_ref VARCHAR NOT NULL,
    PRIMARY KEY (company, currency, ref, available_at)
);

-- Never cross join a historical cutoff to a catalogue of future identifiers.
-- A future obligation known today is visible with its own effective date.
CREATE TEMP VIEW known_evidence AS
SELECT d.company, d.cutoff, e.currency, e.ref, e.effective_at, e.available_at,
       e.amount, e.source_ref
FROM review_dates d JOIN evidence_versions e
  ON e.company = d.company AND e.available_at <= d.cutoff
QUALIFY row_number() OVER (
    PARTITION BY d.company, d.cutoff, e.currency, e.ref
    ORDER BY e.available_at DESC
) = 1;

-- Freeze expectations independently of later evidence. Outcome refs refer
-- to actual receipts, never the invoices or terms that predicted them.
CREATE TEMP TABLE expectations (
    company VARCHAR NOT NULL,
    cutoff TIMESTAMPTZ NOT NULL,
    arm VARCHAR NOT NULL,
    currency VARCHAR NOT NULL,
    receipt_ref VARCHAR NOT NULL,
    due_at TIMESTAMPTZ NOT NULL CHECK (due_at > cutoff),
    expected DECIMAL(24,6) NOT NULL,
    PRIMARY KEY (company, arm, currency, receipt_ref, cutoff),
    FOREIGN KEY (company, cutoff) REFERENCES review_dates(company, cutoff)
);

-- The assessor can see a later receipt only when the bank evidence was
-- both effective and available. Missing and withdrawn proof never become 0.
CREATE TEMP VIEW settlement_review AS
SELECT f.*, d.cutoff AS checked_at, r.source_ref,
       CASE WHEN r.effective_at <= d.cutoff THEN r.amount END AS observed,
       CASE WHEN d.cutoff < f.due_at THEN 'pending'
            WHEN r.amount IS NULL OR r.effective_at > d.cutoff THEN 'unverified'
            WHEN r.amount = f.expected THEN 'matched' ELSE 'variance' END AS status,
       CASE WHEN d.cutoff >= f.due_at AND r.effective_at <= d.cutoff
            THEN r.amount - f.expected END AS difference
FROM expectations f
JOIN review_dates d ON d.company = f.company AND d.cutoff >= f.cutoff
ASOF LEFT JOIN evidence_versions r
  ON f.company = r.company AND f.currency = r.currency
 AND f.receipt_ref = r.ref AND d.cutoff >= r.available_at;
