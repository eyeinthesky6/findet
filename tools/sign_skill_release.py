"""Sign the release description that installed copies of FinDet read, and check it the way they will.

For the Linux release job. The private key comes from the environment variable FINDET_RELEASE_KEY and is removed from disk after use.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import self_update  # noqa: E402


def sign(folder: Path, key_file: Path) -> Path:
    manifest = folder / self_update.MANIFEST
    data = manifest.read_bytes()
    with tempfile.TemporaryDirectory(prefix="findet-sign-") as work:
        copy = Path(work) / "signed"
        copy.write_bytes(data)
        subprocess.run([str(self_update._ssh_keygen()), "-Y", "sign", "-f", str(key_file), "-n", self_update.SIGNATURE_NAME, str(copy)],
                       check=True, capture_output=True)
        signature = copy.with_name("signed.sig").read_bytes()
    release = self_update.read_release(data, signature)
    with tempfile.TemporaryDirectory(prefix="findet-check-") as empty:
        self_update.unpack((folder / release.archive).read_bytes(), release, Path(empty))
    target = manifest.with_name(manifest.name + ".sig")
    target.write_bytes(signature)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True, help="Folder with the archive and findet-release.json.")
    args = parser.parse_args()
    key = os.environ.pop("FINDET_RELEASE_KEY", "")
    if not key.strip():
        parser.exit(1, "Set FINDET_RELEASE_KEY to the private release key. Without a signature no installed copy will take this update.\n")
    try:
        with tempfile.TemporaryDirectory(prefix="findet-key-") as private:
            key_file = Path(private) / "key"
            key_file.touch(mode=0o600)
            key_file.write_text(key.strip() + "\n", encoding="ascii", newline="\n")
            print(sign(args.folder, key_file))
    except (OSError, ValueError, self_update.UpdateError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Cannot sign the release: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
