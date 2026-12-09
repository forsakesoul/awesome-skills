"""Loudness-safe, target-size delivery encode for a rendered narrated MP4.

Usage: python3 finish_video.py SRC.mp4 OUT.mp4 [--target-mb 5] [--abr 80]
Render the source without the renderer's own loudness normalization.
"""
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path


def ff(*args):
    run = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-y", *args], capture_output=True, text=True)
    if run.returncode:
        raise RuntimeError(run.stderr[-1500:])
    return run.stderr


def loudnorm_stats(path, target):
    out = ff("-i", path, "-af", f"loudnorm=I={target}:TP=-1.5:LRA=20:print_format=json", "-f", "null", "-")
    return json.loads(re.findall(r'\{[^{}]*"input_i"[^{}]*\}', out)[-1])


def peak_and_lufs(path):
    out = ff("-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-")
    return float(re.findall(r"Peak:\s+([-\d.]+) dBFS", out)[-1]), float(re.findall(r"I:\s+([-\d.]+) LUFS", out)[-1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--target-mb", type=float, default=5.0)
    ap.add_argument("--abr", type=int, default=80, help="AAC kbps")
    a = ap.parse_args()
    src, out = a.src, Path(a.out)
    tmp = Path(tempfile.mkdtemp())

    # Gentle compression first, so the loudness target can be reached with a linear gain.
    ff("-i", src, "-vn", "-af", "highpass=f=60,acompressor=threshold=-20dB:ratio=2:attack=5:release=120:knee=4",
       "-ar", "48000", "-c:a", "pcm_s24le", str(tmp / "a1.wav"))
    m = loudnorm_stats(str(tmp / "a1.wav"), -16)
    # loudnorm silently falls back to a dynamic limiter (audible pumping/noise) when
    # linear gain would break the peak ceiling; lower the target until linear is possible.
    target = round(min(-16.0, -1.5 - float(m["input_tp"]) + float(m["input_i"]) - 0.3), 2)
    m = loudnorm_stats(str(tmp / "a1.wav"), target)
    log = ff("-i", str(tmp / "a1.wav"), "-af",
             f"loudnorm=I={target}:TP=-1.5:LRA=20:measured_I={m['input_i']}:measured_TP={m['input_tp']}"
             f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}"
             ":linear=true:print_format=json", "-ar", "48000", "-c:a", "pcm_s24le", str(tmp / "a2.wav"))
    mode = re.findall(r'"normalization_type" : "(\w+)"', log)[-1]
    assert mode == "linear", mode

    # Keep stereo: downmixing identical channels with -ac 1 adds about +3 dB and clips the true peak.
    gain = 0.0
    for _ in range(6):
        ff("-i", str(tmp / "a2.wav"), "-af", f"volume={gain}dB", "-c:a", "aac", "-b:a", f"{a.abr}k",
           "-ar", "48000", str(tmp / "a3.m4a"))
        peak, _ = peak_and_lufs(str(tmp / "a3.m4a"))
        if peak <= -1.0:
            break
        gain -= peak + 1.2
    else:
        raise RuntimeError(f"AAC true peak still {peak} dBTP")

    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                         "-of", "csv=p=0", src], text=True))
    vbr = int(a.target_mb * 1e6 * 0.985 * 8 / dur / 1000 - a.abr)
    x264 = ["-c:v", "libx264", "-preset", "slow", "-tune", "animation", "-b:v", f"{vbr}k",
            "-passlogfile", str(tmp / "x264"), "-x264-params", "keyint=300:min-keyint=30:bframes=6:ref=5",
            "-pix_fmt", "yuv420p", "-profile:v", "high", "-level:v", "5.1"]
    limit = int(a.target_mb * 1e6)
    for attempt in range(4):
        x264[x264.index("-b:v") + 1] = f"{vbr}k"
        ff("-i", src, "-an", *x264, "-pass", "1", "-f", "null", "-")
        ff("-i", src, "-i", str(tmp / "a3.m4a"), "-map", "0:v:0", "-map", "1:a:0", *x264, "-pass", "2",
           "-c:a", "copy", "-movflags", "+faststart", str(out))
        size = out.stat().st_size
        if size <= limit:
            break
        # Two-pass ABR overshoots on mostly static frames (measured: 4.7 MB target -> 5.46 MB); shrink and retry.
        vbr = int(vbr * limit / size * 0.97)
    else:
        raise RuntimeError(f"{out.name} is {size} bytes, over the {limit}-byte target after {attempt + 1} encodes")

    decode = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "null", "-"],
                            capture_output=True, text=True).stderr.strip()
    peak, lufs = peak_and_lufs(str(out))
    head = out.read_bytes()[:65536]
    print(json.dumps({
        "file": out.name, "bytes": out.stat().st_size, "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        "duration": dur, "video_kbps": vbr, "audio": f"aac {a.abr}k stereo, gain {gain:.2f} dB",
        "loudnorm": f"linear I={target}", "integrated_lufs": lufs, "true_peak_dbtp": peak,
        "faststart": 0 <= head.find(b"moov") < (head.find(b"mdat") if b"mdat" in head else 1 << 30),
        "decode_errors": decode[:500] or "none",
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
