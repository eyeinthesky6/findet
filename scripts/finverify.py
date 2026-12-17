"""FinVerify-style 5-dimension deterministic claim verification (Issue #1).

Checks material financial claims across five dimensions:
  1. period     (reporting period / date cutoff alignment)
  2. source     (cited row existence & formula input grounding)
  3. units      (currency, entity, and tax/comparison basis isolation)
  4. accounting (jurisdiction rule applicability, contra/credit sign, verified policy)
  5. formula    (exact Decimal recomputation from grounded inputs)

Produces per-dimension outcomes (`pass | fail | unknown | not_applicable`) and a
fail-closed verdict (`verified | contradicted | insufficient_evidence`).
Uses exact standard-library Decimal and Fraction arithmetic.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
from typing import Any

from finmath import FinDataError, parse_decimal, require_amount_currency, round_fraction

VALID_CHECK_DIMENSIONS: tuple[str, ...] = ("period", "source", "units", "accounting", "formula")
VALID_DIMENSION_OUTCOMES = frozenset({"pass", "fail", "unknown", "not_applicable"})
VALID_FINVERIFY_VERDICTS = frozenset({"verified", "contradicted", "insufficient_evidence"})


def _dec(val: Any) -> Decimal | None:
    if not isinstance(val, (str, int, Decimal)) or isinstance(val, bool):
        return None
    try:
        # Formula operands must not shed an embedded unit during parsing.
        require_amount_currency(val, "", "formula input")
        number = parse_decimal(val)
    except ValueError:
        return None
    # Bound expansion before exact rational conversion of scientific notation.
    if abs(number.adjusted()) > 1000 or len(number.as_tuple().digits) > 1000:
        return None
    return number


def compute_verdict(checks: dict[str, str]) -> str:
    """Fail-closed verdict from 5-dimension check outcomes."""
    vals = list(checks.values())
    if "fail" in vals:
        return "contradicted"
    if "unknown" in vals:
        return "insufficient_evidence"
    return "verified"


def validate_evidence_verification(
    raw: Any,
    *,
    finding_status: str,
    finding_currency: str,
) -> dict[str, Any]:
    """Validate optional `evidence_verification` checklist inside `findings.json`."""
    if not isinstance(raw, dict):
        raise FinDataError("evidence_verification must be a JSON object.")

    checks = raw.get("checks")
    if not isinstance(checks, dict) or set(checks.keys()) != set(VALID_CHECK_DIMENSIONS):
        dims = ", ".join(VALID_CHECK_DIMENSIONS)
        raise FinDataError(f"evidence_verification.checks must contain exact keys: {dims}.")
    norm_checks: dict[str, str] = {}
    for dim in VALID_CHECK_DIMENSIONS:
        outcome = str(checks[dim] or "").strip().lower()
        if outcome not in VALID_DIMENSION_OUTCOMES:
            raise FinDataError(f"evidence_verification.checks.{dim} has invalid outcome '{outcome}'. "
                               f"Choose from {', '.join(sorted(VALID_DIMENSION_OUTCOMES))}. "
                               "Use verified only for the overall verdict.")
        norm_checks[dim] = outcome

    verdict = str(raw.get("verdict") or "").strip().lower()
    if verdict not in VALID_FINVERIFY_VERDICTS:
        raise FinDataError(f"evidence_verification.verdict '{verdict}' must be one of {sorted(VALID_FINVERIFY_VERDICTS)}.")
    expected_verdict = compute_verdict(norm_checks)
    if verdict != expected_verdict:
        raise FinDataError(
            f"evidence_verification.verdict '{verdict}' disagrees with fail-closed outcome '{expected_verdict}'."
        )

    if finding_status == "verified_discrepancy" and verdict != "verified":
        raise FinDataError(
            f"Finding status 'verified_discrepancy' is incompatible with evidence_verification.verdict '{verdict}'."
        )

    ev_cur = str(raw.get("currency") or "").strip().upper()
    if ev_cur and finding_currency and ev_cur != finding_currency and ev_cur != "PCT":
        raise FinDataError(
            f"evidence_verification.currency '{ev_cur}' does not match finding currency '{finding_currency}'."
        )

    out: dict[str, Any] = {
        "checks": norm_checks,
        "verdict": verdict,
    }
    for opt_str in ("entity", "jurisdiction", "period", "currency", "tax_basis", "comparison_basis"):
        val = str(raw.get(opt_str) or "").strip()
        if val:
            out[opt_str] = val.upper() if opt_str in {"jurisdiction", "currency"} else val
    for opt_obj in ("formula", "accounting_rule"):
        if opt_obj in raw and raw[opt_obj] is not None:
            if not isinstance(raw[opt_obj], dict):
                raise FinDataError(f"evidence_verification.{opt_obj} must be an object.")
            out[opt_obj] = dict(raw[opt_obj])
    return out


def _period_matches(claimed: str, actual: str) -> str:
    act = actual.strip()
    if not act or act.lower() in {"unknown", "unknown_period", "n/a"}:
        return "unknown"
    # Normalize YYYY-MM-DD -> YYYY-MM when claimed is YYYY-MM or YYYY-MM..YYYY-MM
    if ".." in claimed:
        start, end = claimed.split("..", 1)
        cmp_act = act[: len(start)] if len(act) >= len(start) else act
        return "pass" if start <= cmp_act <= end else "fail"
    cmp_act = act[: len(claimed)] if len(act) >= len(claimed) else act
    return "pass" if claimed == cmp_act else "fail"


def _row_decimal_set(row: dict[str, Any], cell_set: set[str] | None) -> set[Decimal]:
    out: set[Decimal] = set()
    for val in row.values():
        d = _dec(val)
        if d is not None:
            out.add(d)
    for tok in cell_set or ():
        d = _dec(tok)
        if d is not None:
            out.add(d)
    return out


def _formula_input_decimals(formula: dict[str, Any]) -> list[Decimal]:
    vals: list[Decimal] = []
    for k in ("revenue", "cogs", "actual", "budget", "a", "b", "numerator", "denominator"):
        if k in formula:
            d = _dec(formula[k])
            if d is not None:
                vals.append(d)
    parts = formula.get("parts")
    for p in parts if isinstance(parts, list) else ():
        d = _dec(p)
        if d is not None:
            vals.append(d)
    return vals


def _check_formula_dim(formula: dict[str, Any] | None) -> tuple[str, str]:
    if not formula:
        return "not_applicable", "no_formula"
    if formula.get("definition_verified") is False:
        return "unknown", "unverified_formula_definition"
    op = str(formula.get("op") or "").strip().lower()
    if op == "sum_check":
        raw_parts = formula.get("parts")
        if not isinstance(raw_parts, list):
            return "unknown", "missing_sum_inputs"
        parts = [_dec(p) for p in raw_parts]
        exp = _dec(formula.get("expected"))
        if not parts or any(p is None for p in parts) or exp is None:
            return "unknown", "missing_sum_inputs"
        total = sum((Fraction(p) for p in parts if p is not None), Fraction())
        return ("pass", "ok") if total == exp else ("fail", f"sum_check:{total}!={exp}")

    if op == "diff_check":
        a, b, exp = _dec(formula.get("a")), _dec(formula.get("b")), _dec(formula.get("expected"))
        if a is None or b is None or exp is None:
            return "unknown", "missing_diff_inputs"
        difference = Fraction(a) - Fraction(b)
        return ("pass", "ok") if difference == exp else ("fail", f"diff_check:{difference}!={exp}")

    precision = formula.get("places", 2)
    if isinstance(precision, bool) or not isinstance(precision, (str, int)) or not str(precision).isdecimal() or len(str(precision)) > 3:
        return "unknown", "invalid_formula_precision"
    places = int(precision)

    if op == "gross_margin_pct":
        rev, cogs, claimed = _dec(formula.get("revenue")), _dec(formula.get("cogs")), _dec(formula.get("claimed_result"))
        if rev is None or cogs is None or rev == 0 or claimed is None:
            return "unknown", "missing_margin_inputs"
        actual = round_fraction((Fraction(rev) - Fraction(cogs)) * 100 / Fraction(rev), places)
        return ("pass", "ok") if actual == claimed else ("fail", f"gross_margin_pct:{actual}!={claimed}")

    if op == "budget_variance_pct":
        actual_val, budget, claimed = _dec(formula.get("actual")), _dec(formula.get("budget")), _dec(formula.get("claimed_result"))
        if actual_val is None or budget is None or budget == 0 or claimed is None:
            return "unknown", "missing_variance_inputs"
        calc = round_fraction((Fraction(actual_val) - Fraction(budget)) * 100 / Fraction(budget), places)
        return ("pass", "ok") if calc == claimed else ("fail", f"budget_variance_pct:{calc}!={claimed}")

    if op == "ratio_pct":
        num, den, claimed = _dec(formula.get("numerator")), _dec(formula.get("denominator")), _dec(formula.get("claimed_result"))
        if num is None or den is None or den == 0 or claimed is None:
            return "unknown", "missing_ratio_inputs"
        calc = round_fraction(Fraction(num) * 100 / Fraction(den), places)
        return ("pass", "ok") if calc == claimed else ("fail", f"ratio_pct:{calc}!={claimed}")

    return "unknown", f"unsupported_formula:{op}"


def verify_finding_against_sources(
    finding: dict[str, Any],
    *,
    cited_row_dicts: list[dict[str, Any]],
    cited_cell_sets: list[set[str]],
    all_citations_located: bool,
) -> dict[str, Any]:
    """Deterministically re-evaluate a finding's `evidence_verification` against actual cited rows."""
    ev = finding["evidence_verification"]
    reasons: list[str] = []

    # 1. Source dimension
    if not all_citations_located or (not cited_row_dicts and not cited_cell_sets):
        source_status = "unknown"
        reasons.append("source:unlocated_or_missing_citations")
    else:
        grounded_nums: set[Decimal] = set()
        for rdict in cited_row_dicts:
            grounded_nums |= _row_decimal_set(rdict, None)
        for cset in cited_cell_sets:
            grounded_nums |= _row_decimal_set({}, cset)
        formula_inputs = _formula_input_decimals(ev.get("formula") or {})
        if formula_inputs and any(val not in grounded_nums for val in formula_inputs):
            source_status = "fail"
            reasons.append("source:formula_inputs_not_found_in_cited_rows")
        else:
            source_status = "pass"

    # 2. Period dimension
    claimed_period = str(ev.get("period") or "").strip()
    if not claimed_period:
        period_status = "not_applicable"
    elif claimed_period.lower() in {"unknown", "unknown_period"}:
        period_status = "unknown"
        reasons.append("period:unknown_claimed_period")
    elif not cited_row_dicts:
        period_status = "unknown"
        reasons.append("period:no_structured_source_rows")
    else:
        p_outcomes: list[str] = []
        for r in cited_row_dicts:
            actual_p = ""
            for k in ("period", "posting_date", "invoice_date", "payment_date", "date"):
                if str(r.get(k) or "").strip():
                    actual_p = str(r[k]).strip()
                    break
            p_outcomes.append(_period_matches(claimed_period, actual_p))
        if "fail" in p_outcomes:
            period_status = "fail"
            reasons.append("period:source_row_period_mismatch")
        elif "unknown" in p_outcomes:
            period_status = "unknown"
            reasons.append("period:missing_source_period")
        else:
            period_status = "pass"

    # 3. Units dimension (currency, entity, tax_basis)
    units_status = "pass"
    ev_cur = str(ev.get("currency") or finding.get("currency") or "").strip().upper()
    ev_entity = str(ev.get("entity") or "").strip()
    ev_tax = str(ev.get("tax_basis") or "").strip()
    acc_rule = ev.get("accounting_rule") or {}

    if ev_tax == "gross_vs_net_mismatch":
        units_status = "fail"
        reasons.append("units:gross_vs_net_mismatch")
    elif cited_row_dicts:
        row_curs = {str(r[k]).strip().upper() for r in cited_row_dicts for k in ("currency", "currency_code")
                    if str(r.get(k) or "").strip()}
        if acc_rule.get("kind") == "group_consolidation" and len(row_curs) > 1 and not acc_rule.get("fx_rate_supplied", False):
            units_status = "unknown"
            reasons.append("units:missing_fx_rate_for_multi_currency")
        elif len(row_curs) > 1 or (ev_cur and ev_cur != "PCT" and row_curs and ev_cur not in row_curs):
            units_status = "fail"
            reasons.append(f"units:currency_mismatch:{sorted(row_curs)}!={ev_cur}")

        if units_status == "pass" and ev_entity and ev_entity.lower() != "group":
            row_ents = {str(r.get("entity") or r.get("company_name") or r.get("entity_id") or r.get("company_id") or "").strip()
                        for r in cited_row_dicts}
            row_ents.discard("")
            if row_ents and any(ent.casefold() != ev_entity.casefold() for ent in row_ents):
                units_status = "fail"
                reasons.append(f"units:entity_mismatch:{sorted(row_ents)}!={ev_entity}")

        if units_status == "pass" and ev_tax and ev_tax not in {"mixed", "net_of_tax"}:
            row_taxes = {str(r.get("tax_basis") or "").strip() for r in cited_row_dicts if str(r.get("tax_basis") or "").strip()}
            if row_taxes and any(tb.casefold() != ev_tax.casefold() for tb in row_taxes):
                units_status = "fail"
                reasons.append(f"units:tax_basis_mismatch:{sorted(row_taxes)}!={ev_tax}")

    # 4. Accounting dimension
    accounting_status = "pass"
    claim_jur = str(ev.get("jurisdiction") or "").strip().upper()
    rule_jur = str(acc_rule.get("jurisdiction") or "").strip().upper()
    if claim_jur and rule_jur and claim_jur != rule_jur:
        accounting_status = "fail"
        reasons.append(f"accounting:jurisdiction_rule_mismatch:{rule_jur}!={claim_jur}")
    elif acc_rule.get("policy_verified") is False:
        accounting_status = "unknown"
        reasons.append("accounting:unverified_policy")
    elif acc_rule.get("claimed_sign") == "positive_charge" and cited_row_dicts:
        for r in cited_row_dicts:
            amt = _dec(r.get("gross_amount") or r.get("amount"))
            if str(r.get("record_type") or "").strip().lower() == "credit_note" or (amt is not None and amt < 0):
                accounting_status = "fail"
                reasons.append("accounting:credit_note_or_negative_signed_as_charge")
                break

    # 5. Formula dimension
    formula_status, formula_msg = _check_formula_dim(ev.get("formula"))
    if formula_status in {"fail", "unknown"}:
        reasons.append(f"formula:{formula_msg}")

    computed_checks = {
        "period": period_status,
        "source": source_status,
        "units": units_status,
        "accounting": accounting_status,
        "formula": formula_status,
    }
    computed_verdict = compute_verdict(computed_checks)
    return {
        "checks": computed_checks,
        "verdict": computed_verdict,
        "reasons": reasons,
        "matches_recorded": (computed_checks == ev["checks"] and computed_verdict == ev["verdict"]),
    }
