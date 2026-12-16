# Explain a change in the business

Start with the decision. Check what a row represents, what dates are present, the sign convention, duplicate keys and whether the same units and entity apply. A decline in totals can reflect a shorter period. A count of rows may differ from a count of unique transactions. Let the question and records determine which measures to compare.

Use `transaction_review.py --input "<table>"` for a read-only preview. Supply literal column names from the original CSV, JSON or JSONL table. Choose only the options that answer the question.

- `--group-by` accepts one or more dimensions. Use `--where "Column=value"` for each exact filter. Groups show their share of matching rows in a single window.
- `--sum` accepts one or more additive, plain numeric columns in source units. It also calculates the mean per row. `--distinct` counts unique nonempty identifiers. `--ratio` divides two totals.
- `--date` takes an ISO date column and adds rates per recorded day. `--periods YYYY-MM YYYY-MM` compares two months. Inspect omitted groups and partial coverage. Missing dates cannot establish closures. A nonpositive baseline has no reported percentage change.
- Use `--split-zero` with a numeric column and group by another dimension to test a relationship. Cross-check exceptions against the other population. A pattern alone cannot establish a cause.
- Inspect `--offset` pages if needed. Split larger files into scoped, reproducible work using the existing analysis options. This tool accepts up to 16 MiB, 200000 rows and 2000 groups. Validate ambiguous dates, units and mappings first.
- Preview leads screen up to 24 additional columns with at most 32 categories for a repeated constant value in the first selected measure while peers vary. Use them to choose a fresh comparison. Absence of a lead proves nothing. Recheck the selected rows and definition before making a claim.

Repeat the chosen query with the selected IDs and your own wording. Use `--pick ID ID --request "<question>" --action "<recommendation and limitation>" --challenge "<alternative>" --verify "<next check>"`. Include `--case-dir` for an existing case. Omit it for a first review with FINDET_WORKSPACE configured. Include one useful magnitude and its driver when supported. Avoid repeating figures in the narrative. The tool adds selected facts, preserves the original query and checks the actual answer. Quote its reviewed wording and identify the owner file. Figures describe the selected source only.

For an actionable follow-up use the same request and advice options with `--case-dir` alone when no fresh calculation is needed. Save the specific input needed with `--wait-for` and the responsible role with `--owner`. Include `--draft` for the actual proposed conversation. A brief status lookup remains read-only. A manager conversation requested alongside a status lookup is a separate private deliverable. Keep proposals provisional until the owner responds. Use the scoped decision register for a confirmed choice and separate approval for any external action.

## Use the host

Discover the tools actually available in this session. Check the [Hermes toolsets](https://hermesagent.com/docs/user-guide/features/tools) or the current host's tool list. Use the shortest authorized path for the job.

| Need | Native capability when available | Durable result |
| --- | --- | --- |
| Locate a relevant record | File search, an approved connected account or the owner's own dashboard | Original record, source locator and period in the case |
| Explain a change | Native analysis, an approved existing spreadsheet or a packaged transaction comparison | Recomputable measure with filters, source hash, comparison and limitations |
| Test a competing explanation | A separate reader with a narrowly scoped evidence excerpt, or a second check in this session | Strongest contradictory fact and what remains uncertain |
| Prepare the conversation | Native document editing or the case's private text draft | Unsent version linked to the evidence and task |
| Return after a dependency clears | Existing authorized host wake or reminder | Current task, approval, claim and outcome in FinDet |

Verify the original sources even when native memory suggests an answer. Preserve the evidence, unresolved work and owner choices in FinDet before a context reset. Retrieve them with `finance_operations.py next --brief`. Native tool availability never grants access, delivery rights or approval. A host may expose a different filesystem inside its terminal. Use the skill root and workspace visible to that terminal.

Choose a direct invocation of the packaged Python file when the terminal restricts inline code. Never bypass a policy or broaden permissions. Use approved connectors and native reminders only within the [existing task and scheduling boundaries](tasks-and-workflows.md). Keep one writer for shared work. When a host tool is unavailable, continue independent local checks and explain what remains unknown. A different question deserves a fresh comparison when the records support one.

## Optional request intake

For an authorized work queue bound to one case, a host can pass a single JSON object on standard input to `host_request.py --case-id <id>` in the configured private FINDET_WORKSPACE. Supply only a stable request_id and the original request. Do this for work the user wants recorded. Leave status lookups and private conversation outside the queue. The adapter stores a request, never approval. An interruption leaves an unanswered item in the next handoff. Save the exact original question to match the request or link a task explicitly with its request reference.

For a dedicated Hermes CLI profile, [event hooks](https://hermesagent.com/docs/user-guide/features/hooks) can invoke the same command with `--hermes-profile <name>` on pre_llm_call. Use this only when the owner has opted in to logging every top-level text question in that profile as case work. Keep ordinary chat, status checks and other companies in separate profiles. The hook receives the local event including history. It persists only the current question and a hashed event key. It returns no prompt context. It needs a stable turn ID and access to the same private case folder. Check the hook receipt and the next handoff before relying on capture. Leave hooks disabled elsewhere.
