"""Check the operational instructions against the shipped parsers and package."""

import argparse
import importlib
import json
import re
import subprocess
import sys
import pytest
from functools import cache
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import finance_department  # noqa: E402
import install_skill  # noqa: E402
import security_guard  # noqa: E402
import skill_package  # noqa: E402


@cache
def _parser(name):
    module = importlib.import_module(name[:-3])
    if hasattr(module, "build_parser"):
        return module.build_parser()

    class Collected(Exception):
        pass

    # Stop at argument parsing, before a CLI can read or change any case.
    with patch.object(argparse.ArgumentParser, "parse_args", autospec=True, side_effect=Collected) as parse:
        try:
            module.main()
        except Collected:
            return parse.call_args.args[0]
    raise AssertionError(name)


def _check_example(example):
    match = re.search(r"\b([a-z_]+\.py)[\x22']?\s+([a-z][a-z0-9-]*|--[\w-]+)", example)
    if not match:
        return []
    name, command = match.groups()
    if not (ROOT / "scripts" / name).is_file():
        return [f"missing {name}"]
    parser = _parser(name)
    choices = next((a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction)), {})
    if choices and command.startswith("--"):
        # Validate options on either side of a subcommand against the parser that owns them.
        rest = example[match.start(2):]
        for part in re.finditer(r"(?<!\S)([a-z][a-z0-9-]*)(?=\s|$)", rest):
            if part[1] in choices:
                prefix = set(re.findall(r"--[a-z][a-z0-9-]*", rest[:part.start()]))
                suffix = set(re.findall(r"--[a-z][a-z0-9-]*", rest[part.end():]))
                return ([f"{name} has no {flag}" for flag in sorted(prefix - parser._option_string_actions.keys())]
                        + [f"{name} {part[1]} has no {flag}"
                           for flag in sorted(suffix - choices[part[1]]._option_string_actions.keys())])
    if choices and not command.startswith("--"):
        if command not in choices:
            return [f"{name} has no command {command}"]
        parser = choices[command]
    flags = set(re.findall(r"--[a-z][a-z0-9-]*", example[match.start():]))
    return [f"{name} {command} has no {flag}" for flag in sorted(flags - parser._option_string_actions.keys())]


def test_global_and_command_options_are_both_checked():
    assert not _check_example("finance_operations.py --workspace <dir> next --brief")
    assert _check_example("finance_operations.py --workspace <dir> next --unknown")
    assert _check_example("finance_operations.py --unknown <dir> next --brief")


def test_runtime_examples_and_roles_use_real_commands():
    failures = []
    paths = [ROOT / "SKILL.md", *ROOT.glob("playbooks/*.md"), *ROOT.glob("references/*.md")]
    for path in paths:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            examples = re.findall(r"\x60([^\x60]+)\x60", line)
            if line.lstrip().startswith(("python ", "python3 ")):
                examples.append(line)
            for example in examples:
                for error in _check_example(example):
                    failures.append(f"{path.name}:{number} {error}")
    guidance = json.loads((ROOT / "references/role-questions.json").read_text(encoding="utf-8"))
    assert guidance.keys() == finance_department.ROLES.keys()
    for role, item in finance_department.ROLES.items():
        assert set(item.workstreams) <= finance_department.WORKSTREAMS.keys()
        assert all((ROOT / "playbooks" / filename).is_file() for filename in item.playbooks)
        for command in item.tools:
            assert _parser(command.split()[0]).prog
            failures.extend(f"{role}: {error}" for error in _check_example(command))
    assert not failures, "\n".join(failures)


def test_copy_installation_uses_release_inventory(tmp_path):
    target = tmp_path / "findet"
    install_skill._populate_copy(target)
    files = {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()}
    assert files == {*skill_package.local_names(ROOT), "README.md", "INSTALLATION.json"}
    assert security_guard.verify_snapshot(target)["status"] == "matches_install_record"
    assert (target / "README.md").read_bytes() == (ROOT / skill_package.PACKAGED_README_SOURCE).read_bytes()
    assert not any("audit/" in name or "REPLAY" in name or "TRIALS" in name for name in files)
    assert not any("ROADMAP" in name or "EVALUATION" in name or "PILOT" in name for name in files)
    assert not any("OME 2001 Mark Center" in (target / name).read_text(encoding="utf8")
                   for name in files if name.endswith(".md"))
    assert skill_package.runtime_fingerprint(target) == skill_package.runtime_fingerprint(ROOT)
    issues = []
    for name in sorted(files):
        if not name.endswith(".md"):
            continue
        source = target / name
        for link in re.findall(r"\]\(([^()\s]+)\)", source.read_text(encoding="utf-8")):
            if re.match("https?://|mailto:", link):
                continue
            rel, _, anchor = link.partition("#")
            dest = (source.parent / rel).resolve() if rel else source
            if not dest.is_relative_to(target) or not dest.is_file():
                issues.append(f"{name}: {link}")
            elif anchor and dest.suffix == ".md":
                headings = re.findall(r"^#+\s+(.+)$", dest.read_text(encoding="utf-8"), re.MULTILINE)
                if anchor not in {re.sub(r"[^\w -]", "", h.strip().lower()).replace(" ", "-") for h in headings}:
                    issues.append(f"{name}: {link}")
    assert not issues, "\n".join(issues)


def test_installed_receipt_detects_drift_without_claiming_publisher_trust(tmp_path):
    target = tmp_path / "findet"
    install_skill._populate_copy(target)
    original = security_guard.verify_snapshot(target)
    assert original["publisher_authenticated"] is False
    (target / "SKILL.md").write_text("edited")
    current = security_guard.verify_snapshot(target)
    assert current["status"] == "changed" and current["changed_files"] == ["SKILL.md"]
    guard = tmp_path / "guard.py"
    guard.write_bytes((ROOT / "scripts/security_guard.py").read_bytes())
    result = subprocess.run([sys.executable, "-I", str(guard), "--self-audit", "--root", str(target)],
                            capture_output=True, text=True)
    assert result.returncode and "installation_drift" in result.stdout


def test_rollback_rejects_changed_scripts_before_executing_them(tmp_path):
    dest = tmp_path / "findet"
    rollback = install_skill._rollback_dir_for(dest)
    rollback.parent.mkdir()
    install_skill._populate_copy(rollback)
    (rollback / "SKILL.md").rename(rollback / "SKILL.md.saved")
    (rollback / "scripts" / "finance_department.py").write_text("edited")
    with patch.object(install_skill, "_self_check") as check:
        with pytest.raises(RuntimeError, match="differs"):
            install_skill._rollback_dest(dest)
        check.assert_not_called()
    assert (rollback / "SKILL.md.saved").is_file() and not dest.exists()


def test_update_refuses_unknown_directories_and_nested_company_files(tmp_path):
    dest = tmp_path / "findet"
    dest.mkdir()
    note = dest / "private.txt"
    note.write_text("Keep")
    with pytest.raises(RuntimeError, match="Unrecognized"):
        install_skill._check_existing_copy(dest)
    assert note.read_text() == "Keep"
    install_skill._populate_copy(dest)
    (dest / "findet-cases").mkdir()
    with pytest.raises(RuntimeError, match="private workspaces"):
        install_skill._check_existing_copy(dest)


def test_default_install_uses_snapshot_and_dry_run_cannot_rollback(monkeypatch, tmp_path):
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    flags = ["--target", "codex", "--codex-dir", str(tmp_path)]
    with patch.object(install_skill, "_install_link_or_copy", return_value=("copied", False)) as stage:
        assert install_skill.main(flags) == 0
        stage.assert_called_once_with(tmp_path / "findet", force_copy=True)
        assert install_skill.main([*flags, "--link"]) == 0
        stage.assert_called_with(tmp_path / "findet", force_copy=False)
    with patch.object(install_skill, "_rollback_dest") as rollback:
        assert install_skill.main([*flags, "--dry-run", "--rollback"]) == 2
        rollback.assert_not_called()


def test_approved_package_setup_does_not_change_skills(monkeypatch, capsys):
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    with patch.object(install_skill, "_install_req_file", return_value={"status": "installed"}) as install, \
            patch.object(install_skill, "_install_link_or_copy") as replace:
        assert install_skill.main(["--dependencies-only", "--with-doc-libs"]) == 0
        result = json.loads(capsys.readouterr().out)
        install.assert_called_once_with(ROOT / "requirements-optional.txt")
        replace.assert_not_called()
        assert not result["targets"]
        assert "--dependencies-only" in result["document_format_readiness"]["enable_ocr_trial_command"]
        assert install_skill.main(["--dependencies-only", "--rollback"]) == 2
        monkeypatch.setenv("FINDET_WORKSPACE", str(ROOT))
        assert install_skill.main(["--dependencies-only", "--with-ocr-trial"]) == 2
        assert install.call_count == 1


def test_update_status_tracks_each_host_and_cache_inputs(tmp_path):
    release = tmp_path / "release.json"
    release.write_text('{"tag_name":"v2.0.0"}', encoding="utf-8")
    args = install_skill.build_parser().parse_args([
        "--check-update", "--release-file", str(release), "--cache-file", str(tmp_path / "cache.json"),
    ])
    hosts = [("claude", tmp_path / "one"), ("codex", tmp_path / "two")]
    for (_, dest), version in zip(hosts, ("2.0.0", "1.9.0")):
        install_skill._populate_copy(dest)
        skill = dest / "SKILL.md"
        skill.write_text(skill.read_text(encoding="utf-8").replace("name: findet", f'name: findet\nmetadata:\n  version: "{version}"'), encoding="utf-8")
    result = install_skill._check_updates(args, hosts)
    assert result["update_available"]
    assert [item["update_available"] for item in result["targets"]] == [False, True]
    assert install_skill._check_updates(args, hosts)["from_cache"]
    assert not install_skill._check_updates(args, hosts[:1])["update_available"]
    release.write_text('{"tag_name":"v3.0.0-rc.1"}', encoding="utf-8")
    assert not install_skill._check_updates(args, hosts[:1])["from_cache"]
    args.include_prerelease = True
    assert install_skill._check_updates(args, hosts[:1])["update_available"]
    (hosts[0][1] / "agents/openai.yaml").unlink()
    latest = install_skill._check_updates(args, hosts[:1])
    assert not latest["from_cache"] and latest["targets"][0]["runtime_status"] == "incomplete"
    Path(args.cache_file).write_text("{", encoding="utf-8")
    assert install_skill._check_updates(args, hosts)["cache_warning"]
