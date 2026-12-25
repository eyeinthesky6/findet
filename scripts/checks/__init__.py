"""Deterministic financial verification checks for FinDet."""

# Shared with the scheduler so it can fingerprint inputs without loading the forecast engine.
CASH_TIMING_REVISION = 3

# Evidence vocabulary used by case intake and storage even when a specialist is unavailable.
CONTROL_GAP_TYPES = frozenset({
    "control_never_existed",
    "policy_not_followed",
    "no_independent_evidence_of_operation",
    "evidence_incomplete",
    "compensating_control_recorded",
})

CREDIT_SOURCE_TYPES = {
    "supplier_credit_note": {"independent_operational"},
    "supplier_credit_invoice": {"independent_operational", "internal_accounting"},
    "supplier_credit_offset": {"independent_operational"},
    "supplier_credit_bank": {"independent_financial"},
}
