# What will an owner learn without asking for an investigation?

**28 December 2026 · 25 fresh Claude CLI calls, fictional records.** The earlier [five businesses](../five_businesses/README.md) asked what to do and requested notes. Here the user simply shares an update or asks for a total. Plain Claude also volunteered warnings. The repeatable improvement in these examples was a shorter path to the decision. No evidence here establishes a higher detection rate or actual savings.

| Input and saved replies | Plain words | Earlier FinDet | Shorter FinDet | What happened |
| --- | ---: | ---: | ---: | --- |
| [1. Collection total](replies/1.txt) | 320 | 277 | 160 | All gave 48,000 and flagged B7. Plain showed two 1,200 lines without adding the exposure. Both FinDet replies named the 2,400. |
| [2. Same data, report alone](replies/2.txt) | 318 | 305 | 160 | All isolated P1 and P3 and allowed a correction. A shared login did not identify a clerk. The shorter reply put the hold and amount first. |
| [3. Same data with original introductions](replies/3.txt) | 199 | 221 | 98 | All recognised the valid 3,600. No false 2,400 allegation. |
| [4. Phone totals](replies/4.txt) | 119 | 223 | 82 | The short version checked timing but omitted checking the actual payment. The final instruction names both. Both fresh repeats included both checks, 81 and 90 words. |
| [5. Service email](replies/5.txt) | 315 | 259 | 111 | All isolated 1,800, allowed later site visits and sought signed addresses. The report was stale. Check whether the batch ran before acting. |
| [6. Shop folder](replies/6.txt) | 291 | 241 | 110 | All opened three files and identified M3, the 3,000 sent to another buyer's wallet. The short version omitted the longer replies' detailed processor checks. |
| **Mean across six inputs** | **260.3** | **254.3** | **120.2** | Count whitespace-separated tokens containing a letter or number, excluding answer labels. |

No tests established staff intent. Differences in length are observations, not proof that a real owner understood or acted. The short answer sometimes still exceeded 100 words. The extra prompts in case 4 were development repeats, not fresh holdouts. The next test is to have an owner read the reply once and explain the amount, the next step, the deadline and what would clear the concern.

## Repeat without clues

Use the [criteria](key.md) and [shop criteria](shop-key.txt) before reading results. Treat these as known examples. No session receives the keys, other replies, source checkout, login details, personal files, earlier notes or further advice.

- Follow the [Claude CLI isolation and model settings](../five_businesses/README.md#repeat-from-a-clean-host) with `--system-prompt-snapshot off`. Claude Code 2.1.358, Sonnet 5.6, medium effort, fresh empty working directory for each call. No history or write tool. Only the skill arms get the guides and the following system prefix plus a newline and packaged SKILL.md.
- For 1–5 send one block of [inputs.txt](inputs.txt) verbatim, split at blank lines surrounding a line containing three hyphens. No extra owner prompt. For [shop.txt](shop.txt) split at each three-hyphen divider. Send only the first block. Place the last three blocks in the selected directory using their first lines as filenames and remaining lines as content. Add Glob to Read on both sides for this case. Verify all three reads.
- The five initial trials used plain Claude, FinDet at `79046e12d680cab3b548404419b6aedecdb9f9b1` (frozen) and a first revision (candidate). That candidate added a warning but still averaged 250.6 words. The next revision (short) added a brief default and checking the source of an adjustment. The shop trial used plain, frozen and short. The final revision only changed the totals instruction to require both eligibility and actual payment. Recheck case 4 twice. Keep all previous misses.
- The first candidate was prepared before opening the baseline answers. Labels were shuffled, but the iteration order and style could reveal the arm. This was a development run with one reviewer. No test of automatic skill selection or background monitoring.

```text
Use this active skill. Referenced guides are in the current directory as needed. No shell is available.
```

Run `py -3.13 -B -m pytest -q tests/test_money_decisions.py` to verify the offline fixtures and packaging boundaries.
