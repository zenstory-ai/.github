from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "skills" / "skill-polish" / "scripts" / "skill_check.py"

spec = importlib.util.spec_from_file_location("skill_check", SCRIPT_PATH)
assert spec and spec.loader
skill_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(skill_check)


class SkillCheckTests(unittest.TestCase):
    def test_all_shared_skills_pass_structural_checks(self) -> None:
        manifest = json.loads((REPO_ROOT / ".clawhub" / "publish.json").read_text(encoding="utf-8"))
        expected = sorted(Path(item["path"]).name for item in manifest["skills"])
        skills = skill_check.discover_skills([str(REPO_ROOT / "skills")])
        self.assertEqual([p.name for p in skills], expected)
        for sdir in skills:
            report = skill_check.check_skill(sdir)
            self.assertTrue(report["ok"], f"{sdir.name} errors: {report['errors']}")

    def test_guards_bite_on_common_skill_defects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "demo-skill"
            (sdir / "references").mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                "---\n"
                "name: demo-skill\n"
                "description: |\n"
                "  multiline block scalar\n"
                "---\n\n"
                "# Demo\n\n"
                "See [missing](references/missing.md), [bad anchor](references/ref.md#nope), "
                "[bad html](references/view.html#missing-id), and [escape](../outside.md).\n"
                "Local leak: /Users/alice/secret/project\n",
                encoding="utf-8",
            )
            (sdir / "references" / "ref.md").write_text("# Real Heading\n", encoding="utf-8")
            (sdir / "references" / "view.html").write_text(
                '<!doctype html><section id="present"></section>', encoding="utf-8"
            )
            (sdir / "references" / "orphan.md").write_text("# Unreferenced\n", encoding="utf-8")

            report = skill_check.check_skill(sdir)
            self.assertFalse(report["ok"])
            joined = "\n".join(report["errors"])
            self.assertIn("YAML block scalar", joined)
            self.assertIn("broken relative link 'references/missing.md'", joined)
            self.assertIn("broken Markdown anchor '#nope'", joined)
            self.assertIn("broken HTML id '#missing-id'", joined)
            self.assertIn("escapes skill directory", joined)
            self.assertIn("machine-local user path", joined)
            self.assertIn("orphan file 'references/orphan.md'", joined)

    def test_backtick_paths_slug_hyphens_and_html_comments(self) -> None:
        self.assertEqual(skill_check.github_slug("A - B"), "a---b")
        self.assertEqual(skill_check.github_slug("① 新版评分表"), "新版评分表")
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "bt-check"
            (sdir / "references").mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                "---\n"
                "name: bt-check\n"
                "description: 单行说明。\n"
                "---\n\n"
                "# Title\n\n"
                "Valid anchor [ok](references/guide.md#a---b).\n"
                "Broken backtick `references/ghost.md` and escaping `../leak.md`.\n"
                "Windows forward-slash path C:/Users/bob/work/file.txt\n"
                "<!-- [commented broken link](references/ignored.md) -->\n",
                encoding="utf-8",
            )
            (sdir / "references" / "guide.md").write_text("## A - B\n", encoding="utf-8")
            report = skill_check.check_skill(sdir)
            self.assertFalse(report["ok"])
            joined = "\n".join(report["errors"])
            self.assertNotIn("guide.md#a---b", joined)
            self.assertNotIn("ignored.md", joined)
            self.assertIn("broken backticked path 'references/ghost.md'", joined)
            self.assertIn("backticked path '../leak.md' escapes skill directory", joined)
            self.assertIn("machine-local user path", joined)

    def test_prose_advisories_detect_jumps_and_not_is_outside_anti_examples(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "clean-check"
            sdir.mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                "---\n"
                "name: clean-check\n"
                "description: 单行说明。\n"
                "---\n\n"
                "# 标题\n\n"
                "详细规则见第 4 节，输出字段同上表。对比改前改后可知，目标不是堆砌辞藻，而是讲清事实。\n"
                "> 普通引用块里也不是摆设，而是需要被正常扫描。\n\n"
                "- ❌ **改前**：\n"
                "  > 反例引用块里不是真正文，而是反面示范，详见上文。\n",
                encoding="utf-8",
            )
            report = skill_check.check_skill(sdir)
            self.assertTrue(report["ok"])
            self.assertEqual(report["metrics"]["crossSectionJumps"], 1)
            self.assertEqual(report["metrics"]["notIsHits"], 2)

    def test_frontmatter_edge_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ok_dir = Path(tmp) / "fm-ok"
            ok_dir.mkdir()
            (ok_dir / "SKILL.md").write_text(
                '---\n'
                'name: "fm-ok"  # inline comment\n'
                'description: "Single line with # hash" # trailing comment\n'
                'user-invocable: True # boolean ok\n'
                'metadata: \'{"version": "1.0"}\' # single-line metadata\n'
                '---\n\n# OK\n',
                encoding="utf-8",
            )
            ok_rep = skill_check.check_skill(ok_dir)
            self.assertTrue(ok_rep["ok"], ok_rep["errors"])

            bad_dir = Path(tmp) / "fm-bad"
            bad_dir.mkdir()
            (bad_dir / "SKILL.md").write_text(
                "---\n"
                "name: fm-bad\n"
                "description: > inline text after folded marker\n"
                "user-invocable: maybe\n"
                "metadata:\n"
                "  author: alice\n"
                "---\n\n# Bad\n",
                encoding="utf-8",
            )
            bad_rep = skill_check.check_skill(bad_dir)
            self.assertFalse(bad_rep["ok"])
            joined = "\n".join(bad_rep["errors"])
            self.assertIn("YAML block scalar", joined)
            self.assertIn("'metadata' spans multiple lines", joined)
            self.assertIn("'user-invocable' must be 'true' or 'false'", joined)

    def test_orphan_fixes_glob_template_subdir_and_bare_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "reach-check"
            (sdir / "references" / "genres").mkdir(parents=True)
            (sdir / "references" / "packs").mkdir(parents=True)
            (sdir / "references" / "tpl").mkdir(parents=True)
            (sdir / "scripts").mkdir(parents=True)
            (sdir / "agents").mkdir(parents=True)
            (sdir / "assets").mkdir(parents=True)

            (sdir / "SKILL.md").write_text(
                "---\nname: reach-check\ndescription: Single line.\n---\n\n"
                "# Reach\n\n"
                "- Globs: `references/genres/*.md`\n"
                "- Templates: `references/packs/<name>.md`\n"
                "- Dir link: [templates](references/tpl/)\n"
                "- Bare scripts: `probe.py` and `helper.js` (also prose mention `unrelated.py`)\n"
                "- Asset view: [viewer](assets/index.html)\n",
                encoding="utf-8",
            )
            (sdir / "references" / "genres" / "玄幻.md").write_text("# 玄幻\n", encoding="utf-8")
            (sdir / "references" / "packs" / "alpha.md").write_text("# Alpha\n", encoding="utf-8")
            (sdir / "references" / "tpl" / "card.md").write_text("# Card\n", encoding="utf-8")
            (sdir / "references" / "real-orphan.md").write_text("# Orphan\n", encoding="utf-8")
            (sdir / "scripts" / "probe.py").write_text(
                "from pkg.helper import run\nfrom pkg import util\nprint('ok')\n", encoding="utf-8"
            )
            (sdir / "scripts" / "pkg" / "sub").mkdir(parents=True)
            (sdir / "scripts" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
            (sdir / "scripts" / "pkg" / "helper.py").write_text("from .sub import leaf\ndef run(): pass\n", encoding="utf-8")
            (sdir / "scripts" / "pkg" / "util.py").write_text("X = 1\n", encoding="utf-8")
            (sdir / "scripts" / "pkg" / "sub" / "__init__.py").write_text("", encoding="utf-8")
            (sdir / "scripts" / "pkg" / "sub" / "leaf.py").write_text("Y = 2\n", encoding="utf-8")
            (sdir / "scripts" / "helper.js").write_text("console.log('ok');\n", encoding="utf-8")
            (sdir / "agents" / "openai.yaml").write_text("interface: {}\n", encoding="utf-8")
            (sdir / "assets" / "index.html").write_text('<script src="/app.js"></script>\n', encoding="utf-8")
            (sdir / "assets" / "app.js").write_text("console.log(1);\n", encoding="utf-8")

            rep = skill_check.check_skill(sdir)
            self.assertFalse(rep["ok"])
            self.assertEqual(rep["errors"], ["orphan file 'references/real-orphan.md' is never linked or referenced from SKILL.md"])

    def test_cross_skill_bare_path_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            alpha = root / "alpha-skill"
            beta = root / "beta-skill"
            alpha.mkdir(parents=True)
            beta.mkdir(parents=True)
            (beta / "SKILL.md").write_text("---\nname: beta-skill\ndescription: Beta.\n---\n# Beta\n", encoding="utf-8")
            (alpha / "SKILL.md").write_text(
                "---\nname: alpha-skill\ndescription: Alpha.\n---\n\n"
                "# Alpha\n\n"
                "Two leaks on one line: `skills/beta-skill/references/guide.md` and `beta-skill/scripts/run.py`\n"
                "Leak three: beta-skill/SKILL.md\n"
                "Allowed URL: https://github.com/org/repo/blob/main/skills/beta-skill/SKILL.md\n"
                "- ❌ 反例：不要写 beta-skill/references/foo.md\n",
                encoding="utf-8",
            )
            rep = skill_check.check_skill(alpha)
            self.assertFalse(rep["ok"])
            self.assertEqual(len(rep["errors"]), 3, rep["errors"])
            self.assertTrue(all("cross-skill bare path leak" in e for e in rep["errors"]))

    def test_html_comments_and_zero_width_leaks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "comment-zw"
            (sdir / "scripts").mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                "\ufeff---\nname: comment-zw\ndescription: Test.\n---\n\n"
                "# Title\n\n"
                "Inline code `<!--` is fine. Script `scripts/app.mjs`.\n"
                "```html\n<!-- unclosed inside fence is fine\n```\n"
                "Zero\u200bwidth leak here.\n"
                "<!-- outer <!-- nested -->\n"
                "<!-- dangling unclosed comment\n",
                encoding="utf-8",
            )
            (sdir / "scripts" / "app.mjs").write_text("const s = 'mid\ufeffbom';\n", encoding="utf-8")
            rep = skill_check.check_skill(sdir)
            self.assertFalse(rep["ok"])
            joined = "\n".join(rep["errors"])
            self.assertIn("nested HTML comment", joined)
            self.assertIn("unclosed HTML comment", joined)
            self.assertIn("U+200B", joined)
            self.assertIn("scripts/app.mjs:1 contains zero-width invisible character (U+FEFF)", joined)
            # Leading BOM at SKILL.md byte 0 must NOT trigger zero-width or frontmatter errors
            self.assertNotIn("SKILL.md:1 contains zero-width", joined)
            self.assertNotIn("missing opening YAML frontmatter", joined)
            self.assertNotIn("missing 'name'", joined)
            self.assertNotIn("missing non-empty 'description'", joined)

            bom_ok = Path(tmp) / "bom-ok"
            bom_ok.mkdir()
            (bom_ok / "SKILL.md").write_text(
                "\ufeff---\nname: bom-ok\ndescription: Clean BOM file.\n---\n\n# Clean\n",
                encoding="utf-8",
            )
            bom_rep = skill_check.check_skill(bom_ok)
            self.assertTrue(bom_rep["ok"], bom_rep["errors"])

    def test_json_fence_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "json-fence"
            sdir.mkdir()
            (sdir / "SKILL.md").write_text(
                "---\nname: json-fence\ndescription: Test JSON fences.\n---\n\n"
                "```json\n"
                '{"url": "https://example.com", "ok": true}\n'
                "```\n\n"
                "```json\n"
                '{\n  "name": <skill-name>,\n  // placeholder comment\n  "items": [...]\n}\n'
                "```\n\n"
                "```json\n"
                '{"broken": 1,}\n'
                "```\n",
                encoding="utf-8",
            )
            rep = skill_check.check_skill(sdir)
            self.assertFalse(rep["ok"])
            self.assertEqual(len(rep["errors"]), 1, rep["errors"])
            self.assertIn("invalid ```json block", rep["errors"][0])

    def test_expanded_local_path_extensions_and_file_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "ext-scan"
            (sdir / "scripts").mkdir(parents=True)
            (sdir / "assets").mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                "---\nname: ext-scan\ndescription: Scan extra extensions.\n---\n\n"
                "Uses `scripts/mod.ts`, `assets/style.css`, and `assets/note.txt`.\n",
                encoding="utf-8",
            )
            (sdir / "scripts" / "mod.ts").write_text("export const u = 'file:///Users/alice';\n", encoding="utf-8")
            (sdir / "assets" / "style.css").write_text("/* file:///home/bob/theme */\n", encoding="utf-8")
            (sdir / "assets" / "note.txt").write_text("Path /Users/charlie/work\n", encoding="utf-8")
            rep = skill_check.check_skill(sdir)
            self.assertFalse(rep["ok"])
            joined = "\n".join(rep["errors"])
            self.assertIn("scripts/mod.ts:1 contains machine-local user path", joined)
            self.assertIn("assets/style.css:1 contains machine-local user path", joined)
            self.assertIn("assets/note.txt:1 contains machine-local user path", joined)

    def test_cli_char_budget_hard_ceilings_and_soft_advisories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "budget-skill"
            (sdir / "references").mkdir(parents=True)
            big_line = "a" * 14500
            (sdir / "SKILL.md").write_text(
                f"---\nname: budget-skill\ndescription: Budget test.\n---\n\nSee [ref](references/big.md).\n{big_line}\n",
                encoding="utf-8",
            )
            (sdir / "references" / "big.md").write_text(f"# Big\n{big_line}\n", encoding="utf-8")

            # Without CLI hard caps: soft advisories only, ok=True
            soft_rep = skill_check.check_skill(sdir)
            self.assertTrue(soft_rep["ok"])
            adv_joined = "\n".join(soft_rep["advisories"])
            self.assertIn("SKILL.md has", adv_joined)
            self.assertIn("references/big.md has", adv_joined)

            # With CLI hard caps: hard errors, exit code 1
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = skill_check.main([
                    "--json", "--max-skill-chars", "10000", "--max-ref-chars", "10000",
                    "--max-total-chars", "15000", str(sdir),
                ])
            self.assertEqual(rc, 1)
            payload = json.loads(buf.getvalue())
            self.assertFalse(payload["ok"])
            err_joined = "\n".join(payload["skills"][0]["errors"])
            self.assertIn("SKILL.md has", err_joined)
            self.assertIn("references/big.md has", err_joined)
            self.assertIn("total Markdown non-ws chars", err_joined)

    def test_prose_hygiene_new_advisories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "demo-hygiene"
            sdir.mkdir()
            (sdir / "SKILL.md").write_text(
                "---\nname: demo-hygiene\ndescription: Hygiene test.\n---\n\n"
                "# Title\n\n"
                "Safe tokens: $HOME $SKILL_DIR $1 $100 $var /verify-email /path/to /demo-hygiene.md https://example.com/demo-hygiene\n"
                "Host leaks: `$prose-gap-polish` and /demo-hygiene\n"
                "Dotted steps: Step 1.5 and Phase 2.1 and 第 2.1 步\n"
                "## 架构设计（Stage 2 时填）\n"
                "Placeholder: [在此填写结论] 以及 [待补充] 和 此处待填\n",
                encoding="utf-8",
            )
            rep = skill_check.check_skill(sdir)
            self.assertTrue(rep["ok"], rep["errors"])
            adv = "\n".join(rep["advisories"])
            self.assertIn("host-specific skill invocation prefix (1): SKILL.md:9", adv)
            self.assertIn("dotted workflow step labels (1): SKILL.md:10", adv)
            self.assertIn("template heading workflow-timing annotation (1): SKILL.md:11", adv)
            self.assertIn("dead fill-in placeholders (1): SKILL.md:12", adv)

    def test_python_ast_portability_and_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "py-ast"
            (sdir / "scripts").mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                "---\nname: py-ast\ndescription: Python AST checks.\n---\n\n"
                "Runs `scripts/tool.py` and `scripts/big.py`.\n",
                encoding="utf-8",
            )
            (sdir / "scripts" / "tool.py").write_text(
                "import subprocess, sys, webbrowser\n"
                "from pathlib import Path\n"
                "from subprocess import Popen\n"
                "open('a.txt')\n"
                "open('b.bin', 'rb')\n"
                "open('c.txt', 'w', encoding='utf-8')\n"
                "webbrowser.open('https://example.com')\n"
                "p = Path('x.txt')\n"
                "p.open('r')\n"
                "p.read_text()\n"
                "p.write_text('hi')\n"
                "p.read_text(encoding='utf-8')\n"
                "subprocess.run(['echo', 'hi'], text=True)\n"
                "subprocess.run(['echo', 'hi'], text=True, encoding='utf-8')\n"
                "Popen(['echo'], universal_newlines=True)\n"
                "sys.path.insert(0, str(Path(__file__).resolve().parent))\n"
                "sys.path.insert(0, str(Path(__file__).resolve().parents[2]))\n"
                "sys.path.append('../shared')\n",
                encoding="utf-8",
            )
            (sdir / "scripts" / "big.py").write_text("\n".join(["x = 1"] * 1005) + "\n", encoding="utf-8")

            rep = skill_check.check_skill(sdir)
            self.assertTrue(rep["ok"], rep["errors"])
            self.assertEqual(rep["metrics"]["pyFileCount"], 2)
            self.assertEqual(rep["metrics"]["pyMaxLines"], 1005)
            adv = "\n".join(rep["advisories"])
            self.assertIn("scripts/tool.py:4 open() in text mode missing explicit encoding='utf-8'", adv)
            self.assertIn("scripts/tool.py:9 .open() in text mode missing explicit encoding='utf-8'", adv)
            self.assertIn("scripts/tool.py:10 .read_text() missing explicit encoding='utf-8'", adv)
            self.assertIn("scripts/tool.py:11 .write_text() missing explicit encoding='utf-8'", adv)
            self.assertIn("scripts/tool.py:13 subprocess.run(..., text=True) missing explicit encoding='utf-8'", adv)
            self.assertIn("scripts/tool.py:15 Popen(..., text=True) missing explicit encoding='utf-8'", adv)
            self.assertIn("scripts/tool.py:17 sys.path.insert() climbs outside skill directory", adv)
            self.assertIn("scripts/tool.py:18 sys.path.append() climbs outside skill directory", adv)
            self.assertIn("scripts/big.py has 1005 lines (> 1000)", adv)
            # Ensure clean calls did NOT trigger false advisories
            for safe_line in (":5 ", ":6 ", ":7 ", ":12 ", ":14 ", ":16 "):
                self.assertNotIn(f"scripts/tool.py{safe_line}", adv)

    def test_discover_skills_exits_2_on_cli_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = str(Path(tmp) / "does-not-exist")
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm1:
                    skill_check.discover_skills([missing])
            self.assertEqual(cm1.exception.code, 2)
            self.assertIn("path does not exist", err_buf.getvalue())

            empty_dir = Path(tmp) / "empty"
            empty_dir.mkdir()
            err_buf2 = io.StringIO()
            with contextlib.redirect_stderr(err_buf2):
                with self.assertRaises(SystemExit) as cm2:
                    skill_check.discover_skills([str(empty_dir)])
            self.assertEqual(cm2.exception.code, 2)
            self.assertIn("no skill directories", err_buf2.getvalue())


if __name__ == "__main__":
    unittest.main()
