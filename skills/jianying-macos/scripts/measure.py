#!/usr/bin/env python3
"""从剪映（或别的剪辑软件）的导出图量出效果。

  check    导出图能不能用：尺寸、有没有被缩放、漏套效果、拿错图
  color    只改颜色的效果 -> 33 点颜色表（.cube）；先查同一颜色在不同位置结果是否一致
  detail   锐化、清晰这类看周围像素的效果 -> 核或半径、力度
  overlay  文字、贴图：静帧量位置和大小，视频量入场、出场的缩放和不透明度曲线

图一律是 8 位 PNG 静帧。命令的例子见 references/match-ffmpeg.md。
"""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from cards import GRID, grid_values
from steps import JIANYING, TO_RGB, run_ffmpeg


def load(path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), np.float64)


def flat(img: np.ndarray) -> np.ndarray:
    """3x3 邻域颜色都一样的像素"""
    c = codes(img)
    m = np.zeros(c.shape, bool)
    mid = c[1:-1, 1:-1]
    m[1:-1, 1:-1] = np.all([c[1 + dy:c.shape[0] - 1 + dy, 1 + dx:c.shape[1] - 1 + dx] == mid
                            for dy in (-1, 0, 1) for dx in (-1, 0, 1)], 0)
    return m


def codes(img: np.ndarray) -> np.ndarray:
    i = img.astype(np.int64)
    return i[..., 0] << 16 | i[..., 1] << 8 | i[..., 2]


# ---------- check

def check(source: Path, before: Path, after: Path = None) -> list:
    """问题清单，空 = 可以用"""
    s, b = load(source), load(before)
    if s.shape != b.shape:
        return [f"原样的尺寸是 {b.shape[1]}x{b.shape[0]}，素材是 {s.shape[1]}x{s.shape[0]}：画布尺寸不对或导出时缩放了"]
    out = []
    d = np.abs(b - s).max(-1)
    if d.max() > 1:
        if correlation(s, b) < 0.9:
            out.append("原样和素材不是同一张图：拿错图了")
        else:
            f = flat(s)
            still = f.any() and np.percentile(d[f], 95) <= 1
            out.append(f"原样和素材不一致（平均差 {d.mean():.2f}，最大 {d.max():.0f}）："
                       + ("平坦处没变、边缘变了，多半是缩放过或画面没铺满画布" if still else
                          "平坦处也变了，多半是带着效果、截屏，或导出改了颜色"))
    if after:
        a = load(after)
        if a.shape != b.shape:
            out.append(f"加效果的尺寸是 {a.shape[1]}x{a.shape[0]}，和原样不一样")
        elif np.abs(a - b).max() <= 1:
            out.append("加效果的和原样一样：效果没套上")
        elif correlation(a, b) < 0.5:
            out.append("加效果的和原样不像同一张图：多半拿错图了（效果特别重时看图确认）")
    return out


def correlation(a, b) -> float:
    a, b = a.mean(-1).ravel(), b.mean(-1).ravel()
    return 1.0 if a.std() < 1e-6 or b.std() < 1e-6 else float(np.corrcoef(a, b)[0, 1])


# ---------- color

def same_color(before: np.ndarray, after: np.ndarray, tol: float = 2) -> dict:
    """同一输入颜色的输出差多少。centre：只看平坦处（色块中心）；all：连边缘一起看。"""
    f, c = flat(before).ravel(), codes(before).ravel()
    res = {}
    for name, pick in (("centre", np.flatnonzero(f)), ("all", np.arange(c.size))):
        order = pick[np.argsort(c[pick], kind="stable")]
        key, start, count = np.unique(c[order], return_index=True, return_counts=True)
        v = after.reshape(-1, 3)[order]
        spread = (np.maximum.reduceat(v, start) - np.minimum.reduceat(v, start)).max(-1)
        # 至少有两处离得远的像素，才算「不同位置」
        y = order // before.shape[1]
        apart = np.maximum.reduceat(y, start) - np.minimum.reduceat(y, start) > 12
        s = spread[apart & (count > 1)]
        res[name] = {"colors": int(s.size), "max": float(s.max()) if s.size else None,
                     "share_over_tol": round(float((s > tol).mean()), 4) if s.size else None}
    if (res["all"]["share_over_tol"] or 0) < 0.01:
        res["verdict"] = "color"
    elif (res["centre"]["share_over_tol"] or 0) < 0.01:
        res["verdict"] = "edges"
    else:
        res["verdict"] = "position"
    return res


VERDICT = {
    "color": "只看像素自己的颜色，颜色表可以复现",
    "edges": "色块中心一致、边缘不一致：锐化类效果没关，关掉重导；本来就是锐化类的用 detail 量",
    "position": "同一颜色在不同位置结果不同：先确认清晰、锐化、暗角都关了；都关了还这样，就是会看画面内容的效果，颜色表做不了",
}


def color_table(before: np.ndarray, after: np.ndarray) -> np.ndarray:
    """[b, g, r, 3]，0-1"""
    f = flat(before)
    key, inv, count = np.unique(codes(before)[f], return_inverse=True, return_counts=True)
    mean = np.stack([np.bincount(inv, after[f][:, k]) for k in range(3)], 1) / count[:, None]
    v = grid_values().astype(np.int64)
    b, g, r = np.meshgrid(v, v, v, indexing="ij")
    want = (r << 16 | g << 8 | b).ravel()
    at = np.searchsorted(key, want).clip(0, key.size - 1)
    if (key[at] != want).any():
        raise SystemExit(f"原样里缺 {int((key[at] != want).sum())} 个色卡颜色：这不是 cards.py 生成的 color.png")
    return (mean[at] / 255).reshape(GRID, GRID, GRID, 3)


def write_cube(path: Path, table: np.ndarray):
    """ffmpeg 的 lut3d 在 8 位画面上直接舍去小数，所以每格多写半级（0.5/255），出来正好是四舍五入"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'# +0.5/255 in every entry: rounds ffmpeg lut3d on 8-bit pictures\nTITLE "{path.stem}"\nLUT_3D_SIZE {len(table)}\n'
                    + "".join("%.6f %.6f %.6f\n" % tuple(p) for p in table.reshape(-1, 3) + 0.5 / 255), encoding="utf-8")


# ---------- detail

M = 8   # 不看最外圈


def blur(a: np.ndarray, sigma: float) -> np.ndarray:
    r = int(4 * sigma + 1)
    k = np.exp(-np.arange(-r, r + 1) ** 2 / (2 * sigma ** 2))
    k /= k.sum()
    for _ in range(2):
        p = np.pad(a, ((0, 0), (r, r)), "symmetric")
        n = p.shape[1] + 2 * r
        a = np.fft.irfft(np.fft.rfft(p, n) * np.fft.rfft(k, n), n)[:, 2 * r:2 * r + a.shape[1]].T
    return a


def predict(x: np.ndarray, kind: str, p: dict) -> np.ndarray:
    if kind == "kernel":
        n = np.pad(x, 1, "edge")
        e = n[:-2, 1:-1] + n[2:, 1:-1] + n[1:-1, :-2] + n[1:-1, 2:]
        c = n[:-2, :-2] + n[:-2, 2:] + n[2:, :-2] + n[2:, 2:]
        y = x + p["edge"] * (e - 4 * x) + p["corner"] * (c - 4 * x)
    else:
        h = x - blur(x, p["sigma"])
        y = x + p["light"] * np.maximum(h, 0) + p["dark"] * np.minimum(h, 0)
    return np.clip(y, 0, 255)


def mae(a, b) -> float:
    return float(np.abs(a - b)[M:-M, M:-M].mean())


def solve(basis: list, x, y) -> np.ndarray:
    """y - x = 基的线性组合；顶到 0 或 255 的像素不参与"""
    ok = np.zeros(x.shape, bool)
    ok[M:-M, M:-M] = True
    ok &= (y > 0.5) & (y < 254.5)
    return np.linalg.lstsq(np.stack([b[ok] for b in basis], 1), (y - x)[ok], rcond=None)[0]


def fit_kernel(x, y) -> tuple:
    n = np.pad(x, 1, "edge")
    e = n[:-2, 1:-1] + n[2:, 1:-1] + n[1:-1, :-2] + n[1:-1, 2:] - 4 * x
    c = n[:-2, :-2] + n[:-2, 2:] + n[2:, :-2] + n[2:, 2:] - 4 * x
    k = solve([e, c], x, y)
    p = {"edge": float(k[0]), "corner": float(k[1])}
    return mae(predict(x, "kernel", p), y), p


def fit_detail_at(x, y, sigma, h) -> tuple:
    """两侧一样、只有暗侧、只有亮侧、两侧各自一个数；简单的差不多准就用简单的"""
    up, down = np.maximum(h, 0), np.minimum(h, 0)
    best = None
    for basis, form in (([h], lambda k: (k[0], k[0])), ([down], lambda k: (0.0, k[0])), ([up], lambda k: (k[0], 0.0)),
                        ([up, down], lambda k: (k[0], k[1]))):
        light, dark = map(float, form(solve(basis, x, y)))
        err = mae(np.clip(x + light * up + dark * down, 0, 255), y)
        if best is None or err < best[0] * 0.95 - 0.01:
            best = err, {"sigma": sigma, "light": light, "dark": dark}
    return best


SIGMAS = [0.5, 0.7, 1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128]


def fit_detail(x, ys: list) -> dict:
    """{半径: [每档的 (误差, 参数)]}：先粗后细"""
    def at(s):
        h = x - blur(x, s)
        return [fit_detail_at(x, y, s, h) for y in ys]
    tried = {s: at(s) for s in SIGMAS}
    best = min(tried, key=lambda s: left(tried[s]))
    for f in (0.8, 0.9, 1.1, 1.25):
        tried[round(best * f, 2)] = at(round(best * f, 2))
    return tried


def left(fits: list) -> float:
    return sum(e for e, _ in fits)


def measure_detail(before: np.ndarray, after: dict, at: float) -> dict:
    """after: {滑杆数值: 导出图}；at: 要还原的数值。

    candidates 按卡上剩的误差从小到大：3x3 核、一两个半径的 detail，再加代进去说得通的剪映已知公式。
    卡上最准的到真实画面上不一定最准，所以都留着，由 render.py search 在真实画面上挑。"""
    x, values = before[..., 1], sorted(after)
    ys = [after[v][..., 1] for v in values]
    none = [mae(x, y) for y in ys]
    total = sum(none)
    detail = fit_detail(x, ys)
    sigma = min(detail, key=lambda s: left(detail[s]))
    models = [("kernel", [fit_kernel(x, y) for y in ys]), ("detail", detail[sigma])]
    near = [s for s in SIGMAS if abs(np.log(s / sigma)) > 0.3 and left(detail[s]) < 1.15 * left(detail[sigma])]
    if near:
        models.append(("detail", detail[min(near, key=lambda s: left(detail[s]))]))
    notes, found = [], []
    for kind, fits in models:
        amounts = [k for k in fits[0][1] if k != "sigma"]
        per = {k: sum(p[k] for _, p in fits) / sum(values) for k in amounts}        # 每 1 点的力度
        p = dict(fits[values.index(at)][1]) if at in after else {**fits[0][1], **{k: v * at for k, v in per.items()}}
        found.append({"step": {kind: {k: round(float(v), 5) for k, v in p.items()}}, "left": round(left(fits) / len(ys), 3),
                      "each": [{"value": v, **{k: round(p[k], 5) for k in amounts}} for v, (_, p) in zip(values, fits)]})
    for kind, f in JIANYING.items():
        e = sum(mae(predict(x, *f(v)), y) for v, y in zip(values, ys))
        if e < 0.3 * total:
            # 和量出来的一样准，就只留已知公式这一个
            found = [c for c in found if abs(c["left"] * len(ys) - e) > 0.02 * e or f(1)[0] not in c["step"]]
            found.append({"step": {kind: at}, "left": round(e / len(ys), 3)})
    found.sort(key=lambda c: c["left"])
    best = min(models, key=lambda m: left(m[1]))[1]
    main = max((k for k in best[0][1] if k != "sigma"), key=lambda k: abs(best[-1][1][k]))
    ratio = np.array([p[main] / v for v, (_, p) in zip(values, best)])
    if np.ptp(ratio) > 0.2 * abs(ratio.mean()):
        notes.append("力度和滑杆数值不成正比：照要用的那个数值导一张，只用那一张量")
    if at not in after and len(values) == 1:
        notes.append("只有一档，先假定力度和数值成正比；多导一档才能确认")
    if left(best) > 0.3 * total:
        notes.append("最好的公式也有三成以上的变化没解释：这个效果不是（或不只是）这里的两种公式")
    if np.ptp(before, -1).max() <= 1 and max(np.ptp(after[v], -1).max() for v in values) > 2:
        notes.append("灰卡导出来带颜色：调色没关，或这个效果也改颜色")
    usable = [c for c in found if c["left"] * len(ys) <= 0.3 * total]
    return {"change": round(total / len(ys), 3), "candidates": usable or found[:1], "paste": [c["step"] for c in usable], "notes": notes}


# ---------- overlay

def bbox(mask: np.ndarray):
    ys, xs = np.flatnonzero(mask.any(1)), np.flatnonzero(mask.any(0))
    return None if not ys.size else (int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1)


def overlay_still(before, after, gap=6, tol=24) -> list:
    """从上到下每一块（中间隔 gap 行以上没变化的分开）：变亮的、变暗的各自的框"""
    d = (after - before).mean(-1)
    rows = np.flatnonzero((np.abs(d) > tol).any(1))
    if not rows.size:
        return []
    out, H, W = [], d.shape[0], d.shape[1]
    for band in np.split(rows, np.flatnonzero(np.diff(rows) > gap) + 1):
        part, item = d[band[0]:band[-1] + 1], {}
        for name, m in (("all", np.abs(part) > tol), ("lighter", part > tol), ("darker", part < -tol)):
            b = bbox(m)
            if b:
                x0, y0, x1, y1 = b[0], b[1] + int(band[0]), b[2], b[3] + int(band[0])
                item[name] = {"box": [x0, y0, x1, y1], "w": x1 - x0, "h": y1 - y0,
                              "from_centre": [(x0 + x1 - W) / 2, (H - y0 - y1) / 2]}
        out.append(item)
    return out


def read_video(path, w, h) -> tuple:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate", "-of",
                        "csv=p=0", str(path)], check=True, stdout=subprocess.PIPE).stdout.decode().strip().split("/")
    raw = run_ffmpeg(["-i", path, "-vf", f"scale={w}:{h}:{TO_RGB},format=rgb24",
                      "-fps_mode", "passthrough", "-f", "rawvideo", "-"])
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3), int(r[0]) / int(r[1])


def overlay_video(before, path, tol=16) -> dict:
    """每帧的宽度、最浓处，相对最完整时的比例；再拟合入场和出场的曲线"""
    H, W = before.shape[:2]
    frames, fps = read_video(path, W, H)
    size, peak = np.zeros(len(frames)), np.zeros(len(frames))
    for i, f in enumerate(frames):
        d = np.abs(f - before).max(-1)
        top = np.percentile(d, 99.9)
        if top > tol:
            peak[i], (x0, _, x1, _) = top, bbox(d > max(tol, top / 2))
            size[i] = x1 - x0
    size, peak = (v / np.median(v[v > 0.97 * v.max()]) for v in (size, peak))
    seen = peak > 0
    middle = int(np.median(np.flatnonzero((size > 0.98) & (peak > 0.98))))
    res = {"fps": fps, "frames": [{"t": round(i / fps, 3), "scale": round(float(s), 3), "opacity": round(float(p), 3)}
                                  for i, (s, p) in enumerate(zip(size, peak))]}
    t = np.arange(len(frames)) / fps
    for name, part, at in (("in", slice(0, middle + 1), t), ("out", slice(middle, None), len(frames) / fps - t)):
        ok = seen[part]
        res[name] = {"scale": curve(at[part][ok], size[part][ok]), "opacity": curve(at[part][ok], peak[part][ok])}
    return res


def curve(t, v):
    """v = 1 - (1 - from)(1 - t/seconds)^power；power 1 匀速，2、3 先快后慢。出场的 t 从片尾往回数。没有变化返回 None"""
    if v.min() > 0.95:
        return None
    tries = ((np.abs(1 - (1 - v0) * (1 - np.minimum(t / d, 1)) ** n - v).mean(), v0, d, n)
             for n in (1, 2, 3) for d in np.arange(0.1, 2.01, 1 / 60) for v0 in np.arange(0, 1, 0.05))
    e, v0, d, n = min(tries)
    return {"from": round(float(v0), 2), "seconds": round(float(d), 2), "power": n, "error": round(float(e), 3)}


# ---------- 命令行

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="导出图能不能用")
    c.add_argument("--source", required=True, help="给出去的素材")
    c.add_argument("--before", required=True, help="导出的原样")
    c.add_argument("--after", nargs="*", default=[], help="导出的加效果图，可多张")
    c = sub.add_parser("color", help="做颜色表")
    c.add_argument("--before", required=True)
    c.add_argument("--after", required=True)
    c.add_argument("--out", type=Path, help=".cube；不写只查位置一致性（真实画面也能查）")
    c = sub.add_parser("detail", help="量锐化类")
    c.add_argument("--before", required=True)
    c.add_argument("--after", nargs="+", required=True, metavar="数值=图", help="如 25=S-25.png 50=S-50.png")
    c.add_argument("--at", type=float, required=True, help="要还原的滑杆数值")
    c = sub.add_parser("overlay", help="量文字、贴图、动画")
    c.add_argument("--before", required=True, help="没有文字的底图")
    c.add_argument("--after", required=True, help="PNG 或视频")
    a = p.parse_args()
    show = lambda o: print(json.dumps(o, ensure_ascii=False, indent=1))
    if a.cmd == "check":
        bad = False
        for f in a.after or [None]:
            problems = check(a.source, a.before, f)
            bad |= bool(problems)
            print("不能用" if problems else "可以用", f or a.before, "；".join(problems))
        raise SystemExit(bad)
    before = load(a.before)
    if a.cmd == "color":
        after = load(a.after)
        r = same_color(before, after)
        show({**r, "meaning": VERDICT[r["verdict"]]})
        if a.out:
            if r["verdict"] != "color":
                raise SystemExit("没有写颜色表")
            write_cube(a.out, color_table(before, after))
            print("写好", a.out)
    elif a.cmd == "detail":
        pairs = dict(s.split("=", 1) for s in a.after)
        show(measure_detail(before, {float(v): load(f) for v, f in pairs.items()}, a.at))
    elif Path(a.after).suffix.lower() == ".png":
        after = load(a.after)
        if after.shape != before.shape:
            raise SystemExit("底图和导出图尺寸不一样")
        show(overlay_still(before, after))
    else:
        show(overlay_video(before, a.after))


if __name__ == "__main__":
    main()
