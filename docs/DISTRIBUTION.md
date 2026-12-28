# How FinDet reaches people

Claude comes first, through close contacts. Other platforms and public listings wait until 5 to 10 people have used FinDet on their own records. Nothing here publishes anything by itself.

## Now: the Claude plugin

`tools/build_plugin.py` builds the plugin from the same files as the skill package. The listing text, icon and manifest are in `plugin/`. FinDet's own updater is left out, because Claude installs and updates the plugin.

```bash
python -B tools/build_plugin.py --version 1.6.1 --folder <empty folder>
claude plugin validate <that folder> --strict --profile directory
```

For a local trial keep the unpacked plugin outside the company folder. Start Claude Code from that company's project with `claude --plugin-dir <absolute-plugin-folder>`. Use one installation at a time. A project-wide file listing can otherwise include the whole skill. In the [year-long CLI evaluation](audit/2026-12-28-claude-twelve-months.md) the external plugin avoided this overhead. Verify skill activation and completed checks separately. Bundled commands need a permitted command host or an explicitly configured local tool. The evaluation adapter is not included.

People install it with one line in Claude Code:

```text
/plugin install findet --marketplace eyeinthesky6/findet
```

That line reads `.claude-plugin/marketplace.json` on `main`, which points at a branch named `plugin`. The branch holds only the built plugin, and nobody works on it. It does not exist until the owner approves the first release, so the line fails until then. In the Claude app the same repository can be added under **Plugins → Add → Add marketplace**.

### Release steps

1. Merge the version change and run **Pre-release Package Lifecycle** on `main`.
2. Deploy `tools/feedback_worker.mjs` if the feedback policy version changed.
3. After the owner approves, publish the release files, then replace the contents of the `plugin` branch with the built plugin.
4. Install the plugin on a clean computer and update an earlier copy.

### The first 5 to 10 people

- Pick founders and accountants who will try it on a copy of their own records, ideally with you on a call.
- Ask each person to turn on auto-update once: `/plugin`, **Marketplaces**, **findet**. It is off by default and FinDet cannot turn it on.
- FinDet asks each person whether it may report how things went. The review sheet then shows which version each copy runs, what worked, and what broke, was wrong or was incomplete.
- Before going wider, check that every copy moved to a second version, that at least five people got a useful answer on real records, and that no reported wrong figure is still open.

Text to send:

> I'm building FinDet, a finance assistant that runs inside Claude. Point it at a copy of your bank statement, bills or payroll and it tells you what needs attention and shows the records behind it. In Claude Code, paste `/plugin install findet --marketplace eyeinthesky6/findet`, open a folder with your records and type `/findet:findet`. You need Python 3.11 to 3.13. It will ask if it may tell me what worked and what didn't. It never sends your figures, names or files.

## Then: Anthropic's directory

A listing lets people add FinDet with a click, and later versions go live after they pass the checks. Submitting needs a paid Claude plan. Submit the `plugin` branch at the [developer portal](https://claude.ai/directory/manage). [Submission steps](https://claude.com/docs/plugins/submit) · [Checks](https://claude.com/docs/plugins/pre-submission-checklist)

Settle these first:

- FinDet can install PDF and older Excel readers with `pip` after the owner agrees. The directory asks for locked versions, so this is likely to need a change or a reviewer.
- Test Cowork.
- The owner reviews [the privacy page](PRIVACY.md) and the listing text.

## Later: other platforms

Checked against each platform's own pages on 24 December 2026. Check again before building.

| Platform | Route | What FinDet needs |
| --- | --- | --- |
| Codex and ChatGPT | OpenAI's plugin directory accepts a skills-only plugin, including a Claude plugin archive with skills in `skills/<name>/`. Publishing needs a verified developer identity and a review. [Guide](https://developers.openai.com/plugins/guides/submit-claude-plugin) | The Claude layout already matches. Replace `${CLAUDE_SKILL_DIR}` in `SKILL.md`. Test in the Codex app and command line. |
| Google Antigravity | Installs a plugin from a GitHub address, imports Claude Code plugins, and has a marketplace. [Guide](https://antigravity.google/docs/plugins) | Its own `plugin.json`. Test which models follow FinDet's instructions. First choice after Codex. |
| OpenCode | Reads skills from `~/.claude/skills` and `~/.agents/skills`. [Guide](https://opencode.ai/docs/skills/) | The skill package works in those folders. Its own plugins are code modules, so none is planned. |
| Hermes | Reads skills from `~/.hermes/skills` and extra folders, and can install from GitHub. It refuses skills.sh. [Guide](https://hermes-agent.nousresearch.com/docs/user-guide/features/skills) | Test an install from GitHub. FinDet has already run there from a skill folder. |
| Skill platforms such as skills.sh | `npx skills add eyeinthesky6/findet` already works. | A listing page and a reminder that these copies update by running the command again. |

Each one needs a real install, an update from an earlier version, a first review on sample records and a feedback report before it is offered to anyone.
