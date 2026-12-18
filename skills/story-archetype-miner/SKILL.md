---
name: story-archetype-miner
description: 从完结小说语料中提炼纯净脱敏的具体故事原型，经同构归并、特色变体保留与自底向上情境聚枝，构建并增量维护故事原型树与真实共现图谱。当用户要求从小说语料抽取故事原型、搭建或增量扩充故事原型库、把多批具体故事整理成树、或对已有原型树做近义合并与局部拆枝时使用。
license: MIT
---

# 故事原型提炼与成树（Story Archetype Miner）

把大批完结小说提纯成**抗模型腐化的纯净具体故事原型**，并自底向上维护成一棵可增量演进的故事原型树。

`<SKILL_DIR>` 指本技能所在目录；配套脚本为 [scripts/archetype_tool.py](scripts/archetype_tool.py)（仅依赖 Python 3.9+ 标准库），数据字段细则见 [references/data-format.md](references/data-format.md)。

## 四条硬边界

1. **只存故事本身，不写二手解读。** 每条规范原型只留 `title`（12–24 字）与 `story`（100–200 字客观白描），外加可选 `variants`（同构书里值得保留的独特细节，每条 20–35 字一句）。**严禁附带“设计结构 / 成立支点 / 上下文接口 / 写作建议”等会随模型升级腐化的解读。**
2. **语义全归 AI，脚本只管 I/O 与账本。** 读稿提纯、增量检索比对、同构归并、定期近义巡检和局部拆枝全由 Agent 直接阅读和搜索完成；绝不用 TF-IDF、关键词相似度或滑动窗口等文本工程代替阅读理解。
3. **脱敏重写与私有账本隔离。** 提炼时用第三人称中性称谓（主角、伴侣、旧爱、新伴侣、合作方、医生等）重写，剥离原书名、角色姓名、原文原句以及极端暴力/低俗糟粕。原书 `book_id` 与来源路径只记入本地私有 `ledger.json`，绝不写入公开原型库。
4. **稳定 ID，局部演进，不锁固定阶段。** 底层 `prototypes[]` 分配永久全局 ID（`P01`…，跨赛道共用，只增不改），`tree[]` 只是轻量指针视图。枝干从具体故事自底向上长出，绝不硬套固定“4 阶段大纲”或模糊抽象分类。

## 采样分档（短篇 vs 长篇）

| 语料形态 | 采样方式 | 单本抽取目标 |
|---|---|---|
| **短篇（≤3 万字）** | `--mode short`：按全篇等距切 9 个阅读窗（每窗 ~360 字）覆盖完整起落 | 2–3 条独立具体故事单元 |
| **长篇（100+ 章）** | `--mode long`：禁止稀疏抽全书；只取连续章节弧（默认 `--long-chapters 1-15` 黄金开篇，或按目录锁定的 5–10 章完整副本/高潮弧） | 每段连续弧抽 1–3 条完整故事单元 |

## 标准流程

### 1. 分层抽样与幂等切批（脚本）

运行 `<SKILL_DIR>/scripts/archetype_tool.py sample` 从语料目录抽样，自动对照 `--ledger` 跳过已处理过的 `book_id`（防止一书多标签在跨赛道抽样时重复计数），按 10 本/批输出到临时工作目录：

```bash
python3 "<SKILL_DIR>/scripts/archetype_tool.py" sample \
  --corpus-dir /path/to/corpus \
  --mode short \
  --tag 追妻火葬场 \
  --limit 50 \
  --batch-size 10 \
  --ledger .private/ledger.json \
  --out-dir work/batch-run-01
```

长篇语料将 `--mode` 改为 `long`，并用 `--long-chapters 1-15` 指定连续章节区间。

### 2. 并行纯净抽取（Agent）

按批读取 `work/.../batches/batch-*.json`（多批可并行委派子代理），每批写出对应的 `extracted-*.json`：
- 每条单元只含 `title` 与 `story`，把处境、具体动作或物件、转折、结果客观讲清；
- 独立成戏：一条单元本身就是能看懂画面的具体故事（整篇主干或强张力局部事件皆可）；
- 跳过纯属低俗暴力或无独立戏眼的段落；
- 保留 `sample_id` 与 `bucket` 供下游频次和共现统计。

各批抽取完成后，用脚本合并为统一的原始单元清单（自动分配 `U0001`…）：

```bash
python3 "<SKILL_DIR>/scripts/archetype_tool.py" merge-extracted \
  --inputs work/batch-run-01/extracted-*.json \
  --out work/batch-run-01/raw.json
```

### 3. 归并、留变体与成树（Agent）

- **归并与 `variants` 规矩**：
  - 底层戏眼相同、仅换道具或场景的单元合并为同一条规范原型；戏眼本身不同的保持独立，不硬揉。
  - 主标题与主白描可自然容纳 1–2 个轻量并列（“或 A 或 B”）；从第 3 个有辨识度的同构变体起，不再往主文里堆砌，改把独特的那一笔浓缩成 1 句话写入该原型的 `variants[]`（精选保留 5–6 条即可）。
- **首轮冷启动（尚无 `tree.json`）**：
  - 对本批全部原始单元完成同构归并，分配永久 ID（`P01`…）；
  - 从具体故事出发，自底向上自然聚成「**主枝（6–9 根）→ 子枝（每主枝 2–4 根）→ 叶子（每子枝 2–6 条）**」写入 `tree.json`。
- **后续批次增量挂载（已有 `tree.json`）**：
  - Agent 直接搜索、浏览已有 `tree.json` 中的规范原型，对每条新单元做三选一：
    1. **命中已有原型**：追加 `member_uids`（或跨赛道新增引用），有新特色则补 1 条 `variant`，树不动；
    2. **确认新原型**：分配顺延新 ID（如 `P66`），挂入最贴合的现有子枝；
    3. **现有子枝装不下**：在对应主枝下新增子枝，或出现全新大情境时新增主枝。
  - 若同一原型跨赛道复现，复用已有全局 `Pxx` ID，不建重复副本。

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

`verify` 只做确定性检查：ID 唯一、叶子与 `prototypes` 严丝合缝、`redirects` 无环且目标有效、统计每根子枝/主枝当前条数并列出超载清单。`render` 计算每条原型的复现书数、200 次随机书序平均收敛曲线、真实同书共现 Top 对，并输出不含私有信息的公开 JSON 与 Markdown 树。

### 5. 定期 AI 树整理（局部调树与近义清理）

每累计新增 1–2 批后，由 Agent 亲自做两件轻量维护（不做全盘推倒重聚）：
- **局部拆枝**：`verify` 报出某子枝超过 **8–10 条**（或主枝超过 **5–6 根子枝**）时，Agent 只通读这根超载枝干下的原型，将其局部一分为二，其他枝干纹丝不动。
- **近义合并**：Agent 浏览相邻兄弟子枝，发现后补批次产生与旧原型实质同构的条目（如 `P89` 与 `P12`），将 `P89` 并入 `P12`（保留特色到 `variants` 与 `member_uids`），并在 `tree.json` 的 `redirects` 记入 `"P89": "P12"`，保证历史引用与共现统计不断链。
