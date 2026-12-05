"""Render one motion-use project on a Colab CPU runtime: voiceover, retime, render, finish, storyboard.

Usage in a Colab cell (the project directory may sit on the mounted Drive):
  runpy.run_path("render_explainer.py", run_name="__main__")  # with sys.argv set, or
  python3 render_explainer.py PROJECT OUT_DIR [--target-mb 5] [--region japanwest]
Reads AZURE_SPEECH_KEY from Colab Secrets only when narration clips are missing. Prints EXPLAINER-DONE.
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
        raise RuntimeError(f"{cmd[0:2]} failed: {(result.stdout + result.stderr)[-2000:]}")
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("out")
    ap.add_argument("--target-mb", type=float, default=5.0)
    ap.add_argument("--region", default="japanwest")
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
        from google.colab import userdata
        env["AZURE_SPEECH_KEY"] = userdata.get("AZURE_SPEECH_KEY")
        step("voiceover")
        run([BIN, "voiceover", "."], cwd=work, env=env)
        env.pop("AZURE_SPEECH_KEY")
        # Keep the generated clips next to the source so a re-render does not pay for speech again.
        shutil.copytree(work / "voiceover", source / "voiceover", dirs_exist_ok=True)
    step("retime")
    proposal = work / "film.retimed.json"
    proposal.unlink(missing_ok=True)
    run([BIN, "retime", ".", "--out", proposal.name], cwd=work, env=env)
    shutil.copy2(work / "film.json", work / "film.authored.json")
    shutil.copy2(proposal, work / "film.json")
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
