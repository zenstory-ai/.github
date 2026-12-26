# 数据格式与存储参考（v2）

本文件定义 `story-archetype-miner` 的本地文件轨、MongoDB 轨、公开导出 `dist/` 与私有账本的精确字段结构。所有字段名均与 `scripts/archetype_tool.py` 保持一致。

---

## 一、双轨存储布局

公开分发只导出 `dist/`；含 `book_id` 与 `fingerprint` 的私有映射只保存在本地 `.private/ledger.json`、批次 `manifest.json` 或 MongoDB 私有 `ledger` 集合。

| 逻辑实体 | 本地文件轨（零第三方依赖） | MongoDB `archetypes` 库（8 集合） | 是否公开 |
|---|---|---|---|
| 赛道目录 | 命令行参数或 `taxonomy.json` | `taxonomy` | 元数据进 `dist/` |
| 私有去重账本 | `.private/ledger.json` + 批次 `manifest.json` | `ledger` | 严禁公开 |
| 匿名样本维表 | 批次 `samples.json`（可多文件叠加） | `samples` | 仅聚合进 `dist/` |
| 原始抽取单元 | 批次 `raw_stories.json`（不可变追加） | `raw_stories` | 仅内部维护 |
| 单元归属映射 | 批次 `links.json` 或内嵌于 `clustering.json` | `links` | 仅内部维护 |
| 永久全局原型 | `prototypes.json` 或内嵌于 `clustering.json` | `prototypes`（配 `counters.prototype_seq`） | 导出到 `dist/` |
| 近义合并转发 | `redirects.json` 或内嵌于 `clustering.json` | `redirects` | 导出到 `dist/` |
| 赛道递归树 | `tree.json` 或 `clustering.json` 的 `nodes[]` | `track_trees` | 导出到 `dist/` |

---

## 二、核心数据结构（v2）

### 1. 纯递归指针树与合集文件（`tree.json` / `clustering.json`）

- 树由任意深度的递归 `nodes[]` 组成：内部节点只含 `id`、`name`、`children`（非空数组）；叶子节点只含 `id`、`name`、`prototype_ids`（非空字符串数组）。严禁在同一节点混装 `children` 与 `prototype_ids`，也不锁死两层上限。
- 脚本支持**分离式**（`--tree tree.json --prototypes prototypes.json --redirects redirects.json --links b0001/links.json b0002/links.json`）与**单文件合集式**（`clustering.json` 内含 `nodes`、`prototypes`、`links`、`redirects`，直接传给 `--tree`）。
- 每条原型必须包含 `world`（常用标准世界观顺序：`现代`、`古风`、`仙侠玄幻`、`末世系统`、`兽世异族`、`科幻怪谈`），同一叶子下的全部原型 `world` 必须一致。
- `variants` 基数约束（单赛道 `verify` 硬校验）：单书独立原型（`book_count == 1`）必须留空 `[]`；多书复现原型（`book_count >= 2`）每条变体严格 1-对-1 对应 1 本独立成员书，总数不超过 `min(book_count, 6)`。

```json
{
  "schema_version": "2.0",
  "track_id": "short/zhuiqi-huozangchang",
  "updated_at": "2026-12-18",
  "redirects": {
    "P00089": "P00001"
  },
  "nodes": [
    {
      "id": "W1",
      "name": "现代",
      "children": [
        {
          "id": "W1-1",
          "name": "寒心抽身与亲缘死局",
          "children": [
            {
              "id": "W1-1-1",
              "name": "急病遇险遭弃与旧物心死",
              "prototype_ids": [
                "P00001"
              ]
            }
          ]
        }
      ]
    }
  ],
  "prototypes": [
    {
      "id": "P00001",
      "world": "现代",
      "title": "急病发作被伴侣丢下，独自流产后决心离婚",
      "story": "伴侣的心早就偏到了外面人身上。主角深夜突发急症疼得直冒冷汗，正等着去医院，伴侣却因为第三者一通撒娇求助的电话，连看都不看一眼直接把她丢在家里。主角只好强撑着自己赶去医院，查出怀了身孕，只能一个人签字做完手术。术后她彻底看透对方的冷血和敷衍，没再哭闹争吵，平静地开始走离婚程序，干脆利落地结束了这段婚姻。",
      "variants": [
        "丈夫因暗恋女孩怕停电丢下药片跑了，主角送医撞见他陪对方产检，术后离婚跳槽去外地。"
      ]
    }
  ],
  "links": [
    {
      "uid": "S01-U00001",
      "sample_id": "S01-B001",
      "track_id": "short/zhuiqi-huozangchang",
      "batch_id": "b0001",
      "proto_id": "P00001"
    }
  ]
}
```

### 2. 匿名样本维表 `samples.json` 与禁止公开的黑名单字段

`samples.json` 由 `sample` 自动从 `manifest.json` 脱敏投影生成，只保留粗分桶客观结构字段（`word_band` 固定分桶为 `<5k`、`5k-8k`、`8k-10k`、`10k-13k`、`13k-20k`、`20k-30k`、`30k-100k`、`100k-300k`、`300k-1m`、`1m+`）：

```json
[
  {
    "sample_id": "S01-B001",
    "track_id": "short/zhuiqi-huozangchang",
    "track": "short/zhuiqi-huozangchang",
    "batch_id": "b0001",
    "mode": "short",
    "platform": "heiyan",
    "bucket": "现言",
    "year": 2026,
    "word_band": "8k-10k",
    "total_chapters": 4,
    "chapters_read": "all"
  }
]
```

**黑名单键（严禁出现在任何非私有文件与公开 `dist/` 中）**：
`verify` 与 `render` 会递归扫描所有对象键，一旦命中以下 11 个键立即报错阻断：
- 隐私与反查键：`book_id`、`book_name`、`author`、`source_file`、`raw_content`、`fingerprint`
- 伪热度与二手解读键：`tier`、`tier_lift`、`writing_tips`、`analysis`、`mbti`

### 3. 原始抽取单元 `raw_stories.json`

由 `merge-extracted` 合并各批 `extracted-*.json` 生成，每批写入后不可变，不存原书名与来源路径；长篇保留自然收口的 `chapter_range`（短篇为 `null` 或省略）：

```json
[
  {
    "uid": "L01-U00001",
    "sample_id": "L01-B001",
    "track_id": "long/dongfang-xuanhuan",
    "track": "long/dongfang-xuanhuan",
    "batch_id": "b0001",
    "bucket": "东方玄幻",
    "world": "仙侠玄幻",
    "chapter_range": "7-26",
    "title": "药铺识破奇蛊拒收重金，除毒赠医结交权贵",
    "story": "110-200 字脱敏白话故事单元。"
  }
]
```

### 4. 公开导出产物 `dist/`

运行 `render --dist-dir dist` 或 `mongo-render --dist-dir dist` 时写出三份文件：
- `dist/tracks/{mode}/{slug}.json`（格式化公开 JSON）
- `dist/tracks/{mode}/{slug}.min.json`（紧凑单行公开 JSON）
- `dist/reports/{mode}/{slug}.md`（带收敛表、高频 Top 10、共现 Top 10 与完整递归树的 Markdown 报告）

公开 JSON（v2）核心结构如下（`convergence` 默认采用分段自适应刻度：≤100 本每 10 本、100–500 每 50 本、500–2000 每 200 本、2000+ 每 500 本；共现边默认动态阈值 `min_co_books = max(2, ceil(n * 0.005))` 且每节点最多保留 `top_k = 8` 个邻居；长篇存在 `chapter_range` 时自动附带绝对章段 `chapter_bands` 与相对进度十分位 `progress_deciles`）：

```json
{
  "schema_version": "2.0",
  "meta": {
    "track_id": "short/zhuiqi-huozangchang",
    "track_code": "S01",
    "name": "追妻火葬场",
    "mode": "short",
    "slug": "zhuiqi-huozangchang",
    "books_count": 50,
    "platform_mix": {
      "heiyan": 22,
      "qimao": 22,
      "dianzhong": 6
    },
    "bucket_mix": {
      "现言": 25
    },
    "world_mix": {
      "现代": 71,
      "古风": 27
    },
    "world_book_mix": {
      "现代": 25,
      "古风": 9
    },
    "graph_thresholds": {
      "min_co_books": 2,
      "top_k": 8
    },
    "updated_at": "2026-12-18"
  },
  "summary": {
    "books_count": 50,
    "raw_units": 150,
    "prototypes": 146,
    "compression_ratio": 0.027,
    "tree_depth": 3,
    "branch_count": 18,
    "leaf_count": 24,
    "convergence": [
      {
        "books": 10,
        "avg_prototypes": 29.9,
        "marginal_new": 29.9
      }
    ]
  },
  "tree": [],
  "redirects": {},
  "prototypes": [
    {
      "id": "P00001",
      "world": "现代",
      "title": "急病发作被伴侣丢下，独自流产后决心离婚",
      "story": "110-200 字脱敏白话故事原型。",
      "variants": [],
      "branch_path": [
        {
          "id": "W1",
          "name": "现代"
        }
      ],
      "book_count": 2,
      "book_rate": 0.04,
      "platform_dist": {
        "heiyan": 1,
        "qimao": 1
      },
      "bucket_dist": {
        "现言": 2
      },
      "other_tracks": [],
      "co_occurs_with": []
    }
  ],
  "co_occurrence_edges": [
    {
      "source": "P00001",
      "target": "P00007",
      "co_books": 3,
      "jaccard": 0.25,
      "lift": 2.4
    }
  ]
}
```

长篇模式自动生成的两个位置字段键名固定：
- `chapter_bands`：`1-3`、`4-15`、`16-50`、`51-150`、`151+`
- `progress_deciles`：`0-10%`、`10-20%`、…、`90-100%`

> **长篇严并样本说明**：长篇前 50 章设定与玩法发散，在严格机制级零拉郎配归并下，50 本样本量中 `co_occurrence_edges` 为空或仅 1–5 条属正常现象；严禁为凑共现边而放宽合并标准或捏造关联。

---

## 三、长篇行号索引与满章计划

与 `story-long-analyze` 兼容，只记物理行号与字数，不截断正文：

- `chapter_index.csv` 表头：`chapter,title,start_line,end_line,char_count,source_locator`
- `plan.json` 中的单个满章批次：

```json
{
  "batch_id": "RAW-1-3",
  "chapters": [1, 2, 3],
  "titles": ["第1章 标题", "第2章 标题", "第3章 标题"],
  "start_line": 4,
  "end_line": 259,
  "char_count": 6978,
  "source_locator": "books/L01-B001/source.txt:L4-L259"
}
```

---

## 四、私有幂等账本 `.private/ledger.json`（严禁入公开仓）

使用 `platform:book_id` 复合键防同号冲突，用 `fingerprints`（书名与作者的 SHA-1 摘要）防跨平台搬运重复抽样，用 `chapters_read` 数组记录长篇已读章段以便 `--continue-long` 分段续读：

```json
{
  "schema_version": "2.0",
  "processed_books": {
    "qimao:2038435": {
      "sample_id": "S01-B001",
      "platform": "qimao",
      "book_id": "2038435",
      "fingerprint": "4d51d964e361d10bee8d44f92a0715506dfbfb4b",
      "track": "short/zhuiqi-huozangchang",
      "track_id": "short/zhuiqi-huozangchang",
      "batch_id": "b0001",
      "mode": "short",
      "chapters_read": ["all"],
      "committed_at": "2026-12-18T00:00:00Z"
    }
  },
  "fingerprints": {
    "4d51d964e361d10bee8d44f92a0715506dfbfb4b": "qimao:2038435"
  }
}
```
