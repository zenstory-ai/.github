import argparse
import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "skills" / "chatgpt-gpt6-pro" / "scripts" / "chatgpt_cdp.py"
SPEC = importlib.util.spec_from_file_location("chatgpt_cdp_generic", SCRIPT_PATH)
m = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = m
SPEC.loader.exec_module(m)


def node(role, name, x=500, y=350, w=100, h=30, checked=None, button_text=()):
    return m.Node(role, name, x, y, w, h, checked, button_text)


class ChromeDiscoveryTests(unittest.TestCase):
    def test_parse_debug_processes_extracts_chrome_and_ignores_subprocesses(self):
        ps_out = "\n".join(
            [
                '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --remote-debugging-port=9222 --user-data-dir=/tmp/p1 https://chatgpt.com',
                '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer --remote-debugging-port=9222',
                '/usr/bin/chromium --remote-debugging-port=9223 --user-data-dir "/tmp/my profile"',
                '/usr/bin/python3 server.py --remote-debugging-port=9999',
            ]
        )
        rows = m.parse_debug_processes(ps_out)
        self.assertEqual([r["port"] for r in rows], [9222, 9223])
        self.assertEqual(rows[0]["user_data_dir"], "/tmp/p1")
        self.assertEqual(rows[1]["user_data_dir"], "/tmp/my profile")

    def test_normalize_cdp_url_and_port(self):
        self.assertEqual(m.normalize_cdp_url(port=9222), ("http://127.0.0.1:9222", 9222))
        self.assertEqual(m.normalize_cdp_url(cdp_url="http://127.0.0.1:9333/"), ("http://127.0.0.1:9333", 9333))
        self.assertEqual(m.normalize_cdp_url(cdp_url="localhost:9444"), ("http://localhost:9444", 9444))
        with self.assertRaises(m.DriverError):
            m.normalize_cdp_url(port=0)

    def test_resolve_endpoint_precedence_and_multi_port_guard(self):
        args = argparse.Namespace(cdp_url=None, port=9225)
        self.assertEqual(m.resolve_endpoint(args), ("http://127.0.0.1:9225", 9225))

        args_auto = argparse.Namespace(cdp_url=None, port=None)
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(
                m,
                "discover_browsers",
                return_value=[{"port": 9222, "cdp_url": "http://127.0.0.1:9222", "has_chatgpt": True}],
            ):
                self.assertEqual(m.resolve_endpoint(args_auto), ("http://127.0.0.1:9222", 9222))

            with patch.object(
                m,
                "discover_browsers",
                return_value=[
                    {"port": 9222, "cdp_url": "http://127.0.0.1:9222", "has_chatgpt": True},
                    {"port": 9223, "cdp_url": "http://127.0.0.1:9223", "has_chatgpt": True},
                ],
            ):
                with self.assertRaises(m.DriverError) as ctx:
                    m.resolve_endpoint(args_auto)
                self.assertIn("9222", str(ctx.exception))
                self.assertIn("9223", str(ctx.exception))

        with patch.dict(os.environ, {"CHATGPT_CDP_PORT": "9228"}, clear=False):
            self.assertEqual(m.resolve_endpoint(args_auto), ("http://127.0.0.1:9228", 9228))

    def test_build_launch_command_and_reuse_running(self):
        cmd = m.build_launch_command("/usr/bin/google-chrome", 9222, "/tmp/prof")
        self.assertEqual(cmd[0], "/usr/bin/google-chrome")
        self.assertIn("--remote-debugging-port=9222", cmd)
        self.assertIn("--user-data-dir=/tmp/prof", cmd)
        self.assertEqual(cmd[-1], m.CHATGPT_URL)

        with patch.object(
            m,
            "probe_cdp_endpoint",
            return_value={"port": 9222, "cdp_url": "http://127.0.0.1:9222", "has_chatgpt": True},
        ):
            res = m.launch_chrome(9222)
            self.assertTrue(res["ok"])
            self.assertTrue(res["already_running"])


class ModelGateTests(unittest.TestCase):
    def test_new_picker_nested_label_all_locales(self):
        for composer, picker, chat_tab in [
            ("问 ChatGPT", "选择 ChatGPT 模型", "对话"),
            ("問 ChatGPT", "選擇 ChatGPT 模型", "對話"),
            ("Ask ChatGPT", "Select ChatGPT model", "Chat"),
        ]:
            nodes = [
                node("textbox", composer),
                node("button", picker, x=1100, button_text=("Pro",)),
                node("radio", chat_tab, y=26, checked=True),
            ]
            self.assertEqual(m.tab_state(nodes), "Chat")
            self.assertEqual(m.model_label(nodes), "Pro")
            self.assertTrue(m.dump_status(nodes)["model_ok"])

    def test_picker_label_split_into_text_runs(self):
        nodes = [
            node("textbox", "問問 ChatGPT"),
            node("button", "選擇 ChatGPT 模型", x=1100, button_text=("6", " ", "Pro")),
            node("radio", "對話", y=26, checked=True),
            node("radio", "工作", y=26, checked=False),
        ]
        self.assertEqual(m.model_label(nodes), "6 Pro")
        self.assertTrue(m.model_is_gpt6_pro(m.model_label(nodes)))

    def test_overlapping_answer_text_and_plan_badge_rejected(self):
        nodes = [
            node("textbox", "Ask ChatGPT"),
            node("button", "Select model", button_text=("Astra",)),
            node("StaticText", "Pro"),
        ]
        self.assertFalse(m.dump_status(nodes)["model_ok"])
        self.assertIsNone(m.model_label([node("textbox", "Ask ChatGPT"), node("StaticText", "Pro")]))
        self.assertIsNone(m.model_label([node("textbox", "Ask ChatGPT"), node("menuitem", "Pro")]))

    def test_exact_labels_only_and_work_tab_rejected(self):
        for label in ("Pro", "6 Pro", "GPT-6 Pro", "6Pro"):
            self.assertTrue(m.model_is_gpt6_pro(label), label)
        for label in (None, "Pro plan", "GPT-5 Pro", "GPT-6 Astra", "Sol", "Not 6 Pro"):
            self.assertFalse(m.model_is_gpt6_pro(label), label)

        work_nodes = [node("textbox", "Ask ChatGPT"), node("button", "Pro"), node("radio", "Work", checked=True)]
        self.assertFalse(m.dump_status(work_nodes)["model_ok"])

    def test_stop_send_and_thinking_effort_aliases(self):
        self.assertTrue(m.is_generating([node("button", "停止回答")]))
        self.assertTrue(m.is_generating([node("button", "停止")]))
        self.assertTrue(
            m.dump_status([node("textbox", "问 ChatGPT"), node("button", "Pro"), node("button", "发送")])["has_send"]
        )
        idle_nodes = [
            node("textbox", "Ask ChatGPT"),
            node("tooltip", "Thinking effort ⌃⇧M"),
            node("StaticText", "Thinking effort"),
        ]
        self.assertFalse(m.is_generating(idle_nodes))
        self.assertTrue(m.is_generating([node("StaticText", "Pro thinking")]))
        self.assertTrue(m.is_generating([node("StaticText", "思考中")]))


class FakeAxCdp:
    def __init__(self, snapshots):
        self.snapshots = list(snapshots)
        self.actions = []

    async def nodes(self):
        return self.snapshots.pop(0) if len(self.snapshots) > 1 else self.snapshots[0]

    async def click(self, x, y):
        self.actions.append(("click", round(x), round(y)))

    async def key(self, key, code, vk, text=None, modifiers=0):
        self.actions.append(("key", key))

    async def send(self, method, params=None):
        self.actions.append((method, (params or {}).get("backendNodeId")))
        return {}


class SelectProTests(unittest.TestCase):
    def setUp(self):
        self.sleep = m.asyncio.sleep

        async def fast(_):
            return None

        m.asyncio.sleep = fast

    def tearDown(self):
        m.asyncio.sleep = self.sleep

    def test_power_slider_set_to_max_without_clicking_centre(self):
        instant = [node("textbox", "问 ChatGPT"), node("button", "选择 ChatGPT 模型", x=1100, button_text=("即时",))]
        menu = [node("menuitem", "强度", x=980, y=719, w=200, h=26), node("menuitem", "选择模型", x=1068, y=691)]
        opened = menu + [m.Node("slider", "", 1069, 721, 22, 22, None, (), 77)]
        pro = [node("textbox", "问 ChatGPT"), node("button", "选择 ChatGPT 模型", x=1100, button_text=("Pro",))]
        cdp = FakeAxCdp([opened, pro])
        nodes = m.asyncio.run(m.select_pro(cdp, instant))
        self.assertEqual(m.model_label(nodes), "Pro")
        self.assertIn(("DOM.focus", 77), cdp.actions)
        self.assertIn(("key", "End"), cdp.actions)
        self.assertNotIn(("click", 1080, 732), cdp.actions)

    def test_english_power_item_uses_arrow_keys(self):
        instant = [node("textbox", "Ask ChatGPT"), node("button", "Select ChatGPT model", x=1100, button_text=("Instant",))]
        menu = [m.Node("menuitem", "Power", 1013, 400, 246, 32, None, (), 41), node("menuitem", "Select model", x=1120, y=365)]
        pro = [node("textbox", "Ask ChatGPT"), node("button", "Select ChatGPT model", x=1100, button_text=("Pro",))]
        cdp = FakeAxCdp([menu, pro])
        nodes = m.asyncio.run(m.select_pro(cdp, instant))
        self.assertEqual(m.model_label(nodes), "Pro")
        self.assertIn(("DOM.focus", 41), cdp.actions)
        self.assertEqual(cdp.actions.count(("key", "ArrowRight")), m.POWER_LEVELS)

    def test_wrong_model_switches_to_gpt6_first(self):
        sol = [node("textbox", "Ask ChatGPT"), node("button", "Select ChatGPT model", x=1100, button_text=("GPT-5.6 Sol",))]
        menu = [node("menuitem", "Power", x=980, y=740, w=200, h=26), node("menuitem", "Select model", x=1041, y=712)]
        radios = [
            node("menuitemradio", "GPT-6", x=990, y=692, checked=False),
            node("menuitemradio", "GPT-5.6 Sol", x=990, y=721, checked=True),
        ]
        after_model = [node("textbox", "Ask ChatGPT"), node("button", "Select ChatGPT model", x=1100, button_text=("Instant",))]
        with_slider = menu + [m.Node("slider", "", 1069, 741, 22, 22, None, (), 5)]
        pro = [node("textbox", "Ask ChatGPT"), node("button", "Select ChatGPT model", x=1100, button_text=("Pro",))]
        cdp = FakeAxCdp([menu, radios, after_model, with_slider, pro])
        nodes = m.asyncio.run(m.select_pro(cdp, sol))
        self.assertEqual(m.model_label(nodes), "Pro")
        self.assertIn(("click", 1040, 707), cdp.actions)
        self.assertIn(("key", "End"), cdp.actions)


class FakeDomCdp:
    def __init__(self, entries):
        self.entries = entries
        self.read_ids = []

    async def send(self, method, params=None):
        if method == "DOM.getDocument":
            return {"root": {"nodeId": 1}}
        if method == "DOM.querySelectorAll":
            assert '[data-markdown-text-style="assistant-message"]' in params["selector"]
            assert '[data-user-message-bubble="true"]' in params["selector"]
            return {"nodeIds": list(range(10, 10 + len(self.entries)))}
        attrs, html = self.entries[params["nodeId"] - 10]
        if method == "DOM.getAttributes":
            return {"attributes": [v for kv in attrs.items() for v in kv]}
        if method == "DOM.getOuterHTML":
            self.read_ids.append(params["nodeId"])
            return {"outerHTML": html}
        raise AssertionError(method)


class AnswerAndRuntimeGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_runtime_methods_are_blocked(self):
        cdp = m.Cdp(None)
        with self.assertRaises(m.DriverError):
            await cdp.send("Runtime.evaluate", {"expression": "1+1"})

    async def test_enter_and_select_all_events(self):
        cdp = m.Cdp(None)
        cdp.send = AsyncMock(return_value={})
        await cdp.key("Enter", "Enter", 13, text="\r")
        events = [call.args[1] for call in cdp.send.await_args_list]
        self.assertEqual([e["type"] for e in events], ["rawKeyDown", "char", "keyUp"])
        self.assertEqual(events[1]["text"], "\r")

    async def test_reads_latest_assistant_only_and_rejects_stale_answer(self):
        cdp = FakeDomCdp(
            [
                ({"data-markdown-text-style": "assistant-message"}, "<div>old answer</div>"),
                ({"data-user-message-bubble": "true"}, "<div>new question</div>"),
                (
                    {"data-markdown-text-style": "assistant-message"},
                    "<div><p>New <strong>answer</strong></p><table><tr><td>A</td><td>B</td></tr></table></div>",
                ),
            ]
        )
        answer = await m.collect_answer(cdp)
        self.assertIn("New answer", answer)
        self.assertIn("A | B |", answer)
        self.assertNotIn("old answer", answer)
        self.assertEqual(cdp.read_ids, [12])

        waiting = FakeDomCdp(
            [
                ({"data-message-author-role": "assistant"}, "<div>old answer</div>"),
                ({"data-user-message-bubble": "true"}, "<div>new question</div>"),
            ]
        )
        self.assertEqual(await m.collect_answer(waiting), "")
        self.assertEqual(waiting.read_ids, [])


if __name__ == "__main__":
    unittest.main()
