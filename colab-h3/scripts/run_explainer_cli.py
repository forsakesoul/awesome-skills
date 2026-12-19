"""Render a local motion-use explainer project on Colab CPU via google-colab-cli.

Heavy tooling (Chrome system libs, motion-use binary, frame rendering) runs 100%
inside Colab; only the lightweight project sources and finished outputs cross
local bandwidth. Always releases the Colab runtime on exit unless --keep is set.
"""
import argparse
import hashlib
import json
import os
import tempfile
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
SKIP_NAMES = {"out", "review", "node_modules", ".git"}


def pack_project(project_dir, output_zip):
    project_dir = Path(project_dir).resolve()
    film_path = project_dir / "film.json"
    if not film_path.is_file():
        raise FileNotFoundError(f"缺少 film.json：{project_dir}")
    film = json.loads(film_path.read_text(encoding="utf-8"))
    if not isinstance(film.get("shots"), list) or not film["shots"]:
        raise ValueError("film.json 没有镜头")
    files = [
        f
        for f in sorted(project_dir.rglob("*"))
        if f.is_file()
        and not f.is_symlink()
        and not any(
            part.startswith(".") or part in SKIP_NAMES
            for part in f.relative_to(project_dir).parts
        )
    ]
    total = sum(f.stat().st_size for f in files)
    if total > 30 * 1024**2:
        raise ValueError(f"讲解片工程过大（{total / 1024**2:.1f} MiB），请勿把大渲染产物放在工程目录内")
    with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(f, f.relative_to(project_dir).as_posix())
    return film, hashlib.sha256(Path(output_zip).read_bytes()).hexdigest()


def narration_missing(project_dir, film):
    vo = film.get("voiceover", {}).get("dir", "voiceover")
    langs = film.get("languages", ["zh"])
    return any(
        not (Path(project_dir) / vo / lang / f"{shot['id']}.mp3").exists()
        for shot in film["shots"]
        if shot.get("narration")
        for lang in langs
    )


def spoken_english_words(film):
    """Latin words (2+ letters) the narration would still contain after Kokoro's acronym and lexicon rewrites."""
    import re
    import tts_kokoro
    lexicon = film.get("voiceover", {}).get("lexicon") or {}
    words = set()
    for shot in film.get("shots", []):
        for lang in film.get("languages", ["zh"]):
            say = tts_kokoro.narration_parts(shot.get("narration") or "", lang)[0]
            words.update(re.findall(r"[A-Za-z]{2,}", tts_kokoro.normalize_kokoro_text(say, lexicon)))
    return sorted(words)


def resolve_tts(tts, film, azure_key, gpu):
    """Pick the TTS engine. Explicit choices are honoured; `auto` never silently falls back to Kokoro for English."""
    if tts != "auto":
        return tts
    if azure_key:
        return "azure"
    english = spoken_english_words(film)
    if not english:
        return "kokoro"
    if gpu:
        return "cosyvoice"
    raise RuntimeError(
        f"旁白含英文词（{', '.join(english[:8])}），Kokoro zm_yunxi 读不准英文，auto 不会静默退回它。"
        "请改用 --tts cosyvoice（会起 GPU 会话，L4）或 --gpu L4，或接受英文读不准而显式写 --tts kokoro，"
        "也可设置 Azure Speech 密钥。"
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project", type=Path, help="Local motion-use project directory")
    ap.add_argument("--out", type=Path, required=True, help="Local directory for finished deliverables")
    ap.add_argument("--session", default="h3-explainer", help="Colab CLI session name")
    ap.add_argument("--no-high-mem", action="store_true", help="Use standard CPU instead of high-RAM CPU")
    ap.add_argument("--target-mb", type=float, default=5.0)
    ap.add_argument("--region", default="japanwest")
    ap.add_argument("--tts", choices=("auto", "kokoro", "azure", "cosyvoice"), default="auto", help="TTS backend when voiceover is missing (default: auto -> Azure if key set; else Kokoro-82M for pure Chinese; CosyVoice2 (GPU) when the narration has English words; errors if no GPU)")
    ap.add_argument("--gpu", default=None, help="GPU accelerator for the session (e.g. L4). --tts cosyvoice defaults to L4")
    ap.add_argument("--tts-voice", default="zm_yunxi", help="Kokoro voice id when --tts uses kokoro (default: zm_yunxi)")
    ap.add_argument("--azure-key-env", default="AZURE_SPEECH_KEY", help="Local env var holding Azure Speech key if narration is missing")
    ap.add_argument("--archive-drive", default=None, help="Relative Drive version folder path under cache root (must not exist yet)")
    ap.add_argument("--keep", action="store_true", help="Keep Colab session alive after completion")
    ap.add_argument("--cli-config", type=Path, default=DEFAULT_CLI_CONFIG)
    ap.add_argument("--auth", choices=("oauth2", "adc"), default=None)
    args = ap.parse_args()

    project_dir = args.project.resolve()
    name = project_dir.name
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    run_id = uuid.uuid4().hex[:10]
    remote_root = f"/content/h3-explainer-{run_id}"
    cli = ColabCLI(config_path=args.cli_config, auth=args.auth)

    with tempfile.TemporaryDirectory(prefix="colab-h3-explainer-") as tmp:
        bundle = Path(tmp) / f"{name}.zip"
        film, bundle_sha = pack_project(project_dir, bundle)
        needs_tts = narration_missing(project_dir, film)
        azure_key = os.environ.get(args.azure_key_env, "").strip() if (needs_tts and args.tts in ("auto", "azure")) else ""
        if needs_tts and args.tts == "azure" and not azure_key:
            raise RuntimeError(
                f"工程缺少旁白音频且 --tts=azure，但本地环境变量 {args.azure_key_env} 未设置。"
                "请设置该环境变量、改用 --tts kokoro，或先在本机完成 motion-use voiceover。"
            )
        gpu = args.gpu or ("L4" if args.tts == "cosyvoice" else None)
        tts = resolve_tts(args.tts, film, azure_key, gpu) if needs_tts else args.tts
        if tts == "cosyvoice" and not gpu:
            gpu = "L4"
        if needs_tts and tts == "cosyvoice":
            print("[colab-h3] 将使用 CosyVoice2-0.5B（GPU %s，中英混读）合成旁白" % gpu)
        elif needs_tts and tts == "kokoro":
            print(f"[colab-h3] 将使用 Kokoro-82M ({args.tts_voice}) 合成旁白（仅适合纯中文）")

        print(f"[colab-h3] 打包完成：{bundle.name} ({bundle.stat().st_size / 1024:.1f} KiB, sha256={bundle_sha[:12]}…)")
        created = cli.ensure_session(args.session, gpu=gpu, high_mem=not args.no_high_mem and not gpu)
        print(f"[colab-h3] Colab 会话 {args.session} ({'新建' if created else '复用热机'})")

        try:
            cli.exec_code(
                args.session,
                f"from pathlib import Path\n"
                f"for sub in ('scripts', 'project', 'out'):\n"
                f"    (Path({remote_root!r}) / sub).mkdir(parents=True, exist_ok=True)\n",
            )
            cli.upload(args.session, bundle, f"{remote_root}/project.zip")
            scripts_to_upload = ["render_explainer.py", "tts_kokoro.py", "tts_cosyvoice.py", "finish_video.py", "storyboard.py"]
            restore_models = tts != "azure"
            if args.archive_drive or restore_models:
                scripts_to_upload.append("drive_cache.py")
            if args.archive_drive:
                scripts_to_upload.append("archive_drive.py")
            for script_name in scripts_to_upload:
                cli.upload(args.session, HERE / script_name, f"{remote_root}/scripts/{script_name}")

            remote_az_key = None
            if azure_key:
                remote_az_key = f"/content/.colab-h3-az-{run_id}"
                cli.upload_secret(args.session, azure_key, remote_az_key)

            remote_drive_token = None
            cache_id = None
            if args.archive_drive:
                cache_id = drive_cache_id_from_config()
                remote_drive_token = f"/content/.colab-h3-drive-{run_id}"
                cli.upload_secret(args.session, mint_drive_access_token(), remote_drive_token)

            remote_model_token = None
            if restore_models:
                cache_id = cache_id or drive_cache_id_from_config()
                remote_model_token = f"/content/.colab-h3-models-{run_id}"
                cli.upload_secret(args.session, mint_drive_access_token(), remote_model_token)

            render_code = f"""
import hashlib, subprocess, sys, zipfile
from pathlib import Path

root = Path({remote_root!r})
bundle = root / "project.zip"
assert hashlib.sha256(bundle.read_bytes()).hexdigest() == {bundle_sha!r}, "project.zip SHA-256 mismatch"
project = root / "project" / {name!r}
project.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(bundle) as zf:
    zf.extractall(project)

out = root / "out"
cmd = [
    sys.executable, str(root / "scripts" / "render_explainer.py"),
    str(project), str(out),
    "--target-mb", {str(args.target_mb)!r},
    "--region", {args.region!r},
    "--tts", {tts!r},
    "--tts-voice", {args.tts_voice!r},
]
if {remote_az_key!r}:
    cmd.extend(["--azure-key-file", {remote_az_key!r}])
if {remote_model_token!r}:
    cmd.extend(["--drive-token-file", {remote_model_token!r}, "--drive-root", {cache_id!r}])
subprocess.run(cmd, check=True)

video = out / f"{name}.mp4"
poster = out / f"{name}.png"
duration = float(subprocess.check_output(
    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
    text=True,
))
subprocess.run(
    ["ffmpeg", "-v", "error", "-y", "-ss", f"{{duration * 0.75:.2f}}", "-i", str(video), "-frames:v", "1", str(poster)],
    check=True,
)
"""
            if args.archive_drive:
                render_code += f"""
archive_files = [
    str(out / f"{name}.mp4"),
    str(out / f"{name}.png"),
    str(out / f"{name}-分镜.jpg"),
    str(out / f"{name}-验收记录.json"),
    str(out / f"{name}-film.json"),
    str(bundle),
]
subprocess.run([
    sys.executable, str(root / "scripts" / "archive_drive.py"),
    "--api",
    "--folder-path", {args.archive_drive!r},
    "--cache-id", {cache_id!r},
    "--token-file", {remote_drive_token!r},
    *archive_files,
], check=True)
"""
            cli.run_detached(args.session, render_code, remote_root)

            deliverables = [
                f"{name}.mp4",
                f"{name}.png",
                f"{name}-分镜.jpg",
                f"{name}-验收记录.json",
                f"{name}-film.json",
            ]
            for filename in deliverables:
                for attempt in range(3):
                    try:
                        cli.download(args.session, f"{remote_root}/out/{filename}", out_dir / filename)
                        break
                    except RuntimeError:
                        if attempt == 2:
                            raise
            print(f"[colab-h3] 成片已下载到：{out_dir}")
        finally:
            if not args.keep:
                print(f"[colab-h3] 正在释放 Colab 会话 {args.session}…")
                cli.stop(args.session)
            else:
                print(f"[colab-h3] 已按 --keep 保留会话 {args.session}（记得用完执行 colab stop -s {args.session}）")


if __name__ == "__main__":
    main()
