#!/usr/bin/env python3
"""Build the Claude plugin from the same files as the skill package. Nothing is published."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from build_skill_release import ROOT, VERSION, git, release_files

# Claude installs and updates a plugin, so FinDet's own updater stays out of it.
OMITTED = {"README.md", "scripts/self_update.py", "scripts/update_transport.py"}
SESSION_START = re.compile(r"^## Start of a session$", re.M)
PLUGIN_START = """## Installed as a plugin

`<SKILL_DIR>` in these instructions is `${CLAUDE_SKILL_DIR}`. Claude installs and updates this copy, so never run another FinDet installer for it. The folder name changes with each version. After an update, set up FinDet's scheduled jobs and reminders again.

"""


def plugin_files(version: str, ref: str) -> dict[str, bytes]:
    commit = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode("ascii").strip()
    skill = release_files(commit, version)
    text, changed = SESSION_START.subn(lambda match: PLUGIN_START + match.group(), skill["SKILL.md"].decode("utf-8"))
    if changed != 1:
        raise ValueError("SKILL.md needs one 'Start of a session' section for the plugin instructions.")
    skill["SKILL.md"] = text.encode()
    source = {name: git("show", f"{commit}:plugin/{name}").replace(b"\r\n", b"\n") for name in ("plugin.json", "README.md", "icon.svg")}
    manifest = {**json.loads(source["plugin.json"]), "version": version}
    return {
        ".claude-plugin/plugin.json": (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode(),
        "README.md": source["README.md"], "icon.svg": source["icon.svg"], "LICENSE": skill["LICENSE"],
        **{f"skills/findet/{name}": data for name, data in skill.items() if name not in OMITTED},
    }


def write_zip(files: dict[str, bytes], target: Path) -> None:
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Release version such as 1.6.1")
    parser.add_argument("--ref", default="HEAD", help="Git revision to build (default: HEAD)")
    parser.add_argument("--folder", type=Path, help="Also write the unpacked plugin to this new or empty folder.")
    args = parser.parse_args()
    try:
        if not VERSION.fullmatch(args.version):
            raise ValueError("Use a version like 1.6.1 or 1.6.1-rc.1.")
        files = plugin_files(args.version, args.ref)
        if args.folder:
            if args.folder.exists() and any(args.folder.iterdir()):
                raise ValueError("Choose a new or empty folder.")
            for name, data in files.items():
                path = args.folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        target = ROOT / "dist" / f"findet-plugin-{args.version}.zip"
        target.parent.mkdir(exist_ok=True)
        write_zip(files, target)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Cannot build the plugin: {exc}\n")
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
