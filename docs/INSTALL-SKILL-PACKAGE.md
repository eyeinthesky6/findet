# Install the FinDet skill from a local package

The same installation supports direct questions, company history and checked work. For an older reduced copy use a fresh destination and preserve the private workspace. For a managed installation use the update and rollback process. Reading the instructions alone does not install the tools.

Test access from the host that will do the work. Open the installed SKILL.md and run `python -B scripts/security_guard.py --self-audit` there after checking the source. A skill can appear in a catalog while the agent cannot read its files. Use a trusted skills directory the host can read and only trusted maintainers can modify. On Windows a fresh copy or rollback now inherits the directory's access rules. Reinstall an older unreadable copy there. Keep financial records separate and private.

Reading the skill starts no service. Installation stages the files and runs local Python self-checks. During use, the host may transmit excerpts to its model provider. Core calculations and case memory run locally. External feedback requires separate consent. Install optional tools or enable a host hook, reminder or delivery only for an authorized purpose. A private workspace should be separate from the installed skill folder.

The archive contains the `findet` Agent Skills folder. Core checks run with Python 3.11, 3.12, or 3.13 and use the standard library. The package includes the optional dependency lists for additional file formats and large exports.

## 1. Install, update, or roll back

For a trusted copy, run `python -B scripts/security_guard.py --self-audit` from the installed folder. A copied installation records file hashes and any supplied release metadata in INSTALLATION.json. A local build may have no release revision. Matching hashes show consistency with that snapshot only. Verify a release against the publisher's checksum and attestation independently before relying on it.

Check who can read or change the workspace and who can change the skill on the host. The offline report distinguishes read-only mounts from Linux mode bits. A Windows share can display different permissions inside a container. Check the Windows access list separately. Keep source files and installed code read-only for the agent where possible and keep the private working folder writable.

Keep each release archive and its `.sha256` file together. Run installation from a maintenance shell before setting `FINDET_WORKSPACE`. On Windows, run these commands from the folder containing the release files and set `$version` to the version you received.

```powershell
$version = '<version from the release>'
$archive = "findet-$version.zip"
$expected = (Get-Content -LiteralPath "$archive.sha256" -Raw).Trim().Split(' ')[0]
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expected) {
    throw 'FinDet archive checksum mismatch'
}
Expand-Archive -LiteralPath $archive -DestinationPath "findet-$version"
python -B "findet-$version/findet/scripts/install_skill.py" --target all --copy --with-doc-libs
```

On macOS, open Terminal in the folder with the release files. Set `version` to the version you received.

```bash
version='<version from the release>'
archive="findet-$version.zip"
shasum -a 256 -c "$archive.sha256" &&
  unzip -q "$archive" -d "findet-$version" &&
  python3 -B "findet-$version/findet/scripts/install_skill.py" --target all --copy --with-doc-libs
```

The Apple Silicon test used Python 3.12 on macOS 15. Use Python 3.12 to try the optional OCR packages.

Use `--target codex` or `--target claude` to install one host. The installer defaults to the user's skill directories. For a project-local installation, pass `--codex-dir .agents/skills` and `--claude-dir .claude/skills` from that project. Those paths let the hosts find the skill without a global install. Restart the host after changing the installed version. In Codex, select `$findet`. In Claude Code, invoke `/findet`.

For an update, run the installer with `--copy` from the unpacked version you want. It checks the replacement before swapping it into place. To restore the previous copied installation, use `--rollback` with the same target and directories. Keep cases and company profiles in a separate private workspace. Back up case data before switching versions.

Rollback checks the saved file hashes before and after testing the copy. For a legacy installation the updater records the files present when it saves the backup. This can detect later changes. It cannot authenticate the publisher or detect earlier edits. If an old backup lacks a record, reinstall a separately verified package.

Use `python scripts/install_skill.py --check-update --target all` to compare active guides and code in each installation with the installer’s source. `matches_source` checks local contents. `differs_from_source` means the contents differ, even if the versions agree. `incomplete` means required package files were absent or unreadable. An unpacked release carries version and revision metadata in `SKILL.md`. For older copies and development checkouts, `engine_fallback` identifies a tool version that cannot establish the installed package version. A local comparison alone cannot tell you whether a newer release exists. Use `--release-file` for previously obtained release metadata.

Before publishing a release, run **Pre-release Package Lifecycle** manually on the intended green `main` revision. Enter the release version and previous shipped tag or known rollback commit. It builds one candidate archive and tests that archive on Windows x64 and macOS 15 on Apple Silicon and Intel. Each runner installs, updates and rolls back both skill copies, resumes a saved case, and checks that its evidence and findings are unchanged. This exercises the package and CLI, while activation in the actual Codex and Claude Code clients still needs host testing.

Use the attested archive and checksum from the successful workflow. Before installing a published archive, check its GitHub Actions build identity with `gh attestation verify <archive> --repo eyeinthesky6/findet --signer-workflow eyeinthesky6/findet/.github/workflows/package-lifecycle.yml`. The GitHub CLI must be available to run this check. [GitHub attestation verification](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations)

If you already use Vercel's `skills` installer, it can copy an unpacked local package to the project's host-specific directories. Run the same command with the desired unpacked version to switch versions.

```powershell
npx skills add "./findet-$version/findet" --skill findet --agent codex claude-code --copy
```

The Python installer copies a snapshot by default. Add `--with-doc-libs` at install time so PDFs (`pdfplumber`) and legacy Excel exports (`.xls`, `.xlsb`) work immediately without later setup. Developers can use `--link` to follow a working tree, including edits and development files. Keep pilot installs on a copied snapshot. To add approved document readers during an authorized session without changing host skills, run `python -B "<SKILL_DIR>/scripts/extract_optional.py" ensure-doc-libs --confirm` (or `install_skill.py --dependencies-only --with-doc-libs --confirm-in-session`). Keep OCR trial (`--with-ocr-trial`) and scale (`--with-scale-libs`) packages in an explicit out-of-session step (`FINDET_WORKSPACE` unset).

### Automatic updates

A copy made by `install_skill.py --copy` can update itself. The owner chooses once, with `--updates automatic|notify|off` at installation or on request. Until then it checks nothing.

For requested or enabled maintenance in a directly installed copy the agent runs `scripts/self_update.py start`. At most once a day it downloads the short description of the newest stable release from FinDet's GitHub address. An update is installed only when all of these hold.

- The archive has the size and SHA-256 in that description and holds the version it claims.
- The installed files match their install record, and the computer has a supported Python version.
- `FINDET_WORKSPACE` is not set. FinDet does not change itself during saved work.
- No other session started in the last three hours. Otherwise the update waits.

The new package's installer then tests the copy, swaps it in and keeps the old one. Cases, company profiles and other private work are in your workspace and are not touched. A major version, or a release that needs new access, new packages or a change to saved data, waits for the owner's agreement. If any step fails the installed version stays. If the computer switches off in the middle and FinDet is missing afterwards, run `python -B "<skills folder>/.findet-rollback/findet/scripts/install_skill.py" --rollback --target claude --claude-dir "<skills folder>"`, for either host.

`self_update.py status` shows the version and the choice, `choose` changes the choice, `install` installs now, and `undo` goes back one version and does not return to the newer one by itself. The choice and the time of the last check are kept in `.findet/updates.json` in your home folder. Copies made by another tool, such as `npx skills`, are left to that tool. A plugin is updated by Claude and does not contain this updater. Your host may ask you to allow the update command.

The updater relies on FinDet's GitHub account and a secure connection. The checksum finds a damaged download. It does not prove who published the release. To check the build yourself, use the attestation command above.

**For the publisher.** Publish the archive, its checksum and `findet-release.json` from the lifecycle workflow together, as a stable release tagged `v<version>`. Copies set to automatic install it, so publish only after the release has been approved.

## 2. Try it with sample data

Open Codex or Claude Code with a private local workspace and invoke FinDet. Paste this prompt to run the sample included in the package.

> Try FinDet on the bundled sample. Copy `references/sample-invoices.json` from the installed skill into my authorized local workspace, check it for duplicate invoices, and show me the evidence and where you saved the case.

Expect one duplicate-invoice finding citing records 1 and 2, with an excess invoice entry of INR 1,000. Payment status requires separate evidence. The local checks run on your machine. A cloud model can receive excerpts the agent inspects.

After the sample, ask for a specialist task, such as “Have the collections role check which receipts reached the bank,” or ask FinDet to coordinate your monthly finance review. The skill includes the role catalog, operating guides and individual checks. See `playbooks/finance-department.md` inside the installed folder.
