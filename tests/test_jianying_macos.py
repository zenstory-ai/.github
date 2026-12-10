"""用一个算法已知的假剪辑软件处理测量卡，看命令行能不能把它的效果还原回来。要 ffmpeg、numpy、Pillow。

  python3 -B -m unittest tests.test_jianying_macos

缺依赖时跳过；设 JIANYING_TESTS_REQUIRED=1 则改为报错。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
    from PIL import Image
    if not shutil.which("ffmpeg"):
        raise ImportError("ffmpeg")
except ImportError as missing:
    if os.environ.get("JIANYING_TESTS_REQUIRED") == "1":
        raise
    raise unittest.SkipTest(f"缺依赖：{missing}")

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "jianying-macos" / "scripts"


def save(path, a):
    Image.fromarray(np.clip(np.floor(a + 0.5), 0, 255).astype(np.uint8)).save(path)


def read(path):
    return np.asarray(Image.open(path).convert("RGB"), np.float64)


def tint(a):
    """只改颜色：压暗部、提红、通道互相掺"""
    r, g, b = np.moveaxis(a / 255, -1, 0)
    return np.stack([r ** 0.8 * 0.9 + 0.1 * g, g ** 1.2, 0.8 * b + 0.1 * r], -1) * 255


def soft_sharpen(a, side="both", amount=0.6, radius=5):
    """h = 原图 - 高斯模糊；side=dark 时只压暗侧"""
    k = np.exp(-np.arange(-20, 21) ** 2 / (2 * radius ** 2))
    k /= k.sum()
    b = np.pad(a, ((20, 20), (20, 20), (0, 0)), "symmetric")
    b = sum(w * b[i:i + a.shape[0]] for i, w in enumerate(k))
    b = sum(w * b[:, i:i + a.shape[1]] for i, w in enumerate(k))
    h = a - b
    return a + amount * (np.minimum(h, 0) if side == "dark" else h)


def small_sharpen(a, value):
    """3x3 核，力度和数值成正比"""
    n = np.pad(a, ((1, 1), (1, 1), (0, 0)), "edge")
    cross = n[:-2, 1:-1] + n[2:, 1:-1] + n[1:-1, :-2] + n[1:-1, 2:]
    diagonal = n[:-2, :-2] + n[:-2, 2:] + n[2:, :-2] + n[2:, 2:]
    return a + value * (0.006 * (4 * a - cross) + 0.002 * (4 * a - diagonal))


class JianyingMatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = Path(cls.tmp.name)
        cls.run_script("cards.py", cls.d)
        cls.color, cls.detail = read(cls.d / "color.png"), read(cls.d / "detail.png")
        # 代替真实画面：平滑的彩色底加细节，颜色都不在色卡的格点上
        y, x = np.mgrid[0:360, 0:480]
        wave = np.stack([120 + 70 * np.sin(x / 37 + k) * np.cos(y / (29 + 5 * k)) for k in range(3)], -1)
        wave += 18 * (((x // 9 + y // 7) % 3) - 1)[..., None]
        save(cls.d / "scene.png", wave)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @staticmethod
    def run_script(script, *args, ok=True):
        r = subprocess.run([sys.executable, "-B", SCRIPTS / script, *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if ok and r.returncode:
            raise AssertionError(r.stderr.decode() + r.stdout.decode())
        return r.stdout.decode()

    def detail_fit(self, after: dict, at):
        for v, a in after.items():
            save(self.d / f"detail-{v}.png", a)
        out = self.run_script("measure.py", "detail", "--before", self.d / "detail.png", "--after",
                              *[f"{v}={self.d}/detail-{v}.png" for v in after], "--at", at)
        return json.loads(out)

    def verdict(self, after):
        save(self.d / "v.png", after)
        return json.loads(self.run_script("measure.py", "color", "--before", self.d / "color.png", "--after", self.d / "v.png"))["verdict"]

    def test_whole_look_is_recovered_on_an_unseen_picture(self):
        """锐化、调色、压暗边：颜色表、核、半径、顺序都从导出图量出来，没量过的画面上没有整体偏亮偏暗"""
        save(self.d / "color-tint.png", tint(self.color))
        self.run_script("measure.py", "color", "--before", self.d / "color.png", "--after", self.d / "color-tint.png",
                        "--out", self.d / "tint.cube")
        (self.d / "tint.json").write_text('{"steps": [{"lut": "tint.cube"}]}')
        self.run_script("render.py", "apply", self.d / "tint.json", self.d / "scene.png", self.d / "tinted.png")
        self.assertLess(abs((read(self.d / "tinted.png") - tint(read(self.d / "scene.png"))).mean()), 0.15)
        small = self.detail_fit({10: small_sharpen(self.detail, 10), 20: small_sharpen(self.detail, 20)}, 30)["paste"]
        dark = self.detail_fit({15: soft_sharpen(self.detail, "dark")}, 15)["paste"]
        (self.d / "try.json").write_text(json.dumps({"steps": [dark, {"lut": "tint.cube"}, small]}))
        look = self.d / "scene.png"
        for step in (lambda a: small_sharpen(a, 30), tint, lambda a: soft_sharpen(a, "dark")):      # 每步存成 8 位再进下一步
            save(self.d / "scene-look.png", step(read(look)))
            look = self.d / "scene-look.png"
        self.run_script("render.py", "search", self.d / "try.json", "--pair", self.d / "scene.png", look, "--out", self.d / "look.json")
        steps = json.loads((self.d / "look.json").read_text())["steps"]
        self.assertEqual([next(iter(s)) for s in steps], ["kernel", "lut", "detail"])
        self.run_script("render.py", "apply", self.d / "look.json", self.d / "scene.png", self.d / "ours.png")
        d = read(self.d / "ours.png") - read(look)
        self.assertLess(np.abs(d).mean(), 0.7)
        self.assertLess(abs(d.mean()), 0.25)

    def test_radius_strength_and_side_are_recovered(self):
        for side, light in (("both", 0.6), ("dark", 0.0)):
            with self.subTest(side):
                best = self.detail_fit({15: soft_sharpen(self.detail, side)}, 15)["candidates"][0]["step"]["detail"]
                self.assertAlmostEqual(best["sigma"], 5, delta=0.6)
                self.assertAlmostEqual(best["dark"], 0.6, delta=0.04)
                self.assertAlmostEqual(best["light"], light, delta=0.04)

    def test_effects_a_colour_table_cannot_hold_are_told_apart(self):
        self.assertEqual(self.verdict(tint(self.color)), "color")
        self.assertEqual(self.verdict(small_sharpen(tint(self.color), 10)), "edges")
        lit = tint(self.color)
        lit[900:, 300:800] += 25                      # 像「认出脸再提亮」：只动一块地方
        self.assertEqual(self.verdict(lit), "position")

    def test_unusable_exports_are_refused(self):
        card = Image.open(self.d / "detail.png")
        card.resize((540, 720)).save(self.d / "half.png")
        card.resize((1000, 1333), Image.BICUBIC).resize((1080, 1440), Image.BICUBIC).save(self.d / "resampled.png")
        source = ["--source", self.d / "detail.png"]
        for before, after, word in (("half", None, "尺寸"), ("resampled", None, "缩放"), ("color", None, "拿错图"),
                                    ("detail", "detail", "没套上"), ("detail", "color", "拿错图")):
            with self.subTest(before=before, after=after):
                out = self.run_script("measure.py", "check", *source, "--before", self.d / f"{before}.png",
                                      *(["--after", self.d / f"{after}.png"] if after else []), ok=False)
                self.assertIn("不能用", out)
                self.assertIn(word, out)

    def test_one_changed_pixel_is_not_equal(self):
        a = np.full((20, 30, 3), 128.0)
        save(self.d / "same-a.png", a)
        a[3, 4, 1] += 1
        save(self.d / "same-b.png", a)
        save(self.d / "small.png", a[:10])
        for other, expect, code in (("same-a", "equal", 0), ("same-b", "equal", 1), ("same-b", "different", 0),
                                    ("same-a", "different", 1), ("small", "report", 2)):
            with self.subTest(other=other, expect=expect):
                r = subprocess.run([sys.executable, "-B", SCRIPTS / "compare-images.py", self.d / "same-a.png", self.d / f"{other}.png",
                                    "--expect", expect], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertEqual(r.returncode, code, r.stderr.decode())

    def test_video_is_not_darkened(self):
        """灰阶视频过一遍什么都不改的步骤，亮度不变（有的 ffmpeg 缺省的转换在 1080 宽时压暗约 2 级）"""
        (self.d / "same.json").write_text('{"steps": [{"detail": {"sigma": 3, "light": 0, "dark": 0}}]}')
        raw = ["ffmpeg", "-v", "error", "-y"]
        grey = np.linspace(40, 200, 1080).astype(np.uint8)[None].repeat(64, 0)
        yuv = grey.tobytes() + bytes([128]) * (grey.size // 2)
        subprocess.run(raw + ["-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "1080x64", "-i", "-", "-c:v", "libx264", "-qp", "0",
                              self.d / "grey.mp4"], input=yuv * 5, check=True)
        self.run_script("render.py", "apply", self.d / "same.json", self.d / "grey.mp4", self.d / "grey-out.mp4")
        out = subprocess.run(raw + ["-i", self.d / "grey-out.mp4", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                             stdout=subprocess.PIPE, check=True).stdout
        self.assertAlmostEqual(float(np.frombuffer(out, np.uint8)[:grey.size].mean()), float(grey.mean()), delta=0.3)

    def test_entrance_curve_is_read_from_video(self):
        """0.4 倍放大到原大、同时淡入，0.8 秒，先快后慢"""
        frames = []
        for i in range(45):
            p = 1 - (1 - min(i / 30 / 0.8, 1)) ** 2
            f, w = np.full((200, 400), 128.0), round(300 * (0.4 + 0.6 * p) / 2)
            f[80:120, 200 - w:200 + w] += 120 * p
            frames.append(np.stack([f] * 3, -1).astype(np.uint8))
        save(self.d / "base.png", np.full((200, 400, 3), 128.0))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "400x200", "-r", "30", "-i", "-",
                        "-vf", "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd,format=yuv420p", "-crf", "8",
                        self.d / "in.mp4"], input=np.stack(frames).tobytes(), check=True)
        r = json.loads(self.run_script("measure.py", "overlay", "--before", self.d / "base.png", "--after", self.d / "in.mp4"))
        for key, start in (("scale", 0.4), ("opacity", 0.0)):
            self.assertEqual(r["in"][key]["power"], 2, key)
            self.assertAlmostEqual(r["in"][key]["seconds"], 0.8, delta=0.06)
            self.assertAlmostEqual(r["in"][key]["from"], start, delta=0.051)
        self.assertEqual(r["out"], {"scale": None, "opacity": None})


if __name__ == "__main__":
    unittest.main()
