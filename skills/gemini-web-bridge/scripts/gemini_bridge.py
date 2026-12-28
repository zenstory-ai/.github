#!/usr/bin/env python3
"""Local loopback bridge server + CLI for the Gemini Web Bridge Chrome MV3 extension.

Zero CDP, zero --remote-debugging-port, zero modified browser:
- Normal Google Chrome profiles load `extension/` as an unpacked MV3 extension.
- Each profile's background service worker connects to ws://127.0.0.1:18765/ws.
- CLI commands:
    gemini_bridge.py serve [--port 18765] [--sock /tmp/gemini-web-bridge.sock] [--profiles-file map.json]
    gemini_bridge.py list
    gemini_bridge.py status   [--profile NAME] [--model MODEL] [--thinking LEVEL]
    gemini_bridge.py ensure   [--profile NAME] [--model MODEL] [--thinking LEVEL] [--search | --no-search] [--keep-chat]
    gemini_bridge.py ask      [--profile NAME] --question-file prompt.md [--model MODEL] [--thinking LEVEL] [--search | --no-search] [--keep-chat] [--timeout 900]
    gemini_bridge.py answer   [--profile NAME]
    gemini_bridge.py inspect  [--profile NAME] [--dom]
    gemini_bridge.py navigate [--profile NAME] [--url https://gemini.google.com/app]
    gemini_bridge.py reload_ext [--profile NAME]
    gemini_bridge.py set_alias  [--profile NAME] --alias ALIAS

Only `serve` requires `websockets` (`pip install websockets`); all CLI subcommands use the Python standard library.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_WS_HOST = "127.0.0.1"
DEFAULT_WS_PORT = int(os.environ.get("GEMINI_BRIDGE_PORT", "18765"))
DEFAULT_SOCK = os.environ.get(
    "GEMINI_BRIDGE_SOCK",
    str(Path(tempfile.gettempdir()) / "gemini-web-bridge.sock"),
)
DEFAULT_PROFILES_FILE = os.environ.get(
    "GEMINI_BRIDGE_PROFILES_FILE",
    str(Path.home() / ".config" / "gemini-web-bridge" / "profiles.json"),
)
DEFAULT_ASK_TIMEOUT = 900


def load_email_profile_map(profiles_file: str | None = None) -> dict[str, str]:
    """Load optional email -> alias mapping from JSON file and/or GEMINI_BRIDGE_PROFILES env var."""
    mapping: dict[str, str] = {}

    file_candidate = profiles_file or DEFAULT_PROFILES_FILE
    if file_candidate:
        path = Path(file_candidate).expanduser()
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for k, v in data.items():
                        if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip():
                            mapping[k.strip().lower()] = v.strip()
            except (OSError, json.JSONDecodeError) as exc:
                print(f"[bridge] warning: failed to load profiles file {path}: {exc}", file=sys.stderr)

    env_raw = os.environ.get("GEMINI_BRIDGE_PROFILES", "").strip()
    if env_raw:
        if env_raw.startswith("{"):
            try:
                data = json.loads(env_raw)
                if isinstance(data, dict):
                    for k, v in data.items():
                        if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip():
                            mapping[k.strip().lower()] = v.strip()
            except json.JSONDecodeError as exc:
                print(f"[bridge] warning: invalid GEMINI_BRIDGE_PROFILES JSON: {exc}", file=sys.stderr)
        else:
            for pair in env_raw.split(","):
                if "=" not in pair:
                    continue
                email, alias = pair.split("=", 1)
                if email.strip() and alias.strip():
                    mapping[email.strip().lower()] = alias.strip()

    return mapping


def resolve_profile_name(
    email: str,
    alias: str,
    client_id: str,
    email_map: dict[str, str] | None = None,
) -> str:
    if alias:
        return alias
    low = (email or "").strip().lower()
    if email_map and low in email_map:
        return email_map[low]
    if "@" in low:
        return low.split("@", 1)[0]
    return client_id


@dataclass
class ClientConn:
    client_id: str
    ws: Any
    email_map: dict[str, str] = field(default_factory=dict)
    email: str = ""
    profile_alias: str = ""
    url: str = ""
    tab_id: int | None = None
    model: str | None = None
    model_ok: bool = False
    search_google: bool = False
    has_composer: bool = False
    last_seen: float = field(default_factory=time.time)

    @property
    def profile_name(self) -> str:
        return resolve_profile_name(self.email, self.profile_alias, self.client_id, self.email_map)

    def summary(self) -> dict[str, Any]:
        return {
            "name": self.profile_name,
            "profile_id": self.client_id,
            "email": self.email,
            "running": True,
            "port": None,
            "url": self.url,
            "model": self.model,
            "model_ok": self.model_ok,
            "search_google": self.search_google,
            "has_composer": self.has_composer,
            "last_seen": round(self.last_seen, 1),
        }


class BridgeServer:
    def __init__(
        self,
        ws_host: str,
        ws_port: int,
        sock_path: str,
        email_map: dict[str, str] | None = None,
    ) -> None:
        self.ws_host = ws_host
        self.ws_port = ws_port
        self.sock_path = sock_path
        self.email_map = dict(email_map or {})
        self.clients: dict[str, ClientConn] = {}
        self.pending: dict[str, asyncio.Future[Any]] = {}

    def _find_client(self, target: str) -> tuple[ClientConn | None, str | None]:
        low = (target or "").strip().lower()
        if not low:
            if len(self.clients) == 1:
                return next(iter(self.clients.values())), None
            if not self.clients:
                return None, "no Gemini Web Bridge extension is connected"
            connected = [c.profile_name for c in self.clients.values()]
            return None, f"multiple profiles connected ({connected}); pass --profile <name|email|client_id>"
        for conn in self.clients.values():
            if conn.profile_name.lower() == low or conn.email.lower() == low or conn.client_id.lower() == low:
                return conn, None
        connected = [c.profile_name for c in self.clients.values()]
        return None, f"profile {target!r} not connected to gemini_bridge (connected={connected})"

    async def ws_handler(self, ws: Any) -> None:
        cid = ""
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                mtype = msg.get("type")
                if mtype in ("hello", "heartbeat"):
                    cid = str(msg.get("client_id") or cid or uuid.uuid4().hex[:8])
                    conn = self.clients.get(cid)
                    if conn is None or conn.ws is not ws:
                        conn = ClientConn(client_id=cid, ws=ws, email_map=self.email_map)
                        self.clients[cid] = conn
                    conn.email = str(msg.get("email") or conn.email or "")
                    if "profile_alias" in msg:
                        conn.profile_alias = str(msg.get("profile_alias") or "")
                    conn.url = str(msg.get("url") or conn.url or "")
                    conn.tab_id = msg.get("tab_id")
                    conn.model = msg.get("model")
                    conn.model_ok = bool(msg.get("model_ok"))
                    conn.search_google = bool(msg.get("search_google"))
                    conn.has_composer = bool(msg.get("has_composer"))
                    conn.last_seen = time.time()
                    if mtype == "hello":
                        print(
                            f"[bridge] connected profile={conn.profile_name} email={conn.email or '-'} "
                            f"model={conn.model!r} search={conn.search_google}",
                            flush=True,
                        )
                elif mtype == "response":
                    rid = str(msg.get("id") or "")
                    fut = self.pending.pop(rid, None)
                    if fut and not fut.done():
                        fut.set_result(msg.get("payload") or {})
        finally:
            if cid and self.clients.get(cid) and self.clients[cid].ws is ws:
                print(f"[bridge] disconnected profile={self.clients[cid].profile_name}", flush=True)
                self.clients.pop(cid, None)

    async def call_client(self, profile: str, cmd: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        conn, err = self._find_client(profile)
        if not conn:
            return {"ok": False, "error": err or "profile not found"}
        rid = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self.pending[rid] = fut
        try:
            await conn.ws.send(json.dumps({"type": "rpc", "id": rid, "cmd": cmd, "params": params}))
            payload = await asyncio.wait_for(fut, timeout=timeout)
            if isinstance(payload, dict):
                payload.setdefault("profile", conn.profile_name)
                payload.setdefault("profile_id", conn.client_id)
                if payload.get("email"):
                    conn.email = str(payload["email"])
                if "model" in payload:
                    conn.model = payload.get("model")
                    conn.model_ok = bool(payload.get("model_ok"))
                if "search_google" in payload:
                    conn.search_google = bool(payload.get("search_google"))
            return payload
        except asyncio.TimeoutError:
            self.pending.pop(rid, None)
            return {"ok": False, "error": f"timed out waiting for extension RPC {cmd} after {timeout:.0f}s"}
        except Exception as exc:
            self.pending.pop(rid, None)
            return {"ok": False, "error": f"bridge RPC failed: {exc}"}

    async def handle_unix_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=30)
            if not line:
                return
            req = json.loads(line.decode("utf-8"))
            cmd = req.get("cmd")
            if cmd == "list":
                resp = {"ok": True, "profiles": [c.summary() for c in self.clients.values()]}
            else:
                profile = str(req.get("profile") or "")
                params = req.get("params") or {}
                timeout = float(req.get("timeout") or 120)
                resp = await self.call_client(profile, cmd, params, timeout=timeout)
            writer.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            await writer.drain()
        except Exception as exc:
            err = {"ok": False, "error": f"server error: {exc}"}
            try:
                writer.write((json.dumps(err, ensure_ascii=False) + "\n").encode("utf-8"))
                await writer.drain()
            except Exception:
                pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def run(self) -> None:
        import websockets  # noqa: PLC0415

        sock_p = Path(self.sock_path)
        sock_p.parent.mkdir(parents=True, exist_ok=True)
        if sock_p.exists():
            sock_p.unlink()
        unix_srv = await asyncio.start_unix_server(self.handle_unix_client, path=self.sock_path, limit=32 * 1024 * 1024)
        os.chmod(self.sock_path, 0o600)
        print(f"[bridge] listening ws://{self.ws_host}:{self.ws_port}/ws and unix://{self.sock_path}", flush=True)
        async with unix_srv, websockets.serve(
            self.ws_handler,
            self.ws_host,
            self.ws_port,
            max_size=32 * 1024 * 1024,
            ping_interval=None,
        ):
            await asyncio.Future()


def rpc_call(sock_path: str, req: dict[str, Any], timeout: float) -> dict[str, Any]:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(sock_path)
    except OSError as exc:
        return {"ok": False, "error": f"gemini_bridge server not running at {sock_path} ({exc})"}
    try:
        s.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            data = s.recv(65536)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
        raw = b"".join(chunks).decode("utf-8").strip()
        return json.loads(raw) if raw else {"ok": False, "error": "empty bridge response"}
    except socket.timeout:
        return {"ok": False, "error": f"timed out waiting for gemini_bridge ({timeout:.0f}s)"}
    finally:
        s.close()


def read_question(args: argparse.Namespace) -> str:
    if args.question_file:
        return Path(args.question_file).read_text(encoding="utf-8")
    return args.question or ""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument(
        "cmd",
        choices=("serve", "list", "status", "ensure", "ask", "answer", "inspect", "navigate", "reload_ext", "set_alias"),
    )
    p.add_argument("--profile", default="", help="Profile alias, email, or client_id (optional when only one client is connected)")
    p.add_argument("--alias", default="", help="Custom profile alias to save in chrome.storage.local (for set_alias)")
    p.add_argument("--question", help="Inline prompt text for ask")
    p.add_argument("--question-file", help="UTF-8 prompt file path for ask")
    p.add_argument("--model", default="", help="Optional model label substring to select and verify (e.g. Pro, Thinking, Flash)")
    p.add_argument("--thinking", default="", help="Optional thinking level to select and verify (e.g. high, medium, low, 高)")
    search_group = p.add_mutually_exclusive_group()
    search_group.add_argument("--search", dest="search_google", action="store_true", default=None, help="Ensure Search Google tool is enabled")
    search_group.add_argument("--no-search", dest="search_google", action="store_false", help="Ensure Search Google tool is disabled")
    p.add_argument("--timeout", type=int, default=DEFAULT_ASK_TIMEOUT, help="Wait timeout in seconds for ask (default: 900)")
    p.add_argument("--keep-chat", action="store_true", help="Stay in the current conversation instead of opening a new chat")
    p.add_argument("--dom", action="store_true", help="Include <main> outerHTML in inspect output")
    p.add_argument("--url", default="https://gemini.google.com/app", help="Target URL for navigate")
    p.add_argument("--port", type=int, default=DEFAULT_WS_PORT, help="Loopback WebSocket port for serve (default: 18765)")
    p.add_argument("--sock", default=DEFAULT_SOCK, help="Local UNIX domain socket path")
    p.add_argument("--profiles-file", default="", help="Optional JSON file mapping email -> profile alias (for serve)")
    return p


def main() -> int:
    args = build_parser().parse_args()
    if args.cmd == "serve":
        email_map = load_email_profile_map(args.profiles_file or None)
        srv = BridgeServer(DEFAULT_WS_HOST, args.port, args.sock, email_map=email_map)
        try:
            asyncio.run(srv.run())
        except KeyboardInterrupt:
            pass
        return 0

    if args.cmd == "list":
        payload = rpc_call(args.sock, {"cmd": "list"}, timeout=15)
    elif args.cmd == "status":
        payload = rpc_call(
            args.sock,
            {
                "cmd": "status",
                "profile": args.profile,
                "params": {"model": args.model, "thinking_level": args.thinking},
                "timeout": 30,
            },
            timeout=40,
        )
    elif args.cmd == "ensure":
        payload = rpc_call(
            args.sock,
            {
                "cmd": "ensure",
                "profile": args.profile,
                "params": {
                    "new_chat": not args.keep_chat,
                    "model": args.model,
                    "thinking_level": args.thinking,
                    "search_google": args.search_google,
                },
                "timeout": 60,
            },
            timeout=70,
        )
    elif args.cmd == "answer":
        payload = rpc_call(args.sock, {"cmd": "answer", "profile": args.profile, "timeout": 30}, timeout=40)
    elif args.cmd == "inspect":
        payload = rpc_call(
            args.sock,
            {"cmd": "inspect", "profile": args.profile, "params": {"dom": args.dom}, "timeout": 30},
            timeout=40,
        )
    elif args.cmd == "reload_ext":
        payload = rpc_call(args.sock, {"cmd": "reload_ext", "profile": args.profile, "timeout": 10}, timeout=15)
    elif args.cmd == "set_alias":
        payload = rpc_call(
            args.sock,
            {"cmd": "set_alias", "profile": args.profile, "params": {"alias": args.alias}, "timeout": 15},
            timeout=20,
        )
    elif args.cmd == "navigate":
        payload = rpc_call(
            args.sock,
            {"cmd": "navigate", "profile": args.profile, "params": {"url": args.url}, "timeout": 30},
            timeout=40,
        )
    elif args.cmd == "ask":
        q = read_question(args)
        if not q:
            payload = {"ok": False, "error": "ask requires --question or --question-file"}
        else:
            payload = rpc_call(
                args.sock,
                {
                    "cmd": "ask",
                    "profile": args.profile,
                    "params": {
                        "question": q,
                        "new_chat": not args.keep_chat,
                        "model": args.model,
                        "thinking_level": args.thinking,
                        "search_google": args.search_google,
                        "timeout_ms": args.timeout * 1000,
                    },
                    "timeout": args.timeout + 30,
                },
                timeout=args.timeout + 45,
            )
    else:
        payload = {"ok": False, "error": f"unknown cmd: {args.cmd}"}

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload.get("ok", True) else 2


if __name__ == "__main__":
    sys.exit(main())
