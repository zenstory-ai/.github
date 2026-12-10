#!/usr/bin/env python3
"""Compare single-frame images as decoded RGB at their native size."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


def run(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def inspect(path):
    data = json.loads(run("ffprobe", "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height", "-of", "json", str(path)))
    streams = data.get("streams", [])
    if len(streams) != 1 or not streams[0].get("width") or not streams[0].get("height"):
        raise ValueError(f"no still-image stream: {path}")
    return streams[0]["width"], streams[0]["height"]


def decode(path, size):
    rgb = run("ffmpeg", "-nostdin", "-v", "error", "-noautorotate", "-i", str(path),
              "-map", "0:v:0", "-frames:v", "1", "-pix_fmt", "rgb24",
              "-threads:v", "1", "-f", "rawvideo", "pipe:1")
    if len(rgb) != size[0] * size[1] * 3:
        raise ValueError(f"unexpected decoded byte count: {path}")
    return rgb


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("sample", type=Path)
    parser.add_argument("--expect", choices=("equal", "different", "report"), default="report")
    args = parser.parse_args()
    try:
        paths = [p.resolve(strict=True) for p in (args.reference, args.sample)]
        if any(not p.is_file() or p.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}
               for p in paths):
            raise ValueError("requires local PNG, JPEG or WebP still images")
        first, second = (inspect(p) for p in paths)
        if first != second:
            raise ValueError(f"dimension mismatch: {first} != {second}; no resizing")
        a, b = (decode(p, first) for p in paths)
        changed = total = peak = 0
        for i in range(0, len(a), 3):
            r, g, bl = (abs(a[i + c] - b[i + c]) for c in range(3))
            changed += bool(r or g or bl)
            total += r + g + bl
            peak = max(peak, r, g, bl)
        print(json.dumps({"width": first[0], "height": first[1],
                          "changed_pixels": changed, "changed_fraction": changed / (len(a) // 3),
                          "rgb_mae": total / len(a), "rgb_max_abs_diff": peak,
                          "rgb_equal": changed == 0}, ensure_ascii=False))
    except subprocess.CalledProcessError as exc:
        print(exc.stderr.decode(errors="replace").strip() or str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.expect == "equal":
        return int(changed != 0)
    if args.expect == "different":
        return int(changed == 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
