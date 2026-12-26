#!/usr/bin/env python3
"""Comprehensive unit tests for story-archetype-miner v2 (`archetype_tool.py`).

Uses only Python 3.9+ stdlib (`unittest`, `tempfile`, `unittest.mock`).
Self-contained: zero hardcoded external file paths.
"""

from __future__ import annotations

import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "skills" / "story-archetype-miner" / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import archetype_tool as tool


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = tool.main(argv)
    return rc, out.getvalue(), err.getvalue()


def _make_v2_bundle() -> tuple[dict, list[dict], list[dict], dict]:
    """Build a valid 3-level v2 recursive tree bundle with 2 worlds & 4 books."""
    prototypes = [
        {
            "id": "P00001",
            "world": "现代",
            "title": "急病被伴侣丢下后独自签字离场",
            "story": "主角深夜突发急症等待送医，伴侣却因外人求助转身离去。主角独自赶到医院完成处理，彻底看清对方的冷漠后平静办完离婚搬离旧居。",
            "variants": ["对方还顺手停掉副卡，主角当晚寄出协议并远赴外地。"],
        },
        {
            "id": "P00002",
            "world": "现代",
            "title": "公场放出监控证据反转舆论清算前夫",
            "story": "主角休整归来后在公开场合放出完整时间线与监控画面，彻底反转此前被泼的脏水，并当众接管产业解雇涉事伴侣。",
            "variants": [],
        },
        {
            "id": "P00003",
            "world": "古风",
            "title": "宫宴见夫君偏护外女当场焚信和离",
            "story": "女将归朝赴宴时撞见夫君当众护着外女，当即返府清出对方旧物并焚毁昔年信物，平静递上和离书不再回头。",
            "variants": [],
        },
    ]
    nodes = [
        {
            "id": "W1",
            "name": "现代",
            "children": [
                {
                    "id": "W1-1",
                    "name": "寒心抽身",
                    "children": [
                        {
                            "id": "W1-1-1",
                            "name": "急病遭弃与公场清算",
                            "prototype_ids": ["P00001", "P00002"],
                        }
                    ],
                }
            ],
        },
        {
            "id": "W2",
            "name": "古风",
            "children": [
                {
                    "id": "W2-1",
                    "name": "宫宴焚信和离",
                    "prototype_ids": ["P00003"],
                }
            ],
        },
    ]
    raw_stories = [
        {"uid": "S01-U00001", "sample_id": "S01-B00001", "track_id": "short/test-track", "batch_id": "b0001", "chapter_range": None, "title": "u1", "story": "s1"},
        {"uid": "S01-U00002", "sample_id": "S01-B00001", "track_id": "short/test-track", "batch_id": "b0001", "chapter_range": None, "title": "u2", "story": "s2"},
        {"uid": "S01-U00003", "sample_id": "S01-B00002", "track_id": "short/test-track", "batch_id": "b0001", "chapter_range": None, "title": "u3", "story": "s3"},
        {"uid": "S01-U00004", "sample_id": "S01-B00002", "track_id": "short/test-track", "batch_id": "b0001", "chapter_range": None, "title": "u4", "story": "s4"},
        {"uid": "S01-U00005", "sample_id": "S01-B00003", "track_id": "short/test-track", "batch_id": "b0001", "chapter_range": None, "title": "u5", "story": "s5"},
        {"uid": "S01-U00006", "sample_id": "S01-B00004", "track_id": "short/test-track", "batch_id": "b0001", "chapter_range": None, "title": "u6", "story": "s6"},
    ]
    links = [
        {"uid": "S01-U00001", "sample_id": "S01-B00001", "proto_id": "P00001"},
        {"uid": "S01-U00002", "sample_id": "S01-B00001", "proto_id": "P00002"},
        {"uid": "S01-U00003", "sample_id": "S01-B00002", "proto_id": "P00001"},
        {"uid": "S01-U00004", "sample_id": "S01-B00002", "proto_id": "P00099"},  # via redirect!
        {"uid": "S01-U00005", "sample_id": "S01-B00003", "proto_id": "P00001"},
        {"uid": "S01-U00006", "sample_id": "S01-B00004", "proto_id": "P00003"},
    ]
    samples = [
        {"sample_id": "S01-B00001", "track_id": "short/test-track", "batch_id": "b0001", "mode": "short", "platform": "heiyan", "bucket": "现言", "year": 2026, "word_band": "8k-10k", "total_chapters": 4, "chapters_read": "all"},
        {"sample_id": "S01-B00002", "track_id": "short/test-track", "batch_id": "b0001", "mode": "short", "platform": "qimao", "bucket": "现言", "year": None, "word_band": "10k-13k", "total_chapters": 6, "chapters_read": "all"},
        {"sample_id": "S01-B00003", "track_id": "short/test-track", "batch_id": "b0001", "mode": "short", "platform": "heiyan", "bucket": "现言", "year": 2026, "word_band": "8k-10k", "total_chapters": 3, "chapters_read": "all"},
        {"sample_id": "S01-B00004", "track_id": "short/test-track", "batch_id": "b0001", "mode": "short", "platform": "qimao", "bucket": "古言", "year": 2025, "word_band": "8k-10k", "total_chapters": 5, "chapters_read": "all"},
    ]
    clustering = {
        "schema_version": "2.0",
        "track_id": "short/test-track",
        "redirects": {"P00099": "P00050", "P00050": "P00002"},
        "nodes": nodes,
        "prototypes": prototypes,
        "links": links,
    }
    return clustering, raw_stories, samples, {
        "track_id": "short/test-track",
        "batch_id": "b0001",
        "entries": [
            dict(s, book_id=f"bk-{i}", fingerprint=f"fp-{i}")
            for i, s in enumerate(samples, 1)
        ],
    }


class TestZeroDepsAndLazyMongo(unittest.TestCase):
    def test_module_import_does_not_load_pymongo(self) -> None:
        self.assertNotIn("pymongo", sys.modules)

    def test_mongo_commands_fail_gracefully_without_pymongo(self) -> None:
        with mock.patch.dict(sys.modules, {"pymongo": None}):
            rc, _out, err = _run_cli(["mongo-init"])
            self.assertEqual(rc, 1)
            self.assertIn("pymongo", err)

            rc2, _out2, err2 = _run_cli(["mongo-render", "--track-id", "short/demo"])
            self.assertEqual(rc2, 1)
            self.assertIn("pymongo", err2)


class TestAdaptiveConvergenceAndCoOccurrence(unittest.TestCase):
    def test_adaptive_checkpoints_segments(self) -> None:
        self.assertEqual(tool.adaptive_checkpoints(0), [])
        self.assertEqual(tool.adaptive_checkpoints(12), [5, 10, 12])
        self.assertEqual(tool.adaptive_checkpoints(50), [10, 20, 30, 40, 50])
        self.assertEqual(tool.adaptive_checkpoints(100), list(range(10, 101, 10)))

        pts_500 = tool.adaptive_checkpoints(500)
        self.assertEqual(pts_500[:10], list(range(10, 101, 10)))
        self.assertEqual(pts_500[10:], [150, 200, 250, 300, 350, 400, 450, 500])

        pts_2000 = tool.adaptive_checkpoints(2000)
        self.assertEqual(pts_2000[0], 10)
        self.assertEqual(pts_2000[-1], 2000)
        self.assertTrue(22 <= len(pts_2000) <= 30)

        pts_10000 = tool.adaptive_checkpoints(10000)
        self.assertEqual(pts_10000[-1], 10000)
        self.assertIn(2500, pts_10000)
        self.assertIn(3000, pts_10000)
        # Bounded point count around ~25-45 even at 10,000 books
        self.assertTrue(35 <= len(pts_10000) <= 45)

    def test_compute_convergence_monotonic(self) -> None:
        b2p = {f"B{i:03d}": {f"P{i % 15:03d}", f"P{(i + 1) % 15:03d}"} for i in range(1, 51)}
        curve = tool.compute_convergence(b2p, perms=50, seed=42)
        self.assertEqual([pt["books"] for pt in curve], [10, 20, 30, 40, 50])
        self.assertEqual(curve[-1]["avg_prototypes"], 15.0)
        for i in range(1, len(curve)):
            self.assertGreaterEqual(curve[i]["avg_prototypes"], curve[i - 1]["avg_prototypes"])

    def test_co_occurrence_pruning_jaccard_lift_and_topk(self) -> None:
        # 4 books: P1 in {B1,B2,B3}, P2 in {B1,B2}, P3 in {B4}
        b2p = {"B1": {"P1", "P2"}, "B2": {"P1", "P2"}, "B3": {"P1"}, "B4": {"P3"}}
        p2b = {"P1": {"B1", "B2", "B3"}, "P2": {"B1", "B2"}, "P3": {"B4"}}
        edges, neighbors, min_co = tool.compute_co_occurrence(b2p, p2b, n_books=4, top_k=1)
        self.assertEqual(min_co, 2)
        self.assertEqual(len(edges), 1)
        e = edges[0]
        self.assertEqual(e["source"], "P1")
        self.assertEqual(e["target"], "P2")
        self.assertEqual(e["co_books"], 2)
        self.assertAlmostEqual(e["jaccard"], round(2 / 3, 3))
        self.assertAlmostEqual(e["lift"], round((2 * 4) / (3 * 2), 2))
        self.assertEqual(len(neighbors["P1"]), 1)

        # Dynamic threshold at n=1000 -> ceil(5) = 5
        edges_large, _, min_co_large = tool.compute_co_occurrence(b2p, p2b, n_books=1000)
        self.assertEqual(min_co_large, max(2, math.ceil(1000 * 0.005)))
        self.assertEqual(edges_large, [])


class TestV2ValidationAndRender(unittest.TestCase):
    def test_v2_happy_path_verify_and_render_with_redirects(self) -> None:
        clustering, raw_stories, samples, manifest = _make_v2_bundle()
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            tpath = tmp / "clustering.json"
            rpath = tmp / "raw_stories.json"
            spath = tmp / "samples.json"
            mpath = tmp / "manifest_private.json"
            tool.write_json(tpath, clustering)
            tool.write_json(rpath, raw_stories)
            tool.write_json(spath, samples)
            tool.write_json(mpath, manifest)

            rc, out, err = _run_cli(["verify", "--tree", str(tpath), "--raw", str(rpath), "--samples", str(spath)])
            self.assertEqual(rc, 0, err)
            res = json.loads(out)
            self.assertTrue(res["ok"])
            self.assertEqual(res["schema_mode"], "v2")
            self.assertEqual(res["tree_depth"], 3)
            self.assertEqual(res["books_count"], 4)
            self.assertEqual(res["prototype_count"], 3)

            # Also verify via private manifest (auto-anonymized) and render to dist-dir
            dist = tmp / "dist"
            rc2, out2, err2 = _run_cli([
                "render",
                "--tree", str(tpath),
                "--raw", str(rpath),
                "--manifest", str(mpath),
                "--dist-dir", str(dist),
                "--track-name", "测试追妻赛道",
                "--track-code", "S01",
                "--convergence-perms", "30",
            ])
            self.assertEqual(rc2, 0, err2)
            r_res = json.loads(out2)
            self.assertEqual(r_res["world_mix"], {"现代": 2, "古风": 1})
            self.assertEqual(r_res["world_book_mix"], {"现代": 3, "古风": 1})
            self.assertEqual(r_res["edges"], 1)  # P00001 + P00002 (via P00099 redirect!) co-occur in B1 & B2

            pub_json = json.loads((dist / "tracks/short/test-track.json").read_text(encoding="utf-8"))
            self.assertEqual(pub_json["meta"]["world_mix"], {"现代": 2, "古风": 1})
            self.assertEqual(pub_json["meta"]["world_book_mix"], {"现代": 3, "古风": 1})
            self.assertEqual(pub_json["co_occurrence_edges"][0]["co_books"], 2)
            self.assertTrue((dist / "tracks/short/test-track.min.json").exists())

            md_text = (dist / "reports/short/test-track.md").read_text(encoding="utf-8")
            self.assertIn("世界观分布", md_text)
            self.assertIn("现代 2条(3本)", md_text)
            self.assertIn("Lift", md_text)
            self.assertNotIn("bk-1", md_text)
            self.assertNotIn("fp-1", md_text)

    def test_v2_decoupled_files_and_multi_batch_raw(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            tree_only = {"schema_version": "2.0", "track_id": "short/test-track", "nodes": clustering["nodes"]}
            tool.write_json(tmp / "tree.json", tree_only)
            tool.write_json(tmp / "prototypes.json", clustering["prototypes"])
            tool.write_json(tmp / "redirects.json", clustering["redirects"])
            tool.write_json(tmp / "raw_b1.json", raw_stories[:3])
            tool.write_json(tmp / "raw_b2.json", raw_stories[3:])
            tool.write_json(tmp / "links_b1.json", clustering["links"][:3])
            tool.write_json(tmp / "links_b2.json", clustering["links"][3:])
            tool.write_json(tmp / "samples.json", samples)

            rc, out, err = _run_cli([
                "verify",
                "--tree", str(tmp / "tree.json"),
                "--prototypes", str(tmp / "prototypes.json"),
                "--redirects", str(tmp / "redirects.json"),
                "--raw", str(tmp / "raw_b1.json"), str(tmp / "raw_b2.json"),
                "--links", str(tmp / "links_b1.json"), str(tmp / "links_b2.json"),
                "--samples", str(tmp / "samples.json"),
            ])
            self.assertEqual(rc, 0, err)
            self.assertTrue(json.loads(out)["ok"])

    def test_overload_diagnostics_reported(self) -> None:
        # 11 prototypes in one leaf (> default max_leaf=10) and 7 children (> max_children=6)
        protos = [
            {"id": f"P{i:05d}", "world": "现代", "title": f"t{i}", "story": f"story {i}"}
            for i in range(1, 18)
        ]
        tree_doc = {
            "nodes": [
                {
                    "id": "W1",
                    "name": "现代",
                    "children": [
                        {"id": "W1-1", "name": "大叶子", "prototype_ids": [f"P{i:05d}" for i in range(1, 12)]},
                        {"id": "W1-2", "name": "c2", "prototype_ids": ["P00012"]},
                        {"id": "W1-3", "name": "c3", "prototype_ids": ["P00013"]},
                        {"id": "W1-4", "name": "c4", "prototype_ids": ["P00014"]},
                        {"id": "W1-5", "name": "c5", "prototype_ids": ["P00015"]},
                        {"id": "W1-6", "name": "c6", "prototype_ids": ["P00016"]},
                        {"id": "W1-7", "name": "c7", "prototype_ids": ["P00017"]},
                    ],
                }
            ],
            "prototypes": protos,
        }
        res = tool.validate_bundle(tree_doc)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["overloaded_leaves"]), 1)
        self.assertEqual(res["overloaded_leaves"][0]["id"], "W1-1")
        self.assertEqual(len(res["overloaded_branches"]), 1)
        self.assertEqual(res["overloaded_branches"][0]["id"], "W1")

    def test_same_book_leaf_clumping_diagnostic(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        # In _make_v2_bundle(), P00001 and P00002 share the same leaf W1-1-1, and both B1 & B2 appear in both prototypes
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertTrue(res["ok"])
        clump = res["same_book_leaf_clumping"]
        self.assertEqual(clump["clumped_books"], 2)
        self.assertEqual(clump["books_count"], 4)
        self.assertEqual(clump["clumped_rate"], 0.5)
        self.assertEqual(len(clump["clumped_leaves"]), 1)
        self.assertEqual(clump["clumped_leaves"][0]["id"], "W1-1-1")

        # Separate P00001 and P00002 into distinct leaves -> clumping drops to 0
        clustering["nodes"][0]["children"][0]["children"] = [
            {"id": "W1-1-1", "name": "急病遭弃", "prototype_ids": ["P00001"]},
            {"id": "W1-1-2", "name": "公场清算", "prototype_ids": ["P00002"]},
        ]
        res2 = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["same_book_leaf_clumping"]["clumped_books"], 0)
        self.assertEqual(res2["same_book_leaf_clumping"]["clumped_rate"], 0.0)
        self.assertEqual(res2["same_book_leaf_clumping"]["clumped_leaves"], [])

    def test_long_novel_chapter_bands_and_progress_deciles(self) -> None:
        protos = [
            {"id": f"P{i:05d}", "world": "仙侠玄幻", "title": f"长篇原型{i}", "story": f"长篇白描故事内容第{i}段"}
            for i in range(1, 6)
        ]
        raw_stories = [
            {"uid": "L01-U00001", "sample_id": "L01-B00001", "track_id": "long/xuanhuan", "chapter_range": "1-3", "title": "u1", "story": "s1"},
            {"uid": "L01-U00002", "sample_id": "L01-B00001", "track_id": "long/xuanhuan", "chapter_range": "8-15", "title": "u2", "story": "s2"},
            {"uid": "L01-U00003", "sample_id": "L01-B00001", "track_id": "long/xuanhuan", "chapter_range": "25-40", "title": "u3", "story": "s3"},
            {"uid": "L01-U00004", "sample_id": "L01-B00001", "track_id": "long/xuanhuan", "chapter_range": "95-110", "title": "u4", "story": "s4"},
            {"uid": "L01-U00005", "sample_id": "L01-B00001", "track_id": "long/xuanhuan", "chapter_range": "185-200", "title": "u5", "story": "s5"},
        ]
        links = [
            {"uid": f"L01-U0000{i}", "sample_id": "L01-B00001", "proto_id": f"P0000{i}"}
            for i in range(1, 6)
        ]
        samples = [
            {
                "sample_id": "L01-B00001",
                "track_id": "long/xuanhuan",
                "batch_id": "b0001",
                "mode": "long",
                "platform": "qidian",
                "bucket": "东方玄幻",
                "year": 2025,
                "word_band": "300k-1m",
                "total_chapters": 200,
                "chapters_read": "1-200",
            }
        ]
        tree_doc = {
            "schema_version": "2.0",
            "track_id": "long/xuanhuan",
            "nodes": [
                {
                    "id": "W3",
                    "name": "仙侠玄幻",
                    "children": [
                        {"id": "W3-1", "name": "全卷剧情", "prototype_ids": [f"P0000{i}" for i in range(1, 6)]}
                    ],
                }
            ],
            "prototypes": protos,
            "links": links,
        }
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            tool.write_json(tmp / "tree.json", tree_doc)
            tool.write_json(tmp / "raw.json", raw_stories)
            tool.write_json(tmp / "samples.json", samples)
            rc, _out, err = _run_cli([
                "render",
                "--tree", str(tmp / "tree.json"),
                "--raw", str(tmp / "raw.json"),
                "--samples", str(tmp / "samples.json"),
                "--public-json", str(tmp / "pub.json"),
                "--report", str(tmp / "report.md"),
                "--convergence-perms", "20",
            ])
            self.assertEqual(rc, 0, err)
            pub = json.loads((tmp / "pub.json").read_text(encoding="utf-8"))
            self.assertEqual(
                pub["summary"]["chapter_bands"],
                {"1-3": 1, "4-15": 1, "16-50": 1, "51-150": 1, "151+": 1},
            )
            dec = pub["summary"]["progress_deciles"]
            self.assertEqual(dec["0-10%"], 2)   # ch 1-3 (mid 2) & ch 8-15 (mid 11.5) out of 200
            self.assertEqual(dec["10-20%"], 1)  # ch 25-40 (mid 32.5)
            self.assertEqual(dec["50-60%"], 1)  # ch 95-110 (mid 102.5)
            self.assertEqual(dec["90-100%"], 1) # ch 185-200 (mid 192.5)
            self.assertEqual(sum(dec.values()), 5)

            md = (tmp / "report.md").read_text(encoding="utf-8")
            self.assertIn("绝对章段分布", md)
            self.assertIn("progress_deciles", md)
            self.assertIn("151+", md)
            self.assertIn("90-100%", md)


class TestNegativeValidationGuards(unittest.TestCase):
    def test_reject_mixed_children_and_prototype_ids(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        clustering["nodes"][0]["prototype_ids"] = ["P00001"]  # mixes children + prototype_ids
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("mixes children and prototype_ids" in e for e in res["errors"]))

    def test_reject_node_with_neither_children_nor_pids(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        clustering["nodes"].append({"id": "W9", "name": "空节点"})
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("neither children nor prototype_ids" in e for e in res["errors"]))

    def test_reject_cross_world_contamination_in_same_leaf(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        # Move 古风 P00003 into 现代 leaf W1-1-1
        clustering["nodes"][0]["children"][0]["children"][0]["prototype_ids"].append("P00003")
        clustering["nodes"] = [clustering["nodes"][0]]
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("mixes multiple worlds" in e for e in res["errors"]))

    def test_reject_missing_world_in_v2(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        del clustering["prototypes"][0]["world"]
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("missing world" in e for e in res["errors"]))

    def test_reject_duplicate_sample_id_within_same_prototype(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        # Point S01-U00002 (from S01-B00001) also to P00001 (which already has S01-U00001 from S01-B00001)
        clustering["links"][1]["proto_id"] = "P00001"
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("Duplicate sample_id within prototype 'P00001'" in e for e in res["errors"]))

    def test_reject_duplicate_sample_id_hidden_behind_redirect(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        # Redirect P00099 -> P00001 while B2 already has P00001 via U00003 and P00099 via U00004
        clustering["redirects"] = {"P00099": "P00001"}
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("Duplicate sample_id within prototype 'P00001'" in e for e in res["errors"]))

    def test_reject_variants_on_standalone_prototype(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        # P00003 only has 1 member book (S01-B00004), so variants must be empty
        clustering["prototypes"][2]["variants"] = ["单书原型不应携带变体"]
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("standalone prototype (book_count=1) must have empty variants" in e for e in res["errors"]))

    def test_reject_variants_exceeding_member_book_count(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        # P00002 has 2 member books (B00001, B00002 via redirect), so 3 variants must fail
        clustering["prototypes"][1]["variants"] = ["变体一", "变体二", "变体三"]
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("variants count (3) exceeds member book_count (2)" in e for e in res["errors"]))

    def test_reject_redirect_cycle(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        clustering["redirects"] = {"P00098": "P00099", "P00099": "P00098"}
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("Redirect cycle" in e for e in res["errors"]))

    def test_reject_redirect_active_source_and_missing_target(self) -> None:
        clustering, raw_stories, samples, _ = _make_v2_bundle()
        clustering["redirects"]["P00001"] = "P00002"  # source still active
        clustering["redirects"]["P00888"] = "P00999"  # missing target
        res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
        self.assertFalse(res["ok"])
        self.assertTrue(any("still exists in prototypes" in e for e in res["errors"]))
        self.assertTrue(any("target does not exist" in e for e in res["errors"]))

    def test_reject_legacy_v1_tree_field(self) -> None:
        v1_tree = {
            "root_title": "旧版树",
            "prototypes": [
                {"id": "P01", "world": "现代", "title": "t1", "story": "s1", "variants": []},
            ],
            "tree": [{"branch_id": "T1", "name": "主枝", "children": [{"sub_id": "T1-1", "name": "子枝", "prototype_ids": ["P01"]}]}],
            "redirects": {},
        }
        res = tool.validate_bundle(v1_tree)
        self.assertFalse(res["ok"])
        self.assertTrue(any("must contain 'nodes'" in e for e in res["errors"]))

    def test_reject_all_forbidden_privacy_and_slop_keys(self) -> None:
        for bad_key in sorted(tool.FORBIDDEN_PUBLIC_KEYS):
            with self.subTest(bad_key=bad_key):
                clustering, raw_stories, samples, _ = _make_v2_bundle()
                # Inject into prototypes or samples
                if bad_key in ("book_id", "book_name", "author", "fingerprint", "tier", "tier_lift"):
                    samples[0][bad_key] = "LEAK"
                else:
                    clustering["prototypes"][0][bad_key] = "SLOP"
                res = tool.validate_bundle(clustering, raw_stories=raw_stories, samples=samples)
                self.assertFalse(res["ok"])
                self.assertTrue(any(f"Forbidden key '{bad_key}'" in e for e in res["errors"]))

    def test_forbidden_key_scan_checks_beyond_index_200(self) -> None:
        big_list = [{"ok": i} for i in range(250)]
        big_list[245]["book_id"] = "SECRET"
        errs: list[str] = []
        tool.scan_forbidden_keys(big_list, "items", errs)
        self.assertEqual(len(errs), 1)
        self.assertIn("book_id", errs[0])


class TestLedgerAndSampling(unittest.TestCase):
    def test_sample_composite_ledger_fingerprint_dedup_and_long_segments(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            corpus = tmp / "corpus"
            # Book 1 & Book 2 share identical title+author across different IDs (fingerprint dedup!)
            for bdir_name, bid, bname, author, body in [
                ("1001_bookA", "1001", "错付十年", "作者甲", "第1章 开局\n正文内容一。\n第2章 推进\n正文内容二。\n第3章 爆发\n正文内容三。\n第4章 收尾\n正文内容四。\n"),
                ("2002_bookA_dup", "2002", "错付十年", "作者甲", "第1章 开局\n同书跨平台副本。\n"),
                ("1003_bookB", "1003", "另起炉灶", "作者乙", "第1章 第一\n内容A。\n第2章 第二\n内容B。\n第3章 第三\n内容C。\n第4章 第四\n内容D。\n"),
            ]:
                d = corpus / bdir_name
                d.mkdir(parents=True)
                tool.write_json(d / "书籍信息.json", {
                    "book_id": bid,
                    "book_name": bname,
                    "author": author,
                    "category2_name": "现言",
                    "tags": ["追妻"],
                    "chapter_count": 4,
                    "year": 2026,
                })
                (d / "正文.txt").write_text(body, encoding="utf-8")

            ledger_path = tmp / "ledger.json"
            out1 = tmp / "run1"
            rc, out, err = _run_cli([
                "sample",
                "--corpus-dir", str(corpus),
                "--mode", "long",
                "--platform", "heiyan",
                "--track-id", "long/zhuiqi",
                "--batch-id", "b0001",
                "--chapters", "1-2",
                "--chapters-per-batch", "2",
                "--ledger", str(ledger_path),
                "--out-dir", str(out1),
            ])
            self.assertEqual(rc, 0, err)
            sres = json.loads(out)
            # 1001 & 1003 selected; 2002 skipped due to identical fingerprint!
            self.assertEqual(sres["selected"], 2)
            self.assertEqual(sres["skipped_fingerprint"], 1)

            # Anonymous samples.json must pass forbidden key scan (no book_id/fingerprint)
            anon_samples = json.loads((out1 / "samples.json").read_text(encoding="utf-8"))
            f_errs: list[str] = []
            tool.scan_forbidden_keys(anon_samples, "samples", f_errs)
            self.assertEqual(f_errs, [])

            # Commit ledger -> composite keys heiyan:1001, heiyan:1003 with chapters_read=["1-2"]
            rc_c, out_c, err_c = _run_cli([
                "commit-ledger", "--manifest", str(out1 / "manifest.json"), "--ledger", str(ledger_path)
            ])
            self.assertEqual(rc_c, 0, err_c)
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            self.assertIn("heiyan:1001", ledger["processed_books"])
            self.assertEqual(ledger["processed_books"]["heiyan:1001"]["chapters_read"], ["1-2"])
            self.assertEqual(len(ledger["fingerprints"]), 2)

            # Continue reading chapters 3-4 on the same long books with --continue-long
            out2 = tmp / "run2"
            rc_2, out_2, err_2 = _run_cli([
                "sample",
                "--corpus-dir", str(corpus),
                "--mode", "long",
                "--platform", "heiyan",
                "--chapters", "3-4",
                "--continue-long",
                "--ledger", str(ledger_path),
                "--out-dir", str(out2),
            ])
            self.assertEqual(rc_2, 0, err_2)
            self.assertEqual(json.loads(out_2)["selected"], 2)
            # Re-commit appends "3-4" to chapters_read
            rc_c2, out_c2, err_c2 = _run_cli([
                "commit-ledger", "--manifest", str(out2 / "manifest.json"), "--ledger", str(ledger_path)
            ])
            self.assertEqual(rc_c2, 0, err_c2)
            self.assertEqual(json.loads(out_c2)["updated_segments"], 2)
            ledger2 = json.loads(ledger_path.read_text(encoding="utf-8"))
            self.assertEqual(ledger2["processed_books"]["heiyan:1001"]["chapters_read"], ["1-2", "3-4"])

    def test_plan_long_and_merge_extracted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            src = tmp / "novel.txt"
            src.write_text("第1章 初遇\n第一行<br>第二行\n第2章 决裂\n第三行\n第3章 反击\n第四行\n", encoding="utf-8")
            plan_out = tmp / "plan.json"
            rc, out, err = _run_cli([
                "plan-long",
                "--source", str(src),
                "--normalize-out", str(tmp / "norm.txt"),
                "--chapters", "1-3",
                "--chapters-per-batch", "2",
                "--output", str(plan_out),
            ])
            self.assertEqual(rc, 0, err)
            pres = json.loads(out)
            self.assertEqual(pres["total_chapters"], 3)
            self.assertEqual(pres["planned_batches"], 2)
            self.assertEqual(pres["batches"][0]["chapters"], [1, 2])
            self.assertEqual(pres["batches"][1]["chapters"], [3])

            # Test merge-extracted with v2 --uid-prefix
            ext = tmp / "extracted.json"
            tool.write_json(ext, [
                {"sample_id": "S01-B00001", "units": [{"title": "t1", "story": "s1"}, {"title": "t2", "story": "s2"}]}
            ])
            rc_m, out_m, err_m = _run_cli([
                "merge-extracted",
                "--inputs", str(ext),
                "--uid-prefix", "S01",
                "--track-id", "short/demo",
                "--batch-id", "b0001",
                "--out", str(tmp / "raw_v2.json"),
            ])
            self.assertEqual(rc_m, 0, err_m)
            merged = json.loads((tmp / "raw_v2.json").read_text(encoding="utf-8"))
            self.assertEqual([u["uid"] for u in merged], ["S01-U00001", "S01-U00002"])
            self.assertEqual(merged[0]["track_id"], "short/demo")


class _FakeCollection:
    def __init__(self) -> None:
        self.docs: dict[str, dict] = {}
        self.indexes: list = []

    def create_index(self, spec, **kwargs):
        self.indexes.append((spec, kwargs))

    def find_one(self, query: dict):
        if "_id" in query:
            doc = self.docs.get(query["_id"])
            return dict(doc) if doc is not None else None
        for d in self.docs.values():
            if all(d.get(k) == v for k, v in query.items()):
                return dict(d)
        return None

    def find(self, query: dict | None = None, projection: dict | None = None):
        query = query or {}
        out = []
        for d in self.docs.values():
            if all(d.get(k) == v for k, v in query.items()):
                out.append(dict(d))
        return out

    def update_one(self, filt: dict, update: dict, upsert: bool = False):
        key = filt["_id"]
        is_new = key not in self.docs
        if is_new:
            if not upsert:
                return
            self.docs[key] = {"_id": key}
        doc = self.docs[key]
        if is_new and "$setOnInsert" in update:
            for k, v in update["$setOnInsert"].items():
                doc.setdefault(k, v)
        if "$set" in update:
            for k, v in update["$set"].items():
                doc[k] = v
        if "$max" in update:
            for k, v in update["$max"].items():
                doc[k] = max(doc.get(k, 0), v)
        if "$addToSet" in update:
            for k, spec in update["$addToSet"].items():
                arr = list(doc.get(k) or [])
                items = spec["$each"] if isinstance(spec, dict) and "$each" in spec else [spec]
                for it in items:
                    if it not in arr:
                        arr.append(it)
                doc[k] = arr

    def delete_one(self, filt: dict):
        if "_id" in filt:
            self.docs.pop(filt["_id"], None)

    def delete_many(self, filt: dict):
        to_del = [k for k, d in self.docs.items() if all(d.get(fk) == fv for fk, fv in filt.items())]
        for k in to_del:
            self.docs.pop(k, None)


class _FakeDB:
    def __init__(self) -> None:
        self._cols: dict[str, _FakeCollection] = {}

    def __getattr__(self, name: str) -> _FakeCollection:
        if name not in self._cols:
            self._cols[name] = _FakeCollection()
        return self._cols[name]


class TestMongoCommandsWithMock(unittest.TestCase):
    def test_mongo_init_commit_and_render_roundtrip(self) -> None:
        fake_db = _FakeDB()

        class _FakeClient:
            def __init__(self, uri, **kwargs):
                self.uri = uri

            def __getitem__(self, name: str):
                return fake_db

        fake_pymongo = mock.MagicMock()
        fake_pymongo.MongoClient = _FakeClient

        clustering, raw_stories, _samples, manifest = _make_v2_bundle()
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(sys.modules, {"pymongo": fake_pymongo}):
            tmp = Path(td)
            tax_file = tmp / "taxonomy.json"
            tool.write_json(tax_file, [{
                "track_id": "short/test-track",
                "track_code": "S01",
                "name": "测试赛道",
                "mode": "short",
                "slug": "test-track",
                "oh_story_pack": "skills/test.md",
            }])
            rc_i, out_i, err_i = _run_cli(["mongo-init", "--taxonomy", str(tax_file)])
            self.assertEqual(rc_i, 0, err_i)
            self.assertEqual(json.loads(out_i)["taxonomy_upserted"], 1)

            tool.write_json(tmp / "clustering.json", clustering)
            tool.write_json(tmp / "raw.json", raw_stories)
            tool.write_json(tmp / "manifest.json", manifest)

            rc_c, out_c, err_c = _run_cli([
                "mongo-commit",
                "--tree", str(tmp / "clustering.json"),
                "--raw", str(tmp / "raw.json"),
                "--manifest", str(tmp / "manifest.json"),
            ])
            self.assertEqual(rc_c, 0, err_c)
            cres = json.loads(out_c)
            self.assertEqual(cres["books_committed"], 4)
            self.assertEqual(fake_db.counters.find_one({"_id": "prototype_seq"})["seq"], 3)
            # Ledger stores composite key, samples has NO book_id/fingerprint
            self.assertIn("heiyan:bk-1", fake_db.ledger.docs)
            self.assertNotIn("book_id", fake_db.samples.docs["S01-B00001"])

            dist = tmp / "dist"
            rc_r, out_r, err_r = _run_cli([
                "mongo-render",
                "--track-id", "short/test-track",
                "--dist-dir", str(dist),
                "--convergence-perms", "20",
            ])
            self.assertEqual(rc_r, 0, err_r)
            self.assertTrue((dist / "tracks/short/test-track.json").exists())
            self.assertTrue((dist / "reports/short/test-track.md").exists())

    def test_mongo_commit_resolves_sample_id_from_raw_stories_for_minimal_links(self) -> None:
        fake_db = _FakeDB()

        class _FakeClient:
            def __init__(self, uri, **kwargs):
                self.uri = uri

            def __getitem__(self, name: str):
                return fake_db

        fake_pymongo = mock.MagicMock()
        fake_pymongo.MongoClient = _FakeClient

        clustering, raw_stories, _samples, manifest = _make_v2_bundle()
        # Strip optional sample_id/track_id from links[] to match minimal verify/render contract
        clustering["links"] = [{"uid": lk["uid"], "proto_id": lk["proto_id"]} for lk in clustering["links"]]
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(sys.modules, {"pymongo": fake_pymongo}):
            tmp = Path(td)
            tool.write_json(tmp / "clustering.json", clustering)
            tool.write_json(tmp / "raw.json", raw_stories)
            tool.write_json(tmp / "manifest.json", manifest)

            rc_c, out_c, err_c = _run_cli([
                "mongo-commit",
                "--tree", str(tmp / "clustering.json"),
                "--raw", str(tmp / "raw.json"),
                "--manifest", str(tmp / "manifest.json"),
                "--track-id", "short/test-track",
                "--track-code", "S01",
                "--track-name", "测试赛道",
                "--mode", "short",
                "--slug", "test-track",
            ])
            self.assertEqual(rc_c, 0, err_c)
            self.assertEqual(fake_db.links.docs["S01-U00001"]["sample_id"], "S01-B00001")
            self.assertEqual(fake_db.links.docs["S01-U00001"]["track_id"], "short/test-track")

    def test_mongo_commit_replace_track_prunes_orphans_without_touching_other_tracks(self) -> None:
        fake_db = _FakeDB()

        class _FakeClient:
            def __init__(self, uri, **kwargs):
                self.uri = uri

            def __getitem__(self, name: str):
                return fake_db

        fake_pymongo = mock.MagicMock()
        fake_pymongo.MongoClient = _FakeClient

        # Seed existing track A (long/demo) with P00010 (exclusive) + P00020 (shared with track B)
        fake_db.prototypes.docs["P00010"] = {"_id": "P00010", "id": "P00010", "world": "现代", "title": "old", "story": "old"}
        fake_db.prototypes.docs["P00020"] = {"_id": "P00020", "id": "P00020", "world": "现代", "title": "shared", "story": "shared"}
        fake_db.links.docs["OLD-U1"] = {"_id": "OLD-U1", "uid": "OLD-U1", "sample_id": "OLD-B1", "track_id": "long/demo", "proto_id": "P00010"}
        fake_db.links.docs["OLD-U2"] = {"_id": "OLD-U2", "uid": "OLD-U2", "sample_id": "OLD-B1", "track_id": "long/demo", "proto_id": "P00020"}
        fake_db.links.docs["OTHER-U1"] = {"_id": "OTHER-U1", "uid": "OTHER-U1", "sample_id": "S01-B1", "track_id": "short/other", "proto_id": "P00020"}
        fake_db.raw_stories.docs["OLD-U1"] = {"_id": "OLD-U1", "uid": "OLD-U1", "sample_id": "OLD-B1", "track_id": "long/demo"}
        fake_db.raw_stories.docs["OTHER-U1"] = {"_id": "OTHER-U1", "uid": "OTHER-U1", "sample_id": "S01-B1", "track_id": "short/other"}
        fake_db.samples.docs["OLD-B1"] = {"_id": "OLD-B1", "sample_id": "OLD-B1", "track_id": "long/demo"}
        fake_db.samples.docs["S01-B1"] = {"_id": "S01-B1", "sample_id": "S01-B1", "track_id": "short/other"}

        # Commit reworked long/demo using fresh P00030 with --replace-track
        new_clustering = {
            "schema_version": "2.0",
            "track_id": "long/demo",
            "redirects": {},
            "nodes": [{"id": "W1", "name": "现代", "children": [{"id": "W1-1", "name": "新叶", "prototype_ids": ["P00030"]}]}],
            "prototypes": [{"id": "P00030", "world": "现代", "title": "新原型", "story": "新故事主干", "variants": []}],
            "links": [{"uid": "NEW-U1", "proto_id": "P00030"}],
        }
        new_raw = [{"uid": "NEW-U1", "sample_id": "NEW-B1", "track_id": "long/demo", "chapter_range": "1-3", "title": "t", "story": "s"}]
        new_manifest = {
            "track_id": "long/demo",
            "batch_id": "b0002",
            "entries": [{"sample_id": "NEW-B1", "platform": "fanqie", "book_id": "bk-new", "fingerprint": "fp-new", "track_id": "long/demo", "mode": "long", "chapters_read": "1-50"}],
        }

        with tempfile.TemporaryDirectory() as td, mock.patch.dict(sys.modules, {"pymongo": fake_pymongo}):
            tmp = Path(td)
            tool.write_json(tmp / "clustering.json", new_clustering)
            tool.write_json(tmp / "raw.json", new_raw)
            tool.write_json(tmp / "manifest.json", new_manifest)
            rc, out, err = _run_cli([
                "mongo-commit",
                "--tree", str(tmp / "clustering.json"),
                "--raw", str(tmp / "raw.json"),
                "--manifest", str(tmp / "manifest.json"),
                "--track-id", "long/demo",
                "--track-code", "L99",
                "--track-name", "演示长篇",
                "--mode", "long",
                "--slug", "demo",
                "--replace-track",
            ])
            self.assertEqual(rc, 0, err)
            res = json.loads(out)
            self.assertTrue(res["replaced_track"])
            self.assertEqual(res["orphans_pruned"], 1)
            # Exclusive old prototype P00010 pruned; shared P00020 & new P00030 preserved!
            self.assertNotIn("P00010", fake_db.prototypes.docs)
            self.assertIn("P00020", fake_db.prototypes.docs)
            self.assertIn("P00030", fake_db.prototypes.docs)
            # Old track links/raw/samples wiped; other track completely untouched!
            self.assertNotIn("OLD-U1", fake_db.links.docs)
            self.assertNotIn("OLD-U1", fake_db.raw_stories.docs)
            self.assertNotIn("OLD-B1", fake_db.samples.docs)
            self.assertIn("OTHER-U1", fake_db.links.docs)
            self.assertIn("OTHER-U1", fake_db.raw_stories.docs)
            self.assertIn("S01-B1", fake_db.samples.docs)
            self.assertIn("NEW-U1", fake_db.links.docs)


if __name__ == "__main__":
    unittest.main()
