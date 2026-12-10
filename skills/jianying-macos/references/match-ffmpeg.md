# 用 ffmpeg 还原剪映的画面效果

同一张图在剪映里导一张不加效果的、一张加效果的，两张一比就知道效果做了什么。先按 `SKILL.md`「还原」里的表分清每样效果是哪类。

一套效果建一个工作目录，在里面建 `exports/`（导出图）和 `look/`（结果）。例子是一组「亮度 +27、色温 -10、锐化 30、清晰 31，外加一个滤镜」。

## 1. 列清单，生成卡片

先问清软件版本、系统，要每个滤镜和特效带缩略图的截图。再把参数拆开：

- **颜色类**：调色面板整组一张色卡，每个滤镜一张。没有现成换算，每组新参数、每个新强度都要导。
- **锐化类**：每样单独导锐化卡，导要用的数值，再加一档差一倍左右的，用来看是不是成正比。一个特效有几个滑杆时，只变强度，其余固定成要用的值。
- **叠加类**：字幕、贴图、动画，见 [overlay.md](overlay.md)。

先查 [jianying-measured.md](jianying-measured.md)：版本相同，锐化类和文字直接用表里的数，不用导；版本不同或问不到，按那份开头的「版本不同怎么复核」做。

```bash
python3 "<SKILL_DIR>/scripts/cards.py" cards
```

另外从还没调色、没有字幕的片子里抽至少 5 张真实画面，明暗、远近、有脸没脸都有，缩放裁切到出片尺寸。明暗不同的 2 张用来选步骤，其余只用来验收：

```bash
ffmpeg -ss 12.5 -i 片子.mp4 -frames:v 1 -vf "scale=1080:1440:force_original_aspect_ratio=increase:in_color_matrix=bt709:out_range=pc:flags=bicubic+accurate_rnd,crop=1080:1440,format=rgb24" 真实1.png
```

## 2. 从剪映导出

照 [calibration-exports.md](calibration-exports.md) 填好导出清单。能操作本机剪映就自己导，界面操作见 [export-and-verify.md](export-and-verify.md)；不能就把清单连同 `cards/` 和真实画面交给操作剪映的人。导完色卡、锐化卡、每张真实画面都查一遍（`--source` 换成对应的素材），不合格的重导：

```bash
python3 "<SKILL_DIR>/scripts/measure.py" check --source cards/color.png --before exports/color-原样.png --after exports/color-调色.png exports/color-滤镜.png
```

它认得出尺寸不对、被缩放、效果没套上、拿错图。只漏了其中一两样效果的它看不出来，第 5 步会露出来。

## 3. 量

颜色类，每层一张表：

```bash
python3 "<SKILL_DIR>/scripts/measure.py" color --before exports/color-原样.png --after exports/color-调色.png --out look/grade.cube
```

`verdict` 是 `color` 才会写出表。`edges` 是锐化没关，重导。`position` 先确认清晰、锐化、暗角都关了；都关了还这样，就是会看画面内容的效果，停下来告诉对方做不了。

没用过的滤镜还要在一张有人脸的真实画面上单独导一次，不带 `--out` 再查：色卡上没有脸，会认脸的滤镜在色卡上不一定露馅。

```bash
python3 "<SKILL_DIR>/scripts/measure.py" color --before exports/真实1-原样.png --after exports/真实1-只滤镜.png
```

锐化类，每样单独量，`--after` 写「数值=图」，`--at` 写要还原的数值：

```bash
python3 "<SKILL_DIR>/scripts/measure.py" detail --before exports/detail-原样.png --after 30=exports/detail-锐化30.png 15=exports/detail-锐化15.png --at 30
```

`paste` 是候选步骤，下一步用。`notes` 说力度不成正比，就照要用的数值导一张、只用那张量。`paste` 是空的，说明这两种公式都解释不了，这一步还原不了：告诉对方，问能不能换效果或去掉。

## 4. 拼步骤，选顺序

把每一步写进 `look/try.json`；量出来有几个候选的，把 `paste` 整个列表放在那一步的位置。颜色表路径相对这个文件：

```json
{"steps": [[{"kernel": {"edge": -0.108, "corner": -0.084}}, {"sharpen": 30}],
           {"clarity": 31},
           {"lut": "grade.cube"},
           {"lut": "filter.cube"}]}
```

```bash
python3 "<SKILL_DIR>/scripts/render.py" search look/try.json --pair exports/真实1-原样.png exports/真实1-整套.png --pair exports/真实2-原样.png exports/真实2-整套.png --out look/look.json
```

它把每种顺序、每个候选都真跑一遍 ffmpeg，最好的写进 `look/look.json`。测试卡上最准的候选到真实画面上不一定最准，所以由真实画面定。

- **剪映**：顺序已经量过（锐化、清晰 → 调色 → 滤镜 → 特效），照这个写，加 `--keep-order` 只挑候选。全是查表的、没有候选，就直接把文件存成 `look.json`，跳到第 5 步。验收不过再去掉 `--keep-order` 搜顺序，比已知顺序好 0.3 以上才换。
- **别的软件**：搜顺序。5 步两三分钟；再多就先按界面上的层次排好，用 `--keep-order`。

步骤的种类和写法见 `scripts/steps.py` 开头。

## 5. 在没用过的真实画面上验收

```bash
python3 "<SKILL_DIR>/scripts/render.py" compare look/look.json --pair exports/真实3-原样.png exports/真实3-整套.png --pair exports/真实4-原样.png exports/真实4-整套.png --sheet look/对照.jpg --font 中文字体.ttf
```

三项都过才算过：`mean` 2.5 以下，`p99` 12 以下，`sharpness` 0.9–1.1。

- `mean` 是每像素平均差，`p99` 是 99% 的像素差在多少以内，都是 0–255；`nothing` 是什么都不做时的差。剪映实测过两套，`mean` 0.9–2.2、`p99` 5–10，并排看不出差别。
- `sharpness` 是我们和目标的锐度之比。真实画面多半偏软，少一步锐化、锐化写错，`mean` 几乎不变，只有这一项露馅。
- 打开对照图看一遍，「差」那一列（放大了 8 倍）应该是均匀的淡纹。明显集中在脸上、某个颜色上或画面四角，多半还有一步没还原；剪映已知的例外见换算表「没量准」。

某一张比别的差很多，多半是导出时漏套了一两样：

```bash
python3 "<SKILL_DIR>/scripts/render.py" missing look/look.json --pair exports/真实4-原样.png exports/真实4-整套.png
```

「少了 X」排第一、`mean` 又只有「全套」的一半以下，就是漏了 X，请对方重导这一张。几张都差得多，是我们量错或少了一步，回第 3 步。

## 6. 用到出片里

```bash
python3 "<SKILL_DIR>/scripts/render.py" graph look/look.json --video     # 滤镜串，接进自己的 ffmpeg 命令
python3 "<SKILL_DIR>/scripts/render.py" apply look/look.json 输入.mp4 输出.mp4
```

按最终出片的分辨率套，先缩放到出片尺寸再套效果，字幕、贴图最后画上去（软件里的效果连字幕也盖住时反过来，见 [overlay.md](overlay.md)）。接进已有流程时用 `--video` 那一串，或照它写明转换方式：ffmpeg 有几处缺省会舍去小数，每过一步画面暗一点，这里都补过了。`.cube` 里每格已经加了半级，专给 ffmpeg 的 8 位 `lut3d` 用。

留档：`look.json`、`.cube`、原始参数、软件版本、量的日期、验收的数，再留一张真实画面和它的「原样」「整套」导出。剪映改版后拿这张重导一次「整套」，和旧导出一样就不用重做。
