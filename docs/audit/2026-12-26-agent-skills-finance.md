# Can FinDet uncover something important without running its own software?

**Yes in these four examples. The unaided model found the same main issues.** The strongest case for the skill here is the specificity of some follow-up checks. It still carries overhead, and one answer overstated causation. Keep the release on hold. See [the architecture and external comparisons](../ARCHITECTURE.md#standards-and-project-comparisons) and [the earlier continuity failures](2026-12-26-three-way-skill-trial.md).

## What changed

One Agent Skills entry point now supports direct reasoning from the conversation, the owner's existing system, ordinary private working records and optional helpers. Formal verification, existing managed cases, scheduled work and requested managed memory retain their controls. Direct links to the specialist methods replace a dependency on finding them indirectly. No executable or dependency changed.

## Design and measurements

Two read-only batches with separate, synthetic founder problems and three configurations each. Every answer came from a fresh Codex CLI process using `gpt-5.6-sol` with medium reasoning. No prior conversation, model memory, delegation, internet tools, company writes, coaching or answer repair. Each question and record set was identical across arms, apart from instructions to use the assigned skill or no skill. No answer key was in the company folders. The evaluator wrote the cases and assessed the answers. The model knew whether it had a skill. No claim of statistical superiority follows from one observation per configuration.

| Question and build | Unaided seconds | Portable seconds | Full seconds | Uncached input tokens in the same order |
| --- | ---: | ---: | ---: | --- |
| Cedar studio pricing, `166b09f` | 16 | 28 | 22 | 3,100 / 8,920 / 10,301 |
| Marsh wholesale growth, `166b09f` | 61 | 61 | 95 | 5,721 / 15,936 / 14,870 |
| Lumen staff time, `41db4a8` | 13 | 29 | 24 | 8,727 / 11,958 / 7,318 |
| Bay shop pricing, `41db4a8` | 67 | 147 | 60 | 5,613 / 19,094 / 11,617 |

These are individual host durations under concurrent load. Output tokens and command categories are in the receipts. Both packages used instructions and selected reference files. The two conversation questions needed no finance software or business files. The two record questions used plain local file operations and sometimes temporary shell arithmetic. No run invoked a bundled finance program. An unaided and a portable run had shell errors at Bay and recovered. The Marsh portable, Lumen portable and Bay full sessions also consulted the machine's general writing guidance outside the test folder. This deviates from folder-only instructions and affects isolation. There was no evidence of reading another company's material. Identical source hashes, unchanged packages and empty private work folders were checked in all 12 runs.

## Findings from the original answers

- **Cedar.** All three protected peak pricing and computed the fall from 60 to 40 per session. Both FinDet answers identified contribution and possible missing costs. The control used the word profit too freely. The full skill suggested tracking whether discounts displaced existing business.
- **Marsh.** Every arm found the retrospective rebate on 185 units, a 2,220 credit and a fall in contribution from 10,500 to 9,480 despite higher sales. All recognized cash already received against SR836 and proposed pricing action before the deadline. Only portable named bank ID 8337. Both skills qualified pricing authority. All three left November's 23rd cut-off unclear. None specified a dated test of whether repricing ultimately improved contribution. The portable agent explicitly opened the specialist performance reference. The archived receipts retain its answer.
- **Lumen.** All three distinguished 420 of estimated staff time and 120 of theoretical monthly benefit from actual payroll savings. The full skill suggested a cancellable one-month pilot with a measurable threshold and inclusion of transition and checking time.
- **Bay.** All three identified the partial month, 375 versus 350 per day, a full station, recalled bikes at the other shop and an alternative to a blanket discount. The portable skill proposed one serviceable bike with a two-rental break-even and a 31 August review. It should have restated the approval condition. The full package proposed two, subject to approval, four extra rentals and seven days of checking both locations. The control was more cautious about confirming the repair status after the observation period. The full answer attributed the decline to recalls too confidently. Reduced capacity does not establish lost rentals. Check actual availability on transfer day, unique turnaways and displaced rentals before relying on that explanation.

## Scope and reproducibility

The first batch used the rc.6 skill archives. The committed plugin test then caught a missing installation heading. The restored heading exposed an exact consent-wording requirement. Both were restored. The second batch used new scenarios after those changes and explicit cut-off and outcome guidance. The final rc.8 archives at `41db4a8` passed 237 focused tests and three subtests on Windows including packaging, plugin, real exports, fraud visibility, checked answers, departmental reviews, task handling and operations. The portable package passed skill metadata validation. No full-suite, production installation, new multi-month replay or live owner outcome was tested.

- Full archive SHA-256 `45710f95c7f8e42ee0630e69f1eb0d294c68ab7b8458c52cee622b3a6d2e0908`.
- Portable archive SHA-256 `90c5873277af046a1aaed04e097317fab0f944af452f12a826c0c2c60e4c97de`.
- Local evidence at `dist/owner-trials/finance-skill-41db4a8.zip` includes the original 12 prompts, responses, inputs, prewritten criteria and receipts. SHA-256 `3569df995aae96ae790422108a63a3bffda1cbd2ff30d31a46479037a9f41fac`. Synthetic data and trial infrastructure stay outside both distributions.

Before promotion, require independent multi-period evidence that the agent retains unresolved issues, checks a proposed cause against actual operations, saves the right handoff and verifies results with new evidence. Hold any claim of improvement over the unaided model until matched trials support it.
