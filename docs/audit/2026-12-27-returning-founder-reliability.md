# Reliability checks for returning founders, 27 December 2026

The isolated trial now runs `1.6.2-rc.4` from `ffd0cb7`. The installed copy was checked against archive SHA-256 `91262c285e1616461bf1b53fd944ce37e849fbe1ec0b3445ff2fe9cf2b203410`. Use the [same founder guide](../FOUNDER-TRIAL.md). Keep financial decisions under human review.

## What failed and what changed

- **Returning to a busy company.** An older blocked item was absent from a preview of the most recent five task states. The regression test failed on the original implementation. The existing [history lookup](../../scripts/workspace_memory.py) now prioritizes unfinished tasks, preserves recency within each group and reports the count omitted. The [skill](../../references/continuity.md#dated-notes) directs the agent to the original work if anything is missing. A task marked done is never sufficient evidence of payment.
- **Losing a disputed fact in a short answer.** The skill now asks for both accounts, the missing evidence, the affected reference and the balance after corrections. A dispute can pause collection. Closure requires payment or a supported adjustment.
- **A read-only session hanging on a save.** The intermediate candidate gave an answer but attempted a write. The final skill explicitly skips writes when the host is read-only and returns a portable summary. A prompt alone cannot enforce host permissions.
- **Losing confirmation after publication.** A new [regression test](../../tests/test_workspace_memory.py) injects a readback error after publication. A fresh process recovers the saved note and refuses a stale retry. Earlier tests also cover interruption before publication, altered notes, missing revisions, stale writers and the wrong company. Existing records require no conversion.

## Comparison on unseen records

Six independent synthetic sessions compared the previous installed copy (`c937860`, rc.2) and the intermediate change (`4bfd9de`, rc.3). Each received its own copy of the package, the dated question and current records, plus its own previous work or the same prepared April history. The second Bloom session was deliberately read-only. The key was written before the runs. The same local Codex configuration used gpt-5.6-sol, medium reasoning, no web search, delegation, apps or conversation memory. Several sessions also read the general host writing guide. These are process-level trials on a shared machine. No real company records, keys or participant corrections were supplied to the agents.

| Question | Previous package | Intermediate package |
| --- | --- | --- |
| Bloom Sets, March. Can I cancel the booking? | Found the £250 loss and £1,400 overdue on BS14. Mentioned the customer's acceptance claim but omitted Sales' contrary account in the reply. | Found both amounts, explicitly contrasted draft versus accepted and requested verification before cancellation. Both packages saved a numbered note. |
| Bloom Sets, April. Are we square? | Closed the released booking, kept £350 outstanding and disclosed the failed save. No source filenames in the handoff. | Correctly explained why the 8 April reconciliation could not clear a 9 April reversal. Gave file names and balance. Left ambiguity about the effect of a dispute and attempted a blocked write. |
| Brass Kiln. What is still open? | Recovered the disputed ₹18,600 VK27 refund from earlier records. | Recovered VK27 despite seven more recent completed tasks. The agent corrected its own initial claim that the date proved payment, preserving both versions. Both agents inspected original work. No evidence of a unique accuracy advantage. |

The rc.3 April process produced a final answer, then failed to exit. The harness terminated it at 600 seconds. Its previous note remained unchanged. Count this as an operational failure even though the balance was right. The other five comparison processes exited successfully. The frozen trial logs, record hashes and saved note chains were checked independently. The host stall's underlying cause remains unconfirmed.

## Fresh checks of the installed version

Two separate, explicitly read-only sessions were run after the instruction change. Both finished with no write attempts, no changes to the skill or inputs and no fabricated save. The answers took 47 and 49 seconds.

- **Onyx Media.** Kept £300 open on OM51 after a reversal despite a resolved customer ticket. The handoff preserved source names, original and net cash, dispute, remaining amount and proof needed.
- **Tamar Pottery.** Identified the ₹6,000 incremental loss and both sides of T88's acceptance conflict. Advised pausing for terms. The source was in the answer but outside the copyable block. An unsolicited sentence about closing the company was irrelevant. The economic comparison still needs confirmation of actual exit rights.
- **Slate Works, writable return.** The lookup showed one omitted task. The agent read the source history, recovered the omitted £940 disputed refund, matched the £200 receipt to Y4 and kept Y1, Y2, Y3 and Y5 open for £800 total. It kept these figures separate. A direct editor attempt in the private folder failed. The agent then saved a verified numbered note without altering the earlier file. The run took 62 seconds. The reply could have made clearer that opening amounts came from earlier work and still needed original invoice support. The saved note included the source and next verification.

## Verification and boundaries

- 33 focused tests passed, including package parity, prior work, stale writers, interruption, readback, instructions and point-in-time checks. The full test suite was outside this run.
- For each of rc.3 and rc.4, three rounds of four writers used the same revision. Each package accepted one write per round, rejected nine stale or competing writes and preserved every prior revision.
- A temporary sandboxed installer rehearsal timed out before the old installation completed. A separate local rehearsal with closed standard input passed installation of rc.2, upgrade to rc.4 and rollback to rc.2. The synthetic private file was unchanged. This does not establish why the first rehearsal timed out.
- The isolated trial was upgraded after verifying the old installation. Updates are off. The installer saved the previous skill for rollback. All 224 files in the trial and 224 in the rollback snapshot matched the respective archives, accounting for the disabled entry point in the snapshot. The local self-audit reported zero findings. It cannot attest host access or publisher identity.
- The installed version reopened copies of both Brass histories, identified the same outstanding issue, and rejected an attempt to append after a deliberate edit to each disposable history. No live company data was used. No repairs to agent work were made.
- No broader accuracy or speed claim follows from these small examples. The replies need human review, particularly when a missing source, dispute or cancellation term changes the action. Compare the saved note with the actual supporting documents. The skill cannot force a model to follow every instruction or guarantee a host process exits.
