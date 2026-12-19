"""Standalone Drive cache and model integrity helpers for Colab H3 runners.

Adapted from lencx's ComfyUI Model Setup notebook and forsakesoul's fork
(https://gist.github.com/forsakesoul/5b6d38a8fd1d281e547c6d1976ce23ac) so
headless google-colab-cli sessions can restore verified weights directly from
Google Drive without running notebook setup cells or touching local bandwidth.
"""
import hashlib
import json
import os
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic

DEFAULT_CACHE_NAME = "ComfyUI Model Cache"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"
FOLDER_MIME = "application/vnd.google-apps.folder"
DRIVE_FIELDS = "id,name,size,md5Checksum,sha256Checksum,mimeType,appProperties,parents,trashed"
CHUNK = 32 * 1024 * 1024

MODELS = [
    {
        "group": "MiniMax H3 FL2VA",
        "repo": "Comfy-Org/MiniMax-H3",
        "revision": "4b53a35191437de05370da548e59aeabe2a5a09a",
        "remote": "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "path": "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "bytes": 20970379616,
        "sha256": "e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a",
        "optional": False,
    },
    {
        "group": "MiniMax H3 FL2VA",
        "repo": "Comfy-Org/MiniMax-H3",
        "revision": "4b53a35191437de05370da548e59aeabe2a5a09a",
        "remote": "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "path": "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "bytes": 15687142551,
        "sha256": "35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6",
        "optional": False,
    },
    {
        "group": "MiniMax H3 FL2VA",
        "repo": "Comfy-Org/MiniMax-H3",
        "revision": "4b53a35191437de05370da548e59aeabe2a5a09a",
        "remote": "vae/minimax_h3_video_vae_int8_convrot.safetensors",
        "path": "vae/minimax_h3_video_vae_int8_convrot.safetensors",
        "bytes": 2811065184,
        "sha256": "52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e",
        "optional": False,
    },
    {
        "group": "MiniMax H3 FL2VA",
        "repo": "Comfy-Org/MiniMax-H3",
        "revision": "4b53a35191437de05370da548e59aeabe2a5a09a",
        "remote": "vae/minimax_h3_audio_vae_fp32.safetensors",
        "path": "vae/minimax_h3_audio_vae_fp32.safetensors",
        "bytes": 605254808,
        "sha256": "8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48",
        "optional": False,
    },
    {
        "group": "MiniMax H3 FL2VA",
        "repo": "Comfy-Org/MiniMax-H3",
        "revision": "4b53a35191437de05370da548e59aeabe2a5a09a",
        "remote": "loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        "path": "loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        "bytes": 1956193000,
        "sha256": "2339acdf19bfe123f46b971ea35d367a84adb85de43627e1eceafa5a5b2b111e",
        "optional": True,
    },
]


def consume_secret_file(path):
    """Read a one-shot secret file and immediately remove it from VM disk."""
    secret_path = Path(path)
    value = secret_path.read_text(encoding="utf-8").strip()
    try:
        secret_path.unlink()
    except FileNotFoundError:
        pass
    if not value:
        raise RuntimeError(f"Secret file was empty: {path}")
    return value


TOKEN_REUSE_SECONDS = 50 * 60  # Google access tokens live ~60 min
RELAY_WAIT_SECONDS = 15 * 60


def open_drive_from_token(token=None, token_file=None):
    """Build a Google Drive v3 files() client from a short-lived access token.

    With token_file, an expired token is replaced by the next one the local runner
    relays to the same path: the refresh token never leaves the Mac, and weight
    restore plus sampling can run well past one token's lifetime.
    """
    if not token and token_file:
        token = consume_secret_file(token_file)
    if not token:
        token = os.environ.pop("COLAB_H3_DRIVE_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Missing Drive access token for headless Colab execution.")
    from datetime import datetime, timedelta, timezone
    from time import sleep

    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    def reuse_until():
        # google-auth compares expiry as naive UTC.
        return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=TOKEN_REUSE_SECONDS)

    class RelayCredentials(Credentials):
        def refresh(self, request):
            if not token_file:
                raise RuntimeError("Drive access token expired and no relay file is configured.")
            deadline = monotonic() + RELAY_WAIT_SECONDS
            while not Path(token_file).exists():
                if monotonic() > deadline:
                    raise RuntimeError("Drive access token expired; no fresh token was relayed.")
                sleep(5)
            self.token = consume_secret_file(token_file)
            self.expiry = reuse_until()

    creds = RelayCredentials(token=token, expiry=reuse_until())
    service = build("drive", "v3", credentials=creds, cache_discovery=False)
    return service.files()


def drive_literal(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def drive_list(api, folder, name, extra=None):
    query = f"{drive_literal(folder)} in parents and trashed = false and name = {drive_literal(name)}"
    if extra:
        query += f" and {extra}"
    token = None
    matches = []
    while True:
        page = api.list(
            q=query,
            pageToken=token,
            pageSize=100,
            fields=f"nextPageToken,incompleteSearch,files({DRIVE_FIELDS})",
        ).execute(num_retries=4)
        if page.get("incompleteSearch"):
            raise RuntimeError("Drive returned an incomplete folder listing.")
        matches.extend(page.get("files", []))
        token = page.get("nextPageToken")
        if not token:
            return matches


def drive_find(api, folder, name, extra=None):
    matches = drive_list(api, folder, name, extra)
    if len(matches) > 1:
        raise RuntimeError(f"Duplicate Drive entries match {name}.")
    return matches[0] if matches else None


def drive_folder(api, parent, name, create):
    match = drive_find(api, parent, name, f"mimeType = '{FOLDER_MIME}'")
    if match:
        return match["id"]
    if create:
        return api.create(
            body={"name": name, "mimeType": FOLDER_MIME, "parents": [parent]},
            fields="id",
        ).execute(num_retries=3)["id"]
    return None


def file_md5(path):
    digest = hashlib.md5(usedforsecurity=False)
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def upload_verified(api, folder_id, path, mime):
    """Upload path to Drive folder_id if absent, failing on conflict or MD5 mismatch."""
    from googleapiclient.http import MediaFileUpload

    path = Path(path)
    digest = file_md5(path)
    item = drive_find(api, folder_id, path.name)
    if item and item.get("md5Checksum") != digest:
        raise RuntimeError(f"Existing Drive file differs: {path.name}")
    if not item:
        item = api.create(
            body={"name": path.name, "parents": [folder_id]},
            media_body=MediaFileUpload(str(path), mimetype=mime, resumable=True),
            fields="id,name,size,md5Checksum",
        ).execute(num_retries=3)
    if item.get("md5Checksum") != digest:
        raise RuntimeError(f"Drive verification failed: {path.name}")
    return item


def matches_model(item, model, md5=None):
    if (
        not item
        or item.get("trashed")
        or item.get("mimeType", "").startswith("application/vnd.google-apps.")
        or str(item.get("size")) != str(model["bytes"])
        or not item.get("md5Checksum")
    ):
        return False
    sha256 = item.get("sha256Checksum")
    if sha256:
        return sha256 == model["sha256"]
    return bool(md5 and item["md5Checksum"] == md5)


def local_capacity(path):
    current = Path(path)
    while not current.exists():
        current = current.parent
    return shutil.disk_usage(current).free


def need_capacity(destination, model):
    free = local_capacity(Path(destination).parent)
    needed = model["bytes"]
    if free < needed:
        raise RuntimeError(
            f"Insufficient disk space for {model['path']}. "
            f"Required {needed / 1e9:.2f} GB, available {free / 1e9:.2f} GB."
        )


def sane_safetensors(path, expected):
    path = Path(path)
    if not path.is_file() or path.stat().st_size != expected:
        return False
    with path.open("rb") as data:
        length = int.from_bytes(data.read(8), "little")
        if not 2 <= length <= min(100_000_000, expected - 8):
            return False
        try:
            header = json.loads(data.read(length))
        except (ValueError, UnicodeDecodeError):
            return False
    if not isinstance(header, dict):
        return False
    tensors = [v for k, v in header.items() if k != "__metadata__"]
    if not tensors:
        return False
    payload = expected - length - 8
    for tensor in tensors:
        offsets = tensor.get("data_offsets") if isinstance(tensor, dict) else None
        if (
            not isinstance(offsets, list)
            or len(offsets) != 2
            or any(type(o) is not int for o in offsets)
            or not 0 <= offsets[0] <= offsets[1] <= payload
        ):
            return False
    return max(tensor["data_offsets"][1] for tensor in tensors) == payload


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def check_local(path, model, full=True):
    path = Path(path)
    if not path.is_file():
        return "missing"
    if not sane_safetensors(path, model["bytes"]):
        return "invalid"
    if not full:
        return "header"
    return "verified" if sha256_file(path) == model["sha256"] else "invalid"


class HashingWriter:
    def __init__(self, output):
        self.output = output
        self.digest = hashlib.sha256()

    def write(self, data):
        size = self.output.write(data)
        if size != len(data):
            raise OSError("Incomplete write to local restore file.")
        self.digest.update(data)
        return size


class TransferProgress:
    def __init__(self, label, total):
        self.label = label
        self.total = total
        self.last_bytes = 0
        self.last_time = monotonic()
        print(f"{self.label} · 0% of {self.total / 1e9:.2f} GB", flush=True)

    def update(self, completed):
        completed = min(completed, self.total)
        delta = completed - self.last_bytes
        now = monotonic()
        elapsed = now - self.last_time
        if delta <= 0 or (completed < self.total and delta * 20 < self.total and elapsed < 15):
            return
        percent = completed * 100 // self.total
        rate = delta / max(elapsed, 0.001) / 1e6
        print(
            f"{self.label} · {completed / 1e9:.2f}/{self.total / 1e9:.2f} GB "
            f"({percent}%) · {rate:.1f} MB/s",
            flush=True,
        )
        self.last_bytes, self.last_time = completed, now


class DriveModelCache:
    """Read-only / restore-capable model cache backed by Google Drive API."""

    def __init__(self, api, name=DEFAULT_CACHE_NAME, create=False, root_id=None):
        self.api = api
        self.name = (name or DEFAULT_CACHE_NAME).strip()
        self.root = root_id or drive_folder(api, "root", self.name, create)
        self.folders = {}
        self.index = None
        if not self.root:
            raise RuntimeError(f"Drive cache folder not found: {self.name}")
        print(f"Drive cache · https://drive.google.com/drive/folders/{self.root}", flush=True)

    def model_folder(self, model, create=False):
        category = model["path"].split("/")[0]
        if category not in self.folders or (create and not self.folders[category]):
            self.folders[category] = drive_folder(self.api, self.root, category, create)
        return self.folders[category]

    def cache_entry(self, model, folder=None):
        folder = folder or self.model_folder(model)
        if not folder:
            return None
        return drive_find(self.api, folder, Path(model["path"]).name)

    def model_index(self):
        if self.index is None:
            self.index = {}
            index = drive_find(self.api, self.root, "model-index.json")
            size = str(index.get("size", "")) if index else ""
            if index and index.get("mimeType") == "application/json" and size.isdigit() and 0 < int(size) <= 1024**2:
                content = self.api.get_media(fileId=index["id"]).execute(num_retries=4)
                try:
                    data = json.loads(content)
                except (ValueError, UnicodeDecodeError):
                    data = None
                if isinstance(data, dict):
                    self.index = data
        return self.index

    def indexed_item(self, model):
        record = self.model_index().get(model["path"])
        if not isinstance(record, dict):
            return None
        spec, file = record.get("model"), record.get("file")
        if not isinstance(spec, dict) or not isinstance(file, dict):
            return None
        name = Path(model["path"]).name
        if (
            not file.get("id")
            or file.get("name") != name
            or str(file.get("size")) != str(model["bytes"])
            or any(spec.get(k) != model[k] for k in ("repo", "revision", "bytes"))
        ):
            return None
        try:
            item = self.api.get(fileId=file["id"], fields=DRIVE_FIELDS).execute(num_retries=4)
        except Exception as error:
            if getattr(getattr(error, "resp", None), "status", None) == 404:
                return None
            raise
        parent = self.model_folder(model)
        if item.get("id") != file["id"] or item.get("name") != name or (parent and item.get("parents") != [parent]):
            return None
        return item if matches_model(item, model, file.get("md5Checksum")) else None

    def locate(self, model):
        entry = self.cache_entry(model)
        if entry:
            props = entry.get("appProperties", {})
            receipt_md5 = props.get("model_md5") if props.get("model_sha256") == model["sha256"] else None
            if matches_model(entry, model, receipt_md5):
                return entry
        return self.indexed_item(model)

    def restore(self, model, destination, item=None):
        from googleapiclient.http import MediaIoBaseDownload

        destination = Path(destination)
        if check_local(destination, model, full=True) == "verified":
            print(f"Reusing verified file · {model['path']}", flush=True)
            return
        item = item or self.locate(model)
        if not item:
            raise RuntimeError(
                f"Missing from Drive cache · {model['path']} ({model['bytes'] / 1e9:.2f} GB)"
            )
        need_capacity(destination, model)
        destination.parent.mkdir(parents=True, exist_ok=True)
        progress = TransferProgress(f"Restoring · {model['path']}", model["bytes"])
        with NamedTemporaryFile(dir=destination.parent, prefix=".drive-", suffix=".part", delete=False) as out:
            staged = Path(out.name)
        try:
            with staged.open("wb") as out:
                request = self.api.get_media(fileId=item["id"])
                writer = HashingWriter(out)
                transfer = MediaIoBaseDownload(writer, request, chunksize=CHUNK)
                done = False
                while not done:
                    _, done = transfer.next_chunk(num_retries=4)
                    progress.update(out.tell())
            if writer.digest.hexdigest() != model["sha256"] or not sane_safetensors(staged, model["bytes"]):
                raise RuntimeError(f"Integrity check failed for {model['path']}.")
            staged.replace(destination)
        finally:
            staged.unlink(missing_ok=True)
        print(f"SHA-256 verified · {model['path']} ({model['bytes'] / 1e9:.2f} GB)", flush=True)


# Model ZIPs kept in <cache root>/TTS-Model-Cache (see references/motion-use-on-colab.md).
TTS_ARCHIVES = {
    "Kokoro-82M": ("f3316cd47ed267df2be57c6ac72e9df1", ["kokoro-v1_0.pth", "config.json", "voices/zm_yunxi.pt"]),
    "CosyVoice2-0.5B": ("1e7436953cdb11b5d1ecfce8dcde88cb", ["llm.pt", "flow.pt", "hift.pt"]),
}


def restore_tts(api, root, name, base=Path("/content/tts-models")):
    """Restore one TTS model ZIP from the Drive cache; never falls back to Hugging Face."""
    from zipfile import ZipFile
    from googleapiclient.http import MediaIoBaseDownload

    digest, required = TTS_ARCHIVES[name]
    target = Path(base) / name
    mark = target / ".verified-md5"

    def ready():
        return all((target / f).is_file() and (target / f).stat().st_size for f in required)

    if mark.exists() and mark.read_text() == digest and ready():
        return str(target)
    folder = drive_folder(api, root, "TTS-Model-Cache", False)
    if not folder:
        raise FileNotFoundError("TTS-Model-Cache not visible in the Drive cache root; check account and drive.file scope")
    archive = Path("/content") / (name + ".zip")
    item = drive_find(api, folder, archive.name)
    if not item or item.get("md5Checksum") != digest:
        raise ValueError(f"{archive.name} missing or a different version in the Drive cache")
    if not archive.exists() or file_md5(archive) != digest:
        with archive.open("wb") as out:
            req = MediaIoBaseDownload(out, api.get_media(fileId=item["id"]), chunksize=CHUNK)
            done = False
            while not done:
                _, done = req.next_chunk(num_retries=4)
    if file_md5(archive) != digest:
        raise ValueError(f"{archive.name} checksum mismatch")
    with ZipFile(archive) as z:
        z.extractall(target)
    if not ready():
        raise ValueError(f"{name}: missing model files after extraction")
    mark.write_text(digest)
    archive.unlink()
    return str(target)
