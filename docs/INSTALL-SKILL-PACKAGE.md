# Install the FinDet skill from a local package

The archive contains the `findet` Agent Skills folder. Core checks run with Python 3.11, 3.12, or 3.13 and use the standard library. The package includes the optional dependency lists for additional file formats and large exports.

## 1. Install, update, or roll back

Keep each release archive and its `.sha256` file together. Run installation from a maintenance shell before setting `FINDET_WORKSPACE`. On Windows, run these commands from the folder containing the release files and set `$version` to the version you received.

```powershell
$version = '1.0.0-rc.3'
$archive = "findet-$version.zip"
$expected = (Get-Content -LiteralPath "$archive.sha256" -Raw).Trim().Split(' ')[0]
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expected) {
    throw 'FinDet archive checksum mismatch'
}
Expand-Archive -LiteralPath $archive -DestinationPath "findet-$version"
python -B "findet-$version/findet/scripts/install_skill.py" --target all --copy
```

On macOS, open Terminal in the folder with the release files. Set `version` to the version you received.

```bash
version='1.0.0-rc.3'
archive="findet-$version.zip"
shasum -a 256 -c "$archive.sha256" &&
  unzip -q "$archive" -d "findet-$version" &&
  python3 -B "findet-$version/findet/scripts/install_skill.py" --target all --copy
```

The Apple Silicon test used Python 3.12 on macOS 15. Use Python 3.12 to try the optional OCR packages.

Use `--target codex` or `--target claude` to install one host. The installer defaults to the user's skill directories. For a project-local installation, pass `--codex-dir .agents/skills` and `--claude-dir .claude/skills` from that project. Those paths let the hosts find the skill without a global install. Restart the host after changing the installed version. In Codex, select `$findet`. In Claude Code, invoke `/findet`.

For an update or rollback, run the installer from the unpacked version you want. The installer stages and checks the replacement before swapping it into place. The installed `SKILL.md` lists the version and its source revision. Store case folders and company profiles in a separate, host-authorized workspace. Reopening the case uses `case_manager.py resume`; keep a copy of important case data before switching across versions with different case formats.

Before publishing a release, run **Pre-release Package Lifecycle** manually from GitHub Actions on the candidate branch. Enter the previous shipped tag or a known rollback commit. It checks install, update and rollback on Windows x64 and macOS 15 on Apple Silicon and Intel, including reopening the saved case and reading its unchanged evidence in both skill installations.

If you already use Vercel's `skills` installer, it can copy an unpacked local package to the project's host-specific directories. Run the same command with the desired unpacked version to switch versions.

```powershell
npx skills add ./findet-1.0.0-rc.3/findet --skill findet --agent codex claude-code --copy
```

## 2. Try it with sample data

Make an approved local workspace and set `FINDET_WORKSPACE` to its absolute path before asking the agent to create a case. Save this synthetic input there as `sample-invoices.csv`.

```csv
invoice_id,invoice_no,vendor_id,date,amount,currency
INV-001,BILL-123,V-001,2026-04-02,1000.00,INR
INV-002,BILL-123,V-001,2026-04-02,1000.00,INR
```

Ask FinDet to check the export for duplicate invoices. Expect one finding citing rows 2 and 3, with an excess invoice entry of INR 1,000. Payment status requires separate evidence. The local checks run on your machine. A cloud model can receive excerpts the agent inspects.
