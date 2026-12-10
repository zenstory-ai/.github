"""一套效果 = 一串有顺序的步骤（JSON），这里把它转成 ffmpeg 滤镜串。

  {"steps": [{"sharpen": 11}, {"clarity": 31}, {"lut": "night.cube"}]}

lut            颜色表文件，相对 steps 文件所在目录
kernel         {"edge": e, "corner": c}：3x3 核，上下左右 e，斜角 c，中心 = 1 - 4e - 4c
detail         {"sigma": s, "light": a, "dark": b}：h = x - 高斯模糊(x, s)，亮的一侧加 a*h，暗的一侧加 b*h
sharpen v      剪映 调色·锐化 v           = 按下面 JIANYING 的系数换成 kernel
clarity v      剪映 调色·清晰 v           = 换成 detail（两侧）
super_sharpen v 剪映 特效·超强锐化 强度 v = 换成 detail（只压暗侧；其余三项是默认值 锐化 15、范围 100、模糊 0）

后三种只写滑杆数值；系数是在 1080 宽画布上量的，来历见 references/jianying-measured.md。
"""
import json
import subprocess
from pathlib import Path

JIANYING = {
    "sharpen": lambda v: ("kernel", {"edge": -0.00305 * v, "corner": -0.0022 * v}),
    "clarity": lambda v: ("detail", {"sigma": 64, "light": 0.00436 * v, "dark": 0.00436 * v}),
    "super_sharpen": lambda v: ("detail", {"sigma": 3, "light": 0, "dark": 0.02745 * v}),
}


def basic(step: dict) -> tuple:
    """(lut | kernel | detail, 参数)"""
    (kind, value), = step.items()
    return JIANYING[kind](float(value)) if kind in JIANYING else (kind, value)


def filters(steps: list, root: Path) -> str:
    """RGB 进、RGB 出的滤镜串（8 位平面 RGB）。"""
    out = ["format=gbrp"]
    for i, step in enumerate(steps):
        kind, p = basic(step)
        if kind == "lut":
            path = str((Path(root) / p).resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "'\\\\\\''")
            out.append(f"lut3d=file='{path}':interp=tetrahedral")
        elif kind == "kernel":
            e, c = p["edge"], p["corner"]
            m = " ".join(str(round(x * 10000)) for x in (c, e, c, e, 1 - 4 * e - 4 * c, e, c, e, c))
            out.append("convolution=" + ":".join(f"{k}m='{m}':{k}rdiv=0.0001" for k in range(3)))
        elif kind == "detail":
            # lut2 直接舍去小数，加 0.5 才是四舍五入；不加的话每过一步整个画面偏暗约半级
            expr = f"clip(x+{p['light']:.5f}*max(0,x-y)+{p['dark']:.5f}*min(0,x-y)+0.5,0,255)"
            out.append(f"split[a{i}][b{i}];[b{i}]gblur=sigma={p['sigma']}:steps=3[c{i}];[a{i}][c{i}]lut2="
                       + ":".join(f"c{k}='{expr}'" for k in range(3)))
        else:
            raise ValueError(f"不认识的步骤 {kind}")
    return ",".join(out)


# 不加 accurate_rnd，有的 ffmpeg 转 RGB 会把整个画面压暗 0.5-2 级（看版本和画面宽度），提亮的效果还会放大它；
# 矩阵不写明，没有标记的视频会按 BT.601 转
TO_RGB = "in_color_matrix=bt709:in_range=tv:out_range=pc:flags=bicubic+accurate_rnd"
TO_YUV = "out_color_matrix=bt709:out_range=tv:flags=bicubic+accurate_rnd"


def video_filters(steps: list, root: Path) -> str:
    """BT.709 视频进、BT.709 视频出"""
    return (f"scale={TO_RGB},{filters(steps, root)},scale={TO_YUV},format=yuv420p,"
            "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709")


def load(path: Path) -> list:
    return json.loads(Path(path).read_text(encoding="utf-8"))["steps"]


def run_ffmpeg(args: list, stdin: bytes = None) -> bytes:
    r = subprocess.run(["ffmpeg", "-v", "error", *map(str, args)], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode:
        raise SystemExit("ffmpeg 出错：" + r.stderr.decode(errors="replace")[-1500:])
    return r.stdout
