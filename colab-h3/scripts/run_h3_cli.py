"""Run a prepared MiniMax H3 batch zip on a Colab GPU via google-colab-cli.

All heavy assets (40 GB MiniMax H3 weights, ComfyUI source, Python dependencies)
stay strictly in Colab + Google Drive. Supports reusing a warm GPU session so
the 40 GB weights in /content/h3-engine/models are not re-restored across batches.
"""
import argparse
import hashlib
import threading
import uuid
import zipfile
from pathlib import Path

from colab_bridge import (
    ColabCLI,
    DEFAULT_CLI_CONFIG,
    drive_cache_id_from_config,
    mint_drive_access_token,
)

HERE = Path(__file__).resolve().parent
RELAY_INTERVAL_SECONDS = 40 * 60  # before the remote's 50-min reuse window ends


def relay_drive_tokens(cli, session, remote_token, stop):
    """Keep a fresh access token at remote_token while the render runs (see drive_cache.open_drive_from_token)."""
    while not stop.wait(RELAY_INTERVAL_SECONDS):
        try:
            cli.upload_secret(session, mint_drive_access_token(), remote_token)
            print("[colab-h3] 已续传 Drive 短期令牌", flush=True)
        except Exception as exc:  # the next interval retries; the render itself reports a real expiry
            print(f"[colab-h3] 续传 Drive 令牌失败：{exc}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("bundle", type=Path, help="Batch zip created by scripts/prepare.py")
    ap.add_argument("--drive-folder", default=None, help="Drive output folder name under cache root (default: 'H3 <stem>')")
    ap.add_argument("--out", type=Path, default=None, help="Optional local directory to download rendered MP4/PNG")
    ap.add_argument("--session", default="h3-gpu", help="Colab CLI session name")
    ap.add_argument("--gpu", default="L4", help="Accelerator for new session (L4 recommended; T4, A100, H100)")
    ap.add_argument("--high-mem", action="store_true", help="Request high-RAM machine shape")
    ap.add_argument("--keep", action="store_true", help="Keep GPU session alive after rendering (warm 40 GB cache)")
    ap.add_argument("--cli-config", type=Path, default=DEFAULT_CLI_CONFIG)
    ap.add_argument("--auth", choices=("oauth2", "adc"), default=None)
    args = ap.parse_args()

    bundle = args.bundle.resolve()
    if not bundle.is_file():
        raise FileNotFoundError(bundle)
    bundle_sha = hashlib.sha256(bundle.read_bytes()).hexdigest()
    with zipfile.ZipFile(bundle) as zf:
        scene_stems = sorted(
            Path(name).stem
            for name in zf.namelist()
            if name.startswith("0") and name.endswith(".json") and "/" not in name
        )
    if not scene_stems:
        raise ValueError(f"{bundle.name} 中未找到 0*.json 工作流")

    drive_folder = args.drive_folder or f"H3 {bundle.stem}"
    cache_id = drive_cache_id_from_config()
    run_id = uuid.uuid4().hex[:10]
    remote_bundle = f"/content/{bundle.name}"
    remote_batch = f"/content/h3-batches/{bundle.stem}-{run_id}"
    remote_token = f"/content/.colab-h3-drive-{run_id}"

    cli = ColabCLI(config_path=args.cli_config, auth=args.auth)
    print(f"[colab-h3] 批次 {bundle.stem}（{len(scene_stems)} 个镜头, sha256={bundle_sha[:12]}…）")
    created = cli.ensure_session(args.session, gpu=args.gpu, high_mem=args.high_mem)
    print(f"[colab-h3] Colab GPU 会话 {args.session} ({'新建 ' + args.gpu if created else '复用热机'})")

    try:
        cli.upload(args.session, bundle, remote_bundle)
        cli.upload_secret(args.session, mint_drive_access_token(), remote_token)
        # Ensure latest drive_cache.py and render_colab.py are available inside the batch directory.
        cli.exec_code(
            args.session,
            f"""
import hashlib, zipfile
from pathlib import Path

bundle = Path({remote_bundle!r})
assert hashlib.sha256(bundle.read_bytes()).hexdigest() == {bundle_sha!r}, "bundle SHA-256 mismatch"
batch = Path({remote_batch!r})
batch.mkdir(parents=True, exist_ok=False)
with zipfile.ZipFile(bundle) as archive:
    archive.extractall(batch)
""",
        )
        cli.upload(args.session, HERE / "drive_cache.py", f"{remote_batch}/drive_cache.py")
        cli.upload(args.session, HERE / "render_colab.py", f"{remote_batch}/render_colab.py")

        stop_relay = threading.Event()
        relay = threading.Thread(target=relay_drive_tokens, args=(cli, args.session, remote_token, stop_relay), daemon=True)
        relay.start()
        try:
            render(cli, args.session, remote_batch, drive_folder, cache_id, remote_token)
        finally:
            stop_relay.set()
            relay.join(timeout=5)
            try:  # drop an unconsumed relayed token; never mask the render's own error
                cli.exec_code(args.session, f"import os\nif os.path.exists({remote_token!r}): os.remove({remote_token!r})")
            except Exception as exc:
                print(f"[colab-h3] 清理远端令牌文件失败：{exc}", flush=True)

        if args.out:
            out_dir = args.out.resolve()
            out_dir.mkdir(parents=True, exist_ok=True)
            for stem in scene_stems:
                for ext in (".mp4", ".png"):
                    cli.download(args.session, f"{remote_batch}/{stem}{ext}", out_dir / f"{stem}{ext}")
            print(f"[colab-h3] 成片已下载到：{out_dir}")
    finally:
        if not args.keep:
            print(f"[colab-h3] 正在释放 GPU 会话 {args.session}…")
            cli.stop(args.session)
        else:
            print(f"[colab-h3] 已按 --keep 保留热机 {args.session}（用完请执行 colab stop -s {args.session}）")


def render(cli, session, remote_batch, drive_folder, cache_id, remote_token):
    cli.exec_code(
        session,
        f"""
import subprocess, sys
subprocess.run([
    sys.executable, {remote_batch + '/render_colab.py'!r},
    "--scenes", {remote_batch!r},
    "--drive-folder", {drive_folder!r},
    "--cache-id", {cache_id!r},
    "--token-file", {remote_token!r},
], check=True)
""",
        idle_timeout=0,
    )


if __name__ == "__main__":
    main()
