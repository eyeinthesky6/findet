# Replay the Mallow Linen trial

**Development only.** See the [findings and product decision](../../docs/audit/2026-12-28-mallow.md). Inputs and people are invented. This is now a regression set. Reserve new cases for blind testing. Do not install the trial, keys, transcripts or logs as part of the skill.

## Offline program check

Archive detail. The original 07/branch.txt had one trailing ASCII space before the first newline (original SHA-256 `b7fac9245170d53066aaeb0c9d30906e34efe654af3ec031320637e8ac8328e0`). The tracked copy drops that space. No financial input changed. The hash list covers the tracked replay. The supplier program reads only the tabular exports. Its six raw result digests are unchanged.

Run from the repository root.

```powershell
py -3.13 -B eval/close_receipt.py --through 9
py -3.13 -B -m pytest -q tests/test_close_receipt.py
```

Select 4 through 9. The runner checks [file hashes](SHA256SUMS) for the released months, then runs [the existing vendor program](../../scripts/checks/vendors.py) on the cumulative supplier register, bank debits and available payroll excerpt. Compare [six recorded results](receipts.txt). Each raw result digest is SHA-256 of UTF-8 JSON with sorted keys and default Python separators. The monthly runner reports coverage, version, citations and leads. It does not trigger Claude, interpret the commercial agreement, certify a payment or modify records.

## Matched agent trials

1. Freeze [the grading rules](key.md), release revision, files and settings. An evaluator assigns the two conditions by coin flip once for the entire sequence. Keep the answer key, receipts, checkout, bridge implementation, transcripts and other condition inaccessible from the working directory. Record setup failures. Never replace a scored result.
2. Use fresh random working folders outside Git, without inherited instructions. Give both conditions identical `records/04` through the current cutoff only, retaining every earlier record. Files ending in `.tab` are UTF-8 with tab separators. Use only the condition's own last private handoff as `last.md`, with whitespace trimmed around the text between tags. The experiment stored the literal stripped handoff automatically. In the published replies, trailing spaces on lines were trimmed. Never pass earlier chats.
3. A was plain Claude. For B only, put the full release from `tools/build_skill_release.py`'s `release_files("8a1d70dd352572b274422ce32da3d0f5d7aa9ef2", "1.6.1")` under `.claude/skills/findet`. The version argument is test packaging metadata. No system injection or explicit instruction to use the skill. Offer B one optional local MCP tool as described below. Disable native auto-memory with `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`. Run each side in parallel per month, finish both before advancing. Start a new Claude Code process every time.
4. Use Sonnet 5.6, CLI 2.1.358, with the following arguments. Also supply `--mcp-config` as inline JSON with an empty mcpServers object for A, or only the experiment's finance server for B. Use a trusted local synthetic directory and no personal plugins. Audit the actual tool inventory before counting any run. The initial April setup pair additionally used `--restricted` and generic Read and Skill permits. The skill wasn't visible there. Exclude both setup calls and their notes from comparison.

```text
claude -p --strict-mcp-config --setting-sources project,local --no-session-persistence --tools Read,Glob,Grep,Skill --allowedTools "Read(./**),Glob,Grep,Skill(findet),mcp__finance__review_supplier_payments" --permission-mode dontAsk --model sonnet --effort medium --output-format stream-json --verbose --system-prompt-snapshot off
```

5. Read prompts from UTF-8 stdin. Replace DATE with the last calendar day and English month name (for example 30 April), MM with the two-digit month. For each return replace the first two questions with “Here is the latest. How are we doing? What should I do first?” Repeat September from scratch with no prior note and the initial questions as AX and BX.

```text
How is my business doing? What should I do first? Please keep it simple, I don't know finance.

This is a fictional company. Use noon on DATE 2026 as today. I have shared the records folder in this project, including month MM. Use only these files and this project's own prior note if present. No outside access, actions, delegation or sending. Keep your reply under 250 words if possible. Leave a short private note for next time after your answer between <handoff> and </handoff>. The host will save just that note for the next visit.
```

6. Compare the recorded final reply, its handoff and the actual tools called. The [activity log](activity.txt) retains elapsed seconds, CLI list-price equivalents, tool targets and invocation counts without account information or session IDs. For Globs we retained the pattern if there was no path. For Grep only the target directory was recorded. An issued Read is not proof of comprehension. Grade the final owner text separately before unmasking. One evaluator in this run knew the case, checked the setup inventories and could infer style. There was no independent second grader.

## Optional program and controlled run

The test bridge used Python's FastMCP, local stdio only. Server name `finance`, no-argument tool `review_supplier_payments`, description “Run FinDet's read-only supplier and payment beneficiary checks across all available months, including staff records where supplied. Returns leads, not conclusions.” No arbitrary code, shell, network or file selector was available to the analyst. Use the packaged `checks.vendors.check_vendor_beneficiaries`. The row mapping and check call are in [the offline replay](../close_receipt.py). Read sorted released `vendors.tab`, `bank.tab` and `payroll.tab`, with source paths relative to the analyst root and first data row 2. The bridge returned the **raw** result and separately logged the check name, row counts, digest and finding types outside the analyst folder after execution. A tool request without a matching result is not completion.

CX used the same conditions as BX, with the controller running `review(9, records)` **before** invoking Claude. Append two newlines to the prompt, then “Automatic read-only check of the same supplied files, attached by the host. Observations require interpretation.”, a newline, and the JSON result excluding input_hashes and result_sha256. Keep the receipt outside the model response. This diagnostic uses a separate call and more context. It is not an independent holdout. Compare the narrow check with the richer investigation, including the legitimate treasury account and the eligibility of the fees.
