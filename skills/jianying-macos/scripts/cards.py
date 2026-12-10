#!/usr/bin/env python3
"""生成给剪辑软件用的测量卡（PNG）。卡片每次现生成，不进仓库。

  python3 cards.py 输出目录

color.png      1080x1440  色卡：33x33x33 个颜色各一个 6px 方块，下面是 256 级灰阶和色相带
                          （和方块重复的颜色用来查「同一颜色在不同位置结果一不一样」）
detail.png     1080x1440  锐化卡：中灰底上的单像素亮点和暗点、三档反差的横竖边、斜边、由疏到密的圆环、噪点、平坦块
detail-2x.png  2160x2880  同一张卡每个像素放大成 2x2，查锐化半径会不会跟着画布变
grey.png       1080x1080  中灰底：量文字的位置、大小、描边、阴影、动画
grey-tall.png  1080x1440  同上，3:4 画布
ramp.png       1080x1080  从左到右由黑到白：量混合模式和不透明度
"""
import argparse
import colorsys
from pathlib import Path

import numpy as np
from PIL import Image

W, H = 1080, 1440
GRID = 33


def grid_values(n: int = GRID) -> np.ndarray:
    return np.array([round(k * 255 / (n - 1)) for k in range(n)], np.uint8)


def color_card() -> np.ndarray:
    a = np.full((H, W, 3), 128, np.uint8)
    v, cell, cols = grid_values(), 6, W // 6
    for i in range(GRID ** 3):                      # 红变得最快，和 .cube 的排列一样
        x, y = i % cols * cell, i // cols * cell
        a[y:y + cell, x:x + cell] = v[i % GRID], v[i // GRID % GRID], v[i // GRID ** 2]
    y = (GRID ** 3 // cols + 1) * cell + 6
    for k in range(256):
        a[y:y + 40, 28 + k * 4:32 + k * 4] = k
    y += 46
    for s in (0.25, 0.5, 0.75, 1.0):
        for val in (0.25, 0.5, 0.75, 1.0):
            for h in range(360):
                a[y:y + 11, h * 3:h * 3 + 3] = [round(c * 255) for c in colorsys.hsv_to_rgb(h / 360, s, val)]
            y += 11
    return a


def detail_card() -> np.ndarray:
    s = np.full((H, W), 128, np.uint8)
    for y in range(40, 360, 40):
        for x in range(40, 1040, 40):
            s[y, x] = 192 if (x // 40 + y // 40) % 2 else 64
    for k, c in enumerate((16, 48, 96)):
        y, x = 380 + k * 70, 40 + k * 340
        s[y:y + 60, 40:540], s[y:y + 60, 540:1040] = 128 - c // 2, 128 + c // 2
        s[600:660, x:x + 300], s[660:720, x:x + 300] = 128 - c // 2, 128 + c // 2
    yy, xx = np.mgrid[0:200, 0:1000]
    s[740:940, 40:1040] = np.where(yy < 100 + 0.1 * (xx - 500), 96, 160)
    yy, xx = np.mgrid[-200:200, -200:200]
    s[960:1360, 40:440] = (128 + 48 * np.cos(np.pi * (xx ** 2 + yy ** 2) / 400)).round()
    noise = np.random.default_rng(1).normal(0, 12, (200, 560))
    s[960:1160, 480:1040] = np.clip(128 + noise, 0, 255).round()
    return np.stack([s] * 3, -1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path)
    out = p.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    detail = detail_card()
    ramp = np.tile(np.linspace(0, 255, W).round().astype(np.uint8), (W, 1))
    for name, a in {"color": color_card(), "detail": detail, "detail-2x": detail.repeat(2, 0).repeat(2, 1),
                    "grey": np.full((W, W, 3), 128, np.uint8), "grey-tall": np.full((H, W, 3), 128, np.uint8),
                    "ramp": np.stack([ramp] * 3, -1)}.items():
        Image.fromarray(a).save(out / f"{name}.png")
        print(out / f"{name}.png", f"{a.shape[1]}x{a.shape[0]}")


if __name__ == "__main__":
    main()
