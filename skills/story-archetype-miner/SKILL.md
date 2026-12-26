---
name: story-archetype-miner
description: 从完结小说语料中无损通读并提炼脱敏的大白话故事原型，按世界观隔离归并、保留特色变体，自底向上构建并万本级增量维护递归故事原型树与真实同书共现图谱。支持本地文件（纯 Python 标准库）与可选 MongoDB 双轨存储。当用户要求抽取故事原型、搭建或增量扩充故事原型库、按世界观整理原型树、对原型树做近义合并与局部拆枝，或提到 story archetype mining / prototype tree 时使用。
license: MIT
---

# 故事原型提炼与成树

把大批完结小说提纯为脱敏、顺口的具体故事原型，按世界观隔离并自底向上维护成一棵可增量扩展的递归原型树。

`<SKILL_DIR>` 指本技能目录，`<PYTHON>` 指当前环境的 Python 3.9+ 可执行文件。

| 文件 | 何时打开 / 何时运行 |
|---|---|
| [scripts/archetype_tool.py](scripts/archetype_tool.py) | 抽样排批、合并原始单元、结构校验、提交账本、渲染公开 JSON 与报告，以及可选 MongoDB 入库与渲染（本地模式仅用 Python 3.9+ 标准库） |
| [references/data-format.md](references/data-format.md) | 编写或核对递归树 `nodes[]`、`prototypes`、`raw_stories`、`links`、`samples`、公开导出 `dist/`、私有账本或 MongoDB 8 集合字段结构时按需查阅 |

---

## 核心边界

以下四条为全流程硬边界，每批产出都须同时满足：

1. **只存大白话故事本身，不写二手解读**：
   - 每条规范原型只留 `world`、`title`（14–26 字）与 `story`（110–200 字），外加可选 `variants`（仅多书复现原型保留，每条对应 1 本独立成员书的独特细节，25–45 字直白一句，条数不超过 `min(book_count, 6)`；单书独立原型 `book_count == 1` 必须留空 `[]`）。严禁附带设计结构、成立支点、写作建议、人物画像等会随模型迭代失效的分析文本。
   - **大白话写作红线**：用日常顺口的白话讲清前因、动作、转折和结果；严禁顿号清单体、电报压缩腔和四字书面词连堆。`story` 必须只讲清单一可复用的冲突机制，严禁写成「有人……有人……也有……」「无论是……还是……抑或……」「或者……或者……」这类多案并举的综述拼盘腔；主干最多保留 1 处自然轻并列，其余同构差异全部放进 `variants[]`。`variants[]` 直接陈述单书具体变体情节，严禁多书拼盘或写「一本里 / 另一本里」这类书评腔。
   - ❌ 反例：
     > 伴侣偏宠旧爱、克扣家用、冷眼旁观，主角急症发作、孤立无援、独自送医，查出有孕后签字手术，彻底心死、递交协议、决绝离去。
     > 变体：一本里丈夫因女艺人胃痛半路弃妻，另一本里则因怕停电丢下药片。
   - ✅ 正例：
     > 伴侣的心早就偏到了外面人身上。主角深夜突发急症疼得直冒冷汗，正等着去医院，伴侣却因为第三者一通撒娇求助的电话，连看都不看一眼直接把她丢在家里。主角只好强撑着自己赶去医院，查出怀了身孕，只能一个人签字做完手术。术后她彻底看透对方的冷血和敷衍，没再哭闹争吵，平静地开始走离婚程序，干脆利落地结束了这段婚姻。
     > 变体：丈夫因暗恋女孩怕停电丢下药片跑了，主角送医撞见他陪对方产检，术后离婚跳槽去外地。
2. **一字不截，文字语义全归 AI，严禁字符串匹配处理文字**：
   - 严禁对正文做等距切窗、首尾截断或按字数裁剪；严禁用 TF-IDF、关键词相似度，或任何针对 `title`、`story`、`variants`、书名、正文的正则、禁词表、顿号计数、姓氏匹配、子串推断来代替阅读理解。
   - 脚本只负责物理章节行号索引、满章排批、幂等账本、纯 JSON 结构与集合校验（键名、类型、ID 引用、无环、同书零重复、同叶 `world` 一致）以及数学统计。阅读、世界观判定、白话自然度、脱敏纯净度、同构归并、局部拆枝与独立复核全部由 Agent 靠阅读理解完成，严禁编写正则或词表脚本去检查文字。
3. **严格脱敏、世界观隔离与同书零自合并**：
   - 提炼时用第三人称中性称谓（主角、伴侣、旧爱、长老、同门、权贵子弟等）重写，剥离原书名、角色姓名、专有宗门与功法名、原文原句以及低俗擦边内容。
   - 原书 `book_id`、来源路径与 `fingerprint` 只留在私有账本或私有集合，绝不进入公开文件；匿名 `samples` 只保留客观粗分桶字段（`platform`、`bucket`、`word_band`、`total_chapters`、`chapters_read` 及可选可靠 `year`），严禁写入跨平台不可比的伪热度字段（如 `tier`、`tier_lift`）。
   - **世界观隔离与颗粒度**：抽样尽量按题材与世界观分桶；归并与建树必须按 `world`（如 `现代`、`古风`、`仙侠玄幻`、`末世系统`、`兽世异族`、`科幻怪谈`）严格隔离，同一条原型与同一片叶子绝不跨世界观混装。单世界观原型不足 10 条的零碎小桶不单独开页签。
   - **同书零自合并与零同书同叶扎堆**：每条原型下同一个 `sample_id` 最多贡献 1 条 `uid`，严禁把同一本书的前中后三幕揉成同一条原型；同时按叙事功能与冲突阶段划分叶子（每片叶子保持 2–8 条原型、避免单原型孤叶），同一本书的多个片段应分散落入对应功能叶，避免把整本书塞进同一片叶子变成剧透汇总。
4. **永久全局 ID 与纯递归指针树**：
   - 底层 `prototypes` 分配永久全局 ID（`P00001`…，跨赛道共用，只增不改），近义合并后在 `redirects` 记录旧 ID 到新 ID 的转发映射，保证历史引用与共现不断链。
   - 树结构采用不限深度的纯递归指针节点 `nodes[]`（内部节点只放 `children`，叶子只放 `prototype_ids`，严禁混装，不内嵌原始归属列表）。枝干从具体故事自底向上长出，不硬套固定阶段模板。

---

## 阅读模式分流

| 语料形态 | 无损阅读方式 | 抽取与聚合方式 |
|---|---|---|
| **短篇（≤3 万字）** | `--mode short` 导出完整原文 `books/<sample_id>.txt`，一字不截 | 按 **5 本/批**并行委派子代理全文通读，每本直抽 2–3 条独立成戏、标明 `world` 的脱敏故事单元 |
| **长篇（>3 万字 / 千章）** | 优先复用 `story-long-analyze` 已产出的 `剧情/*.md` 免重读原文；否则默认满读**前 50 章**（覆盖黄金三章、首轮副本与首卷换地图），按物理章节切为 **5 片 × 10 章**（约 2–2.5 万字/片，一字不截）或用 `plan-long` 生成行号计划 | 推荐**两段式无损 Map-Reduce**：先并行派单轮轻量读取代理通读每 10 章切片，记录按章标明 `open` / `continued_and_closed` / `closed` 的事实笔记；再由 1 个单轮汇总代理通读全 5 段笔记，跨片缝合连续冲突弧并只提纯已收口（`closed`）单元（每本 3–5 条），脱敏并保留精确 `chapter_range`（每本落盘独立断点，避免多轮串行读滚雪球消耗上下文） |

---

## 标准流程

按下面六步顺序执行，不跳步。

### 第一步：纯度筛书、幂等抽样与无损排批

平台粗分类常混杂大量跨赛道书目（长篇读错 1 本会白耗 10–15 万字）。导正文前，先导出一批候选书目元数据（书名、简介、标签），由轻量 Agent 凭阅读理解筛出纯正核心书目（严禁用关键词或正则过滤），再对核心书运行 `sample` 导出正文。

脚本自动对照 `--ledger` 按 `platform:book_id` 复合键与跨平台标题作者 `fingerprint` 去重，导出匿名 `samples.json` 与私有 `manifest.json`（含 `entries[]`，长篇后续续读未读章段时附加 `--continue-long`）：

```bash
# 短篇：导出完整原文与 5 本/批清单
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" sample --corpus-dir /path/to/corpus --mode short --platform qimao --tag 追妻火葬场 --track-id short/zhuiqi-huozangchang --batch-id b0001 --limit 50 --batch-size 5 --id-prefix S01-B --ledger .private/ledger.json --out-dir work/b0001

# 长篇：导出完整前 50 章原文、行号索引 chapter_index.csv 与满章计划 plan.json
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" sample --corpus-dir /path/to/long-corpus --mode long --platform qidian --category 东方玄幻 --track-id long/dongfang-xuanhuan --batch-id b0001 --chapters 1-50 --chapters-per-batch 10 --limit 50 --batch-size 5 --id-prefix L01-B --ledger .private/ledger.json --out-dir work/long-b0001
```

单本长篇或已有 `story-long-analyze` 的 `chapter_index.csv` 可直接运行 `plan-long` 生成满章阅读计划：

```bash
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" plan-long --chapter-index work/chapter_index.csv --chapters 1-50 --output work/plan.json
```

### 第二步：分批并行通读与纯净抽取（Agent）

- **短篇抽取**：将 `batches/batch-*.json`（建议 5 本/批）并行委派给子代理，每个子代理通读本批全部 `source_file` 全文，按大白话红线每本产出 2–3 条独立成戏的脱敏单元，明确标注每条单元的 `world`（跳过低俗擦边与无独立戏眼的流水账，不凑数）。
- **长篇抽取**：
  1. 若目标书已有 `story-long-analyze` 产出的 `剧情/*.md`，直接读取其中的完整剧情单元脱敏提纯，跳过重读原文。
  2. 否则默认无损通读前 50 章（50 本即可跑出清晰收敛与章段分布），采用**两段式 Map-Reduce**：按物理章节切为 5 片 × 10 章，并行派单轮轻量读取代理产出按章标明 `open` / `continued_and_closed` / `closed` 的事实笔记；读完全 5 片后，由 1 个单轮汇总代理通读全部笔记，跨片缝合连续冲突弧并只提纯 3–5 条已自然收口（`closed`）的独立故事单元，脱敏重写并保留精确 `chapter_range`（跳过未收口线与纯过渡章）。
  3. **单书断点与异常隔离**：每本书完成即落盘独立断点文件；若某本书正文触发内容安全过滤或实读发现串赛道，须在单书粒度捕获跳过，不连累同批并行任务，事后从候补纯正核心书补足即可。

各批抽取完成后，运行 `merge-extracted` 合并为不可变批次的 `raw_stories.json`（兼容扁平数组与按书嵌套 `units` 数组；传 `--uid-prefix` 生成 `S01-U00001` 格式，省略则生成 `U0001`）：

```bash
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" merge-extracted --inputs work/b0001/extracted-1.json work/b0001/extracted-2.json --uid-prefix S01 --track-id short/zhuiqi-huozangchang --batch-id b0001 --output work/b0001/raw_stories.json
```

### 第三步：按世界观隔离归并与建树（Agent）

先把 `raw_stories.json` 按 `world` 切分，分别在各自世界观桶内归并、建树，最后再汇总：

- **严苛机制级同构与变体整理（零拉郎配）**：
  - 只有同时共享「相同的核心冲突起因」与「相同的破局/反转机制」（一条具体主干就能严丝合缝概括全部成员，无需写「或者/也可以」）的单元才允许合并；戏眼或金手指机制不同的单元必须诚实保留为单书独立原型（`book_count == 1`、`variants == []`）。**严禁为了凑高压缩率或高多书占比而设定固定原型条数上限**（尤其长篇前 50 章设定发散，强压条数会催生大量拉郎配）。同一原型下同一 `sample_id` 严禁出现两次。
  - 主 `story` 保持顺口大白话，最多 1 处自然轻并列；多书复现原型的每条 `variants[]` 须严格 1-对-1 对应 1 本独立成员书的辨识度差异（25–45 字直白一句，总数不超过 `min(book_count, 6)`）。
- **冷启动建树（尚无既有树）**：
  - 为规范原型分配顺延全局 ID（`P00001`…），产出 `links`（每条 `raw_stories` 的 `uid` 精确映射 1 条 `proto_id`）。
  - 顶层按世界观分根，向下自底向上自然聚出纯递归指针树 `nodes[]`（每片叶子建议 2–8 条、不超过 10 条；每个内部节点建议 2–5 个子节点、不超过 6 个）。
- **万本级增量挂载（已有原型库与树，两级语义路由）**：
  - 库量增大时严禁一次把全部原型全文塞进上下文，改走两级语义路由：先只读目标世界观下的枝干目录（各层 `id` 与 `name`），定位最贴合的 1–2 片候选叶子；再只展开这几片叶子下的 5–10 条原型全文，逐条三选一——① 命中已有原型：在 `links` 绑定该 `proto_id`（确认无同书重复），有新特色补 1 条 `variant`，树不动；② 确认新原型：分配新 ID 挂入对应叶子；③ 叶子装不下时在本地拆成同世界观子节点。跨赛道复现直接复用已有全局 `Pxxxxx` ID。

### 第四步：独立质检复核（Agent，入库前必过）

在校验入库与渲染前，另起未参与抽取和归并的独立复核视角（或只读复核子代理），通过直接阅读核查以下四项（严禁改用正则或词表脚本代替人工阅读复核）：

1. **白话自然度与语域纯净**：逐条抽查（短篇首批建议全量或按世界观高比例抽读），凡出现顿号清单体、电报压缩腔、四字书面词连堆、`story` 多案并举综述腔（「有人……有人……也有……」「无论是……还是……」「或者……或者……」），`variants` 出现多书拼盘、「一本里 / 另一本里」书评腔或缺失主语的残句，以及古风/仙侠等世界观混入现代网络词或职场术语（如「硬刚 / 秒杀 / 抄底 / 破纪录 / 入职 / 乌龙 / 不在场证明」），按 `Pxxxxx` 点名打回重写。
2. **世界观纯净度**：核查原型的 `world` 与故事实际设定一致，同一叶子内无跨世界观串戏。
3. **脱敏与零解读**：确认无原书名、角色真名、专有功法/宗门/学院名、二次元或影视 IP 擦边专名、单书碎数字与错别字，无原文原句、二手分析或写作建议。
4. **归属闭环、低扎堆与多轮零拉郎配核验**：核对原始单元 `uid` 全部落入 `links`，无遗漏、无同书重复合并，并结合 `verify` 的 `same_book_leaf_clumping` 诊断控制同书同叶扎堆；对全部多书原型逐条核对主 `story`、每条 `variants` 与其绑定的原始单元，凡发现核心起因或破局机制不符的成员书，按 `uid` 点名剔除独立为 `book_count == 1`、`variants == []` 的新原型，重写收窄后的母型并对剩余多书原型二次复核，直至零拉郎配收敛。

凡发现不合格条目，按编号点名打回修改，改完复检通过后再进入下一步。

### 第五步：结构校验、双轨入库与渲染公开产物（脚本）

公开分发只导出 `dist/` 目录，私有账本与原始映射留在本地或私有集合。按团队规模二选一：

**轨道 A：本地文件模式（默认，零第三方依赖）**

```bash
# 1. 全量结构校验（兼容单文件 clustering.json 或分离传 --prototypes/--redirects/--links）
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" verify --tree work/b0001/clustering.json --raw work/b0001/raw_stories.json --samples work/b0001/samples.json

# 2. 渲染公开 JSON、压缩 JSON 与 Markdown 报告到 dist/
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" render --tree work/b0001/clustering.json --raw work/b0001/raw_stories.json --samples work/b0001/samples.json --track-id short/zhuiqi-huozangchang --track-code S01 --track-name 追妻火葬场 --mode short --slug zhuiqi-huozangchang --dist-dir dist

# 3. 验收通过后再提交私有幂等账本
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" commit-ledger --manifest work/b0001/manifest.json --ledger .private/ledger.json
```

若仅渲染单文件报告，也可把 `--dist-dir dist` 替换为 `--public-json dist/tree-public.json --report dist/report.md`（可选 `--min-json`）。

**轨道 B：MongoDB 共享模式（万本级多赛道共享 `archetypes` 库 8 集合）**

MongoDB 命令在函数内延迟导入 `pymongo`；缺库时返回明确安装提示，不影响本地文件模式。默认连接 `ARCHETYPE_MONGO_URI` 或 `mongodb://localhost:27017/`：

```bash
# 首次建索引与可选导入赛道目录
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" mongo-init --db-name archetypes --taxonomy taxonomy.json

# 先全量结构校验，通过后再写入 8 集合；附 --dist-dir 可直接渲染 dist/；赛道整批返工重聚时附 --replace-track 安全清理该赛道旧归属与孤儿原型（不动其他赛道）
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" mongo-commit --tree work/b0001/clustering.json --raw work/b0001/raw_stories.json --manifest work/b0001/manifest.json --track-id short/zhuiqi-huozangchang --track-code S01 --track-name 追妻火葬场 --mode short --slug zhuiqi-huozangchang --dist-dir dist

# 后续随时从库中重渲染指定赛道公开产物
<PYTHON> "<SKILL_DIR>/scripts/archetype_tool.py" mongo-render --track-id short/zhuiqi-huozangchang --dist-dir dist
```

`verify` 强制阻断七类结构错误：节点混装 `children` 与 `prototype_ids`、v2 缺 `world` 或同叶跨世界观、同原型内重复 `sample_id`（含穿透 `redirects`）、单赛道 `variants` 基数越界（`book_count == 1` 非空或 `len(variants) > book_count`）、重定向环或悬空目标、`raw_stories / links / tree / samples` 覆盖不一致、以及公开数据中出现隐私或解读黑名单键；同时输出 `overloaded_leaves`、`overloaded_branches` 与 `same_book_leaf_clumping` 诊断。`render` 与 `mongo-render` 自动输出世界观分布（`world_mix`、`world_book_mix`）、分段自适应收敛曲线、动态剪枝共现边（`co_books / jaccard / lift`），长篇自动附带绝对章段（`chapter_bands`）与相对进度十分位（`progress_deciles`）。

### 第六步：定期局部调树与近义清理（Agent）

每累计新增 1–2 批后做轻量局部整理，不推倒重聚：

- **局部拆枝**：`verify` 或 `render` 报告 `overloaded_leaves`（默认 >10 条）或 `overloaded_branches`（默认 >6 个子节点）时，只通读超载节点下的原型，按情境局部拆成两个同世界观子节点，其余枝干不动。
- **近义合并**：浏览同一世界观的相邻叶子，把后补批次中与既有原型实质同构的条目（如 `P00215` 与 `P00012`）并入保留的 `P00012`——确认合并后无同书重复 `sample_id`，将精选特色写入 `P00012` 的 `variants[]`，从 `prototypes` 与叶子中移除被合并的冗余 ID（`P00215`），并在 `redirects` 记入 `"P00215": "P00012"`（历史 `links` 中的 `P00215` 会自动穿透解析到 `P00012`），重跑 `verify` 与 `render`（或 `mongo-commit`）生效。
