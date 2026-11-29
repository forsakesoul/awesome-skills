"""Run from the prepared ComfyUI Model Setup notebook, after Drive connects."""
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests
from googleapiclient.http import MediaFileUpload

REVISION = "026ed501e0acf92f3066cfe5075ca3b85629e31e"
scenes = Path(globals().get("h3_scene_directory", "/content/h3-scenes"))
engine = Path("/content/h3-engine")
server_url = "http://127.0.0.1:8188"
cache = DriveModelCache(open_drive(), drive_cache_name, create=False)
results = drive_folder(cache.api, cache.root, globals().get("h3_drive_folder", "H3 scenes"), create=True)


def archive(path, mime):
    digest = hashlib.md5(path.read_bytes()).hexdigest()
    item = drive_find(cache.api, results, path.name)
    if item and item.get("md5Checksum") != digest:
        raise RuntimeError(f"Existing Drive file differs: {path.name}")
    if not item:
        item = cache.api.create(
            body={"name": path.name, "parents": [results]},
            media_body=MediaFileUpload(str(path), mimetype=mime, resumable=True),
            fields="id,name,size,md5Checksum",
        ).execute(num_retries=3)
    if item["md5Checksum"] != digest:
        raise RuntimeError(f"Drive verification failed: {path.name}")
    print("H3_DRIVE_VERIFIED", path.name, item["id"], flush=True)


def api_prompt(graph):
    widget_names = {
        "LoadImage": ["image"], "CLIPLoader": ["clip_name", "type", "device"],
        "UNETLoader": ["unet_name", "weight_dtype"], "VAELoader": ["vae_name"],
        "MiniMaxH3ImageToVideo": ["prompt", "width", "height", "length"],
        "RandomNoise": ["noise_seed"], "KSamplerSelect": ["sampler_name"],
        "BasicScheduler": ["scheduler", "steps", "denoise"],
        "CreateVideo": ["fps", "bit_depth"], "SaveVideo": ["filename_prefix", "format", "codec"],
    }
    links = {link[0]: [str(link[1]), link[2]] for link in graph["links"]}
    prompt = {}
    for node in graph["nodes"]:
        kind = node["type"]
        if kind == "MarkdownNote":
            continue
        inputs = dict(zip(widget_names.get(kind, []), node.get("widgets_values", [])))
        inputs.update({i["name"]: links[i["link"]] for i in node.get("inputs", []) if i.get("link") is not None})
        prompt[str(node["id"])] = {"class_type": kind, "inputs": inputs}
    return prompt


def run_scene(workflow):
    graph = json.loads(workflow.read_text())
    response = requests.post(server_url + "/prompt", json={"prompt": api_prompt(graph)}, timeout=30)
    if not response.ok:
        raise RuntimeError("ComfyUI validation: " + response.text[:3000])
    task = response.json()["prompt_id"]
    print("H3_RENDER", workflow.stem, flush=True)
    while True:
        if server.poll() is not None:
            raise RuntimeError(f"ComfyUI stopped with exit code {server.returncode}")
        record = requests.get(f"{server_url}/history/{task}", timeout=20).json().get(task)
        if record:
            break
        time.sleep(10)
    if record["status"]["status_str"] != "success":
        for event, info in record["status"].get("messages", []):
            if event == "execution_error":
                raise RuntimeError(f'{info.get("node_type")}: {info.get("exception_message")}')
        raise RuntimeError(str(record["status"]["status_str"]))
    clips = [v for output in record["outputs"].values() for entries in output.values()
             if isinstance(entries, list) for v in entries if isinstance(v, dict)
             and v.get("filename", "").endswith(".mp4")]
    if len(clips) != 1:
        raise RuntimeError(f"Expected one video, found {len(clips)}")
    clip = clips[0]
    out = engine / "output" / clip["subfolder"] / clip["filename"]
    dest = scenes / (workflow.stem + ".mp4")
    shutil.copyfile(out, dest)
    probe = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                     "-show_entries", "stream=width,height,nb_frames,r_frame_rate",
                                     "-of", "json", str(dest)], text=True)
    print("H3_STREAM", workflow.stem, probe, flush=True)
    stream = json.loads(probe)["streams"][0]
    if int(stream["nb_frames"]) < 2:
        raise RuntimeError("Expected multiple generated frames")
    archive(dest, "video/mp4")
    poster = dest.with_suffix(".png")
    frame = int(stream["nb_frames"]) * 3 // 4
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(dest),
                    "-vf", f"select=eq(n\\,{frame})", "-frames:v", "1", str(poster)], check=True)
    archive(poster, "image/png")


if "h3_scene_directory" in globals():
    for pattern, mime in (("*.md", "text/markdown"), ("*.txt", "text/plain"), ("render_colab.py", "text/x-python")):
        for path in sorted(scenes.glob(pattern)):
            archive(path, mime)
for path in sorted(scenes.glob("*.json")):
    archive(path, "application/json")
for path in sorted(scenes.glob("*.png")):
    archive(path, "image/png")

if not (engine / ".git").exists():
    subprocess.run(["git", "clone", "-q", "--filter=blob:none", "https://github.com/Comfy-Org/ComfyUI.git", str(engine)], check=True)
subprocess.run(["git", "-C", str(engine), "checkout", "-q", "--detach", REVISION], check=True)
python = sys.executable
print("H3_INSTALL", REVISION, flush=True)
install = subprocess.run([python, "-m", "pip", "install", "-q", "-r", str(engine / "requirements.txt")],
                         capture_output=True, text=True)
if install.returncode:
    raise RuntimeError("ComfyUI dependencies: " + install.stderr[-2400:])
for model in MODELS:
    if model["group"] == "MiniMax H3 FL2VA" and not model["optional"]:
        cache.restore(model, engine / "models" / model["path"])
for path in scenes.glob("*.png"):
    shutil.copyfile(path, engine / "input" / path.name)

log = Path("/content/h3-engine.log")
with log.open("w") as output:
    server = subprocess.Popen([python, "main.py", "--listen", "127.0.0.1", "--port", "8188",
                               "--disable-all-custom-nodes", "--fp16-unet", "--fast-disk",
                               "--disable-pinned-memory", "--cache-none", "--preview-method", "none"],
                              cwd=engine, stdout=output, stderr=subprocess.STDOUT)
try:
    for _ in range(150):
        if server.poll() is not None:
            raise RuntimeError(f"ComfyUI startup failed: {log.read_text()[-1800:]}")
        try:
            if requests.get(server_url + "/system_stats", timeout=2).ok:
                break
        except requests.ConnectionError:
            pass
        time.sleep(2)
    else:
        raise TimeoutError("ComfyUI startup timed out")
    for path in sorted(scenes.glob("0*.json")):
        run_scene(path)
finally:
    server.terminate()
print("H3_ALL_DONE", flush=True)
