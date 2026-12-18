import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOL = REPO_ROOT / "skills" / "story-archetype-miner" / "scripts" / "archetype_tool.py"


def run_tool(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def make_book(corpus: Path, book_id: str, title: str, cat: str, tags: list[str], body: str, chapters: int = 9) -> None:
    d = corpus / f"{book_id}_{title}"
    d.mkdir(parents=True, exist_ok=True)
    meta = {
        "id": book_id,
        "title": title,
        "category2_name": cat,
        "chapter_count": chapters,
        "intro": f"{title}简介内容，用于抽样测试。",
        "book_tag_list": [{"title": t} for t in tags],
    }
    (d / "书籍信息.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    (d / "正文.txt").write_text(body, encoding="utf-8")


class StoryArchetypeMinerTests(unittest.TestCase):
    def test_short_sampling_and_cross_track_ledger_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            corpus = root / "corpus"
            ledger = root / "private" / "ledger.json"
            make_book(corpus, "1001", "书甲", "总裁豪门", ["追妻火葬场", "打脸虐渣"], "甲正文" * 600)
            make_book(corpus, "1002", "书乙", "现实生活", ["追妻火葬场", "打脸虐渣"], "乙正文" * 600)
            make_book(corpus, "1003", "书丙", "现实生活", ["打脸虐渣"], "丙正文" * 600)

            out1 = root / "run1"
            r1 = run_tool(
                "sample",
                "--corpus-dir", str(corpus),
                "--mode", "short",
                "--tag", "追妻火葬场",
                "--limit", "10",
                "--batch-size", "1",
                "--ledger", str(ledger),
                "--out-dir", str(out1),
            )
            self.assertEqual(r1.returncode, 0, r1.stderr)
            res1 = json.loads(r1.stdout)
            self.assertEqual(res1["selected"], 2)
            self.assertEqual(res1["batches"], 2)

            # Verify batch digest omits original title and book_id
            batch1 = json.loads((out1 / "batches" / "batch-1.json").read_text(encoding="utf-8"))
            self.assertNotIn("title", batch1[0])
            self.assertNotIn("book_id", batch1[0])
            self.assertEqual(len(batch1[0]["windows"]), 9)

            # Commit ledger, then sample under overlapping tag "打脸虐渣"
            rc = run_tool("commit-ledger", "--manifest", str(out1 / "manifest.json"), "--ledger", str(ledger))
            self.assertEqual(rc.returncode, 0, rc.stderr)
            self.assertEqual(json.loads(rc.stdout)["total_processed_books"], 2)

            out2 = root / "run2"
            r2 = run_tool(
                "sample",
                "--corpus-dir", str(corpus),
                "--mode", "short",
                "--tag", "打脸虐渣",
                "--limit", "10",
                "--ledger", str(ledger),
                "--out-dir", str(out2),
            )
            self.assertEqual(r2.returncode, 0, r2.stderr)
            res2 = json.loads(r2.stdout)
            self.assertEqual(res2["skipped_processed"], 2)
            self.assertEqual(res2["selected"], 1)

    def test_long_mode_extracts_contiguous_chapter_arc(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            corpus = root / "corpus"
            body = "\n".join(f"第{i}章 章节名{i}\n" + (f"第{i}章正文事件内容。" * 20) for i in range(1, 21))
            make_book(corpus, "2001", "长篇甲", "都市高武", ["高武"], body, chapters=20)

            out = root / "run-long"
            r = run_tool(
                "sample",
                "--corpus-dir", str(corpus),
                "--mode", "long",
                "--long-chapters", "3-5",
                "--limit", "5",
                "--out-dir", str(out),
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            batch = json.loads((out / "batches" / "batch-1.json").read_text(encoding="utf-8"))
            windows = batch[0]["windows"]
            self.assertEqual(len(windows), 3)
            self.assertTrue(windows[0].startswith("[Ch3 第3章"))
            self.assertTrue(windows[-1].startswith("[Ch5 第5章"))

    def test_verify_render_redirects_and_overloaded_branch_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ext1 = root / "extracted-1.json"
            ext1.write_text(
                json.dumps(
                    [
                        {
                            "sample_id": "B01",
                            "bucket": "豪门BE",
                            "track": "追妻",
                            "units": [
                                {"title": "原始事件一", "story": "主角在紧急时刻遭到抛下。"},
                                {"title": "原始事件二", "story": "主角留下一纸协议静默离开。"},
                            ],
                        },
                        {
                            "sample_id": "B02",
                            "bucket": "现实生活",
                            "track": "追妻",
                            "units": [
                                {"title": "原始事件三", "story": "伴侣再次在危急时刻失约。"},
                                {"title": "原始事件四", "story": "主角清空房间不再回头。"},
                            ],
                        },
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            raw_path = root / "raw.json"
            rm = run_tool("merge-extracted", "--inputs", str(ext1), "--output", str(raw_path))
            self.assertEqual(rm.returncode, 0, rm.stderr)

            tree_path = root / "tree.json"
            tree = {
                "root_title": "测试原型树",
                "prototypes": [
                    {
                        "id": "P01",
                        "title": "危急关头被弃赴旧爱之约",
                        "story": "主角突发急症求助，伴侣却赶去陪轻恙旧爱。",
                        "variants": ["另一变体：雨夜抛下高烧母女赴宴。"],
                        "member_uids": ["U0001", "U0003"],
                    },
                    {
                        "id": "P02",
                        "title": "静默退场留协议人去楼空",
                        "story": "主角彻底死心后安静搬空房间，只留协议。",
                        "member_uids": ["U0002", "U0004"],
                    },
                ],
                "tree": [
                    {
                        "branch_id": "T1",
                        "name": "测试主枝",
                        "children": [
                            {"sub_id": "T1-1", "name": "测试子枝", "prototype_ids": ["P01", "P02"]}
                        ],
                    }
                ],
                "redirects": {"P99": "P01"},
            }
            tree_path.write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8")

            # Verify passes and flags overloaded sub-branch when max-sub-size=1
            rv = run_tool("verify", "--tree", str(tree_path), "--raw", str(raw_path), "--max-sub-size", "1")
            self.assertEqual(rv.returncode, 0, rv.stderr)
            vres = json.loads(rv.stdout)
            self.assertTrue(vres["ok"])
            self.assertEqual(len(vres["overloaded_sub_branches"]), 1)

            # Render produces public JSON + Markdown with exact co-occurrence (2 books)
            pub_json = root / "public.json"
            report_md = root / "report.md"
            rr = run_tool(
                "render",
                "--tree", str(tree_path),
                "--raw", str(raw_path),
                "--public-json", str(pub_json),
                "--report", str(report_md),
            )
            self.assertEqual(rr.returncode, 0, rr.stderr)
            pub = json.loads(pub_json.read_text(encoding="utf-8"))
            self.assertEqual(pub["summary"]["books_count"], 2)
            self.assertEqual(pub["summary"]["prototype_count"], 2)
            self.assertEqual(pub["prototypes"][0]["book_count"], 2)
            self.assertEqual(pub["prototypes"][0]["co_occurs_with"][0]["co_books"], 2)
            self.assertIn("变体：", report_md.read_text(encoding="utf-8"))

            # Redirect cycle must fail verify
            tree["redirects"] = {"P98": "P99", "P99": "P98"}
            tree_path.write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8")
            rv_bad = run_tool("verify", "--tree", str(tree_path), "--raw", str(raw_path))
            self.assertNotEqual(rv_bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
