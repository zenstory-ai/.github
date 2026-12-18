---
name: story-archetype-miner
description: 从完结小说语料中无损通读并提炼纯净脱敏的具体故事原型，经同构归并、特色变体保留与自底向上情境聚枝，构建并增量维护故事原型树与真实共现图谱。当用户要求从小说语料抽取故事原型、搭建或增量扩充故事原型库、把多批具体故事整理成树、或对已有原型树做近义合并与局部拆枝时使用。
license: MIT
---

# 故事原型提炼与成树（Story Archetype Miner）

把大批完结小说提纯成**抗模型腐化的纯净具体故事原型**，并自底向上维护成一棵可增量演进的故事原型树。

`<SKILL_DIR>` 指本技能所在目录；配套脚本为 [scripts/archetype_tool.py](scripts/archetype_tool.py)（仅依赖 Python 3.9+ 标准库），数据字段细则见 [references/data-format.md](references/data-format.md)。

## 四条硬边界

1. **只存故事本身，不写二手解读。** 每条规范原型只留 `title`（14–26 字）与 `story`（110–210 字客观白描），外加可选 `variants`（同构书里值得保留的独特细节，每条 20–35 字一句）。**严禁附带“设计结构 / 成立支点 / 上下文接口 / 写作建议”等会随模型升级腐化的解读。**
2. **一字不截，语义全归 AI，零文本工程。** 绝不对正文做等距切窗、首尾截断或按字数裁剪，绝不用 TF-IDF、关键词相似度等文本工程代替阅读理解。脚本只管纯物理行号索引、满章排批、幂等账本、结构校验与精确统计；所有阅读、剧情聚合、增量归并、近义合并与局部拆枝全由 Agent 完成。
3. **脱敏重写与私有账本隔离。** 提炼时用第三人称中性称谓（主角、伴侣、旧爱、长老、同门、权贵子弟等）重写，剥离原书名、角色姓名、宗门/功法专名、原文原句以及低俗糟粕。原书 `book_id` 与来源路径只记入本地私有 `ledger.json`，绝不写入公开原型库。
4. **稳定 ID，局部演进，不锁固定阶段。** 底层 `prototypes[]` 分配永久全局 ID（`P01`…，跨赛道共用，只增不改），`tree[]` 只是轻量指针视图。枝干从具体故事自底向上长出，绝不硬套固定“4 阶段大纲”或模糊抽象分类。

## 阅读模式分流（短篇 vs 长篇）

| 语料形态 | 无损阅读方式 | 抽取与聚合方式 |
|---|---|---|
| **短篇（≤3 万字）** | `--mode short`：输出完整原文文件 `books/<id>.txt`，一字不截 | Agent 全文通读每本，直抽 2–3 条独立具体故事单元 |
| **长篇（>3 万字 / 千章）** | 优先直接复用 `story-long-analyze` 已产出的 `剧情/*.md`（免重读原文）；否则 `--mode long` 或 `plan-long` 建纯物理行号索引 `chapter_index.csv` 并按 **3 章/批（≤2.5 万字）** 排批 | Agent 按行号**满章完整通读**，边读边维护跨批剧情线表（`open`/`closed`）；读完连续区间后只读批读笔记聚合已自然收口的完整「剧情单元」，再提纯脱敏 |

## 标准流程

### 1. 幂等抽样与无损排批（脚本）

运行 `<SKILL_DIR>/scripts/archetype_tool.py sample` 从语料目录抽样，自动对照 `--ledger` 跳过已处理过的 `book_id`（防止一书多标签在跨赛道抽样时重复计数）：

```bash
# 短篇：导出完整原文与批次清单（一字不截）
python3 "<SKILL_DIR>/scripts/archetype_tool.py" sample \
  --corpus-dir /path/to/corpus \
  --mode short \
  --tag 追妻火葬场 \
  --limit 50 \
  --batch-size 10 \
  --ledger .private/ledger.json \
  --out-dir work/batch-run-01

# 长篇：导出完整原文、纯行号索引 chapter_index.csv 与 3 章/批满章计划 plan.json
python3 "<SKILL_DIR>/scripts/archetype_tool.py" sample \
  --corpus-dir /path/to/long-corpus \
  --mode long \
  --category 东方玄幻 \
  --chapters 1-30 \
  --chapters-per-batch 3 \
  --limit 10 \
  --ledger .private/ledger.json \
  --out-dir work/long-run-01
```

单本长篇或已有 `story-long-analyze` 的 `chapter_index.csv` 可直接跑 `plan-long` 生成满章阅读计划：

```bash
python3 "<SKILL_DIR>/scripts/archetype_tool.py" plan-long \
  --chapter-index 拆文库/某长篇/chapter_index.csv \
  --chapters 1-30 \
  --output work/plan.json
```

### 2. 无损阅读、聚合与纯净抽取（Agent）

- **短篇抽取**：按批读取 `work/.../batches/batch-*.json` 指向的完整原文 `source_file`（多批并行委派子代理），每本写出 2–3 条独立成戏的脱敏故事单元。
- **长篇抽取（单书一子代理，多书并行）**：
  1. 若目标书已有 `story-long-analyze` 拆出的 `剧情/*.md`，直接读取其中的完整剧情单元做脱敏提纯，跳过重读原文；
  2. 否则按 `plan.json` 顺序逐批读取（每批 3 满章、凭 `start_line..end_line` 全文直读），将每章简明事实与**跨章剧情线表**（同线沿用固定 ID，标 `open`/`closed`）写入 `batch_notes.md`，让跨十余章的伏笔与多线交织得以完整追踪；
  3. 读完本轮连续区间后，**只通读 `batch_notes.md`（不重读原文）**，将自然收口（`closed`）的完整冲突线聚合为独立「剧情单元」（跳过仍未收口的 `open` 线与纯过渡章），再脱敏改写为纯净故事原型，保留 `sample_id`、`chapter_range`、`bucket`。
- **单条纯净要求**：只含 `title` 与 `story`，把处境、具体动作或物件、转折、结果客观讲清；跳过低俗擦边或无独立戏眼的流水账。

各批抽取完成后，用脚本合并为统一的原始单元清单（自动分配 `U0001`…，兼容扁平数组与按书嵌套数组）：

```bash
python3 "<SKILL_DIR>/scripts/archetype_tool.py" merge-extracted \
  --inputs work/batch-run-01/extracted-*.json \
  --out work/batch-run-01/raw.json
```

### 3. 归并、留变体与成树（Agent）

- **归并与 `variants` 规矩**：
  - 底层戏眼相同、仅换道具或场景的单元合并为同一条规范原型；戏眼本身不同的保持独立，不硬揉。
  - 主标题与主白描可自然容纳 1–2 个轻量并列（“或 A 或 B”）；从第 3 个有辨识度的同构变体起，改把独特的那一笔浓缩成 1 句话写入该原型的 `variants[]`（精选保留 5–6 条即可）。
- **首轮冷启动（尚无 `tree.json`）**：对本批原始单元完成同构归并、分配永久 ID（`P01`…），从具体故事出发自底向上自然聚成「**主枝（6–9 根）→ 子枝（每主枝 2–4 根）→ 叶子（每子枝 2–6 条）**」。
- **后续批次增量挂载（已有 `tree.json`）**：Agent 直接搜索并浏览已有 `tree.json`，对每条新单元三选一——① 命中已有原型：追加 `member_uids`，有新特色补 1 条 `variant`，树不动；② 确认新原型：分配顺延新 ID 挂入最贴合子枝；③ 现有子枝装不下时在对应主枝下新增子枝或新增主枝。跨赛道复现直接复用已有全局 `Pxx` ID。

### 4. 校验、记账与渲染公开报告（脚本）

```bash
python3 "<SKILL_DIR>/scripts/archetype_tool.py" verify \
  --tree tree.json \
  --raw work/batch-run-01/raw.json

python3 "<SKILL_DIR>/scripts/archetype_tool.py" render \
  --tree tree.json \
  --raw work/batch-run-01/raw.json \
  --public-json dist/tree-public.json \
  --report dist/report.md

python3 "<SKILL_DIR>/scripts/archetype_tool.py" commit-ledger \
  --manifest work/batch-run-01/manifest.json \
  --ledger .private/ledger.json
```

`verify` 检查 ID 唯一、叶子与 `prototypes` 严丝合缝、`redirects` 无环且目标有效，并列出超载枝干清单。`render` 计算每条原型的复现书数、200 次随机书序平均收敛曲线、真实同书共现 Top 对，输出不含私有信息的公开 JSON 与 Markdown 树。

### 5. 定期 AI 树整理（局部调树与近义清理）

每累计新增 1–2 批后，由 Agent 亲自做两件轻量维护（不做全盘推倒重聚）：
- **局部拆枝**：`verify` 报出某子枝超过 **8–10 条**（或主枝超过 **5–6 根子枝**）时，Agent 只通读这根超载枝干下的原型，将其局部一分为二，其他枝干纹丝不动。
- **近义合并**：Agent 浏览相邻兄弟子枝，发现后补批次产生与旧原型实质同构的条目（如 `P89` 与 `P12`），将 `P89` 并入 `P12`（保留特色到 `variants` 与 `member_uids`），并在 `tree.json` 的 `redirects` 记入 `"P89": "P12"`，保证历史引用与共现统计不断链。
