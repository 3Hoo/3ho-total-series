"""Generate a video of any length from a story file, part by part, and join picture and sound as separate files.

    python video_long.py story.json --out ./output/story [--from 3] [--url ...]

story.json:
    {"engine": "h3",                      h3 | svi | vace
     "name": "rooftop",                   server folder and file prefix
     "vars": {"width": 864, "height": 480},   run_workflow.py variables shared by every part
     "parts": [{"prompt": "...", "duration": 6, "seed": 1}, ...]}   per-part variables win over "vars"

Each part continues from the previous one. --from N makes part N and everything after it again.
Joining needs ffmpeg on PATH.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINES = {
    # overlap: frames of the previous part a new part repeats at its start (already cut from its MP4)
    "h3": {"workflow": "video-long-minimaxh3.json", "fps": 24, "overlap": 39},
    "svi": {"workflow": "video-long-wan22-svi.json", "fps": 16, "overlap": 5},
    "vace": {"workflow": "video-guide-wan22-vace.json", "fps": 16, "overlap": 17},
}


def part_vars(engine: str, name: str, shared: dict, part: dict, index: int, prev: dict | None, made: int) -> dict:
    out = {**shared, "seed": index, **part, "savepath": f"{name}/part{index:03d}"}
    if prev is None:
        return out
    out["continue"] = True
    if engine == "h3":
        video, audio = (next(p for p in prev["latents"] if tag in p) for tag in ("_video_", "_audio_"))
        out.update(prev_video_latent=video, prev_audio_latent=audio)
    elif engine == "svi":
        out["prev_latent"] = prev["latents"][0]
    else:
        out["prev_video"] = prev["video"]
    # One guide video covers the whole story; every part reads its own stretch, including the repeated frames.
    if out.get("use_guide", engine == "vace") and "guide_start" not in part:
        out["guide_start"] = shared.get("guide_start", 0) + made - ENGINES[engine]["overlap"]
    return out


def frames(path: str) -> int:
    done = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                           "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return int(done.stdout.strip().strip(","))


def make_part(engine: str, values: dict, out: Path, timeout: float, url: str | None) -> dict:
    cmd = [sys.executable, str(HERE / "run_workflow.py"), ENGINES[engine]["workflow"], "--out", str(out), "--timeout", str(timeout)]
    if url:
        cmd += ["--url", url]
    for key, value in values.items():
        cmd += ["--var", f"{key}={json.dumps(value) if isinstance(value, (bool, int, float)) else value}"]
    done = subprocess.run(cmd, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        sys.exit(f"{values['savepath']} failed; fix it and continue with --from")
    lines = done.stdout.splitlines()
    saved = [line[6:] for line in lines if line.startswith("SAVED ")]
    result = {"video": next(p for p in saved if p.lower().endswith(".mp4")),
              "audio": next((p for p in saved if p.lower().endswith(".flac")), None),
              "latents": [line[7:] for line in lines if line.startswith("LATENT ")]}
    result["frames"] = frames(result["video"])
    return result


def join(parts: list[dict], out: Path, name: str) -> list[Path]:
    made = []
    for kind, suffix, codec in (("video", "_silent.mp4", ["-c", "copy"]), ("audio", "_sound.flac", ["-c:a", "flac"])):
        files = [p[kind] for p in parts]
        if not all(files):
            continue
        listing = out / f"{kind}.txt"
        listing.write_text("".join("file '{}'\n".format(Path(f).resolve().as_posix().replace("'", "'\\''")) for f in files), encoding="utf-8")
        target = out / f"{name}{suffix}"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), *codec, str(target)], check=True)
        listing.unlink()
        made.append(target)
    if len(made) == 2:
        preview = out / f"{name}_preview.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(made[0]), "-i", str(made[1]), "-c:v", "copy", "-c:a", "aac",
                        "-b:a", "192k", str(preview)], check=True)
        made.append(preview)
    return made


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("story", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--from", dest="start", type=int, default=0, help="Make this part (1-based) and all later ones again")
    p.add_argument("--timeout", type=float, default=3600, help="Seconds to wait for one part")
    p.add_argument("--url", help="ComfyUI address; default COMFY_URL")
    a = p.parse_args(argv)
    story = json.loads(a.story.read_text(encoding="utf-8"))
    engine, name = story.get("engine", "h3"), story["name"]
    if engine not in ENGINES:
        p.error(f"engine must be one of {', '.join(ENGINES)}")
    a.out.mkdir(parents=True, exist_ok=True)
    state = a.out / "parts.json"
    done = json.loads(state.read_text(encoding="utf-8")) if state.exists() else []
    if a.start:
        if a.start > len(done) + 1:
            p.error(f"--from {a.start}: only {len(done)} parts exist")
        done = done[:a.start - 1]
    for index in range(len(done) + 1, len(story["parts"]) + 1):
        made = sum(d["frames"] for d in done)
        values = part_vars(engine, name, story.get("vars", {}), story["parts"][index - 1], index, done[-1] if done else None, made)
        done.append(make_part(engine, values, a.out, a.timeout, a.url))
        state.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
        seconds = sum(d["frames"] for d in done) / ENGINES[engine]["fps"]
        print(f"PART {index}/{len(story['parts'])} {seconds:.1f}s", done[-1]["video"], flush=True)
    for path in join(done, a.out, name):
        print("SAVED", path)


if __name__ == "__main__":
    main()
