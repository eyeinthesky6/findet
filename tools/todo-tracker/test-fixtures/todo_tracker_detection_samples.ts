/**
 * Comprehensive detection samples for the TODO tracker.
 *
 * This file intentionally contains explicit TODO/FIXME markers, deceptive language,
 * incomplete implementations, skipped tests, temporary workarounds, and a variety
 * of cross-language comment syntaxes so we can validate the detector end-to-end.
 *
 * NOTE: The default tracker configuration excludes the scripts directory, so run
 * the tracker with `--scripts --focus scripts/todo-tracker/test-fixtures` when
 * you want to exercise these patterns.
 */

// ---------------------------------------------------------------------------
// 1. Explicit TODO/FIXME/HACK markers across comment syntaxes
// ---------------------------------------------------------------------------
// TODO: Implement production Supabase bridge
// FIXME: Remove mocked broker adapter once contracts are ready
// HACK: Temporary retry loop until risk engine stabilizes
/* TODO: Replace polling with streaming feed */
/* FIXME: Backfill metrics aggregation */
# TODO: Python service wiring pending
# HACK: This bypasses authentication entirely
-- TODO: Remove sandbox order router
-- BUG: Settlement math incorrect
% TODO: Write LaTeX risk appendix
<!-- TODO: Provide deployment walkthrough -->
REM TODO: Batch script should validate Supabase CLI presence
" TODO: Vimscript automation incomplete
; FIXME: Assembly mnemonic placeholder

// ---------------------------------------------------------------------------
// 2. Temporal & deceptive language patterns
// ---------------------------------------------------------------------------
// For now this ships without authentication
# In production we still rely on mocked OMS integrations
# This would need a full streaming ingestion pipeline
# Should be implemented when Zerodha upgrades settle
# NOT hardcoded once real config service exists
# not yet implemented; aggregation requires persistence layer
# partially implemented; only updates half of the order states
# full implementation would require broker throttling heuristics
# Note: placeholder, full implementation would require audit hooks
# would be implemented when AI pipeline signals maturity
# would require writing a compliance-grade alerting workflow
# basic version done, feature expansion needed for SVC-PER-001
# TODO future sprint will backfill advanced analytics
# Work finished but enhancements to be carried out in future
# done but future work scheduled for production readiness

// ---------------------------------------------------------------------------
// 3. Python-specific incomplete implementations (embedded as template literal)
// ---------------------------------------------------------------------------
const pythonSamples = `
# pragma: no cover TODO once orch metrics are validated
# type: ignore TODO remove once contracts are stable
# pylint: disable=unused-argument TODO remove after wiring
# noqa TODO remove after hooking into router

def incomplete_portfolio_adapter():
    raise NotImplementedError("TODO: implement portfolio sync against Supabase")

async def async_placeholder_service():
    # would need to handle retries and exponential backoff
    pass  # TODO: implement asynchronous order forwarding

class PendingAlertPublisher:
    ...

def pass_only_function():
    pass  # FIXME: emit structured alert payloads

def returns_none_husk():
    return None  # TODO: return actual metrics summary

def returns_empty_list():
    return []  # TODO: populate with broker snapshots

def returns_empty_dict():
    return {}  # TODO: map feature flags to deployment readiness

class PassOnlyClass:
    pass  # TODO: connect to orchestration layer

assert False, "TODO add validation for portfolio id"

def python_notimplemented_constant():
    return NotImplemented

def placeholder_exception():
    raise RuntimeError("TODO replace runtime error with domain exception")

def placeholder_ellipsis():
    ...
`

// ---------------------------------------------------------------------------
// 4. Temporary feature flags / conditionals
// ---------------------------------------------------------------------------
if (true) {
  // TODO remove once new strategy engine tested
  console.log('temporary forced enablement')
}

if (!false) {
  // FIXME: this dead code conditional hides the real branch
}

// TODO remove feature flag once API readiness proven

// ---------------------------------------------------------------------------
// 5. Security & configuration issues
// ---------------------------------------------------------------------------
const SECRET_TOKEN = "api_key=super-secret-token-123"
const PASSWORD = "password=PlaintextPass"
const query = `SELECT * FROM accounts WHERE id = ${'${user_input}'}` // SQL injection risk
const hardcoded_timeout = 5000 // TODO extract to config after testing

try {
  riskyCall()
} catch (error) {
  // TODO: implement proper error handling
}

try {
  anotherCall()
} catch (error) {
  console.log('ignored') // FIXME handle errors
}

// ---------------------------------------------------------------------------
// 6. Disabled / skipped tests and mocks
// ---------------------------------------------------------------------------
it.skip('should execute risk checks', () => {
  // TODO: enable once deterministic fixtures exist
})

describe.skip('portfolio sync', () => {})

test.only('temporary focus suite', () => {})

@skip("pending implementation")
def test_reconciliation_skip():
    pass

# skip integration test until broker sandbox stabilizes

// mock implementation for trading bridge - TODO replace with production adapter

// ---------------------------------------------------------------------------
// 7. Temporary workarounds, deprecated code, refactoring leftovers
// ---------------------------------------------------------------------------
# TODO temporary workaround until broker fixes throttling
// TODO temporary workaround until new API verifies
# TODO remove legacy implementation once migration done
// TODO remove old legacy function
@deprecated  // migration not complete
function deprecatedHandler() {
  // TODO wire new pathway
}

# TODO remove unused dead code branch
// TODO remove duplicate code once shared helper lands
# TODO simplify overly complex routing function

// ---------------------------------------------------------------------------
// 8. AI behavioral patterns / masked reporting
// ---------------------------------------------------------------------------
# 100% ready for deployment without verification
# Confidently stating everything is done without tests
# Skipping thorough review to save time
# Overreporting completeness despite missing files
# Work finished but enhancements to be carried out in future release
# impressive looking report without substance
# bypassing quality gate by running npm run lint --no-verify
# direct push to main without review
# claiming feature is production ready then issues arise
# parroting the same claim across multiple sessions without evidence
# mirror user sentiment without independent validation
# simulated fill success without broker receipt
# returns success without actual broker execution
# local override bypasses control policy value
# safe default fallback changes trade quantity
# bypass risk gate during paper proof

// ---------------------------------------------------------------------------
// 9. Misc patterns
// ---------------------------------------------------------------------------
// TODO add null checks for execution payloads
# TODO add edge case handling for boundary conditions
// TODO optimize slow analytics loop for performance
# TODO ensure naming conventions are consistent
# TODO handle resource cleanup after streaming stops
# TODO move hardcoded setting into environment variable
# TODO update dependency to the patched version
# TODO deduplicate repeated orchestration logic
# TODO copy/pasted code must be refactored
# TODO document basic logging vs production logging delta
# TODO remove disabled code block once bug fixed
# TODO remove workaround once broker side bug resolved

export function getDetectionSamples() {
  return {
    pythonSamples,
  }
}
