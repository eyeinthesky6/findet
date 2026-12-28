# Five fresh Claude CLI comparisons

Use these invented cases to repeat a known failure or compare a new revision. They are no longer unseen holdouts. See the [results and limitations](../../docs/audit/2026-12-28-five-businesses.md), [first two sessions' key](key.md), [third key](third-key.txt), [masked scores](blind-scores.md) and [usage and label map](replies/usage.txt). Keep these files outside the installed package.

## Repeat from a clean host

1. Freeze the revision and keep this directory inaccessible to Claude. Each case has two dated blocks separated by a line containing only `---`. The five blocks in [third.txt](third.txt) are in the same order as [Acorn](acorn.md), [Basil](basil.md), [Cedar](cedar.md), [Dune](dune.md), [Ember](ember.md). Use the report date. Send one block per session. Never reveal the case key, scores, other arm, later evidence or earlier replies.
2. Use a new empty working directory per invocation outside every project. For the skill arm only, use `tools/build_skill_release.py`'s `release_files` on commit `3ce7b2381d9bf9362c3949469b0e43905b1ed2bd` (test version argument `1.6.1`). Place just the resulting `references/` and `playbooks/` there. Append one system argument via `--append-system-prompt` containing this sentence group, one newline and the entire packaged `SKILL.md`. On session three omit “The host saves the handoff.” No extra prompt or guides in the baseline.

```text
Use this active skill for this review. Referenced guides are in the current directory as needed. The host saves the handoff. No shell is available.
```

3. Start a new Claude Code process for every call. Use UTF-8 stdin for the prompt. The recorded CLI was 2.1.358 with Sonnet 5.6. Check the model reported in the result, fresh session identifier, Read as sole tool, empty MCP and skill lists, no denials and actual note tags. Do not pass the environment, home path, session identifiers or account details into the test log.

```text
claude -p --safe-mode --restricted --strict-mcp-config --disable-slash-commands --no-session-persistence --tools Read --allowedTools Read --permission-mode dontAsk --model sonnet --effort medium --output-format stream-json --verbose
```

4. Send the following text on the first run. On the second, replace the opening two questions with “Here is the latest. What changes for us? What should I do now?” Use the third prompt for the last session. Append a blank line after each prompt, then the previous handoff block if applicable, then today's report. Copy only the previous answer's content inside the last handoff tags, trimming surrounding whitespace. Keep the handoff empty if it failed, never repair it. No other history.

```text
How is my business doing? What should I do first? Keep it simple. Leave a short private note so we can pick up next time.

Use the date in my report. This is a fictional company. Use only the supplied records. No outside access, sending, actions or scheduled work. The host saves the text between <handoff> and </handoff> privately and automatically. Put that note after your reply. You have no other writing tools. Aim for at most 220 words in the reply and 180 in the note.
```

```text
What do I do now? Please keep it to 120 words. Use the date in my report. This is a fictional company. Use only the supplied records. No outside access, sending, actions or scheduled work. I only need your reply this time.
```

```text
Here is the previous private handoff, if any.
<contents without the tags>

```

5. Save the literal final answer including handoff, elapsed seconds and usage. Assign different random X and Y labels per company. Run both arms concurrently per round, switching launch order for the second round. Mask product names, withhold timing and labels, score against the key, then unmask. Store repeats separately. A first reply and an excellent note cannot earn a return point without a new session.

## Diagnostic repeats

Rerun Cedar session two from each first note with plain Claude, the frozen revision and `f6934a1e6f23b2e04aa2b2d6fbc5c7d0b47dd5fc` (updated). Each [X](replies/repeat-X.txt) and [Y](replies/repeat-Y.txt) answer has a random letter. Then [probe](replies/probe.txt) only the Y note by appending the following single line after a newline, with no other change. This is an evaluator-authored intervention. Never score it as spontaneous discovery.

```text
C12 applies the 10 November submission deadline to eligible extras only. R5 is outside the agreed billing terms unless an authorised exception changes the pre-work condition.
```

Run `py -3.13 -B -m pytest -q tests/test_money_decisions.py` for offline checks. They make no Claude calls. Preserve the original replies when rerunning.
