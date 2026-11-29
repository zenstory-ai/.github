#!/usr/bin/env python3
"""Deterministic structural and prose-hygiene checker for Agent Skills.

Python 3.9+ standard library only. Read-only static analysis: checks SKILL.md
frontmatter, self-contained relative links, Markdown/HTML heading anchors,
file reachability (orphan detection), cross-skill bare path leaks, HTML comment
integrity, zero-width characters, concrete JSON fences, machine-local path
leaks, char/line attention budgets, prose hygiene, and Python AST portability.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import re
import sys
from collections import deque
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
EXTERNAL_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
URL_RE = re.compile(r"https?://\S+")
FENCE_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
INLINE_CODE_RE = re.compile(r"(`+)([^`]*?)\1")
HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
HTML_COMMENT_TOKEN_RE = re.compile(r"<!--|-->")
MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
HTML_ATTR_RE = re.compile(r"""\b(?:href|src)\s*=\s*["']([^"']+)["']""", re.I)
BACKTICK_PATH_RE = re.compile(
    r"`((?:(?:\.\./)+|(?:references|scripts|assets|templates|examples)/)[\w.,/*<>\{\}-]+)`"
)
BACKTICK_CMD_PATH_RE = re.compile(r"`((?:references|scripts|assets|templates|examples)/[\w./-]+)\s[^`]*`")
FENCE_PATH_RE = re.compile(r"(?<![\w/.-])((?:references|scripts|assets|templates|examples)/[\w.,/*<>\{\}-]+)")
BARE_SCRIPT_BT_RE = re.compile(r"`([A-Za-z0-9_.-]+\.(?:py|js|mjs|ts|tsx|sh))(?:\s[^`]*)?`")
BARE_MD_BT_RE = re.compile(r"`([\w.-]+\.md)`")
JS_REL_IMPORT_RE = re.compile(r"""(?:require\(\s*|from\s+)['"](\.[^'"]+)['"]""")
HEADING_RE = re.compile(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$")
LOCAL_USER_PATH_RE = re.compile(
    r"(?:file:///Users/(?!<|your\b|username\b|user\b)[A-Za-z0-9._-]+"
    r"|file:///home/(?!<|your\b|username\b|user\b)[A-Za-z0-9._-]+"
    r"|/Users/(?!<|your\b|username\b|user\b)[A-Za-z0-9._-]+/"
    r"|/home/(?!<|your\b|username\b|user\b)[A-Za-z0-9._-]+/"
    r"|[A-Za-z]:[/\\]Users[/\\](?!<|your\b|username\b|user\b)[A-Za-z0-9._-]+[/\\])"
)
ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200d\ufeff]")
JSON_PLACEHOLDER_RE = re.compile(r"(?<!:)//|/\*|\.\.\.|…|<[A-Za-z0-9_.\-/| ]+>|\{[A-Za-z_][A-Za-z0-9_.-]*\}")
DQ_SCALAR_RE = re.compile(r'^"((?:\\.|[^"\\])*)"\s*(?:#.*)?$')
SQ_SCALAR_RE = re.compile(r"^'((?:''|[^'])*)'\s*(?:#.*)?$")
JUMP_RE = re.compile(
    r"(?:见第\s*[0-9一二三四五六七八九十]+\s*[节章步段部分]"
    r"|按第\s*[0-9一二三四五六七八九十]+\s*[节章步段部分]"
    r"|详见(?:上文|下文|前文|后文)|见(?:上文|下文|前文|后文)|如前所述|(?:格式|字段)同上表)"
)
NOT_IS_RE = re.compile(r"(?:不是|并非)[^。！？；\n]{1,40}而是")
AI_TELL_RE = re.compile(r"(?:值得注意的是|需要注意的是|总而言之|综上所述|不难发现|众所周知|毋庸置疑)")
ANTI_EXAMPLE_MARKER_RE = re.compile(
    r"(?:❌|错误示例|反例写法|Bad\b|(?:^|[\s>*+-])(?:反例|改前|禁止句式|机械对比)[:：—\s*])"
)
PROHIBITION_LINE_RE = re.compile(r"(?:严禁|禁止)(?:写|使用|引用)")
SCARE_QUOTE_PAIR_RE = re.compile(r"“[^”\n]*”")
HOST_DOLLAR_SLUG_RE = re.compile(r"(?<![A-Za-z0-9_./\\])\$([a-z][a-z0-9]*(?:-[a-z0-9]+)+)\b")
DOTTED_STEP_RE = re.compile(r"(?:\b(?:Step|Phase|Stage)\s+\d+\.\d+\b|第\s*\d+\.\d+\s*[步节阶段])", re.I)
HEADING_TIMING_RE = re.compile(r"^ {0,3}#{2,6}\s+.*[（(][^）)]*(?:时填|时补|后补|阶段)[^）)]*[）)]")
DEAD_PLACEHOLDER_RE = re.compile(r"(?:\[在此填写[^\]\n]*\]|\[待补充\]|此处待填)")

TEXT_SCAN_EXTS = {
    ".md", ".html", ".htm", ".py", ".js", ".mjs", ".ts", ".tsx",
    ".sh", ".json", ".yaml", ".yml", ".txt", ".css",
}
TEMPLATE_TOKENS = ("*", "<", ">", "{", "}")
NON_ORPHAN_REL_PATHS = {"SKILL.md", "agents/openai.yaml", "VERSION"}
NON_TEXT_OPEN_RECEIVERS = {
    "webbrowser", "image", "tarfile", "zipfile", "gzip", "bz2", "lzma",
    "shelve", "dbm", "wave", "aifc", "sunau", "os", "cv2", "fitz",
    "pypdf", "sqlite3", "codecs", "urllib", "http", "ftplib", "smtplib",
}
DEFAULT_CHAR_ADVISORY_LIMIT = 14000
PY_LINE_ADVISORY_LIMIT = 1000
PY_FILE_COUNT_ADVISORY_LIMIT = 20


class HtmlIdCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.links: list[tuple[int, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line = self.getpos()[0]
        for key, val in attrs:
            if not val:
                continue
            k = key.lower()
            if k in {"id", "name"}:
                self.ids.add(val)
            if k in {"href", "src"}:
                self.links.append((line, val.strip()))


def _is_cjk(ch: str) -> bool:
    return ("\u4e00" <= ch <= "\u9fff") or ("\u3400" <= ch <= "\u4dbf") or ("\u3040" <= ch <= "\u30ff") or ("\uac00" <= ch <= "\ud7af")

def github_slug(heading: str) -> str:
    text = re.sub(r"<[^>]+>", "", re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", INLINE_CODE_RE.sub(r"\2", heading))).strip().lower()
    return "".join(
        ch if ((ch.isascii() and ch.isalnum()) or ch in {"-", "_"} or _is_cjk(ch)) else ("-" if ch.isspace() else "")
        for ch in text
    ).strip("-")

def strip_fences(lines: list[str]) -> list[tuple[int, str]]:
    out, in_fence, fence_char, fence_len = [], False, "", 0
    for lineno, raw in enumerate(lines, start=1):
        m = FENCE_RE.match(raw)
        if m:
            marker, info = m.group(2), m.group(3).strip()
            if not in_fence:
                in_fence, fence_char, fence_len = True, marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not info:
                in_fence = False
            continue
        if not in_fence:
            out.append((lineno, raw))
    return out

def collect_md_anchors(path: Path) -> set[str]:
    anchors, counts = set(), {}
    for _, raw in strip_fences(path.read_text(encoding="utf-8").splitlines()):
        m_head = HEADING_RE.match(raw)
        if not m_head:
            continue
        base = github_slug(m_head.group(1))
        if base:
            idx = counts.get(base, 0)
            counts[base] = idx + 1
            anchors.add(base if idx == 0 else f"{base}-{idx}")
    return anchors

def _parse_yaml_scalar(val: str, strip_unquoted_comment: bool = False) -> str:
    if m_dq := DQ_SCALAR_RE.match(val):
        return re.sub(r"\\(.)", r"\1", m_dq.group(1))
    if m_sq := SQ_SCALAR_RE.match(val):
        return m_sq.group(1).replace("''", "'")
    return re.sub(r"\s+#.*$", "", val).strip() if strip_unquoted_comment else val


def parse_frontmatter(skill_md: Path) -> tuple[dict[str, str], list[str], int]:
    errors: list[str] = []
    lines = skill_md.read_text(encoding="utf-8-sig").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, ["SKILL.md:1 missing opening YAML frontmatter '---'"], 0
    end_idx = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end_idx is None:
        return {}, ["SKILL.md:1 unclosed YAML frontmatter (missing closing '---')"], 0

    fields: dict[str, str] = {}
    current_key: str | None = None
    multiline_keys: set[str] = set()
    for lineno, raw in enumerate(lines[1:end_idx], start=2):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw[0].isspace():
            if current_key:
                multiline_keys.add(current_key)
                fields[current_key] = (fields[current_key] + " " + raw.strip()).strip()
            continue
        if ":" not in raw:
            errors.append(f"SKILL.md:{lineno} malformed frontmatter line: {raw!r}")
            continue
        key, val = (part.strip() for part in raw.split(":", 1))
        current_key = key
        if val and val[0] in {"|", ">"}:
            errors.append(
                f"SKILL.md:{lineno} '{key}' uses YAML block scalar ({val}); "
                "use a single-line string for cross-host compatibility"
            )
            fields[key] = ""
        else:
            fields[key] = _parse_yaml_scalar(val, strip_unquoted_comment=key in {"name", "user-invocable"})

    if "description" in multiline_keys:
        errors.append("SKILL.md frontmatter 'description' spans multiple lines; keep it single-line (<= 1024 chars)")
    if "metadata" in multiline_keys:
        errors.append("SKILL.md frontmatter 'metadata' spans multiple lines; use a single-line string/JSON")
    if "user-invocable" in fields and fields["user-invocable"].strip().lower() not in {"true", "false"}:
        errors.append(f"SKILL.md frontmatter 'user-invocable' must be 'true' or 'false', got {fields['user-invocable']!r}")
    return fields, errors, end_idx + 1


def clean_link_target(raw_target: str) -> str:
    t = raw_target.strip()
    return t[1:-1].strip() if (t.startswith("<") and t.endswith(">")) else (t.split(" ", 1)[0].strip() if " " in t else t)

def strip_html_comments_preserve_lines(text: str) -> str:
    return HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)

def check_html_comments(rel: str, lines: list[str]) -> list[str]:
    errs, open_line = [], None
    for lineno, raw in strip_fences(lines):
        for m in HTML_COMMENT_TOKEN_RE.finditer(INLINE_CODE_RE.sub("", raw)):
            if m.group(0) == "<!--":
                if open_line is not None:
                    errs.append(f"{rel}:{lineno} nested HTML comment '<!--' (previous opened at line {open_line})")
                else:
                    open_line = lineno
            elif open_line is not None:
                open_line = None
    if open_line is not None:
        errs.append(f"{rel}:{open_line} unclosed HTML comment '<!--' (missing closing '-->')")
    return errs

def check_json_fences(rel: str, lines: list[str]) -> list[str]:
    errs: list[str] = []
    buf: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_lang = ""
    fence_start = 0
    skip_fence = False
    prev_non_empty = ""
    for lineno, raw in enumerate(lines, start=1):
        m = FENCE_RE.match(raw)
        if m:
            marker, info = m.group(2), m.group(3).strip()
            if not in_fence:
                in_fence, fence_char, fence_len = True, marker[0], len(marker)
                fence_lang, fence_start, buf = (info.split()[0].lower() if info else ""), lineno, []
                skip_fence = bool(ANTI_EXAMPLE_MARKER_RE.search(prev_non_empty))
            elif marker[0] == fence_char and len(marker) >= fence_len and not info:
                if fence_lang == "json" and not skip_fence and (payload := "\n".join(buf).strip()):
                    try:
                        json.loads(payload)
                    except json.JSONDecodeError as exc:
                        if not JSON_PLACEHOLDER_RE.search(payload):
                            errs.append(f"{rel}:{fence_start} invalid ```json block: {exc.msg} (line {exc.lineno}, col {exc.colno})")
                in_fence, fence_lang, buf, skip_fence = False, "", [], False
            continue
        if in_fence:
            buf.append(raw)
        elif raw.strip():
            prev_non_empty = raw
    return errs

def check_zero_width_chars(rel: str, text: str) -> list[str]:
    errs: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for m in ZERO_WIDTH_RE.finditer(line):
            if m.group(0) == "\ufeff" and lineno == 1 and m.start() == 0:
                continue
            errs.append(f"{rel}:{lineno} contains zero-width invisible character (U+{ord(m.group(0)):04X})")
            break
    return errs


def extract_md_references(
    path: Path, skill_name: str
) -> tuple[list[tuple[int, str]], list[tuple[int, str]], list[str], list[str], list[str]]:
    lines = strip_html_comments_preserve_lines(path.read_text(encoding="utf-8")).splitlines()
    links, bt_paths, soft_paths, bare_scripts, bare_mds = [], [], [], [], []
    self_prefix_re = re.compile(rf"`{re.escape(skill_name)}/((?:references|scripts|assets|templates|examples)/[\w.,/*<>\{{\}}-]+)`")
    in_fence, fence_char, fence_len = False, "", 0
    for lineno, raw in enumerate(lines, start=1):
        m_f = FENCE_RE.match(raw)
        if m_f:
            marker, info = m_f.group(2), m_f.group(3).strip()
            if not in_fence:
                in_fence, fence_char, fence_len = True, marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not info:
                in_fence = False
            continue
        if in_fence:
            soft_paths.extend(m.group(1).rstrip(".,;:)") for m in FENCE_PATH_RE.finditer(raw))
            continue
        if not (ANTI_EXAMPLE_MARKER_RE.search(raw) or PROHIBITION_LINE_RE.search(raw)):
            for m in BACKTICK_PATH_RE.finditer(raw):
                cand = m.group(1).rstrip(".,;:)")
                if "..." not in cand:
                    bt_paths.append((lineno, cand))
            soft_paths.extend(m.group(1).rstrip(".,;:)") for m in self_prefix_re.finditer(raw))
            soft_paths.extend(m.group(1).rstrip(".,;:)") for m in BACKTICK_CMD_PATH_RE.finditer(raw))
            bare_scripts.extend(m.group(1) for m in BARE_SCRIPT_BT_RE.finditer(raw))
            bare_mds.extend(m.group(1) for m in BARE_MD_BT_RE.finditer(raw))
        no_code = INLINE_CODE_RE.sub("", raw)
        links.extend((lineno, clean_link_target(m.group(1))) for m in MD_LINK_RE.finditer(no_code))
        links.extend((lineno, m.group(1).strip()) for m in HTML_ATTR_RE.finditer(no_code))
    return links, bt_paths, soft_paths, bare_scripts, bare_mds


def _has_template_token(target: str) -> bool:
    return any(tok in target for tok in TEMPLATE_TOKENS)

def _mark_dir_files_reachable(
    src_rel: str, resolved_dir: Path, skill_dir: Path,
    all_files: dict[str, Path], adj: dict[str, set[str]], glob_pattern: str | None = None,
) -> None:
    if not resolved_dir.is_relative_to(skill_dir) or not resolved_dir.is_dir():
        return
    if glob_pattern is None and len(resolved_dir.relative_to(skill_dir).parts) < 2:
        return
    for f_rel, f_path in all_files.items():
        if f_path.is_relative_to(resolved_dir) and (
            glob_pattern is None or fnmatch.fnmatch(f_path.relative_to(resolved_dir).as_posix(), glob_pattern)
        ):
            adj.setdefault(src_rel, set()).add(f_rel)

def _handle_template_target(
    src_rel: str, src_path: Path, lineno: int, raw_target: str, skill_dir: Path,
    all_files: dict[str, Path], adj: dict[str, set[str]], errors: list[str] | None,
    allow_skill_root_fallback: bool,
) -> None:
    segments = [seg for seg in unquote(raw_target.partition("#")[0].split("?", 1)[0]).split("/") if seg]
    wild_idx = next((i for i, s in enumerate(segments) if _has_template_token(s)), None)
    if not wild_idx:
        return
    prefix, rest = "/".join(segments[:wild_idx]), "/".join(segments[wild_idx:])
    if prefix.startswith(".."):
        cand = (src_path.parent / prefix).resolve()
        if not cand.is_relative_to(skill_dir):
            if errors is not None:
                errors.append(f"{src_rel}:{lineno} path {raw_target!r} escapes skill directory (cross-skill path leak)")
            return
        resolved_dir = cand
    else:
        local_c, root_c = (src_path.parent / prefix).resolve(), (skill_dir / prefix).resolve()
        if local_c.is_relative_to(skill_dir) and local_c.is_dir():
            resolved_dir = local_c
        elif allow_skill_root_fallback and root_c.is_relative_to(skill_dir) and root_c.is_dir():
            resolved_dir = root_c
        else:
            return
    glob_pat = re.sub(r"\*{2,}", "*", re.sub(r"<[^>]+>|\{[^}]+\}", "*", rest))
    _mark_dir_files_reachable(src_rel, resolved_dir, skill_dir, all_files, adj, glob_pattern=glob_pat)

def _expr_escapes_skill_dir(node: ast.AST, file_depth: int, escaping_vars: set[str]) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            if sub.value == ".." or any(tok in sub.value for tok in ("../", "..\\", "/..", "\\..")):
                return True
        elif isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Attribute) and sub.value.attr == "parents":
            if isinstance(sub.slice, ast.Constant) and isinstance(sub.slice.value, int) and sub.slice.value > file_depth:
                return True
        elif isinstance(sub, ast.Attribute) and sub.attr == "parent":
            hops, cur = 0, sub
            while isinstance(cur, ast.Attribute) and cur.attr == "parent":
                hops, cur = hops + 1, cur.value
            if hops > file_depth + 1:
                return True
        elif isinstance(sub, ast.Name) and sub.id in escaping_vars:
            return True
    return False

def _is_text_mode(mode_node: ast.AST | None) -> bool:
    return mode_node is None or (isinstance(mode_node, ast.Constant) and isinstance(mode_node.value, str) and "b" not in mode_node.value)

def _is_subprocess_text_mode(kw_map: dict[str, ast.AST]) -> bool:
    return any(isinstance(kw_map.get(k), ast.Constant) and kw_map[k].value is True for k in ("text", "universal_newlines"))


def inspect_python_ast(
    rel: str, text: str, all_files: dict[str, Path], adj: dict[str, set[str]]
) -> list[str]:
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        return [f"{rel}:{exc.lineno or 1} Python syntax error (AST check skipped): {exc.msg}"]

    advisories: list[str] = []
    file_depth, parent_dir = len(Path(rel).parts) - 1, Path(rel).parent
    subprocess_mods, subprocess_funcs, escaping_vars = {"subprocess"}, set(), set()

    def _add_py_edge(base_dir: Path, mod: str) -> None:
        parts = [p for p in mod.split(".") if p]
        if not parts:
            return
        for i in range(1, len(parts) + 1):
            pkg_init = (base_dir / Path(*parts[:i]) / "__init__.py").as_posix()
            if pkg_init in all_files and pkg_init != rel:
                adj.setdefault(rel, set()).add(pkg_init)
        mod_file = (base_dir / Path(*parts)).with_suffix(".py").as_posix()
        if mod_file in all_files and mod_file != rel:
            adj.setdefault(rel, set()).add(mod_file)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "subprocess":
                    subprocess_mods.add(a.asname or a.name)
                _add_py_edge(parent_dir, a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module == "subprocess" and node.level == 0:
                subprocess_funcs.update(a.asname or a.name for a in node.names if a.name in {"run", "Popen", "check_output"})
            base_dir = parent_dir
            if node.level > 1:
                up = node.level - 1
                base_dir = parent_dir.parents[up - 1] if up <= len(parent_dir.parts) else Path(".")
            if node.module:
                _add_py_edge(base_dir, node.module)
                for a in node.names:
                    _add_py_edge(base_dir, f"{node.module}.{a.name}")
            else:
                for a in node.names:
                    _add_py_edge(base_dir, a.name)
        elif isinstance(node, ast.Assign) and _expr_escapes_skill_dir(node.value, file_depth, escaping_vars):
            escaping_vars.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
            if _expr_escapes_skill_dir(node.value, file_depth, escaping_vars):
                escaping_vars.add(node.target.id)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg is not None}
        has_encoding = "encoding" in kw_map or any(kw.arg is None for kw in node.keywords)
        if isinstance(node.func, ast.Name):
            if node.func.id == "open":
                mode_node = kw_map.get("mode", node.args[1] if len(node.args) >= 2 else None)
                if _is_text_mode(mode_node) and not has_encoding and len(node.args) < 4:
                    advisories.append(f"{rel}:{node.lineno} open() in text mode missing explicit encoding='utf-8'")
            elif node.func.id in subprocess_funcs and _is_subprocess_text_mode(kw_map) and not has_encoding:
                advisories.append(f"{rel}:{node.lineno} {node.func.id}(..., text=True) missing explicit encoding='utf-8'")
        elif isinstance(node.func, ast.Attribute):
            attr, recv = node.func.attr, node.func.value
            if attr == "open":
                recv_name = recv.id.lower() if isinstance(recv, ast.Name) else (recv.attr.lower() if isinstance(recv, ast.Attribute) else "")
                if recv_name not in NON_TEXT_OPEN_RECEIVERS:
                    mode_idx, enc_min = (1, 4) if (isinstance(recv, ast.Name) and recv.id == "io") else (0, 3)
                    mode_node = kw_map.get("mode", node.args[mode_idx] if len(node.args) > mode_idx else None)
                    if _is_text_mode(mode_node) and not has_encoding and len(node.args) < enc_min:
                        advisories.append(f"{rel}:{node.lineno} .open() in text mode missing explicit encoding='utf-8'")
            elif attr == "read_text" and not has_encoding and len(node.args) < 1:
                advisories.append(f"{rel}:{node.lineno} .read_text() missing explicit encoding='utf-8'")
            elif attr == "write_text" and not has_encoding and len(node.args) < 2:
                advisories.append(f"{rel}:{node.lineno} .write_text() missing explicit encoding='utf-8'")
            elif attr in {"run", "Popen", "check_output"} and isinstance(recv, ast.Name) and recv.id in subprocess_mods:
                if _is_subprocess_text_mode(kw_map) and not has_encoding:
                    advisories.append(f"{rel}:{node.lineno} subprocess.{attr}(..., text=True) missing explicit encoding='utf-8'")
            elif (
                attr in {"insert", "append"} and isinstance(recv, ast.Attribute)
                and recv.attr == "path" and isinstance(recv.value, ast.Name) and recv.value.id == "sys"
            ):
                arg_idx = 1 if attr == "insert" else 0
                if len(node.args) > arg_idx and _expr_escapes_skill_dir(node.args[arg_idx], file_depth, escaping_vars):
                    advisories.append(f"{rel}:{node.lineno} sys.path.{attr}() climbs outside skill directory")
    return advisories


def _collect_js_imports(rel: str, path: Path, text: str, skill_dir: Path, adj: dict[str, set[str]]) -> None:
    for m in JS_REL_IMPORT_RE.finditer(text):
        for suffix in ("", ".js", ".mjs", ".ts"):
            cand = (path.parent / f"{m.group(1)}{suffix}").resolve()
            if cand.is_relative_to(skill_dir) and cand.is_file():
                cand_rel = cand.relative_to(skill_dir).as_posix()
                if cand_rel in adj and cand_rel != rel:
                    adj.setdefault(rel, set()).add(cand_rel)
                break


def collect_sibling_skills(skill_dir: Path, extra_siblings: set[str] | None = None) -> set[str]:
    siblings = set(extra_siblings or ())
    if skill_dir.parent.is_dir():
        for child in skill_dir.parent.iterdir():
            if child.is_dir() and child.name != skill_dir.name and (child / "SKILL.md").is_file():
                siblings.add(child.name)
    siblings.discard(skill_dir.name)
    return siblings


def _check_char_budget(
    rel: str, non_ws: int, hard_limit: int | None, advice_msg: str, errors: list[str], advisories: list[str]
) -> None:
    if hard_limit is not None:
        if non_ws > hard_limit:
            errors.append(f"{rel} has {non_ws} non-ws chars (hard ceiling {hard_limit})")
    elif non_ws > DEFAULT_CHAR_ADVISORY_LIMIT:
        advisories.append(f"{rel} has {non_ws} non-ws chars (> {DEFAULT_CHAR_ADVISORY_LIMIT}); {advice_msg}")


def check_skill(
    skill_dir: Path,
    *,
    sibling_skills: set[str] | None = None,
    max_skill_chars: int | None = None,
    max_ref_chars: int | None = None,
    max_total_chars: int | None = None,
) -> dict[str, object]:
    skill_dir = skill_dir.resolve()
    errors: list[str] = []
    advisories: list[str] = []
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return {"skill": skill_dir.name, "path": str(skill_dir), "ok": False, "errors": ["missing SKILL.md"], "advisories": [], "metrics": {}}

    fm, fm_errors, fm_end_line = parse_frontmatter(skill_md)
    errors.extend(fm_errors)
    name, desc = fm.get("name", ""), fm.get("description", "")
    if not name:
        errors.append("SKILL.md frontmatter missing 'name'")
    else:
        if not SLUG_RE.fullmatch(name):
            errors.append(f"SKILL.md frontmatter name {name!r} must match ^[a-z0-9]+(-[a-z0-9]+)*$")
        if name != skill_dir.name:
            errors.append(f"SKILL.md frontmatter name {name!r} != directory name {skill_dir.name!r}")
    if not desc:
        errors.append("SKILL.md frontmatter missing non-empty 'description'")
    elif len(desc) > 1024:
        errors.append(f"SKILL.md frontmatter 'description' is {len(desc)} chars (limit 1024)")

    all_files: dict[str, Path] = {
        p.relative_to(skill_dir).as_posix(): p
        for p in sorted(skill_dir.rglob("*"))
        if not p.is_dir() and p.suffix.lower() not in {".pyc", ".pyo"}
        and not any(part.startswith(".") or part in {"__pycache__", "node_modules"} for part in p.relative_to(skill_dir).parts)
    }

    siblings = collect_sibling_skills(skill_dir, sibling_skills)
    cross_skill_re: re.Pattern[str] | None = None
    if siblings:
        sib_alt = "|".join(re.escape(s) for s in sorted(siblings, key=len, reverse=True))
        cross_skill_re = re.compile(
            rf"(?<![A-Za-z0-9_/:.-])(?:skills/(?:{sib_alt})/|(?<!/)(?:{sib_alt})/(?:SKILL\.md|references/|scripts/|assets/|templates/|examples/))"
        )
    known_alt = "|".join(re.escape(s) for s in sorted({skill_dir.name} | siblings, key=len, reverse=True))
    host_slash_re = re.compile(rf"(?<![A-Za-z0-9_./\\:-])/({known_alt})(?![A-Za-z0-9_./-])")

    md_anchor_cache: dict[Path, set[str]] = {}
    html_cache: dict[Path, HtmlIdCollector] = {}
    adj: dict[str, set[str]] = {rel: set() for rel in all_files}

    def get_html_info(target_path: Path) -> HtmlIdCollector:
        if target_path not in html_cache:
            parser = HtmlIdCollector()
            parser.feed(target_path.read_text(encoding="utf-8"))
            html_cache[target_path] = parser
        return html_cache[target_path]

    def validate_target(src_rel: str, src_path: Path, lineno: int, raw_target: str) -> None:
        if not raw_target or EXTERNAL_SCHEME_RE.match(raw_target):
            return
        if _has_template_token(raw_target):
            _handle_template_target(src_rel, src_path, lineno, raw_target, skill_dir, all_files, adj, errors, False)
            return
        path_part, sep, frag = raw_target.partition("#")
        frag = unquote(frag) if sep else ""
        if not path_part:
            target_file = src_path
        else:
            decoded = unquote(path_part.split("?", 1)[0])
            if src_path.suffix.lower() in {".html", ".htm"} and decoded.startswith("/"):
                local_asset = (src_path.parent / decoded.lstrip("/")).resolve()
                if local_asset.is_relative_to(skill_dir) and local_asset.exists():
                    if (t_rel := local_asset.relative_to(skill_dir).as_posix()) in adj:
                        adj.setdefault(src_rel, set()).add(t_rel)
                    return
            candidate = (src_path.parent / decoded).resolve()
            if not candidate.is_relative_to(skill_dir):
                errors.append(f"{src_rel}:{lineno} link {raw_target!r} escapes skill directory (cross-skill path leak)")
                return
            if not candidate.exists():
                errors.append(f"{src_rel}:{lineno} broken relative link {raw_target!r}")
                return
            if candidate.is_dir():
                if not (candidate / "SKILL.md").is_file():
                    _mark_dir_files_reachable(src_rel, candidate, skill_dir, all_files, adj)
                    return
                target_file = candidate / "SKILL.md"
            else:
                target_file = candidate
            if (t_rel := target_file.relative_to(skill_dir).as_posix()) in adj:
                adj.setdefault(src_rel, set()).add(t_rel)
        if frag:
            suf = target_file.suffix.lower()
            if suf == ".md":
                anchors = md_anchor_cache.setdefault(target_file, collect_md_anchors(target_file))
                if github_slug(frag) not in anchors and frag.lower() not in anchors:
                    errors.append(f"{src_rel}:{lineno} broken Markdown anchor '#{frag}' in {target_file.relative_to(skill_dir).as_posix()}")
            elif suf in {".html", ".htm"} and frag not in get_html_info(target_file).ids:
                errors.append(f"{src_rel}:{lineno} broken HTML id '#{frag}' in {target_file.relative_to(skill_dir).as_posix()}")

    file_metrics: list[dict[str, object]] = []
    total_md_non_ws_chars, py_file_count, py_max_lines, total_scare_quotes = 0, 0, 0, 0
    hits: dict[str, list[str]] = {k: [] for k in ("jump", "not_is", "ai_tell", "host", "dotted", "timing", "placeholder")}

    for rel, path in all_files.items():
        suffix = path.suffix.lower()
        text = path.read_text(encoding="utf-8") if suffix in TEXT_SCAN_EXTS else None
        if text is not None:
            errors.extend(check_zero_width_chars(rel, text))
            for lineno, line in enumerate(text.splitlines(), start=1):
                if LOCAL_USER_PATH_RE.search(line):
                    errors.append(f"{rel}:{lineno} contains machine-local user path: {line.strip()[:100]}")

        if suffix == ".py" and text is not None:
            py_file_count += 1
            n_py = len(text.splitlines())
            py_max_lines = max(py_max_lines, n_py)
            if n_py > PY_LINE_ADVISORY_LIMIT:
                advisories.append(f"{rel} has {n_py} lines (> {PY_LINE_ADVISORY_LIMIT}); consider splitting into cohesive modules")
            advisories.extend(inspect_python_ast(rel, text, all_files, adj))
        elif suffix in {".js", ".mjs", ".ts"} and text is not None:
            _collect_js_imports(rel, path, text, skill_dir, adj)

        if suffix == ".md" and text is not None:
            lines = text.splitlines()
            non_ws = len(re.sub(r"\s+", "", text))
            total_md_non_ws_chars += non_ws
            file_metrics.append({"path": rel, "lines": len(lines), "nonWsChars": non_ws})
            errors.extend(check_html_comments(rel, lines))
            errors.extend(check_json_fences(rel, lines))

            if rel == "SKILL.md":
                if len(lines) > 500:
                    errors.append(f"SKILL.md has {len(lines)} lines (hard ceiling 500)")
                elif len(lines) > 320:
                    advisories.append(f"SKILL.md has {len(lines)} lines; check if conditional details belong in references/")
                _check_char_budget(rel, non_ws, max_skill_chars, "check for long-line packing", errors, advisories)
            elif rel.startswith("references/"):
                _check_char_budget(rel, non_ws, max_ref_chars, "consider splitting or trimming", errors, advisories)

            links, bt_paths, soft_paths, bare_scripts, bare_mds = extract_md_references(path, skill_dir.name)
            for lineno, target in links:
                validate_target(rel, path, lineno, target)
            for bt_lineno, bt in bt_paths:
                if _has_template_token(bt):
                    _handle_template_target(rel, path, bt_lineno, bt, skill_dir, all_files, adj, errors, True)
                    continue
                local_c = (path.parent / bt).resolve()
                resolved_bt = local_c if (bt.startswith("../") or (local_c.is_relative_to(skill_dir) and local_c.exists())) else (skill_dir / bt).resolve()
                if not resolved_bt.is_relative_to(skill_dir):
                    errors.append(f"{rel}:{bt_lineno} backticked path {bt!r} escapes skill directory (cross-skill path leak)")
                elif not resolved_bt.exists():
                    errors.append(f"{rel}:{bt_lineno} broken backticked path {bt!r}")
                elif resolved_bt.is_dir():
                    _mark_dir_files_reachable(rel, resolved_bt, skill_dir, all_files, adj)
                elif resolved_bt.is_file():
                    bt_rel = resolved_bt.relative_to(skill_dir).as_posix()
                    if bt_rel in adj:
                        adj.setdefault(rel, set()).add(bt_rel)

            for sp in soft_paths:
                if _has_template_token(sp):
                    _handle_template_target(rel, path, 0, sp, skill_dir, all_files, adj, None, True)
                    continue
                for cand in ((path.parent / sp).resolve(), (skill_dir / sp).resolve()):
                    if cand.is_relative_to(skill_dir):
                        if cand.is_file() and cand.relative_to(skill_dir).as_posix() in adj:
                            adj.setdefault(rel, set()).add(cand.relative_to(skill_dir).as_posix())
                            break
                        if cand.is_dir():
                            _mark_dir_files_reachable(rel, cand, skill_dir, all_files, adj)
                            break
            for script_name in bare_scripts:
                if f"scripts/{script_name}" in adj:
                    adj.setdefault(rel, set()).add(f"scripts/{script_name}")
            for md_name in bare_mds:
                cand = (path.parent / md_name).resolve()
                if cand.is_relative_to(skill_dir) and cand.is_file():
                    md_rel = cand.relative_to(skill_dir).as_posix()
                    if md_rel in adj:
                        adj.setdefault(rel, set()).add(md_rel)

            last_was_anti = False
            for lineno, raw in strip_fences(strip_html_comments_preserve_lines(text).splitlines()):
                if (rel == "SKILL.md" and lineno <= fm_end_line) or not raw.lstrip():
                    continue
                is_bq = raw.lstrip().startswith(">")
                line_has_anti = bool(ANTI_EXAMPLE_MARKER_RE.search(raw))
                if is_bq and (last_was_anti or line_has_anti):
                    last_was_anti = True
                    continue
                if not is_bq:
                    last_was_anti = line_has_anti
                    if line_has_anti:
                        continue

                is_ban = bool(PROHIBITION_LINE_RE.search(raw))
                prose_raw = re.sub(r"^(?:\s*>\s*)+", "", raw) if is_bq else raw
                prose_no_urls = URL_RE.sub("", prose_raw)
                no_code = INLINE_CODE_RE.sub("", prose_no_urls)
                if not is_ban and cross_skill_re is not None:
                    for m_cross in cross_skill_re.finditer(prose_no_urls):
                        errors.append(f"{rel}:{lineno} cross-skill bare path leak {m_cross.group(0)!r}")
                if not is_ban and (HOST_DOLLAR_SLUG_RE.search(prose_no_urls) or host_slash_re.search(prose_no_urls)):
                    hits["host"].append(f"{rel}:{lineno}")
                for key, pat, target_str in (
                    ("jump", JUMP_RE, no_code), ("not_is", NOT_IS_RE, no_code), ("ai_tell", AI_TELL_RE, no_code),
                    ("dotted", DOTTED_STEP_RE, no_code), ("timing", HEADING_TIMING_RE, prose_raw),
                    ("placeholder", DEAD_PLACEHOLDER_RE, no_code),
                ):
                    if pat.search(target_str):
                        hits[key].append(f"{rel}:{lineno}")
                total_scare_quotes += len(SCARE_QUOTE_PAIR_RE.findall(no_code))
        elif suffix in {".html", ".htm"}:
            for lineno, target in get_html_info(path).links:
                validate_target(rel, path, lineno, target)

    if max_total_chars is not None and total_md_non_ws_chars > max_total_chars:
        errors.append(f"total Markdown non-ws chars is {total_md_non_ws_chars} (hard ceiling {max_total_chars})")
    if py_file_count > PY_FILE_COUNT_ADVISORY_LIMIT:
        advisories.append(f"skill has {py_file_count} Python files (> {PY_FILE_COUNT_ADVISORY_LIMIT}); check for module sprawl")

    visited: dict[str, int] = {"SKILL.md": 0}
    queue: deque[str] = deque(["SKILL.md"])
    while queue:
        cur = queue.popleft()
        for nxt in adj.get(cur, set()):
            if nxt not in visited:
                visited[nxt] = visited[cur] + 1
                queue.append(nxt)

    for rel in sorted(all_files):
        if rel in NON_ORPHAN_REL_PATHS or Path(rel).name.lower().startswith("license"):
            continue
        if rel not in visited:
            errors.append(f"orphan file {rel!r} is never linked or referenced from SKILL.md")
        elif visited[rel] > 2:
            advisories.append(f"{rel!r} is {visited[rel]} hops away from SKILL.md (prefer <= 2 hops)")

    for key, label in (
        ("jump", "cross-section jump phrases"), ("not_is", "mechanical '不是…而是…' contrast"),
        ("ai_tell", "AI-tell transition phrases"), ("host", "host-specific skill invocation prefix"),
        ("dotted", "dotted workflow step labels"), ("timing", "template heading workflow-timing annotation"),
        ("placeholder", "dead fill-in placeholders"),
    ):
        if hits[key]:
            advisories.append(f"{label} ({len(hits[key])}): {', '.join(hits[key][:8])}" + (" ..." if len(hits[key]) > 8 else ""))

    quote_per_k = round(total_scare_quotes * 1000.0 / max(1, total_md_non_ws_chars), 2)
    if quote_per_k > 3.0:
        advisories.append(f"curly double-quote density is {quote_per_k}/1k chars (> 3.0); check for unnecessary scare quotes")

    skill_md_metric = next((m for m in file_metrics if m["path"] == "SKILL.md"), {"lines": 0, "nonWsChars": 0})
    return {
        "skill": skill_dir.name, "path": str(skill_dir), "ok": len(errors) == 0,
        "errors": errors, "advisories": advisories,
        "metrics": {
            "fileCount": len(all_files), "mdFileCount": len(file_metrics),
            "pyFileCount": py_file_count, "pyMaxLines": py_max_lines,
            "skillMdLines": skill_md_metric["lines"], "skillMdNonWsChars": skill_md_metric["nonWsChars"],
            "totalMdNonWsChars": total_md_non_ws_chars, "crossSectionJumps": len(hits["jump"]),
            "notIsHits": len(hits["not_is"]), "aiTellHits": len(hits["ai_tell"]),
            "scareQuotesPer1kChars": quote_per_k, "files": file_metrics,
        },
    }


def discover_skills(targets: list[str]) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()

    def _add(p: Path) -> None:
        if p not in seen:
            seen.add(p)
            found.append(p)

    for raw in targets:
        p = Path(raw).resolve()
        if not p.exists():
            print(f"error: path does not exist: {raw}", file=sys.stderr)
            raise SystemExit(2)
        if (p / "SKILL.md").is_file():
            _add(p)
        elif p.is_file() and p.name == "SKILL.md":
            _add(p.parent)
        else:
            for marker in sorted(p.rglob("SKILL.md")):
                if not any(part.startswith(".") for part in marker.relative_to(p).parts):
                    _add(marker.parent.resolve())
    if not found:
        print("error: no skill directories containing SKILL.md found", file=sys.stderr)
        raise SystemExit(2)
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Static structure and prose-hygiene check for Agent Skills.")
    ap.add_argument("paths", nargs="+", help="Skill directory or parent skills/ root to inspect")
    ap.add_argument("--json", action="store_true", help="Emit JSON report")
    ap.add_argument("--max-skill-chars", type=int, default=None, help="Hard ceiling on SKILL.md non-ws chars")
    ap.add_argument("--max-ref-chars", type=int, default=None, help="Hard ceiling on each references/*.md non-ws chars")
    ap.add_argument("--max-total-chars", type=int, default=None, help="Hard ceiling on total Markdown non-ws chars")
    args = ap.parse_args(argv)

    skills = discover_skills(args.paths)
    all_names = {s.name for s in skills} if len(skills) > 1 else None
    results = [
        check_skill(
            s, sibling_skills=all_names,
            max_skill_chars=args.max_skill_chars, max_ref_chars=args.max_ref_chars, max_total_chars=args.max_total_chars,
        )
        for s in skills
    ]
    all_ok = all(bool(r["ok"]) for r in results)

    if args.json:
        print(json.dumps({"ok": all_ok, "skills": results}, ensure_ascii=False, indent=2))
        return 0 if all_ok else 1

    for r in results:
        status, m = ("PASS" if r["ok"] else "FAIL"), r["metrics"]
        print(
            f"[{status}] {r['skill']}  (files={m.get('fileCount', 0)}, SKILL.md={m.get('skillMdLines', 0)}L/{m.get('skillMdNonWsChars', 0)}c, "
            f"total_md={m.get('totalMdNonWsChars', 0)}c, py={m.get('pyFileCount', 0)}/{m.get('pyMaxLines', 0)}L, "
            f"jumps={m.get('crossSectionJumps', 0)}, not_is={m.get('notIsHits', 0)}, quotes/1k={m.get('scareQuotesPer1kChars', 0)})"
        )
        for err in r["errors"]:
            print(f"  ERROR: {err}")
        for adv in r["advisories"]:
            print(f"  WARN:  {adv}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
