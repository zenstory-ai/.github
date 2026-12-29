#!/usr/bin/env python3
"""Deterministic I/O, mechanical line-index, lossless batch planning, idempotent
ledger, structural validation, and stats rendering for story-archetype-miner (v2).

Intentionally contains ZERO text-engineering heuristics (no TF-IDF, cosine
similarity, n-gram matching) and ZERO text slicing or character truncation.
Every short story and every planned long-novel chapter batch is read by the
Agent in full; all semantic reading, plot-unit aggregation, deduplication,
variant curation, and tree rebalancing are performed directly by the Agent.

Core file-mode commands (`sample`, `plan-long`, `commit-ledger`,
`merge-extracted`, `verify`, `render`) depend ONLY on Python 3.9+ stdlib.
MongoDB commands (`mongo-init`, `mongo-commit`, `mongo-render`) lazily import
`pymongo` inside functions so local file mode works with zero third-party deps.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CHAPTER_NUM_CHARS = "〇零一二三四五六七八九十百千万两0-9"
CHAPTER_HEADING_PATTERNS = (
    # Combined volume + chapter heading, e.g. 第一卷 第1章 标题
    re.compile(
        rf"^\s*(?:#{{1,6}}\s+)?(?:正文(?:卷)?\s+)?第\s*[{CHAPTER_NUM_CHARS}]+\s*(?:卷|部(?!分))"
        rf"(?:\s+|《[^》\n]{{1,16}}》\s*)第\s*[{CHAPTER_NUM_CHARS}]+\s*(?:章[^\n。]{{0,45}}|[回节](?:$|[\s:：、.．\-—【《「（(][^\n。]{{0,45}}))\s*$"
    ),
    # Standard Chinese chapter heading, e.g. 第1章 / 第 1 章 / 第一千零一章 标题
    re.compile(
        rf"^\s*(?:#{{1,6}}\s+)?(?:正文(?:卷)?\s+)?第\s*[{CHAPTER_NUM_CHARS}]+\s*"
        rf"(?:章[^\n。]{{0,45}}|[回节](?:$|[\s:：、.．\-—【《「（(][^\n。]{{0,45}}))\s*$"
    ),
    # English chapter heading, e.g. Chapter 1 Title
    re.compile(r"^\s*(?:#{1,6}\s+)?Chapter\s+[0-9]+\b[^\n。]{0,45}\s*$", re.IGNORECASE),
    # Prologue / epilogue / extras
    re.compile(
        rf"^\s*(?:#{{1,6}}\s+)?(?:楔子|序章|引子|前言|后记|尾声|番外(?:[{CHAPTER_NUM_CHARS}]+)?)"
        r"(?:[\s:：\-—]+[^\n。]{0,40})?\s*$"
    ),
)

WORLD_ORDER: tuple[str, ...] = (
    "现代",
    "古风",
    "仙侠玄幻",
    "末世系统",
    "兽世异族",
    "科幻怪谈",
)

FORBIDDEN_PUBLIC_KEYS: frozenset[str] = frozenset(
    {
        "book_id",
        "book_name",
        "author",
        "source_file",
        "raw_content",
        "fingerprint",
        "tier",
        "tier_lift",
        "writing_tips",
        "analysis",
        "mbti",
    }
)

CHAPTER_BAND_ORDER: tuple[str, ...] = ("1-3", "4-15", "16-50", "51-150", "151+")
PROGRESS_DECILE_ORDER: tuple[str, ...] = (
    "0-10%",
    "10-20%",
    "20-30%",
    "30-40%",
    "40-50%",
    "50-60%",
    "60-70%",
    "70-80%",
    "80-90%",
    "90-100%",
)

ANONYMOUS_SAMPLE_FIELDS: tuple[str, ...] = (
    "sample_id",
    "track_id",
    "track",
    "batch_id",
    "mode",
    "platform",
    "bucket",
    "year",
    "word_band",
    "total_chapters",
    "chapters_read",
)

MONGO_COLLECTIONS: tuple[str, ...] = (
    "taxonomy",
    "ledger",
    "samples",
    "raw_stories",
    "links",
    "prototypes",
    "redirects",
    "track_trees",
)

DEFAULT_MONGO_URI = "mongodb://localhost:27017/"
DEFAULT_DB_NAME = "archetypes"

MAX_VARIANTS_PER_PROTOTYPE = 6
TITLE_MAX_LEN = 32
STORY_MIN_LEN = 60
STORY_MAX_LEN = 260
VARIANT_MAX_LEN = 65
LONG_SERIAL_WARNING_MIN_BOOKS = 40
LONG_SERIAL_MIN_MULTI_BOOK_PROTOS = 5


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ordered_world_dict(d: dict[str, int]) -> dict[str, int]:
    keys = [w for w in WORLD_ORDER if w in d] + sorted(
        [k for k in d if k not in WORLD_ORDER], key=lambda k: (-d[k], k)
    )
    return {k: d[k] for k in keys}


def ordered_fixed_dict(d: dict[str, int], order: tuple[str, ...], keep_zero: bool = False) -> dict[str, int]:
    out: dict[str, int] = {}
    for k in order:
        val = int(d.get(k, 0))
        if keep_zero or val > 0:
            out[k] = val
    return out


def compute_book_fingerprint(title: str, author: str = "") -> str:
    """Compute a deterministic SHA-1 fingerprint from exact trimmed title & author."""
    nt = str(title or "").strip()
    na = str(author or "").strip()
    if not nt and not na:
        return ""
    return hashlib.sha1(f"{nt}::{na}".encode("utf-8")).hexdigest()


def compute_word_band(char_count: int) -> str:
    """Map character count into a coarse, non-identifying objective length bucket."""
    if char_count < 5000:
        return "<5k"
    if char_count < 8000:
        return "5k-8k"
    if char_count < 10000:
        return "8k-10k"
    if char_count < 13000:
        return "10k-13k"
    if char_count < 20000:
        return "13k-20k"
    if char_count < 30000:
        return "20k-30k"
    if char_count < 100000:
        return "30k-100k"
    if char_count < 300000:
        return "100k-300k"
    if char_count < 1000000:
        return "300k-1m"
    return "1m+"


def extract_publish_year(info: dict[str, Any]) -> int | None:
    for key in ("year", "publish_year", "create_time", "publish_time", "created_at"):
        val = info.get(key)
        if val is None or isinstance(val, bool):
            continue
        if isinstance(val, int) and 1990 <= val <= 2100:
            return val
        s = str(val).strip()
        if len(s) >= 4 and s[:4].isdigit():
            y = int(s[:4])
            if 1990 <= y <= 2100:
                return y
    return None


def ledger_book_key(book_id: str, platform: str = "") -> str:
    bid = str(book_id).strip()
    plat = str(platform or "").strip()
    if plat and ":" not in bid:
        return f"{plat}:{bid}"
    return bid


def normalize_chapters_read(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, list):
        out: list[str] = []
        for item in val:
            s = str(item).strip()
            if s and s not in out:
                out.append(s)
        return out
    s = str(val).strip()
    return [s] if s else []


def load_ledger(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {"schema_version": "2.0", "processed_books": {}, "fingerprints": {}}
    data = load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("processed_books"), dict):
        raise ValueError(f"Invalid ledger format: {path}")
    fps = dict(data.get("fingerprints") or {})
    for key, rec in data["processed_books"].items():
        if isinstance(rec, dict):
            fp = str(rec.get("fingerprint") or "").strip()
            if fp and fp not in fps:
                fps[fp] = key
    data["fingerprints"] = fps
    return data


def extract_book_id(book_dir: Path, info: dict[str, Any]) -> str:
    for key in ("id", "_id", "book_id"):
        val = info.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return book_dir.name.split("_", 1)[0]


def extract_tag_titles(info: dict[str, Any]) -> set[str]:
    tags: set[str] = set()
    for item in info.get("book_tag_list") or info.get("tags") or []:
        if isinstance(item, dict):
            name = item.get("title") or item.get("name") or item.get("tag_name")
            if name:
                tags.add(str(name).strip())
        elif isinstance(item, str) and item.strip():
            tags.add(item.strip())
    return tags


def normalize_source_text(raw: str) -> str:
    """Normalize line endings and HTML <br> tags into plain LF lines without dropping text."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    return text


def parse_chapter_range(spec: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", spec)
    if not m:
        raise ValueError(f"Invalid chapter range '{spec}', expected e.g. '1-30'")
    start, end = int(m.group(1)), int(m.group(2))
    if start < 1 or end < start:
        raise ValueError(f"Invalid chapter range {start}-{end}")
    return start, end


def parse_chapter_span(spec: Any) -> tuple[int, int] | None:
    """Parse a numeric chapter span like '7-26' or '12' into (start, end), or None."""
    if spec is None:
        return None
    s = str(spec).strip()
    if not s or s.lower() == "all":
        return None
    if "-" in s:
        parts = s.split("-", 1)
        left, right = parts[0].strip(), parts[1].strip()
        if not (left.isdigit() and right.isdigit()):
            return None
        start, end = int(left), int(right)
    else:
        if not s.isdigit():
            return None
        start = end = int(s)
    if start < 1 or end < start:
        return None
    return start, end


def classify_chapter_band(start_chapter: int) -> str:
    if start_chapter <= 3:
        return "1-3"
    if start_chapter <= 15:
        return "4-15"
    if start_chapter <= 50:
        return "16-50"
    if start_chapter <= 150:
        return "51-150"
    return "151+"


def classify_progress_decile(start_chapter: int, end_chapter: int, total_chapters: int) -> str | None:
    if total_chapters <= 0:
        return None
    mid = (start_chapter + end_chapter) / 2.0
    mid = max(1.0, min(float(total_chapters), mid))
    ratio = (mid - 0.5) / float(total_chapters)
    idx = min(9, max(0, int(ratio * 10)))
    return PROGRESS_DECILE_ORDER[idx]


def is_chapter_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 55:
        return False
    return any(pat.match(stripped) for pat in CHAPTER_HEADING_PATTERNS)


def build_chapter_index(
    source_path: Path,
    csv_path: Path,
    locator_path: str | None = None,
) -> list[dict[str, Any]]:
    """Build a purely mechanical physical line-number chapter index (zero text truncation)."""
    raw = source_path.read_text(encoding="utf-8", errors="ignore")
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()

    heading_indices: list[tuple[int, str]] = []
    for idx, line in enumerate(lines):
        if is_chapter_heading(line):
            heading_indices.append((idx, line.strip()))

    loc_label = locator_path or str(source_path)
    rows: list[dict[str, Any]] = []
    if not heading_indices:
        total_chars = sum(len(ln.strip()) for ln in lines)
        rows.append(
            {
                "chapter": 1,
                "title": source_path.stem,
                "start_line": 1,
                "end_line": max(1, len(lines)),
                "char_count": total_chars,
                "source_locator": f"{loc_label}:L1-L{max(1, len(lines))}",
            }
        )
    else:
        for ch_num, (start_idx, title) in enumerate(heading_indices, start=1):
            end_idx = (
                heading_indices[ch_num][0] - 1
                if ch_num < len(heading_indices)
                else len(lines) - 1
            )
            start_line = start_idx + 1
            end_line = max(start_line, end_idx + 1)
            char_count = sum(len(lines[i].strip()) for i in range(start_idx, end_idx + 1))
            rows.append(
                {
                    "chapter": ch_num,
                    "title": title,
                    "start_line": start_line,
                    "end_line": end_line,
                    "char_count": char_count,
                    "source_locator": f"{loc_label}:L{start_line}-L{end_line}",
                }
            )

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["chapter", "title", "start_line", "end_line", "char_count", "source_locator"],
        )
        writer.writeheader()
        writer.writerows(rows)
    return rows


def load_chapter_index(csv_path: Path) -> list[dict[str, Any]]:
    """Read chapter_index.csv produced either by this tool or by story-long-analyze."""
    rows: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            rows.append(
                {
                    "chapter": int(row["chapter"]),
                    "title": str(row.get("title") or "").strip(),
                    "start_line": int(row["start_line"]),
                    "end_line": int(row["end_line"]),
                    "char_count": int(row.get("char_count") or 0),
                    "source_locator": str(row.get("source_locator") or "").strip(),
                }
            )
    return rows


def plan_full_chapter_batches(
    rows: list[dict[str, Any]],
    chapter_range: tuple[int, int] | None = None,
    max_chapters: int = 3,
    max_chars: int = 25000,
) -> list[dict[str, Any]]:
    """Group full contiguous chapters into lossless reading batches (never splits inside a chapter)."""
    picked = rows
    if chapter_range is not None:
        lo, hi = chapter_range
        picked = [r for r in rows if lo <= r["chapter"] <= hi]

    batches: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    cur_chars = 0

    def flush() -> None:
        nonlocal cur, cur_chars
        if not cur:
            return
        ch_start = cur[0]["chapter"]
        ch_end = cur[-1]["chapter"]
        start_line = cur[0]["start_line"]
        end_line = cur[-1]["end_line"]
        loc_base = cur[0]["source_locator"].rsplit(":L", 1)[0] if ":L" in cur[0]["source_locator"] else ""
        batches.append(
            {
                "batch_id": f"RAW-{ch_start}-{ch_end}",
                "chapters": [r["chapter"] for r in cur],
                "titles": [r["title"] for r in cur],
                "start_line": start_line,
                "end_line": end_line,
                "char_count": cur_chars,
                "source_locator": f"{loc_base}:L{start_line}-L{end_line}" if loc_base else f"L{start_line}-L{end_line}",
            }
        )
        cur = []
        cur_chars = 0

    for row in picked:
        row_chars = row["char_count"]
        if cur and (len(cur) >= max_chapters or cur_chars + row_chars > max_chars):
            flush()
        cur.append(row)
        cur_chars += row_chars
        if row_chars > max_chars:
            flush()
    flush()
    return batches


def anonymize_manifest_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Project private manifest entries into strictly anonymous sample dimension records."""
    samples: list[dict[str, Any]] = []
    for e in entries:
        rec: dict[str, Any] = {}
        for field in ANONYMOUS_SAMPLE_FIELDS:
            if field in e:
                rec[field] = e[field]
        if "sample_id" not in rec and e.get("sample_id"):
            rec["sample_id"] = str(e["sample_id"])
        samples.append(rec)
    return samples


def cmd_sample(args: argparse.Namespace) -> int:
    corpus_dir = Path(args.corpus_dir)
    if not corpus_dir.is_dir():
        raise FileNotFoundError(f"Corpus directory not found: {corpus_dir}")

    ledger_path = Path(args.ledger) if args.ledger else None
    ledger = load_ledger(ledger_path)
    processed_map: dict[str, Any] = ledger["processed_books"]
    known_fps: dict[str, str] = ledger.get("fingerprints") or {}

    ch_range = parse_chapter_range(args.chapters) if args.chapters else None
    requested_seg = args.chapters.strip() if args.chapters else "all"

    candidates: list[dict[str, Any]] = []
    skipped_processed = 0
    skipped_fingerprint = 0
    batch_fps: set[str] = set()

    for entry in sorted(corpus_dir.iterdir()):
        if not entry.is_dir():
            continue
        meta_path = entry / "书籍信息.json"
        body_path = entry / "正文.txt"
        if not meta_path.exists() or not body_path.exists():
            continue
        info = load_json(meta_path)
        book_id = extract_book_id(entry, info)
        platform = str(args.platform or info.get("platform") or "").strip()
        comp_key = ledger_book_key(book_id, platform)
        fp = str(info.get("fingerprint") or "").strip()
        if not fp:
            fp = compute_book_fingerprint(
                str(info.get("book_name") or info.get("title") or ""),
                str(info.get("author") or info.get("author_name") or ""),
            )

        existing_rec = processed_map.get(comp_key)
        reuse_sample_id: str | None = None
        if existing_rec is not None:
            prev_segs = normalize_chapters_read(existing_rec.get("chapters_read"))
            if (
                args.mode == "long"
                and args.continue_long
                and ch_range is not None
                and "all" not in prev_segs
                and requested_seg not in prev_segs
            ):
                reuse_sample_id = str(existing_rec.get("sample_id") or "") or None
            else:
                skipped_processed += 1
                continue
        else:
            if fp and (fp in known_fps or fp in batch_fps):
                skipped_fingerprint += 1
                continue

        tags = extract_tag_titles(info)
        if args.tag and args.tag not in tags:
            continue
        cat2 = str(info.get("category2_name") or info.get("category") or "").strip()
        if args.category and args.category not in (cat2, str(info.get("category1_name") or "").strip()):
            continue
        ch_count = int(info.get("chapter_count") or 0)
        if args.min_chapters and ch_count < args.min_chapters:
            continue
        if args.max_chapters and ch_count > args.max_chapters:
            continue

        if fp:
            batch_fps.add(fp)
        candidates.append(
            {
                "book_id": book_id,
                "platform": platform,
                "fingerprint": fp,
                "reuse_sample_id": reuse_sample_id,
                "dir": entry,
                "info": info,
                "category": cat2 or "未分类",
                "tags": sorted(tags),
                "chapters": ch_count,
            }
        )

    rng = random.Random(args.seed)
    # Stratified round-robin sampling by category so minority sub-genres are represented
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in candidates:
        by_cat[item["category"]].append(item)
    for bucket_items in by_cat.values():
        rng.shuffle(bucket_items)

    selected: list[dict[str, Any]] = []
    cat_keys = sorted(by_cat.keys())
    while len(selected) < args.limit and cat_keys:
        next_keys = []
        for ck in cat_keys:
            if len(selected) >= args.limit:
                break
            if by_cat[ck]:
                selected.append(by_cat[ck].pop())
                if by_cat[ck]:
                    next_keys.append(ck)
        cat_keys = next_keys

    start_num = len(processed_map) + 1
    next_seq = start_num
    out_dir = Path(args.out_dir)
    books_dir = out_dir / "books"
    batches_dir = out_dir / "batches"
    books_dir.mkdir(parents=True, exist_ok=True)
    batches_dir.mkdir(parents=True, exist_ok=True)

    track_name = args.track_id or args.track or args.tag or args.category or "default"
    batch_id_label = args.batch_id or out_dir.name

    digests: list[dict[str, Any]] = []
    manifest_entries: list[dict[str, Any]] = []
    for item in selected:
        if item["reuse_sample_id"]:
            sample_id = item["reuse_sample_id"]
        else:
            sample_id = f"{args.id_prefix}{next_seq:03d}"
            next_seq += 1

        raw_body = (item["dir"] / "正文.txt").read_text(encoding="utf-8", errors="ignore")
        normalized = normalize_source_text(raw_body)
        info = item["info"]
        pub_year = extract_publish_year(info)
        wband = compute_word_band(len(normalized))

        if args.mode == "short":
            # Full unmodified text: zero windowing, zero character truncation
            src_path = books_dir / f"{sample_id}.txt"
            src_path.write_text(normalized, encoding="utf-8")
            total_ch = item["chapters"]
            digests.append(
                {
                    "sample_id": sample_id,
                    "track": track_name,
                    "track_id": track_name,
                    "batch_id": batch_id_label,
                    "platform": item["platform"],
                    "bucket": item["category"],
                    "mode": "short",
                    "chapters": total_ch,
                    "chars": len(normalized),
                    "word_band": wband,
                    "tags": item["tags"][:6],
                    "intro": " ".join(str(info.get("intro") or "").split())[:240],
                    "source_file": str(src_path),
                }
            )
            chapters_read_val = "all"
        else:
            # Long mode: full unmodified source + mechanical line index + full-chapter batch plan
            bdir = books_dir / sample_id
            bdir.mkdir(parents=True, exist_ok=True)
            src_path = bdir / "source.txt"
            src_path.write_text(normalized, encoding="utf-8")
            csv_path = bdir / "chapter_index.csv"
            rows = build_chapter_index(src_path, csv_path, locator_path=str(src_path))
            plan = plan_full_chapter_batches(
                rows,
                chapter_range=ch_range,
                max_chapters=args.chapters_per_batch,
                max_chars=args.max_batch_chars,
            )
            plan_path = bdir / "plan.json"
            total_ch = len(rows)
            write_json(
                plan_path,
                {
                    "sample_id": sample_id,
                    "track": track_name,
                    "track_id": track_name,
                    "batch_id": batch_id_label,
                    "bucket": item["category"],
                    "source_file": str(src_path),
                    "chapter_index": str(csv_path),
                    "total_chapters": total_ch,
                    "planned_batches": len(plan),
                    "batches": plan,
                },
            )
            digests.append(
                {
                    "sample_id": sample_id,
                    "track": track_name,
                    "track_id": track_name,
                    "batch_id": batch_id_label,
                    "platform": item["platform"],
                    "bucket": item["category"],
                    "mode": "long",
                    "chapters": total_ch,
                    "chars": len(normalized),
                    "word_band": wband,
                    "tags": item["tags"][:6],
                    "intro": " ".join(str(info.get("intro") or "").split())[:240],
                    "source_file": str(src_path),
                    "chapter_index": str(csv_path),
                    "plan_file": str(plan_path),
                    "planned_batches": len(plan),
                }
            )
            chapters_read_val = requested_seg

        manifest_entries.append(
            {
                "sample_id": sample_id,
                "platform": item["platform"] or "local",
                "book_id": item["book_id"],
                "fingerprint": item["fingerprint"],
                "bucket": item["category"],
                "track": track_name,
                "track_id": track_name,
                "batch_id": batch_id_label,
                "mode": args.mode,
                "year": pub_year,
                "word_band": wband,
                "total_chapters": total_ch,
                "chapters_read": chapters_read_val,
            }
        )

    batch_size = max(1, args.batch_size)
    batch_files = []
    for idx in range(0, len(digests), batch_size):
        chunk = digests[idx : idx + batch_size]
        bpath = batches_dir / f"batch-{(idx // batch_size) + 1}.json"
        write_json(bpath, chunk)
        batch_files.append(str(bpath))

    samples_path = out_dir / "samples.json"
    write_json(samples_path, anonymize_manifest_entries(manifest_entries))

    write_json(
        out_dir / "manifest.json",
        {
            "schema_version": "2.0",
            "mode": args.mode,
            "track": track_name,
            "track_id": track_name,
            "batch_id": batch_id_label,
            "skipped_already_processed": skipped_processed,
            "skipped_fingerprint": skipped_fingerprint,
            "candidates_matched": len(candidates),
            "selected_count": len(selected),
            "batch_files": batch_files,
            "entries": manifest_entries,
        },
    )
    print(
        json.dumps(
            {
                "ok": True,
                "skipped_processed": skipped_processed,
                "skipped_fingerprint": skipped_fingerprint,
                "selected": len(selected),
                "batches": len(batch_files),
                "samples_file": str(samples_path),
                "out_dir": str(out_dir),
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_commit_ledger(args: argparse.Namespace) -> int:
    manifest = load_json(Path(args.manifest))
    ledger_path = Path(args.ledger)
    ledger = load_ledger(ledger_path)
    ledger["schema_version"] = "2.0"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    added = 0
    updated_segments = 0

    for entry in manifest.get("entries", []):
        bid = str(entry["book_id"]).strip()
        platform = str(entry.get("platform") or "").strip()
        key = ledger_book_key(bid, platform)
        fp = str(entry.get("fingerprint") or "").strip()
        segs = normalize_chapters_read(entry.get("chapters_read")) or ["all"]

        existing_key = key if key in ledger["processed_books"] else None
        if existing_key is None:
            rec: dict[str, Any] = {
                "sample_id": entry["sample_id"],
                "book_id": bid,
                "track": entry.get("track") or entry.get("track_id") or "default",
                "mode": entry.get("mode", "short"),
                "chapters_read": segs,
                "committed_at": now,
            }
            if platform:
                rec["platform"] = platform
            if entry.get("track_id"):
                rec["track_id"] = entry["track_id"]
            if entry.get("batch_id"):
                rec["batch_id"] = entry["batch_id"]
            if fp:
                rec["fingerprint"] = fp
                ledger["fingerprints"][fp] = key
            ledger["processed_books"][key] = rec
            added += 1
        else:
            rec = ledger["processed_books"][existing_key]
            existing_segs = normalize_chapters_read(rec.get("chapters_read"))
            changed = False
            for s in segs:
                if s not in existing_segs:
                    existing_segs.append(s)
                    changed = True
            if changed:
                rec["chapters_read"] = existing_segs
                rec["updated_at"] = now
                updated_segments += 1
            if fp and not rec.get("fingerprint"):
                rec["fingerprint"] = fp
                ledger["fingerprints"][fp] = existing_key

    write_json(ledger_path, ledger)
    print(
        json.dumps(
            {
                "ok": True,
                "added": added,
                "updated_segments": updated_segments,
                "total_processed_books": len(ledger["processed_books"]),
                "total_fingerprints": len(ledger["fingerprints"]),
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_plan_long(args: argparse.Namespace) -> int:
    if not args.chapter_index and not args.source:
        raise ValueError("Provide either --chapter-index or --source")
    if args.chapter_index and Path(args.chapter_index).exists():
        csv_path = Path(args.chapter_index)
        rows = load_chapter_index(csv_path)
    else:
        source_path = Path(args.source)
        if not source_path.is_file():
            raise FileNotFoundError(f"Source file not found: {source_path}")
        if args.normalize_out:
            norm_path = Path(args.normalize_out)
            norm_path.parent.mkdir(parents=True, exist_ok=True)
            norm_path.write_text(
                normalize_source_text(source_path.read_text(encoding="utf-8", errors="ignore")),
                encoding="utf-8",
            )
            source_path = norm_path
        csv_path = Path(args.chapter_index) if args.chapter_index else source_path.with_name("chapter_index.csv")
        rows = build_chapter_index(source_path, csv_path, locator_path=str(source_path))

    ch_range = parse_chapter_range(args.chapters) if args.chapters else None
    plan = plan_full_chapter_batches(
        rows,
        chapter_range=ch_range,
        max_chapters=args.chapters_per_batch,
        max_chars=args.max_batch_chars,
    )
    result = {
        "ok": True,
        "chapter_index": str(csv_path),
        "total_chapters": len(rows),
        "planned_batches": len(plan),
        "batches": plan,
    }
    if args.output:
        write_json(Path(args.output), result)
    print(json.dumps(result, ensure_ascii=False))
    return 0


def cmd_merge_extracted(args: argparse.Namespace) -> int:
    inputs = [Path(p) for p in args.inputs]
    units: list[dict[str, Any]] = []
    uid = args.start_uid
    uid_prefix = str(args.uid_prefix or "").strip()
    track_id_arg = str(args.track_id or "").strip()
    batch_id_arg = str(args.batch_id or "").strip()
    seen_sids: set[str] = set()

    def make_uid(n: int) -> str:
        if uid_prefix:
            return f"{uid_prefix}-U{n:05d}"
        return f"U{n:04d}"

    for path in inputs:
        items = load_json(path)
        if not isinstance(items, list):
            raise ValueError(f"Expected JSON array in {path}")
        for entry in items:
            if not isinstance(entry, dict):
                continue
            sid = str(entry["sample_id"]).strip()
            seen_sids.add(sid)
            bucket = str(entry.get("bucket") or "未分类")
            track = str(entry.get("track") or track_id_arg or "default")
            track_id = str(entry.get("track_id") or track_id_arg or "").strip()
            batch_id = str(entry.get("batch_id") or batch_id_arg or "").strip()

            raw_list = entry["units"] if isinstance(entry.get("units"), list) else (
                [entry] if ("title" in entry and "story" in entry) else []
            )
            for u in raw_list:
                title = str(u["title"]).strip()
                story = str(u["story"]).strip()
                if not title or not story:
                    continue
                rec: dict[str, Any] = {
                    "uid": make_uid(uid),
                    "sample_id": sid,
                    "bucket": str(u.get("bucket") or bucket),
                    "track": str(u.get("track") or track),
                    "title": title,
                    "story": story,
                }
                u_tid = str(u.get("track_id") or track_id).strip()
                u_bid = str(u.get("batch_id") or batch_id).strip()
                if u_tid:
                    rec["track_id"] = u_tid
                if u_bid:
                    rec["batch_id"] = u_bid
                if u.get("world"):
                    rec["world"] = str(u["world"]).strip()
                if u.get("chapter_range"):
                    rec["chapter_range"] = str(u["chapter_range"]).strip()
                elif track_id_arg or batch_id_arg:
                    rec["chapter_range"] = None
                units.append(rec)
                uid += 1

    if not units:
        raise ValueError("No extracted story units found in input files")
    write_json(Path(args.output), units)
    print(
        json.dumps(
            {
                "ok": True,
                "books": len(seen_sids),
                "units": len(units),
                "output": args.output,
            },
            ensure_ascii=False,
        )
    )
    return 0


def resolve_redirect(pid: str, redirects: dict[str, str]) -> str:
    seen: set[str] = set()
    cur = pid
    while cur in redirects:
        if cur in seen:
            raise ValueError(f"Redirect cycle detected at '{cur}'")
        seen.add(cur)
        cur = redirects[cur]
    return cur


def scan_forbidden_keys(obj: Any, loc: str, errors: list[str]) -> None:
    """Recursively scan all dicts & list items for privacy/slop blacklist keys."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_PUBLIC_KEYS:
                errors.append(f"Forbidden key '{k}' found at {loc}")
            scan_forbidden_keys(v, f"{loc}.{k}", errors)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            scan_forbidden_keys(v, f"{loc}[{i}]", errors)


def walk_tree(
    nodes: list[dict[str, Any]],
    errors: list[str],
    overloaded_leaves: list[dict[str, Any]],
    overloaded_branches: list[dict[str, Any]],
    max_leaf: int = 10,
    max_children: int = 6,
    path: list[dict[str, str]] | None = None,
    seen_node_ids: set[str] | None = None,
) -> tuple[list[str], dict[str, list[dict[str, str]]], list[dict[str, Any]], int, int]:
    """Validate recursive arbitrary-depth TreeNode structure.

    Internal nodes MUST have only `children` (non-empty list); leaf nodes MUST
    have only `prototype_ids` (non-empty list). Mixing both or having neither is
    a hard error.
    """
    path = path or []
    if seen_node_ids is None:
        seen_node_ids = set()

    all_pids: list[str] = []
    pid_to_path: dict[str, list[dict[str, str]]] = {}
    leaves: list[dict[str, Any]] = []
    max_depth = 0
    branch_count = 0

    for idx, node in enumerate(nodes):
        if not isinstance(node, dict):
            errors.append(f"Tree node at {path}[{idx}] must be an object")
            continue
        nid = str(node.get("id") or "").strip()
        name = str(node.get("name") or "").strip()
        if not nid or not name:
            errors.append(f"Tree node missing id or name under {[p['id'] for p in path]}")
            continue
        if nid in seen_node_ids:
            errors.append(f"Duplicate tree node id: '{nid}'")
        seen_node_ids.add(nid)

        has_children = "children" in node and node["children"] is not None
        has_pids = "prototype_ids" in node and node["prototype_ids"] is not None
        if has_children and has_pids:
            errors.append(f"Node '{nid}' mixes children and prototype_ids")
            continue
        if not has_children and not has_pids:
            errors.append(f"Node '{nid}' has neither children nor prototype_ids")
            continue

        cur_path = path + [{"id": nid, "name": name}]
        if has_children:
            ch = node["children"]
            if not isinstance(ch, list) or not ch:
                errors.append(f"Internal node '{nid}' must have a non-empty children list")
                continue
            branch_count += 1
            if len(ch) > max_children:
                overloaded_branches.append({"id": nid, "name": name, "child_count": len(ch)})
            sub_pids, sub_map, sub_leaves, sub_depth, sub_branches = walk_tree(
                ch,
                errors,
                overloaded_leaves,
                overloaded_branches,
                max_leaf=max_leaf,
                max_children=max_children,
                path=cur_path,
                seen_node_ids=seen_node_ids,
            )
            all_pids.extend(sub_pids)
            pid_to_path.update(sub_map)
            leaves.extend(sub_leaves)
            branch_count += sub_branches
            max_depth = max(max_depth, 1 + sub_depth)
        else:
            pids = node["prototype_ids"]
            if not isinstance(pids, list) or not pids or not all(isinstance(p, str) and p.strip() for p in pids):
                errors.append(f"Leaf node '{nid}' must have a non-empty list of string prototype_ids")
                continue
            if len(pids) > max_leaf:
                overloaded_leaves.append({"id": nid, "name": name, "count": len(pids)})
            leaves.append({"id": nid, "name": name, "prototype_ids": pids, "path": cur_path})
            for pid in pids:
                all_pids.append(pid)
                pid_to_path[pid] = cur_path
            max_depth = max(max_depth, 1)

    return all_pids, pid_to_path, leaves, max_depth, branch_count


def _load_list_files(paths: list[str] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in paths or []:
        data = load_json(Path(p))
        if not isinstance(data, list):
            raise ValueError(f"Expected JSON array in {p}")
        out.extend(data)
    return out


def load_bundle_inputs(
    tree_path: Path,
    raw_paths: list[str] | None = None,
    prototypes_path: str = "",
    redirects_path: str = "",
    links_paths: list[str] | None = None,
    samples_paths: list[str] | None = None,
    manifest_paths: list[str] | None = None,
) -> dict[str, Any]:
    """Load v2 (decoupled or unified clustering.json) inputs."""
    tree_data = load_json(tree_path)
    if not isinstance(tree_data, dict):
        raise ValueError(f"Tree file must be a JSON object: {tree_path}")

    external_protos = bool(prototypes_path)

    redirects: dict[str, str] = {}
    if isinstance(tree_data.get("redirects"), dict):
        redirects.update(tree_data["redirects"])

    if prototypes_path:
        p_raw = load_json(Path(prototypes_path))
        if isinstance(p_raw, list):
            prototypes = p_raw
        elif isinstance(p_raw, dict) and isinstance(p_raw.get("prototypes"), list):
            prototypes = p_raw["prototypes"]
            if isinstance(p_raw.get("redirects"), dict):
                redirects.update(p_raw["redirects"])
        else:
            raise ValueError(f"Invalid prototypes file: {prototypes_path}")
    else:
        prototypes = tree_data.get("prototypes")

    if redirects_path:
        r_raw = load_json(Path(redirects_path))
        if not isinstance(r_raw, dict):
            raise ValueError(f"Invalid redirects file: {redirects_path}")
        redirects.update(r_raw)

    raw_stories = _load_list_files(raw_paths) if raw_paths else None

    links: list[dict[str, Any]] | None
    if links_paths:
        links = _load_list_files(links_paths)
    elif isinstance(tree_data.get("links"), list):
        links = tree_data["links"]
    else:
        links = None

    samples: list[dict[str, Any]] | None = None
    manifest_meta: dict[str, Any] = {}
    if samples_paths:
        samples = _load_list_files(samples_paths)
    if manifest_paths:
        anon_from_manifests: list[dict[str, Any]] = []
        for mp in manifest_paths:
            mdata = load_json(Path(mp))
            if not isinstance(mdata, dict) or not isinstance(mdata.get("entries"), list):
                raise ValueError(f"Invalid manifest file (expected JSON object with 'entries' list): {mp}")
            for k in ("track_id", "track", "mode", "batch_id"):
                if mdata.get(k) and k not in manifest_meta:
                    manifest_meta[k] = mdata[k]
            anon_from_manifests.extend(anonymize_manifest_entries(mdata["entries"]))
        samples = (samples or []) + anon_from_manifests

    return {
        "tree_data": tree_data,
        "external_protos": external_protos,
        "prototypes": prototypes,
        "redirects": redirects,
        "raw_stories": raw_stories,
        "links": links,
        "samples": samples,
        "manifest_meta": manifest_meta,
    }


def _resolve_track_mode(
    mode: str,
    tree_data: dict[str, Any],
    samples: list[dict[str, Any]] | None,
    raw_stories: list[dict[str, Any]] | None,
) -> str:
    if mode in ("short", "long"):
        return mode
    meta_block = tree_data.get("meta") if isinstance(tree_data.get("meta"), dict) else {}
    for cand in (meta_block.get("mode"), tree_data.get("mode")):
        if cand in ("short", "long"):
            return str(cand)
    for s in samples or []:
        if isinstance(s, dict) and s.get("mode") in ("short", "long"):
            return str(s["mode"])
    track_id = (
        meta_block.get("track_id")
        or tree_data.get("track_id")
        or (samples[0].get("track_id") if samples and isinstance(samples[0], dict) else None)
        or (raw_stories[0].get("track_id") if raw_stories and isinstance(raw_stories[0], dict) else None)
        or ""
    )
    if isinstance(track_id, str):
        if track_id.startswith("long/"):
            return "long"
        if track_id.startswith("short/"):
            return "short"
    if raw_stories and any(
        isinstance(u, dict) and parse_chapter_span(u.get("chapter_range")) is not None
        for u in raw_stories
    ):
        return "long"
    return ""


def validate_bundle(
    tree_data: dict[str, Any],
    prototypes: list[dict[str, Any]] | None = None,
    redirects: dict[str, str] | None = None,
    raw_stories: list[dict[str, Any]] | None = None,
    links: list[dict[str, Any]] | None = None,
    samples: list[dict[str, Any]] | None = None,
    max_leaf: int = 10,
    max_children: int = 6,
    external_protos: bool = False,
    mode: str = "",
    proto_global_book_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Validate v2 recursive `nodes[]` (or rendered v2 public JSON) bundle with hard integrity checks:

    - Pure recursive tree separation (internal `children` vs leaf `prototype_ids`)
    - World isolation: every prototype has `world`, and every leaf's prototypes share 1 world
    - Zero same-book self-merge: no prototype contains the same `sample_id` twice
    - Variants cardinality: standalone (book_count=1) must be empty; len(variants) <= min(book_count, 6)
    - Redirect integrity: no cycles, no active source, valid final targets, no foreign/zombie redirects
    - Extreme text length bounds (pure character-count math only; zero regex/keyword matching)
    - 1:1 coverage across raw_stories / links / tree leaves / samples
    - Recursive blacklist scan for forbidden privacy & slop keys
    - Warning when long-serial track (mode=="long", books_count>=40) has <5 multi-book prototypes
    """
    errors: list[str] = []
    warnings: list[str] = []
    if prototypes is None:
        prototypes = tree_data.get("prototypes")
    if redirects is None:
        redirects = tree_data.get("redirects") or {}
    if links is None and isinstance(tree_data.get("links"), list):
        links = tree_data["links"]

    has_nodes = "nodes" in tree_data and tree_data["nodes"] is not None
    is_v2_public_doc = (
        not has_nodes
        and tree_data.get("schema_version") == "2.0"
        and isinstance(tree_data.get("meta"), dict)
        and isinstance(tree_data.get("tree"), list)
    )
    if not has_nodes and not is_v2_public_doc:
        errors.append("Tree document must contain 'nodes'")
        return {"ok": False, "errors": errors, "warnings": warnings}

    if not isinstance(prototypes, list) or not prototypes:
        errors.append("prototypes must be a non-empty list")
        return {"ok": False, "errors": errors, "warnings": warnings}
    if not isinstance(redirects, dict):
        errors.append("redirects must be an object")
        redirects = {}

    # 1. Validate prototypes
    proto_ids: list[str] = []
    proto_by_id: dict[str, dict[str, Any]] = {}
    for p in prototypes:
        if not isinstance(p, dict):
            errors.append("prototype entry must be an object")
            continue
        pid = p.get("id") or p.get("_id")
        if not pid or not isinstance(pid, str) or not pid.strip():
            errors.append("prototype missing string id")
            continue
        pid = pid.strip()
        proto_ids.append(pid)
        proto_by_id[pid] = p

        world = str(p.get("world") or "").strip()
        if not world:
            errors.append(f"{pid}: missing world")

        if not str(p.get("title") or "").strip():
            errors.append(f"{pid}: missing title")
        if not str(p.get("story") or "").strip():
            errors.append(f"{pid}: missing story")

        variants = p.get("variants")
        if variants is not None and (
            not isinstance(variants, list) or not all(isinstance(v, str) and v.strip() for v in variants)
        ):
            errors.append(f"{pid}: variants must be a list of non-empty strings")

    dup_pids = [k for k, v in Counter(proto_ids).items() if v > 1]
    if dup_pids:
        errors.append(f"duplicate prototype ids: {dup_pids}")
    proto_id_set = set(proto_ids)

    # 2. Validate redirects (no active sources, no cycles, targets exist)
    for old_id, target_id in redirects.items():
        if not isinstance(old_id, str) or not isinstance(target_id, str):
            errors.append(f"redirect entry must map string -> string: {old_id!r} -> {target_id!r}")
            continue
        if old_id in proto_id_set:
            errors.append(f"redirect source '{old_id}' still exists in prototypes")
        try:
            final_id = resolve_redirect(old_id, redirects)
            if final_id not in proto_id_set:
                errors.append(f"redirect '{old_id}' -> '{final_id}' target does not exist")
        except ValueError as exc:
            errors.append(str(exc))

    # 3. Validate tree nodes & capacity diagnostics
    raw_nodes = tree_data["nodes"] if has_nodes else tree_data["tree"]
    if not isinstance(raw_nodes, list) or not raw_nodes:
        errors.append("nodes must be a non-empty list")
        return {"ok": False, "errors": errors, "warnings": warnings}

    overloaded_leaves: list[dict[str, Any]] = []
    overloaded_branches: list[dict[str, Any]] = []
    tree_pids, pid_to_path, leaves, max_depth, branch_count = walk_tree(
        raw_nodes,
        errors,
        overloaded_leaves,
        overloaded_branches,
        max_leaf=max_leaf,
        max_children=max_children,
    )

    dup_tree_pids = [k for k, v in Counter(tree_pids).items() if v > 1]
    if dup_tree_pids:
        errors.append(f"prototype ids placed in multiple tree leaves: {dup_tree_pids}")
    tree_pid_set = set(tree_pids)

    unknown_in_tree = sorted(tree_pid_set - proto_id_set)
    if unknown_in_tree:
        errors.append(f"tree references unknown prototype ids: {unknown_in_tree}")

    # 4. World isolation check per leaf
    for leaf in leaves:
        worlds_in_leaf: set[str] = set()
        missing_world_pids: list[str] = []
        for pid in leaf["prototype_ids"]:
            p = proto_by_id.get(pid)
            if p is None:
                continue
            w = str(p.get("world") or "").strip()
            if w:
                worlds_in_leaf.add(w)
            else:
                missing_world_pids.append(pid)
        if len(worlds_in_leaf) > 1:
            errors.append(
                f"Leaf '{leaf['id']}' ({leaf['name']}) mixes multiple worlds: {sorted(worlds_in_leaf)}"
            )
        elif worlds_in_leaf and missing_world_pids:
            errors.append(
                f"Leaf '{leaf['id']}' ({leaf['name']}) mixes world {sorted(worlds_in_leaf)} with missing world on {missing_world_pids}"
            )

    # 5. Validate links & zero same-book self-merge per prototype
    raw_by_uid: dict[str, dict[str, Any]] = {}
    if raw_stories is not None:
        raw_uid_list = [u["uid"] for u in raw_stories if isinstance(u, dict) and "uid" in u]
        dup_raw = [k for k, v in Counter(raw_uid_list).items() if v > 1]
        if dup_raw:
            errors.append(f"duplicate raw_stories uids: {dup_raw[:10]}")
        raw_by_uid = {u["uid"]: u for u in raw_stories if isinstance(u, dict) and "uid" in u}

    linked_protos: set[str] = set()
    proto_sample_counts: dict[str, Counter[str]] = defaultdict(Counter)

    def _check_variants_cardinality(pid: str, book_cnt: int | None) -> None:
        p = proto_by_id.get(pid)
        if p is None:
            return
        v_list = p.get("variants")
        if not isinstance(v_list, list):
            return
        v_cnt = len(v_list)
        if book_cnt is not None:
            if book_cnt == 1 and v_cnt > 0:
                errors.append(
                    f"{pid}: standalone prototype (book_count=1) must have empty variants, found {v_cnt}"
                )
            elif book_cnt >= 2:
                cap = min(book_cnt, MAX_VARIANTS_PER_PROTOTYPE)
                if v_cnt > book_cnt:
                    errors.append(
                        f"{pid}: variants count ({v_cnt}) exceeds member book_count ({book_cnt}) "
                        f"(max allowed min(book_count, {MAX_VARIANTS_PER_PROTOTYPE})={cap})"
                    )
                elif v_cnt > MAX_VARIANTS_PER_PROTOTYPE:
                    errors.append(
                        f"{pid}: variants count ({v_cnt}) exceeds max allowed "
                        f"min(book_count={book_cnt}, {MAX_VARIANTS_PER_PROTOTYPE})={cap}"
                    )
        elif v_cnt > MAX_VARIANTS_PER_PROTOTYPE:
            errors.append(
                f"{pid}: variants count ({v_cnt}) exceeds max allowed cap ({MAX_VARIANTS_PER_PROTOTYPE})"
            )

    if links is not None:
        link_uids = [lk.get("uid") for lk in links if isinstance(lk, dict)]
        dup_links = [k for k, v in Counter(link_uids).items() if v > 1]
        if dup_links:
            errors.append(f"duplicate link uids: {dup_links[:10]}")

        if raw_stories is not None:
            raw_uid_set = set(raw_by_uid.keys())
            link_uid_set = set(link_uids)
            missing_uids = sorted(raw_uid_set - link_uid_set)
            unknown_uids = sorted(link_uid_set - raw_uid_set)
            if missing_uids:
                errors.append(f"raw units missing from links: {missing_uids[:10]}")
            if unknown_uids:
                errors.append(f"links reference unknown raw uids: {unknown_uids[:10]}")

        for lk in links:
            if not isinstance(lk, dict):
                errors.append("link entry must be an object")
                continue
            uid = lk.get("uid")
            raw_pid = str(lk.get("proto_id") or "").strip()
            try:
                resolved = resolve_redirect(raw_pid, redirects)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if resolved not in proto_id_set:
                errors.append(f"link '{uid}' -> unknown prototype '{resolved}'")
                continue
            linked_protos.add(resolved)
            sid = lk.get("sample_id")
            raw_u = raw_by_uid.get(uid) if raw_stories is not None else None
            if raw_u is not None and sid is not None and sid != raw_u["sample_id"]:
                errors.append(f"link '{uid}' sample_id mismatch: '{sid}' != '{raw_u['sample_id']}'")
            eff_sid = sid or (raw_u["sample_id"] if raw_u else None)
            if eff_sid:
                proto_sample_counts[resolved][str(eff_sid)] += 1

        # Hard check: zero same-book self-merge within a prototype
        for pid, sc in sorted(proto_sample_counts.items()):
            dup_sids = sorted(sid for sid, cnt in sc.items() if cnt > 1)
            if dup_sids:
                errors.append(f"Duplicate sample_id within prototype '{pid}': {dup_sids}")

        # Hard check: variants cardinality <= min(book_count, 6), standalone (book_count=1) must be []
        for pid in sorted(linked_protos):
            track_bc = len(proto_sample_counts.get(pid, {}))
            if proto_global_book_counts is not None:
                eff_bc: int | None = max(track_bc, int(proto_global_book_counts.get(pid, track_bc)))
            elif not external_protos:
                eff_bc = track_bc
            else:
                eff_bc = None
            _check_variants_cardinality(pid, eff_bc)

        missing_in_tree = sorted(linked_protos - tree_pid_set)
        unused_in_tree = sorted(tree_pid_set - linked_protos)
        if missing_in_tree:
            errors.append(f"linked prototypes missing from tree: {missing_in_tree}")
        if unused_in_tree:
            errors.append(f"tree contains prototypes with 0 links: {unused_in_tree}")
        if not external_protos:
            orphan_protos = sorted(proto_id_set - tree_pid_set)
            if orphan_protos:
                errors.append(f"prototypes missing from tree: {orphan_protos}")
    else:
        if raw_stories is not None:
            errors.append("links are required when raw_stories are provided")
        elif not external_protos:
            missing_from_tree = sorted(proto_id_set - tree_pid_set)
            if missing_from_tree:
                errors.append(f"prototypes missing from tree: {missing_from_tree}")
        for pid in sorted(tree_pid_set):
            p = proto_by_id.get(pid)
            bc_val = p.get("book_count") if p else None
            eff_bc = bc_val if (isinstance(bc_val, int) and not isinstance(bc_val, bool)) else None
            _check_variants_cardinality(pid, eff_bc)

    # 5b. Hard check: reject foreign/zombie redirects unrelated to this track's active prototypes
    active_pids = linked_protos if links is not None else tree_pid_set
    for old_id, target_id in redirects.items():
        if not isinstance(old_id, str) or not isinstance(target_id, str):
            continue
        try:
            final_id = resolve_redirect(old_id, redirects)
        except ValueError:
            continue
        if old_id not in active_pids and target_id not in active_pids and final_id not in active_pids:
            errors.append(
                f"foreign/zombie redirect '{old_id}' -> '{target_id}' (resolved '{final_id}') "
                f"has neither source nor target in track active prototypes"
            )

    # 5c. Hard check: extreme text length bounds (pure character-count math only; zero regex/word matching)
    pids_for_len_check = sorted(active_pids) if (external_protos and active_pids) else sorted(proto_by_id.keys())
    for pid in pids_for_len_check:
        p = proto_by_id.get(pid)
        if p is None:
            continue
        title_str = str(p.get("title") or "").strip()
        if title_str and len(title_str) > TITLE_MAX_LEN:
            errors.append(
                f"{pid}: title length ({len(title_str)}) exceeds max bound ({TITLE_MAX_LEN})"
            )
        story_str = str(p.get("story") or "").strip()
        if story_str and (len(story_str) < STORY_MIN_LEN or len(story_str) > STORY_MAX_LEN):
            errors.append(
                f"{pid}: story length ({len(story_str)}) out of bounds [{STORY_MIN_LEN}, {STORY_MAX_LEN}]"
            )
        v_list = p.get("variants")
        if isinstance(v_list, list):
            for v_idx, v in enumerate(v_list):
                if isinstance(v, str):
                    v_len = len(v.strip())
                    if v_len > VARIANT_MAX_LEN:
                        errors.append(
                            f"{pid}: variant[{v_idx}] length ({v_len}) exceeds max bound ({VARIANT_MAX_LEN})"
                        )

    # 6. Validate sample_id referential integrity when samples are provided
    sample_id_set: set[str] = set()
    if samples is not None:
        sids_list = [str(s["sample_id"]) for s in samples if isinstance(s, dict) and s.get("sample_id")]
        dup_samples = [k for k, v in Counter(sids_list).items() if v > 1]
        if dup_samples:
            errors.append(f"duplicate sample_ids in samples: {dup_samples[:10]}")
        sample_id_set = set(sids_list)
        if raw_stories is not None:
            for u in raw_stories:
                if u.get("sample_id") not in sample_id_set:
                    errors.append(f"raw unit '{u.get('uid')}' references unknown sample_id '{u.get('sample_id')}'")
        if links is not None:
            for lk in links:
                if lk.get("sample_id") and lk["sample_id"] not in sample_id_set:
                    errors.append(f"link '{lk.get('uid')}' references unknown sample_id '{lk.get('sample_id')}'")

    # 7. Forbidden keys recursive scan (anti-de-anonymization & anti-slop)
    scan_forbidden_keys(tree_data, "tree", errors)
    if external_protos:
        scan_forbidden_keys(prototypes, "prototypes", errors)
    if raw_stories is not None:
        scan_forbidden_keys(raw_stories, "raw_stories", errors)
    if links is not None and links is not tree_data.get("links"):
        scan_forbidden_keys(links, "links", errors)
    if samples is not None:
        scan_forbidden_keys(samples, "samples", errors)

    meta_block = tree_data.get("meta") if isinstance(tree_data.get("meta"), dict) else {}
    if sample_id_set:
        books_count = len(sample_id_set)
    elif raw_stories:
        books_count = len({u["sample_id"] for u in raw_stories if isinstance(u, dict) and u.get("sample_id")})
    elif isinstance(meta_block.get("books_count"), int) and not isinstance(meta_block.get("books_count"), bool):
        books_count = meta_block["books_count"]
    else:
        books_count = 0

    active_proto_count = len(active_pids)

    # 8. Long-serial low cross-book convergence warning
    has_book_counts = False
    multi_book_protos = 0
    if links is not None:
        has_book_counts = True
        multi_book_protos = sum(
            1 for pid in linked_protos if len(proto_sample_counts.get(pid, {})) >= 2
        )
    else:
        bc_vals = [
            proto_by_id[pid].get("book_count")
            for pid in active_pids
            if pid in proto_by_id
            and isinstance(proto_by_id[pid].get("book_count"), int)
            and not isinstance(proto_by_id[pid].get("book_count"), bool)
        ]
        if bc_vals:
            has_book_counts = True
            multi_book_protos = sum(1 for bc in bc_vals if bc >= 2)

    eff_mode = _resolve_track_mode(mode, tree_data, samples, raw_stories)
    if (
        eff_mode == "long"
        and books_count >= LONG_SERIAL_WARNING_MIN_BOOKS
        and has_book_counts
        and multi_book_protos < LONG_SERIAL_MIN_MULTI_BOOK_PROTOS
    ):
        warnings.append(
            f"WARNING: long-serial track has low cross-book convergence: "
            f"only {multi_book_protos} multi-book prototypes (book_count >= 2) across {books_count} books "
            f"(minimum recommended: {LONG_SERIAL_MIN_MULTI_BOOK_PROTOS})"
        )

    # Pure set-intersection diagnostic: how many books have >=2 prototypes in the same leaf
    clumped_books_set: set[str] = set()
    clumped_leaves_diag: list[dict[str, Any]] = []
    if links is not None:
        for leaf in leaves:
            leaf_book_hits: Counter[str] = Counter()
            for pid in leaf["prototype_ids"]:
                for sid in proto_sample_counts.get(pid, {}):
                    leaf_book_hits[sid] += 1
            leaf_clumped = sorted(sid for sid, cnt in leaf_book_hits.items() if cnt > 1)
            if leaf_clumped:
                clumped_books_set.update(leaf_clumped)
                clumped_leaves_diag.append(
                    {
                        "id": leaf["id"],
                        "name": leaf["name"],
                        "clumped_books": len(leaf_clumped),
                    }
                )

    return {
        "ok": len(errors) == 0,
        "schema_mode": "v2",
        "errors": errors,
        "warnings": warnings,
        "prototype_count": active_proto_count,
        "multi_book_prototypes": multi_book_protos,
        "raw_units_count": len(raw_stories) if raw_stories is not None else 0,
        "books_count": books_count,
        "tree_depth": max_depth,
        "branch_count": branch_count,
        "leaf_count": len(leaves),
        "overloaded_leaves": overloaded_leaves,
        "overloaded_branches": overloaded_branches,
        "same_book_leaf_clumping": {
            "clumped_books": len(clumped_books_set),
            "books_count": books_count,
            "clumped_rate": round(len(clumped_books_set) / books_count, 4) if books_count else 0.0,
            "clumped_leaves": clumped_leaves_diag[:20],
        },
    }


def cmd_verify(args: argparse.Namespace) -> int:
    bundle = load_bundle_inputs(
        tree_path=Path(args.tree),
        raw_paths=args.raw,
        prototypes_path=args.prototypes,
        redirects_path=args.redirects,
        links_paths=args.links,
        samples_paths=args.samples,
        manifest_paths=args.manifest,
    )
    result = validate_bundle(
        tree_data=bundle["tree_data"],
        prototypes=bundle["prototypes"],
        redirects=bundle["redirects"],
        raw_stories=bundle["raw_stories"],
        links=bundle["links"],
        samples=bundle["samples"],
        max_leaf=args.max_leaf,
        max_children=args.max_children,
        external_protos=bundle["external_protos"],
        mode=getattr(args, "mode", ""),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def adaptive_checkpoints(n: int) -> list[int]:
    """Segmented adaptive checkpoints yielding ~25-40 points at 2,000-10,000 books:

    - <= 100 books: every 10 (every 5 if < 20)
    - 100 - 500 books: every 50
    - 500 - 2000 books: every 200
    - 2000+ books: every 500
    """
    if n <= 0:
        return []
    pts: list[int] = []
    if n <= 100:
        step = 10 if n >= 20 else 5
        pts = list(range(step, n + 1, step))
    else:
        pts.extend(range(10, 101, 10))
        pts.extend(range(150, min(n, 500) + 1, 50))
        if n > 500:
            pts.extend(range(700, min(n, 2000) + 1, 200))
        if n > 2000:
            pts.extend(range(2500, n + 1, 500))
    if not pts or pts[-1] != n:
        pts.append(n)
    return sorted(set(pts))


def compute_convergence(
    book_to_protos: dict[str, set[str]],
    step: int = 0,
    perms: int = 200,
    seed: int = 20261219,
) -> list[dict[str, Any]]:
    """Compute random-book-order average prototype discovery curve."""
    books = sorted(book_to_protos.keys())
    n = len(books)
    if n == 0:
        return []
    if step and step > 0:
        cps = list(range(step, n + 1, step))
        if not cps or cps[-1] != n:
            cps.append(n)
    else:
        cps = adaptive_checkpoints(n)

    rng = random.Random(seed)
    acc: dict[int, list[int]] = {c: [] for c in cps}
    cp_set = set(cps)
    for _ in range(perms):
        order = books[:]
        rng.shuffle(order)
        seen: set[str] = set()
        for i, sid in enumerate(order, 1):
            seen |= book_to_protos[sid]
            if i in cp_set:
                acc[i].append(len(seen))
    out: list[dict[str, Any]] = []
    prev = 0.0
    for c in cps:
        avg = round(sum(acc[c]) / len(acc[c]), 1)
        out.append({"books": c, "avg_prototypes": avg, "marginal_new": round(avg - prev, 1)})
        prev = avg
    return out


def compute_co_occurrence(
    book_to_protos: dict[str, set[str]],
    proto_to_books: dict[str, set[str]],
    n_books: int,
    min_co_books: int = 0,
    top_k: int = 8,
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], int]:
    """Compute pruned within-sample co-occurrence edges & per-node Top-K neighbors."""
    pair_counts: Counter[tuple[str, str]] = Counter()
    for pids in book_to_protos.values():
        plist = sorted(pids)
        for i in range(len(plist)):
            for j in range(i + 1, len(plist)):
                pair_counts[(plist[i], plist[j])] += 1

    eff_min_co = min_co_books if min_co_books > 0 else max(2, math.ceil(n_books * 0.005))
    edges: list[dict[str, Any]] = []
    neighbors: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for (a, b), co in pair_counts.items():
        if co < eff_min_co:
            continue
        ca = len(proto_to_books[a])
        cb = len(proto_to_books[b])
        union = ca + cb - co
        jaccard = round(co / union, 3) if union > 0 else 0.0
        lift = round((co * n_books) / (ca * cb), 2) if (ca > 0 and cb > 0 and n_books > 0) else 0.0
        edges.append({"source": a, "target": b, "co_books": co, "jaccard": jaccard, "lift": lift})
        neighbors[a].append({"id": b, "co_books": co, "jaccard": jaccard, "lift": lift})
        neighbors[b].append({"id": a, "co_books": co, "jaccard": jaccard, "lift": lift})

    edges.sort(key=lambda e: (-e["co_books"], -e["lift"], e["source"], e["target"]))
    for k in neighbors:
        neighbors[k].sort(key=lambda x: (-x["co_books"], -x["lift"], x["id"]))
        neighbors[k] = neighbors[k][:top_k]

    return edges, neighbors, eff_min_co


def _infer_track_meta(
    tree_data: dict[str, Any],
    manifest_meta: dict[str, Any],
    samples: list[dict[str, Any]] | None,
    raw_stories: list[dict[str, Any]],
    args_meta: dict[str, str] | None = None,
) -> dict[str, Any]:
    args_meta = args_meta or {}
    meta_block = tree_data.get("meta") if isinstance(tree_data.get("meta"), dict) else {}

    track_id = (
        args_meta.get("track_id")
        or meta_block.get("track_id")
        or tree_data.get("track_id")
        or manifest_meta.get("track_id")
        or (samples[0].get("track_id") if samples else None)
        or (raw_stories[0].get("track_id") if raw_stories else None)
        or (raw_stories[0].get("track") if raw_stories else None)
        or "default"
    )
    track_id = str(track_id)

    inferred_mode = ""
    inferred_slug = ""
    if "/" in track_id:
        parts = track_id.split("/", 1)
        if parts[0] in ("short", "long"):
            inferred_mode = parts[0]
            inferred_slug = parts[1]

    mode = (
        args_meta.get("mode")
        or meta_block.get("mode")
        or manifest_meta.get("mode")
        or (samples[0].get("mode") if samples and samples[0].get("mode") else None)
        or inferred_mode
        or ("long" if any(parse_chapter_span(u.get("chapter_range")) for u in raw_stories) else "short")
    )
    slug = (
        args_meta.get("slug")
        or meta_block.get("slug")
        or inferred_slug
        or track_id.replace("/", "-").strip("-")
        or "default"
    )
    name = (
        args_meta.get("track_name")
        or meta_block.get("name")
        or track_id
    )
    track_code = args_meta.get("track_code") or meta_block.get("track_code") or ""
    oh_story_pack = args_meta.get("oh_story_pack") or meta_block.get("oh_story_pack") or ""
    updated_at = (
        tree_data.get("updated_at")
        or meta_block.get("updated_at")
        or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    )

    return {
        "track_id": track_id,
        "track_code": str(track_code),
        "name": str(name),
        "mode": str(mode),
        "slug": str(slug),
        "oh_story_pack": str(oh_story_pack),
        "updated_at": str(updated_at),
    }


def render_from_records(
    tax: dict[str, Any],
    tree_data: dict[str, Any],
    prototypes: list[dict[str, Any]],
    redirects: dict[str, str],
    raw_stories: list[dict[str, Any]],
    links: list[dict[str, Any]] | None,
    samples: list[dict[str, Any]] | None,
    proto_all_tracks: dict[str, set[str]] | None = None,
    proto_global_book_counts: dict[str, int] | None = None,
    public_json_path: Path | None = None,
    min_json_path: Path | None = None,
    report_path: Path | None = None,
    dist_dir: Path | None = None,
    min_co_books: int = 0,
    top_k: int = 8,
    max_edges: int = 120,
    curve_step: int = 0,
    convergence_perms: int = 200,
    seed: int = 20261219,
    max_leaf: int = 10,
    max_children: int = 6,
    external_protos: bool = False,
) -> dict[str, Any]:
    """Validate and render public JSON (+ optional minified JSON) and Markdown report."""
    check = validate_bundle(
        tree_data=tree_data,
        prototypes=prototypes,
        redirects=redirects,
        raw_stories=raw_stories,
        links=links,
        samples=samples,
        max_leaf=max_leaf,
        max_children=max_children,
        external_protos=external_protos,
        mode=str(tax.get("mode") or ""),
        proto_global_book_counts=proto_global_book_counts,
    )
    if not check["ok"]:
        raise ValueError(json.dumps(check, ensure_ascii=False, indent=2))

    raw_by_uid = {u["uid"]: u for u in raw_stories}
    proto_by_id = {(p.get("id") or p.get("_id")): p for p in prototypes}
    sample_by_id = {
        str(s.get("sample_id") or s.get("_id")): s for s in (samples or [])
    }

    nodes = tree_data["nodes"]

    ol: list[dict[str, Any]] = []
    ob: list[dict[str, Any]] = []
    _, pid_to_path, leaves, tree_depth, branch_count = walk_tree(
        nodes, [], ol, ob, max_leaf=max_leaf, max_children=max_children
    )

    effective_links = links or []

    book_to_protos: dict[str, set[str]] = defaultdict(set)
    proto_to_books: dict[str, set[str]] = defaultdict(set)
    proto_to_plats: dict[str, Counter[str]] = defaultdict(Counter)
    proto_to_buckets: dict[str, Counter[str]] = defaultdict(Counter)
    proto_to_tracks: dict[str, set[str]] = defaultdict(set)
    proto_to_bands: dict[str, Counter[str]] = defaultdict(Counter)
    proto_to_deciles: dict[str, Counter[str]] = defaultdict(Counter)
    global_bands: Counter[str] = Counter()
    global_deciles: Counter[str] = Counter()

    for p in prototypes:
        pid = p.get("id") or p.get("_id")
        for t in p.get("tracks") or []:
            proto_to_tracks[pid].add(str(t))

    for lk in effective_links:
        pid = resolve_redirect(lk["proto_id"], redirects)
        uid = lk["uid"]
        u = raw_by_uid[uid]
        sid = str(lk.get("sample_id") or u["sample_id"])
        s_meta = sample_by_id.get(sid) or {}

        book_to_protos[sid].add(pid)
        proto_to_books[pid].add(sid)
        plat = str(s_meta.get("platform") or "local")
        bkt = str(s_meta.get("bucket") or u.get("bucket") or "未分类")
        proto_to_plats[pid][plat] += 1
        proto_to_buckets[pid][bkt] += 1
        trk = lk.get("track_id") or u.get("track_id") or u.get("track")
        if trk:
            proto_to_tracks[pid].add(str(trk))

        span = parse_chapter_span(u.get("chapter_range"))
        if span is not None:
            band = classify_chapter_band(span[0])
            proto_to_bands[pid][band] += 1
            global_bands[band] += 1
            total_ch = int(s_meta.get("total_chapters") or u.get("total_chapters") or 0)
            decile = classify_progress_decile(span[0], span[1], total_ch)
            if decile is not None:
                proto_to_deciles[pid][decile] += 1
                global_deciles[decile] += 1

    n_books = len(sample_by_id) if sample_by_id else len(book_to_protos)
    convergence = compute_convergence(
        book_to_protos, step=curve_step, perms=convergence_perms, seed=seed
    )
    edges, neighbors, eff_min_co = compute_co_occurrence(
        book_to_protos, proto_to_books, n_books=n_books, min_co_books=min_co_books, top_k=top_k
    )

    if sample_by_id:
        plat_mix = Counter(str(s.get("platform") or "local") for s in sample_by_id.values())
        bkt_mix = Counter(str(s.get("bucket") or "未分类") for s in sample_by_id.values())
    else:
        plat_mix = Counter()
        bkt_mix = Counter()
        seen_sids: set[str] = set()
        for u in raw_stories:
            sid = u["sample_id"]
            if sid not in seen_sids:
                seen_sids.add(sid)
                bkt_mix[str(u.get("bucket") or "未分类")] += 1

    active_pids = sorted(proto_to_books.keys())
    world_mix_counter: Counter[str] = Counter()
    world_books: dict[str, set[str]] = defaultdict(set)
    protos_out: list[dict[str, Any]] = []
    track_id = tax["track_id"]

    for pid in active_pids:
        p = proto_by_id[pid]
        world = str(p.get("world") or "未分类").strip() or "未分类"
        world_mix_counter[world] += 1
        world_books[world] |= proto_to_books[pid]
        bc = len(proto_to_books[pid])
        path_arr = pid_to_path.get(pid) or []
        other_tracks = sorted(
            t for t in ((proto_all_tracks or {}).get(pid, set()) | proto_to_tracks[pid]) if t != track_id
        )
        p_entry: dict[str, Any] = {
            "id": pid,
            "world": world,
            "title": p["title"],
            "story": p["story"],
            "variants": p.get("variants") or [],
            "branch_path": path_arr,
            "book_count": bc,
            "book_rate": round(bc / max(1, n_books), 3),
            "platform_dist": dict(proto_to_plats[pid]),
            "bucket_dist": dict(proto_to_buckets[pid]),
            "other_tracks": other_tracks,
            "co_occurs_with": neighbors[pid],
        }
        if proto_to_bands[pid]:
            p_entry["chapter_bands"] = ordered_fixed_dict(dict(proto_to_bands[pid]), CHAPTER_BAND_ORDER)
        if proto_to_deciles[pid]:
            p_entry["progress_deciles"] = ordered_fixed_dict(dict(proto_to_deciles[pid]), PROGRESS_DECILE_ORDER)
        protos_out.append(p_entry)

    world_mix = ordered_world_dict(dict(world_mix_counter))
    world_book_mix = ordered_world_dict({w: len(sids) for w, sids in world_books.items()})
    has_long_bands = bool(global_bands)
    has_long_deciles = bool(global_deciles)
    chapter_bands_summary = (
        ordered_fixed_dict(dict(global_bands), CHAPTER_BAND_ORDER, keep_zero=True) if has_long_bands else {}
    )
    progress_deciles_summary = (
        ordered_fixed_dict(dict(global_deciles), PROGRESS_DECILE_ORDER, keep_zero=True) if has_long_deciles else {}
    )

    compression_ratio = round(1 - len(active_pids) / max(1, len(raw_stories)), 3)

    meta_obj: dict[str, Any] = {
        "track_id": track_id,
        "track_code": tax["track_code"],
        "name": tax["name"],
        "mode": tax["mode"],
        "slug": tax["slug"],
        "books_count": n_books,
        "platform_mix": dict(plat_mix),
        "bucket_mix": dict(bkt_mix),
        "world_mix": world_mix,
        "world_book_mix": world_book_mix,
        "graph_thresholds": {"min_co_books": eff_min_co, "top_k": top_k},
        "updated_at": tax["updated_at"],
    }
    if tax.get("oh_story_pack"):
        meta_obj["oh_story_pack"] = tax["oh_story_pack"]
    if chapter_bands_summary:
        meta_obj["chapter_bands"] = chapter_bands_summary
    if progress_deciles_summary:
        meta_obj["progress_deciles"] = progress_deciles_summary

    summary_obj: dict[str, Any] = {
        "books_count": n_books,
        "raw_units": len(raw_stories),
        "prototypes": len(active_pids),
        "compression_ratio": compression_ratio,
        "tree_depth": tree_depth,
        "branch_count": branch_count,
        "leaf_count": len(leaves),
        "convergence": convergence,
    }
    if chapter_bands_summary:
        summary_obj["chapter_bands"] = chapter_bands_summary
    if progress_deciles_summary:
        summary_obj["progress_deciles"] = progress_deciles_summary

    public_doc: dict[str, Any] = {
        "schema_version": "2.0",
        "meta": meta_obj,
        "summary": summary_obj,
        "tree": nodes,
        "redirects": redirects,
        "prototypes": protos_out,
        "co_occurrence_edges": edges[:max_edges],
    }

    # Final anti-leak / anti-slop guard before writing any public artifact
    pub_errors: list[str] = []
    scan_forbidden_keys(public_doc, "public_json", pub_errors)
    if pub_errors:
        raise ValueError(f"Public output blocked by forbidden key scan: {pub_errors}")

    # Resolve output paths
    if dist_dir is not None:
        mode_dir = tax["mode"] or "short"
        slug_name = tax["slug"] or "default"
        if public_json_path is None:
            public_json_path = dist_dir / "tracks" / mode_dir / f"{slug_name}.json"
        if min_json_path is None:
            min_json_path = dist_dir / "tracks" / mode_dir / f"{slug_name}.min.json"
        if report_path is None:
            report_path = dist_dir / "reports" / mode_dir / f"{slug_name}.md"

    if public_json_path is None or report_path is None:
        raise ValueError("Provide either --dist-dir or both --public-json and --report")

    write_json(public_json_path, public_doc)
    if min_json_path is not None:
        min_json_path.parent.mkdir(parents=True, exist_ok=True)
        min_json_path.write_text(
            json.dumps(public_doc, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

    # Build Markdown report
    top_p = sorted(protos_out, key=lambda x: (-x["book_count"], x["id"]))
    world_summary_str = " / ".join(
        f"{w} {cnt}条({world_book_mix.get(w, 0)}本)" for w, cnt in world_mix.items()
    )
    plat_part = (
        "（" + " / ".join(f"{k} {v}本" for k, v in plat_mix.most_common()) + "）"
        if plat_mix
        else ""
    )
    title_str = f"{tax['name']} · 故事原型树（实测 {n_books} 篇）"
    md: list[str] = [
        f"# {title_str}",
        "",
        "## 一、规模与收敛曲线",
        "",
        f"- **覆盖书数**：{n_books} 本{plat_part}",
        f"- **原始故事单元**：{len(raw_stories)} 条 → **规范故事原型**：{len(active_pids)} 条（去重压缩率 {round(compression_ratio * 100, 1)}%）",
        f"- **世界观分布**：{world_summary_str}",
        "",
        "| 累计书数 | 平均累计独立原型 | 区间新增 |",
        "|---:|---:|---:|",
    ]
    for pt in convergence:
        md.append(f"| {pt['books']} 本 | {pt['avg_prototypes']} 条 | +{pt['marginal_new']} 条 |")

    if chapter_bands_summary or progress_deciles_summary:
        md += ["", "## 长篇章节分布（绝对章段与相对进度十分位）", ""]
        if chapter_bands_summary:
            md += [
                "### 绝对章段分布",
                "",
                "| 章段 | 故事单元数 |",
                "|---|---:|",
            ]
            for band, cnt in chapter_bands_summary.items():
                md.append(f"| 第 {band} 章 | {cnt} 条 |")
            md.append("")
        if progress_deciles_summary:
            md += [
                "### 相对进度十分位（`progress_deciles`）",
                "",
                "| 进度十分位 | 故事单元数 |",
                "|---|---:|",
            ]
            for dec, cnt in progress_deciles_summary.items():
                md.append(f"| {dec} | {cnt} 条 |")

    md += [
        "",
        "## 二、高频故事原型 Top 10",
        "",
        "| 编号 | 世界观 | 复现书数 | 占比 | 所属枝干 | 故事原型 |",
        "|---|---|---:|---:|---|---|",
    ]
    for p in top_p[:10]:
        bpath = " / ".join(x["name"] for x in (pid_to_path.get(p["id"]) or []))
        md.append(
            f"| `{p['id']}` | {p['world']} | {p['book_count']} 本 | {round(p['book_rate'] * 100, 1)}% | {bpath} | {p['title']} |"
        )

    md += [
        "",
        f"## 三、真实同书共现 Top 10（min_co_books ≥ {eff_min_co}）",
        "",
    ]
    if edges:
        md += [
            "| 原型 A | 原型 B | 同书数 | Jaccard | Lift |",
            "|---|---|---:|---:|---:|",
        ]
        for e in edges[:10]:
            pa = proto_by_id[e["source"]]["title"]
            pb = proto_by_id[e["target"]]["title"]
            md.append(
                f"| `{e['source']}` {pa} | `{e['target']}` {pb} | {e['co_books']} 本 | {e['jaccard']} | {e['lift']}x |"
            )
    else:
        md.append(
            f"> 当前样本在严格世界观隔离与高保真颗粒度下，尚无满足同书共现 ≥ {eff_min_co} 本的原型对；随后续批次扩量将自动浮现跨书共现边。"
        )

    md += ["", "## 四、完整递归故事原型树", ""]
    p_by_id = {p["id"]: p for p in protos_out}

    def render_nodes_md(cur_nodes: list[dict[str, Any]], level: int = 3) -> None:
        for n in cur_nodes:
            hashes = "#" * min(level, 6)
            md.append(f"{hashes} `{n['id']}` {n['name']}")
            md.append("")
            if "children" in n and n["children"] is not None:
                render_nodes_md(n["children"], level + 1)
            else:
                for pid in n["prototype_ids"]:
                    p = p_by_id[pid]
                    md.append(f"- **`{pid}` [{p['world']}] {p['title']}**〔{p['book_count']} 本复现〕")
                    md.append(f"  > {p['story']}")
                    for v in p["variants"]:
                        md.append(f"  - 变体：{v}")
                    if p.get("chapter_bands"):
                        cb_s = " / ".join(f"{k}:{v}" for k, v in p["chapter_bands"].items())
                        md.append(f"  - 章节分布：{cb_s}")
                    if p["co_occurs_with"]:
                        co_s = " · ".join(
                            f"`{c['id']}`({c['co_books']}本/Lift {c['lift']}x)"
                            for c in p["co_occurs_with"][:3]
                        )
                        md.append(f"  - 同书共现：{co_s}")
                md.append("")

    render_nodes_md(nodes)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(md) + "\n", encoding="utf-8")

    summary_res: dict[str, Any] = {
        "ok": True,
        "schema_mode": "v2",
        "books_count": n_books,
        "raw_units": len(raw_stories),
        "prototypes": len(active_pids),
        "world_mix": world_mix,
        "world_book_mix": world_book_mix,
        "edges": len(edges),
        "min_co_books": eff_min_co,
        "public_json": str(public_json_path),
        "report": str(report_path),
        "warnings": check.get("warnings", []),
        "overloaded_leaves": ol,
        "overloaded_branches": ob,
    }
    if min_json_path is not None:
        summary_res["min_json"] = str(min_json_path)
    return summary_res


def cmd_render(args: argparse.Namespace) -> int:
    bundle = load_bundle_inputs(
        tree_path=Path(args.tree),
        raw_paths=args.raw,
        prototypes_path=args.prototypes,
        redirects_path=args.redirects,
        links_paths=args.links,
        samples_paths=args.samples,
        manifest_paths=args.manifest,
    )
    raw_stories = bundle["raw_stories"] or []
    tax = _infer_track_meta(
        tree_data=bundle["tree_data"],
        manifest_meta=bundle["manifest_meta"],
        samples=bundle["samples"],
        raw_stories=raw_stories,
        args_meta={
            "track_id": args.track_id,
            "track_code": args.track_code,
            "track_name": args.track_name,
            "mode": args.mode,
            "slug": args.slug,
            "oh_story_pack": args.oh_story_pack,
        },
    )
    try:
        res = render_from_records(
            tax=tax,
            tree_data=bundle["tree_data"],
            prototypes=bundle["prototypes"],
            redirects=bundle["redirects"],
            raw_stories=raw_stories,
            links=bundle["links"],
            samples=bundle["samples"],
            public_json_path=Path(args.public_json) if args.public_json else None,
            min_json_path=Path(args.min_json) if args.min_json else None,
            report_path=Path(args.report) if args.report else None,
            dist_dir=Path(args.dist_dir) if args.dist_dir else None,
            min_co_books=args.min_co_books,
            top_k=args.top_k,
            max_edges=args.max_edges,
            curve_step=args.curve_step,
            convergence_perms=args.convergence_perms,
            seed=args.seed,
            max_leaf=args.max_leaf,
            max_children=args.max_children,
            external_protos=bundle["external_protos"],
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# Optional MongoDB v2 storage backend (lazy pymongo import; never affects local mode)
# ---------------------------------------------------------------------------


def _get_mongo_db(mongo_uri: str, db_name: str):
    try:
        from pymongo import MongoClient
    except ImportError as exc:
        raise RuntimeError(
            "pymongo is required for MongoDB commands (mongo-init / mongo-commit / mongo-verify / mongo-render). "
            "Install it with: pip install pymongo"
        ) from exc
    client = MongoClient(mongo_uri, serverSelectionTimeoutMS=5000)
    return client[db_name]


def cmd_mongo_init(args: argparse.Namespace) -> int:
    try:
        db = _get_mongo_db(args.mongo_uri, args.db_name)
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    db.ledger.create_index("fingerprint")
    db.ledger.create_index("sample_id", unique=True)
    db.samples.create_index([("track_id", 1), ("batch_id", 1)])
    db.raw_stories.create_index([("track_id", 1), ("sample_id", 1)])
    db.links.create_index([("track_id", 1), ("proto_id", 1)])
    db.links.create_index("sample_id")
    db.prototypes.create_index("world")
    db.taxonomy.create_index("slug")
    db.counters.update_one({"_id": "prototype_seq"}, {"$setOnInsert": {"seq": 0}}, upsert=True)

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    tax_count = 0
    if args.taxonomy:
        tax_data = load_json(Path(args.taxonomy))
        items = tax_data if isinstance(tax_data, list) else tax_data.get("tracks") or [tax_data]
        for item in items:
            tid = str(item.get("track_id") or item.get("_id") or "").strip()
            if not tid:
                continue
            doc = dict(item)
            doc["track_id"] = tid
            doc.setdefault("status", "planned")
            doc.setdefault("updated_at", today)
            doc.pop("_id", None)
            db.taxonomy.update_one({"_id": tid}, {"$set": doc}, upsert=True)
            tax_count += 1

    print(
        json.dumps(
            {
                "ok": True,
                "db": args.db_name,
                "collections": list(MONGO_COLLECTIONS),
                "taxonomy_upserted": tax_count,
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_mongo_commit(args: argparse.Namespace) -> int:
    bundle = load_bundle_inputs(
        tree_path=Path(args.tree),
        raw_paths=args.raw,
        prototypes_path=args.prototypes,
        redirects_path=args.redirects,
        links_paths=args.links,
        manifest_paths=[args.manifest],
    )
    manifest = load_json(Path(args.manifest))
    raw_stories = bundle["raw_stories"] or []
    prototypes = bundle["prototypes"] or []
    redirects = bundle["redirects"] or {}
    links = bundle["links"] or []
    samples = bundle["samples"] or []
    tree_data = bundle["tree_data"]

    check = validate_bundle(
        tree_data=tree_data,
        prototypes=prototypes,
        redirects=redirects,
        raw_stories=raw_stories,
        links=links,
        samples=samples,
        max_leaf=args.max_leaf,
        max_children=args.max_children,
        external_protos=bundle["external_protos"],
        mode=args.mode,
    )
    if not check["ok"]:
        print(json.dumps(check, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    try:
        db = _get_mongo_db(args.mongo_uri, args.db_name)
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    tax = _infer_track_meta(
        tree_data=tree_data,
        manifest_meta=bundle["manifest_meta"],
        samples=samples,
        raw_stories=raw_stories,
        args_meta={
            "track_id": args.track_id,
            "track_code": args.track_code,
            "track_name": args.track_name,
            "mode": args.mode,
            "slug": args.slug,
            "oh_story_pack": args.oh_story_pack,
        },
    )
    track_id = tax["track_id"]
    batch_id = str(manifest.get("batch_id") or "")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    orphans_pruned = 0
    if getattr(args, "replace_track", False):
        existing_redirects = {
            str(d.get("_id") or d.get("from_id")): str(d.get("target_id") or d.get("to_id"))
            for d in db.redirects.find()
            if (d.get("_id") or d.get("from_id")) and (d.get("target_id") or d.get("to_id"))
        }
        old_track_pids: set[str] = set()
        other_track_pids: set[str] = set()
        for lk in db.links.find():
            raw_pid = str(lk.get("proto_id") or "").strip()
            if not raw_pid:
                continue
            try:
                resolved_pid = resolve_redirect(raw_pid, existing_redirects)
            except ValueError:
                resolved_pid = raw_pid
            if lk.get("track_id") == track_id:
                old_track_pids.add(resolved_pid)
            else:
                other_track_pids.add(resolved_pid)

        db.links.delete_many({"track_id": track_id})
        db.raw_stories.delete_many({"track_id": track_id})
        db.samples.delete_many({"track_id": track_id})
        db.ledger.delete_many({"track_id": track_id})
        db.track_trees.delete_one({"_id": track_id})

        new_proto_ids = {p["id"] for p in prototypes}
        orphan_pids = sorted(old_track_pids - other_track_pids - new_proto_ids)
        orphan_set = set(orphan_pids)
        for opid in orphan_pids:
            db.prototypes.delete_one({"_id": opid})
        if orphan_set:
            for r_src, r_dst in existing_redirects.items():
                try:
                    r_final = resolve_redirect(r_src, existing_redirects)
                except ValueError:
                    r_final = r_dst
                if r_dst in orphan_set or r_final in orphan_set:
                    db.redirects.delete_one({"_id": r_src})
        orphans_pruned = len(orphan_pids)

    # 1. Ledger (private; preserves segmented chapters_read via $addToSet)
    for e in manifest.get("entries", []):
        platform = str(e.get("platform") or "local").strip()
        bid = str(e["book_id"]).strip()
        key = ledger_book_key(bid, platform)
        segs = normalize_chapters_read(e.get("chapters_read")) or ["all"]
        db.ledger.update_one(
            {"_id": key},
            {
                "$set": {
                    "sample_id": e["sample_id"],
                    "platform": platform,
                    "book_id": bid,
                    "fingerprint": str(e.get("fingerprint") or ""),
                    "track_id": e.get("track_id") or track_id,
                    "batch_id": e.get("batch_id") or batch_id,
                    "mode": e.get("mode") or tax["mode"],
                    "updated_at": now_iso,
                },
                "$setOnInsert": {"committed_at": now_iso},
                "$addToSet": {"chapters_read": {"$each": segs}},
            },
            upsert=True,
        )

    # 2. Anonymous samples
    for s in samples:
        db.samples.update_one({"_id": s["sample_id"]}, {"$set": s}, upsert=True)

    # 3. Raw stories
    raw_by_uid = {}
    for u in raw_stories:
        doc = dict(u)
        doc.setdefault("track_id", track_id)
        if batch_id:
            doc.setdefault("batch_id", batch_id)
        raw_by_uid[u["uid"]] = doc
        db.raw_stories.update_one({"_id": u["uid"]}, {"$set": doc}, upsert=True)

    # 4. Links (fall back to raw_stories[uid].sample_id when clustering.json stores minimal {uid, proto_id} links)
    for lk in links:
        raw_u = raw_by_uid.get(lk["uid"], {})
        sample_id = lk.get("sample_id") or raw_u.get("sample_id")
        if not sample_id:
            raise ValueError(f"Link {lk['uid']} missing sample_id and not found in raw_stories")
        db.links.update_one(
            {"_id": lk["uid"]},
            {
                "$set": {
                    "uid": lk["uid"],
                    "sample_id": sample_id,
                    "track_id": lk.get("track_id") or raw_u.get("track_id") or track_id,
                    "batch_id": lk.get("batch_id") or raw_u.get("batch_id") or batch_id,
                    "proto_id": lk["proto_id"],
                }
            },
            upsert=True,
        )

    # 5. Prototypes + counter
    max_seq = 0
    for p in prototypes:
        pid = p["id"]
        if pid.startswith("P") and pid[1:].isdigit():
            max_seq = max(max_seq, int(pid[1:]))
        db.prototypes.update_one(
            {"_id": pid},
            {
                "$set": {
                    "id": pid,
                    "world": str(p.get("world") or "未分类").strip(),
                    "title": p["title"],
                    "story": p["story"],
                    "variants": p.get("variants") or [],
                    "updated_at": today,
                },
                "$setOnInsert": {"created_at": today},
            },
            upsert=True,
        )
    if max_seq > 0:
        db.counters.update_one({"_id": "prototype_seq"}, {"$max": {"seq": max_seq}}, upsert=True)

    # 6. Redirects (remove retired source IDs from active prototypes collection)
    for old_id, tgt in redirects.items():
        db.redirects.update_one(
            {"_id": old_id},
            {"$set": {"target_id": tgt, "track_id": track_id, "merged_at": today}},
            upsert=True,
        )
        db.prototypes.delete_one({"_id": old_id})

    # 7. Track tree & taxonomy
    nodes = tree_data["nodes"]
    db.track_trees.update_one(
        {"_id": track_id},
        {
            "$set": {
                "schema_version": "2.0",
                "track_id": track_id,
                "updated_at": today,
                "nodes": nodes,
            }
        },
        upsert=True,
    )
    db.taxonomy.update_one(
        {"_id": track_id},
        {
            "$set": {"status": "active", "updated_at": today},
            "$setOnInsert": {
                "track_id": track_id,
                "track_code": tax["track_code"],
                "name": tax["name"],
                "mode": tax["mode"],
                "slug": tax["slug"],
                "oh_story_pack": tax["oh_story_pack"],
            },
        },
        upsert=True,
    )

    if args.dist_dir:
        return _render_track_from_mongo(
            db=db,
            track_id=track_id,
            dist_dir=Path(args.dist_dir),
            min_co_books=args.min_co_books,
            top_k=args.top_k,
            max_edges=args.max_edges,
            curve_step=args.curve_step,
            convergence_perms=args.convergence_perms,
            seed=args.seed,
        )

    print(
        json.dumps(
            {
                "ok": True,
                "track_id": track_id,
                "batch_id": batch_id,
                "books_committed": len(samples),
                "raw_units_committed": len(raw_stories),
                "prototypes_upserted": len(prototypes),
                "redirects_upserted": len(redirects),
                "replaced_track": bool(getattr(args, "replace_track", False)),
                "orphans_pruned": orphans_pruned,
                "warnings": check.get("warnings", []),
            },
            ensure_ascii=False,
        )
    )
    return 0


def _load_track_from_mongo(
    db,
    track_id: str,
    include_track_tagged_zombies: bool = False,
) -> tuple[dict[str, Any] | None, str | None]:
    """Load a single track's records from MongoDB with strict track-scoped redirect filtering."""
    tax = db.taxonomy.find_one({"_id": track_id})
    tree_doc = db.track_trees.find_one({"_id": track_id})
    if not tree_doc:
        return None, f"Track tree not found in MongoDB: {track_id}"
    tree_doc.pop("_id", None)
    if tax:
        tax.pop("_id", None)
    else:
        tax = _infer_track_meta(tree_doc, {}, None, [], {"track_id": track_id})

    all_redirects: dict[str, str] = {}
    redirect_track_ids: dict[str, str] = {}
    for d in db.redirects.find():
        src = str(d.get("_id") or d.get("from_id") or "").strip()
        dst = str(d.get("target_id") or d.get("to_id") or "").strip()
        if src and dst:
            all_redirects[src] = dst
            if d.get("track_id"):
                redirect_track_ids[src] = str(d["track_id"]).strip()

    samples = []
    for d in db.samples.find({"track_id": track_id}):
        d.pop("_id", None)
        samples.append(d)
    links = []
    for d in db.links.find({"track_id": track_id}):
        d.pop("_id", None)
        links.append(d)
    raw_stories = []
    for d in db.raw_stories.find({"track_id": track_id}):
        d.pop("_id", None)
        raw_stories.append(d)

    # Identify active prototype IDs belonging to this track (tree leaves + resolved links)
    raw_nodes = tree_doc.get("nodes")
    tree_pids: list[str] = []
    if isinstance(raw_nodes, list) and raw_nodes:
        tree_pids, _, _, _, _ = walk_tree(raw_nodes, [], [], [])

    linked_pids: set[str] = set()
    link_chain_srcs: set[str] = set()
    for lk in links:
        raw_pid = str(lk.get("proto_id") or "").strip()
        if not raw_pid:
            continue
        cur = raw_pid
        seen: set[str] = set()
        while cur in all_redirects and cur not in seen:
            link_chain_srcs.add(cur)
            seen.add(cur)
            cur = all_redirects[cur]
        try:
            linked_pids.add(resolve_redirect(raw_pid, all_redirects))
        except ValueError:
            linked_pids.add(raw_pid)

    active_track_pids = set(tree_pids) | linked_pids

    # Filter redirects so ONLY redirects connected to this track's active prototypes
    # (src, dst, final resolved target, or link chain) are emitted; never leak foreign/zombie redirects.
    track_redirects: dict[str, str] = {}
    for src, dst in all_redirects.items():
        try:
            final_dst: str | None = resolve_redirect(src, all_redirects)
        except ValueError:
            final_dst = None
        belongs_to_track = (
            src in active_track_pids
            or dst in active_track_pids
            or (final_dst is not None and final_dst in active_track_pids)
            or src in link_chain_srcs
        )
        if belongs_to_track:
            track_redirects[src] = dst
        elif include_track_tagged_zombies and redirect_track_ids.get(src) == track_id:
            track_redirects[src] = dst

    # Load only prototypes referenced by this track (avoids foreign-track contamination)
    prototypes = []
    for d in db.prototypes.find():
        pid = str(d.get("id") or d.get("_id") or "").strip()
        if pid in active_track_pids:
            d.pop("_id", None)
            prototypes.append(d)

    proto_all_tracks: dict[str, set[str]] = defaultdict(set)
    proto_all_books: dict[str, set[str]] = defaultdict(set)
    for lk in db.links.find({}, {"proto_id": 1, "track_id": 1, "sample_id": 1}):
        raw_pid = str(lk.get("proto_id") or "").strip()
        if not raw_pid:
            continue
        try:
            pid = resolve_redirect(raw_pid, all_redirects)
        except ValueError:
            pid = raw_pid
        if lk.get("track_id"):
            proto_all_tracks[pid].add(str(lk["track_id"]))
        if lk.get("sample_id"):
            proto_all_books[pid].add(str(lk["sample_id"]))
    proto_global_book_counts = {pid: len(sids) for pid, sids in proto_all_books.items()}

    return {
        "tax": tax,
        "tree_doc": tree_doc,
        "prototypes": prototypes,
        "redirects": track_redirects,
        "raw_stories": raw_stories,
        "links": links,
        "samples": samples,
        "proto_all_tracks": proto_all_tracks,
        "proto_global_book_counts": proto_global_book_counts,
    }, None


def _render_track_from_mongo(
    db,
    track_id: str,
    dist_dir: Path | None = None,
    public_json_path: Path | None = None,
    min_json_path: Path | None = None,
    report_path: Path | None = None,
    min_co_books: int = 0,
    top_k: int = 8,
    max_edges: int = 120,
    curve_step: int = 0,
    convergence_perms: int = 200,
    seed: int = 20261219,
) -> int:
    loaded, err = _load_track_from_mongo(db, track_id, include_track_tagged_zombies=False)
    if err or loaded is None:
        print(json.dumps({"ok": False, "error": err}, ensure_ascii=False), file=sys.stderr)
        return 1

    try:
        res = render_from_records(
            tax=loaded["tax"],
            tree_data=loaded["tree_doc"],
            prototypes=loaded["prototypes"],
            redirects=loaded["redirects"],
            raw_stories=loaded["raw_stories"],
            links=loaded["links"],
            samples=loaded["samples"],
            proto_all_tracks=loaded["proto_all_tracks"],
            proto_global_book_counts=loaded["proto_global_book_counts"],
            public_json_path=public_json_path,
            min_json_path=min_json_path,
            report_path=report_path,
            dist_dir=dist_dir,
            min_co_books=min_co_books,
            top_k=top_k,
            max_edges=max_edges,
            curve_step=curve_step,
            convergence_perms=convergence_perms,
            seed=seed,
            external_protos=True,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_mongo_verify(args: argparse.Namespace) -> int:
    try:
        db = _get_mongo_db(args.mongo_uri, args.db_name)
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    loaded, err = _load_track_from_mongo(db, args.track_id, include_track_tagged_zombies=True)
    if err or loaded is None:
        print(json.dumps({"ok": False, "error": err}, ensure_ascii=False), file=sys.stderr)
        return 1
    result = validate_bundle(
        tree_data=loaded["tree_doc"],
        prototypes=loaded["prototypes"],
        redirects=loaded["redirects"],
        raw_stories=loaded["raw_stories"],
        links=loaded["links"],
        samples=loaded["samples"],
        max_leaf=args.max_leaf,
        max_children=args.max_children,
        external_protos=True,
        mode=str(loaded["tax"].get("mode") or ""),
        proto_global_book_counts=loaded["proto_global_book_counts"],
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def cmd_mongo_render(args: argparse.Namespace) -> int:
    try:
        db = _get_mongo_db(args.mongo_uri, args.db_name)
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return _render_track_from_mongo(
        db=db,
        track_id=args.track_id,
        dist_dir=Path(args.dist_dir) if args.dist_dir else None,
        public_json_path=Path(args.public_json) if args.public_json else None,
        min_json_path=Path(args.min_json) if args.min_json else None,
        report_path=Path(args.report) if args.report else None,
        min_co_books=args.min_co_books,
        top_k=args.top_k,
        max_edges=args.max_edges,
        curve_step=args.curve_step,
        convergence_perms=args.convergence_perms,
        seed=args.seed,
    )


def build_parser() -> argparse.ArgumentParser:
    default_uri = os.environ.get("ARCHETYPE_MONGO_URI", DEFAULT_MONGO_URI)
    parser = argparse.ArgumentParser(
        description="Deterministic helper for story-archetype-miner (v2)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. sample
    p_sample = sub.add_parser(
        "sample", help="Lossless stratified corpus sampling with composite ledger & fingerprint idempotency"
    )
    p_sample.add_argument("--corpus-dir", required=True)
    p_sample.add_argument("--mode", choices=("short", "long"), default="short")
    p_sample.add_argument("--platform", default="", help="Source platform name for composite ledger key")
    p_sample.add_argument("--tag", default="")
    p_sample.add_argument("--category", default="")
    p_sample.add_argument("--track", default="")
    p_sample.add_argument("--track-id", default="", help="Canonical v2 track_id, e.g. short/zhuiqi-huozangchang")
    p_sample.add_argument("--batch-id", default="", help="Immutable batch ID, e.g. b0001")
    p_sample.add_argument("--min-chapters", type=int, default=0)
    p_sample.add_argument("--max-chapters", type=int, default=0)
    p_sample.add_argument("--chapters", default="", help="Optional chapter range for long mode, e.g. '1-30'")
    p_sample.add_argument("--continue-long", action="store_true", help="Allow unread chapter segments of ledgered long novels")
    p_sample.add_argument("--chapters-per-batch", type=int, default=3)
    p_sample.add_argument("--max-batch-chars", type=int, default=25000)
    p_sample.add_argument("--limit", type=int, default=50)
    p_sample.add_argument("--batch-size", type=int, default=10)
    p_sample.add_argument("--id-prefix", default="B")
    p_sample.add_argument("--seed", type=int, default=20261218)
    p_sample.add_argument("--ledger", default="")
    p_sample.add_argument("--out-dir", required=True)
    p_sample.set_defaults(func=cmd_sample)

    # 2. plan-long
    p_plan = sub.add_parser(
        "plan-long", help="Build line-number chapter index and plan full-chapter batches (zero truncation)"
    )
    p_plan.add_argument("--source", default="", help="Path to full UTF-8 novel text")
    p_plan.add_argument("--normalize-out", default="", help="Optional path to write <br>/CRLF-normalized full text")
    p_plan.add_argument("--chapter-index", default="", help="Existing or output chapter_index.csv path")
    p_plan.add_argument("--chapters", default="", help="Optional contiguous chapter range, e.g. '1-30'")
    p_plan.add_argument("--chapters-per-batch", type=int, default=3)
    p_plan.add_argument("--max-batch-chars", type=int, default=25000)
    p_plan.add_argument("--output", "--out", dest="output", default="")
    p_plan.set_defaults(func=cmd_plan_long)

    # 3. commit-ledger
    p_commit = sub.add_parser(
        "commit-ledger", help="Record processed books (platform:book_id, fingerprint, chapters_read) into private ledger"
    )
    p_commit.add_argument("--manifest", required=True)
    p_commit.add_argument("--ledger", required=True)
    p_commit.set_defaults(func=cmd_commit_ledger)

    # 4. merge-extracted
    p_merge = sub.add_parser(
        "merge-extracted", help="Merge extracted batch files into raw_stories.json / raw.json"
    )
    p_merge.add_argument("--inputs", nargs="+", required=True)
    p_merge.add_argument("--start-uid", type=int, default=1)
    p_merge.add_argument("--uid-prefix", default="", help="Optional track code prefix, e.g. S01 -> S01-U00001")
    p_merge.add_argument("--track-id", default="")
    p_merge.add_argument("--batch-id", default="")
    p_merge.add_argument("--output", "--out", dest="output", required=True)
    p_merge.set_defaults(func=cmd_merge_extracted)

    # 5. verify
    p_verify = sub.add_parser(
        "verify", help="Validate v2 recursive nodes[], world isolation, redirects, links & forbidden keys"
    )
    p_verify.add_argument("--tree", required=True, help="Path to v2 tree/clustering JSON")
    p_verify.add_argument("--raw", nargs="+", default=None, help="One or more raw_stories.json files")
    p_verify.add_argument("--prototypes", default="", help="Optional separate prototypes.json file")
    p_verify.add_argument("--redirects", default="", help="Optional separate redirects.json file")
    p_verify.add_argument("--links", nargs="+", default=None, help="Optional one or more links.json files")
    p_verify.add_argument("--samples", nargs="+", default=None, help="Optional anonymous samples.json files")
    p_verify.add_argument("--manifest", nargs="+", default=None, help="Optional private manifest.json files (anonymized)")
    p_verify.add_argument("--max-leaf", type=int, default=10)
    p_verify.add_argument("--max-children", type=int, default=6)
    p_verify.add_argument("--mode", choices=("", "short", "long"), default="")
    p_verify.set_defaults(func=cmd_verify)

    # 6. render
    p_render = sub.add_parser(
        "render", help="Render public JSON (+ optional min.json) and Markdown report with adaptive convergence & Lift"
    )
    p_render.add_argument("--tree", required=True)
    p_render.add_argument("--raw", nargs="+", required=True)
    p_render.add_argument("--prototypes", default="")
    p_render.add_argument("--redirects", default="")
    p_render.add_argument("--links", nargs="+", default=None)
    p_render.add_argument("--samples", nargs="+", default=None)
    p_render.add_argument("--manifest", nargs="+", default=None)
    p_render.add_argument("--public-json", default="")
    p_render.add_argument("--min-json", default="")
    p_render.add_argument("--report", default="")
    p_render.add_argument("--dist-dir", default="", help="Output dist/ directory (writes tracks/ and reports/)")
    p_render.add_argument("--track-id", default="")
    p_render.add_argument("--track-code", default="")
    p_render.add_argument("--track-name", default="")
    p_render.add_argument("--mode", choices=("", "short", "long"), default="")
    p_render.add_argument("--slug", default="")
    p_render.add_argument("--oh-story-pack", default="")
    p_render.add_argument("--curve-step", type=int, default=0, help="0 = segmented adaptive checkpoints; >0 = fixed step")
    p_render.add_argument("--convergence-perms", type=int, default=200)
    p_render.add_argument("--seed", type=int, default=20261219)
    p_render.add_argument("--min-co-books", type=int, default=0, help="0 = dynamic max(2, ceil(n*0.005))")
    p_render.add_argument("--top-k", type=int, default=8)
    p_render.add_argument("--max-edges", type=int, default=120)
    p_render.add_argument("--max-leaf", type=int, default=10)
    p_render.add_argument("--max-children", type=int, default=6)
    p_render.set_defaults(func=cmd_render)

    # 7. mongo-init (lazy pymongo)
    p_mi = sub.add_parser("mongo-init", help="Initialize MongoDB archetypes collections, indexes, and optional taxonomy")
    p_mi.add_argument("--mongo-uri", default=default_uri)
    p_mi.add_argument("--db-name", default=DEFAULT_DB_NAME)
    p_mi.add_argument("--taxonomy", default="", help="Optional JSON file to seed taxonomy collection")
    p_mi.set_defaults(func=cmd_mongo_init)

    # 8. mongo-commit (lazy pymongo)
    p_mc = sub.add_parser("mongo-commit", help="Validate and commit batch + tree + prototypes into MongoDB")
    p_mc.add_argument("--mongo-uri", default=default_uri)
    p_mc.add_argument("--db-name", default=DEFAULT_DB_NAME)
    p_mc.add_argument("--tree", required=True)
    p_mc.add_argument("--raw", nargs="+", required=True)
    p_mc.add_argument("--manifest", required=True)
    p_mc.add_argument("--prototypes", default="")
    p_mc.add_argument("--redirects", default="")
    p_mc.add_argument("--links", nargs="+", default=None)
    p_mc.add_argument("--track-id", default="")
    p_mc.add_argument("--track-code", default="")
    p_mc.add_argument("--track-name", default="")
    p_mc.add_argument("--mode", choices=("", "short", "long"), default="")
    p_mc.add_argument("--slug", default="")
    p_mc.add_argument("--oh-story-pack", default="")
    p_mc.add_argument(
        "--replace-track",
        action="store_true",
        help="Safely wipe prior records for this track_id and prune unreferenced orphan prototypes before committing",
    )
    p_mc.add_argument("--dist-dir", default="", help="Optional dist/ dir to render immediately after commit")
    p_mc.add_argument("--curve-step", type=int, default=0)
    p_mc.add_argument("--convergence-perms", type=int, default=200)
    p_mc.add_argument("--seed", type=int, default=20261219)
    p_mc.add_argument("--min-co-books", type=int, default=0)
    p_mc.add_argument("--top-k", type=int, default=8)
    p_mc.add_argument("--max-edges", type=int, default=120)
    p_mc.add_argument("--max-leaf", type=int, default=10)
    p_mc.add_argument("--max-children", type=int, default=6)
    p_mc.set_defaults(func=cmd_mongo_commit)

    # 9. mongo-verify (lazy pymongo)
    p_mv = sub.add_parser("mongo-verify", help="Validate a single track's records directly in MongoDB")
    p_mv.add_argument("--mongo-uri", default=default_uri)
    p_mv.add_argument("--db-name", default=DEFAULT_DB_NAME)
    p_mv.add_argument("--track-id", required=True)
    p_mv.add_argument("--max-leaf", type=int, default=10)
    p_mv.add_argument("--max-children", type=int, default=6)
    p_mv.set_defaults(func=cmd_mongo_verify)

    # 10. mongo-render (lazy pymongo)
    p_mr = sub.add_parser("mongo-render", help="Render public dist JSON and Markdown report from MongoDB")
    p_mr.add_argument("--mongo-uri", default=default_uri)
    p_mr.add_argument("--db-name", default=DEFAULT_DB_NAME)
    p_mr.add_argument("--track-id", required=True)
    p_mr.add_argument("--dist-dir", default="")
    p_mr.add_argument("--public-json", default="")
    p_mr.add_argument("--min-json", default="")
    p_mr.add_argument("--report", default="")
    p_mr.add_argument("--curve-step", type=int, default=0)
    p_mr.add_argument("--convergence-perms", type=int, default=200)
    p_mr.add_argument("--seed", type=int, default=20261219)
    p_mr.add_argument("--min-co-books", type=int, default=0)
    p_mr.add_argument("--top-k", type=int, default=8)
    p_mr.add_argument("--max-edges", type=int, default=120)
    p_mr.set_defaults(func=cmd_mongo_render)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
