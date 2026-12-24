"""An installed copy updates itself from a signed release, and stays as it is when anything is wrong."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tools")]

import security_guard  # noqa: E402
import self_update as updates  # noqa: E402
import sign_skill_release  # noqa: E402
import skill_package  # noqa: E402
import update_transport  # noqa: E402

REVISION = "a" * 40


def new_key(folder: Path, name: str = "key") -> tuple[Path, str]:
    subprocess.run([str(updates._ssh_keygen()), "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(folder / name)], check=True, capture_output=True)
    return folder / name, " ".join((folder / f"{name}.pub").read_text(encoding="ascii").split()[:2])


def package(version: str, public_key: str, broken: bool = False) -> dict[str, bytes]:
    files = {name: (ROOT / name).read_bytes().replace(b"\r\n", b"\n") for name in skill_package.local_names(ROOT)}
    opening, front, body = files["SKILL.md"].decode().split("---\n", 2)
    files["SKILL.md"] = f'---\n{front}metadata:\n  version: "{version}"\n  source-revision: "{REVISION}"\n---\n{body}'.encode()
    code = files["scripts/self_update.py"].decode()
    start = code.index("RELEASE_KEYS: tuple[str, ...] = ")
    files["scripts/self_update.py"] = (code[:start] + f"RELEASE_KEYS: tuple[str, ...] = ({public_key!r},)" + code[code.index("\n", start):]).encode()
    files["README.md"] = files[skill_package.PACKAGED_README_SOURCE]
    if broken:
        files["scripts/triage.py"] = b"raise SystemExit(3)\n"
    return files


def publish(folder: Path, version: str, private: Path, public: str, *, broken: bool = False, **changes: Any) -> None:
    folder.mkdir(exist_ok=True)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(package(version, public, broken).items()):
            archive.writestr(f"findet/{name}", data)
    raw = out.getvalue()
    (folder / f"findet-{version}.zip").write_bytes(raw)
    (folder / updates.MANIFEST).write_text(json.dumps({
        "schema": 1, "name": "findet", "version": version, "revision": REVISION, "archive": f"findet-{version}.zip", "sha256": sha256(raw).hexdigest(),
        "size": len(raw), "python": ["3.11", "3.99"], "needs_approval": "", "changes": ["Reads more files."], **changes}), encoding="utf-8")
    keys, updates.RELEASE_KEYS = updates.RELEASE_KEYS, (public,)
    try:
        sign_skill_release.sign(folder, private)
    finally:
        updates.RELEASE_KEYS = keys


class Copy:
    """A real installed copy in its own home folder. Only the download is replaced by a local folder."""

    def __init__(self, root: Path) -> None:
        self.home, self.release = root / "home", root / "release"
        self.home.mkdir()
        self.private, self.public = new_key(root)
        self.skill = root / "skills" / "findet"
        source = root / "source" / "findet"
        for name, data in package("1.0.0", self.public).items():
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_bytes(data)
        self.env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        self.env.pop("FINDET_WORKSPACE", None)
        subprocess.run([sys.executable, "-B", str(source / "scripts/install_skill.py"), "--target", "claude", "--claude-dir", str(self.skill.parent)],
                       check=True, capture_output=True, env=self.env)

    def do(self, call: str, **env: str) -> dict[str, Any]:
        code = ("import json,pathlib,sys\nsys.path.insert(0,sys.argv[1])\nimport self_update as u\nasked=[]\n"
                "def fetch(path,limit,timeout=8):\n asked.append(path)\n return (pathlib.Path(sys.argv[2])/path.split('/')[-1]).read_bytes()\n"
                f"try:\n r={call}\nexcept u.UpdateError as e:\n r={{'status':'refused','say':str(e)}}\n"
                "print(json.dumps({**r,'asked_for':asked}))")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(self.skill / "scripts"), str(self.release)], capture_output=True, text=True,
                              encoding="utf-8", env={**self.env, **env}, cwd=str(self.home))
        assert done.returncode == 0, done.stderr
        result: dict[str, Any] = json.loads(done.stdout)
        return result

    def start(self, **env: str) -> dict[str, Any]:
        return self.do("u.at_start(fetch)", **env)

    def version(self) -> str:
        return skill_package.read_skill_metadata(self.skill)["version"]

    def forget_checks(self, **keep: Any) -> None:
        path = self.home / ".findet" / "updates.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        for state in saved.get("copies", {}).values():
            state.pop("next_check", None)
            state.pop("last_session", None)
            state.update(keep)
        path.write_text(json.dumps(saved), encoding="utf-8")


@pytest.fixture
def copy(tmp_path: Path) -> Copy:
    return Copy(tmp_path.resolve())


def test_nothing_is_checked_before_the_owner_chooses(copy: Copy) -> None:
    first = copy.start()
    assert first["status"] == "not_chosen" and first["asked_for"] == [] and "choose" in first["then"]
    copy.start()
    assert copy.start()["status"] == "nothing_to_do"
    copy.do("u.choose('off')")
    assert copy.start()["asked_for"] == []


def test_a_signed_release_installs_itself_and_can_be_undone(copy: Copy) -> None:
    publish(copy.release, "1.1.0", copy.private, copy.public)
    case = copy.home / "case.json"
    case.write_text("{}", encoding="utf-8")
    copy.do("u.choose('automatic')")
    done = copy.start()
    assert (done["status"], done["from"], done["to"], copy.version()) == ("updated", "1.0.0", "1.1.0", "1.1.0")
    assert done["changes"] == ["Reads more files."] and case.read_text(encoding="utf-8") == "{}"
    assert security_guard.verify_snapshot(copy.skill)["status"] == "matches_install_record"
    assert copy.start()["asked_for"] == []
    back = copy.do("u.undo()")
    assert (back["status"], copy.version()) == ("went_back", "1.0.0")
    copy.forget_checks()
    assert copy.start()["status"] == "nothing_to_do" and copy.version() == "1.0.0"
    copy.forget_checks()
    publish(copy.release, "1.2.0", copy.private, copy.public)
    assert copy.start()["to"] == "1.2.0"


def test_a_wrong_or_broken_release_changes_nothing(copy: Copy, tmp_path: Path) -> None:
    copy.do("u.choose('automatic')")
    before = security_guard.snapshot_files(copy.skill)
    other_private, other_public = new_key(tmp_path, "other")
    publish(copy.release, "1.1.0", other_private, other_public)
    assert "not signed" in copy.start()["why"]
    publish(copy.release, "1.1.0", copy.private, copy.public)
    description = copy.release / updates.MANIFEST
    good = description.read_bytes()
    description.write_bytes(good.replace(b'"needs_approval": ""', b'"needs_approval": "x"'))
    copy.forget_checks()
    assert "not signed" in copy.start()["why"]
    description.write_bytes(good)
    archive = copy.release / "findet-1.1.0.zip"
    raw = bytearray(archive.read_bytes())
    raw[-1] ^= 1
    archive.write_bytes(raw)
    copy.forget_checks()
    failed = copy.start()
    assert failed["status"] == "failed" and "does not match" in failed["say"]
    publish(copy.release, "1.1.0", copy.private, copy.public, broken=True)
    copy.forget_checks()
    assert copy.start()["status"] == "failed"
    assert security_guard.snapshot_files(copy.skill) == before and [p.name for p in copy.skill.parent.iterdir() if p.name.startswith(".f") and p.name != ".findet-rollback"] == []


def test_an_update_waits_for_the_owner_or_a_quiet_moment(copy: Copy) -> None:
    publish(copy.release, "2.0.0", copy.private, copy.public)
    copy.do("u.choose('automatic')")
    assert copy.start()["status"] == "needs_approval"
    publish(copy.release, "1.1.0", copy.private, copy.public, needs_approval="It adds a package.")
    copy.forget_checks()
    assert "It adds a package." in copy.start()["say"]
    publish(copy.release, "1.1.0", copy.private, copy.public)
    copy.forget_checks()
    private = copy.home / "private"
    private.mkdir()
    settings = (copy.home / ".findet" / "updates.json").read_bytes()
    assert "FINDET_WORKSPACE" in copy.start(FINDET_WORKSPACE=str(private))["say"]
    assert copy.start(FINDET_WORKSPACE=str(private))["asked_for"] == []
    assert (copy.home / ".findet" / "updates.json").read_bytes() == settings
    copy.do("u.choose('notify')")
    assert copy.start()["status"] == "available"
    copy.do("u.choose('automatic')")
    copy.forget_checks()
    copy.do("(u._remember(last_session=__import__('time').time()-60), {})[1]")
    assert "waits" in copy.start()["why"]
    (copy.skill / "LICENSE").write_text("mine", encoding="utf-8")
    copy.forget_checks()
    assert "were changed" in copy.start()["say"] and copy.version() == "1.0.0"
    refused = copy.do("u.install_now('1.1.0', fetch)")
    assert refused["status"] == "refused" and (copy.skill / "LICENSE").read_text(encoding="utf-8") == "mine"


def test_the_owner_can_install_exactly_the_version_they_agreed_to(copy: Copy) -> None:
    publish(copy.release, "2.0.0", copy.private, copy.public)
    copy.do("u.choose('notify')")
    assert "not 1.9.0" in copy.do("u.install_now('1.9.0', fetch)")["say"]
    assert "major" in copy.do("u.install_now('', fetch)")["say"]
    assert copy.do("u.install_now('2.0.0', fetch)")["status"] == "updated" and copy.version() == "2.0.0"


def test_no_network_no_release_and_no_saved_settings_never_stop_the_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates, "settings_file", lambda: tmp_path / ".findet" / "updates.json")
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    monkeypatch.setattr(updates, "_not_ours", lambda: "")
    updates.choose("automatic")

    def offline(*_: Any, **__: Any) -> bytes:
        raise URLError("no route")

    def missing(*_: Any, **__: Any) -> bytes:
        raise HTTPError("https://github.com", 404, "Not Found", None, None)  # type: ignore[arg-type]

    assert "could not be reached" in updates.at_start(offline)["why"]
    assert updates.at_start(offline)["why"] == "Checked in the last day."
    updates._remember(next_check=None)
    assert updates.at_start(missing)["why"] == "No release has been published."
    (tmp_path / ".findet" / "updates.json").write_text("not json", encoding="utf-8")
    assert updates.at_start(offline)["status"] == "not_chosen"


def test_the_old_copy_returns_when_the_install_is_cut_short(copy: Copy) -> None:
    publish(copy.release, "1.1.0", copy.private, copy.public)
    copy.do("u.choose('automatic')")
    before = security_guard.snapshot_files(copy.skill)
    kept = copy.skill.parent / ".findet-rollback" / "findet"
    # The installer moves the old copy away and is then stopped.
    stopped = ("(setattr(u,'_start_installer',lambda *a:(__import__('os').makedirs(u.SKILL_DIR.parent/'.findet-rollback',exist_ok=True),"
               "__import__('os').rename(u.SKILL_DIR,u.SKILL_DIR.parent/'.findet-rollback'/'findet'),"
               "__import__('os').rename(u.SKILL_DIR.parent/'.findet-rollback'/'findet'/'SKILL.md',u.SKILL_DIR.parent/'.findet-rollback'/'findet'/'SKILL.md.saved'),"
               "(_ for _ in ()).throw(u.UpdateError('stopped')))),u.at_start(fetch))[1]")
    assert copy.do(stopped)["status"] == "failed"
    assert security_guard.snapshot_files(copy.skill) == before and not kept.exists()
    # The new copy is changed right after the swap.
    copy.forget_checks()
    changed = ("(setattr(u,'real',u._start_installer),setattr(u,'_start_installer',lambda p,*a:(u.real(p,*a),"
               "'--copy' in a and (u.SKILL_DIR/'LICENSE').write_text('x'))),u.at_start(fetch))[2]")
    result = copy.do(changed)
    assert result["status"] == "failed" and "still uses 1.0.0" in result["say"] and copy.version() == "1.0.0"
    # The computer was switched off, so nothing could move the old copy back. The command in the guide does.
    kept.parent.mkdir(exist_ok=True)
    if kept.exists():
        shutil.rmtree(kept)
    copy.skill.rename(kept)
    (kept / "SKILL.md").rename(kept / "SKILL.md.saved")
    subprocess.run([sys.executable, "-B", str(kept / "scripts/install_skill.py"), "--rollback", "--target", "claude", "--claude-dir", str(copy.skill.parent)],
                   check=True, capture_output=True, env=copy.env, cwd=str(copy.home))
    assert copy.version() == "1.0.0"


def test_an_archive_cannot_write_outside_its_folder(tmp_path: Path) -> None:
    for name in ("../evil.py", "findet/../../evil.py", "other/a.py", "findet/a:b.py", "findet\\..\\evil.py", "findet/a./b.py", "findet/scripts/NUL.py"):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            info = zipfile.ZipInfo("placeholder")
            info.filename = name
            archive.writestr(info, b"x")
        raw = out.getvalue()
        release = updates.Release("1.1.0", REVISION, "findet-1.1.0.zip", sha256(raw).hexdigest(), len(raw), ("3.11", "3.13"), "", ())
        target = tmp_path / "out"
        target.mkdir(exist_ok=True)
        with pytest.raises(updates.UpdateError):
            updates.unpack(raw, release, target)
        assert not list(tmp_path.rglob("evil.py")) and not list(target.iterdir())


def test_downloads_stay_on_github_and_other_scripts_stay_offline(tmp_path: Path) -> None:
    for url in ("http://github.com/x", "https://github.com.evil.example/x", "https://user@github.com/x", "https://github.com:8443/x", "https://evilgithubusercontent.com/x"):
        assert not update_transport._allowed(url)
    assert update_transport._allowed("https://release-assets.githubusercontent.com/x")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "update_transport.py").write_text("from urllib.request import Request\nfrom urllib.request import urlopen\n", encoding="utf-8")
    (scripts / "self_update.py").write_text("from update_transport import download\n", encoding="utf-8")
    (scripts / "maker_feedback.py").write_text("import update_transport\n", encoding="utf-8")
    found = {(f["file"], f["line"], f["kind"]) for f in security_guard.run_self_audit(tmp_path)["findings"]}
    assert found == {("scripts/update_transport.py", 2, "forbidden_network_import"), ("scripts/maker_feedback.py", 1, "forbidden_update_transport_import")}


@pytest.mark.skipif(os.name == "nt", reason="The release job runs on Linux.")
def test_the_release_job_signs_with_the_key_from_its_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    private, public = new_key(tmp_path)
    publish(tmp_path / "release", "1.1.0", private, public)
    signature = tmp_path / "release" / f"{updates.MANIFEST}.sig"
    signature.unlink()
    monkeypatch.setattr(updates, "RELEASE_KEYS", (public,))
    monkeypatch.setattr(sys, "argv", ["sign_skill_release.py", "--folder", str(tmp_path / "release")])
    monkeypatch.setenv("FINDET_RELEASE_KEY", private.read_text(encoding="ascii"))
    assert sign_skill_release.main() == 0 and signature.is_file()
    assert "PRIVATE" not in capsys.readouterr().out
