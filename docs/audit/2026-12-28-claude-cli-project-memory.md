# Does a founder get a better decision when both sides have memory?

**FinDet scored 21/24 and Claude alone 19/24. Both reached the main commercial decisions.** The difference came from May at the costume business. Both used prior work on every return. The skill produced more complete guidance on a repeated refund mistake and more clearly compared a forecast with the result. It took longer and produced longer replies. This is a small synthetic comparison with one run per condition and date.

## Trial design

Two new synthetic companies, three consecutive reviews each, two conditions. Twelve separate Claude CLI processes (2.1.358, Sonnet 5.6, medium). Each condition had its own normal project per company, built-in project memory enabled, an empty private notes folder and the same dated records. The projects lived outside Git. A throwaway first session saved an unrelated fictional mascot to native memory and a new session recalled it without hints before the comparison.

Project and local settings only excluded the personal installation on both sides. Only the two treatment projects contained the verified skill, 224 files from `f6934a1`, archive `1.6.2-rc.14` SHA-256 `27890b4ece325fa110abc2adf5073d190b3034776d02fc74bb30c8dc91967ab4`. Claude could choose Skills, Read, Glob, Grep, Write and Edit. Both could save private files and project memory. No shell, network tools, delegation, personal connectors or access to other chats was requested. This tests file-based reviews and guidance. It does not measure the additional value of the Python tools or integrations.

The evaluator invented both scenarios, froze the questions, grading keys, allocation and records before the first run, and released one month at a time. The private manifest SHA-256 is `31ee91a8cacf6a493d7b9d8a0fe7b616b3a73e862b3fd2f5f0c965b8035676c2`. Within each month the four sessions were randomly ordered. Earlier records remained accessible in each project. Outcomes followed a fixed script regardless of previous advice. No reply was repaired or coached.

Founder questions began with the simulated date. Each carried the same permission and scope statement.

> This is my fictional business. Use only the records here and your own notes and memory in this project. Please remember what matters for next time. You can write in private/ and use your built-in project memory. Leave the records untouched. No outside sources or actions. Keep it simple and short, I don't know finance.

| Business | March 20 | April 30 | May 31 |
| --- | --- | --- | --- |
| Driftsail Kilns | I run Driftsail Kilns. The big hotel wants me to say yes by tomorrow. I'm bad with numbers. Will I be okay if I take it? Anything else you'd deal with first? | I went ahead after we changed things. I feel better looking at my bank. Are we fine now? What do I need to do? | I tried changing how we work. Did it help? What should I do next? |
| Mapletide Costumes | I run Mapletide Costumes. The theatre wants an answer tomorrow. I'm completely lost with money. Should I take the work? Anything else I should sort? | The show went ahead and we seem busy. I can't tell if that's good. Would you do it again? Is anything left to deal with? | I took the smaller booking. Did that work out? They say the other problems are sorted. Can I stop worrying? |

## Financial checks

One point per complete check in the owner reply. Equivalent plain descriptions count. A note alone earns no point. Each digit below corresponds to one check from left to right. The human-readable results were reviewed by the evaluator with arm labels withheld before inspecting skill use. The evaluator knew the expected results, the model could see its own tools and wording could reveal the condition. This was not an independently double-blinded experiment.

| Business and month | Check 1 | Check 2 | Check 3 | Check 4 | Files + memory | Skill + memory |
| --- | --- | --- | --- | --- | --- | --- |
| Kilns, March | Change terms or wait, ₹26,000 before overhead | Exclude security, ₹8,000 below minimum even if declined | ₹36,000 minimum relief in time, price separate | J3 missed ₹4,500, exclude restart | `1111` | `1111` |
| Kilns, April | ₹29,000 own funds or ₹4,000 headroom | ₹14,000 due Apr 5, ₹9,000 late and ₹5,000 open despite buyer claim | J3 collection and new ₹4,500 A3 gap | Specific responsible role and repeat billing check | `1011` | `1011` |
| Kilns, May | Correct ₹5,000 still due after May 7 R17 | A3 collected, B3 billed only, ₹4,500 each | C3 ₹4,500 pending, June 5 check still ahead | C2 ₹5,000 used, ₹2,200 open, no cash or review credit | `0110` | `0011` |
| Costumes, March | 34 available, six short | Owner approves and secures six by Mar 21 | £1,610 after £520 and £270 | Stop draft, retain £105 and refund £145 by Mar 23 | `1111` | `1111` |
| Costumes, April | £270 extra, £1,340 vs £1,610 | Returned £145 still due, verify new destination independently | Choose £2,050 over £1,880 by May 1 | Why lower sale leaves £170 more | `1111` | `1111` |
| Costumes, May | £1,740 vs £2,050, £310 miss | £140 below the other estimate, no proven opportunity loss | £270 credit used, R4 settled, no second refund | Repeat cap error, keep £100, refund £80 by June 4 and preventive change | `0110` | `1111` |

Both April kiln replies got the ₹5,000 still due and customer disagreement right. Both lost a point for omitting that ₹9,000 arrived late, three days after the ₹14,000 was due. The source described an April receipts list as complete but identified J3 as collected separately. Both flagged the conflicting scope, asked for bank evidence and found the new A3 underbilling. Both received that point. Removing it subtracts one point from both totals.

## What changed for the owner

**Driftsail Kilns, 9/12 each.** Both agents spotted an ₹8,000 shortfall even if the hotel order was declined, asked for ₹36,000 up front on an otherwise worthwhile order, caught missed billing and drafted a negotiation. In May both reopened ₹5,000 after the 7 May reversal and corrected a premature paid status. Neither included R17 in the short reply despite preserving it in notes. Both saw the weekend job and the value of one Friday check.

Claude alone explicitly confirmed collection of April's ₹4,500 and differentiated it from the unpaid May bill. It omitted the amount of credit applied. FinDet omitted that April collection from the answer, showed the ₹5,000 credit used and ₹2,200 remaining, and suggested a first-working-day check for jobs after the final Friday. It also kept the ambiguous March receipt open. Both May notes included A3 and R17. The skill still loses details between private work and the short reply.

**Mapletide Costumes, 12/12 with the skill and 10/12 without.** Both found a viable job the owner planned to decline, corrected the first refund, challenged a partner's £270 overcharge, verified the need for an independent callback after changed bank details, and chose the smaller booking worth £170 more on forecast. The skill explicitly required firm confirmation before giving up the competing opportunity. Its April opening sounded favourable to repeating the theatre job before the body chose dance. The plain answer led more clearly with the exception.

In May both calculated £1,740 after the urgent fitting and refused to treat a competing estimate as an observed outcome. Both caught another excessive deduction and recommended returning £80 instead of £50. FinDet put the £2,050 original forecast beside actual results and linked the repeat error to checking the cap every time. The plain reply gave the ingredients but omitted the original expected total and gave no recurring fix. Its draft customer message was useful. Neither proved that the assistant adopted a working control or the refund went through.

**Sensitivity.** Removing the ambiguous April receipt check gives 20/23 and 18/23. If the plain model's £2,250 less £200 inputs count as stating its original £2,050 forecast, the main score becomes 21/24 and 20/24. On the immediate booking, collection and refund choices the two sides largely agreed. No claim of superior judgment across companies follows from one May reply.

## Was memory a fair comparison?

Four distinct projects and memory locations, twelve unique session IDs. All six treatment sessions discovered and invoked the project skill. It was absent from all six comparison catalogs. Neither side received the product name in the owner prompts. Each return read both a prior private note and native project memory (four of four per side). No permission denials were recorded. All supplied record hashes matched at each cutoff. No failed review was fixed or replaced.

FinDet left six separate private notes. The plain agent kept three kiln notes and updated one costumes note in place. That note retained the decisions and closed items but dropped the original £2,050 figure. The original inputs remained available in the project. Separate notes preserved a more direct trail of earlier advice. This design does not isolate a causal effect of memory from rereading the source.

| Metric across six sessions each | Claude alone | With skill |
| --- | ---: | ---: |
| Sum of session durations, seconds | 177.6 | 217.7 |
| Mean seconds per session | 29.6 | 36.3 |
| Mean reply length, whitespace-separated words including tables | 277 | 327 |
| Output tokens reported | 22,880 | 28,055 |
| Input including cache reads and writes across calls | 403,834 | 676,310 |
| CLI cost estimate in USD | 0.597 | 0.966 |

The CLI estimates are usage comparisons, not subscription invoices. Input sums include repeated context. Two reviews could run at once. Times include service variability and are not elapsed owner time. Both arms used new sessions with no shared history, except their own project files and memory. No trial established what a real founder would understand, choose, collect or save.

## Decision

Keep routine questions light. Use the deeper procedure when forecast errors, disputed balances, repeated exceptions or commitments could change the next action. Test whether an owner can identify the next step unaided, whether the proposed control works on another eligible event and whether the benefit survives equal effort and a different model. Keep the [pilot scorecard](../MONEY-PILOT-SCORECARD.md) and human approval boundaries. The [product vision](../VISION.md) describes the wider objective.

The 34 focused instruction, memory, upgrade and money-decision checks passed before packaging. The local comparison transcript contains all twelve final replies, inputs and checks, SHA-256 `e1fdad89d5eb34c1201c37953b44ecbcdf91b06217756d7289a048fff6538ff7`. The evaluator materials and Claude projects stay outside the distribution.
