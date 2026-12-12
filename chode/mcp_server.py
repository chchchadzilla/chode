"""CHODE as an MCP server (`chode mcp-serve`).

Exposes CHODE's tools over stdio JSON-RPC so Claude Code, Codex, Gemini CLI, Cursor, VS Code — anything
that speaks MCP — can use CHODE's memory, ORDER, search, backups and guarded file/shell tools.

Three ways it runs:
  * linked   (CHODE_LINK in the environment — the Plan Bridge): a thin proxy. Every tool call goes back to
             the CHODE session that started the vendor CLI and runs there, so the permission prompt, diffs,
             /undo and tool cards all appear in CHODE's own UI.
  * hosted   (`--host claude|codex|gemini` — `chode ride`): the vendor's TUI owns the terminal and asks the
             human itself, so CHODE never prompts; it mounts only the tools the vendor lacks.
  * standalone (anything else): permissions come from the lanes only (--mode plan|edits|yolo). What a lane
             would have to ask about is refused, and dangerous commands always are. `--ask-on-tty` brings back
             prompting on the controlling terminal for hosts that don't draw on it.

stdout carries the protocol and nothing else: everything CHODE prints goes to stderr.
"""
import json
import os
import socket
import sys
from pathlib import Path

from . import VERSION, conscience, state
from .config import load_config
from .paths import ensure_home
from .tools import TOOLS, execute_tool, tool_def
from .ui import SilentUI

PROTOCOL_VERSION = "2025-06-18"
INSTRUCTIONS = ("CHODE: persistent project memory (remember / recall), local codebase search (search_codebase), repo "
                "hygiene (order_status, backup) and ship (secret-scanned commit + push). Prefer these for memory and repo upkeep.")
_proto_out = None


def guard_stdout():
    """Reserve the real stdout for JSON-RPC and send every other print to stderr. Call before anything can
    print (config warnings, tool chatter): one stray line on stdout breaks the host's parser."""
    global _proto_out
    if _proto_out is None:
        _proto_out = getattr(sys.stdout, "buffer", sys.stdout)
        sys.stdout = sys.stderr
    return _proto_out


def _protocol_stdin():
    """The protocol arrives on fd 0. Keep a private copy and point fd 0 at the null device: otherwise every
    command CHODE starts (git, gh, hooks, a shell) inherits the host's JSON-RPC pipe — PowerShell then waits on
    it until the timeout, and anything that reads stdin eats the host's next request."""
    try:
        keep = os.dup(0)
        null = os.open(os.devnull, os.O_RDONLY)
        os.dup2(null, 0)
        os.close(null)
        return os.fdopen(keep, "rb")
    except Exception:
        return getattr(sys.stdin, "buffer", sys.stdin)


def _send(obj):
    out = guard_stdout()
    line = json.dumps(obj) + "\n"
    out.write(line.encode("utf-8") if "b" in getattr(out, "mode", "b") else line)
    out.flush()


class TtyUI(SilentUI):
    """Asks permission on the controlling terminal (opt-in: `--ask-on-tty`)."""
    interactive = True

    def __init__(self):
        super().__init__()
        self.tty_in = self.tty_out = None
        try:
            if os.name == "nt":
                self.tty_in = open("CONIN$", "r")
                self.tty_out = open("CONOUT$", "w")
            else:
                self.tty_in = open("/dev/tty", "r")
                self.tty_out = open("/dev/tty", "w")
        except Exception:
            self.tty_in = self.tty_out = None
            self.interactive = False

    def ask_permission(self, req):
        if not self.tty_out:
            return "n"
        try:
            self.tty_out.write(f"\n[chode] {req['name']} {req.get('describe','')}\n")
            if req.get("plain_diff"):
                self.tty_out.write(req["plain_diff"][:3000] + "\n")
            if req.get("danger"):
                self.tty_out.write(f"  DANGEROUS: {req['danger']} — type 'yes' to allow: ")
                self.tty_out.flush()
                return "y" if self.tty_in.readline().strip() == "yes" else "n"
            self.tty_out.write("  allow? [y]es/[n]o/[a]lways: ")
            self.tty_out.flush()
            ans = self.tty_in.readline().strip().lower()
            return {"": "y", "y": "y", "yes": "y", "a": "a", "always": "a"}.get(ans, "n")
        except Exception:
            return "n"

    def ask_user(self, question, default=""):
        if not self.tty_out:
            return default
        try:
            self.tty_out.write(f"\n[chode] {question}\n> ")
            self.tty_out.flush()
            return self.tty_in.readline().strip() or default
        except Exception:
            return default


class _Link:
    """Client end of plans.BridgeLink: one JSON line out, one JSON line back."""

    def __init__(self, addr, token):
        host, _, port = addr.rpartition(":")
        self.sock = socket.create_connection((host or "127.0.0.1", int(port)), timeout=10)
        self.sock.settimeout(None)            # a permission prompt may wait on a human
        self.f = self.sock.makefile("rwb")
        self.token = token

    def call(self, msg):
        self.f.write((json.dumps(dict(msg, token=self.token)) + "\n").encode("utf-8"))
        self.f.flush()
        raw = self.f.readline()
        if not raw:
            raise ConnectionError("the CHODE session that started this bridge is gone")
        return json.loads(raw.decode("utf-8"))


EXPOSED = [t for t in TOOLS if t["name"] not in ("set_todos", "spawn_agent", "skill", "set_config", "list_models", "test_connection")]


def _mcp_tool(t):
    return {"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]}


def _local_tools(cfg, host):
    if not host:
        return EXPOSED
    from .plans import HOSTED_TOOLS
    # `ship` pushes: only where the host asks the human before each MCP call, or the user chose yolo
    names = [n for n in HOSTED_TOOLS if n != "ship" or host == "claude" or cfg.get("mode") == "yolo"]
    return [t for t in TOOLS if t["name"] in names]


def _allowed(app, name, args, host):
    """(ok, why_not) for a locally executed call."""
    if not host:
        return (True, "") if app.perms.ask(name, args) else (False, f"mode '{app.cfg['mode']}' doesn't allow it without asking")
    verdict, info = app.perms.decide(name, args)
    if verdict == "deny":
        return False, info.get("reason") or "not allowed in this mode"
    if verdict == "prompt" and (info.get("danger") or info.get("outside") or info.get("sensitive")):
        why = info.get("danger") or ("outside the project" if info.get("outside") else "sensitive file")
        conscience.log("danger_denied", command=str(args.get("command", ""))[:300], detail=f"{why} (hosted)")
        return False, f"{why} — do that with your own tools so the user sees it"
    if name == "generate_image" and Path(str(args.get("path", ""))).expanduser().exists():
        return False, "that file already exists and there is no /undo from here — pick a new file name"
    return True, ""                           # the host TUI already asked the human for this call


def serve(mode="edits", host="", ask_on_tty=False):
    guard_stdout()
    stdin = _protocol_stdin()
    ensure_home()
    cwd = os.environ.get("CHODE_MCP_CWD")
    if cwd and Path(cwd).is_dir():
        os.chdir(cwd)
    link = None
    if os.environ.get("CHODE_LINK"):
        try:
            link = _Link(os.environ["CHODE_LINK"], os.environ.get("CHODE_LINK_TOKEN", ""))
        except Exception as e:
            print(f"[chode] bridge link unavailable ({e}); running standalone", file=sys.stderr)
    cfg = load_config()
    cfg["mode"] = mode if mode in ("plan", "ask", "edits", "yolo") else "edits"
    cfg.setdefault("_project_keys", []).append("mode")     # this run's lane: save_config keeps the user's own mode
    app = None
    if link is None:
        ui = TtyUI() if (ask_on_tty and not host) else SilentUI()
        app = state.set_app(state.App(cfg, ui=ui))
        app.oneshot = not ui.interactive
        from .permissions import Permissions
        from .llm import LLMClient
        app.perms = Permissions(cfg, ui)
        app.client = LLMClient(cfg) if cfg.get("provider") and "plan" not in cfg.get("provider", "") else None
    local = _local_tools(cfg, host)
    local_names = {t["name"] for t in local}
    for raw in stdin:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict):
            continue
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if mid is None:
            continue                          # notifications (initialized, cancelled…) need no answer
        if method == "initialize":
            wanted = params.get("protocolVersion")
            _send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": wanted if isinstance(wanted, str) and wanted else PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "chode", "version": VERSION},
                "instructions": INSTRUCTIONS}})
        elif method == "tools/list":
            tools = None
            if link is not None:
                try:
                    tools = link.call({"type": "tools"}).get("tools")
                except Exception as e:
                    print(f"[chode] link: {e}", file=sys.stderr)
            _send({"jsonrpc": "2.0", "id": mid, "result": {"tools": tools if tools else [_mcp_tool(t) for t in local]}})
        elif method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            is_error = False
            if link is not None:
                try:
                    reply = link.call({"type": "call", "name": name, "args": args})
                    text, is_error = str(reply.get("text", "")), bool(reply.get("error"))
                except Exception as e:
                    text, is_error = f"CHODE could not run `{name}`: {e}", True
            elif not tool_def(name) or name not in local_names:
                _send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}})
                continue
            elif name == "ask_user" and not app.ui.interactive:
                text = "The user is not reachable from MCP-server mode; make a reasonable assumption and say so."
            else:
                ok, why = _allowed(app, name, args, host)
                if not ok:
                    conscience.log("mcp_denied", tool=name, detail=str(args)[:200])
                    text, is_error = f"CHODE refused `{name}`: {why}.", True
                else:
                    try:
                        text = execute_tool(name, args)
                        if not isinstance(text, str):
                            text = json.dumps(text)[:30000]
                    except Exception as e:
                        text, is_error = f"Error executing {name}: {e}", True
                    if cfg.get("redact_secrets", True):
                        from .security import redact_secrets
                        text, _ = redact_secrets(text)
            _send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": is_error}})
        elif method == "ping":
            _send({"jsonrpc": "2.0", "id": mid, "result": {}})
        else:
            _send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}})
