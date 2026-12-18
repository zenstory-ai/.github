# 数据格式参考

## 1. 公开原型树 `tree.json`（单真源）

`prototypes[]` 保存全部永久原型（平铺、ID 只增不改），`tree[]` 只保存枝干名称与指针列表，`redirects` 保存历史近义合并映射。

```json
{
  "root_title": "故事原型库",
  "prototypes": [
    {
      "id": "P01",
      "title": "危急送医或病发求救时被弃，伴侣驰援轻恙旧爱",
      "story": "100-200 字纯净脱敏故事白描，不附带二手解读与写作建议。",
      "variants": [
        "可选：第 3 本起补充的 20-35 字特色切片"
      ],
      "tracks": ["追妻火葬场"],
      "member_uids": ["U001", "U004"]
    }
  ],
  "tree": [
    {
      "branch_id": "T1",
      "name": "危急关头的抛弃与恩将仇报",
      "children": [
        {
          "sub_id": "T1-1",
          "name": "就医与产检危急时被抛下",
          "prototype_ids": ["P01"]
        }
      ]
    }
  ],
  "redirects": {
    "P89": "P01"
  }
}
```

## 2. 原始抽取合并文件 `raw.json`

由各批次 `extracted-*.json` 合并而成，仅使用内部 `sample_id`（不存原书名与路径），供 `verify` 与 `render` 计算书数、收敛曲线与真实同书共现：

```json
[
  {
    "uid": "U001",
    "sample_id": "B01",
    "bucket": "豪门BE",
    "track": "追妻火葬场",
    "title": "原始单元标题",
    "story": "100-200 字纯净脱敏故事白描"
  }
]
```

## 3. 私有幂等账本 `.private/ledger.json`（严禁入公开仓）

记录已经处理过的 `book_id`，确保同一本书在跨标签或跨批次抽样时绝不重复进入。

```json
{
  "processed_books": {
    "2038435": {
      "sample_id": "B01",
      "track": "追妻火葬场",
      "mode": "short",
      "committed_at": "2026-12-18T00:00:00Z"
    }
  }
}
```
