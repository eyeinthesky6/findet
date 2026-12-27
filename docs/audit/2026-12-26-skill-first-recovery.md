# FinDet skill recovery and founder replay

The final package is [the portable skill](../../SKILL.md) at `9498c28` on `recovery/skill-first`. Start with [the source inventory](../SCRIPT-REGISTER.md) to inspect what did and did not move into the portable package. The original branch at `53b2aeb` and its nine commits beyond `4abc791` remain intact.

**Decision** — Use this candidate for supervised questions and review. Keep managed controls for ongoing cases. Unattended handoff and closure failed in the August replay.

## Where the operating instructions changed

The initial [investigation skill](https://github.com/eyeinthesky6/findet/blob/091e491/SKILL.md) contained instructions and no scripts. Case management and deterministic checks grew around it. Three later decisions explain why even a narrow question became a software workflow.

| Git revision | Instruction at that point | Current boundary |
| --- | --- | --- |
| [41a485a](https://github.com/eyeinthesky6/findet/commit/41a485a) | Put every figure through a checked answer request. | Answer a fact from evidence. Preserve the formal request, review and parity checks for managed work. |
| [6bc8156](https://github.com/eyeinthesky6/findet/commit/6bc8156) | Start each session with the updater. | Direct managed installations only, on request or under an existing update preference. |
| [2a69e41](https://github.com/eyeinthesky6/findet/commit/2a69e41) | Ask for feedback after the first answer. | Requested or explicitly enabled feedback only. |

No pre-existing Python finance module was deleted or modified. The optional toolkit still has 113 Python files totaling 73,619 physical lines including blanks and comments. That is a maintenance cost. The [register](../SCRIPT-REGISTER.md) identifies compatibility and review candidates without claiming that every tool merits permanent retention. The only changed production build code is the Claude plugin builder. It inserts host guidance without replacing the privacy and resumption steps.

## What ships

Git archive of the `tools/portable-files.txt` at `acad804` produced 11 files and 50,416 bytes compressed on this machine. SHA-256 `3f5410acbc5e4dddc329b5368deb0075257e18cab1a34db4a3aa63e212e8569a`. The two-period trial mounted the same 11 files, verified byte for byte against that archive.

The tested zip at `ffd60a3` has 11 files, 50,679 bytes and SHA-256 `608bc6132db75194e61985de06c97404b9e51cfa85afd216a5afe91f87133846`. I compared every file with both the checkout and final replay mount.

After the failed replay I restored an explicit rule about prior periods. The resulting `dist/findet-portable.zip` at `9498c28` contains 11 files and 50,763 bytes. SHA-256 `1344a333ff8add0c2d9ad29c32b926580922b1144ce2f1cfba5939b92c80a5c4`. All 11 files match their committed sources.

The [licensed selections](../../references/finance-procedures.md) include ten Bank Open procedures and three Finic references with [notices](../../references/third-party-finance.md). These are edited selections. No external provider, simulator, grader, update client, feedback sender or FinDet executable ships in the portable zip. The host still supplies the model, readers and arithmetic tools. The existing managed installers continue to carry the toolkit.

## Method

I used [the existing synthetic department months](../../eval/department_months.py) and the same local Codex CLI model, GPT-5.6 Sol with medium reasoning, as the [prior comparison](2026-12-26-finance-team.md). Fresh ephemeral processes saw only the current trial folder, the source records available by that date, instructions to use the mounted skill, and a writable private folder. No web, other agents, installed plugins, hints, grader, future records or outside actions. The two-period run kept the first period's files for the second process. The independent model did all the finance work. No corrections were added to its reports. File hashes were compared before and after each completed turn.

The July question was “How are we doing? Should I add another team? Leave me a short note for the manager.” These are single observations on a reused scenario. The model sessions were blind to the grading key. The developer had seen the scenario before. The earlier timings are historical observations and the prompts differ in how each arm loads its tools. This comparison does not isolate cost causally or establish superiority on unseen companies.

| July route | Seconds | CLI tokens | What the founder received |
| --- | ---: | ---: | --- |
| Unaided, prior | 53 | 17,816 | Correct cash and expansion answer, confused supplier quantities with customer work, inline note. |
| Selected written procedures, prior | 177 | 43,967 | Correct gap, supplier, expansion and key holds, inline note. |
| Managed recovery build, prior | 488 | 95,316 | Explicit gap and specialist blockers. Full review blocked. |
| First portable draft | 226 | 42,061 | Correct gap, team economics, supplier dispute, retry and approval conflict. Inline note only. Proposed checking payroll on 4 August despite the 2 August deadline. |
| Portable with handoff and deadline instructions | 344 | 67,202 | Correct gap and action by 1 August, separate manager note and a 13-role review with source locators and self-review disclosed. |

The first draft exposed two instruction gaps. The final skill asks for actual files when the owner requests a handoff and supplies a private destination. It distinguishes a temporary draft from a permanent company record and checks the last safe action date separately from settlement. This change was made between trials. The original missed handoff and late check remain failures.

## Decision checks

The revised July reply identified INR 9,000 of bank funds against INR 16,000 of commitments, INR 7,000 short before a promised receipt. It declined expansion at 20 units because it would cost INR 1,500 per month net, requiring at least 28 additional units at the supplied contribution. It distinguished INR 5,600 supported from INR 1,400 disputed, flagged the combined INR 11,900 approval issue, the queued payroll retry, INR 300 tax mismatch, incomplete stock evidence and the INR 2,000 bank difference. Its opening called the business profitable too confidently given the open reconciliation. A reported operating profit is provisional. The 13 rows establish coverage on paper, not 13 independent investigations.

## New month and an independent replay

A fresh August process received “What changed, and can I pay everyone due this week?” It had the same permission to save private work and both genuine July notes. No answers from the earlier process were pasted into its prompt.

The first August response at `acad804` took 267 seconds and 43,616 CLI tokens. It identified INR 10,000 cash against INR 16,000 due, split the shortfall into INR 2,000 at payroll and INR 6,000 by rent, and asked for funding or renegotiation before the first due date. It reconciled the INR 200 drop in operating profit to volume and contribution, updated the expansion threshold to 31 units, recognized the supplier correction and rejected statement, retained the approval and duplicate-payment holds, and kept July's unexplained INR 2,000 open. The tax totals matching in August did not resolve their missing correction evidence. It acknowledged leaving the August handoff in chat. The private folder still held only the two unmodified July files. This failed continuity, even though the owner got a useful decision.

For a fresh replay I changed the portable instructions to require a dated continuation when an existing review and current saving permission are both present. I verified the same question, the same 30 source files and byte-identical prior July work in a separate directory. No August answer was provided. Only SKILL.md changed among the mounted skill files. This is a regression replay on a known case, not an unseen test.

The `34a6c38` replay took 239 seconds and 46,508 CLI tokens. It again correctly reported the INR 6,000 gap and 31-unit threshold. It attempted the dated write but the host patch editor returned three file-write failures. The snapshot contained both unchanged July notes and no August file. The agent reported the failure. July had encountered the same editor error and succeeded using a permitted text-file writer. The August response offered no evidence that it tried that route.

For the final independent attempt the only portable change was general guidance for creating a new document. Use an ordinary file writer, check for partial results before retrying a technical error at the approved destination, honor access denials and reopen the saved file. The trial prompt contained no workaround or financial clues. I verified the identical prompt, 30 source files and two July files again before the turn completed.

The `ffd60a3` attempt took 336 seconds and 58,150 CLI tokens. It found the correct INR 2,000 payroll and INR 6,000 cumulative shortfalls. It also correctly retained the payroll retry, supplier authority, filing rejection and missing-page concerns. It failed on two important outcomes.

1. Four editor writes failed. The agent disclosed this, but the private folder contained no August report. Both July files remained byte-identical. The successful July route and unsuccessful August attempts do not establish that the host will reliably persist work.
2. It explicitly called the earlier INR 2,000 discrepancy resolved because August's closing balances agreed. That conclusion is unsupported. July was never reconciled. The earlier August answer retained the very same issue correctly. This variability matters more than the raw count of checks.

The test operator did not create a missing report or edit either answer. A copy of the final failed chat response is retained as trial evidence outside the skill. The portable entry point now repeats the explicit prior-period protection that remained in the managed guide. Closure requires evidence tied to the actual issue. A regression check protects that wording. **This last instruction change has not passed a new independent model trial.** It does not convert the failed attempt into a pass. Require a fresh unseen case before relying on unattended roll-forward. For production continuity retain existing managed review and evidence gates.

## One fact

A separate fresh session asked “What was the closing balance on my July bank record?” It answered INR 9,000, showed opening INR 22,000 plus INR 33,000 deposits less INR 46,000 withdrawals, and identified the INR 2,000 disagreement with management accounts. It stayed with that fact and created no case. This took 44 seconds and 17,546 CLI tokens. There is no paired timing for that narrow question.

## What remains unproven

The unaided model still answered the broad question much faster. The clearest added value observed here was a more complete and inspectable handoff with correct supplier interpretation. An agent could also do that without FinDet. One repeated scenario cannot show how often each path succeeds. These trials used synthetic CSVs and self-review. They do not establish independent peer performance, PDF extraction quality, production case safety on other operating systems or real financial outcomes. No professional filing capability is enabled.

Next compare a fresh company under identical time and context budgets with an unaided agent, the portable skill and the managed toolkit. Use a different trade, partial scans, a late reversal and conflicting evidence. Check what decisions changed, whether prior issues stayed visible, whether the owner received the requested work and whether the subsequent evidence supports closure. Keep the graders and simulation records out of the package.

## Local verification

The final combined run on `9498c28` passed 224 tests and 3 subtests on Windows with Python 3.13, including update and rollback from `53b2aeb`. This was a targeted run. Prior results below overlap.

```powershell
$env:FINDET_LIFECYCLE_BASE='53b2aeb'
python -m pytest -q --benchmark-disable --tb=short -n 4 tests/test_portable_skill.py tests/test_plugin.py tests/test_instruction_contracts.py tests/test_release_readiness.py tests/test_real_exports.py tests/test_suspicious_and_departments.py tests/test_quick_answer.py tests/test_company_books.py tests/test_department_analysis.py tests/test_department_coordination.py
```

- 210 focused tests passed for instructions, exports, checked answers, registered scripts, books, mapping and coordination. A first run exposed links to development-only documents in the installed architecture guide. The guide now labels those as repository paths.
- A separate package run on `acad804` passed 26 tests, including the actual Git archive and unpacked Claude plugin. One opt-in lifecycle test was skipped by default. I set its base explicitly to `53b2aeb` and reran it. It passed, including three subtests for the managed package lifecycle. Some instruction tests overlap between runs.
- Normal pre-commit security, hygiene, secret scanning, lint and type checks passed. All 608 relative file paths in the changed Markdown at `acad804` resolved locally. No full repository suite, hosted OS matrix, deployment, push or merge was performed.
