"""Package selected ComfyUI H3 workflows and their exact reference frames locally."""
import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path


def prepare(source, workflows, notes, output, runner):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*\.zip", output.name):
        raise ValueError("Use a batch name such as cover-preview.zip")
    files = {"render_colab.py": runner}
    drive_cache = runner.with_name("drive_cache.py")
    if drive_cache.is_file():
        files["drive_cache.py"] = drive_cache
    references = set()
    posters = set()
    for name in workflows:
        if Path(name).name != name or not re.fullmatch(r"0[\w-]+\.json", name):
            raise ValueError(f"Expected a numbered workflow filename: {name}")
        path = source / name
        nodes = json.loads(path.read_text())["nodes"]
        shots = [n for n in nodes if n["type"] == "MiniMaxH3ImageToVideo"]
        if len(shots) != 1:
            raise ValueError(f"{name}: expected one MiniMaxH3ImageToVideo node")
        prompt, width, height, frames = shots[0]["widgets_values"][:4]
        if not prompt.strip() or min(width, height, frames) <= 0 or width % 32 or height % 32:
            raise ValueError(f"{name}: check prompt, frame count and 32-pixel canvas alignment")
        loads = [n["widgets_values"][0] for n in nodes if n["type"] == "LoadImage"]
        if not loads:
            raise ValueError(f"{name}: missing reference frame")
        for image in loads:
            if Path(image).name != image or not image.endswith(".png"):
                raise ValueError(f"{name}: expected a local PNG basename: {image}")
            references.add(image)
        files[name] = path
        posters.add(path.with_suffix(".png").name)
    if references & posters:
        raise ValueError("Reference filenames must differ from generated posters")
    for name in references:
        files[name] = source / name
    for name in notes:
        if Path(name).name != name or Path(name).suffix not in {".md", ".txt"}:
            raise ValueError(f"Expected a provenance note filename: {name}")
        files[name] = source / name
    for name, path in files.items():
        if not path.is_file():
            raise FileNotFoundError(path)
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(files.items()):
            archive.write(path, name)
    print(f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("workflows", nargs="+")
    parser.add_argument("--note", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runner", type=Path, default=Path(__file__).with_name("render_colab.py"))
    args = parser.parse_args()
    prepare(args.source, args.workflows, args.note, args.output, args.runner)
