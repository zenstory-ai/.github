#!/usr/bin/env python3
"""Drive ChatGPT GPT-6 Pro in any Chrome/Chromium browser via standard CDP.

Uses only Page/Input/Accessibility/DOM CDP methods (Runtime.* is explicitly
blocked) so it works reliably across Chrome/Chromium builds without relying on
JS injection or OCR screenshots.

Hard rules:
- Operate the Chat / 对话 / 對話 tab, never Work / 工作.
- Refuse to send unless the composer model button is 6 Pro / GPT-6 Pro / Pro.
- Read answers strictly from the latest assistant DOM container.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

CHATGPT_HOST = "chatgpt.com"
CHATGPT_URL = "https://chatgpt.com"
DEFAULT_LAUNCH_PORT = 9222
PROBE_PORTS = tuple(range(9222, 9230))
SIDEBAR_X = 280
MODEL_OK = ("6 pro", "gpt-6 pro", "6pro", "pro")
MODEL_PICKER = (
  "选择 ChatGPT 模型",
  "選擇 ChatGPT 模型",
  "Select model",
  "Choose model",
  "Choose ChatGPT model",
  "Select ChatGPT model",
)
MODEL_BAD = ("gpt-5", "astra", "terra", "luna", "sol", "轻度", "輕度")
POWER_ITEM = ("强度", "強度", "Power", "Intensity")
MODEL_MENU_ITEM = ("选择模型", "選擇模型", "Select model", "Choose model")
GPT6_RADIO = ("GPT-6",)
POWER_LEVELS = 6
SKIP_ANSWER_PREFIX = (
  "ChatGPT 可能会出错",
  "ChatGPT 可能會出錯",
  "ChatGPT can make mistakes",
  "很高兴见到你",
  "很高興見到你",
  "我们要处理什么",
  "我們要處理什麼",
)
SKIP_CHROME = {
  "ChatGPT",
  "Pro",
  "对话",
  "對話",
  "工作",
  "Chat",
  "Work",
  "6 Pro",
  "6",
  "Share",
  "分享",
  "Show more",
  "显示更多",
  "顯示更多",
  "Sources",
  "来源",
  "來源",
  "Pro thinking",
  "Pro 思考",
  "Thinking",
  "思考中",
  "Interacted with Files",
  "已与文件互动",
  "已與檔案互動",
}

TAB_CHAT = ("对话", "對話", "Chat")
TAB_WORK = ("工作", "Work")
COMPOSER = (
  "与 ChatGPT 对话",
  "與 ChatGPT 對話",
  "问 ChatGPT",
  "問 ChatGPT",
  "问问 ChatGPT",
  "問問 ChatGPT",
  "Chat with ChatGPT",
  "Ask ChatGPT",
  "Ask follow-up",
  "询问后续问题",
  "詢問後續問題",
  "跟进",
  "跟進",
)
SEND = ("发送提示", "发送", "傳送提示", "傳送", "Send prompt", "Send")
NEW_CHAT = ("新对话", "新對話", "New chat")
GENERATING = (
  "停止回答",
  "停止回应",
  "停止回應",
  "停止",
  "Stop",
  "Stop streaming",
  "Stop generating",
  "Stop answering",
)
THINKING_MARKS = ("pro 思考", "pro thinking", "思考中", "thinking")
THINKING_NOT_STATUS = ("thinking effort",)
WORK_MODAL = ("Meet ChatGPT Work", "认识 ChatGPT 工作", "認識 ChatGPT 工作")
WORK_MODAL_CLOSE = ("Close", "关闭", "關閉", "Close dialog")
WORK_MODAL_TRY = ("Try it", "试试看", "試試看")
MIN_ANSWER_CHARS = 80
SETTLE_SECONDS = 3.0
DEFAULT_ASK_TIMEOUT = 480

BROWSER_HINT_RE = re.compile(
  r"(?:google\s+chrome|chrome|chromium|brave|microsoft\s+edge|msedge|arc|vivaldi|opera)",
  re.IGNORECASE,
)
DEBUG_PORT_RE = re.compile(r"--remote-debugging-port=(\d+)")


class DriverError(RuntimeError):
  pass


@dataclass
class Node:
  role: str
  name: str
  x: float
  y: float
  w: float
  h: float
  checked: bool | None = None
  button_text: tuple[str, ...] = ()
  backend_id: int | None = None

  @property
  def cx(self) -> float:
    return self.x + self.w / 2

  @property
  def cy(self) -> float:
    return self.y + self.h / 2


def _val(obj: Any) -> Any:
  if isinstance(obj, dict):
    return obj.get("value", "")
  return obj


def _prop(node: dict, name: str) -> Any:
  for item in node.get("properties") or []:
    if item.get("name") == name:
      return _val(item.get("value"))
  return None


def _require_websockets() -> Any:
  try:
    import websockets
    return websockets
  except ImportError as exc:  # pragma: no cover
    raise DriverError("missing dependency: pip install websockets") from exc


def normalize_cdp_url(cdp_url: str | None = None, port: int | None = None) -> tuple[str, int | None]:
  if cdp_url:
    raw = cdp_url.strip().rstrip("/")
    if not raw.startswith(("http://", "https://")):
      raw = f"http://{raw}"
    parsed = urllib.parse.urlparse(raw)
    if not parsed.hostname:
      raise DriverError(f"invalid --cdp-url: {cdp_url!r}")
    return f"{parsed.scheme}://{parsed.netloc}", parsed.port
  if port is not None:
    if port <= 0 or port > 65535:
      raise DriverError(f"invalid --port: {port}")
    return f"http://127.0.0.1:{port}", port
  raise DriverError("either --cdp-url or --port is required")


def _extract_flag_value(command_line: str, flag: str) -> str | None:
  prefix = f"{flag}="
  try:
    tokens = shlex.split(command_line)
  except ValueError:
    tokens = command_line.split()
  for idx, token in enumerate(tokens):
    if token.startswith(prefix):
      return token[len(prefix):]
    if token == flag and idx + 1 < len(tokens):
      return tokens[idx + 1]
  return None


def parse_debug_processes(ps_output: str) -> list[dict[str, Any]]:
  """Extract main browser processes running with --remote-debugging-port."""
  seen_ports: set[int] = set()
  found: list[dict[str, Any]] = []
  for raw in ps_output.splitlines():
    line = raw.strip()
    if not line or "--type=" in line:
      continue
    match = DEBUG_PORT_RE.search(line)
    if not match:
      continue
    port = int(match.group(1))
    if port <= 0 or port in seen_ports:
      continue
    if not BROWSER_HINT_RE.search(line):
      continue
    seen_ports.add(port)
    found.append(
      {
        "port": port,
        "cdp_url": f"http://127.0.0.1:{port}",
        "user_data_dir": _extract_flag_value(line, "--user-data-dir"),
      }
    )
  found.sort(key=lambda item: item["port"])
  return found


def json_get(url: str, timeout: float = 5.0) -> Any:
  with urllib.request.urlopen(url, timeout=timeout) as resp:
    return json.loads(resp.read().decode())


def probe_cdp_endpoint(cdp_url: str, port: int | None = None, user_data_dir: str | None = None) -> dict[str, Any] | None:
  try:
    targets = json_get(f"{cdp_url}/json", timeout=1.5)
  except (urllib.error.URLError, TimeoutError, OSError, ValueError):
    return None
  if not isinstance(targets, list):
    return None
  version_info: dict[str, Any] = {}
  try:
    meta = json_get(f"{cdp_url}/json/version", timeout=1.5)
    if isinstance(meta, dict):
      version_info = meta
  except (urllib.error.URLError, TimeoutError, OSError, ValueError):
    pass
  pages = [t for t in targets if t.get("type") == "page"]
  chat_page = next((t for t in pages if CHATGPT_HOST in (t.get("url") or "")), None)
  return {
    "port": port,
    "cdp_url": cdp_url,
    "browser": version_info.get("Browser") or "",
    "user_data_dir": user_data_dir,
    "has_chatgpt": chat_page is not None,
    "url": (chat_page or {}).get("url") or "",
    "title": (chat_page or {}).get("title") or "",
    "page_count": len(pages),
  }


def discover_browsers() -> list[dict[str, Any]]:
  candidates: list[dict[str, Any]] = []
  seen_ports: set[int] = set()
  if os.name != "nt":
    try:
      ps_out = subprocess.check_output(["ps", "axww", "-o", "command="], text=True, encoding="utf-8", errors="replace")
    except (subprocess.CalledProcessError, FileNotFoundError):
      ps_out = ""
    for item in parse_debug_processes(ps_out):
      seen_ports.add(item["port"])
      candidates.append(item)
  for port in PROBE_PORTS:
    if port not in seen_ports:
      candidates.append({"port": port, "cdp_url": f"http://127.0.0.1:{port}", "user_data_dir": None})

  live: list[dict[str, Any]] = []
  for item in candidates:
    info = probe_cdp_endpoint(item["cdp_url"], port=item["port"], user_data_dir=item["user_data_dir"])
    if info is not None:
      live.append(info)
  live.sort(key=lambda row: (not row["has_chatgpt"], row["port"] or 0))
  return live


def resolve_endpoint(args: argparse.Namespace) -> tuple[str, int | None]:
  env_url = os.environ.get("CHATGPT_CDP_URL")
  env_port_raw = os.environ.get("CHATGPT_CDP_PORT")
  env_port = int(env_port_raw) if env_port_raw and env_port_raw.isdigit() else None

  if getattr(args, "cdp_url", None):
    return normalize_cdp_url(cdp_url=args.cdp_url)
  if getattr(args, "port", None) is not None:
    return normalize_cdp_url(port=args.port)
  if env_url:
    return normalize_cdp_url(cdp_url=env_url)
  if env_port is not None:
    return normalize_cdp_url(port=env_port)

  browsers = discover_browsers()
  chat_ready = [b for b in browsers if b["has_chatgpt"]]
  if len(chat_ready) == 1:
    return chat_ready[0]["cdp_url"], chat_ready[0]["port"]
  if len(chat_ready) > 1:
    ports = [b["port"] for b in chat_ready]
    raise DriverError(f"multiple ChatGPT Chrome ports found: {ports}; pass --port <PORT>")
  if len(browsers) == 1:
    return browsers[0]["cdp_url"], browsers[0]["port"]
  raise DriverError(
    "no Chrome CDP port found. Start Chrome with --remote-debugging-port=9222 "
    "(or run: chatgpt_cdp.py launch --port 9222) and open https://chatgpt.com."
  )


def find_chrome_binary(explicit: str | None = None) -> str:
  if explicit:
    if os.path.isfile(explicit):
      return explicit
    found = shutil.which(explicit)
    if found:
      return found
    raise DriverError(f"Chrome binary not found: {explicit}")
  if sys.platform == "darwin":
    mac_candidates = (
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
      "/Applications/Chromium.app/Contents/MacOS/Chromium",
      "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
      "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    )
    for path in mac_candidates:
      if os.path.isfile(path):
        return path
  elif sys.platform.startswith("win"):
    win_candidates = (
      os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
      os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
      os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    )
    for path in win_candidates:
      if os.path.isfile(path):
        return path
  for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
    found = shutil.which(name)
    if found:
      return found
  raise DriverError("Chrome executable not found; pass --chrome-bin <path> or launch Chrome manually")


def build_launch_command(chrome_bin: str, port: int, user_data_dir: str, url: str = CHATGPT_URL) -> list[str]:
  return [
    chrome_bin,
    f"--remote-debugging-port={port}",
    f"--user-data-dir={os.path.expanduser(user_data_dir)}",
    "--no-first-run",
    "--no-default-browser-check",
    url,
  ]


def launch_chrome(port: int, user_data_dir: str | None = None, chrome_bin: str | None = None, url: str = CHATGPT_URL) -> dict[str, Any]:
  cdp_url, _ = normalize_cdp_url(port=port)
  existing = probe_cdp_endpoint(cdp_url, port=port)
  if existing is not None:
    return {"ok": True, "already_running": True, **existing}

  binary = find_chrome_binary(chrome_bin)
  profile_dir = os.path.expanduser(user_data_dir or f"~/.chrome-chatgpt-{port}")
  os.makedirs(profile_dir, exist_ok=True)
  cmd = build_launch_command(binary, port, profile_dir, url=url)
  subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

  deadline = time.monotonic() + 20.0
  while time.monotonic() < deadline:
    info = probe_cdp_endpoint(cdp_url, port=port, user_data_dir=profile_dir)
    if info is not None:
      return {"ok": True, "already_running": False, "chrome_bin": binary, **info}
    time.sleep(0.5)
  raise DriverError(f"launched Chrome on :{port} but CDP did not become ready within 20s")


class Cdp:
  def __init__(self, ws: Any) -> None:
    self.ws = ws
    self.n = 0

  async def send(self, method: str, params: dict | None = None) -> dict:
    if method.startswith("Runtime."):
      raise DriverError(f"blocked CDP method: {method}")
    self.n += 1
    await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params or {}}))
    while True:
      raw = await self.ws.recv()
      msg = json.loads(raw)
      if msg.get("id") != self.n:
        continue
      if msg.get("error"):
        raise DriverError(f"{method}: {msg['error']}")
      return msg.get("result") or {}

  async def click(self, x: float, y: float) -> None:
    for kind, extra in (
      ("mouseMoved", {}),
      ("mousePressed", {"button": "left", "clickCount": 1}),
      ("mouseReleased", {"button": "left", "clickCount": 1}),
    ):
      await self.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, **extra})

  async def insert(self, text: str) -> None:
    await self.send("Input.insertText", {"text": text})

  async def key(self, key: str, code: str, vk: int, text: str | None = None, modifiers: int = 0) -> None:
    base = {"key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk, "modifiers": modifiers}
    await self.send("Input.dispatchKeyEvent", {"type": "rawKeyDown", **base})
    if text is not None:
      await self.send("Input.dispatchKeyEvent", {"type": "char", **base, "text": text, "unmodifiedText": text})
    await self.send("Input.dispatchKeyEvent", {"type": "keyUp", **base})

  async def nodes(self) -> list[Node]:
    await self.send("Accessibility.enable")
    await self.send("DOM.enable")
    tree = await self.send("Accessibility.getFullAXTree")
    out: list[Node] = []
    raw_nodes = tree.get("nodes") or []
    by_id = {n["nodeId"]: n for n in raw_nodes}
    button_text: dict[str, list[str]] = {}
    for raw in raw_nodes:
      if _val(raw.get("role")) != "StaticText":
        continue
      parent = by_id.get(raw.get("parentId"))
      while parent:
        if _val(parent.get("role")) == "button":
          button_text.setdefault(parent["nodeId"], []).append(str(_val(raw.get("name")) or ""))
          break
        parent = by_id.get(parent.get("parentId"))
    for raw in raw_nodes:
      role = str(_val(raw.get("role")) or "")
      name = str(_val(raw.get("name")) or "")
      bid = raw.get("backendDOMNodeId")
      if not bid:
        continue
      try:
        box = await self.send("DOM.getBoxModel", {"backendNodeId": bid})
      except DriverError:
        continue
      content = (box.get("model") or {}).get("content") or []
      if len(content) < 6:
        continue
      x1, y1, x2, _, _, y2 = content[:6]
      w, h = x2 - x1, y2 - y1
      if w <= 0 or h <= 0:
        continue
      checked = _prop(raw, "checked")
      if isinstance(checked, str):
        checked = checked.lower() in {"true", "mixed"}
      out.append(
        Node(
          role,
          name,
          float(x1),
          float(y1),
          float(w),
          float(h),
          checked if isinstance(checked, bool) else None,
          tuple(button_text.get(raw["nodeId"], [])),
          bid,
        )
      )
    return out


def find(nodes: list[Node], role: str | tuple[str, ...], name: str | tuple[str, ...], *, pred=None) -> Node | None:
  roles = (role,) if isinstance(role, str) else role
  names = (name,) if isinstance(name, str) else name
  hits = [n for n in nodes if n.role in roles and n.name in names]
  if pred:
    hits = [n for n in hits if pred(n)]
  if not hits:
    return None
  hits.sort(key=lambda n: (n.y, n.x))
  return hits[0]


def model_is_gpt6_pro(label: str | None) -> bool:
  if not label:
    return False
  compact = "".join(label.lower().split())
  return compact in {"".join(ok.split()) for ok in MODEL_OK}


def tab_state(nodes: list[Node]) -> str | None:
  conv = find(nodes, "radio", TAB_CHAT)
  work = find(nodes, "radio", TAB_WORK)
  if conv and conv.checked:
    return "Chat"
  if work and work.checked:
    return "Work"
  if conv and work:
    return "Chat" if conv.y <= work.y else "Work"
  if find(nodes, "textbox", COMPOSER):
    return "Chat"
  return None


def model_label(nodes: list[Node]) -> str | None:
  if tab_state(nodes) != "Chat":
    return None
  buttons = [n for n in nodes if n.role == "button" and n.x > SIDEBAR_X]
  for node in buttons:
    if model_is_gpt6_pro(node.name):
      return node.name
    if node.name in MODEL_PICKER:
      labels = [text.strip() for text in node.button_text if text.strip()]
      if labels:
        return " ".join(labels)
  for node in buttons:
    if any(bad in node.name.lower() for bad in MODEL_BAD) or node.name.startswith("GPT-"):
      return node.name
  return None


def is_generating(nodes: list[Node]) -> bool:
  if find(nodes, "button", GENERATING):
    return True
  for node in nodes:
    name = node.name.strip()
    lowered = name.lower()
    if node.role == "tooltip" or any(label in lowered for label in THINKING_NOT_STATUS):
      continue
    if node.role == "button" and any(mark in lowered for mark in THINKING_MARKS):
      return True
    if node.role == "StaticText" and len(name) < 40 and any(mark in lowered for mark in THINKING_MARKS):
      return True
  return False


async def collect_answer(cdp: Cdp) -> str:
  from html.parser import HTMLParser

  class Text(HTMLParser):
    def __init__(self) -> None:
      super().__init__()
      self.parts: list[str] = []
      self.skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
      if tag in ("script", "style"):
        self.skip += 1
      if tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "br"):
        self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
      if tag in ("script", "style"):
        self.skip = max(0, self.skip - 1)
      if tag in ("td", "th"):
        self.parts.append(" | ")

    def handle_data(self, data: str) -> None:
      if not self.skip:
        self.parts.append(data)

  doc = await cdp.send("DOM.getDocument", {"depth": 0})
  selected = await cdp.send(
    "DOM.querySelectorAll",
    {
      "nodeId": doc["root"]["nodeId"],
      "selector": '[data-message-author-role], [data-markdown-text-style="assistant-message"], [data-user-message-bubble="true"]',
    },
  )
  ids = selected.get("nodeIds", [])
  if not ids:
    return ""
  attrs_list = (await cdp.send("DOM.getAttributes", {"nodeId": ids[-1]})).get("attributes", [])
  attrs = dict(zip(attrs_list[::2], attrs_list[1::2]))
  if not (
    attrs.get("data-message-author-role") == "assistant"
    or attrs.get("data-markdown-text-style") == "assistant-message"
  ):
    return ""
  raw = await cdp.send("DOM.getOuterHTML", {"nodeId": ids[-1]})
  parser = Text()
  parser.feed(raw.get("outerHTML", ""))
  return "\n".join(x.strip() for x in "".join(parser.parts).splitlines() if x.strip())


def answer_looks_ready(answer: str) -> bool:
  return len(answer) >= MIN_ANSWER_CHARS


def read_question(args: argparse.Namespace) -> str:
  if args.question_file:
    with open(args.question_file, encoding="utf-8") as handle:
      return handle.read()
  return args.question or ""


def dump_status(nodes: list[Node], extra: dict | None = None) -> dict:
  payload = {
    "tab": tab_state(nodes),
    "model": model_label(nodes),
    "model_ok": model_is_gpt6_pro(model_label(nodes)),
    "generating": is_generating(nodes),
    "has_composer": find(nodes, "textbox", COMPOSER) is not None,
    "has_send": find(nodes, "button", SEND) is not None,
  }
  if extra:
    payload.update(extra)
  return payload


async def connect(cdp_url: str) -> tuple[Any, Cdp, str]:
  websockets = _require_websockets()
  try:
    targets = json_get(f"{cdp_url}/json")
  except urllib.error.URLError as exc:
    raise DriverError(f"CDP endpoint {cdp_url} not reachable") from exc
  page = next(
    (
      t
      for t in targets
      if t.get("type") == "page" and CHATGPT_HOST in (t.get("url") or "") and t.get("webSocketDebuggerUrl")
    ),
    None,
  )
  if not page:
    urls = [t.get("url") for t in targets if t.get("type") == "page"]
    raise DriverError(f"no chatgpt.com page on {cdp_url}; open tabs={urls}")
  ws = await websockets.connect(page["webSocketDebuggerUrl"], max_size=32 * 1024 * 1024)
  return ws, Cdp(ws), page.get("url") or ""


async def dismiss_work_modal(cdp: Cdp, nodes: list[Node]) -> list[Node]:
  names = " ".join(n.name for n in nodes)
  if not any(mark in names for mark in WORK_MODAL) and not find(nodes, "button", WORK_MODAL_TRY):
    return nodes
  closer = find(nodes, "button", WORK_MODAL_CLOSE)
  if closer:
    await cdp.click(closer.cx, closer.cy)
    await asyncio.sleep(0.8)
    return await cdp.nodes()
  return nodes


def picker_button(nodes: list[Node]) -> Node | None:
  return next(
    (n for n in nodes if n.role == "button" and n.x > SIDEBAR_X and n.name in MODEL_PICKER),
    None,
  ) or next(
    (
      n
      for n in nodes
      if n.role == "button"
      and n.x > SIDEBAR_X
      and ("GPT" in n.name or "6" in n.name or "模型" in n.name or "选择" in n.name or "選擇" in n.name)
    ),
    None,
  )


async def close_menus(cdp: Cdp) -> list[Node]:
  for _ in range(2):
    await cdp.key("Escape", "Escape", 27)
    await asyncio.sleep(0.4)
  await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 5, "y": 5})
  nodes = await cdp.nodes()
  box = find(nodes, "textbox", COMPOSER)
  if box and box.backend_id:
    await cdp.send("DOM.focus", {"backendNodeId": box.backend_id})
    await asyncio.sleep(0.3)
    nodes = await cdp.nodes()
  return nodes


async def select_pro(cdp: Cdp, nodes: list[Node]) -> list[Node]:
  btn = picker_button(nodes)
  if not btn:
    return nodes
  await cdp.click(btn.cx, btn.cy)
  await asyncio.sleep(0.8)
  menu = await cdp.nodes()

  pro = find(menu, ("menuitem", "menuitemradio", "button"), ("6 Pro", "GPT-6 Pro", "Pro"))
  if pro and pro.role != "button":
    await cdp.click(pro.cx, pro.cy)
    await asyncio.sleep(0.8)
    return await close_menus(cdp)

  models = find(menu, ("menuitem",), MODEL_MENU_ITEM)
  if models and any(bad in (model_label(nodes) or "").lower() for bad in MODEL_BAD):
    await cdp.click(models.cx, models.cy)
    await asyncio.sleep(0.8)
    menu = await cdp.nodes()
    gpt6 = find(menu, "menuitemradio", GPT6_RADIO)
    if gpt6 and not gpt6.checked:
      await cdp.click(gpt6.cx, gpt6.cy)
      await asyncio.sleep(0.8)
    nodes = await close_menus(cdp)
    btn = picker_button(nodes)
    if not btn:
      return nodes
    await cdp.click(btn.cx, btn.cy)
    await asyncio.sleep(0.8)
    menu = await cdp.nodes()

  slider = next((n for n in menu if n.role == "slider"), None)
  power = find(menu, ("menuitem",), POWER_ITEM)
  if slider:
    await cdp.send("DOM.focus", {"backendNodeId": slider.backend_id})
    await cdp.key("End", "End", 35)
  elif power and power.backend_id:
    await cdp.send("DOM.focus", {"backendNodeId": power.backend_id})
    for _ in range(POWER_LEVELS):
      await cdp.key("ArrowRight", "ArrowRight", 39)
      await asyncio.sleep(0.15)
  await asyncio.sleep(0.8)
  return await close_menus(cdp)


async def ensure_ready(cdp: Cdp, *, new_chat: bool) -> list[Node]:
  nodes = await dismiss_work_modal(cdp, await cdp.nodes())

  if find(nodes, "textbox", COMPOSER) is None:
    raise DriverError("ChatGPT composer not found; is the session logged in?")

  tab = tab_state(nodes)
  if tab != "Chat":
    conv = find(nodes, "radio", TAB_CHAT)
    if not conv:
      raise DriverError("Chat / 对话 tab not found")
    await cdp.click(conv.cx, conv.cy)
    await asyncio.sleep(1.0)
    nodes = await cdp.nodes()
    if tab_state(nodes) != "Chat":
      raise DriverError("failed to switch to Chat / 对话 tab")

  if new_chat:
    link = find(nodes, ("link", "button"), NEW_CHAT)
    if link:
      await cdp.click(link.cx, link.cy)
      await asyncio.sleep(1.1)
      nodes = await cdp.nodes()

  label = model_label(nodes)
  if not model_is_gpt6_pro(label):
    nodes = await select_pro(cdp, nodes)
    label = model_label(nodes)
    if not model_is_gpt6_pro(label):
      raise DriverError(
        f"model is {label!r}, not GPT-6 Pro. Stay on Chat / 对话 tab and select 6 Pro before sending."
      )
  return nodes


async def ask(cdp: Cdp, question: str, *, new_chat: bool, timeout: int, port_hint: str = "") -> dict:
  nodes = await ensure_ready(cdp, new_chat=new_chat)
  box = find(nodes, "textbox", COMPOSER)
  if not box:
    raise DriverError("composer textbox missing after ensure")
  await cdp.send("DOM.focus", {"backendNodeId": box.backend_id})
  await cdp.key("a", "KeyA", 65, modifiers=4 if sys.platform == "darwin" else 2)
  await cdp.insert(question)
  await asyncio.sleep(0.25)

  nodes = await cdp.nodes()
  label = model_label(nodes)
  if tab_state(nodes) != "Chat" or not model_is_gpt6_pro(label):
    raise DriverError(f"refusing to send: tab/model became {tab_state(nodes)!r}/{label!r}")
  send = find(nodes, "button", SEND)
  if not send:
    raise DriverError("send button (发送 / 傳送提示 / Send prompt) not found")
  await cdp.send("DOM.focus", {"backendNodeId": send.backend_id})
  await cdp.key("Enter", "Enter", 13, text="\r")

  deadline = time.monotonic() + timeout
  saw_generate = False
  quiet_since: float | None = None
  while time.monotonic() < deadline:
    await asyncio.sleep(1.5)
    nodes = await cdp.nodes()
    generating = is_generating(nodes)
    if generating:
      saw_generate = True
      quiet_since = None
      continue
    if not saw_generate:
      continue
    if quiet_since is None:
      quiet_since = time.monotonic()
      continue
    if time.monotonic() - quiet_since < SETTLE_SECONDS:
      continue
    answer = await collect_answer(cdp)
    if answer_looks_ready(answer):
      break
    if not answer and time.monotonic() - quiet_since >= 15:
      raise DriverError(
        "generation stopped but assistant extraction is empty; inspect --dom for UI changes, do not resend"
      )
  else:
    nodes = await cdp.nodes()
    answer = await collect_answer(cdp)
    still = is_generating(nodes)
    suffix = f" {port_hint}" if port_hint else ""
    hint = f"rerun: chatgpt_cdp.py answer{suffix}"
    raise DriverError(
      f"timed out waiting for GPT-6 Pro after {timeout}s; generating={still}. {hint}. partial={answer[:400]!r}"
    )

  return {
    "ok": True,
    "tab": "Chat",
    "model": model_label(nodes),
    "question": question,
    "answer": await collect_answer(cdp),
    "generating": is_generating(nodes),
  }


async def run(args: argparse.Namespace) -> dict:
  if args.cmd == "list":
    return {"ok": True, "browsers": discover_browsers()}
  if args.cmd == "launch":
    return launch_chrome(
      port=args.port or DEFAULT_LAUNCH_PORT,
      user_data_dir=args.user_data_dir,
      chrome_bin=args.chrome_bin,
      url=args.url,
    )

  cdp_url, port = resolve_endpoint(args)
  ws, cdp, url = await connect(cdp_url)
  meta = {"port": port, "cdp_url": cdp_url}
  try:
    if args.cmd == "discover":
      return {"ok": True, **meta, "url": url}
    if args.cmd == "inspect":
      if args.dom:
        doc = await cdp.send("DOM.getDocument", {"depth": 0})
        matches = await cdp.send("DOM.querySelectorAll", {"nodeId": doc["root"]["nodeId"], "selector": "main"})
        ids = matches.get("nodeIds", [])
        html = (await cdp.send("DOM.getOuterHTML", {"nodeId": ids[-1]})).get("outerHTML", "") if ids else ""
        return {"ok": True, **meta, "url": url, "main_html": html}
      nodes = await cdp.nodes()
      return {"ok": True, **meta, "url": url, "nodes": [vars(n) for n in nodes]}
    if args.cmd == "status":
      nodes = await cdp.nodes()
      return dump_status(nodes, {"ok": True, **meta, "url": url})
    if args.cmd == "ensure":
      nodes = await ensure_ready(cdp, new_chat=not args.keep_chat)
      return dump_status(nodes, {"ok": True, **meta, "ready": True})
    if args.cmd == "answer":
      nodes = await cdp.nodes()
      return dump_status(nodes, {"ok": True, **meta, "answer": await collect_answer(cdp)})
    if args.cmd == "ask":
      question = read_question(args)
      if not question:
        raise DriverError("ask requires --question or --question-file")
      hint = f"--port {port}" if port else f"--cdp-url {cdp_url}"
      result = await ask(cdp, question, new_chat=not args.keep_chat, timeout=args.timeout, port_hint=hint)
      result.update(meta)
      return result
    raise DriverError(f"unknown command {args.cmd}")
  finally:
    await ws.close()


def build_parser() -> argparse.ArgumentParser:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("cmd", choices=("list", "launch", "discover", "status", "ensure", "ask", "answer", "inspect"))
  parser.add_argument("--port", type=int, help="Chrome CDP port (e.g. 9222)")
  parser.add_argument("--cdp-url", help="Full Chrome CDP HTTP URL (e.g. http://127.0.0.1:9222)")
  parser.add_argument("--user-data-dir", help="launch only: persistent Chrome profile directory")
  parser.add_argument("--chrome-bin", help="launch only: explicit Chrome/Chromium binary path")
  parser.add_argument("--url", default=CHATGPT_URL, help="launch only: initial URL")
  parser.add_argument("--dom", action="store_true", help="inspect only: conversation main HTML")
  parser.add_argument("--question", help="ask only: inline question text")
  parser.add_argument("--question-file", help="ask only: read prompt from a UTF-8 file")
  parser.add_argument("--timeout", type=int, default=DEFAULT_ASK_TIMEOUT)
  parser.add_argument("--keep-chat", action="store_true", help="do not click New chat / 新对话")
  return parser


def main() -> int:
  args = build_parser().parse_args()
  try:
    payload = asyncio.run(run(args))
  except DriverError as exc:
    print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
    return 2
  print(json.dumps(payload, ensure_ascii=False, indent=2))
  return 0 if payload.get("ok", True) else 2


if __name__ == "__main__":
  sys.exit(main())
