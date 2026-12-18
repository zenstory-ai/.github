#!/usr/bin/env python3
"""Deterministic I/O, mechanical line-index, lossless batch planning, idempotent
ledger, structural validation, and stats rendering for story-archetype-miner.

Intentionally contains ZERO text-engineering heuristics (no TF-IDF, cosine
similarity, n-gram matching) and ZERO text slicing or character truncation.
Every short story and every planned long-novel chapter batch is read by the
Agent in full; all semantic reading, plot-unit aggregation, deduplication,
variant curation, and tree rebalancing are performed directly by the Agent.
"""

from __future__ import annotations

import argparse
import csv
import json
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


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_ledger(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {"processed_books": {}}
    data = load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("processed_books"), dict):
        raise ValueError(f"Invalid ledger format: {path}")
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
        # Single-block fallback: still zero truncation, full file line range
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


def cmd_sample(args: argparse.Namespace) -> int:
    corpus_dir = Path(args.corpus_dir)
    if not corpus_dir.is_dir():
        raise FileNotFoundError(f"Corpus directory not found: {corpus_dir}")

    ledger_path = Path(args.ledger) if args.ledger else None
    ledger = load_ledger(ledger_path)
    processed = set(ledger["processed_books"].keys())

    candidates: list[dict[str, Any]] = []
    skipped_processed = 0
    for entry in sorted(corpus_dir.iterdir()):
        if not entry.is_dir():
            continue
        meta_path = entry / "书籍信息.json"
        body_path = entry / "正文.txt"
        if not meta_path.exists() or not body_path.exists():
            continue
        info = load_json(meta_path)
        book_id = extract_book_id(entry, info)
        if book_id in processed:
            skipped_processed += 1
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
        candidates.append(
            {
                "book_id": book_id,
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

    ch_range = parse_chapter_range(args.chapters) if args.chapters else None
    start_num = len(processed) + 1
    out_dir = Path(args.out_dir)
    books_dir = out_dir / "books"
    batches_dir = out_dir / "batches"
    books_dir.mkdir(parents=True, exist_ok=True)
    batches_dir.mkdir(parents=True, exist_ok=True)

    digests: list[dict[str, Any]] = []
    manifest_entries: list[dict[str, Any]] = []
    for offset, item in enumerate(selected):
        sample_id = f"{args.id_prefix}{start_num + offset:03d}"
        raw_body = (item["dir"] / "正文.txt").read_text(encoding="utf-8", errors="ignore")
        normalized = normalize_source_text(raw_body)
        info = item["info"]
        track_name = args.track or args.tag or args.category or "default"

        if args.mode == "short":
            # Full unmodified text: zero windowing, zero character truncation
            src_path = books_dir / f"{sample_id}.txt"
            src_path.write_text(normalized, encoding="utf-8")
            digests.append(
                {
                    "sample_id": sample_id,
                    "track": track_name,
                    "bucket": item["category"],
                    "mode": "short",
                    "chapters": item["chapters"],
                    "chars": len(normalized),
                    "tags": item["tags"][:6],
                    "intro": " ".join(str(info.get("intro") or "").split())[:240],
                    "source_file": str(src_path),
                }
            )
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
            write_json(
                plan_path,
                {
                    "sample_id": sample_id,
                    "track": track_name,
                    "bucket": item["category"],
                    "source_file": str(src_path),
                    "chapter_index": str(csv_path),
                    "total_chapters": len(rows),
                    "planned_batches": len(plan),
                    "batches": plan,
                },
            )
            digests.append(
                {
                    "sample_id": sample_id,
                    "track": track_name,
                    "bucket": item["category"],
                    "mode": "long",
                    "chapters": len(rows),
                    "chars": len(normalized),
                    "tags": item["tags"][:6],
                    "intro": " ".join(str(info.get("intro") or "").split())[:240],
                    "source_file": str(src_path),
                    "chapter_index": str(csv_path),
                    "plan_file": str(plan_path),
                    "planned_batches": len(plan),
                }
            )
        manifest_entries.append(
            {
                "sample_id": sample_id,
                "book_id": item["book_id"],
                "bucket": item["category"],
                "track": track_name,
                "mode": args.mode,
            }
        )

    batch_size = max(1, args.batch_size)
    batch_files = []
    for idx in range(0, len(digests), batch_size):
        chunk = digests[idx : idx + batch_size]
        bpath = batches_dir / f"batch-{(idx // batch_size) + 1}.json"
        write_json(bpath, chunk)
        batch_files.append(str(bpath))

    write_json(
        out_dir / "manifest.json",
        {
            "mode": args.mode,
            "track": args.track or args.tag or args.category or "default",
            "skipped_already_processed": skipped_processed,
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
                "selected": len(selected),
                "batches": len(batch_files),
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
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    added = 0
    for entry in manifest.get("entries", []):
        bid = str(entry["book_id"])
        if bid not in ledger["processed_books"]:
            ledger["processed_books"][bid] = {
                "sample_id": entry["sample_id"],
                "track": entry.get("track", "default"),
                "mode": entry.get("mode", "short"),
                "committed_at": now,
            }
            added += 1
    write_json(ledger_path, ledger)
    print(
        json.dumps(
            {
                "ok": True,
                "added": added,
                "total_processed_books": len(ledger["processed_books"]),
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
    for path in inputs:
        items = load_json(path)
        if not isinstance(items, list):
            raise ValueError(f"Expected JSON array in {path}")
        for entry in items:
            if not isinstance(entry, dict):
                continue
            sid = str(entry["sample_id"])
            bucket = str(entry.get("bucket") or "未分类")
            track = str(entry.get("track") or "default")
            if isinstance(entry.get("units"), list):
                # Nested per-book format: [{sample_id, bucket, units: [{title, story, ...}]}]
                for u in entry["units"]:
                    rec: dict[str, Any] = {
                        "uid": f"U{uid:04d}",
                        "sample_id": sid,
                        "bucket": str(u.get("bucket") or bucket),
                        "track": str(u.get("track") or track),
                        "title": str(u["title"]).strip(),
                        "story": str(u["story"]).strip(),
                    }
                    if u.get("chapter_range"):
                        rec["chapter_range"] = str(u["chapter_range"]).strip()
                    units.append(rec)
                    uid += 1
            elif "title" in entry and "story" in entry:
                # Flat unit array format: [{sample_id, chapter_range?, bucket?, title, story}]
                rec = {
                    "uid": f"U{uid:04d}",
                    "sample_id": sid,
                    "bucket": bucket,
                    "track": track,
                    "title": str(entry["title"]).strip(),
                    "story": str(entry["story"]).strip(),
                }
                if entry.get("chapter_range"):
                    rec["chapter_range"] = str(entry["chapter_range"]).strip()
                units.append(rec)
                uid += 1
    if not units:
        raise ValueError("No extracted story units found in input files")
    write_json(Path(args.output), units)
    print(json.dumps({"ok": True, "units": len(units), "output": args.output}, ensure_ascii=False))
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


def validate_tree_structure(
    tree_data: dict[str, Any],
    raw_units: list[dict[str, Any]] | None = None,
    max_sub_size: int = 8,
    max_branch_children: int = 5,
) -> dict[str, Any]:
    errors: list[str] = []
    protos = tree_data.get("prototypes")
    tree = tree_data.get("tree")
    redirects = tree_data.get("redirects") or {}

    if not isinstance(protos, list) or not protos:
        errors.append("prototypes must be a non-empty list")
        return {"ok": False, "errors": errors}
    if not isinstance(tree, list) or not tree:
        errors.append("tree must be a non-empty list")
        return {"ok": False, "errors": errors}
    if not isinstance(redirects, dict):
        errors.append("redirects must be an object")
        redirects = {}

    proto_ids: list[str] = []
    seen_uids: list[str] = []
    for p in protos:
        pid = p.get("id")
        if not pid or not isinstance(pid, str):
            errors.append("prototype missing string id")
            continue
        proto_ids.append(pid)
        if not str(p.get("title") or "").strip():
            errors.append(f"{pid}: missing title")
        if not str(p.get("story") or "").strip():
            errors.append(f"{pid}: missing story")
        variants = p.get("variants")
        if variants is not None and (
            not isinstance(variants, list) or not all(isinstance(v, str) and v.strip() for v in variants)
        ):
            errors.append(f"{pid}: variants must be a list of non-empty strings")
        muids = p.get("member_uids") or []
        if not isinstance(muids, list):
            errors.append(f"{pid}: member_uids must be a list")
        else:
            seen_uids.extend(muids)

    dup_pids = [k for k, v in Counter(proto_ids).items() if v > 1]
    if dup_pids:
        errors.append(f"duplicate prototype ids: {dup_pids}")
    proto_id_set = set(proto_ids)

    # Check redirects: no cycles, targets exist, redirected old IDs not duplicated in prototypes
    for old_id, target_id in redirects.items():
        if old_id in proto_id_set:
            errors.append(f"redirect source '{old_id}' still exists in prototypes")
        try:
            final_id = resolve_redirect(old_id, redirects)
            if final_id not in proto_id_set:
                errors.append(f"redirect '{old_id}' -> '{final_id}' target does not exist")
        except ValueError as exc:
            errors.append(str(exc))

    # Check tree coverage & capacity diagnostics
    tree_pids: list[str] = []
    overloaded_subs: list[dict[str, Any]] = []
    overloaded_branches: list[dict[str, Any]] = []
    for br in tree:
        children = br.get("children") or []
        if len(children) > max_branch_children:
            overloaded_branches.append(
                {"branch_id": br.get("branch_id"), "name": br.get("name"), "sub_count": len(children)}
            )
        for sub in children:
            pids = sub.get("prototype_ids") or []
            tree_pids.extend(pids)
            if len(pids) > max_sub_size:
                overloaded_subs.append(
                    {
                        "branch_id": br.get("branch_id"),
                        "sub_id": sub.get("sub_id"),
                        "name": sub.get("name"),
                        "count": len(pids),
                    }
                )

    dup_tree_pids = [k for k, v in Counter(tree_pids).items() if v > 1]
    if dup_tree_pids:
        errors.append(f"prototype ids placed in multiple tree leaves: {dup_tree_pids}")
    tree_pid_set = set(tree_pids)
    missing_from_tree = sorted(proto_id_set - tree_pid_set)
    unknown_in_tree = sorted(tree_pid_set - proto_id_set)
    if missing_from_tree:
        errors.append(f"prototypes missing from tree: {missing_from_tree}")
    if unknown_in_tree:
        errors.append(f"tree references unknown prototype ids: {unknown_in_tree}")

    if raw_units is not None:
        raw_uid_set = {u["uid"] for u in raw_units}
        dup_uids = [k for k, v in Counter(seen_uids).items() if v > 1]
        if dup_uids:
            errors.append(f"duplicate member_uids across prototypes: {dup_uids[:10]}")
        seen_uid_set = set(seen_uids)
        missing_uids = sorted(raw_uid_set - seen_uid_set)
        unknown_uids = sorted(seen_uid_set - raw_uid_set)
        if missing_uids:
            errors.append(f"raw units missing from tree prototypes: {missing_uids[:10]}")
        if unknown_uids:
            errors.append(f"prototypes reference unknown raw uids: {unknown_uids[:10]}")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "prototype_count": len(proto_ids),
        "branch_count": len(tree),
        "sub_branch_count": sum(len(br.get("children") or []) for br in tree),
        "overloaded_sub_branches": overloaded_subs,
        "overloaded_main_branches": overloaded_branches,
    }


def cmd_verify(args: argparse.Namespace) -> int:
    tree_data = load_json(Path(args.tree))
    raw_units = load_json(Path(args.raw)) if args.raw else None
    result = validate_tree_structure(
        tree_data,
        raw_units=raw_units,
        max_sub_size=args.max_sub_size,
        max_branch_children=args.max_branch_children,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def compute_convergence(
    book_to_protos: dict[str, set[str]],
    step: int = 10,
    perms: int = 200,
    seed: int = 20261218,
) -> tuple[dict[str, float], dict[str, float]]:
    book_ids = sorted(book_to_protos.keys())
    n = len(book_ids)
    if n == 0:
        return {}, {}
    checkpoints = [c for c in range(step, n + 1, step)]
    if not checkpoints or checkpoints[-1] != n:
        checkpoints.append(n)
    rng = random.Random(seed)
    acc: dict[int, list[int]] = {c: [] for c in checkpoints}
    for _ in range(perms):
        order = book_ids[:]
        rng.shuffle(order)
        seen: set[str] = set()
        for i, sid in enumerate(order, 1):
            seen |= book_to_protos[sid]
            if i in acc:
                acc[i].append(len(seen))
    avg = {str(c): round(sum(v) / len(v), 1) for c, v in acc.items()}
    deltas: dict[str, float] = {}
    prev = 0.0
    for c in checkpoints:
        deltas[str(c)] = round(avg[str(c)] - prev, 1)
        prev = avg[str(c)]
    return avg, deltas


def cmd_render(args: argparse.Namespace) -> int:
    tree_data = load_json(Path(args.tree))
    raw_units = load_json(Path(args.raw))
    check = validate_tree_structure(tree_data, raw_units=raw_units)
    if not check["ok"]:
        print(json.dumps(check, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    raw_by_uid = {u["uid"]: u for u in raw_units}
    proto_by_id = {p["id"]: p for p in tree_data["prototypes"]}
    proto_to_branch: dict[str, tuple[str, str, str, str]] = {}
    branch_names: dict[str, str] = {}
    for br in tree_data["tree"]:
        branch_names[br["branch_id"]] = br["name"]
        for sub in br["children"]:
            for pid in sub["prototype_ids"]:
                proto_to_branch[pid] = (br["branch_id"], br["name"], sub["sub_id"], sub["name"])

    book_to_protos: dict[str, set[str]] = defaultdict(set)
    proto_to_books: dict[str, set[str]] = defaultdict(set)
    proto_to_buckets: dict[str, Counter[str]] = defaultdict(Counter)
    proto_to_tracks: dict[str, set[str]] = defaultdict(set)
    for p in tree_data["prototypes"]:
        pid = p["id"]
        for t in p.get("tracks") or []:
            proto_to_tracks[pid].add(str(t))
        for uid in p.get("member_uids") or []:
            u = raw_by_uid[uid]
            sid = u["sample_id"]
            book_to_protos[sid].add(pid)
            proto_to_books[pid].add(sid)
            proto_to_buckets[pid][u.get("bucket") or "未分类"] += 1
            if u.get("track"):
                proto_to_tracks[pid].add(str(u["track"]))

    avg_curve, deltas = compute_convergence(book_to_protos, step=args.curve_step)

    pair_counts: Counter[tuple[str, str]] = Counter()
    branch_pairs: Counter[tuple[str, str]] = Counter()
    for pids in book_to_protos.values():
        plist = sorted(pids)
        for i in range(len(plist)):
            for j in range(i + 1, len(plist)):
                pair_counts[(plist[i], plist[j])] += 1
        blist = sorted({proto_to_branch[pid][0] for pid in plist})
        for i in range(len(blist)):
            for j in range(i + 1, len(blist)):
                branch_pairs[(blist[i], blist[j])] += 1

    neighbors: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for (a, b), cnt in pair_counts.most_common():
        neighbors[a].append({"id": b, "title": proto_by_id[b]["title"], "co_books": cnt})
        neighbors[b].append({"id": a, "title": proto_by_id[a]["title"], "co_books": cnt})

    public_json = {
        "root_title": tree_data.get("root_title", "故事原型树"),
        "summary": {
            "books_count": len(book_to_protos),
            "raw_units_count": len(raw_units),
            "prototype_count": len(tree_data["prototypes"]),
            "compression_ratio": round(1 - len(tree_data["prototypes"]) / max(1, len(raw_units)), 3),
            "main_branches": len(tree_data["tree"]),
            "sub_branches": sum(len(br["children"]) for br in tree_data["tree"]),
            "convergence_curve": avg_curve,
            "marginal_new": deltas,
        },
        "tree": tree_data["tree"],
        "redirects": tree_data.get("redirects") or {},
        "prototypes": [
            {
                "id": p["id"],
                "title": p["title"],
                "story": p["story"],
                "variants": p.get("variants") or [],
                "tracks": sorted(proto_to_tracks[p["id"]]),
                "book_count": len(proto_to_books[p["id"]]),
                "buckets": dict(proto_to_buckets[p["id"]]),
                "co_occurs_with": neighbors[p["id"]][:4],
            }
            for p in tree_data["prototypes"]
        ],
    }
    write_json(Path(args.public_json), public_json)

    # Render Markdown report
    top_protos = sorted(tree_data["prototypes"], key=lambda p: (-len(proto_to_books[p["id"]]), p["id"]))
    md = [
        f"# {public_json['root_title']}",
        "",
        "## 一、规模与收敛曲线",
        "",
        f"- **覆盖书数**：{len(book_to_protos)} 本｜**原始单元**：{len(raw_units)} 条｜**规范原型**：{len(tree_data['prototypes'])} 条（去重率 {round((1 - len(tree_data['prototypes'])/max(1, len(raw_units)))*100, 1)}%）",
        f"- **树结构**：{len(tree_data['tree'])} 主枝 → {sum(len(br['children']) for br in tree_data['tree'])} 子枝",
        "",
        "| 累计书数 | 累计独立原型 | 区间新增 |",
        "|---:|---:|---:|",
    ]
    for ck, val in avg_curve.items():
        md.append(f"| {ck} 本 | {val} 条 | +{deltas[ck]} 条 |")

    md += [
        "",
        "## 二、高频原型 Top 10",
        "",
        "| 编号 | 复现书数 | 主枝 | 故事原型 |",
        "|---|---:|---|---|",
    ]
    for p in top_protos[:10]:
        bid, bname, _, _ = proto_to_branch[p["id"]]
        md.append(f"| `{p['id']}` | {len(proto_to_books[p['id']])} 本 | {bid} {bname} | {p['title']} |")

    md += [
        "",
        "## 三、真实同书共现",
        "",
        "| 原型 A | 原型 B | 同书共现数 |",
        "|---|---|---:|",
    ]
    for (pa, pb), cnt in pair_counts.most_common(10):
        md.append(f"| `{pa}` {proto_by_id[pa]['title']} | `{pb}` {proto_by_id[pb]['title']} | {cnt} 本 |")

    md += ["", "## 四、完整故事原型树", ""]
    for br in tree_data["tree"]:
        cnt_br = sum(len(sub["prototype_ids"]) for sub in br["children"])
        md.append(f"### `{br['branch_id']}` {br['name']}（{len(br['children'])} 子枝 / {cnt_br} 条）")
        md.append("")
        for sub in br["children"]:
            md.append(f"#### `{sub['sub_id']}` {sub['name']}")
            md.append("")
            for pid in sub["prototype_ids"]:
                p = proto_by_id[pid]
                bc = len(proto_to_books[pid])
                md.append(f"- **`{pid}` {p['title']}**〔{bc} 本复现〕")
                md.append(f"  > {p['story']}")
                for v in p.get("variants") or []:
                    md.append(f"  - 变体：{v}")
                co = neighbors[pid][:2]
                if co:
                    co_str = " · ".join(f"`{x['id']}` {x['title']}({x['co_books']}本)" for x in co)
                    md.append(f"  - 同书共现：{co_str}")
            md.append("")

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "ok": True,
                "public_json": args.public_json,
                "report": args.report,
                "overloaded_sub_branches": check["overloaded_sub_branches"],
            },
            ensure_ascii=False,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Deterministic helper for story-archetype-miner")
    sub = parser.add_subparsers(dest="command", required=True)

    p_sample = sub.add_parser("sample", help="Lossless stratified corpus sampling with ledger idempotency")
    p_sample.add_argument("--corpus-dir", required=True)
    p_sample.add_argument("--mode", choices=("short", "long"), default="short")
    p_sample.add_argument("--tag", default="")
    p_sample.add_argument("--category", default="")
    p_sample.add_argument("--track", default="")
    p_sample.add_argument("--min-chapters", type=int, default=0)
    p_sample.add_argument("--max-chapters", type=int, default=0)
    p_sample.add_argument("--chapters", default="", help="Optional chapter range for long mode, e.g. '1-30'")
    p_sample.add_argument("--chapters-per-batch", type=int, default=3)
    p_sample.add_argument("--max-batch-chars", type=int, default=25000)
    p_sample.add_argument("--limit", type=int, default=50)
    p_sample.add_argument("--batch-size", type=int, default=10)
    p_sample.add_argument("--id-prefix", default="B")
    p_sample.add_argument("--seed", type=int, default=20261218)
    p_sample.add_argument("--ledger", default="")
    p_sample.add_argument("--out-dir", required=True)
    p_sample.set_defaults(func=cmd_sample)

    p_plan = sub.add_parser("plan-long", help="Build line-number chapter index and plan full-chapter batches (zero truncation)")
    p_plan.add_argument("--source", default="", help="Path to full UTF-8 novel text")
    p_plan.add_argument("--normalize-out", default="", help="Optional path to write <br>/CRLF-normalized full text")
    p_plan.add_argument("--chapter-index", default="", help="Existing or output chapter_index.csv path")
    p_plan.add_argument("--chapters", default="", help="Optional contiguous chapter range, e.g. '1-30'")
    p_plan.add_argument("--chapters-per-batch", type=int, default=3)
    p_plan.add_argument("--max-batch-chars", type=int, default=25000)
    p_plan.add_argument("--output", "--out", dest="output", default="")
    p_plan.set_defaults(func=cmd_plan_long)

    p_commit = sub.add_parser("commit-ledger", help="Record processed book_ids into private ledger")
    p_commit.add_argument("--manifest", required=True)
    p_commit.add_argument("--ledger", required=True)
    p_commit.set_defaults(func=cmd_commit_ledger)

    p_merge = sub.add_parser("merge-extracted", help="Merge extracted batch files into raw.json")
    p_merge.add_argument("--inputs", nargs="+", required=True)
    p_merge.add_argument("--start-uid", type=int, default=1)
    p_merge.add_argument("--output", "--out", dest="output", required=True)
    p_merge.set_defaults(func=cmd_merge_extracted)

    p_verify = sub.add_parser("verify", help="Validate tree structure, IDs, redirects, and branch sizes")
    p_verify.add_argument("--tree", required=True)
    p_verify.add_argument("--raw", default="")
    p_verify.add_argument("--max-sub-size", type=int, default=8)
    p_verify.add_argument("--max-branch-children", type=int, default=5)
    p_verify.set_defaults(func=cmd_verify)

    p_render = sub.add_parser("render", help="Render public JSON and Markdown report with convergence & co-occurrence")
    p_render.add_argument("--tree", required=True)
    p_render.add_argument("--raw", required=True)
    p_render.add_argument("--public-json", required=True)
    p_render.add_argument("--report", required=True)
    p_render.add_argument("--curve-step", type=int, default=10)
    p_render.set_defaults(func=cmd_render)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
