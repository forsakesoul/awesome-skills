"""Synthesize missing motion-use voiceover clips with Kokoro-82M (default: zm_yunxi).

Designed for Colab CPU or local CPU without any cloud TTS API key.
Outputs 24 kHz mono MP3 clips at raw Kokoro loudness (~-25 LUFS) so
finish_video.py can apply linear EBU R128 normalization (-18 LUFS).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_VOICE = "zm_yunxi"
DEFAULT_DRIVE_CACHE = Path("/content/drive/MyDrive/TTS-Model-Cache/Kokoro-82M")
DEFAULT_VENV = Path("/content/venvs/kokoro")

_LEXICON_REPLACEMENTS = (
    (r"\bAPI\b", "诶批艾"),
    (r"\bGPU\b", "吉批优"),
    (r"\bCPU\b", "西批优"),
    (r"\bTTS\b", "梯梯艾斯"),
    (r"\bCLI\b", "西艾尔艾"),
    (r"(?<=\d)\s*GB\b", " 吉比"),
    (r"\bGB\b", "吉比"),
    (r"(?<=\d)\s*MB\b", " 兆比"),
    (r"\bMB\b", "兆比"),
)


def narration_parts(raw, lang: str) -> tuple[str, str]:
    """Return (say, text) for one shot's narration: `say` is spoken, `text` is shown as subtitle.

    Accepts a plain string, {"say","text"}, or the per-language dict of either.
    """
    if isinstance(raw, dict) and not ({"say", "text"} & raw.keys()):
        raw = raw.get(lang) or ""
    if isinstance(raw, dict):
        text = (raw.get("text") or "").strip()
        return (raw.get("say") or text).strip(), text
    raw = (raw or "").strip()
    return raw, raw


def split_lexicon(lexicon: dict | None) -> tuple[dict, dict]:
    """Split `voiceover.lexicon` into (text replacements, IPA table).

    A value wrapped in slashes (`"/hˈɜɹdəɹ/"`) is a misaki phoneme string used as-is for that English word or
    phrase; any other value replaces the word in the spoken text. IPA keys are case-insensitive.
    """
    text, ipa = {}, {}
    for word, value in (lexicon or {}).items():
        if len(value) > 2 and value.startswith("/") and value.endswith("/"):
            ipa[word.casefold()] = value[1:-1]
        else:
            text[word] = value
    return text, ipa


def make_en_callable(g2p, ipa: dict):
    """Wrap an English G2P so words/phrases in `ipa` bypass it. misaki hands over each run of English words."""
    def call(segment: str) -> str:
        words = segment.split()
        hits, i = [], 0  # (start, end, phonemes) of the longest IPA phrase at each position
        while i < len(words):
            for j in range(len(words), i, -1):
                key = " ".join(words[i:j]).casefold()
                if key in ipa:
                    hits.append((i, j, ipa[key]))
                    i = j - 1
                    break
            i += 1
        if not hits:
            return g2p(segment)
        out, pos = [], 0
        for start, end, phonemes in hits:
            if start > pos:
                out.append(g2p(" ".join(words[pos:start])))
            out.append(phonemes)
            pos = end
        if pos < len(words):
            out.append(g2p(" ".join(words[pos:])))
        return " ".join(out)
    return call


def apply_text_lexicon(text: str, lexicon: dict | None) -> str:
    """Replace whole words from `voiceover.lexicon` (longest key first); IPA entries are not text replacements."""
    replacements, _ = split_lexicon(lexicon)
    for word in sorted(replacements, key=len, reverse=True):
        text = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])", replacements[word], text)
    return text


def normalize_kokoro_text(text: str, lexicon: dict | None = None) -> str:
    """Adapt Chinese technical narration for misaki[zh] + Kokoro-82M.

    0. Apply the project's `voiceover.lexicon` (longest key first) to the spoken text only.
    1. Replace uppercase English acronyms/units that misaki[zh] leaves as raw ASCII.
    2. Insert newlines after Chinese sentence-ending punctuation so KPipeline
       (which splits on \\n+) processes one sentence at a time without truncating.
    """
    out = (text or "").strip()
    if not out:
        return ""
    out = apply_text_lexicon(out, lexicon)
    for pattern, repl in _LEXICON_REPLACEMENTS:
        out = re.sub(pattern, repl, out)
    out = re.sub(r"([。！？；])(?!\s*\n)", r"\1\n", out)
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    return "\n".join(lines)


def collect_missing_clips(project_dir: Path) -> list[dict]:
    """Return missing narration clip specs from film.json."""
    film = json.loads((project_dir / "film.json").read_text(encoding="utf-8"))
    vo_dir = film.get("voiceover", {}).get("dir", "voiceover")
    langs = film.get("languages", ["zh"])
    lexicon = film.get("voiceover", {}).get("lexicon") or {}
    missing = []
    for shot in film.get("shots", []):
        raw = shot.get("narration") or ""
        for lang in langs:
            # motion-use stores narration per language ({"zh": "..."}); a bare string applies to every language.
            narration = narration_parts(raw, lang)[0]
            if not narration:
                continue
            out_mp3 = project_dir / vo_dir / lang / f"{shot['id']}.mp3"
            if not out_mp3.exists():
                missing.append({
                    "shot_id": shot["id"],
                    "lang": lang,
                    "text": narration,
                    "lexicon": lexicon,
                    "out_mp3": str(out_mp3),
                })
    return missing


def _can_import_kokoro(python_bin: str) -> bool:
    res = subprocess.run(
        [python_bin, "-c", "import kokoro, soundfile, misaki.en"],
        capture_output=True,
        text=True,
    )
    return res.returncode == 0


SPACY_MODEL_WHL = ("https://github.com/explosion/spacy-models/releases/download/"
                   "en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl")


def _ensure_spacy_model(py: str) -> str:
    """misaki's English G2P needs en_core_web_sm; its own auto-install can land in the wrong interpreter."""
    probe = subprocess.run([py, "-c", "import spacy; spacy.load('en_core_web_sm')"], capture_output=True)
    if probe.returncode != 0:
        if shutil.which("uv"):
            subprocess.run(["uv", "pip", "install", "--python", py, SPACY_MODEL_WHL], check=True)
        else:
            subprocess.run([py, "-m", "pip", "install", "-q", SPACY_MODEL_WHL], check=True)
    return py


def ensure_kokoro_python(venv_dir: Path = DEFAULT_VENV) -> str:
    """Return a Python executable with kokoro + misaki[zh,en] + soundfile installed."""
    # espeak-ng is the English G2P fallback for mixed Chinese/English text; required even if kokoro is installed.
    if not shutil.which("espeak-ng") or not shutil.which("ffmpeg"):
        subprocess.run(
            "apt-get update -qq && apt-get install -y -qq espeak-ng ffmpeg",
            shell=True,
            check=True,
            stdout=subprocess.DEVNULL,
        )

    if _can_import_kokoro(sys.executable):
        return _ensure_spacy_model(sys.executable)
    venv_py = venv_dir / "bin" / "python"
    if venv_py.exists() and _can_import_kokoro(str(venv_py)):
        return _ensure_spacy_model(str(venv_py))

    venv_dir.parent.mkdir(parents=True, exist_ok=True)
    if not venv_py.exists():
        if shutil.which("uv"):
            subprocess.run(["uv", "venv", "--python", "3.11", str(venv_dir)], check=True)
        else:
            subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)

    # torch 2.16 dropped torch.jit.script, which spacy-curated-transformers (misaki[en]) still calls at import.
    pkgs = ["kokoro>=0.9.4", "misaki[zh,en]", "soundfile", "numpy", "huggingface_hub", "torch<2.16"]
    if shutil.which("uv"):
        subprocess.run(["uv", "pip", "install", "--python", str(venv_py), *pkgs], check=True)
    else:
        subprocess.run([str(venv_py), "-m", "pip", "install", "-q", *pkgs], check=True)
    return _ensure_spacy_model(str(venv_py))


def _project_lexicon() -> dict:
    """The bridge runs in the project directory; read voiceover.lexicon from its film.json."""
    try:
        film = json.loads(Path("film.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return film.get("voiceover", {}).get("lexicon") or {}


def _bridge_main() -> None:
    """motion-use `engine: "command"` bridge: one JSON request on stdin, one MP3 at request["output"]."""
    req = json.loads(sys.stdin.read())
    rate = str(req.get("rate") or "+0%").strip().rstrip("%")
    _synthesize({
        "voice": req.get("voice") or DEFAULT_VOICE,
        "speed": 1.0 + float(rate) / 100,
        "model_dir": os.environ.get("KOKORO_MODEL_DIR"),
        "clips": [{"shot_id": req.get("lang", ""), "text": req["text"], "out_mp3": req["output"],
                   "lexicon": _project_lexicon()}],
    })


def command_voiceover(python_bin: str, voice: str, langs: list[str]) -> dict:
    """film.json `voiceover` fields that make motion-use call this script as its TTS bridge."""
    return {
        "engine": "command",
        "command": [python_bin, str(Path(__file__).resolve()), "--bridge"],
        "model": "hexgrad/Kokoro-82M",
        "voices": {lang: voice for lang in langs},
    }


def _worker_main(payload_path: str) -> None:
    _synthesize(json.loads(Path(payload_path).read_text(encoding="utf-8")))


def _synthesize(cfg: dict) -> None:
    import numpy as np
    import soundfile as sf
    import torch
    from huggingface_hub import snapshot_download
    from kokoro import KModel, KPipeline

    model_dir = cfg.get("model_dir")
    if not model_dir or not (Path(model_dir) / "kokoro-v1_0.pth").exists():
        if (DEFAULT_DRIVE_CACHE / "kokoro-v1_0.pth").exists():
            model_dir = str(DEFAULT_DRIVE_CACHE)
        elif os.environ.get("COLAB_H3_ALLOW_HF") != "1":
            # The user keeps Kokoro in Drive; a silent Hugging Face pull is the failure mode to avoid.
            raise RuntimeError("Kokoro-82M not found in the Drive cache; restore TTS-Model-Cache/Kokoro-82M.zip "
                               "(drive_cache.restore_tts) instead of downloading again")
        else:
            cache_dir = Path("/content/.kokoro-82m-cache")
            cache_dir.mkdir(parents=True, exist_ok=True)
            snapshot_download(repo_id="hexgrad/Kokoro-82M", local_dir=str(cache_dir))
            model_dir = str(cache_dir)

    voice = cfg.get("voice", DEFAULT_VOICE)
    speed = float(cfg.get("speed", 1.0))
    voice_pt = os.path.join(model_dir, "voices", f"{voice}.pt")

    kmodel = KModel(
        config=os.path.join(model_dir, "config.json"),
        model=os.path.join(model_dir, "kokoro-v1_0.pth"),
    ).to("cpu").eval()
    # Official mixed zh/en recipe: English runs go through the English G2P (espeak-ng fallback for OOV words).
    en_g2p = KPipeline(lang_code="a", model=False)

    ipa: dict = {}  # per-clip IPA entries of voiceover.lexicon, swapped in before each clip
    en_callable = make_en_callable(lambda text: next(en_g2p(text)).phonemes, ipa)
    # Kokoro voice ids start with their language (a/b = English, z = Chinese); English voices
    # need the English pipeline, the Chinese one only routes embedded English words to en_callable.
    if voice[:1] in ("a", "b"):
        pipeline = KPipeline(lang_code=voice[0], model=kmodel, device="cpu")
    else:
        pipeline = KPipeline(lang_code="z", model=kmodel, device="cpu", en_callable=en_callable)

    for item in cfg["clips"]:
        ipa.clear()
        ipa.update(split_lexicon(item.get("lexicon"))[1])
        text = normalize_kokoro_text(item["text"], item.get("lexicon"))
        chunks = []
        for _gs, _ps, audio in pipeline(text, voice=voice_pt, speed=speed):
            if audio is not None:
                arr = audio.cpu().numpy() if isinstance(audio, torch.Tensor) else np.asarray(audio, dtype=np.float32)
                chunks.append(arr)
        if not chunks:
            raise RuntimeError(f"Kokoro generated empty audio for shot {item['shot_id']}")
        wav = np.concatenate(chunks).astype(np.float32)
        out_mp3 = Path(item["out_mp3"])
        out_mp3.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_wav:
            tmp_wav_path = tmp_wav.name
        try:
            sf.write(tmp_wav_path, wav, 24000, subtype="PCM_16")
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", tmp_wav_path, "-ar", "24000", "-ac", "1", "-b:a", "128k",
                    str(out_mp3),
                ],
                check=True,
            )
        finally:
            try:
                os.unlink(tmp_wav_path)
            except FileNotFoundError:
                pass


def synthesize_project_voiceover(
    project_dir: Path,
    voice: str = DEFAULT_VOICE,
    speed: float = 1.0,
    model_dir: str | None = None,
) -> int:
    """Synthesize all missing narration clips for a motion-use project. Returns count."""
    missing = collect_missing_clips(project_dir)
    if not missing:
        return 0
    py_bin = ensure_kokoro_python()
    payload = {
        "voice": voice,
        "speed": speed,
        "model_dir": model_dir,
        "clips": missing,
    }
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as fp:
        json.dump(payload, fp, ensure_ascii=False)
        payload_path = fp.name
    try:
        subprocess.run([py_bin, __file__, "--worker", payload_path], check=True)
    finally:
        try:
            os.unlink(payload_path)
        except FileNotFoundError:
            pass
    return len(missing)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project", nargs="?", type=Path)
    ap.add_argument("--voice", default=DEFAULT_VOICE)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--model-dir", default=None)
    ap.add_argument("--worker", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--bridge", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.bridge:
        _bridge_main()
        return
    if args.worker:
        _worker_main(args.worker)
        return
    if not args.project:
        ap.error("project directory is required")
    count = synthesize_project_voiceover(
        args.project.resolve(),
        voice=args.voice,
        speed=args.speed,
        model_dir=args.model_dir,
    )
    print(f"kokoro voiceover synthesized: {count} clip(s) (voice={args.voice})")


if __name__ == "__main__":
    main()
