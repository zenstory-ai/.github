#!/usr/bin/env python3
"""用 ffmpeg 还原一套效果，和剪辑软件的导出逐像素比。

  search   每种步骤顺序都跑一遍，从好到坏排；某一步写成列表（几个候选）就每个候选都试；
           --keep-order 只试候选，不动顺序
  compare  每张图的平均差、99% 分位，出「原样 / 目标 / 我们 / 差」对照图
  missing  某张图差得特别多时：目标图像是漏套了哪几步
  graph    打印滤镜串（--video 给 BT.709 视频用）
  apply    套到一张图或一段视频上

steps 文件的写法见 steps.py。
"""
import argparse
import itertools
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from measure import blur, load
from steps import filters, load as load_steps, run_ffmpeg, video_filters


def render(img: np.ndarray, steps: list, root: Path) -> np.ndarray:
    h, w = img.shape[:2]
    raw = run_ffmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-i", "-", "-filter_complex",
                      filters(steps, root) + ",format=rgb24", "-frames:v", "1", "-f", "rawvideo", "-"],
                     img.astype(np.uint8).tobytes())
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(np.float64)


def difference(ours: np.ndarray, target: np.ndarray) -> dict:
    """mean、p99：逐像素差（0-255）。sharpness：我们的细节量 / 目标的细节量，1 = 一样锐。
    真实画面大多偏软，少一步锐化平均差几乎不变，要看 sharpness 才看得出来。"""
    d = np.abs(ours - target)
    fine = lambda i: float(np.abs(i[..., 1] - blur(i[..., 1], 1.5)).mean())
    return {"mean": round(float(d.mean()), 2), "p99": round(float(np.percentile(d, 99)), 1), "sharpness": round(fine(ours) / fine(target), 2)}


def name(steps) -> str:
    return " > ".join(f"{k} {json.dumps(v)}" if isinstance(v, dict) else f"{k} {v}" for s in steps for k, v in s.items()) or "（什么都不加）"


def ranked(variants, pairs, root, sharpness=0) -> list:
    """从好到坏，按平均差；sharpness：锐度差一倍按平均差多少算"""
    def score(v):
        d = [difference(render(b, list(v), root), t) for b, t in pairs]
        return {k: round(float(np.mean([i[k] for i in d])), 2) for k in ("mean", "sharpness")}, list(v)
    with ThreadPoolExecutor(4) as pool:
        return sorted(pool.map(score, variants), key=lambda r: r[0]["mean"] + sharpness * abs(1 - r[0]["sharpness"]))


def sheet(rows: list, out: Path, font: str = None, height: int = 480):
    """rows: [(标题, 原样, 目标, 我们)]"""
    f = ImageFont.truetype(font, 22) if font else ImageFont.load_default()
    heads = ("原样", "目标软件", "ffmpeg", "差 x8") if font else ("original", "target editor", "ffmpeg", "difference x8")
    strips = []
    for title, b, t, o in rows:
        tiles = [Image.fromarray(np.clip(i, 0, 255).astype(np.uint8)) for i in (b, t, o, np.abs(o - t) * 8)]
        tiles = [i.resize((round(i.width * height / i.height), height), Image.LANCZOS) for i in tiles]
        s = Image.new("RGB", (sum(i.width + 8 for i in tiles) - 8, height + 34), "white")
        x = 0
        for head, i in zip(heads, tiles):
            s.paste(i, (x, 34))
            ImageDraw.Draw(s).text((x + 4, 4), f"{title}  {head}" if not x else head, fill="black", font=f)
            x += i.width + 8
        strips.append(s)
    page = Image.new("RGB", (max(s.width for s in strips), sum(s.height + 8 for s in strips)), "white")
    y = 0
    for s in strips:
        page.paste(s, (0, y))
        y += s.height + 8
    out.parent.mkdir(parents=True, exist_ok=True)
    page.save(out, quality=90)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd in ("search", "compare", "missing", "graph", "apply"):
        c = sub.add_parser(cmd)
        c.add_argument("steps", type=Path)
        if cmd in ("search", "compare", "missing"):
            c.add_argument("--pair", nargs=2, action="append", required=True, metavar=("原样", "目标"))
        if cmd == "search":
            c.add_argument("--keep-order", action="store_true", help="顺序照文件里写的，只挑候选")
            c.add_argument("--out", type=Path, required=True, help="最好的一种写到这个 steps 文件（和颜色表放同一目录）")
        if cmd == "compare":
            c.add_argument("--sheet", type=Path, help="对照图 .jpg")
            c.add_argument("--font", help="中文字体文件；不给就用英文标题")
        if cmd == "graph":
            c.add_argument("--video", action="store_true")
        if cmd == "apply":
            c.add_argument("input", type=Path)
            c.add_argument("output", type=Path)
    a = p.parse_args()
    steps, root = load_steps(a.steps), a.steps.parent
    pairs = [(load(b), load(t)) for b, t in getattr(a, "pair", [])]
    if a.cmd == "search":
        picks = itertools.product(*[s if isinstance(s, list) else [s] for s in steps])
        rows = ranked([o for p in picks for o in ([p] if a.keep_order else itertools.permutations(p))], pairs, root)
        print(len(rows), "种")
        for d, s in rows[:8] + rows[-1:]:
            print(d, name(s))
        a.out.write_text(json.dumps({"steps": rows[0][1]}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    elif a.cmd == "missing":
        subsets = [s for n in range(len(steps) + 1) for s in itertools.combinations(steps, n)]
        for (b, _), pair in zip(a.pair, pairs):
            print(b)
            rows = ranked(subsets, [pair], root, sharpness=3)      # 少一步锐化，平均差看不出来
            for d, s in rows[:4] + [r for r in rows[4:] if len(r[1]) == len(steps)]:
                gone = [i for i in steps if i not in s]
                print(" ", d, "少了 " + name(gone) if gone else "全套")
    elif a.cmd == "compare":
        rows = []
        for (bp, _), (b, t) in zip(a.pair, pairs):
            o = render(b, steps, root)
            d = difference(o, t)
            print(json.dumps({"image": Path(bp).name, "nothing": difference(b, t)["mean"], **d}, ensure_ascii=False))
            rows.append((f"{Path(bp).stem} {d['mean']}", b, t, o))
        if a.sheet:
            sheet(rows, a.sheet, a.font)
            print("对照图", a.sheet)
    elif a.cmd == "graph":
        print((video_filters if a.video else filters)(steps, root))
    elif a.input.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        Image.fromarray(render(load(a.input), steps, root).astype(np.uint8)).save(a.output)
    else:
        run_ffmpeg(["-y", "-i", a.input, "-filter_complex", "[0:v]" + video_filters(steps, root) + "[v]", "-map", "[v]", "-map", "0:a?",
                    "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-c:a", "copy", a.output])


if __name__ == "__main__":
    main()
