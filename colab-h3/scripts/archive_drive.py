"""Copy delivery files into a new Drive version folder and verify them.

Supports two modes:
1. Mounted Drive FUSE mode (legacy notebook):
   python3 archive_drive.py "/content/drive/MyDrive/<project>/<work>/v7 · <note> · <commit>" FILE [FILE ...]
2. Headless Drive API mode (google-colab-cli, no interactive drive.mount):
   python3 archive_drive.py --api --folder-path "<project>/<work>/v7 · <note> · <commit>" \
     [--cache-id ID | --cache-name NAME] [--token-file PATH] [--resume] FILE [FILE ...]

The version folder must not exist yet, so earlier versions and their links stay untouched.
--resume continues an interrupted API upload: the folder may exist only if every file in it
is one of FILE and matches it by MD5; files already there are skipped.
"""
import argparse
import hashlib
import json
import mimetypes
import shutil
import socket
import sys
from pathlib import Path


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def archive_fuse(target, files):
    target = Path(target)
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
    report = {
        name: {
            "bytes": (target / name).stat().st_size,
            "sha256": digest,
            "drive_readback_match": sha256(target / name) == digest,
        }
        for name, digest in expected.items()
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    assert all(r["drive_readback_match"] for r in report.values()), "Drive readback mismatch"
    print("ARCHIVE-VERIFIED", target)


# httplib2 has no read timeout of its own; the 60 s default cut off a 145 MB upload mid-chunk.
UPLOAD_SOCKET_TIMEOUT = 900


def archive_api(folder_path, files, *, cache_id=None, cache_name=None, token_file=None, resume=False):
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import drive_cache

    assert files and all(f.is_file() for f in files), "pass the files to archive"
    parts = [p.strip() for p in folder_path.strip("/").split("/") if p.strip()]
    if not parts:
        raise ValueError("folder-path must contain at least one folder segment")

    socket.setdefaulttimeout(UPLOAD_SOCKET_TIMEOUT)
    api = drive_cache.open_drive_from_token(token_file=token_file)
    cache = drive_cache.DriveModelCache(
        api,
        name=cache_name or drive_cache.DEFAULT_CACHE_NAME,
        create=False,
        root_id=cache_id,
    )
    parent = cache.root
    for segment in parts[:-1]:
        parent = drive_cache.drive_folder(api, parent, segment, create=True)
    leaf = parts[-1]
    existing = drive_cache.drive_find(api, parent, leaf, f"mimeType = '{drive_cache.FOLDER_MIME}'")
    if existing and not resume:
        raise FileExistsError(f"Drive version folder already exists: {folder_path} (pass --resume to continue an interrupted upload)")
    if existing:
        target_id = existing["id"]
        wanted = {f.name: drive_cache.file_md5(f) for f in files}
        page = api.list(q=f"'{target_id}' in parents and trashed = false", pageSize=1000,
                        fields="files(name,md5Checksum)").execute(num_retries=4)
        for item in page.get("files", []):
            if wanted.get(item["name"]) != item.get("md5Checksum"):
                raise FileExistsError(f"Drive version folder holds a file outside this upload: {item['name']}")
    else:
        target_id = drive_cache.drive_folder(api, parent, leaf, create=True)

    report = {}
    for f in files:
        mime = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        item = drive_cache.upload_verified(api, target_id, f, mime)
        report[f.name] = {
            "id": item["id"],
            "bytes": int(item.get("size", f.stat().st_size)),
            "md5": item["md5Checksum"],
            "sha256": sha256(f),
            "drive_md5_verified": True,
        }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print("ARCHIVE-VERIFIED", f"https://drive.google.com/drive/folders/{target_id}")


def main():
    if "--api" not in sys.argv[1:]:
        target, files = Path(sys.argv[1]), [Path(p) for p in sys.argv[2:]]
        archive_fuse(target, files)
        return

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--api", action="store_true")
    ap.add_argument("--folder-path", required=True, help="Relative path under Drive cache root")
    ap.add_argument("--cache-id", default=None)
    ap.add_argument("--cache-name", default=None)
    ap.add_argument("--token-file", default=None)
    ap.add_argument("--resume", action="store_true", help="Continue an interrupted upload into its own folder")
    ap.add_argument("files", nargs="+", type=Path)
    a = ap.parse_args()
    archive_api(
        a.folder_path,
        a.files,
        cache_id=a.cache_id,
        cache_name=a.cache_name,
        token_file=a.token_file,
        resume=a.resume,
    )


if __name__ == "__main__":
    main()
