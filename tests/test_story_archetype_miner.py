import csv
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
    def test_short_sampling_preserves_full_text_and_ledger_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            corpus = root / "corpus"
            ledger = root / "private" / "ledger.json"
            full_text = "开端细节。<br>" + ("中段完整正文内容。" * 400) + "<br>结尾反转落点。"
            make_book(corpus, "1001", "书甲", "总裁豪门", ["追妻火葬场", "打脸虐渣"], full_text)
            make_book(corpus, "1002", "书乙", "现实生活", ["追妻火葬场", "打脸虐渣"], "乙正文完整内容。" * 200)
            make_book(corpus, "1003", "书丙", "现实生活", ["打脸虐渣"], "丙正文完整内容。" * 200)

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

            # Verify full unmodified text is preserved (zero truncation, no windows)
            batch1 = json.loads((out1 / "batches" / "batch-1.json").read_text(encoding="utf-8"))
            self.assertNotIn("windows", batch1[0])
            src_file = Path(batch1[0]["source_file"])
            self.assertTrue(src_file.is_file())
            content = src_file.read_text(encoding="utf-8")
            self.assertEqual(len(content), batch1[0]["chars"])
            if "开端细节。" in content:
                self.assertIn("结尾反转落点。", content)
                self.assertEqual(content.count("中段完整正文内容。"), 400)

            # Commit ledger, then sample overlapping tag -> already-processed books skipped
            rc = run_tool("commit-ledger", "--manifest", str(out1 / "manifest.json"), "--ledger", str(ledger))
            self.assertEqual(rc.returncode, 0, rc.stderr)
            self.assertEqual(json.loads(rc.stdout)["added"], 2)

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

    def test_long_mode_builds_line_index_and_lossless_full_chapter_plan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            corpus = root / "corpus"
            lines = ["书名：测试长篇", "作者：无名"]
            # Mix Arabic, spaced, and Chinese-zero headings to verify real-world headings
            headings = [
                "第 1 章 初入山门",
                "第2章 暗算与反击",
                "第三章 试炼开启",
                "第4章 绝境破境",
                "第一千零一章 终局伏笔",
                "第6章 尘埃落定",
                "第7章 新的征程",
            ]
            for idx, h in enumerate(headings, start=1):
                lines.append(h)
                lines.append(f"这是第{idx}章第一段完整正文。" * 10)
                lines.append(f"这是第{idx}章结尾反转。" * 10)
            make_book(corpus, "2001", "长篇甲", "东方玄幻", ["玄幻"], "<br>".join(lines), chapters=7)

            out = root / "run-long"
            r = run_tool(
                "sample",
                "--corpus-dir", str(corpus),
                "--mode", "long",
                "--chapters", "1-6",
                "--chapters-per-batch", "3",
                "--limit", "5",
                "--out-dir", str(out),
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            batch = json.loads((out / "batches" / "batch-1.json").read_text(encoding="utf-8"))
            self.assertEqual(batch[0]["chapters"], 7)
            self.assertEqual(batch[0]["planned_batches"], 2)

            plan = json.loads(Path(batch[0]["plan_file"]).read_text(encoding="utf-8"))
            self.assertEqual(plan["batches"][0]["batch_id"], "RAW-1-3")
            self.assertEqual(plan["batches"][0]["chapters"], [1, 2, 3])
            self.assertEqual(plan["batches"][1]["batch_id"], "RAW-4-6")
            self.assertEqual(plan["batches"][1]["chapters"], [4, 5, 6])

            # Verify line numbers point to the exact full unmodified text
            src_lines = Path(batch[0]["source_file"]).read_text(encoding="utf-8").splitlines()
            b1 = plan["batches"][0]
            b1_slice = "\n".join(src_lines[b1["start_line"] - 1 : b1["end_line"]])
            self.assertIn("第 1 章 初入山门", b1_slice)
            self.assertIn("这是第3章结尾反转。", b1_slice)
            self.assertNotIn("第4章 绝境破境", b1_slice)

            # Verify standalone plan-long can read a UTF-8-BOM chapter_index.csv (story-long-analyze format)
            csv_path = Path(batch[0]["chapter_index"])
            csv_bom = root / "chapter_index_bom.csv"
            csv_bom.write_bytes(b"\xef\xbb\xbf" + csv_path.read_bytes())
            with csv_path.open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 7)

            rp = run_tool(
                "plan-long",
                "--chapter-index", str(csv_bom),
                "--chapters", "4-7",
                "--chapters-per-batch", "2",
            )
            self.assertEqual(rp.returncode, 0, rp.stderr)
            p_res = json.loads(rp.stdout)
            self.assertEqual([b["batch_id"] for b in p_res["batches"]], ["RAW-4-5", "RAW-6-7"])

    def test_merge_flat_and_nested_verify_render_redirects_and_overload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Test nested format
            ext1 = root / "extracted-1.json"
            ext1.write_text(
                json.dumps(
                    [
                        {
                            "sample_id": "B01",
                            "bucket": "豪门BE",
                            "units": [
                                {"title": "旧病复发被抛弃", "story": "主角病发求救遭伴侣挂断，只因旧爱轻恙。"},
                                {"title": "静默留协议抽身", "story": "主角不再争吵，留下一纸离婚协议悄然离去。"},
                            ],
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            # Test flat format with chapter_range
            ext2 = root / "extracted-2.json"
            ext2.write_text(
                json.dumps(
                    [
                        {
                            "sample_id": "B02",
                            "chapter_range": "7-26",
                            "bucket": "现代虐恋",
                            "title": "产检大出血遭弃",
                            "story": "主角产检出血求助，伴侣却陪同旧爱参加典礼。",
                        },
                        {
                            "sample_id": "B02",
                            "chapter_range": "27-30",
                            "bucket": "现代虐恋",
                            "title": "不吵不闹清空旧物",
                            "story": "主角默默清空旧物注销号码，令归来的前任面对空屋。",
                        },
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            raw_path = root / "raw.json"
            rm = run_tool("merge-extracted", "--inputs", str(ext1), str(ext2), "--out", str(raw_path))
            self.assertEqual(rm.returncode, 0, rm.stderr)
            raw_units = json.loads(raw_path.read_text(encoding="utf-8"))
            self.assertEqual(len(raw_units), 4)
            self.assertEqual(raw_units[2]["chapter_range"], "7-26")

            tree_path = root / "tree.json"
            tree_path.write_text(
                json.dumps(
                    {
                        "root_title": "测试原型树",
                        "prototypes": [
                            {
                                "id": "P01",
                                "title": "危急求救时被抛弃，伴侣驰援轻恙旧爱",
                                "story": "主角突发险情求救，伴侣却赶去陪轻微不适的旧爱。",
                                "variants": ["产检大出血时对方正陪旧爱剪彩。"],
                                "member_uids": ["U0001", "U0003"],
                            },
                            {
                                "id": "P02",
                                "title": "心死静默抽身，留纸协议人去楼空",
                                "story": "主角不再质问挽留，清空旧物留协议后彻底消失。",
                                "member_uids": ["U0002", "U0004"],
                            },
                        ],
                        "tree": [
                            {
                                "branch_id": "T1",
                                "name": "抛弃与抽身",
                                "children": [
                                    {
                                        "sub_id": "T1-1",
                                        "name": "主子枝",
                                        "prototype_ids": ["P01", "P02"],
                                    }
                                ],
                            }
                        ],
                        "redirects": {"P99": "P01"},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # Set max-sub-size=1 to verify overload warning triggers deterministically
            rv = run_tool("verify", "--tree", str(tree_path), "--raw", str(raw_path), "--max-sub-size", "1")
            self.assertEqual(rv.returncode, 0, rv.stderr)
            vres = json.loads(rv.stdout)
            self.assertTrue(vres["ok"])
            self.assertEqual(len(vres["overloaded_sub_branches"]), 1)
            self.assertEqual(vres["overloaded_sub_branches"][0]["sub_id"], "T1-1")

            pub_json = root / "dist" / "public.json"
            rep_md = root / "dist" / "report.md"
            rr = run_tool(
                "render",
                "--tree", str(tree_path),
                "--raw", str(raw_path),
                "--public-json", str(pub_json),
                "--report", str(rep_md),
                "--curve-step", "1",
            )
            self.assertEqual(rr.returncode, 0, rr.stderr)
            pub = json.loads(pub_json.read_text(encoding="utf-8"))
            self.assertEqual(pub["summary"]["books_count"], 2)
            self.assertEqual(pub["summary"]["prototype_count"], 2)
            self.assertEqual(pub["prototypes"][0]["book_count"], 2)
            self.assertEqual(pub["prototypes"][0]["co_occurs_with"][0]["id"], "P02")
            self.assertIn("变体：产检大出血时对方正陪旧爱剪彩。", rep_md.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
