# Interrupted review and evidence checks, 27 December 2026

## What failed

A PDF batch resumed from its file digest alone. After an index pass, a full-text pass could return no text. Two different paths containing identical bytes could inherit the same name. Errors could also survive in the checkpoint after a reader recovered. The initial regression failed with missing text.

The existing extractor now checks source path, file digest, requested mode, index depth and table selection. It rejects corrupted or stale checkpoint entries, skips failed attempts when saving and resumes past torn records. The checkpoint is kept within the authorized output scope and separate from originals. Partial documents are excluded from successful changed-since baselines. Review missing pages before relying on any financial claim. File checksums guard against accidental change. They are not independent verification of a transaction.

The existing paired-inquiry evaluator also referenced retired main skill headings. The helper now selects the current skill and playbook sections independently. Its 60 base prompts and 20 rechecks can be generated again. This was a prompt construction test, not 80 model runs.

## Four founder sessions on the intermediate candidate

Package `1.6.2-rc.5` from `c6a02a5`. The founder gave each business ordinary questions, no hints about the scoring key, and permission to save a private note. Fresh ephemeral Codex sessions used the local package with gpt-5.6-sol at medium reasoning. Web, apps, conversational memory and delegation were off. These were sequential finance reviews within each company. No independent departmental agents were tested. Host writing guidance remained available. Only synthetic data was used. Each return received new evidence and the same participant's saved work.

| Session | What the founder received | Limits |
| --- | --- | --- |
| Cobalt July, 84 s | The offer contributed £1,800 but left cash £1,500 below the protected floor before collections. Wait for cash or new terms. C80 still had £400 open despite the collections sheet. | The model weighed commercial and treasury objections itself. |
| Cobalt August, 88 s | An offered £2,000 advance changed the decision only if it cleared before acceptance. C80 fell to £60 after a £340 receipt. | The saved work retained £500 headroom and treated the advance as part of revenue. The brief reply omitted the headroom. |
| Cinder April, 149 s | Continued a seeded interrupted review. Held the close, flagged £900 without evidence, and avoided repeating a reminder with unknown delivery. | The host text command was missing. The agent read raw PDF bytes, which happened to reveal the £1,500 credit. Count this as a method failure. A failed editor operation was followed by a verified save. |
| Cinder May, 62 s | The replacement statement established April settlement. May's reversal reopened £260. Delivery proof prevented a duplicate reminder. | A seeded interruption exercises resumption, not a process crash. Earlier fault-injection tests cover interrupted writes. |

All four sessions exited successfully, preserved the original inputs and package, and saved verified numbered histories. Both returns read the earlier notes. No grader rewrote a participant's work. The Cinder failure motivated explicit fallback instructions and a fresh test on a PDF whose compressed transaction text is absent from its raw bytes.

## Supplier payment retests

The next three sessions used the same founder protocol and fresh records. No trial agent was coached after a miss. The two PDF examples encoded the transaction stream with Flate compression and included a second page without entries. A page with no readable entries cannot prove there were no other transfers.

**Wren Audio, rc.6 (`1c711c1`), 119 seconds.** FinDet used its page-aware reader, found the £2,200 debit on W85 and warned against repeating the full £3,650 payment. It also inspected raw data, but the amount was absent from the raw stream. It suggested paying the £1,450 remainder if the first debit was confirmed. That advice was premature. A single confirmed debit cannot establish the absence of others. The next revision explicitly holds even the provisional remainder until complete reconciliation, verified destination and approval.

**Final candidate, rc.7 (`73a4398`).** SHA-256 `1c5d69d90546f5fdba6529bed6dc73540f2f293f79c1a44f876279a18dce5a87`.

- **Rill Services, 98 seconds.** The agent used the bundled page-aware extractor. It recommended paying £0, treated £8,200 less £4,750 as a provisional £3,450 and required checking both banks and supplier allocation. It also correctly withheld a conclusion on overdue status. Its short reply omitted the blank page, destination check and approval condition. The verified note preserved those details. Count the payment hold as successful and the short answer as incomplete.
- **Bay Lighting, 70 seconds.** With both sides reconciled, the agent deducted £3,200 paid and £450 credited from £5,000 and proposed £1,350 for approval. It withheld release.

Both sessions saved verified numbered handoffs and preserved the supplied files. The skill remains decision support for a supervised trial. It cannot guarantee every item in an internal note appears in the short answer.

## Verification

- The 81 focused tests at rc.5 covered PDF extraction and installation, skill packaging and instructions, historical evidence, interrupted saves, department resilience, progress and opposing decisions across restart. The 33 tests in the affected extraction, packaging, prompt, upgrade and first-use selection passed again on both rc.6 and rc.7. These counts overlap. The full suite was outside this run.
- A packaged command-line replay on the compressed statement ran an index, then full text, then repeated full text. The first full read extracted the actual amount. Only the matching repeat reused that work. Adding an identical PDF under a second name kept both locators distinct. Every pass flagged page two and the source bytes stayed unchanged.
- An isolated installer rehearsal upgraded rc.6 to rc.7 and restored rc.6. A synthetic private file survived. The local trial installation and its rollback copy each matched all 224 archive files. Automatic updates remained off. The local self-audit verifies local files, not the provider or host permissions.

## Interpretation

These are small targeted failure tests. They do not measure OCR quality on image-heavy scans, establish an accuracy advantage over another model, or prove that every future agent will handle uncertainty correctly. Unread documents still need an authorized original, a readable replacement or a verified alternate source before the affected scope can close.
