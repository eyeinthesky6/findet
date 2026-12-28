# FinDet 1.6.2-rc.26 • First business review

Use this local candidate with Claude Code, or with Codex if that is your usual agent. Keep one installation per host. No GitHub download, FinDet account or running server is required. This kit already contains the full skill, references and 113 Python files. Python 3.11–3.13 is required for the programs. The tested Windows interpreter is Python 3.13. The guidance below assumes Claude Code is installed and signed in.

## Before opening any company records

1. Verify the kit's SHA-256 against the value provided separately by the person who supplied it. The archive is a private trial build without a publisher attestation. Extract it to a short local path outside cloud sync, Git and the company's records. Keep the original ZIP. The extracted folder should contain this guide and the `findet` folder.
2. Open the extracted folder in your agent. Paste the setup request below, or use the manual steps. Use a maintenance session with no company workspace selected. No business data is needed.
3. Start a new session after installing. If you already have another copy or plugin active, identify it first. Do not load both. Keep case data separate from the program and back it up before changing versions.

The guide uses `--updates off` to keep this pilot version fixed. This setting is shared across FinDet installs in the same operating-system account. On an existing account with a chosen policy, omit that switch and tell the agent to preserve the current preference. Keep a separate copy of your old installer and private workspace.

### Setup request for the agent

> Set up the included FinDet 1.6.2-rc.26 for Claude Code on this machine. Use the local installer in this kit, copy mode, updates off. Use a supported Python and a separate environment. Keep that interpreter available when starting the agent. Check for an existing install before replacing anything. Preserve any private workspace. Install only the listed document and large-file readers in the separate environment if I approve the download. Do not enable filing, messages, feedback, reminders or live integrations. Verify the installed copy and version. Run the packaged security self-audit, payables catalogue and sample duplicate check from the installation, outside the source tree. Confirm the payables catalogue lists the supplier check. Tell me exactly which checks passed and anything unavailable. Use only the fictional sample.

### Manual setup

In a terminal opened in the extracted kit, use one of the following. If Python 3.13 is missing use another supported version. For Codex change `--target claude` to `--target codex` and the installed folder to `~/.agents/skills/findet`. Keep the Python environment outside the installation folder.

**Windows • PowerShell**

```powershell
py -3.13 -m venv "$HOME\.findet-python"
$env:Path = "$HOME\.findet-python\Scripts;$env:Path"
python -B .\findet\scripts\install_skill.py --target claude --copy --updates off
$skill = "$HOME\.claude\skills\findet"
python -B "$skill\scripts\security_guard.py" --self-audit
python -B "$skill\scripts\finance_department.py" catalog --role payables
python -B "$skill\scripts\verify_checks.py" duplicates --input "$skill\references\sample-invoices.json"
```

**macOS • Terminal**

```bash
python3.13 -m venv "$HOME/.findet-python"
export PATH="$HOME/.findet-python/bin:$PATH"
python -B ./findet/scripts/install_skill.py --target claude --copy --updates off
skill="$HOME/.claude/skills/findet"
python -B "$skill/scripts/security_guard.py" --self-audit
python -B "$skill/scripts/finance_department.py" catalog --role payables
python -B "$skill/scripts/verify_checks.py" duplicates --input "$skill/references/sample-invoices.json"
```

Run each step only after the previous one succeeds. Expect a successful integrity check, `verify_checks.py vendors` under payables and one possible duplicate for BILL-123. Two ₹1,000 invoice entries do not establish a double payment. A failed integrity check or a host unable to run local commands needs attention before relying on program verification.

**For workbooks, text PDFs and larger exports** the following optional command downloads packages from your configured Python package index. Run only if approved, in the environment above. No business data is needed for this step.

```text
python -m pip install --only-binary=:all: -r "$skill/requirements-optional.txt" -r "$skill/requirements-scale.txt"
python -m pip check
```

Scans, password-protected files and unusual formats may need further work. Require a page and row coverage check. A directory listing does not prove that a file was read. See [the full guide](INSTALL-SKILL-PACKAGE.md) for optional readers, updates and rollback.

## Start the review

Use one private local folder per business outside Git and synced folders. Put copies of the authorized records in a `records` subfolder. Create a separate `private` subfolder for saved work. Do not put originals inside the installation. The AI host may send information to its model provider. Confirm permission and the host's data policy before opening real records. Choose only the relevant folders. Decline external actions and unrelated access.

Open a terminal in that business folder. Give the agent the environment below every time you start it. For a different host start its own CLI from that environment. Use a different folder for a different company.

**Windows**

```powershell
$env:Path = "$HOME\.findet-python\Scripts;$env:Path"
$env:FINDET_WORKSPACE = (Resolve-Path -LiteralPath .\private).Path
claude
```

**macOS**

```bash
export PATH="$HOME/.findet-python/bin:$PATH"
export FINDET_WORKSPACE="$(cd ./private && pwd)"
claude
```

If you use a graphical launcher, verify the host can access the same interpreter and private folder. Confirm FinDet is active in a fresh session. Allow only reviewed local commands and the approved workspace. If the agent cannot run a program, it should explain the gap before claiming a verified result.

**First question**

> Use FinDet. How is my business doing, what might I be missing and what should I do first? Review the records here, including earlier work. I authorize reading records/ and saving the investigation in private/. Leave source records unchanged. Explain important findings in plain language, show the supporting records, what you checked and anything you could not verify. Keep suspicious payments visible. Save the decisions and open items for next time. Do not contact anyone, change my books, file anything or move money.

The owner does not need to select departments. Ask for the consolidated findings and the CFO's recommendation. Review any disputed payment, legal or tax treatment with the appropriate professional before acting. Filing is disabled.

**Second visit, in a fresh chat in the same folder**

> Pick up our last review. What was left open, what has changed and what evidence do we still need? Recheck the important figures against the records here. Update the private handover and show me the next decision.

Verify that the agent identifies the right company, previous period, evidence and unresolved items. If it can't, have it recover the approved history before it creates a second case. Keep independent backups. The installation does not transfer old company memory or prior investigations to a new machine.
