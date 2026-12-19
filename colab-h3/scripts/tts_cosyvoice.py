"""Synthesize motion-use voiceover clips with CosyVoice2-0.5B zero-shot (Chinese/English code-switching, GPU).

Apache-2.0 code and weights (FunAudioLLM). Needs a Colab GPU session (L4 is enough). The reference voice is a
pure-Chinese Kokoro zm_yunxi sentence generated on demand, so no third-party recording or TTS-service output is
used as a prompt. Clips are raw 24 kHz mono MP3; finish_video.py does the loudness normalization.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import tts_kokoro

MODEL_REPO = "FunAudioLLM/CosyVoice2-0.5B"
CODE_REPO = "https://github.com/FunAudioLLM/CosyVoice.git"
CODE_DIR = Path("/content/CosyVoice")
DEFAULT_VENV = Path("/content/venvs/cosyvoice")
DRIVE_CACHE = Path("/content/drive/MyDrive/TTS-Model-Cache/CosyVoice2-0.5B")
LOCAL_MODEL = Path("/content/.cosyvoice2-0.5b")
CLIP_CACHE = Path("/content/.cosyvoice-clips")
REF_DIR = Path("/content/.cosyvoice-ref")
# 8-12 s of pure Chinese: the prompt audio and its exact transcript.
REF_TEXT = "在项目目录里打开终端，运行命令，旁边就会拆出两个窗格，分别负责发出请求和完成任务。"

# CosyVoice's pinned requirements minus training/serving extras (deepspeed, tensorrt, gradio, fastapi, grpc).
PIP_PACKAGES = [
    "torch==2.3.1", "torchaudio==2.3.1", "numpy==1.26.4", "gdown==5.1.0", "conformer==0.3.2", "diffusers==0.29.0",
    "hydra-core==1.3.2", "HyperPyYAML==1.2.3", "inflect==7.3.1", "librosa==0.10.2", "lightning==2.2.4",
    "omegaconf==2.3.0", "onnx==1.16.0", "onnxruntime-gpu==1.18.0", "openai-whisper==20231117",
    "protobuf==4.25", "pyarrow==18.1.0", "pydantic==2.7.0", "pyworld==0.3.4", "rich==13.7.1",
    "soundfile==0.12.1", "transformers==4.51.3", "x-transformers==2.11.24", "wetext==0.0.4", "wget==3.2",
    "matplotlib==3.7.5", "huggingface_hub", "setuptools<81",
]


def _can_import(python_bin: str) -> bool:
    code = f"import sys; sys.path[:0]=['{CODE_DIR}','{CODE_DIR}/third_party/Matcha-TTS']; import cosyvoice, torch"
    return subprocess.run([python_bin, "-c", code], capture_output=True).returncode == 0


def ensure_cosyvoice_python(venv_dir: Path = DEFAULT_VENV) -> str:
    """Return a Python with CosyVoice's dependencies; clones the code (with Matcha-TTS) on first use."""
    if not shutil.which("sox"):
        subprocess.run("apt-get update -qq && apt-get install -y -qq sox libsox-dev ffmpeg",
                       shell=True, check=True, stdout=subprocess.DEVNULL)
    if not CODE_DIR.exists():
        subprocess.run(["git", "clone", "--depth", "1", "--recursive", "--shallow-submodules", CODE_REPO, str(CODE_DIR)],
                       check=True)
    venv_py = venv_dir / "bin" / "python"
    if venv_py.exists() and _can_import(str(venv_py)):
        return str(venv_py)
    venv_dir.parent.mkdir(parents=True, exist_ok=True)
    if not venv_py.exists():
        subprocess.run(["uv", "venv", "--python", "3.10", str(venv_dir)], check=True)
    subprocess.run(["uv", "pip", "install", "--python", str(venv_py),
                    "--extra-index-url", "https://download.pytorch.org/whl/cu121", *PIP_PACKAGES], check=True)
    return str(venv_py)


def ensure_model(model_dir: str | None = None) -> str:
    """Weights: explicit dir (restored from the Drive cache ZIP), then the mounted Drive cache.

    Never pulls from Hugging Face: the user keeps these weights in Drive and re-downloading wastes
    time and units. Set COLAB_H3_ALLOW_HF=1 only for a machine with no Drive cache at all."""
    for cand in (model_dir, DRIVE_CACHE):
        if cand and (Path(cand) / "llm.pt").exists():
            return str(cand)
    if os.environ.get("COLAB_H3_ALLOW_HF") != "1":
        raise RuntimeError("CosyVoice2 weights not found in the Drive cache; restore TTS-Model-Cache/CosyVoice2-0.5B.zip "
                           "(drive_cache.restore_tts) instead of downloading again")
    from huggingface_hub import snapshot_download
    return snapshot_download(repo_id=MODEL_REPO, local_dir=str(LOCAL_MODEL))


def ensure_reference() -> tuple[str, str]:
    """Pure-Chinese Kokoro zm_yunxi prompt (16 kHz wav) and its transcript."""
    wav = REF_DIR / "ref.wav"
    if not wav.exists():
        REF_DIR.mkdir(parents=True, exist_ok=True)
        mp3 = REF_DIR / "ref.mp3"
        payload = REF_DIR / "payload.json"
        payload.write_text(json.dumps({"voice": tts_kokoro.DEFAULT_VOICE, "speed": 1.0, "model_dir": os.environ.get("KOKORO_MODEL_DIR"),
                                       "clips": [{"shot_id": "ref", "text": REF_TEXT, "out_mp3": str(mp3)}]},
                                      ensure_ascii=False), encoding="utf-8")
        subprocess.run([tts_kokoro.ensure_kokoro_python(), str(Path(tts_kokoro.__file__)), "--worker", str(payload)],
                       check=True)
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp3),
                        "-ar", "16000", "-ac", "1", str(wav)], check=True)
    return str(wav), REF_TEXT


def clip_key(say: str, lexicon: dict | None, voice_tag: str = "zs") -> str:
    return hashlib.sha1(json.dumps([say, lexicon or {}, voice_tag], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _worker_main(payload_path: str) -> None:
    cfg = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    sys.path[:0] = [str(CODE_DIR), str(CODE_DIR / "third_party" / "Matcha-TTS")]
    import torch
    import torchaudio
    from cosyvoice.cli.cosyvoice import CosyVoice2

    cv = CosyVoice2(cfg["model_dir"], load_jit=False, load_trt=False, fp16=True)
    prompt = cfg["ref_wav"]  # CosyVoice loads the prompt itself; it takes a file path, not a tensor
    for item in cfg["clips"]:
        torch.manual_seed(int(cfg.get("seed", 0)))
        text = tts_kokoro.apply_text_lexicon(item["text"], item.get("lexicon")).replace("\n", " ").strip()
        chunks = [out["tts_speech"] for out in
                  cv.inference_zero_shot(text, cfg["ref_text"], prompt, stream=False, speed=float(cfg.get("speed", 1.0)))]
        if not chunks:
            raise RuntimeError(f"CosyVoice generated empty audio for shot {item['shot_id']}")
        out_mp3 = Path(item["out_mp3"])
        out_mp3.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_path = tmp.name
        try:
            torchaudio.save(wav_path, torch.cat(chunks, dim=1), cv.sample_rate)
            subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", wav_path,
                            "-ar", "24000", "-ac", "1", "-b:a", "128k", str(out_mp3)], check=True)
        finally:
            Path(wav_path).unlink(missing_ok=True)


def synthesize_clips(clips: list[dict], *, speed: float = 1.0, model_dir: str | None = None) -> None:
    """clips: [{shot_id, text(say), lexicon, out_mp3}]. One model load for all of them."""
    if not clips:
        return
    py = ensure_cosyvoice_python()
    ref_wav, ref_text = ensure_reference()
    payload = {"model_dir": ensure_model(model_dir), "ref_wav": ref_wav, "ref_text": ref_text,
               "speed": speed, "clips": clips}
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as fp:
        json.dump(payload, fp, ensure_ascii=False)
        payload_path = fp.name
    try:
        subprocess.run([py, str(Path(__file__).resolve()), "--worker", payload_path], check=True)
    finally:
        Path(payload_path).unlink(missing_ok=True)


def synthesize_project_voiceover(project_dir: Path, speed: float = 1.0, model_dir: str | None = None) -> int:
    missing = tts_kokoro.collect_missing_clips(project_dir)
    synthesize_clips(missing, speed=speed, model_dir=model_dir)
    return len(missing)


def prewarm_cache(project_dir: Path, first_text: str | None = None, rate: str = "+0%") -> int:
    """Batch-synthesize every film.json clip into CLIP_CACHE with one model load.

    Run it before `motion-use voiceover`: a cold first bridge call (venv, weights, model load, every
    clip) outlasts motion-use's per-clip command timeout and fails with ETIMEDOUT."""
    try:
        film = json.loads((Path(project_dir) / "film.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        film = {}
    lexicon = film.get("voiceover", {}).get("lexicon") or {}
    texts = [first_text] if first_text else []
    for shot in film.get("shots", []):
        for lang in film.get("languages", ["zh"]):
            texts.append(tts_kokoro.narration_parts(shot.get("narration") or "", lang)[0])
    todo, seen = [], set()
    for say in texts:
        k = clip_key(say, lexicon)
        if say and k not in seen and not (CLIP_CACHE / f"{k}.mp3").exists():
            seen.add(k)
            todo.append({"shot_id": k, "text": say, "lexicon": lexicon, "out_mp3": str(CLIP_CACHE / f"{k}.mp3")})
    rate = str(rate or "+0%").strip().rstrip("%")
    synthesize_clips(todo, speed=1.0 + float(rate) / 100, model_dir=os.environ.get("COSYVOICE_MODEL_DIR"))
    return len(todo)


def _bridge_main() -> None:
    """motion-use `engine: "command"` bridge: copies the clip from CLIP_CACHE, synthesizing the batch if missing."""
    req = json.loads(sys.stdin.read())
    key = clip_key(req["text"], tts_kokoro._project_lexicon())
    cached = CLIP_CACHE / f"{key}.mp3"
    if not cached.exists():
        prewarm_cache(Path("."), req["text"], req.get("rate") or "+0%")
    Path(req["output"]).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cached, req["output"])


def command_voiceover(python_bin: str, langs: list[str]) -> dict:
    return {
        "engine": "command",
        "command": [python_bin, str(Path(__file__).resolve()), "--bridge"],
        "model": MODEL_REPO,
        "voices": {lang: "cosyvoice2-zero-shot" for lang in langs},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project", nargs="?", type=Path)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--model-dir", default=None)
    ap.add_argument("--worker", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--bridge", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.bridge:
        _bridge_main()
    elif args.worker:
        _worker_main(args.worker)
    elif args.project:
        n = synthesize_project_voiceover(args.project.resolve(), speed=args.speed, model_dir=args.model_dir)
        print(f"cosyvoice voiceover synthesized: {n} clip(s)")
    else:
        ap.error("project directory is required")


if __name__ == "__main__":
    main()
