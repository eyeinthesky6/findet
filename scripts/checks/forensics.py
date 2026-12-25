"""2024-2026 forensic fraud pattern checks with strict false-positive guardrails."""

from __future__ import annotations

from bisect import bisect_left
import calendar
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from itertools import combinations
import math
import re
from typing import Any

from checks.spend_channels import is_petty_cash_row
from finmath import (
    decimal_median,
    detect_prompt_injection_markers,
    extract_indian_pan,
    first_supplied,
    fmt_report_amount,
    is_credit_or_reversal,
    ledger_scope,
    make_check_result,
    make_citation,
    name_similarity,
    normalize_account,
    normalize_actor,
    normalize_address,
    normalize_email,
    normalize_name,
    normalize_phone,
    parse_date,
    parse_decimal,
    parse_optional_date,
    parse_optional_decimal,
    record_id_of,
    resolve_currency,
    vendor_key,
)
from jurisdictions import review_jurisdiction_match

# Standard Benford's Law first-digit proportions: log10(1 + 1/d) for d=1..9
_BENFORD_EXPECTED: dict[int, Decimal] = {
    1: Decimal("0.30103"),
    2: Decimal("0.17609"),
    3: Decimal("0.12494"),
    4: Decimal("0.09691"),
    5: Decimal("0.07918"),
    6: Decimal("0.06695"),
    7: Decimal("0.05799"),
    8: Decimal("0.05115"),
    9: Decimal("0.04576"),
}
_BENFORD_F2D_EXPECTED: dict[int, Decimal] = {
    d: Decimal(str(round(math.log10(1.0 + 1.0 / d), 6)))
    for d in range(10, 100)
}
_AUTO_JOURNAL_SOURCES = {
    "auto",
    "automated",
    "subledger",
    "system",
    "payroll_batch",
    "depreciation_auto",
    "bank_feed",
}
_SUSPICIOUS_JE_KEYWORD_RE = re.compile(
    r"\b("
    r"override|plug|quick\s*fix|last\s*minute|force\s*balanc\w*|"
    r"manual\s+adj\w*|rectif\w+|suspense|clearing\s+adj\w*|"
    r"write[\s-]?off|provision\s+revers\w*|top[\s-]?side|"
    r"window\s+dress\w*|management\s+adj\w*|ceo\s+request|cfo\s+request|do\s+not\s+question"
    r")\b",
    re.IGNORECASE,
)

_BRANCH_OR_REGION_TOKENS = {
    "north",
    "south",
    "east",
    "west",
    "central",
    "branch",
    "unit",
    "division",
    "phase",
    "mumbai",
    "delhi",
    "new",
    "bangalore",
    "bengaluru",
    "hyderabad",
    "chennai",
    "pune",
    "kolkata",
    "ahmedabad",
    "noida",
    "gurgaon",
    "gurugram",
    "india",
    "uk",
    "us",
    "usa",
    "sg",
    "uae",
    "store",
    "warehouse",
    "hub",
    "region",
    "zone",
}

_AUTO_DEBIT_MARKERS = (
    "auto_debit",
    "auto debit",
    "autodebit",
    "autopay",
    "auto pay",
    "standing_instruction",
    "standing instruction",
    "direct_debit",
    "direct debit",
    "credit_card",
    "card_auto",
    "ach_debit",
    "ach debit",
    "ach_auto",
)

_AUTO_DEBIT_RAIL_TOKEN_RE = re.compile(r"(?<![a-z0-9])(?:nach|ecs|ach)(?![a-z0-9])", re.IGNORECASE)

_REVERSAL_OR_REFUND_MARKERS = (
    "reversal",
    "reversed",
    "bounce",
    "bounced",
    "returned",
    "failed",
    "refund",
    "chargeback",
    "cancelled",
    "canceled",
    "rejected",
    "credit note",
    "credit_note",
)

_ROUTINE_OUTFLOW_RE = re.compile(
    r"\b(?:salary|salaries|payroll|wages|"
    r"advance\s+tax|income\s+tax|customs|loan\s+repayment|interest\s+debit|bank\s+charge|statutory|"
    r"utility|electricity)\b",
    re.IGNORECASE,
)
_INDIAN_ROUTINE_OUTFLOW_RE = re.compile(
    r"\b(?:gst|igst|cgst|sgst|tds|tcs|epf|pf|esic|esi|ptax|professional\s+tax|challan|emi)\b", re.IGNORECASE,
)

_INTANGIBLE_HIGH_RISK_CATEGORY_RE = re.compile(
    r"\b(?:consult(?:ing|ancy)|advisory|marketing|management\s+fee|manpower|commission|professional\s+fee|"
    r"liaison|brokerage|retainer|facilitation|sponsorship|business\s+promotion|event\s+management|referral)\b",
    re.IGNORECASE,
)

_CASH_BANK_RE = re.compile(
    r"\b(cash|bank|petty\s*cash|hdfc|icici|sbi|axis|citi|kotak|current\s*a/?c|checking)\b",
    re.IGNORECASE,
)
_CASH_BANK_EXCLUDE_RE = re.compile(
    r"\b(overdraft|od|cc|loan|credit\s*card|borrowing)\b",
    re.IGNORECASE,
)
_FIXED_ASSET_RE = re.compile(
    r"\b(fixed\s*assets?|plant|machinery|equipment|furniture|computers?|vehicles?|leasehold|ppe|property)\b",
    re.IGNORECASE,
)
_FIXED_ASSET_EXCLUDE_RE = re.compile(
    r"\b(accumulated\s*depreciation|depr(?:eciation)?|reserve|impairment|amorti[sz]ation)\b",
    re.IGNORECASE,
)
_REVENUE_RE = re.compile(
    r"\b(sales?|revenue|turnover|operating\s*income)\b",
    re.IGNORECASE,
)
_REVENUE_EXCLUDE_RE = re.compile(
    r"\b(returns?|discounts?|allowances?|rebates?|refunds?|deferred|unearned)\b",
    re.IGNORECASE,
)

_GENERIC_CATEGORY_TOKENS = {
    "",
    "general",
    "misc",
    "miscellaneous",
    "other",
    "others",
    "standard",
    "expense",
    "expenses",
    "n/a",
    "na",
}


_norm_phone = normalize_phone
_norm_email = normalize_email
_norm_address = normalize_address


_BRANCH_QUALIFIER_TOKENS = {
    "branch",
    "unit",
    "division",
    "phase",
    "zone",
    "region",
    "sector",
    "block",
    "store",
    "warehouse",
    "hub",
}

def _is_branch_or_region_variant(norm_a: str, norm_b: str) -> bool:
    tokens_a = norm_a.split()
    tokens_b = norm_b.split()
    diff = set(tokens_a) ^ set(tokens_b)
    if not diff:
        return False
    shared = set(tokens_a) & set(tokens_b)
    has_branch_kw = bool(shared & _BRANCH_QUALIFIER_TOKENS)
    for tok in diff:
        if tok in _BRANCH_OR_REGION_TOKENS:
            continue
        if has_branch_kw and (tok.isdigit() or (len(tok) == 1 and tok.isalpha())):
            continue
        return False
    return True


def _is_automated_debit(row: dict[str, Any]) -> bool:
    haystack = " ".join(
        str(row.get(k) or "").lower()
        for k in ("payment_method", "channel", "memo", "description", "record_type")
    )
    return any(marker in haystack for marker in _AUTO_DEBIT_MARKERS) or bool(_AUTO_DEBIT_RAIL_TOKEN_RE.search(haystack))


def _shared_identifiers(row: dict[str, Any]) -> set[tuple[str, str]]:
    """Details on a payment, receipt or supplier record that show two names to be one party or closely connected."""
    found = {("group", normalize_name(row.get(field))) for field in ("group_name", "parent_company", "related_party_of")}
    for field in ("tax_id", "pan", "gstin", "supplier_gstin", "customer_gstin", "vat_number", "company_number"):
        number = normalize_account(row.get(field) or "")
        if len(number) >= 6 and any(ch.isdigit() for ch in number):
            found |= {("tax number", number), ("tax number", extract_indian_pan(number))}
    found |= {("phone number", normalize_phone(row.get(field))) for field in ("phone", "mobile")}
    found |= {("email", normalize_email(row.get("email"))), ("address", normalize_address(row.get("address")))}
    return {(what, value) for what, value in found if value}


def _names_the_other_side(out_tx: dict[str, Any], in_tx: dict[str, Any]) -> bool:
    """One record's narration names the party on the other record."""
    narration = " ".join(str(in_tx["row"].get(field) or "") for field in ("memo", "description", "narration", "reference"))
    return any(len(name) >= 5 and f" {name} " in f" {normalize_name(text)} "
               for name, text in ((out_tx["norm_name"], narration), (in_tx["norm_party"], out_tx["memo"])))


def _is_reversal_inflow(row: dict[str, Any], amt: Decimal) -> bool:
    if is_credit_or_reversal(row, amt):
        return True
    haystack = " ".join(
        str(row.get(k) or "").lower()
        for k in ("record_type", "memo", "description", "category", "reference", "notes")
    )
    return any(marker in haystack for marker in _REVERSAL_OR_REFUND_MARKERS)


def _has_recurring_cadence(dates: list[date]) -> bool:
    if len(dates) < 3:
        return False
    ordered = sorted(dates)
    gaps = [(ordered[i + 1] - ordered[i]).days for i in range(len(ordered) - 1)]
    return all(24 <= g <= 37 for g in gaps) or all(80 <= g <= 100 for g in gaps)


def _leading_digit(amount: Decimal) -> int | None:
    digits = [ch for ch in format(abs(amount), "f") if ch.isdigit()]
    for ch in digits:
        if ch != "0":
            return int(ch)
    return None


def _first_two_digits(amount: Decimal) -> int | None:
    digits = "".join(ch for ch in format(abs(amount), "f") if ch.isdigit()).lstrip("0")
    if len(digits) < 2:
        return None
    val = int(digits[:2])
    return val if 10 <= val <= 99 else None


def _orders_of_magnitude(min_val: Decimal, max_val: Decimal) -> int:
    if min_val <= Decimal("0") or max_val < min_val:
        return 0
    ratio = max_val / min_val
    orders = 0
    threshold = Decimal("10")
    while ratio >= threshold:
        orders += 1
        threshold *= Decimal("10")
    return orders


def _benford_z_score(obs_cnt: Decimal, exp_prop: Decimal, n_dec: Decimal) -> Decimal:
    """Compute Nigrini continuity-corrected per-digit Benford Z-statistic in exact Decimal."""
    if n_dec <= Decimal("0") or exp_prop <= Decimal("0") or exp_prop >= Decimal("1"):
        return Decimal("0")
    diff = abs((obs_cnt / n_dec) - exp_prop)
    corr = Decimal("0.5") / n_dec
    if diff <= corr:
        return Decimal("0")
    denom = ((exp_prop * (Decimal("1") - exp_prop)) / n_dec).sqrt()
    if denom <= Decimal("0"):
        return Decimal("0")
    return (diff - corr) / denom


def _dfs_ring_step(
    adj: dict[str, list[dict[str, Any]]],
    seen_node_cycles: set[tuple[str, ...]],
    visit_budget: list[int],
    out_rings: list[tuple[list[str], list[dict[str, Any]], Decimal, Decimal, int]],
    start: str,
    curr: str,
    path_nodes: list[str],
    path_edges: list[dict[str, Any]],
    min_a: Decimal,
    max_a: Decimal,
    first_dt: date,
    prev_dt: date,
) -> None:
    if visit_budget[0] <= 0:
        return
    visit_budget[0] -= 1
    for e in adj.get(curr, ()):
        if e["date"] < prev_dt or (e["date"] - first_dt).days > 30:
            continue
        nxt = e["dst"]
        new_min = min(min_a, e["amt"])
        new_max = max(max_a, e["amt"])
        if new_max <= Decimal("0") or (new_min / new_max) < Decimal("0.80"):
            continue
        if nxt == start:
            if len(path_edges) + 1 >= 3:
                cyc_key = tuple(path_nodes)
                if cyc_key not in seen_node_cycles:
                    seen_node_cycles.add(cyc_key)
                    full_edges = [*path_edges, e]
                    ring_parties = [fe["src_disp"] for fe in full_edges]
                    span_days = (full_edges[-1]["date"] - full_edges[0]["date"]).days
                    out_rings.append((ring_parties, full_edges, new_min, new_max, span_days))
        elif nxt > start and nxt not in path_nodes and len(path_edges) + 1 < 5:
            _dfs_ring_step(
                adj,
                seen_node_cycles,
                visit_budget,
                out_rings,
                start,
                nxt,
                [*path_nodes, nxt],
                [*path_edges, e],
                new_min,
                new_max,
                first_dt,
                e["date"],
            )


def _collect_ring_cycles(
    adj: dict[str, list[dict[str, Any]]],
    seen_node_cycles: set[tuple[str, ...]],
    visit_budget: list[int],
    out_rings: list[tuple[list[str], list[dict[str, Any]], Decimal, Decimal, int]],
) -> None:
    for start_node in sorted(adj.keys()):
        for e0 in adj[start_node]:
            nxt0 = e0["dst"]
            if nxt0 <= start_node:
                continue
            _dfs_ring_step(
                adj,
                seen_node_cycles,
                visit_budget,
                out_rings,
                start_node,
                nxt0,
                [start_node, nxt0],
                [e0],
                e0["amt"],
                e0["amt"],
                e0["date"],
                e0["date"],
            )


def _fallback_cur(default_currency: str | None) -> str:
    return default_currency.strip().upper() if (default_currency and default_currency.strip()) else "UNSPECIFIED"


_FNF_SETTLEMENT_RE = re.compile(
    r"\b(?:f\s*&\s*f|fnf|full\s*(?:and|&)\s*final|final\s+settlement|gratuity|leave\s+encashment|severance|notice\s+pay|arrears|reimbursement)\b",
    re.IGNORECASE,
)
_EXITED_STATUS_TOKENS = frozenset({"resigned", "terminated", "exited", "inactive", "separated", "left", "relieved"})


def _employee_identity_fields(row: dict[str, Any]) -> tuple[str, str, str, str]:
    emp_id = str(row.get("employee_id") or row.get("emp_id") or "").strip().upper()
    emp_name = str(row.get("employee_name") or row.get("name") or row.get("full_name") or "").strip()
    norm_name = normalize_name(emp_name)
    bank_acc = normalize_account(row.get("bank_account") or row.get("salary_account") or "")
    return emp_id, emp_name, norm_name, bank_acc


def _employee_pay_amount(row: dict[str, Any]) -> Decimal:
    for field in ("salary", "gross_pay", "net_pay", "amount", "monthly_pay"):
        raw = row.get(field)
        if raw is not None and str(raw).strip() != "":
            return parse_optional_decimal(raw, field_name=f"employee.{field}", default=Decimal("0"))
    return Decimal("0")


def _resolve_forensic_account_role(
    row: dict[str, Any] | None,
    label: str,
    coa_roles: dict[str, str] | None,
) -> str:
    """Resolve explicit row/company semantic role first; fall back to hint regexes only when unmapped."""
    if row:
        for rfld in ("account_role", "role", "ledger_role", "category_role"):
            val = str(row.get(rfld) or "").strip().lower().replace(" ", "_").replace("-", "_")
            if val:
                return val
    if coa_roles and label:
        norm = normalize_name(label)
        if norm in coa_roles:
            return str(coa_roles[norm]).strip().lower().replace(" ", "_").replace("-", "_")
    return ""


def check_forensic_red_flags(
    *,
    payments: list[dict[str, Any]] | None = None,
    vendors: list[dict[str, Any]] | None = None,
    employees: list[dict[str, Any]] | None = None,
    inflows: list[dict[str, Any]] | None = None,
    journals: list[dict[str, Any]] | None = None,
    coa_roles: dict[str, str] | None = None,
    min_round_amount: Decimal | None = None,
    large_amount: Decimal | None = None,
    weekend_min_total: Decimal | None = None,
    round_trip_window_days: int = 14,
    benford_min_sample_size: int = 50,
    rsf_threshold: Decimal = Decimal("10.0"),
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
    jurisdiction: str = "",
) -> dict[str, Any]:
    """Run 2024-2026 ACFE/SMB forensic fraud indicators with false-positive guardrails."""
    thresholds_missing: set[str] = set()
    policy_currency = (default_currency or "").upper()

    def policy_amount(value: Decimal | None, inr_default: Decimal, currency: str) -> Decimal | None:
        if value is not None and policy_currency in {"", currency}:
            return value
        if currency == "INR":
            return inr_default
        thresholds_missing.add(currency)
        return None

    def round_floor(currency: str) -> Decimal | None:
        return policy_amount(min_round_amount, Decimal("50000"), currency)

    def large_floor(currency: str) -> Decimal | None:
        return policy_amount(large_amount, Decimal("100000"), currency)

    def weekend_floor(currency: str) -> Decimal | None:
        return policy_amount(weekend_min_total, Decimal("25000"), currency)

    def passes_round_floor(amount: Decimal, currency: str) -> bool:
        floor = round_floor(currency)
        return floor is not None and amount >= floor

    def passes_transfer_floor(amount: Decimal, currency: str) -> bool:
        floor = round_floor(currency)
        if floor is None:
            return False
        minimum = max(Decimal("10000"), floor / 5) if currency == "INR" else floor / 5
        return amount >= minimum

    norm_coa_roles = (
        {normalize_name(k): str(v).strip().lower().replace(" ", "_").replace("-", "_") for k, v in coa_roles.items()}
        if coa_roles
        else None
    )
    pay_rows = payments or []
    vendor_rows = vendors or []
    emp_rows = employees or []
    inflow_rows = inflows or []
    journal_rows = journals or []

    warnings = (
        detect_prompt_injection_markers(pay_rows)
        + detect_prompt_injection_markers(vendor_rows)
        + detect_prompt_injection_markers(emp_rows)
        + detect_prompt_injection_markers(inflow_rows)
        + detect_prompt_injection_markers(journal_rows)
    )
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    finding_seq = 0
    fb_cur = _fallback_cur(default_currency)

    # Parse positive payments once for shared forensic passes
    parsed_payments: list[dict[str, Any]] = []
    vendor_spend: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    spend_by_vkey: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0")))
    for row in pay_rows:
        amt = parse_decimal(row.get("amount"), field_name="payment.amount")
        pdate = parse_date(row.get("date"), field_name="payment.date", fmt=date_format)
        cur = resolve_currency(row, default_currency)
        vname = str(row.get("vendor_name") or "").strip()
        if is_petty_cash_row(row):
            lookalikes.append({
                "kind": "petty_cash_excluded", "payment_id": record_id_of(row), "vendor_name": vname,
                "amount": fmt_report_amount(amt, cur), "currency": cur,
                "reason": "Petty cash entry excluded from supplier payment patterns.",
                "citations": [make_citation(row)],
            })
            continue
        if amt <= Decimal("0") or is_credit_or_reversal(row, amt):
            continue
        vkey = vendor_key(row)
        po_id = str(row.get("po_id") or "").strip()
        grn_id = str(row.get("grn_id") or "").strip()
        vendor_spend[(vkey, cur)] += amt
        spend_by_vkey[vkey][cur] += amt
        parsed_payments.append(
            {
                "row": row,
                "id": record_id_of(row),
                "date": pdate,
                "amount": amt,
                "currency": cur,
                "vendor_key": vkey,
                "vendor_id": str(row.get("vendor_id") or "").strip().upper(),
                "vendor_name": vname,
                "norm_name": normalize_name(vname),
                "bank_account": normalize_account(row.get("beneficiary_account") or row.get("bank_account") or ""),
                "po_id": po_id,
                "grn_id": grn_id,
                "category": str(
                    row.get("category") or row.get("expense_category") or row.get("account_head") or row.get("hsn_sac") or ""
                ).strip(),
                "memo": str(row.get("memo") or row.get("description") or row.get("narration") or "").strip(),
            }
        )

    # Index vendors by normalized identity
    vendor_entities: list[dict[str, Any]] = []
    vendor_by_key: dict[str, dict[str, Any]] = {}
    vendor_by_norm: dict[str, dict[str, Any]] = {}
    for row in vendor_rows:
        vname = str(row.get("vendor_name") or "").strip()
        nname = normalize_name(vname)
        vkey = vendor_key(row)
        onboarded_date = None
        for dfld in ("onboarded_date", "created_date", "registration_date", "opened_date"):
            onboarded_date = parse_optional_date(
                row.get(dfld), field_name=f"vendor.{dfld}", fmt=date_format
            )
            if onboarded_date is not None:
                break
        ent: dict[str, Any] = {
            "row": row,
            "vendor_key": vkey,
            "vendor_id": str(row.get("vendor_id") or "").strip().upper(),
            "vendor_name": vname,
            "norm_name": nname,
            "bank_account": normalize_account(row.get("bank_account") or ""),
            "tax_id": normalize_account(row.get("tax_id") or ""),
            "pan": (
                extract_indian_pan(row.get("pan"))
                or extract_indian_pan(row.get("tax_id"))
                or extract_indian_pan(row.get("gstin"))
                or extract_indian_pan(row.get("supplier_gstin"))
            ) if review_jurisdiction_match(row, "IN", declared=jurisdiction) == "included" else "",
            "onboarded_date": onboarded_date,
        }
        vendor_entities.append(ent)
        vendor_by_key[vkey] = ent
        if nname and nname not in vendor_by_norm:
            vendor_by_norm[nname] = ent

    # 1. Vendor impersonation / BEC lookalike name detection
    candidate_entities: list[dict[str, Any]] = list(vendor_entities)
    seen_norms = {e["norm_name"] for e in candidate_entities if e["norm_name"]}
    for p in parsed_payments:
        if p["norm_name"] and p["norm_name"] not in seen_norms:
            seen_norms.add(p["norm_name"])
            candidate_entities.append(
                {
                    "row": p["row"],
                    "vendor_key": p["vendor_key"],
                    "vendor_id": p["vendor_id"],
                    "vendor_name": p["vendor_name"],
                    "norm_name": p["norm_name"],
                    "bank_account": p["bank_account"],
                    "tax_id": "",
                    "pan": "",
                    "onboarded_date": None,
                }
            )

    # Block candidate pairs before computing SequenceMatcher so large vendor tables scale near-linearly.
    block_buckets: dict[str, list[int]] = defaultdict(list)
    for idx, ent in enumerate(candidate_entities):
        nm = ent["norm_name"]
        if len(nm) < 5:
            continue
        keys: set[str] = {
            f"p3:{nm[:3]}",
            f"s3:{nm[-3:]}",
            f"ps:{nm[:2]}|{nm[-2:]}",
        }
        for tok in nm.split():
            if len(tok) >= 4:
                keys.add(f"tok:{tok}")
        for bkey in keys:
            block_buckets[bkey].append(idx)

    candidate_pairs: set[tuple[int, int]] = set()
    _MAX_BLOCK_BUCKET = 200
    for idxs in block_buckets.values():
        if len(idxs) < 2 or len(idxs) > _MAX_BLOCK_BUCKET:
            continue
        for pos_a in range(len(idxs)):
            ia = idxs[pos_a]
            for pos_b in range(pos_a + 1, len(idxs)):
                ib = idxs[pos_b]
                candidate_pairs.add((ia, ib) if ia < ib else (ib, ia))

    seen_imp_pairs: set[tuple[str, str]] = set()
    for i, j in sorted(candidate_pairs):
        a = candidate_entities[i]
        b = candidate_entities[j]
        na, nb = a["norm_name"], b["norm_name"]
        if len(na) < 5 or len(nb) < 5 or na == nb:
            continue
        la, lb = len(na), len(nb)
        # Skip pairs whose maximum possible SequenceMatcher ratio falls below 0.85 (min/max < ~0.739).
        if (2 * min(la, lb)) / (la + lb) < 0.85:
            continue
        pair_sig = tuple(sorted((na, nb)))
        if pair_sig in seen_imp_pairs:
            continue
        sim = name_similarity(a["vendor_name"], b["vendor_name"])
        if sim < 0.85:
            continue
        seen_imp_pairs.add(pair_sig)

        if _is_branch_or_region_variant(na, nb):
            lookalikes.append(
                {
                    "kind": "branch_or_regional_vendor_variant",
                    "vendor_names": [a["vendor_name"], b["vendor_name"]],
                    "similarity": round(sim, 3),
                    "reason": "Names differ only by branch/regional/numeric qualifier.",
                    "citations": [make_citation(a["row"]), make_citation(b["row"])],
                }
            )
            continue

        col_a = "".join(ch for ch in f" {a['norm_name']} ".replace("&", " and ") if ch.isalnum())
        col_b = "".join(ch for ch in f" {b['norm_name']} ".replace("&", " and ") if ch.isalnum())
        if col_a and col_a == col_b:
            lookalikes.append(
                {
                    "kind": "punctuation_or_ampersand_variant",
                    "vendor_names": [a["vendor_name"], b["vendor_name"]],
                    "similarity": round(sim, 3),
                    "reason": "Names differ only by punctuation, spacing, or '&' vs 'and'.",
                    "citations": [make_citation(a["row"]), make_citation(b["row"])],
                }
            )
            continue

        if a.get("pan") and b.get("pan") and a["pan"] == b["pan"]:
            lookalikes.append(
                {
                    "kind": "same_pan_interstate_branch_vendor",
                    "vendor_names": [a["vendor_name"], b["vendor_name"]],
                    "shared_pan": a["pan"],
                    "similarity": round(sim, 3),
                    "reason": "Similar vendor names share identical 10-character Indian PAN (interstate GSTIN branches).",
                    "citations": [make_citation(a["row"]), make_citation(b["row"])],
                }
            )
            continue

        if (a["tax_id"] and b["tax_id"] and a["tax_id"] == b["tax_id"]) or (
            a["bank_account"] and b["bank_account"] and a["bank_account"] == b["bank_account"]
        ):
            lookalikes.append(
                {
                    "kind": "same_bank_or_tax_lookalike_vendor",
                    "vendor_names": [a["vendor_name"], b["vendor_name"]],
                    "similarity": round(sim, 3),
                    "reason": "Similar vendor names share bank_account or tax_id (covered by shared-entity checks).",
                    "citations": [make_citation(a["row"]), make_citation(b["row"])],
                }
            )
            continue

        spend_by_cur: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        checked_vks: set[str] = set()
        for ent in (a, b):
            for candidate_vk in (ent["vendor_key"], f"NAME:{ent['norm_name']}" if ent["norm_name"] else ""):
                if candidate_vk and candidate_vk not in checked_vks:
                    checked_vks.add(candidate_vk)
                    for cur, s_amt in spend_by_vkey.get(candidate_vk, {}).items():
                        spend_by_cur[cur] += s_amt
        primary_cur = next(iter(sorted(spend_by_cur.keys())), fb_cur)
        total_spend = spend_by_cur.get(primary_cur, Decimal("0"))
        diff_bank = bool(a["bank_account"] and b["bank_account"] and a["bank_account"] != b["bank_account"])
        finding_seq += 1
        findings.append(
            {
                "id": f"FRD-{finding_seq:03d}",
                "kind": "vendor_impersonation_lookalike",
                "status": "corroborated_suspicion",
                "evidence_confidence": "high" if (sim >= 0.90 or diff_bank) else "medium",
                "vendor_names": [a["vendor_name"], b["vendor_name"]],
                "vendor_ids": [a["vendor_id"] or a["vendor_key"], b["vendor_id"] or b["vendor_key"]],
                "name_similarity": round(sim, 3),
                "currency": primary_cur,
                "excess_amount": fmt_report_amount(total_spend, primary_cur),
                "calculation": (
                    f"Close lookalike vendor names '{a['vendor_name']}' vs '{b['vendor_name']}' "
                    f"(similarity={sim:.3f}, different_bank={diff_bank}); combined spend = {primary_cur} {fmt_report_amount(total_spend, primary_cur)}."
                ),
                "citations": [
                    make_citation(a["row"], f"name={a['vendor_name']}"),
                    make_citation(b["row"], f"name={b['vendor_name']}"),
                ],
                "alternative_explanations": [
                    "Minor clerical typo during duplicate supplier onboarding in the ERP.",
                    "Distinct trading division or successor entity whose bank master differs legitimately.",
                ],
            }
        )

    # 2. Ghost employee / duplicate payroll identifiers inside employee master
    if employees is not None:
        emp_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for erow in emp_rows:
            bank_val = normalize_account(erow.get("bank_account") or erow.get("account_no") or "")
            tax_val = normalize_account(erow.get("tax_id") or erow.get("ssn") or "")
            pan_val = ""
            if review_jurisdiction_match(erow, "IN", declared=jurisdiction) == "included":
                pan_val = extract_indian_pan(erow.get("pan")) or extract_indian_pan(erow.get("tax_id"))
            phone_val = _norm_phone(erow.get("phone") or erow.get("mobile") or erow.get("contact_phone") or "")
            email_val = _norm_email(erow.get("email") or erow.get("contact_email") or "")
            addr_val = _norm_address(erow.get("address") or erow.get("street_address") or "")
            vals: dict[str, str] = {
                "bank_account": bank_val,
                "tax_id": tax_val or pan_val,
                "pan": pan_val if (pan_val and tax_val and pan_val != tax_val) else "",
                "phone": phone_val,
                "email": email_val,
                "address": addr_val,
            }
            for k, v in vals.items():
                if v:
                    emp_groups[(k, v)].append(erow)

        # Group overlapping employee pairs so multiple shared fields consolidate cleanly
        pair_shared: dict[tuple[str, str], dict[str, Any]] = {}
        address_only_pairs: set[tuple[str, str]] = set()
        for (field_label, _ident_val), rows_list in sorted(emp_groups.items()):
            distinct_ids = {
                str(r.get("employee_id") or r.get("emp_id") or record_id_of(r)).strip().upper()
                for r in rows_list
            }
            if len(rows_list) < 2 or len(distinct_ids) < 2:
                continue
            ordered_rows = sorted(
                rows_list,
                key=lambda r: (
                    str(r.get("employee_id") or r.get("emp_id") or record_id_of(r)).strip().upper(),
                    str(r.get("_source_row")),
                ),
            )
            if field_label in {"address", "phone"} and len(distinct_ids) > 20:
                lookalikes.append(
                    {
                        "kind": "high_cardinality_shared_employee_field",
                        "field": field_label,
                        "count": len(distinct_ids),
                        "reason": (
                            f"{len(distinct_ids)} employees share the same {field_label} "
                            "(e.g., corporate HQ/switchboard; skipped O(k^2) pairwise expansion)."
                        ),
                        "citations": [make_citation(r) for r in ordered_rows[:5]],
                    }
                )
                continue
            for idx_a in range(len(ordered_rows)):
                for idx_b in range(idx_a + 1, len(ordered_rows)):
                    ra, rb = ordered_rows[idx_a], ordered_rows[idx_b]
                    ida = str(ra.get("employee_id") or ra.get("emp_id") or record_id_of(ra)).strip().upper()
                    idb = str(rb.get("employee_id") or rb.get("emp_id") or record_id_of(rb)).strip().upper()
                    if ida == idb:
                        continue
                    pkey = (ida, idb) if ida < idb else (idb, ida)
                    if pkey not in pair_shared:
                        pair_shared[pkey] = {"rows": {ida: ra, idb: rb}, "fields": set()}
                    pair_shared[pkey]["fields"].add(field_label)
                    if field_label == "address":
                        address_only_pairs.add(pkey)

        for pkey, info in sorted(pair_shared.items()):
            fields = sorted(info["fields"])
            rows_pair = [info["rows"][pkey[0]], info["rows"][pkey[1]]]
            if fields == ["address"]:
                lookalikes.append(
                    {
                        "kind": "shared_employee_address_only",
                        "employee_ids": list(pkey),
                        "reason": "Employees share street address only (possible family/roommates) with distinct bank/tax/contact IDs.",
                        "citations": [make_citation(r) for r in rows_pair],
                    }
                )
                continue
            pay_by_cur: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
            for r in rows_pair:
                pamt = _employee_pay_amount(r)
                pcur = resolve_currency(r, default_currency, allow_unspecified=True)
                if pamt > Decimal("0"):
                    pay_by_cur[pcur] += pamt
            primary_cur = next(iter(sorted(pay_by_cur.keys())), fb_cur)
            total_pay = pay_by_cur.get(primary_cur, Decimal("0"))
            finding_seq += 1
            findings.append(
                {
                    "id": f"FRD-{finding_seq:03d}",
                    "kind": "ghost_employee_shared_identifier",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high" if any(f in {"bank_account", "tax_id", "pan"} for f in fields) else "medium",
                    "employee_ids": list(pkey),
                    "shared_fields": fields,
                    "currency": primary_cur,
                    "excess_amount": fmt_report_amount(total_pay, primary_cur),
                    "calculation": (
                        f"Employee records {', '.join(pkey)} share {', '.join(fields)}; "
                        f"combined payroll amount = {primary_cur} {fmt_report_amount(total_pay, primary_cur)}."
                    ),
                    "citations": [make_citation(r, f"shared {', '.join(fields)}") for r in rows_pair],
                    "alternative_explanations": [
                        "Re-hired employee issued a new employee_id without retiring the historical ID.",
                        "Joint family bank account legitimately nominated by two related staff members.",
                    ],
                }
            )

        # 2b. Post-termination / resigned employee payroll payments
        if parsed_payments:
            exited_missing_date = 0
            for erow in emp_rows:
                emp_id, emp_name, emp_norm, emp_bank = _employee_identity_fields(erow)
                exit_dt = None
                for dfld in ("exit_date", "termination_date", "resignation_date", "last_working_day", "lwd", "relieving_date"):
                    exit_dt = parse_optional_date(erow.get(dfld), field_name=f"employee.{dfld}", fmt=date_format)
                    if exit_dt is not None:
                        break
                status_tok = str(erow.get("status") or erow.get("employment_status") or "").strip().lower()
                if exit_dt is None:
                    if status_tok in _EXITED_STATUS_TOKENS:
                        exited_missing_date += 1
                    continue
                post_hits: list[dict[str, Any]] = []
                for p in parsed_payments:
                    if p["date"] <= exit_dt:
                        continue
                    p_emp_id = str(p["row"].get("employee_id") or p["row"].get("emp_id") or "").strip().upper()
                    matched_by = ""
                    if emp_id and p_emp_id and p_emp_id == emp_id:
                        matched_by = "employee_id"
                    elif emp_bank and p["bank_account"] and p["bank_account"] == emp_bank:
                        matched_by = "bank_account"
                    elif emp_norm and p["norm_name"] and p["norm_name"] == emp_norm:
                        matched_by = "employee_name"
                    if not matched_by:
                        continue
                    days_after = (p["date"] - exit_dt).days
                    pay_type_txt = " ".join(
                        str(x) for x in (p["memo"], p["category"], p["row"].get("payment_type") or "") if x
                    )
                    if _FNF_SETTLEMENT_RE.search(pay_type_txt):
                        lookalikes.append(
                            {
                                "kind": "post_termination_payroll_payment",
                                "employee_id": emp_id or emp_name,
                                "days_after_exit": days_after,
                                "amount": fmt_report_amount(p["amount"], p["currency"]),
                                "currency": p["currency"],
                                "reason": (
                                    f"Full & Final (F&F) / gratuity / exit settlement paid {days_after}d after "
                                    f"exit_date ({exit_dt.isoformat()}); a late final settlement is ordinary unless "
                                    f"contradicted by HR records (agent may verify)."
                                ),
                                "citations": [make_citation(erow, "exit_date"), make_citation(p["row"], f"F&F settlement +{days_after}d")],
                            }
                        )
                        continue
                    post_hits.append({"p": p, "days_after": days_after, "matched_by": matched_by})

                if post_hits:
                    total_post_by_cur: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
                    for h in post_hits:
                        total_post_by_cur[h["p"]["currency"]] += h["p"]["amount"]
                    primary_cur = next(iter(sorted(total_post_by_cur.keys())), fb_cur)
                    total_post = total_post_by_cur.get(primary_cur, Decimal("0"))
                    max_days = max(h["days_after"] for h in post_hits)
                    finding_seq += 1
                    findings.append(
                        {
                            "id": f"FRD-{finding_seq:03d}",
                            "kind": "post_termination_payroll_payment",
                            "status": "verified_discrepancy" if max_days > 45 else "corroborated_suspicion",
                            "evidence_confidence": "high",
                            "employee_id": emp_id or emp_name,
                            "employee_name": emp_name,
                            "exit_date": exit_dt.isoformat(),
                            "days_after_exit": max_days,
                            "currency": primary_cur,
                            "excess_amount": fmt_report_amount(total_post, primary_cur),
                            "calculation": (
                                f"{len(post_hits)} payment(s) totaling {primary_cur} {fmt_report_amount(total_post, primary_cur)} "
                                f"paid up to {max_days}d after exit_date {exit_dt.isoformat()} "
                                f"(matched on {post_hits[0]['matched_by']})."
                            ),
                            "citations": [make_citation(erow, f"exit_date {exit_dt.isoformat()}")]
                            + [make_citation(h["p"]["row"], f"+{h['days_after']}d post-exit") for h in post_hits[:5]],
                            "alternative_explanations": [
                                "Delayed Full & Final (F&F) settlement, leave encashment, or gratuity payout.",
                                "Employee was re-hired or converted to an external consultant without updating HR exit_date.",
                            ],
                        }
                    )
            if exited_missing_date > 0:
                coverage.append(
                    {
                        "kind": "exited_employee_missing_exit_date",
                        "detail": f"{exited_missing_date} employee record(s) have resigned/terminated status without an exit_date; post-exit payroll check skipped for those rows.",
                    }
                )
    else:
        coverage.append(
            {
                "kind": "employees_missing",
                "detail": "No employee master provided. Employee records that share an identifier were not checked.",
            }
        )

    # 3. Round-sum high-value unbacked anomalies (with recurring retainer cadence exclusion)
    has_any_po_or_grn = any(p["po_id"] or p["grn_id"] for p in parsed_payments)
    same_amt_dates: dict[tuple[str, str, Decimal], list[date]] = defaultdict(list)
    for p in parsed_payments:
        same_amt_dates[(p["vendor_key"], p["currency"], p["amount"])].append(p["date"])

    round_candidates: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for p in parsed_payments:
        amt = p["amount"]
        if not passes_round_floor(amt, p["currency"]):
            continue
        if amt != amt.to_integral_value():
            continue
        if amt % Decimal("1000") != Decimal("0"):
            continue
        cadence_dates = same_amt_dates[(p["vendor_key"], p["currency"], amt)]
        if _has_recurring_cadence(cadence_dates):
            lookalikes.append(
                {
                    "kind": "recurring_round_sum_retainer_or_rent",
                    "vendor_key": p["vendor_key"],
                    "vendor_name": p["vendor_name"],
                    "amount": fmt_report_amount(amt, p['currency']),
                    "currency": p["currency"],
                    "reason": "Fixed round amount recurs on an approximate monthly or quarterly cadence.",
                    "citations": [make_citation(p["row"])],
                }
            )
            continue
        if p["po_id"] or p["grn_id"]:
            continue
        round_candidates[(p["vendor_key"], p["currency"])].append(p)

    for (vkey, cur), items in sorted(round_candidates.items()):
        floor = round_floor(cur)
        if floor is None:
            continue
        total_round = sum((i["amount"] for i in items), Decimal("0"))
        single_floor = large_floor(cur)
        has_single_large = single_floor is not None and any(i["amount"] >= single_floor for i in items)
        # In bank-statement mode (no PO/GRN columns anywhere), avoid flooding single >=50k below large_amount
        if not has_any_po_or_grn and len(items) < 2 and not has_single_large:
            continue
        finding_seq += 1
        findings.append(
            {
                "id": f"FRD-{finding_seq:03d}",
                "kind": "round_sum_high_value_anomalies",
                "status": "unexplained_anomaly",
                "evidence_confidence": "medium",
                "vendor_key": vkey,
                "vendor_name": items[0]["vendor_name"],
                "count": len(items),
                "currency": cur,
                "excess_amount": fmt_report_amount(total_round, cur),
                "calculation": (
                    f"{len(items)} non-recurring unbacked round-sum payment(s) >= {fmt_report_amount(floor, cur)} "
                    f"to {items[0]['vendor_name'] or vkey} totaling {cur} {fmt_report_amount(total_round, cur)}."
                ),
                "citations": [make_citation(i["row"], f"round={cur} {fmt_report_amount(i['amount'], cur)}") for i in items[:10]],
                "alternative_explanations": [
                    "Lump-sum milestone advance or ad-hoc consulting engagement settled prior to PO entry.",
                    "Fixed project retainer missing recurring schedule metadata in the payment extract.",
                ],
            }
        )

    # 4. Rapid onboarding-to-payout or dormant vendor spike
    vendor_txns: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for p in parsed_payments:
        vendor_txns[(p["vendor_key"], p["currency"])].append(p)

    # 4a. Rapid onboarding-to-payout
    reported_spike_vendors: set[tuple[str, str]] = set()
    for (vkey, cur), txns in sorted(vendor_txns.items()):
        v_ent = vendor_by_key.get(vkey)
        if not v_ent and txns[0]["norm_name"]:
            v_ent = vendor_by_norm.get(txns[0]["norm_name"])
        if v_ent and v_ent["onboarded_date"] is not None:
            ob_date = v_ent["onboarded_date"]
            rapid_items = [t for t in txns if (t["date"] - ob_date).days <= 7]
            if rapid_items:
                rapid_total = sum((t["amount"] for t in rapid_items), Decimal("0"))
                pre_onboard = any((t["date"] - ob_date).days < 0 for t in rapid_items)
                if pre_onboard or passes_round_floor(rapid_total, cur):
                    finding_seq += 1
                    reported_spike_vendors.add((vkey, cur))
                    findings.append(
                        {
                            "id": f"FRD-{finding_seq:03d}",
                            "kind": "rapid_onboarding_or_dormant_spike",
                            "subtype": "pre_onboarding_payout" if pre_onboard else "rapid_onboarding_payout",
                            "status": "corroborated_suspicion" if (pre_onboard or not any(t["po_id"] for t in rapid_items)) else "unexplained_anomaly",
                            "evidence_confidence": "high" if pre_onboard else "medium",
                            "vendor_key": vkey,
                            "vendor_name": v_ent["vendor_name"] or rapid_items[0]["vendor_name"],
                            "currency": cur,
                            "excess_amount": fmt_report_amount(rapid_total, cur),
                            "calculation": (
                                f"{len(rapid_items)} payout(s) totaling {cur} {fmt_report_amount(rapid_total, cur)} "
                                f"occurred <= 7 days from vendor onboarded_date={ob_date.isoformat()}."
                            ),
                            "citations": [make_citation(v_ent["row"], f"onboarded={ob_date.isoformat()}")]
                            + [make_citation(t["row"], f"paid={t['date'].isoformat()}") for t in rapid_items[:8]],
                            "alternative_explanations": [
                                "Expedited emergency supplier setup after verbal approval prior to rush payment.",
                                "ERP onboarding date reflects portal migration rather than original supplier relationship start.",
                            ],
                        }
                    )

        # 4b. Dormant vendor sudden spike (>=90d quiet, >=3x prior median, >=min_round_amount)
        if len(txns) < 2:
            continue
        ordered = sorted(txns, key=lambda t: (t["date"], t["amount"]))
        spikes: list[tuple[int, Decimal, dict[str, Any]]] = []
        for idx in range(1, len(ordered)):
            gap_days = (ordered[idx]["date"] - ordered[idx - 1]["date"]).days
            if gap_days < 90:
                continue
            prior = [t["amount"] for t in ordered[:idx]]
            median_prior = decimal_median(prior)
            cur_amt = ordered[idx]["amount"]
            if median_prior > Decimal("0") and cur_amt >= median_prior * Decimal("3") and passes_round_floor(cur_amt, cur):
                spikes.append((gap_days, median_prior, ordered[idx]))
        if spikes:
            total_spike = sum((s[2]["amount"] for s in spikes), Decimal("0"))
            max_gap, base_med, _ = max(spikes, key=lambda s: s[0])
            finding_seq += 1
            findings.append(
                {
                    "id": f"FRD-{finding_seq:03d}",
                    "kind": "rapid_onboarding_or_dormant_spike",
                    "subtype": "dormant_vendor_spike",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "vendor_key": vkey,
                    "vendor_name": ordered[0]["vendor_name"],
                    "currency": cur,
                    "excess_amount": fmt_report_amount(total_spike, cur),
                    "calculation": (
                        f"After {max_gap} days silent, payout(s) spiked >= 3x prior median "
                        f"({cur} {fmt_report_amount(base_med, cur)}) totaling {cur} {fmt_report_amount(total_spike, cur)}."
                    ),
                    "citations": [make_citation(ordered[0]["row"], "prior baseline")]
                    + [make_citation(s[2]["row"], f"gap={s[0]}d spike") for s in spikes[:5]],
                    "alternative_explanations": [
                        "Annual renewal or lumpy capital project following an inactive warranty period.",
                        "Dormant vendor reactivated legitimately for a new business scope.",
                    ],
                }
            )

    # 4c. Vendor category / scope drift (established tangible/routine vendor billing high-risk intangible service)
    for (vkey, cur), txns in sorted(vendor_txns.items()):
        if not vkey:
            continue
        categorized = [
            t for t in txns if t.get("category") and t["category"].strip().lower() not in _GENERIC_CATEGORY_TOKENS
        ]
        if len(categorized) < 4:
            continue
        def _is_intangible_risk(t: dict[str, Any]) -> bool:
            role = _resolve_forensic_account_role(t, str(t.get("category") or ""), norm_coa_roles)
            if role == "routine":
                return False
            if role == "high_risk_intangible":
                return True
            return bool(_INTANGIBLE_HIGH_RISK_CATEGORY_RE.search(t["category"]))

        routine_rows = [t for t in categorized if not _is_intangible_risk(t)]
        intangible_rows = [t for t in categorized if _is_intangible_risk(t)]
        if len(routine_rows) < 3 or not (1 <= len(intangible_rows) <= 2):
            continue
        intangible_total = sum((t["amount"] for t in intangible_rows), Decimal("0"))
        floor = round_floor(cur)
        if floor is None or intangible_total < floor:
            continue
        routine_amts = [t["amount"] for t in routine_rows]
        routine_med = decimal_median(routine_amts)
        max_intangible = max(t["amount"] for t in intangible_rows)
        if routine_med > Decimal("0") and max_intangible <= (routine_med * Decimal("1.5")) and max_intangible < floor:
            continue
        base_cats = sorted({t["category"] for t in routine_rows})
        anom_cats = sorted({t["category"] for t in intangible_rows})
        if {c.lower() for c in anom_cats}.issubset({c.lower() for c in base_cats}):
            continue
        finding_seq += 1
        vname = intangible_rows[0]["vendor_name"] or routine_rows[0]["vendor_name"]
        findings.append(
            {
                "id": f"FRD-{finding_seq:03d}",
                "kind": "vendor_category_scope_drift",
                "status": "corroborated_suspicion",
                "evidence_confidence": "medium",
                "vendor_key": vkey,
                "vendor_name": vname,
                "currency": cur,
                "baseline_categories": base_cats,
                "baseline_txn_count": len(routine_rows),
                "anomalous_categories": anom_cats,
                "record_ids": [t["id"] for t in intangible_rows],
                "excess_amount": fmt_report_amount(intangible_total, cur),
                "calculation": (
                    f"Vendor '{vname or vkey}' has {len(routine_rows)} routine transaction(s) in {base_cats} "
                    f"(median {cur} {fmt_report_amount(routine_med, cur)}), then billed {len(intangible_rows)} "
                    f"unrelated intangible/service payout(s) in {anom_cats} totaling {cur} {fmt_report_amount(intangible_total, cur)}."
                ),
                "citations": [make_citation(t["row"], f"drift={t['category']}") for t in intangible_rows]
                + [make_citation(t["row"], f"baseline={t['category']}") for t in routine_rows[:3]],
                "alternative_explanations": [
                    "Existing supplier expanded into value-added maintenance, turnkey commissioning, or advisory services under an amended contract.",
                    "Accounting head misclassified during voucher entry despite matching physical goods supply.",
                ],
                "recommended_corroboration": [
                    "Verify the registered business activity where relevant, the signed scope of work, and delivery evidence.",
                    "Check the applicable withholding treatment and obtain independent evidence that the service was delivered.",
                ],
            }
        )

    # 4d. Nigrini Relative Size Factor (RSF) outlier analysis (Mark Nigrini, Forensic Analytics, Ch. 10)
    threshold = Fraction(rsf_threshold)
    if threshold <= 0:
        raise ValueError("Use a positive relative size factor threshold.")
    for (vkey, cur), txns in sorted(vendor_txns.items()):
        if not vkey or len(txns) < 2:
            continue
        sorted_amts = sorted(txns, key=lambda t: (t["amount"], t["date"]), reverse=True)
        m1_item = sorted_amts[0]
        m2_item = sorted_amts[1]
        m1 = m1_item["amount"]
        m2 = m2_item["amount"]
        floor = large_floor(cur)
        if floor is None or m2 <= Decimal("0") or m1 < floor:
            continue
        # Rounding for display must never create a flag or upgrade its confidence.
        ratio = Fraction(m1) / Fraction(m2)
        if ratio >= threshold:
            rsf_val = (m1 / m2).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            finding_seq += 1
            vname = m1_item["vendor_name"] or vkey
            findings.append(
                {
                    "id": f"FRD-{finding_seq:03d}",
                    "kind": "relative_size_factor_anomaly",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "high" if ratio >= threshold * 2 else "medium",
                    "vendor_key": vkey,
                    "vendor_name": vname,
                    "currency": cur,
                    "max_amount": fmt_report_amount(m1, cur),
                    "second_max_amount": fmt_report_amount(m2, cur),
                    "rsf_ratio": str(rsf_val),
                    "excess_amount": fmt_report_amount(m1, cur),
                    "calculation": (
                        f"Vendor '{vname}' largest payout {cur} {fmt_report_amount(m1, cur)} is {rsf_val}x its second largest "
                        f"payout {cur} {fmt_report_amount(m2, cur)} (Nigrini RSF >= {rsf_threshold} and amount >= {fmt_report_amount(floor, cur)})."
                    ),
                    "citations": [
                        make_citation(m1_item["row"], f"max payout={cur} {fmt_report_amount(m1, cur)}"),
                        make_citation(m2_item["row"], f"2nd max={cur} {fmt_report_amount(m2, cur)}"),
                    ],
                    "alternative_explanations": [
                        "Legitimate one-off capital equipment acquisition, annual enterprise software license renewal, or security deposit.",
                        "Consolidation of historical supplier accounts under a single vendor master record.",
                    ],
                }
            )

    # 5. Potential round-trip / circular fund flows
    if inflows is not None:
        parsed_inflows: list[dict[str, Any]] = []
        for row in inflow_rows:
            amt = parse_decimal(row.get("amount"), field_name="inflow.amount")
            idate = parse_date(row.get("date"), field_name="inflow.date", fmt=date_format)
            cur = resolve_currency(row, default_currency)
            if amt <= Decimal("0"):
                continue
            if _is_reversal_inflow(row, amt):
                lookalikes.append(
                    {
                        "kind": "bank_reversal_or_refund_excluded",
                        "record_id": record_id_of(row),
                        "amount": fmt_report_amount(amt, cur),
                        "currency": cur,
                        "reason": "Bank reversal, failed transfer bounce, or explicit refund excluded from circular flow alert.",
                        "citations": [make_citation(row)],
                    }
                )
                continue
            if not passes_transfer_floor(amt, cur):
                continue
            party = str(
                row.get("party")
                or row.get("party_name")
                or row.get("payer_name")
                or row.get("vendor_name")
                or row.get("customer_name")
                or row.get("counterparty")
                or ""
            ).strip()
            parsed_inflows.append(
                {
                    "row": row,
                    "id": record_id_of(row),
                    "date": idate,
                    "amount": amt,
                    "currency": cur,
                    "party": party,
                    "norm_party": normalize_name(party),
                    "bank_account": normalize_account(
                        row.get("bank_account") or row.get("payer_account") or row.get("source_account") or ""
                    ),
                }
            )

        parsed_inflows.sort(key=lambda x: (x["date"], x["amount"], record_id_of(x["row"])))
        inflow_dates = [x["date"] for x in parsed_inflows]
        matched_inflow_ids: set[int] = set()
        matched_outflow_ids: set[int] = set()
        candidate_rt_pairs: list[
            tuple[int, Decimal, int, date, str, date, str, int, int, dict[str, Any], dict[str, Any], str, str, str]
        ] = []
        out_amounts = Counter((tx["currency"], tx["amount"]) for tx in parsed_payments)
        in_amounts = Counter((tx["currency"], tx["amount"]) for tx in parsed_inflows)

        def identifiers(row: dict[str, Any], vendor: dict[str, Any] | None) -> set[tuple[str, str]]:
            return _shared_identifiers(row) | (_shared_identifiers(vendor["row"]) if vendor else set())

        for tx in parsed_inflows:
            tx["identifiers"] = identifiers(tx["row"], vendor_by_norm.get(tx["norm_party"]))
        for tx in parsed_payments:
            tx["identifiers"] = identifiers(tx["row"], vendor_by_key.get(tx["vendor_key"]) or vendor_by_norm.get(tx["norm_name"]))

        for idx_out, out_tx in enumerate(parsed_payments):
            if not passes_transfer_floor(out_tx["amount"], out_tx["currency"]):
                continue
            start_pos = bisect_left(inflow_dates, out_tx["date"])
            cutoff_date = out_tx["date"] + timedelta(days=round_trip_window_days)
            for idx_in in range(start_pos, len(parsed_inflows)):
                in_tx = parsed_inflows[idx_in]
                if in_tx["date"] > cutoff_date:
                    break
                if out_tx["currency"] != in_tx["currency"]:
                    continue
                day_diff = (in_tx["date"] - out_tx["date"]).days
                diff_ratio = abs(in_tx["amount"] - out_tx["amount"]) / out_tx["amount"]
                if diff_ratio > Decimal("0.05"):
                    continue
                in_norm = in_tx["norm_party"]
                in_bank = in_tx["bank_account"]
                same_party = bool(
                    (
                        out_tx["norm_name"]
                        and in_norm
                        and (
                            out_tx["norm_name"] == in_norm
                            or name_similarity(out_tx["vendor_name"], in_tx["party"]) >= 0.75
                        )
                    )
                    or (out_tx["bank_account"] and in_bank and out_tx["bank_account"] == in_bank)
                )
                shared = sorted({what for what, _ in out_tx["identifiers"] & in_tx["identifiers"]})
                if same_party or shared:
                    rt_status = "corroborated_suspicion"
                    rt_conf = "high" if diff_ratio == Decimal("0") else "medium"
                    basis = "The payee and the payer are the same party." if same_party else f"The payee and the payer share the same {' and '.join(shared)}."
                else:
                    # Ordinary receipts and supplier bills often match on date and amount, so a pair of unrelated names needs a link between them.
                    once = out_amounts[out_tx["currency"], out_tx["amount"]] == in_amounts[in_tx["currency"], in_tx["amount"]] == 1
                    if day_diff > 7 or diff_ratio or not once or not _names_the_other_side(out_tx, in_tx):
                        continue
                    rt_status = "unexplained_anomaly"
                    rt_conf = "low"
                    basis = "The names differ, but one entry names the other party and no other entry has this amount."
                candidate_rt_pairs.append((
                    0 if same_party else 1 if shared else 2,
                    diff_ratio,
                    day_diff,
                    out_tx["date"],
                    out_tx["id"],
                    in_tx["date"],
                    in_tx["id"],
                    idx_out,
                    idx_in,
                    out_tx,
                    in_tx,
                    rt_status,
                    rt_conf,
                    basis,
                ))

        candidate_rt_pairs.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4], x[5], x[6]))
        matched_rt_findings: list[dict[str, Any]] = []
        for (
            _same_tier,
            _diff_r,
            day_diff,
            _odate,
            _oid,
            _idate,
            _iid,
            idx_out,
            idx_in,
            out_tx,
            in_tx,
            rt_status,
            rt_conf,
            basis,
        ) in candidate_rt_pairs:
            if idx_out in matched_outflow_ids or idx_in in matched_inflow_ids:
                continue
            matched_outflow_ids.add(idx_out)
            matched_inflow_ids.add(idx_in)
            matched_rt_findings.append({
                "kind": "potential_round_trip_flow",
                "status": rt_status,
                "evidence_confidence": rt_conf,
                "pair_basis": basis,
                "vendor_name": out_tx["vendor_name"],
                "inflow_party": in_tx["party"],
                "currency": out_tx["currency"],
                "excess_amount": fmt_report_amount(in_tx["amount"], in_tx['currency']),
                "calculation": (
                    f"Outflow {out_tx['currency']} {fmt_report_amount(out_tx['amount'], out_tx['currency'])} ({out_tx['date'].isoformat()}) "
                    f"to '{out_tx['vendor_name']}' followed {day_diff}d later by matching inflow "
                    f"{in_tx['currency']} {fmt_report_amount(in_tx['amount'], in_tx['currency'])} ({in_tx['date'].isoformat()}). {basis}"
                ),
                "citations": [
                    make_citation(out_tx["row"], "outflow leg"),
                    make_citation(in_tx["row"], "returning inflow leg"),
                ],
                "alternative_explanations": [
                    "Returned vendor security deposit, failed NEFT/RTGS/wire bounce not tagged as reversal, or two-way netting settlement.",
                    "Separate customer receipt that coincidentally matches an unrelated supplier payout.",
                ],
                "_sort_key": (out_tx["date"], out_tx["id"], in_tx["date"], in_tx["id"]),
            })

        matched_rt_findings.sort(key=lambda f: f["_sort_key"])
        for rf in matched_rt_findings:
            rf.pop("_sort_key", None)
            finding_seq += 1
            rf["id"] = f"FRD-{finding_seq:03d}"
            findings.append(rf)

        # 5b. Money received and 85%-101% of it paid on to another party within 0-3 days
        passed_on: list[dict[str, Any]] = []
        passed_dates: dict[str, set[date]] = defaultdict(set)
        payee_dates: dict[str, set[date]] = defaultdict(set)
        for tx in parsed_payments:
            payee_dates[tx["vendor_key"]].add(tx["date"])
        indexed_payments = sorted(enumerate(parsed_payments), key=lambda kv: (kv[1]["date"], kv[1]["amount"], kv[1]["id"]))
        claimed_outflow_idxs: set[int] = set()
        for idx_in, in_tx in enumerate(parsed_inflows):
            if idx_in in matched_inflow_ids:
                continue
            if not passes_round_floor(in_tx["amount"], in_tx["currency"]):
                continue
            in_amt = in_tx["amount"]
            low_amt = in_amt * Decimal("0.85")
            high_amt = in_amt * Decimal("1.01")
            cands_out: list[tuple[int, dict[str, Any]]] = []
            for p_idx, out_tx in indexed_payments:
                if p_idx in claimed_outflow_idxs:
                    continue
                if out_tx["currency"] != in_tx["currency"]:
                    continue
                lag = (out_tx["date"] - in_tx["date"]).days
                if lag < 0 or lag > 3:
                    continue
                out_role = _resolve_forensic_account_role(
                    out_tx.get("row"),
                    str(out_tx.get("category") or ""),
                    norm_coa_roles,
                ) or _resolve_forensic_account_role(
                    None,
                    str(out_tx.get("vendor_name") or ""),
                    norm_coa_roles,
                )
                if out_role in {"routine", "routine_outflow", "statutory"}:
                    continue
                out_text = " ".join(x for x in (out_tx["memo"], out_tx["category"], out_tx["vendor_name"]) if x)
                india = review_jurisdiction_match(out_tx["row"], "IN", declared=jurisdiction) == "included"
                if not out_role and (_ROUTINE_OUTFLOW_RE.search(out_text)
                                     or (india and _INDIAN_ROUTINE_OUTFLOW_RE.search(out_text))):
                    continue
                same_party = bool(
                    (
                        out_tx["norm_name"]
                        and in_tx["norm_party"]
                        and (
                            out_tx["norm_name"] == in_tx["norm_party"]
                            or name_similarity(out_tx["vendor_name"], in_tx["party"]) >= 0.85
                        )
                    )
                    or (out_tx["bank_account"] and in_tx["bank_account"] and out_tx["bank_account"] == in_tx["bank_account"])
                )
                if same_party:
                    continue
                cands_out.append((p_idx, out_tx))
            if not cands_out:
                continue

            chosen_pair: tuple[list[tuple[int, dict[str, Any]]], Decimal, int] | None = None
            single_best: tuple[Decimal, int, int, tuple[int, dict[str, Any]]] | None = None
            for p_idx, out_tx in cands_out:
                if low_amt <= out_tx["amount"] <= high_amt:
                    closeness = abs(Decimal("1") - (out_tx["amount"] / in_amt))
                    lag = (out_tx["date"] - in_tx["date"]).days
                    single_cand = (closeness, lag, p_idx, (p_idx, out_tx))
                    if single_best is None or single_cand[:3] < single_best[:3]:
                        single_best = single_cand
            if single_best is not None:
                p_idx, out_tx = single_best[3]
                chosen_pair = ([(p_idx, out_tx)], out_tx["amount"], (out_tx["date"] - in_tx["date"]).days)
            else:
                by_dest: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
                for p_idx, out_tx in cands_out:
                    dkey = out_tx["vendor_key"] or out_tx["norm_name"]
                    if dkey:
                        by_dest[dkey].append((p_idx, out_tx))
                split_best: tuple[Decimal, int, str, list[tuple[int, dict[str, Any]]], Decimal] | None = None
                for dkey, grp in sorted(by_dest.items()):
                    if len(grp) < 2:
                        continue
                    bounded_grp = sorted(
                        grp,
                        key=lambda item: (-item[1]["amount"], item[1]["date"], item[0]),
                    )[:6]
                    for r in (2, 3):
                        if len(bounded_grp) < r:
                            continue
                        for comb in combinations(bounded_grp, r):
                            s_amt = sum((item[1]["amount"] for item in comb), Decimal("0"))
                            if low_amt <= s_amt <= high_amt:
                                closeness = abs(Decimal("1") - (s_amt / in_amt))
                                max_lag = max((item[1]["date"] - in_tx["date"]).days for item in comb)
                                cand_sp = (closeness, max_lag, dkey, sorted(comb, key=lambda it: it[0]), s_amt)
                                if split_best is None or cand_sp[:3] < split_best[:3]:
                                    split_best = cand_sp
                if split_best is not None:
                    _, max_lag, _, split_comb, s_amt = split_best
                    chosen_pair = (split_comb, s_amt, max_lag)

            if chosen_pair is not None:
                chosen_items, out_total, max_lag = chosen_pair
                for p_idx, _ in chosen_items:
                    claimed_outflow_idxs.add(p_idx)
                dest_vkey = chosen_items[0][1]["vendor_key"]
                dest_vname = chosen_items[0][1]["vendor_name"]
                dest_vid = chosen_items[0][1]["vendor_id"]
                ratio_pct = ((out_total / in_amt) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                out_ids = [item[1]["id"] for item in chosen_items]
                out_dates = [item[1]["date"].isoformat() for item in chosen_items]
                passed_dates[dest_vkey].update(item[1]["date"] for item in chosen_items)
                passed_on.append(
                    {
                        "kind": "pass_through_layering_siphoning",
                        "status": "corroborated_suspicion",
                        "evidence_confidence": "high",
                        "vendor_key": dest_vkey,
                        "vendor_id": dest_vid or dest_vkey,
                        "vendor_name": dest_vname,
                        "outflow_vendor_id": dest_vid or dest_vkey,
                        "outflow_vendor_name": dest_vname,
                        "inflow_id": in_tx["id"],
                        "inflow_date": in_tx["date"].isoformat(),
                        "inflow_party": in_tx["party"],
                        "inflow_amount": fmt_report_amount(in_amt, in_tx['currency']),
                        "outflow_ids": out_ids,
                        "outflow_dates": out_dates,
                        "pass_through_ratio_pct": str(ratio_pct),
                        "max_lag_days": max_lag,
                        "record_ids": [in_tx["id"], *out_ids],
                        "currency": in_tx["currency"],
                        "excess_amount": fmt_report_amount(out_total, in_tx['currency']),
                        "calculation": (
                            f"Inflow {in_tx['id']} of {in_tx['currency']} {fmt_report_amount(in_amt, in_tx['currency'])} on {in_tx['date'].isoformat()} "
                            f"from '{in_tx['party'] or 'unspecified payer'}' was followed within {max_lag} day(s) by {len(chosen_items)} payment(s) "
                            f"of {in_tx['currency']} {fmt_report_amount(out_total, in_tx['currency'])}, {ratio_pct}% of it, "
                            f"to a different party, '{dest_vname or dest_vkey}'. Check what the payment was for."
                        ),
                        "citations": [make_citation(in_tx["row"], f"inflow={fmt_report_amount(in_amt, in_tx['currency'])}")]
                        + [make_citation(item[1]["row"], f"outflow={fmt_report_amount(item[1]['amount'], in_tx['currency'])}") for item in chosen_items],
                        "alternative_explanations": [
                            "Back-to-back project sub-contractor or documented escrow pass-through settlement matching a pre-agreed commercial schedule.",
                            "Independent scheduled milestone payout coincidentally falling 0-3 days after an unrelated customer collection.",
                        ],
                        "recommended_corroboration": [
                            "Check MCA DIN / common director links, registered office address, and bank UTR trail between the inflow payer and outflow payee.",
                            "Verify independent operational delivery proof (GRN, e-way bill, transporter LR, weighbridge slip) and project contract backing the outflow.",
                        ],
                    }
                )
        for lead in passed_on:
            key = lead["vendor_key"]
            # Most payments to a regular supplier have no matching receipt, so the odd match is only timing.
            if len(payee_dates[key]) >= 4 and len(passed_dates[key]) * 2 < len(payee_dates[key]):
                lookalikes.append({
                    "kind": "regular_supplier_paid_after_receipt", "vendor_name": lead["vendor_name"], "record_ids": lead["record_ids"],
                    "amount": lead["excess_amount"], "currency": lead["currency"],
                    "reason": f"Paid on {len(payee_dates[key])} dates, and {len(passed_dates[key])} of them followed a receipt of a similar amount.",
                    "citations": lead["citations"],
                })
                continue
            finding_seq += 1
            findings.append({"id": f"FRD-{finding_seq:03d}", **lead})
    else:
        coverage.append(
            {
                "kind": "inflows_missing",
                "detail": "No inflows/credits dataset provided; circular round-trip flow check skipped.",
            }
        )

    # 5c. Multi-hop circular fund-flow ring detection (3..5 directed hops within 30d & >=80% amount conservation)
    ring_edges_by_cur: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in parsed_payments:
        if not passes_round_floor(p["amount"], p["currency"]):
            continue
        row = p["row"]
        src_raw = str(
            row.get("source_party") or row.get("from_party") or row.get("payer") or row.get("from_entity") or ""
        ).strip()
        dst_raw = str(row.get("vendor_name") or row.get("to_party") or row.get("payee") or "").strip()
        src_norm = normalize_name(src_raw)
        dst_norm = normalize_name(dst_raw)
        if src_norm and dst_norm and src_norm != dst_norm:
            ring_edges_by_cur[p["currency"]].append(
                {
                    "src": src_norm,
                    "dst": dst_norm,
                    "src_disp": src_raw,
                    "dst_disp": dst_raw,
                    "amt": p["amount"],
                    "date": p["date"],
                    "id": p["id"],
                    "row": row,
                }
            )

    for cur, cur_edges in sorted(ring_edges_by_cur.items()):
        cur_edges.sort(key=lambda e: (e["date"], e["id"], e["src"], e["dst"]))
        adj: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for edge in cur_edges:
            adj[edge["src"]].append(edge)
        seen_node_cycles: set[tuple[str, ...]] = set()
        visit_budget = [5000]
        ring_cycles: list[tuple[list[str], list[dict[str, Any]], Decimal, Decimal, int]] = []
        _collect_ring_cycles(adj, seen_node_cycles, visit_budget, ring_cycles)
        for ring_parties, full_edges, new_min, new_max, span_days in ring_cycles:
            finding_seq += 1
            ring_chain = " -> ".join([*ring_parties, ring_parties[0]])
            findings.append(
                {
                    "id": f"FRD-{finding_seq:03d}",
                    "kind": "circular_fund_flow_ring",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "ring_parties": ring_parties,
                    "hop_count": len(full_edges),
                    "record_ids": [fe["id"] for fe in full_edges],
                    "currency": cur,
                    "excess_amount": fmt_report_amount(new_min, cur),
                    "calculation": (
                        f"Directed {len(full_edges)}-hop circular fund-flow ring detected: {ring_chain} "
                        f"over {span_days}d (transfer band {cur} {fmt_report_amount(new_min, cur)}..{fmt_report_amount(new_max, cur)})."
                    ),
                    "citations": [
                        make_citation(
                            fe["row"],
                            f"hop {hi}: {fe['src_disp']}->{fe['dst_disp']} ({cur} {fmt_report_amount(fe['amt'], cur)})",
                        )
                        for hi, fe in enumerate(full_edges, start=1)
                    ],
                    "alternative_explanations": [
                        "Documented intercompany treasury sweep, cash pooling, or multi-party trade netting agreement across group entities.",
                        "Back-to-back intra-group working-capital settlement supported by board/audit-committee RPT approvals.",
                    ],
                    "recommended_corroboration": [
                        "Verify MCA DIN/director ownership links, bank UTR trails, and GST e-way bills/actual delivery across every entity in the ring.",
                    ],
                }
            )

    # 6. Weekend disbursement cluster (>= 3 manual weekend payouts totaling >= weekend_min_total)
    weekend_by_cur: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in parsed_payments:
        if p["date"].weekday() not in {5, 6}:
            continue
        if _is_automated_debit(p["row"]):
            lookalikes.append(
                {
                    "kind": "automated_weekend_debit_excluded",
                    "vendor_name": p["vendor_name"],
                    "amount": fmt_report_amount(p["amount"], p['currency']),
                    "currency": p["currency"],
                    "reason": "Automated card/standing-instruction weekend settlement excluded from weekend cluster check.",
                    "citations": [make_citation(p["row"])],
                }
            )
            continue
        weekend_by_cur[p["currency"]].append(p)

    for cur, w_items in sorted(weekend_by_cur.items()):
        w_ordered = sorted(w_items, key=lambda i: (i["date"], i["amount"]))
        wi = 0
        while wi < len(w_ordered):
            wj = wi
            while wj < len(w_ordered) and (w_ordered[wj]["date"] - w_ordered[wi]["date"]).days <= 30:
                wj += 1
            cluster = w_ordered[wi:wj]
            total_w = sum((i["amount"] for i in cluster), Decimal("0"))
            floor = weekend_floor(cur)
            if len(cluster) >= 3 and floor is not None and total_w >= floor:
                finding_seq += 1
                findings.append(
                    {
                        "id": f"FRD-{finding_seq:03d}",
                        "kind": "weekend_disbursement_cluster",
                        "status": "unexplained_anomaly",
                        "evidence_confidence": "medium",
                        "count": len(cluster),
                        "currency": cur,
                        "excess_amount": fmt_report_amount(total_w, cur),
                        "calculation": (
                            f"{len(cluster)} non-automated weekend disbursements (Sat/Sun) within 30 days "
                            f"({cluster[0]['date'].isoformat()}..{cluster[-1]['date'].isoformat()}) "
                            f"totaling {cur} {fmt_report_amount(total_w, cur)} (>= {fmt_report_amount(floor, cur)})."
                        ),
                        "citations": [make_citation(i["row"], i["date"].strftime("%Y-%m-%d %a")) for i in cluster[:12]],
                        "alternative_explanations": [
                            "Scheduled Friday-evening NEFT/RTGS/ACH payment batch stamped with weekend settlement date.",
                            "Urgent approved operational payments processed during off-hours close.",
                        ],
                    }
                )
                wi = wj
            else:
                wi += 1

    # 7. Benford's Law first-digit analysis with sample-size, range, and floor-truncation guards
    benford_eligible = [p for p in parsed_payments if p["amount"] >= Decimal("10")]
    if len(benford_eligible) < benford_min_sample_size:
        coverage.append(
            {
                "kind": "benford_insufficient_sample",
                "count": len(benford_eligible),
                "required": benford_min_sample_size,
                "detail": f"Only {len(benford_eligible)} eligible payments (>= 10); Benford first-digit test requires N >= {benford_min_sample_size}.",
            }
        )
    else:
        amounts = sorted(p["amount"] for p in benford_eligible)
        min_amt = amounts[0]
        p05_amt = amounts[len(amounts) * 5 // 100]
        p15_amt = amounts[len(amounts) * 15 // 100]
        p95_amt = amounts[len(amounts) * 95 // 100]
        currencies = {p["currency"] for p in benford_eligible}
        sample_currency = next(iter(currencies)) if len(currencies) == 1 else ""
        orders = _orders_of_magnitude(p05_amt, p95_amt)
        counts = dict.fromkeys(range(1, 10), 0)
        for amt in amounts:
            ld = _leading_digit(amt)
            if ld is not None:
                counts[ld] += 1
        n_dec = Decimal(len(benford_eligible))
        min_digit = _leading_digit(min_amt) or 1
        p15_digit = _leading_digit(p15_amt) or 1
        digit1_share = Decimal(counts[1]) / n_dec
        floor_truncated = (
            (min_amt >= Decimal("1000") and min_digit >= 2 and digit1_share < Decimal("0.05"))
            or (min_amt >= Decimal("10000") and min_digit >= 2 and digit1_share < Decimal("0.25"))
            or (p15_amt >= Decimal("10000") and p15_digit >= 2 and digit1_share < Decimal("0.27"))
        )

        if orders < 2:
            coverage.append(
                {
                    "kind": "benford_narrow_range",
                    "orders_of_magnitude": orders,
                    "detail": (
                        f"Payments p05..p95 span {orders} order(s) of magnitude "
                        f"({fmt_report_amount(p05_amt, sample_currency)} to {fmt_report_amount(p95_amt, sample_currency)}); "
                        "Benford requires >= 2 orders of magnitude."
                    ),
                }
            )
        elif floor_truncated:
            min_text = fmt_report_amount(min_amt, sample_currency)
            p15_text = fmt_report_amount(p15_amt, sample_currency)
            coverage.append(
                {
                    "kind": "benford_floor_truncated_dataset",
                    "min_amount": min_text,
                    "p15_amount": p15_text,
                    "digit_1_share": format(digit1_share.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP), "f"),
                    "detail": (
                        f"Dataset appears threshold-truncated (min={min_text}, 15th pct={p15_text} "
                        f"with leading digit {p15_digit}, digit-1 share {digit1_share * Decimal('100'):.1f}% < 30.1% Benford expectation); "
                        "Benford first-digit test skipped to prevent threshold false positives."
                    ),
                }
            )
        else:
            chi2 = Decimal("0")
            mad_sum = Decimal("0")
            max_dev_digit = 1
            max_dev_val = Decimal("-1")
            z_by_d1: dict[int, Decimal] = {}
            for d in range(1, 10):
                exp_prop = _BENFORD_EXPECTED[d]
                exp_cnt = exp_prop * n_dec
                obs_cnt = Decimal(counts[d])
                obs_prop = obs_cnt / n_dec
                diff_cnt = obs_cnt - exp_cnt
                chi2 += (diff_cnt * diff_cnt) / exp_cnt
                abs_prop_diff = abs(obs_prop - exp_prop)
                mad_sum += abs_prop_diff
                z_by_d1[d] = _benford_z_score(obs_cnt, exp_prop, n_dec)
                if abs_prop_diff > max_dev_val:
                    max_dev_val = abs_prop_diff
                    max_dev_digit = d
            mad = mad_sum / Decimal("9")
            # Require both Chi-square (df=8, p<0.01 = 20.09) AND Nigrini nonconformity MAD > 0.015
            if chi2 >= Decimal("20.09") and mad > Decimal("0.015"):
                cur_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
                for p in benford_eligible:
                    if _leading_digit(p["amount"]) == max_dev_digit:
                        cur_totals[p["currency"]] += p["amount"]
                primary_cur = next(iter(sorted(cur_totals.keys())), fb_cur)
                flagged_rows = [p["row"] for p in benford_eligible if _leading_digit(p["amount"]) == max_dev_digit]
                exp_cnt_max = _BENFORD_EXPECTED[max_dev_digit] * n_dec
                is_excess_spike = Decimal(counts[max_dev_digit]) > exp_cnt_max
                sig_d1 = sorted(((zv, d) for d, zv in z_by_d1.items() if zv > Decimal("2.576")), key=lambda x: (-x[0], x[1]))
                peak_z1 = max(z_by_d1.values(), default=Decimal("0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                finding_seq += 1
                findings.append(
                    {
                        "id": f"FRD-{finding_seq:03d}",
                        "kind": "benford_first_digit_anomaly",
                        "status": "unexplained_anomaly",
                        "evidence_confidence": "low" if len(benford_eligible) < 100 else "medium",
                        "sample_size": len(benford_eligible),
                        "chi_square": format(chi2.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f"),
                        "mad": format(mad.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP), "f"),
                        "peak_deviation_digit": max_dev_digit,
                        "peak_z_score": format(peak_z1, "f"),
                        "significant_digits": [d for _, d in sig_d1],
                        "digit_counts": {str(k): v for k, v in counts.items()},
                        "currency": primary_cur,
                        "excess_amount": fmt_report_amount(cur_totals.get(primary_cur, Decimal("0")), primary_cur) if is_excess_spike else None,
                        "calculation": (
                            f"Benford first-digit deviation across N={len(benford_eligible)} payments: "
                            f"chi2={chi2:.2f} (>=20.09), MAD={mad:.4f} (>0.015), peak Z={peak_z1:.2f}; largest gap at digit '{max_dev_digit}' "
                            f"({counts[max_dev_digit]}/{len(benford_eligible)} = {counts[max_dev_digit] / len(benford_eligible) * 100:.1f}% "
                            f"vs expected {_BENFORD_EXPECTED[max_dev_digit] * Decimal('100'):.1f}%)."
                        ),
                        "citations": [make_citation(r, f"leading digit={max_dev_digit}") for r in flagged_rows[:10]],
                        "alternative_explanations": [
                            "Standardized pricing tiers, capped per-diem policies, or repetitive fixed-rate SKUs.",
                            "Dataset combines distinct fee schedules naturally clustering around common price points.",
                        ],
                    }
                )

            # 7b. Benford First-Two-Digits refinement for large populations (N >= 300, df=89 p<0.01 chi2>=122.94, MAD>0.0022)
            f2_items = [(p, _first_two_digits(p["amount"])) for p in benford_eligible]
            f2_valid = [(p, d2) for p, d2 in f2_items if d2 is not None]
            if len(f2_valid) >= 300:
                counts_2 = dict.fromkeys(range(10, 100), 0)
                for _, d2 in f2_valid:
                    counts_2[d2] += 1
                n2_dec = Decimal(len(f2_valid))
                chi2_2 = Decimal("0")
                mad2_sum = Decimal("0")
                max_d2 = 10
                max_d2_dev = Decimal("-1")
                z_by_d2: dict[int, Decimal] = {}
                for d2 in range(10, 100):
                    exp_p2 = _BENFORD_F2D_EXPECTED[d2]
                    exp_c2 = exp_p2 * n2_dec
                    obs_c2 = Decimal(counts_2[d2])
                    obs_p2 = obs_c2 / n2_dec
                    diff2 = obs_c2 - exp_c2
                    chi2_2 += (diff2 * diff2) / exp_c2
                    abs_d2 = abs(obs_p2 - exp_p2)
                    mad2_sum += abs_d2
                    z_by_d2[d2] = _benford_z_score(obs_c2, exp_p2, n2_dec)
                    if abs_d2 > max_d2_dev:
                        max_d2_dev = abs_d2
                        max_d2 = d2
                mad_2 = mad2_sum / Decimal("90")
                if chi2_2 >= Decimal("122.94") and mad_2 > Decimal("0.0022"):
                    cur2_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
                    flagged_2: list[dict[str, Any]] = []
                    for p, d2 in f2_valid:
                        if d2 == max_d2:
                            cur2_totals[p["currency"]] += p["amount"]
                            flagged_2.append(p["row"])
                    pcur2 = next(iter(sorted(cur2_totals.keys())), fb_cur)
                    exp_c2_max = _BENFORD_F2D_EXPECTED[max_d2] * n2_dec
                    is_spike_2 = Decimal(counts_2[max_d2]) > exp_c2_max
                    sig_d2 = sorted(((zv, d2) for d2, zv in z_by_d2.items() if zv > Decimal("2.576")), key=lambda x: (-x[0], x[1]))
                    peak_z2 = max(z_by_d2.values(), default=Decimal("0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    finding_seq += 1
                    findings.append(
                        {
                            "id": f"FRD-{finding_seq:03d}",
                            "kind": "benford_first_two_digits_anomaly",
                            "status": "corroborated_suspicion" if len(f2_valid) >= 500 else "unexplained_anomaly",
                            "evidence_confidence": "high" if len(f2_valid) >= 500 else "medium",
                            "sample_size": len(f2_valid),
                            "chi_square": format(chi2_2.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f"),
                            "mad": format(mad_2.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP), "f"),
                            "peak_two_digit": max_d2,
                            "peak_z_score": format(peak_z2, "f"),
                            "significant_two_digits": [d2 for _, d2 in sig_d2[:10]],
                            "peak_count": counts_2[max_d2],
                            "currency": pcur2,
                            "excess_amount": fmt_report_amount(cur2_totals.get(pcur2, Decimal("0")), pcur2) if is_spike_2 else None,
                            "calculation": (
                                f"Benford First-Two-Digits deviation across N={len(f2_valid)} payments: "
                                f"chi2={chi2_2:.2f} (>=122.94), MAD={mad_2:.4f} (>0.0022 Nigrini threshold), peak Z={peak_z2:.2f}; "
                                f"peak anomaly at leading pair '{max_d2}' ({counts_2[max_d2]}/{len(f2_valid)} = "
                                f"{counts_2[max_d2] / len(f2_valid) * 100:.2f}% vs expected {_BENFORD_F2D_EXPECTED[max_d2] * Decimal('100'):.2f}%)."
                            ),
                            "citations": [make_citation(r, f"leading two digits={max_d2}") for r in flagged_2[:10]],
                            "alternative_explanations": [
                                "Contract pricing or payment bands may cluster just below an approved threshold.",
                                "Uniform SaaS, freight, or statutory slab charges repeated at fixed two-digit prefixes.",
                            ],
                        }
                    )

    # 8. GL / Manual Journal Entry forensics: unbalanced entries, period-end spikes, keywords, reversals, SoD, weekends
    if journal_rows:
        je_groups: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
        account_movements: dict[tuple[str, str, str, str, str], dict[str, Any]] = defaultdict(
            lambda: {"dr": Decimal("0"), "cr": Decimal("0"), "rows": []},
        )
        manual_month_totals: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
        manual_month_entries: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        all_manual_jes: list[dict[str, Any]] = []
        any_journal_has_narration = False

        for idx_j, row in enumerate(journal_rows):
            jid = str(row.get("journal_id") or row.get("entry_id") or row.get("voucher_no") or row.get("je_id") or "").strip()
            cur = resolve_currency(row, default_currency)
            dr = parse_optional_decimal(
                row.get("debit") if row.get("debit") not in (None, "") else (row.get("debit_amount") or row.get("dr")),
                "journal.debit",
            )
            cr = parse_optional_decimal(
                row.get("credit") if row.get("credit") not in (None, "") else (row.get("credit_amount") or row.get("cr")),
                "journal.credit",
            )
            if dr == Decimal("0") and cr == Decimal("0") and row.get("amount") not in (None, ""):
                raw_amt = parse_decimal(row.get("amount"), field_name="journal.amount")
                side_tok = str(row.get("dc") or row.get("dr_cr") or row.get("entry_side") or "").strip().lower()
                if side_tok in {"dr", "debit", "d"}:
                    dr = raw_amt
                elif side_tok in {"cr", "credit", "c"}:
                    cr = raw_amt
            jdate_raw = str(row.get("date") or row.get("posting_date") or row.get("entry_date") or "").strip()
            jdate = parse_date(jdate_raw, field_name="journal.date", fmt=date_format) if jdate_raw else None
            src_tok = str(row.get("source") or row.get("entry_type") or row.get("batch_type") or "").strip().lower()
            is_manual_raw = str(row.get("is_manual") or "").strip().lower()
            is_auto = (src_tok in _AUTO_JOURNAL_SOURCES) or (is_manual_raw in {"false", "0", "no", "n"})
            narr_txt = " ".join(
                str(row.get(k) or "").strip()
                for k in ("narration", "description", "memo", "remarks", "line_desc")
                if str(row.get(k) or "").strip()
            )
            if narr_txt:
                any_journal_has_narration = True
            acct_tok = normalize_name(str(row.get("account") or row.get("account_code") or row.get("ledger") or row.get("gl_account") or ""))
            maker_tok = str(row.get("created_by") or row.get("entered_by") or row.get("prepared_by") or row.get("user_id") or "").strip()
            checker_tok = str(row.get("approved_by") or row.get("posted_by") or row.get("authorized_by") or row.get("reviewer") or "").strip()

            entity, book = ledger_scope(row)
            account_code = str(first_supplied(row, "account_code", "gl_code") or "").strip()
            account_name = str(first_supplied(row, "account_name", "account", "ledger", "gl_account") or account_code).strip()
            if account_name:
                account_key = (entity, book, cur, account_code.casefold(), account_name.casefold())
                movement = account_movements[account_key]
                movement["name"] = account_name
                movement["dr"] += dr
                movement["cr"] += cr
                movement["rows"].append(row)
            gkey = (jid or f"__UNKEYED_ROW_{idx_j}", cur, jdate.isoformat() if jdate else "", entity, book)
            je_grp: dict[str, Any] | None = je_groups.get(gkey)
            if je_grp is None:
                je_grp = {
                    "journal_id": jid or record_id_of(row),
                    "has_explicit_id": bool(jid),
                    "currency": cur,
                    "dr": Decimal("0"),
                    "cr": Decimal("0"),
                    "date": jdate,
                    "is_auto": is_auto,
                    "narrations": [],
                    "account_movements": defaultdict(Decimal),
                    "entity": entity,
                    "book": book,
                    "makers": set(),
                    "checkers": set(),
                    "rows": [],
                }
                je_groups[gkey] = je_grp
            je_grp["dr"] += dr
            je_grp["cr"] += cr
            je_grp["is_auto"] = je_grp["is_auto"] or is_auto
            if je_grp["date"] is None and jdate is not None:
                je_grp["date"] = jdate
            if narr_txt:
                je_grp["narrations"].append(narr_txt)
            if dr != cr:
                je_grp["account_movements"][acct_tok] += dr - cr
            if maker_tok:
                je_grp["makers"].add((normalize_actor(maker_tok), maker_tok))
            if checker_tok:
                je_grp["checkers"].add((normalize_actor(checker_tok), checker_tok))
            je_grp["rows"].append(row)

        for _, je_grp in sorted(je_groups.items()):
            diff = abs(je_grp["dr"] - je_grp["cr"])
            should_check_balance = je_grp["has_explicit_id"] or (je_grp["dr"] != Decimal("0") and je_grp["cr"] != Decimal("0"))
            if should_check_balance and diff > Decimal("0.01"):
                finding_seq += 1
                findings.append(
                    {
                        "id": f"FRD-{finding_seq:03d}",
                        "kind": "unbalanced_journal_entry",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "journal_id": je_grp["journal_id"],
                        "currency": je_grp["currency"],
                        "total_debit": fmt_report_amount(je_grp["dr"], je_grp['currency']),
                        "total_credit": fmt_report_amount(je_grp["cr"], je_grp['currency']),
                        "excess_amount": fmt_report_amount(diff, je_grp['currency']),
                        "calculation": (
                            f"Journal entry {je_grp['journal_id']} is out of balance: debits {je_grp['currency']} {fmt_report_amount(je_grp['dr'], je_grp['currency'])} "
                            f"vs credits {je_grp['currency']} {fmt_report_amount(je_grp['cr'], je_grp['currency'])} (imbalance = {fmt_report_amount(diff, je_grp['currency'])} > 0.01)."
                        ),
                        "citations": [make_citation(r, f"dr={fmt_report_amount(je_grp['dr'], je_grp['currency'])}, cr={fmt_report_amount(je_grp['cr'], je_grp['currency'])}") for r in je_grp["rows"][:6]],
                        "alternative_explanations": [
                            "Partial export truncated multi-line journal split across CSV pages or inter-currency rounding difference.",
                        ],
                    }
                )
            if not je_grp["is_auto"]:
                entry_val = max(abs(je_grp["dr"]), abs(je_grp["cr"]))
                eff_val = entry_val if je_grp["has_explicit_id"] else max(Decimal("0"), je_grp["dr"])
                if eff_val > Decimal("0"):
                    je_rec = {
                        "journal_id": je_grp["journal_id"],
                        "currency": je_grp["currency"],
                        "date": je_grp["date"],
                        "amount": eff_val,
                        "narrations": je_grp["narrations"],
                        "account_movements": {a: n for a, n in je_grp["account_movements"].items() if n},
                        "entity": je_grp["entity"],
                        "book": je_grp["book"],
                        "makers": je_grp["makers"],
                        "checkers": je_grp["checkers"],
                        "rows": je_grp["rows"],
                    }
                    all_manual_jes.append(je_rec)
                    if je_grp["date"] is not None:
                        ym = je_grp["date"].strftime("%Y-%m")
                        manual_month_totals[(je_grp["currency"], ym)] += eff_val
                        manual_month_entries[(je_grp["currency"], ym)].append(je_rec)

        for (cur, ym), m_total in sorted(manual_month_totals.items()):
            entries = manual_month_entries[(cur, ym)]
            year_num, month_num = int(ym[:4]), int(ym[5:7])
            last_dom = calendar.monthrange(year_num, month_num)[1]
            pe_entries = [e for e in entries if e["date"].day >= last_dom - 1]
            pe_total = sum((e["amount"] for e in pe_entries), Decimal("0"))
            if len(pe_entries) >= 5 and m_total > Decimal("0") and passes_round_floor(pe_total, cur) and (pe_total / m_total) >= Decimal("0.40"):
                pct_pe = (pe_total / m_total * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                finding_seq += 1
                findings.append(
                    {
                        "id": f"FRD-{finding_seq:03d}",
                        "kind": "period_end_journal_spike",
                        "status": "corroborated_suspicion",
                        "evidence_confidence": "medium",
                        "month": ym,
                        "period_end_entry_count": len(pe_entries),
                        "monthly_entry_count": len(entries),
                        "period_end_share_pct": str(pct_pe),
                        "currency": cur,
                        "excess_amount": fmt_report_amount(pe_total, cur),
                        "calculation": (
                            f"{len(pe_entries)} manual journal entries in the last 2 calendar days of {ym} total "
                            f"{cur} {fmt_report_amount(pe_total, cur)} ({pct_pe}% of {ym} manual journal debits {cur} {fmt_report_amount(m_total, cur)})."
                        ),
                        "citations": [
                            make_citation(e["rows"][0], f"{e['journal_id']} on {e['date'].isoformat()} = {fmt_report_amount(e['amount'], cur)}")
                            for e in pe_entries[:10]
                        ],
                        "alternative_explanations": [
                            "Standard month-end accrual, depreciation, or payroll closing entries posted manually.",
                        ],
                    }
                )

        # 8a. Suspicious / missing narration keywords on manual JEs >= min_round_amount (ICAI SA 240 / CAATs)
        for je in all_manual_jes:
            if not passes_round_floor(je["amount"], je["currency"]):
                continue
            joined_narr = " | ".join(je["narrations"]).strip()
            kw_hit = _SUSPICIOUS_JE_KEYWORD_RE.search(joined_narr) if joined_narr else None
            is_blank_narr = any_journal_has_narration and not joined_narr
            if kw_hit or is_blank_narr:
                matched_term = kw_hit.group(0).lower() if kw_hit else "blank_narration"
                jdt = je["date"]
                corroborated = False
                if jdt is not None:
                    last_d = calendar.monthrange(jdt.year, jdt.month)[1]
                    corroborated = (jdt.weekday() >= 5) or (jdt.day >= last_d - 2)
                finding_seq += 1
                desc_reason = (
                    f"matches high-risk override keyword '{matched_term}'"
                    if kw_hit
                    else "contains blank narration while sibling journal entries carry descriptions"
                )
                findings.append(
                    {
                        "id": f"FRD-{finding_seq:03d}",
                        "kind": "suspicious_journal_narration",
                        "status": "corroborated_suspicion" if corroborated else "unexplained_anomaly",
                        "evidence_confidence": "medium",
                        "journal_id": je["journal_id"],
                        "matched_term": matched_term,
                        "currency": je["currency"],
                        "excess_amount": fmt_report_amount(je["amount"], je['currency']),
                        "calculation": (
                            f"Manual journal {je['journal_id']} ({je['currency']} {fmt_report_amount(je['amount'], je['currency'])}) {desc_reason}."
                        ),
                        "citations": [make_citation(je["rows"][0], f"{je['journal_id']} term={matched_term}")],
                        "alternative_explanations": [
                            "Standard period-end adjustment or reclassification entry already reviewed by Controller/CA with supporting working papers.",
                        ],
                    }
                )

        # 8b. Period-end reversing journal entries (month-end final 5 days -> next month days 1..7)
        dated_manual = sorted(
            [je for je in all_manual_jes if je["date"] is not None and passes_round_floor(je["amount"], je["currency"])],
            key=lambda x: (x["date"], x["journal_id"]),
        )
        used_rev_indices: set[int] = set()
        for oi, orig in enumerate(dated_manual):
            if oi in used_rev_indices:
                continue
            odt = orig["date"]
            last_dom_o = calendar.monthrange(odt.year, odt.month)[1]
            if odt.day < last_dom_o - 4:
                continue
            orig_accounts = orig["account_movements"]
            if not orig_accounts or "" in orig_accounts or sum(orig_accounts.values(), Decimal("0")):
                continue
            for ri in range(oi + 1, len(dated_manual)):
                if ri in used_rev_indices:
                    continue
                rev = dated_manual[ri]
                rdt = rev["date"]
                day_delta = (rdt - odt).days
                if day_delta > 12:
                    break
                if day_delta < 1 or rdt.day > 7 or rdt.month == odt.month:
                    continue
                if (rev["currency"], rev["entity"], rev["book"]) != (orig["currency"], orig["entity"], orig["book"]):
                    continue
                if abs(rev["amount"] - orig["amount"]) > Decimal("0.01"):
                    continue
                if rev["account_movements"] != {account: -amount for account, amount in orig_accounts.items()}:
                    continue
                used_rev_indices.add(oi)
                used_rev_indices.add(ri)
                finding_seq += 1
                findings.append(
                    {
                        "id": f"FRD-{finding_seq:03d}",
                        "kind": "period_end_reversing_journal",
                        "status": "corroborated_suspicion",
                        "evidence_confidence": "high",
                        "journal_id": orig["journal_id"],
                        "reversing_journal_id": rev["journal_id"],
                        "currency": orig["currency"],
                        "excess_amount": fmt_report_amount(orig["amount"], orig['currency']),
                        "calculation": (
                            f"Period-end manual journal {orig['journal_id']} on {odt.isoformat()} for "
                            f"{orig['currency']} {fmt_report_amount(orig['amount'], orig['currency'])} appears reversed by {rev['journal_id']} "
                            f"on {rdt.isoformat()} (+{day_delta}d) at opening of the new period."
                        ),
                        "citations": [
                            make_citation(r, f"period-end {orig['journal_id']} {odt.isoformat()}") for r in orig["rows"]
                        ] + [make_citation(r, f"opening reversal {rev['journal_id']} {rdt.isoformat()}") for r in rev["rows"]],
                        "alternative_explanations": [
                            "Standard month-end accrual (e.g., unbilled vendor expense or payroll accrual) reversed on Day 1 upon formal invoice posting.",
                        ],
                    }
                )
                break

        # 8c. Journal entry Segregation-of-Duties (SoD) conflict (maker == checker)
        for je in all_manual_jes:
            maker_norm_map = {n: raw for n, raw in je["makers"] if n}
            checker_norm_map = {n: raw for n, raw in je["checkers"] if n}
            shared_actors = sorted(set(maker_norm_map.keys()) & set(checker_norm_map.keys()))
            if shared_actors:
                act_lbl = maker_norm_map[shared_actors[0]]
                finding_seq += 1
                findings.append(
                    {
                        "id": f"FRD-{finding_seq:03d}",
                        "kind": "journal_entry_sod_violation",
                        "status": "corroborated_suspicion",
                        "evidence_confidence": "high",
                        "journal_id": je["journal_id"],
                        "actor": act_lbl,
                        "currency": je["currency"],
                        "excess_amount": fmt_report_amount(je["amount"], je['currency']),
                        "calculation": (
                            f"Manual journal {je['journal_id']} ({je['currency']} {fmt_report_amount(je['amount'], je['currency'])}) "
                            f"shows the same actor '{act_lbl}' recorded as both creator/maker and approver/poster."
                        ),
                        "citations": [make_citation(je["rows"][0], f"maker=checker={act_lbl}")],
                        "alternative_explanations": [
                            "Small-team ERP user configuration where admin/founder imports batch entries under a single super-user login.",
                        ],
                    }
                )

        # 8d. Weekend manual journal entries (>= 2 distinct entries totaling >= min_round_amount)
        wknd_by_cur: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for je in all_manual_jes:
            if je["date"] is not None and je["date"].weekday() >= 5:
                wknd_by_cur[je["currency"]].append(je)
        for cur, wjes in sorted(wknd_by_cur.items()):
            w_tot = sum((j["amount"] for j in wjes), Decimal("0"))
            if len(wjes) >= 2 and passes_round_floor(w_tot, cur):
                finding_seq += 1
                findings.append(
                    {
                        "id": f"FRD-{finding_seq:03d}",
                        "kind": "weekend_manual_journal_entries",
                        "status": "unexplained_anomaly",
                        "evidence_confidence": "medium",
                        "count": len(wjes),
                        "currency": cur,
                        "excess_amount": fmt_report_amount(w_tot, cur),
                        "calculation": (
                            f"{len(wjes)} manual journal entries posted on Saturdays/Sundays total {cur} {fmt_report_amount(w_tot, cur)}."
                        ),
                        "citations": [
                            make_citation(j["rows"][0], f"{j['journal_id']} on {j['date'].isoformat()}")
                            for j in wjes[:10]
                        ],
                        "alternative_explanations": [
                            "Accountant or external CA completing monthly closing reconciliations over the weekend.",
                        ],
                    }
                )

        # 8e. Journal movement leads. A journal extract does not establish the closing balance.
        for (entity, book, cur, account_code, _), movement in sorted(account_movements.items()):
            acct_name = movement["name"]
            dr_total = movement["dr"]
            cr_total = movement["cr"]
            net = dr_total - cr_total
            if abs(net) < Decimal("1000"):
                continue
            acct_role = _resolve_forensic_account_role(
                movement["rows"][0] if movement.get("rows") else None, acct_name, norm_coa_roles,
            )
            if acct_role in {"cash_bank", "cash"}:
                if net >= 0:
                    continue
                subtype = "negative_cash_or_bank_balance"
                alternative = "Routine payouts or cheque clearing drew down an opening cash balance."
            elif acct_role in {"fixed_asset", "fixed_assets", "capex", "ppe"}:
                if net >= 0:
                    continue
                subtype = "credit_fixed_asset_balance"
                alternative = "A legitimate disposal or depreciation entry reduced an existing asset balance."
            elif acct_role in {"revenue", "sales", "income"}:
                if not (net > 0 and cr_total > 0):
                    continue
                subtype = "debit_revenue_balance"
                alternative = "Sales returns or reversals exceeded billing within this journal export."
            elif acct_role:
                continue
            elif net < 0 and _CASH_BANK_RE.search(acct_name) and not _CASH_BANK_EXCLUDE_RE.search(acct_name):
                subtype = "negative_cash_or_bank_balance"
                alternative = "Routine payouts or cheque clearing drew down an opening cash balance."
            elif net < 0 and _FIXED_ASSET_RE.search(acct_name) and not _FIXED_ASSET_EXCLUDE_RE.search(acct_name):
                subtype = "credit_fixed_asset_balance"
                alternative = "A legitimate disposal or depreciation entry reduced an existing asset balance."
            elif net > 0 and cr_total > 0 and _REVENUE_RE.search(acct_name) and not _REVENUE_EXCLUDE_RE.search(acct_name):
                subtype = "debit_revenue_balance"
                alternative = "Sales returns or reversals exceeded billing within this journal export."
            else:
                continue

            side = "debit" if net > 0 else "credit"
            finding_seq += 1
            findings.append({
                "id": f"FRD-{finding_seq:03d}",
                "kind": "contra_natural_account_balance",
                "subtype": subtype,
                "status": "unexplained_anomaly",
                "evidence_confidence": "medium",
                "balance_basis": "journal_movement",
                "account": acct_name,
                "account_code": account_code,
                "entity": entity,
                "book": book,
                "currency": cur,
                "total_debit": fmt_report_amount(dr_total, cur),
                "total_credit": fmt_report_amount(cr_total, cur),
                "net_journal_movement": fmt_report_amount(net, cur),
                "calculation": (
                    f"Supplied journal rows for '{acct_name}' show a net {side} movement of {cur} {fmt_report_amount(abs(net), cur)} "
                    f"(debits {cur} {fmt_report_amount(dr_total, cur)} and credits {cur} {fmt_report_amount(cr_total, cur)})."
                ),
                "citations": [make_citation(row, f"journal movement for {acct_name}") for row in movement["rows"][:6]],
                "alternative_explanations": [alternative],
                "missing_evidence": ["Obtain the closing balance from the trial balance for this account, entity, book, and period."],
            })

    for cur in sorted(thresholds_missing):
        coverage.append({"kind": "forensic_threshold_missing", "currency": cur,
                         "detail": f"Supply approved monetary thresholds in {cur} for the applicable amount-based forensic screens."})

    return make_check_result(
        check_name="forensics",
        parameters={
            "min_round_amount": fmt_report_amount(min_round_amount, default_currency or "") if min_round_amount is not None else None,
            "large_amount": fmt_report_amount(large_amount, default_currency or "") if large_amount is not None else None,
            "weekend_min_total": fmt_report_amount(weekend_min_total, default_currency or "") if weekend_min_total is not None else None,
            "round_trip_window_days": round_trip_window_days,
            "benford_min_sample_size": benford_min_sample_size,
            "rsf_threshold": str(rsf_threshold),
            "default_currency": default_currency,
            "date_format": date_format,
        },
        input_summary={
            "payments_total": len(pay_rows),
            "payments_positive": len(parsed_payments),
            "vendors_total": len(vendor_rows),
            "employees_total": len(emp_rows),
            "inflows_total": len(inflow_rows),
            "journals_total": len(journal_rows),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
