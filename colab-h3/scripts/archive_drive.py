"""Copy delivery files into a new Drive version folder and verify them after a real remount.

Run inside Colab after drive.mount('/content/drive'):
  python3 archive_drive.py "/content/drive/MyDrive/<project>/<work>/v7 · <note> · <commit>" FILE [FILE ...]
The version folder must not exist yet, so earlier versions and their links stay untouched.
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    target, files = Path(sys.argv[1]), [Path(p) for p in sys.argv[2:]]
    assert target.as_posix().startswith("/content/drive/"), "target must be on the mounted Drive"
    assert files and all(f.is_file() for f in files), "pass the files to archive"
    target.mkdir(parents=False, exist_ok=False)
    expected = {}
    for f in files:
        shutil.copy2(f, target / f.name)
        expected[f.name] = sha256(f)

    # Right after a copy the FUSE cache always matches; flush and remount to read back from Drive.
    from google.colab import drive
    drive.flush_and_unmount()
    drive.mount("/content/drive", force_remount=True)
    report = {name: {"bytes": (target / name).stat().st_size, "sha256": digest,
                     "drive_readback_match": sha256(target / name) == digest}
              for name, digest in expected.items()}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    assert all(r["drive_readback_match"] for r in report.values()), "Drive readback mismatch"
    print("ARCHIVE-VERIFIED", target)


if __name__ == "__main__":
    main()
