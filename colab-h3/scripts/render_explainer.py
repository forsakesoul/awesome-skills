"""Render one motion-use project on a Colab CPU runtime: voiceover, retime, render, finish, storyboard.

Usage in Colab (notebook cell or headless google-colab-cli):
  runpy.run_path("render_explainer.py", run_name="__main__")  # with sys.argv set, or
  python3 render_explainer.py PROJECT OUT_DIR [--target-mb 5] [--region japanwest] [--azure-key-file PATH]
Reads AZURE_SPEECH_KEY only when narration clips are missing (prefers --azure-key-file
deleted on read, then AZURE_SPEECH_KEY env, then Colab Secrets). Prints EXPLAINER-DONE.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BIN = shutil.which("motion-use") or "/root/.local/bin/motion-use"
CHROME_LIBS = ("libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 libatspi2.0-0 "
               "libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2t64")
T0 = time.time()


def step(message):
    print(f"[{time.time() - T0:7.1f}s] {message}", flush=True)


def run(cmd, cwd=None, env=None):
    result = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if result.returncode:
        output = result.stdout + result.stderr
        # motion-use prints the decisive "error ..." line after per-clip progress; lead with it.
        errors = " | ".join(line.strip() for line in output.splitlines() if line.lstrip().startswith("error"))
        raise RuntimeError(f"{Path(str(cmd[1])).name} failed: {errors}\n{output[-2000:]}")
    return result.stdout


def ensure_tools():
    if not Path(BIN).exists():
        subprocess.run(f"apt-get update -qq && apt-get install -y -qq {CHROME_LIBS}", shell=True, check=True,
                       stdout=subprocess.DEVNULL)
        subprocess.run("curl -fsSL https://raw.githubusercontent.com/leeguooooo/motion-use/main/install.sh | sh",
                       shell=True, check=True, stdout=subprocess.DEVNULL)
    return run([BIN, "--version"]).strip()


def narration_missing(project):
    film = json.loads((project / "film.json").read_text())
    vo = film.get("voiceover", {}).get("dir", "voiceover")
    langs = film.get("languages", ["zh"])
    return any(not (project / vo / lang / f"{shot['id']}.mp3").exists()
               for shot in film["shots"] if shot.get("narration") for lang in langs)


def windows(film):
    t, spans = 0.0, []
    for shot in film["shots"]:
        start = float(shot.get("start", t))
        end = float(shot["end"]) if isinstance(shot.get("end"), (int, float)) else start + 8.0
        spans.append((start, end))
        t = end
    return spans


def detach_events(path):
    """retime refuses absolute-time audio; keep each event's position relative to its shot instead."""
    film = json.loads(path.read_text())
    events = film.pop("audio", [])
    spans = windows(film)
    for event in events:
        at = float(event.get("start", 0))
        index = next((i for i, (s, e) in enumerate(spans) if s <= at < e), len(spans) - 1)
        s, e = spans[index]
        event["_shot"], event["_ratio"] = index, min(max((at - s) / max(e - s, 1e-6), 0), 1)
    path.write_text(json.dumps(film, ensure_ascii=False, indent=2))
    return events


def attach_events(path, events):
    if not events:
        return
    film = json.loads(path.read_text())
    spans = windows(film)
    for event in events:
        s, e = spans[min(event.pop("_shot"), len(spans) - 1)]
        event["start"] = round(s + event.pop("_ratio") * (e - s), 2)
    film["audio"] = events
    path.write_text(json.dumps(film, ensure_ascii=False, indent=2))


def read_azure_key(key_file=None, required=True):
    if key_file:
        path = Path(key_file)
        value = path.read_text(encoding="utf-8").strip()
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        if value:
            return value
    env_key = os.environ.get("AZURE_SPEECH_KEY", "").strip()
    if env_key:
        return env_key
    try:
        from google.colab import userdata
        secret_val = (userdata.get("AZURE_SPEECH_KEY") or "").strip()
        if secret_val:
            return secret_val
    except Exception:
        if required:
            raise
    if required:
        raise RuntimeError("AZURE_SPEECH_KEY not configured")
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("out")
    ap.add_argument("--target-mb", type=float, default=5.0)
    ap.add_argument("--region", default="japanwest")
    ap.add_argument("--azure-key-file", default=None)
    ap.add_argument("--tts", choices=("auto", "kokoro", "azure", "cosyvoice"), default="auto")
    ap.add_argument("--tts-voice", default="zm_yunxi")
    ap.add_argument("--kokoro-model-dir", default=None)
    ap.add_argument("--drive-token-file", default=None)
    ap.add_argument("--drive-root", default=None)
    a = ap.parse_args()
    source, out = Path(a.project), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    # Work on a local copy: Drive FUSE is slow for thousands of frame writes.
    work = Path("/content/explainer-work") / source.name
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(source, work, ignore=shutil.ignore_patterns("out", "review", ".motion-use*"))
    step("tools " + ensure_tools())

    env = dict(os.environ, PATH="/root/.local/bin:" + os.environ["PATH"], AZURE_SPEECH_REGION=a.region)
    if narration_missing(work):
        use_azure = a.tts == "azure"
        az_key = ""
        if a.tts in ("auto", "azure"):
            az_key = read_azure_key(a.azure_key_file, required=use_azure)
        elif a.azure_key_file:
            Path(a.azure_key_file).unlink(missing_ok=True)
        if not az_key and a.drive_token_file and a.drive_root:
            # Local models come from the user's Drive cache, not a fresh Hugging Face pull.
            import drive_cache
            api = drive_cache.open_drive_from_token(token_file=a.drive_token_file)
            step("restore Kokoro-82M from Drive")
            a.kokoro_model_dir = drive_cache.restore_tts(api, a.drive_root, "Kokoro-82M")
            env["KOKORO_MODEL_DIR"] = a.kokoro_model_dir
            if a.tts == "cosyvoice":
                step("restore CosyVoice2-0.5B from Drive")
                env["COSYVOICE_MODEL_DIR"] = drive_cache.restore_tts(api, a.drive_root, "CosyVoice2-0.5B")
        elif a.drive_token_file:
            Path(a.drive_token_file).unlink(missing_ok=True)
        if az_key:
            env["AZURE_SPEECH_KEY"] = az_key
            step("voiceover (azure)")
            run([BIN, "voiceover", "."], cwd=work, env=env)
            env.pop("AZURE_SPEECH_KEY", None)
        elif a.tts == "cosyvoice":
            import tts_cosyvoice
            step("voiceover (cosyvoice2)")
            # Same command-bridge manifest trick as Kokoro; the bridge batches every clip into one model load.
            film_path = work / "film.json"
            film = json.loads(film_path.read_text(encoding="utf-8"))
            film["voiceover"] = {**film.get("voiceover", {}), **tts_cosyvoice.command_voiceover(
                tts_cosyvoice.ensure_cosyvoice_python(), film.get("languages", ["zh"]))}
            film_path.write_text(json.dumps(film, ensure_ascii=False, indent=2), encoding="utf-8")
            os.environ.update({k: env[k] for k in ("KOKORO_MODEL_DIR", "COSYVOICE_MODEL_DIR") if k in env})
            step(f"cosyvoice prewarm ({tts_cosyvoice.prewarm_cache(work)} clips)")
            run([BIN, "voiceover", ".", "--allow-code"], cwd=work, env=env)
        else:
            import tts_kokoro
            step(f"voiceover (kokoro:{a.tts_voice})")
            # Run Kokoro as motion-use's command bridge so the clips get a narration manifest
            # (retime refuses unmanifested audio) and film.json records the voice actually used.
            film_path = work / "film.json"
            film = json.loads(film_path.read_text(encoding="utf-8"))
            film["voiceover"] = {**film.get("voiceover", {}), **tts_kokoro.command_voiceover(
                tts_kokoro.ensure_kokoro_python(), a.tts_voice, film.get("languages", ["zh"]))}
            film_path.write_text(json.dumps(film, ensure_ascii=False, indent=2), encoding="utf-8")
            if a.kokoro_model_dir:
                env["KOKORO_MODEL_DIR"] = a.kokoro_model_dir
            run([BIN, "voiceover", ".", "--allow-code"], cwd=work, env=env)
        # Keep the generated clips next to the source so a re-render does not pay for speech again.
        shutil.copytree(work / "voiceover", source / "voiceover", dirs_exist_ok=True)
    elif a.azure_key_file:
        Path(a.azure_key_file).unlink(missing_ok=True)
    step("retime")
    shutil.copy2(work / "film.json", work / "film.authored.json")
    events = detach_events(work / "film.json")
    proposal = work / "film.retimed.json"
    proposal.unlink(missing_ok=True)
    run([BIN, "retime", ".", "--out", proposal.name], cwd=work, env=env)
    shutil.copy2(proposal, work / "film.json")
    attach_events(work / "film.json", events)
    step("render")
    run([BIN, "render", ".", "--allow-code", "--quality", "high", "--no-normalize", "--no-asr", "--json"],
        cwd=work, env=env)
    rendered = max((work / "out").glob("*.mp4"), key=lambda p: p.stat().st_mtime)
    name = source.name
    video, sheet = out / f"{name}.mp4", out / f"{name}-分镜.jpg"
    step("finish")
    finish = run([sys.executable, str(HERE / "finish_video.py"), str(rendered), str(video),
                  "--target-mb", str(a.target_mb)])
    font = next(Path("/root/.local/share/motion-use").rglob("NotoSansSC*.ttf"), None)
    run([sys.executable, str(HERE / "storyboard.py"), str(video), str(work / "film.json"), str(sheet),
         "--title", f"{name} · 关键帧分镜（取自成片）"] + (["--font", str(font)] if font else []))
    verify = subprocess.run([BIN, "verify", str(video), "--json"], capture_output=True, text=True).stdout
    record = {"source": name, "finish": json.loads(finish), "motion_use": ensure_tools()}
    try:
        record["verify"] = json.loads(verify)
    except ValueError:
        record["verify_raw"] = verify[-2000:]
    (out / f"{name}-验收记录.json").write_text(json.dumps(record, ensure_ascii=False, indent=1))
    shutil.copy2(work / "film.json", out / f"{name}-film.json")
    step("EXPLAINER-DONE " + str(video))
    return video, sheet


if __name__ == "__main__":
    main()
