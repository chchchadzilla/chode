"""Plan Bridge — ride the AI subscription you already pay for.

No API key. CHODE drives the official CLIs (`claude`, `codex`, `gemini`, or any custom one) in
non-interactive mode and attaches ITSELF as an MCP server, so the vendor's model thinks on its plan
and acts through CHODE's tools.

Two ways to use it:
  * provider = claude-plan / codex-plan / gemini-plan  → the vendor CLI is CHODE's "model". Its tool calls
    come back to THIS process over a localhost link (BridgeLink) and run through the same pipeline as any
    other provider: hooks, permission prompts in CHODE's own UI, checkpoints for /undo, redaction, tool cards.
  * `chode ride claude|codex|gemini` → the vendor's own TUI, with CHODE's memory / search / ORDER / ship
    tools mounted. The vendor TUI owns the terminal and asks permission itself ("hosted" mode).

How the vendor CLI finds CHODE: `chode_mcp_spec` → `python -m chode mcp-serve`, with PYTHONPATH pointing at
this checkout so it works from any folder, pip-installed or not.
"""
import hmac
import json
import os
import queue
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path, PureWindowsPath

from .config import PROVIDERS
from . import conscience, state

PLAN_CLIS = {
    "claude-plan": ("claude", "Claude Code — Claude Pro/Max", "npm i -g @anthropic-ai/claude-code  → then: claude login"),
    "codex-plan":  ("codex",  "Codex CLI — ChatGPT Plus/Pro", "npm i -g @openai/codex  → then: codex login"),
    "gemini-plan": ("gemini", "Gemini CLI — Google AI Pro/Ultra", "npm i -g @google/gemini-cli  → then: gemini (sign in)"),
    "custom-plan": (None, "any agent CLI", "set plans.custom.command in config"),
}
TEMPLATE_KEYS = {"claude-plan": "claude", "codex-plan": "codex", "gemini-plan": "gemini", "custom-plan": "custom"}
RIDE_INSTALL = {"claude": "npm i -g @anthropic-ai/claude-code", "codex": "npm i -g @openai/codex",
                "gemini": "npm i -g @google/gemini-cli"}

# cli → (args that report sign-in status, args that sign in). gemini has no status command;
# its sign-in is the first interactive run.
AUTH_ARGS = {
    "claude": (["auth", "status", "--json"], ["auth", "login"]),
    "codex":  (["login", "status"], ["login"]),
    "gemini": (None, []),
}
_AUTH_MARKERS = ("not logged in", "please run /login", "run /login", "invalid api key", "oauth token has expired",
                 "authentication_error", "not authenticated", "please log in", "codex login")

# Windows refuses a command line over 32,767 characters ("The filename or extension is too long").
ARGV_LIMIT = 30000
# Tools mounted when riding a vendor TUI: only what the vendor doesn't already have.
HOSTED_TOOLS = ("search_codebase", "remember", "recall", "order_status", "backup", "ship", "generate_image")
# Tools the headless bridge never offers (a bridged model spawning more bridged models helps nobody).
BRIDGE_HIDDEN = ("spawn_agent",)


class PlanAuthError(RuntimeError):
    """The vendor CLI is installed but not signed in."""


def looks_like_auth(text):
    low = (text or "").lower()
    return any(m in low for m in _AUTH_MARKERS)


# --------------------------------------------------------------------------
# Finding and launching the vendor CLI
# --------------------------------------------------------------------------

def _extra_bin_dirs():
    """Where CLIs land that a terminal opened BEFORE the install can't see yet (stale PATH — the classic
    'I just installed it and it says not found')."""
    home = Path.home()
    dirs = [home / ".local" / "bin", home / ".claude" / "local", home / ".npm-global" / "bin", home / "bin"]
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            dirs.insert(0, Path(appdata) / "npm")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs += [Path(local) / "Programs" / "claude", Path(local) / "pnpm"]
        pf = os.environ.get("ProgramFiles")
        if pf:
            dirs.append(Path(pf) / "nodejs")
    else:
        dirs += [Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    return dirs


def _which(cmd):
    if not cmd:
        return None
    names = (cmd + ".exe", cmd + ".cmd", cmd) if os.name == "nt" else (cmd,)
    for cand in names:
        hit = shutil.which(cand)
        if hit:
            return hit
    for d in _extra_bin_dirs():
        for cand in ((cmd + ".exe", cmd + ".cmd") if os.name == "nt" else (cmd,)):
            p = d / cand
            try:
                if p.is_file() and (os.name == "nt" or os.access(str(p), os.X_OK)):
                    return str(p)
            except OSError:
                continue
    return None


def _unshim(path):
    """npm on Windows installs CLIs as .cmd batch shims. Arguments to a .cmd go through cmd.exe, which
    chokes on multi-line, quoted arguments ("The syntax of the command is incorrect."). Return the real
    argv prefix behind the shim — [the .exe] or [node, the script] — or None if it isn't one."""
    if os.name != "nt" or not path or not str(path).lower().endswith((".cmd", ".bat")):
        return None
    return _parse_shim(path)


def _parse_shim(path):
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None
    base = Path(path).parent
    exe = script = None
    for m in re.finditer(r'"%~?dp0%?[\\/]+([^"%]+)"', text):
        target = base.joinpath(*PureWindowsPath(m.group(1)).parts)
        suffix = target.suffix.lower()
        if target.name.lower() == "node.exe" or not target.exists():
            continue                      # `IF EXIST "%dp0%\node.exe"` is the runtime probe, not the program
        if suffix == ".exe" and exe is None:
            exe = target
        elif suffix in (".js", ".cjs", ".mjs") and script is None:
            script = target
    if exe:
        return [str(exe)]
    if script:
        node = base / "node.exe" if (base / "node.exe").exists() else _which("node")
        if node:
            return [str(node), str(script)]
    return None


def _argv0(cmd):
    """How to launch a CLI: the real program behind an npm shim when there is one."""
    hit = _which(cmd)
    if not hit:
        return None
    return _unshim(hit) or [hit]


def not_found_message(cli):
    hint = RIDE_INSTALL.get(cli, "")
    msg = f"`{cli}` isn't installed (or this terminal can't see it yet)."
    if hint:
        msg += f" Install it: {hint}"
        if not _which("npm"):
            msg += ("  — that needs Node.js first: " +
                    ("winget install OpenJS.NodeJS.LTS" if os.name == "nt" else "https://nodejs.org"))
    return msg + "  Then open a NEW terminal so it's on your PATH."


def detect_plans():
    """[(provider, cli, path_or_None, label, install_hint)]"""
    out = []
    for prov, (cli, label, hint) in PLAN_CLIS.items():
        out.append((prov, cli, _which(cli) if cli else None, label, hint))
    return out


def logged_in(cli):
    """True / False if the CLI can tell us, None if it can't (or isn't installed)."""
    exe = _argv0(cli)
    status_args = AUTH_ARGS.get(cli, (None, None))[0]
    if not exe or not status_args:
        return None
    try:
        proc = subprocess.run(exe + status_args, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                              encoding="utf-8", errors="replace")
    except Exception:
        return None
    if cli == "claude":
        obj = _last_json_object(proc.stdout)
        if obj and "loggedIn" in obj:
            return bool(obj["loggedIn"])
    return proc.returncode == 0


def login(provider, inline=None, timeout=600):
    """Run the vendor's sign-in. inline=True runs it in this terminal; otherwise (the GUI, no tty) it gets its
    own console window on Windows. Waits for it to finish, then re-checks. Returns (ok_or_None, message)."""
    cli, label, hint = PLAN_CLIS.get(provider, (None, "", ""))
    exe = _argv0(cli)
    if not exe:
        return False, f"`{cli or provider}` CLI not found ({label}). Install it: {hint}"
    login_args = AUTH_ARGS.get(cli, (None, []))[1]
    argv = exe + login_args
    shown = " ".join([cli] + login_args)
    if inline is None:
        inline = sys.stdin is not None and sys.stdin.isatty()
    conscience.log("plan_login", provider=provider, detail=shown)
    try:
        if inline:
            subprocess.call(argv, timeout=timeout)
        else:
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if os.name == "nt" else 0
            subprocess.Popen(argv, creationflags=flags).wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"{cli} sign-in didn't finish within {timeout // 60} min — run `{shown}` yourself"
    except Exception as e:
        return False, f"could not start the {cli} sign-in: {e}"
    ok = logged_in(cli)
    if ok is False:
        return False, f"still not signed in to {cli}. Run `{shown}` in a terminal, then try again."
    return ok, f"signed in to {cli} ({label})" if ok else f"{cli} sign-in finished"


# --------------------------------------------------------------------------
# CHODE as the vendor CLI's MCP server
# --------------------------------------------------------------------------

def chode_mcp_spec(mode="edits", cwd=None, host="", link=None):
    """How a vendor CLI should launch CHODE's MCP server — from ANY directory, pip-installed or not."""
    pkg_parent = str(Path(__file__).resolve().parent.parent)
    inherited = os.environ.get("PYTHONPATH", "")
    env = {"CHODE_MCP_CWD": str(cwd or Path.cwd()), "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
           "PYTHONPATH": pkg_parent + (os.pathsep + inherited if inherited else "")}
    if os.environ.get("CHODE_HOME"):
        env["CHODE_HOME"] = os.environ["CHODE_HOME"]
    if link is not None:
        env.update(link.env())
    args = ["-m", "chode", "mcp-serve"] + (["--host", host] if host else []) + ["--mode", mode]
    return {"command": sys.executable, "args": args, "env": env}


def write_mcp_config(mode="edits", cwd=None, fmt="claude", host="", link=None, mount=True):
    """Write a temp MCP config file in the vendor's format and return its path ('' for codex, which takes
    `-c` overrides instead). mount=False writes an empty server list (tool-free calls)."""
    if fmt == "codex":
        return ""
    servers = {"chode": {"type": "stdio", **chode_mcp_spec(mode, cwd, host=host, link=link)}} if mount else {}
    fd, path = tempfile.mkstemp(prefix="chode-mcp-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"mcpServers": servers}, f)
    return path


def gemini_settings_file(spec):
    """Gemini CLI takes MCP servers from settings files only. Write a private one (it refuses files under
    world-writable folders such as /tmp) carrying CHODE's server plus whatever system settings already exist,
    and return (path, env) — env points GEMINI_CLI_SYSTEM_SETTINGS_PATH at it. Nothing lands in the project."""
    from .paths import CONFIG_DIR
    d = CONFIG_DIR / "bridge"
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except Exception:
        pass
    settings = {}
    existing = os.environ.get("GEMINI_CLI_SYSTEM_SETTINGS_PATH") or (
        r"C:\ProgramData\gemini-cli\settings.json" if os.name == "nt" else
        "/Library/Application Support/GeminiCli/settings.json" if sys.platform == "darwin" else "/etc/gemini-cli/settings.json")
    try:
        loaded = json.loads(Path(existing).read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            settings = loaded
    except Exception:
        pass
    servers = settings.get("mcpServers") if isinstance(settings.get("mcpServers"), dict) else {}
    settings["mcpServers"] = {**servers, "chode": {**spec, "trust": True}}    # CHODE gates its own tools
    path = d / f"gemini-{secrets.token_hex(6)}.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    return str(path), {"GEMINI_CLI_SYSTEM_SETTINGS_PATH": str(path)}


def _toml(v):
    """A Python value as TOML (codex `-c key=value` overrides are parsed as TOML, not JSON)."""
    if isinstance(v, dict):
        return "{" + ", ".join(f"{json.dumps(str(k))} = {_toml(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml(x) for x in v) + "]"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if "'" not in s and "\n" not in s:
        return "'" + s + "'"              # literal string: Windows backslashes stay as they are
    return json.dumps(s)


def codex_mcp_args(spec):
    return ["-c", "mcp_servers.chode.command=" + _toml(spec["command"]),
            "-c", "mcp_servers.chode.args=" + _toml(spec["args"]),
            "-c", "mcp_servers.chode.env=" + _toml(spec["env"])]


def mcp_selftest(spec=None, timeout=25):
    """Start CHODE's MCP server exactly the way a vendor CLI would and shake hands.
    Returns (True, tool_count) or (False, why)."""
    spec = spec or chode_mcp_spec("plan")
    env = {**os.environ, **spec.get("env", {})}
    env.pop("CHODE_LINK", None)
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                       "clientInfo": {"name": "chode-selftest", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    try:
        proc = subprocess.run([spec["command"]] + list(spec["args"]), input="".join(json.dumps(m) + "\n" for m in msgs),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                              env=env, cwd=tempfile.gettempdir())
    except subprocess.TimeoutExpired:
        return False, f"CHODE's tool server didn't answer within {timeout}s"
    except Exception as e:
        return False, f"could not start CHODE's tool server: {e}"
    for line in proc.stdout.splitlines():
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if obj.get("id") == 2 and "result" in obj:
            return True, len(obj["result"].get("tools", []))
    err = (proc.stderr or proc.stdout or "").strip().splitlines()
    return False, "CHODE's tool server failed to start: " + (err[-1][:200] if err else f"exit code {proc.returncode}")


_PLACEHOLDER_RX = re.compile(r"\{(\w+)\}")


def render_command(template, **values):
    """Split a shell-ish template into argv and substitute {placeholders} token-wise,
    so prompts with quotes/newlines never get mangled by the shell."""
    try:
        if os.name == "nt":               # keep backslashes in C:\paths; strip the quotes ourselves
            tokens = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" else t
                      for t in shlex.split(template, posix=False)]
        else:
            tokens = shlex.split(template, posix=True)
    except ValueError:
        tokens = template.split()
    argv = []
    for tok in tokens:
        if tok.startswith("{") and tok.endswith("}") and tok[1:-1] in values:
            v = values[tok[1:-1]]
            if v is None or v == "":
                continue
            if isinstance(v, list):
                argv.extend(v)
            else:
                argv.append(str(v))
        else:
            argv.append(_PLACEHOLDER_RX.sub(
                lambda m: values[m.group(1)] if isinstance(values.get(m.group(1)), str) else m.group(0), tok))
    return argv


# --------------------------------------------------------------------------
# The link: a bridged model's tool calls run HERE, in the session the user is looking at
# --------------------------------------------------------------------------

class BridgeLink:
    """A localhost socket the MCP server (a grandchild process, started by the vendor CLI) calls back on.
    Each tool call runs through agent._run_one_tool in this process, so a plan provider gets exactly what an
    API provider gets: hooks, the permission prompt in CHODE's own UI (terminal or Deck) with diffs and
    "always", checkpoints for /undo, secret redaction, tool cards.

    Socket threads never touch the UI or the tools: they queue the call and wait. The thread that owns the
    turn runs it from pump(), one at a time — so a prompt is read where every other prompt is read, and
    Ctrl-C during one interrupts the turn instead of leaving a stray reader on stdin."""

    def __init__(self):
        self.token = secrets.token_hex(16)
        self.calls = 0
        self._queue = queue.Queue()
        self._closed = False
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(8)
        self._srv.settimeout(0.25)           # so the accept loop notices close() (closing a socket doesn't wake accept())
        self.port = self._srv.getsockname()[1]
        self._conns = []
        threading.Thread(target=self._accept, daemon=True).start()

    def env(self):
        return {"CHODE_LINK": f"127.0.0.1:{self.port}", "CHODE_LINK_TOKEN": self.token}

    def close(self):
        """Stop listening, drop every connection, and answer whatever is still queued. After this nothing can
        reach the session through the link."""
        self._closed = True
        for sock in [self._srv] + list(self._conns):
            try:
                sock.close()
            except Exception:
                pass
        while True:                          # nobody will run these any more: answer them so their threads end
            try:
                _, _, box, done = self._queue.get_nowait()
            except queue.Empty:
                break
            box["reply"] = {"text": "Error: the CHODE turn ended before this tool could run.", "error": True}
            done.set()

    def _accept(self):
        while not self._closed:
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            conn.settimeout(None)
            self._conns.append(conn)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        try:
            f = conn.makefile("rwb")
            for raw in f:
                try:
                    msg = json.loads(raw.decode("utf-8"))
                except Exception:
                    continue
                if self._closed or not isinstance(msg, dict) or not hmac.compare_digest(str(msg.get("token", "")), self.token):
                    break
                try:
                    reply = self._handle(msg)
                except Exception as e:
                    reply = {"text": f"Error: {e}", "error": True}
                f.write((json.dumps(reply) + "\n").encode("utf-8"))
                f.flush()
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _handle(self, msg):
        from .tools import all_tool_defs
        kind = msg.get("type")
        if kind == "tools":
            return {"tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]}
                              for t in all_tool_defs() if t["name"] not in BRIDGE_HIDDEN]}
        if kind == "call":
            name, args = str(msg.get("name", "")), msg.get("args") if isinstance(msg.get("args"), dict) else {}
            if self._closed:
                return {"text": "Error: the CHODE turn has ended.", "error": True}
            box, done = {}, threading.Event()
            self._queue.put((name, args, box, done))
            while not done.wait(0.5):
                if self._closed:             # queued just as the turn ended: nobody will run it
                    return {"text": "Error: the CHODE turn ended before this tool could run.", "error": True}
            return box.get("reply") or {"text": "Error: no reply", "error": True}
        return {}

    def pump(self, timeout=0.1):
        """Run at most one queued tool call on the calling thread. Returns True if one ran."""
        try:
            name, args, box, done = self._queue.get(timeout=timeout)
        except queue.Empty:
            return False
        try:
            box["reply"] = self._run(name, args)
        except BaseException as e:           # incl. KeyboardInterrupt at a permission prompt: answer, then let it rise
            box["reply"] = {"text": f"Error: {type(e).__name__}: {e}" if str(e) else "Interrupted by the user.", "error": True}
            done.set()
            raise
        done.set()
        return True

    def _run(self, name, args):
        from . import state
        a = state.app()
        if a is None or name in BRIDGE_HIDDEN:
            return {"text": f"Error: unknown tool '{name}'", "error": True}
        from .agent import _run_one_tool
        from .ui import Spinner
        if a.perms is None:
            from .permissions import Permissions
            a.perms = Permissions(a.cfg, a.ui)
        Spinner.stop_current()
        self.calls += 1
        text = _run_one_tool(name, args, a.perms, a.ui, a.hooks, a.cfg)
        return {"text": text, "error": text.startswith(("Error", "User denied", "Blocked by"))}


# --------------------------------------------------------------------------
# Plan providers (headless)
# --------------------------------------------------------------------------

class _Done:
    def __init__(self, returncode, stdout, stderr):
        self.returncode, self.stdout, self.stderr = returncode, stdout or "", stderr or ""


def _stop(proc):
    """Stop the vendor CLI and, on Windows, the MCP server it started (taskkill /T)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=15)
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _run_cli(argv, stdin_text, env, link, name, timeout=3600):
    """Run the vendor CLI to completion. Its output is collected on a helper thread while THIS thread serves
    the tool calls it makes through the link. Ctrl-C (or the hour running out) stops the CLI."""
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                cwd=str(Path.cwd()), env=env)
    except FileNotFoundError:
        raise RuntimeError(f"could not run {argv[0]!r}")
    except OSError as e:
        raise RuntimeError(f"could not start {name}: {e}")
    box = {}

    def collect():
        try:
            box["out"], box["err"] = proc.communicate(stdin_text)
        except Exception as e:
            box["out"], box["err"] = "", str(e)
    t = threading.Thread(target=collect, daemon=True)
    t.start()
    deadline = time.time() + timeout
    try:
        while t.is_alive():
            if link is not None:
                link.pump(0.1)
            else:
                t.join(0.2)
            if time.time() > deadline:
                raise subprocess.TimeoutExpired(argv, timeout)
            state.check_cancel()
    except subprocess.TimeoutExpired:
        _stop(proc)
        t.join(10)
        raise RuntimeError("plan bridge timed out after 1h")
    except BaseException:
        _stop(proc)
        t.join(10)
        raise
    return _Done(proc.returncode, box.get("out"), box.get("err"))


class PlanClient:
    def __init__(self, cfg, provider):
        self.cfg = cfg
        self.provider = provider
        self.key = TEMPLATE_KEYS.get(provider, "custom")
        self.tpl = (cfg.get("plans") or {}).get(self.key) or {}
        self.cli = PLAN_CLIS.get(provider, (None,))[0]
        self.session_id = None
        self.turns = 0

    def _check(self):
        if self.key == "custom":
            if not self.tpl.get("command"):
                raise RuntimeError("custom-plan has no command template. Set plans.custom.command in ~/.chode/config.json, "
                                   "e.g. \"mycli --prompt {prompt}\"")
            return
        if not _which(self.cli):
            raise RuntimeError(not_found_message(self.cli))

    def _model_tokens(self):
        model = self.cfg.get("model") or PROVIDERS[self.provider][3]
        flag = self.tpl.get("model_flag") or ""
        if not model or not flag:
            return []
        return render_command(flag, model=model)

    def _resume_tokens(self):
        flag = self.tpl.get("resume_flag") or ""
        if not self.session_id or not flag:
            return []
        return render_command(flag, id=self.session_id)

    def _build_prompt(self, system, messages):
        """The vendor CLI keeps its own history only if we can resume; otherwise we pack
        a compact transcript so the conversation still makes sense."""
        latest = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        parts = []
        include_system = self.turns == 0 or not self.session_id
        if include_system and system:
            parts.append("<chode_context>\n" + system[:14000] + "\n</chode_context>")
        if not self.session_id and len(messages) > 1:
            prior = []
            for m in messages[:-1]:
                if m["role"] == "user":
                    prior.append(f"USER: {m['content'][:1500]}")
                elif m["role"] == "assistant" and m.get("content"):
                    prior.append(f"ASSISTANT: {m['content'][:1500]}")
            if prior:
                parts.append("<previous_conversation>\n" + "\n\n".join(prior[-12:]) + "\n</previous_conversation>")
        parts.append(latest)
        return "\n\n".join(parts)

    def _bridge_mode(self):
        return {"plan": "plan", "ask": "edits", "edits": "edits", "yolo": "yolo"}.get(self.cfg.get("mode", "ask"), "edits")

    def chat(self, system, messages, on_text=None, tools=True):
        """One turn on the vendor CLI. tools=False → nothing mounted (commit messages, summaries)."""
        self._check()
        from . import state
        mode = self.cfg.get("mode", "ask")
        bridge_mode = self._bridge_mode()
        command = self.tpl.get("command", "")
        link = BridgeLink() if (tools and state.app() is not None) else None
        tmp = []
        try:
            system_file = ""
            if "{system_file}" in command and system:
                fd, system_file = tempfile.mkstemp(prefix="chode-sys-", suffix=".txt")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(system[:60000])
                tmp.append(system_file)
            prompt = self._build_prompt("" if system_file else system, messages)
            mcp_path = write_mcp_config(bridge_mode, fmt=self.key, link=link, mount=bool(tools))
            if mcp_path:
                tmp.append(mcp_path)
            via_stdin = "{prompt}" not in command      # no {prompt} in the template → the CLI reads it from stdin
            argv = render_command(command, prompt=prompt, model=self._model_tokens(), resume=self._resume_tokens(),
                                  mcp_config=mcp_path, system_file=system_file,
                                  system=system[:14000] if system else "", cwd=str(Path.cwd()))
            child_env = None
            if self.key == "codex" and argv:
                # codex's own shell stays read-only unless the user chose edits/yolo: changes go through CHODE's
                # tools, where they are asked about and can be undone. (--full-auto is gone from codex.)
                extra = codex_mcp_args(chode_mcp_spec(bridge_mode, link=link)) if tools else []
                if "-s" not in argv and "--sandbox" not in argv and "--dangerously-bypass-approvals-and-sandbox" not in argv:
                    extra += {"yolo": ["--dangerously-bypass-approvals-and-sandbox"],
                              "edits": ["-s", "workspace-write"]}.get(mode, ["-s", "read-only"])
                at = argv.index("exec") + 1 if "exec" in argv else 1
                argv = argv[:at] + extra + argv[at:]
            if self.key == "gemini" and argv:
                if tools:
                    gpath, genv = gemini_settings_file(chode_mcp_spec(bridge_mode, link=link))
                    tmp.append(gpath)
                    child_env = {**os.environ, **genv}
                if "--approval-mode" not in argv and mode in ("plan", "yolo"):
                    argv += ["--approval-mode", mode]
            if self.key == "claude" and mode == "yolo" and "--permission-mode" not in argv:
                argv += ["--permission-mode", "bypassPermissions"]
            if argv and _argv0(argv[0]):
                argv = _argv0(argv[0]) + argv[1:]
            if not via_stdin and sum(len(a) + 3 for a in argv) > ARGV_LIMIT:
                raise RuntimeError(f"this turn is too long for a command line ({sum(len(a) for a in argv):,} characters; Windows "
                                   f"allows 32,767). Remove {{prompt}} from plans.{self.key}.command so CHODE sends it on stdin, "
                                   f"or /compact the conversation.")
            conscience.log("plan_bridge", provider=self.provider, detail=" ".join(argv[:2]))
            t0 = time.time()
            proc = _run_cli(argv, prompt if via_stdin else None, child_env, link, self.cli or argv[0])
        finally:
            if link:
                link.close()
            for p in tmp:
                try:
                    os.unlink(p)
                except Exception:
                    pass
        self.turns += 1
        if proc.returncode != 0 and looks_like_auth(proc.stdout[-3000:] + proc.stderr[-3000:]):
            obj = _last_json_object(proc.stdout) or {}
            why = str(obj.get("result") or "") or (proc.stdout.strip() or proc.stderr.strip())[-300:]
            raise PlanAuthError(f"{self.cli or 'plan cli'} is not signed in: {why}")
        if proc.returncode != 0 and not proc.stdout.strip():
            err = (proc.stderr or "").strip()[-1500:]
            raise RuntimeError(f"{self.cli or 'plan cli'} exited {proc.returncode}: {err or 'no output'}")
        parsed = self._parse(proc.stdout, proc.stderr)
        parsed["secs"] = time.time() - t0
        if on_text and parsed.get("content"):
            on_text(parsed["content"])
        return parsed

    # ---- output parsing per CLI ----
    def _parse(self, stdout, stderr):
        text = stdout.strip()
        res = {"content": "", "usage_in": 0, "usage_out": 0, "cost": None}
        if self.key == "claude":
            obj = _last_json_object(text)
            if obj:
                res["content"] = str(obj.get("result") or "")
                self.session_id = obj.get("session_id") or self.session_id
                u = obj.get("usage") or {}
                res["usage_in"] = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                res["usage_out"] = u.get("output_tokens", 0)
                res["cost"] = 0.0  # covered by the plan
                if obj.get("is_error") or str(obj.get("subtype", "")).startswith("error"):
                    why = res["content"] or str(obj.get("subtype") or "error").replace("_", " ")
                    if looks_like_auth(why):
                        raise PlanAuthError(f"Claude Code is not signed in: {why}")
                    raise RuntimeError(f"Claude Code: {why[:600]}")
                return res
        elif self.key == "codex":
            msgs, failed = [], ""
            for line in text.splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if ev.get("type") == "thread.started":
                    self.session_id = ev.get("thread_id") or self.session_id
                item = ev.get("item") or {}
                if ev.get("type") in ("item.completed",) and item.get("type") == "agent_message":
                    msgs.append(item.get("text", ""))
                if ev.get("type") == "turn.completed":
                    u = ev.get("usage") or {}
                    res["usage_in"] = u.get("input_tokens", 0)
                    res["usage_out"] = u.get("output_tokens", 0)
                if ev.get("type") in ("error", "turn.failed"):
                    failed = str(ev.get("message") or (ev.get("error") or {}).get("message") or "the turn failed")
            if failed and not msgs:
                if looks_like_auth(failed):
                    raise PlanAuthError(f"codex is not signed in: {failed}")
                raise RuntimeError(f"codex: {failed[:600]}")
            if msgs:
                res["content"] = "\n\n".join(m for m in msgs if m)
                res["cost"] = 0.0
                return res
        elif self.key == "gemini":
            obj = _last_json_object(text)
            if obj and isinstance(obj.get("error"), dict) and not obj.get("response"):
                why = str(obj["error"].get("message") or obj["error"])
                if obj["error"].get("code") == 41 or "auth method" in why.lower() or looks_like_auth(why):
                    raise PlanAuthError(f"gemini is not signed in: {why[:300]}")
                raise RuntimeError(f"gemini: {why[:600]}")
            if obj and ("response" in obj or "result" in obj):
                res["content"] = str(obj.get("response") or obj.get("result") or "")
                stats = obj.get("stats") or {}
                res["usage_in"] = int(stats.get("input_tokens") or stats.get("promptTokenCount") or 0)
                res["usage_out"] = int(stats.get("output_tokens") or stats.get("candidatesTokenCount") or 0)
                res["cost"] = 0.0
                return res
        # fallback: whatever the CLI printed is the answer
        res["content"] = text or (stderr or "").strip()[-2000:] or "(no output)"
        res["cost"] = 0.0
        return res

    def list_models(self):
        return {"claude": ["sonnet", "opus", "haiku", "fable"],
                "codex": ["gpt-5-codex", "gpt-5", "o3"],
                "gemini": ["gemini-2.5-pro", "gemini-2.5-flash"],
                "custom": []}.get(self.key, [])


def _last_json_object(text):
    """Find the last top-level JSON object in a blob of CLI output."""
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except Exception:
                continue
    start = text.rfind("\n{")
    if start != -1:
        try:
            return json.loads(text[start + 1:])
        except Exception:
            pass
    return None


# --------------------------------------------------------------------------
# Is the bridge healthy? (ride, doctor, fix)
# --------------------------------------------------------------------------

def bridge_check(cli, deep=True):
    """Everything that has to be true for `cli` to ride: found → answers --version → signed in → CHODE's
    tool server starts. Returns [(ok, label, detail)]; ok is True / False / None (couldn't tell)."""
    rows = []
    path = _which(cli)
    if not path:
        return [(False, f"{cli} CLI", not_found_message(cli))]
    argv0 = _argv0(cli)
    rows.append((True, f"{cli} CLI", " ".join(argv0) if argv0 != [path] else path))
    if deep:
        try:
            v = subprocess.run(argv0 + ["--version"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                               encoding="utf-8", errors="replace")
            first = ((v.stdout or v.stderr).strip().splitlines() or [""])[0]
            rows.append((v.returncode == 0, f"{cli} runs", first[:80] or f"exit code {v.returncode}"))
        except Exception as e:
            rows.append((False, f"{cli} runs", str(e)[:120]))
        signed = logged_in(cli)
        login_cmd = " ".join([cli] + AUTH_ARGS.get(cli, (None, []))[1])
        rows.append((signed, f"{cli} signed in", "" if signed else
                     ("can't tell — it signs in on first run" if signed is None else f"run: {login_cmd}   (or /login {cli})")))
    ok, info = mcp_selftest()
    rows.append((ok, "CHODE tool server", f"{info} tools, starts from any folder" if ok else str(info)))
    return rows


# --------------------------------------------------------------------------
# `chode ride <cli>` — interactive handoff with CHODE mounted as MCP
# --------------------------------------------------------------------------

def ride(which, cfg, extra_args=None):
    """Launch the vendor's own interactive TUI with CHODE's memory/search/ORDER tools attached.
    Returns None when the ride ran (whatever the TUI's exit code), or a message when it could not start."""
    extra_args = list(extra_args or [])
    if which not in ("claude", "codex", "gemini"):
        return f"unknown ride target '{which}' (claude | codex | gemini)"
    exe = _argv0(which)
    if not exe:
        return not_found_message(which)
    spec = chode_mcp_spec(PlanClient(cfg, which + "-plan")._bridge_mode(), host=which)
    ok, info = mcp_selftest(spec)
    if not ok:
        return f"{info}\n  (run `chode doctor` for the full check)"
    from .agent import build_system_prompt_lite
    context = build_system_prompt_lite(cfg)[:12000]
    tmp = []
    child_env = None
    if which == "claude":
        path = write_mcp_config(spec["args"][-1], host=which)
        fd, ctx_file = tempfile.mkstemp(prefix="chode-ctx-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(context)
        tmp += [path, ctx_file]
        argv = exe + ["--mcp-config", path, "--append-system-prompt-file", ctx_file] + extra_args
    elif which == "codex":
        # no context file: AGENTS.md is the project's (and tracked) — CHODE's memory arrives through `recall`
        argv = exe + codex_mcp_args(spec) + extra_args
    else:
        gpath, genv = gemini_settings_file(spec)
        tmp.append(gpath)
        child_env = {**os.environ, **genv}
        argv = exe + extra_args
    conscience.log("plan_bridge", provider=which, detail="interactive ride")
    print(f"  🥫 riding {which} with {info} CHODE tools mounted — quit {which} to come back")
    old_int = None
    try:
        try:
            old_int = signal.signal(signal.SIGINT, signal.SIG_IGN)   # Ctrl-C belongs to the TUI while it runs
        except (ValueError, OSError):
            old_int = None
        subprocess.call(argv, env=child_env)
    except Exception as e:
        return f"could not launch {which}: {e}"
    finally:
        if old_int is not None:
            try:
                signal.signal(signal.SIGINT, old_int)
            except Exception:
                pass
        for p in tmp:
            try:
                os.unlink(p)
            except Exception:
                pass
    return None
