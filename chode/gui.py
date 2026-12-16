"""The Deck — CHODE's browser GUI. Zero dependencies: http.server + Server-Sent Events + one page.

Same brain as the terminal (same agent loop, permissions, memory, ORDER), plus the fleet: every race and side
task of this project on one wall, with their requests, diffs and review notes. The server is bound to
127.0.0.1 and every route carries a per-launch secret token, so other sites in your browser can't poke it;
the page itself loads nothing from the network.
"""
import base64
import builtins
import contextlib
import getpass
import io
import json
import os
import queue
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import VERSION, TAGLINE, state
from .ui import TerminalUI

WAIT_MAX = 24 * 3600        # a permission card waits for you; it is never quietly denied after a few minutes
UPLOAD_MAX = 8 * 1024 * 1024


class WebUI(TerminalUI):
    """Pushes events to connected browsers; blocks on permission/question answers."""
    name = "web"
    interactive = True

    def __init__(self):
        super().__init__(quiet=True)
        self.clients = []           # list of queue.Queue
        self.pending = {}           # id -> {"event": threading.Event, "answer": str}
        self.lock = threading.Lock()
        self.transcript = []        # rendered events for late joiners (bounded)
        self.waiting = {}           # id -> {"kind", "summary"}: what the main session is asking the human right now
        self._text_buf = []

    # -- plumbing --
    def emit(self, kind, **data):
        ev = {"kind": kind, "ts": time.time(), **data}
        with self.lock:
            if kind == "reset":
                self.transcript = []
            elif kind not in ("text_delta", "thinking", "busy", "status", "view"):
                self.transcript.append(ev)
                self.transcript = self.transcript[-400:]
            for q in list(self.clients):
                try:
                    q.put_nowait(ev)
                except Exception:
                    pass

    def subscribe(self):
        q = queue.Queue(maxsize=2000)
        with self.lock:
            self.clients.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def answer(self, pid, ans):
        with self.lock:
            p = self.pending.get(pid)
        if not p:
            return False
        p["answer"] = ans
        p["event"].set()
        return True

    def _wait(self, kind, payload, timeout=WAIT_MAX):
        pid = secrets.token_hex(6)
        p = {"event": threading.Event(), "answer": None}
        summary = payload.get("question") or f"{payload.get('name', '')} {payload.get('describe', '')}"
        with self.lock:
            self.pending[pid] = p
            self.waiting[pid] = {"kind": kind, "summary": " ".join(summary.split())[:200]}
        self.emit(kind, id=pid, **payload)
        end = time.time() + timeout
        while not p["event"].wait(0.5) and time.time() < end:
            if state.app() is not None and state.app().cancel.is_set():
                break                   # "stop" while a card is open: the card is withdrawn, the turn unwinds
        with self.lock:
            self.pending.pop(pid, None)
            self.waiting.pop(pid, None)
        self.emit("resolved", id=pid, answer=p["answer"])
        state.check_cancel()
        return p["answer"]

    # -- UI protocol --
    def text_start(self, dimmed=False):
        self._text_buf = []
        self.emit("text_start")

    def text_delta(self, s):
        self._text_buf.append(s)
        self.emit("text_delta", text=s)

    def text_end(self):
        self.emit("text_end", text="".join(self._text_buf))
        self._text_buf = []

    def text_full(self, text, dimmed=False):
        self.emit("text_start")
        self.emit("text_end", text=text, dimmed=dimmed)

    def tool_start(self, name, preview):
        from .ui import _strip_ansi
        self.emit("tool_start", name=name, preview=_strip_ansi(preview))

    def tool_result(self, name, result):
        self.emit("tool_result", name=name, result=result[:12000])

    def tool_denied(self, name):
        self.emit("tool_denied", name=name)

    def todos(self, todos):
        self.emit("todos", todos=todos)

    def notice(self, msg, level="dim"):
        from .ui import _strip_ansi
        self.emit("notice", text=_strip_ansi(msg).strip(), level=level)

    def status(self, text):
        self.emit("notice", text=text, level="dim")

    def thinking(self, label):
        ui = self

        class _T:
            def __enter__(self_):
                ui.emit("thinking", on=True, label=label)
                return self_

            def stop(self_):
                ui.emit("thinking", on=False)

            def __exit__(self_, *a):
                ui.emit("thinking", on=False)
                return False
        return _T()

    def ask_permission(self, req):
        payload = {"name": req["name"], "describe": _plain(req.get("describe", "")), "diff": req.get("plain_diff", ""),
                   "outside": req.get("outside"), "danger": req.get("danger"), "sensitive": req.get("sensitive"),
                   "can_prefix": req.get("can_prefix"), "prefix_word": req.get("prefix_word"),
                   "args": {k: (v if len(json.dumps(v)) < 4000 else "…") for k, v in req.get("args", {}).items()}}
        ans = self._wait("permission", payload)
        if ans is None:
            return "n"
        if req.get("danger"):
            return "y" if ans == "yes" else "n"
        return ans if ans in ("y", "n", "a", "p") else "n"

    def ask_user(self, question, default=""):
        ans = self._wait("question", {"question": question})
        return ans if ans is not None else default


def _plain(s):
    from .ui import _strip_ansi
    return _strip_ansi(str(s)).strip()


# --------------------------------------------------------------------------
# Server
# --------------------------------------------------------------------------

class Deck:
    def __init__(self, cfg, repl=None):
        from .repl import Repl
        self.cfg = cfg
        self.token = secrets.token_urlsafe(18)
        self.ui = WebUI()
        if repl is None:
            self.repl = Repl(cfg, None, ui=self.ui)
            self.owned = True
        else:
            self.repl = repl
            self.owned = False
            self._old_ui = repl.ui
            repl.ui = self.ui
            repl.app.ui = self.ui
            repl.perms.ui = self.ui
        self.repl.app.stoppable = True      # turns here are stopped by a flag, so waits on the network watch it
        self.inbox = queue.Queue()
        self.busy = False
        self.ready = threading.Event()      # set once start-up (provider check, MCP, backup) is over
        self._boot_on_worker = False
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.fleet_lock = threading.Lock()
        self._runs = {}             # run id -> fleet.Run (kept, so "what changed" is only recomputed when a runner moved)
        self._fleet_home = None

    def start(self, wait=True):
        """Start the session. With wait=False the slow part of start-up (checking the provider, starting MCP
        servers, the auto-backup) runs on the worker, so the page can open at once; messages sent meanwhile queue
        behind it."""
        if self.owned and wait:
            self.repl.boot(quiet=True)
        self._boot_on_worker = self.owned and not wait
        if not self._boot_on_worker:
            self.ready.set()
        self.worker.start()

    def _boot(self):
        self.busy = True
        self.ui.emit("busy", on=True)
        slow = threading.Timer(1.5, lambda: self.ready.is_set() or self.ui.emit(
            "notice", level="dim", text="Warming up: checking your model and connecting tools. "
                                         "You can type now; your message is sent the moment this is done."))
        slow.daemon = True
        slow.start()
        try:
            self.repl.boot(quiet=True)
        except Exception as e:
            self.ui.emit("notice", text=f"start-up problem: {e}", level="error")
        finally:
            self.ready.set()
            slow.cancel()
            self.busy = False
            self.ui.emit("busy", on=False)
            self.ui.emit("status", **self.state_summary())

    def _save(self):
        self.repl.store.save(self.repl.history, model=self.repl.client.model, provider=self.repl.client.provider)

    def stop(self):
        if self.owned:
            try:
                self._save()                # first, and local: whatever the slower goodbyes below do, the session is kept
            except Exception:
                pass
            try:
                self.repl.wrap_up()
            finally:
                self._save()
                if self.repl.app.mcp:
                    self.repl.app.mcp.stop_all()
        else:
            self.repl.ui = self._old_ui
            self.repl.app.ui = self._old_ui
            self.repl.perms.ui = self._old_ui
            self.repl.app.stoppable = False

    def _work(self):
        from .commands import handle_slash
        from .agent import build_system_prompt
        if self._boot_on_worker:
            self._boot()
        while True:
            kind, payload = self.inbox.get()
            self.busy = True
            self.repl.app.cancel.clear()
            self.ui.emit("busy", on=True)
            try:
                if kind == "message":
                    self.ui.emit("user", text=payload)
                    msg = self.repl.preprocess_input(payload)
                    if msg:
                        self.repl.run_turn(msg)
                elif kind == "cmd":
                    self.ui.emit("user", text=payload)
                    buf, asked = io.StringIO(), []

                    def no_keyboard(*_a, **_k):     # nobody is sitting at this thread's keyboard: never wait for one
                        asked.append(1)
                        raise EOFError("this command asks its questions in the terminal")
                    real = builtins.input, getpass.getpass
                    builtins.input = getpass.getpass = no_keyboard
                    try:
                        with contextlib.redirect_stdout(buf):
                            keep, msg = handle_slash(payload, self.repl)
                    except EOFError:
                        msg = None
                    finally:
                        builtins.input, getpass.getpass = real
                    out = _plain(buf.getvalue())
                    if out:
                        self.ui.emit("notice", text=out, level="plain")
                    if asked:
                        name = payload.split()[0]
                        self.ui.emit("notice", level="warn", text=f"{name} asks questions you answer by typing, so it "
                                     f"lives in the terminal: run `chode {name[1:]}` there (or type {name} in a terminal session).")
                    if msg:
                        self.repl.run_turn(msg)
                        self.repl.system_ref[0] = build_system_prompt(self.repl.client, self.cfg)
            except KeyboardInterrupt:
                self.ui.emit("notice", text="stopped", level="warn")
            except Exception as e:
                self.ui.emit("notice", text=f"error: {e}", level="error")
            finally:
                self.busy = False
                self.repl.app.cancel.clear()
                self.ui.emit("busy", on=False)
                self.ui.emit("status", **self.state_summary())

    def live_cfg(self):
        """The config a runner should start from: what this session is using right now."""
        return dict(self.cfg, provider=self.repl.client.provider, model=self.repl.client.model)

    def state_summary(self):
        c = self.repl.client
        a = self.repl.app
        try:
            from .order import status_line
            order_line, audit = status_line(cfg=self.cfg)
            order = {"line": order_line, "score": audit["score"], "label": audit["label"],
                     "checks": [{"label": ch["label"], "ok": ch["ok"], "detail": ch["detail"]} for ch in audit["checks"]]}
        except Exception:
            order = {"line": "", "score": 0, "label": "", "checks": []}
        try:
            mems = [{"id": e["id"], "kind": e.get("kind"), "scope": e.get("scope"), "text": e["text"]}
                    for e in sorted(a.memory_store().all(), key=lambda x: -x.get("ts", 0))[:30]]
        except Exception:
            mems = []
        from .commands import SLASH_NAMES
        fcfg = self.cfg.get("fleet") or {}
        with self.ui.lock:
            waiting = [{"id": k, **v} for k, v in self.ui.waiting.items()]
        return {"model": c.model, "provider": c.provider, "mode": self.cfg["mode"], "cost": round(c.total_cost, 4),
                "plan": c.api_style == "plan", "ctx": c.context_pct(), "tokens_in": c.total_in, "tokens_out": c.total_out,
                "cwd": str(Path.cwd()), "project": Path.cwd().name, "order": order, "memories": mems, "todos": a.todos,
                "busy": self.busy, "waiting": waiting, "version": VERSION, "name": self.cfg.get("name") or "legend",
                "theme": self.cfg.get("theme", "magenta"), "slash": SLASH_NAMES + ["/" + k for k in self.repl.custom_cmds],
                "fleet": {"runners": fcfg.get("runners", 3), "check": fcfg.get("check", ""), "notify": fcfg.get("notify", True),
                          "max_runners": fcfg.get("max_runners", 6)}}

    # ---- the fleet ----
    def run(self, rid):
        from . import fleet
        with self.fleet_lock:
            if rid in self._runs:
                return self._runs[rid]
        r = fleet.find_run(None, rid)
        if r is None:
            raise fleet.FleetError(f"there is no run {rid} in this project")
        with self.fleet_lock:
            return self._runs.setdefault(rid, r)

    def fleet_state(self):
        """Every run of this project that still has something to show, and the four counts for the header."""
        from . import board, fleet
        with self.fleet_lock:
            if self._fleet_home is None:
                self._fleet_home = fleet.runs_home()
            runs = []
            for fresh in fleet.list_runs(home=self._fleet_home):
                run = self._runs.setdefault(fresh.id, fresh)
                run.meta = fresh.meta
                if run.meta.get("check"):
                    board.start_checks(run, run.meta["check"], self.cfg)
                rows = board.rows_of(run)
                for r in rows:
                    r["hidden_note"] = board.hidden_note(r) if not r["gone"] else ""
                can_undo = (run.dir / "undo" / "manifest.json").exists()
                if all(r["gone"] for r in rows) and not can_undo:
                    continue
                runs.append({"id": run.id, "kind": run.meta.get("kind", "race"), "task": run.meta.get("task", ""),
                             "created": run.meta.get("created", 0), "kept": run.meta.get("kept"), "can_undo": can_undo,
                             "root": str(run.base.root), "runners": rows})
        with self.ui.lock:
            mine = len(self.ui.waiting)
        live = [r for run in runs for r in run["runners"] if not r["gone"]]
        counts = {"need": mine + sum(r["status"] == "waiting" for r in live),
                  "work": int(self.busy and not mine) + sum(r["status"] in ("queued", "starting", "working", "checking") for r in live),
                  "done": sum(r["status"] in ("done", "stopped") for r in live),
                  "fail": sum(r["status"] in ("failed", "lost") for r in live)}
        return {"runs": runs, "counts": counts}

    def start_run(self, task, kind="race", n=None, with_=None, check=None):
        from . import board
        no = board.not_a_task(task.split(None, 1)[0] if (task or "").strip() else "", kind)
        if no:
            raise board.FleetError(f"{task.split(None, 1)[0]} is an option, not a task. Nothing was started. "
                                   "Type what the runners should do; options go first: -n 3 --with claude,codex --check \"pytest -q\"")
        check = (check if check is not None else (self.cfg.get("fleet") or {}).get("check")) if kind == "race" else None
        run = board.start(self.live_cfg(), task, kind=kind, n=n, with_=with_ or None, check=check or None)
        self.repl.fleet_runs.append(run.id)
        self.repl._fleet_seen.add((run.id, "end"))
        with self.fleet_lock:
            self._runs[run.id] = run
        for ln in board.start_notes(run, run.summaries(with_changes=False)):
            self.ui.emit("notice", text=_plain(ln), level="warn")
        return run

    def resume(self, name):
        """Swap the conversation for a saved one of this project and replay it on the page."""
        from .session import SessionStore, session_dir_for_cwd
        if not re.fullmatch(r"[\w.\-]+\.json", name or ""):
            return False
        path = session_dir_for_cwd() / name
        hist = SessionStore.load(path) if path.is_file() else []
        if not hist or self.busy:
            return False
        if path.resolve() != Path(self.repl.store.file).resolve():
            # the conversation on screen goes to its own file first; from now on saves go to the resumed one's
            self.repl.store.switch_to(path, list(self.repl.history), model=self.repl.client.model,
                                      provider=self.repl.client.provider)
        self.repl.history.clear()
        self.repl.history.extend(hist)
        self.repl.client.reset_conversation()
        self.ui.emit("reset")
        for m in hist:
            text = m.get("content") if isinstance(m.get("content"), str) else ""
            if m.get("role") == "user" and text:
                self.ui.emit("user", text=text[:6000])
            elif m.get("role") == "assistant":
                for tc in m.get("tool_calls") or []:
                    self.ui.emit("tool_start", name=tc.get("name", "?"), preview="")
                if text:
                    self.ui.emit("text_start")
                    self.ui.emit("text_end", text=text)
        self.ui.emit("notice", text=f"resumed a saved session ({len(hist)} messages). The one you were in is saved too.", level="info")
        return True


def _upload(body):
    """Save a dropped file under ./.chode/uploads and hand back the @path that attaches it."""
    name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(str(body.get("name") or "file")).name)[-80:] or "file"
    try:
        data = base64.b64decode(body.get("data") or "", validate=True)
    except Exception:
        return None, "that upload wasn't readable"
    if not data or len(data) > UPLOAD_MAX:
        return None, f"files up to {UPLOAD_MAX // (1024 * 1024)} MB can be attached"
    d = Path.cwd() / ".chode" / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    for _ in range(20):                         # two files dropped in the same second never share a name
        dest = d / f"{time.strftime('%H%M%S')}-{secrets.token_hex(2)}-{name}"
        try:
            with open(dest, "xb") as fh:
                fh.write(data)
            return ".chode/uploads/" + dest.name, ""
        except FileExistsError:
            continue
    return None, "that file could not be saved"


SETTINGS = {"theme": lambda v: v if v in ("magenta", "cyan", "green", "yellow", "blue", "red", "white") else None,
            "fleet.runners": lambda v: int(v) if str(v).isdigit() and 1 <= int(v) <= 6 else None,
            "fleet.check": lambda v: str(v)[:300],
            "fleet.notify": lambda v: bool(v) if isinstance(v, bool) else None}


def make_handler(deck):
    token = deck.token
    ui = deck.ui

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else (json.dumps(body) if ctype.startswith("application/json") else body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if "json" in ctype or "text" in ctype else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")       # the token in the address never rides along to a link
            if ctype == "text/html":
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def _stranger(self):
            """Why this request is not from this computer's own browser on the Deck's own page, or None.
            The Host must NAME this computer (127.0.0.1 or localhost, on whatever port: an SSH tunnel may map a
            different one). That stops a web page on another site that has pointed its own name at this port
            (DNS rebinding). A request that says which page it comes from must come from this same address."""
            hosts = self.headers.get_all("Host") or []
            host = hosts[0].strip().lower() if len(hosts) == 1 else ""
            if not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?", host):
                return "this address is not the Deck's"
            origin = self.headers.get("Origin")
            if origin is not None and origin.strip().lower() != "http://" + host:
                return "requests from other sites are refused"
            if (self.headers.get("Sec-Fetch-Site") or "none").lower() not in ("same-origin", "none"):
                return "requests from other sites are refused"
            return None

        def _route(self):
            if self.path.startswith("//") or "\\" in self.path:
                return None, "", {}                 # one way to write each address, so there is one thing to check
            u = urlparse(self.path)
            if u.path == "/":
                return "root", "", {}
            parts = u.path.split("/", 3)            # "", "t", "<token>", "rest"
            if len(parts) < 3 or parts[1] != "t" or not secrets.compare_digest(parts[2].encode(), token.encode()):
                return None, "", {}
            return "api", "/" + (parts[3] if len(parts) > 3 else ""), {k: v[0] for k, v in parse_qs(u.query).items()}

        def do_GET(self):
            why = self._stranger()
            if why:
                return self._send(403, {"error": why})
            kind, sub, q = self._route()
            if kind == "root":
                # No redirect: the key in the link is what keeps other programs on this computer out, so it is
                # never handed to whoever merely asks this port.
                return self._send(404, "This is CHODE's Deck. Open it with the full link CHODE printed in the terminal: "
                                       "the link carries the key for this session.\n", "text/plain")
            if kind is None:
                if self.path.startswith("/t/") and "text/html" in (self.headers.get("Accept") or ""):
                    return self._send(404, STALE_LINK, "text/plain")      # a person followed an old link; say what to do
                return self._send(404, {"error": "not found"})
            if sub == "/ping":
                return self._send(200, {"ok": True, "deck": VERSION})
            if sub == "/":
                from .deck_page import HTML
                return self._send(200, HTML.replace("__TOKEN__", token).replace("__VERSION__", VERSION).replace("__TAGLINE__", TAGLINE), "text/html")
            if sub == "/state":
                s = deck.state_summary()
                s["transcript"] = ui.transcript[-300:]
                return self._send(200, s)
            if sub == "/events":
                return self._events()
            try:
                if sub == "/fleet":
                    return self._send(200, deck.fleet_state())
                if sub == "/fleet/events":
                    evs, nxt = deck.run(q.get("run", "")).events(int(q.get("n", "0")), int(q.get("from", "0")))
                    return self._send(200, {"events": evs, "next": nxt})
                if sub == "/fleet/diff":
                    run, n = deck.run(q.get("run", "")), int(q.get("n", "0"))
                    return self._send(200, {"files": run.changes(n, fresh=True), "diff": run.diff(n)})
                if sub == "/sessions":
                    from .session import search_sessions
                    rows = search_sessions(q.get("q", ""), limit=40)
                    return self._send(200, {"sessions": [{k: r[k] for k in ("file", "ts", "messages", "title", "snippet", "model")} for r in rows]})
            except Exception as e:
                return self._send(200, {"ok": False, "error": str(e)})
            return self._send(404, {"error": "not found"})

        def _events(self):
            q = ui.subscribe()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                self.wfile.write(b": hello\n\n")
                self.wfile.flush()
                while True:
                    try:
                        ev = q.get(timeout=15)
                        self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode("utf-8"))
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                ui.unsubscribe(q)

        def do_POST(self):
            why = self._stranger()
            kind, sub, _q = self._route()
            if why or kind != "api":
                self.close_connection = True     # the body is not read
                return self._send(403 if why else 404, {"error": why or "not found"})
            if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                self.close_connection = True     # the page always sends JSON; a form on another site cannot
                return self._send(415, {"error": "send JSON"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0:
                self.close_connection = True
                return self._send(400, {"error": "bad length"})
            if n > UPLOAD_MAX * 2:
                self.close_connection = True     # the body is not read: nothing left on this connection may be parsed
                return self._send(413, {"error": "too large"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                assert isinstance(body, dict)
            except Exception:
                return self._send(400, {"error": "bad json"})
            try:
                return self._send(200, self._post(sub, body))
            except Exception as e:           # a FleetError carries a sentence written for the user
                return self._send(200, {"ok": False, "error": str(e)})

        def _post(self, sub, body):
            from . import board
            if sub == "/send":
                text = (body.get("message") or "").strip()
                if not text:
                    return {"ok": False, "error": "empty"}
                first = text.split()[0].lower() if text.startswith("/") else ""
                if first in ("/race", "/side"):
                    task, opt = board.split_task(text[len(first):])
                    run = deck.start_run(task, kind=first[1:], n=int(opt["n"]) if str(opt.get("n", "")).isdigit() else None,
                                         with_=opt.get("with"), check=opt.get("check"))
                    return {"ok": True, "run": run.id}
                if first in ("/runs", "/board"):
                    ui.emit("view", view="wall")
                    return {"ok": True}
                if first in ("/gui", "/ride", "/import", "/intro", "/exit", "/quit", "/resume", "/sessions", "/login"):
                    where = "the History list on the left" if first in ("/resume", "/sessions") else "the terminal"
                    ui.emit("notice", text=f"{first} lives in {where}", level="warn")
                    return {"ok": True}
                deck.inbox.put(("cmd" if first else "message", text))
                return {"ok": True}
            if sub == "/answer":
                return {"ok": ui.answer(body.get("id", ""), str(body.get("answer", "")))}
            if sub == "/stop":
                if deck.busy:
                    deck.repl.app.cancel.set()
                return {"ok": deck.busy}
            if sub == "/mode":
                from .config import MODES, save_config
                m = body.get("mode")
                if m in MODES:
                    deck.cfg["mode"] = m
                    save_config(deck.cfg)
                    from .agent import build_system_prompt
                    deck.repl.system_ref[0] = build_system_prompt(deck.repl.client, deck.cfg)
                ui.emit("status", **deck.state_summary())
                return {"ok": m in MODES}
            if sub == "/config":
                key, check = body.get("key"), SETTINGS.get(body.get("key"))
                val = check(body.get("value")) if check else None
                if val is None:
                    return {"ok": False, "error": "that setting can't be changed from here"}
                from .config import save_config, set_config_path
                node = deck.cfg
                for part in key.split(".")[:-1]:
                    node = node.setdefault(part, {})
                node[key.split(".")[-1]] = val
                save_config(deck.cfg)
                ui.emit("status", **deck.state_summary())
                return {"ok": True}
            if sub == "/undo":
                msg = deck.repl.app.checkpoints.undo()
                ui.emit("notice", text=msg or "nothing to undo", level="dim")
                return {"ok": True}
            if sub == "/forget":
                deck.repl.app.memory_store().forget(body.get("id", ""))
                ui.emit("status", **deck.state_summary())
                return {"ok": True}
            if sub == "/resume":
                return {"ok": deck.resume(body.get("file", ""))}
            if sub == "/upload":
                path, err = _upload(body)
                return {"ok": bool(path), "path": path, "error": err}
            if sub == "/fleet/start":
                run = deck.start_run(str(body.get("task") or ""), kind="side" if body.get("kind") == "side" else "race",
                                     n=int(body["n"]) if str(body.get("n", "")).isdigit() else None,
                                     with_=body.get("with") or None, check=body.get("check"))
                return {"ok": True, "run": run.id}
            if sub.startswith("/fleet/"):
                run = deck.run(str(body.get("run") or ""))
                n = int(body["n"]) if str(body.get("n", "")).isdigit() else None
                act = sub[len("/fleet/"):]
                if act == "answer":
                    return {"ok": run.answer(n, str(body.get("id") or ""), str(body.get("answer") or ""))}
                if act == "keep":
                    text = _plain("\n".join(board.keep(run, n)))
                    return {"ok": run.meta.get("kept") == n, "text": text}
                if act == "drop":
                    return {"ok": True, "text": _plain("\n".join(board.drop(run, n if n else "all", force=bool(body.get("force")))))}
                if act == "undo":
                    return {"ok": True, "text": _plain("\n".join(board.undo(run)))}
                if act == "stop":
                    return {"ok": True, "stopped": board.run_stop(run, n)}
                if act == "tell":
                    return {"ok": bool(run.tell(n, str(body.get("text") or "").strip() or "continue"))}
            return {"ok": False, "error": "not found"}

    return H


class _Keys:
    """The keyboard of the terminal the Deck was started from, read one key at a time and never for long. The window
    that runs the Deck then answers when it is typed into, and Ctrl-C gets through on Windows, where one long wait
    would swallow it until the wait ended."""

    def __init__(self):
        self.mode = None
        try:
            if not (sys.stdin and sys.stdin.isatty() and sys.stdout.isatty()):
                return
            if os.name == "nt":
                import msvcrt  # noqa: F401
                self.mode = "win"
            else:
                import termios
                import tty
                self._fd = sys.stdin.fileno()
                self._old = termios.tcgetattr(self._fd)
                tty.setcbreak(self._fd)         # a key at a time, no Enter needed; Ctrl-C still interrupts
                self.mode = "posix"
        except Exception:
            self.mode = None

    def read(self, timeout=0.25):
        """One key, or "" when none came within `timeout` seconds."""
        if self.mode == "win":
            import msvcrt
            end = time.time() + timeout
            while time.time() < end:
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in ("\x00", "\xe0"):          # an arrow or function key: it comes as two, and means nothing here
                        msvcrt.getwch()
                        return ""
                    if ch == "\x03":
                        raise KeyboardInterrupt
                    return ch
                time.sleep(0.05)
            return ""
        if self.mode == "posix":
            import select
            try:
                if select.select([self._fd], [], [], timeout)[0]:
                    data = os.read(self._fd, 64)
                    if not data:                         # the keyboard went away (the terminal closed)
                        self.mode = None
                        return ""
                    return data.decode("utf-8", "ignore")[:1] if len(data) == 1 else ""
            except (OSError, ValueError):
                self.mode = None
            return ""
        time.sleep(timeout)
        return ""

    def close(self):
        if self.mode == "posix":
            try:
                import termios
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)
            except Exception:
                pass
        self.mode = None


def _open_browser(url):
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False


def deck_panel(url, opened, keys):
    """What the terminal says once the Deck runs. Written for someone who has never left a server running in a
    window: it says the quiet is normal, where the app is, and how to stop."""
    lines = ["", "  💻  The Deck is open in your browser." if opened else "  💻  The Deck is running. Open this link in your browser:",
             f"      {url}", "",
             "      This window is the Deck's engine. It stays busy for as long as the Deck is open,",
             "      so it will not take commands. That is normal: it is not frozen. Your app is the browser tab.", ""]
    if keys:
        lines += ["      o        open the Deck in the browser again",
                  "      q        stop the Deck and get this window back  (Ctrl-C does the same)", ""]
    else:
        lines += ["      Ctrl-C stops the Deck.", ""]
    return "\n".join(lines)


STALE_LINK = ("This link belongs to an earlier CHODE Deck.\n\n"
              "Every time the Deck starts it gets a new link, so an old one stops working. Use the link in the CHODE "
              "window that is open now: press o in that window and it opens for you.\n")


_WINDOWS = os.name == "nt"


class _DeckServer(ThreadingHTTPServer):
    """The Deck's web server, with a port that is its own.

    Python's web server asks for SO_REUSEADDR. On Linux and macOS that only lets a restarted server take its old port
    back at once. On Windows it means "bind even if another program is listening on this port": the bind succeeds,
    and which of the two programs a browser reaches is undefined. A Deck left running from before then answered
    for the new one, with "not found", because the key in the new link is not its key. So on Windows the port is
    asked for exclusively, and a port that is in use fails to bind, as it does everywhere else."""
    daemon_threads = True

    def server_bind(self):
        if _WINDOWS:
            self.allow_reuse_address = False
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()


def _whose(port, token):
    """Ask the port for this Deck by its key. True: this Deck answered. False: another program did (so the port is
    not ours, whatever bind said). None: nothing could be asked, which proves nothing either way."""
    try:
        c = HTTPConnection("127.0.0.1", port, timeout=3)
        c.request("GET", f"/t/{token}/ping")
        r = c.getresponse()
        body = r.read(300)
        c.close()
    except Exception:
        return None
    return r.status == 200 and b'"deck"' in body


def _listen(deck, port, tries=20):
    """Serve the Deck on the first port from `port` on that is really this Deck's. Returns (server, port) or
    (None, None)."""
    for p in range(port, port + tries):
        try:
            httpd = _DeckServer(("127.0.0.1", p), make_handler(deck))
        except OSError:
            continue
        # The page is served from its own thread and the session warms up on another, so the terminal's thread is
        # never stuck in a wait: the link is on screen in a moment, and a key or Ctrl-C is always heard.
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True).start()
        if _whose(p, deck.token) is False or _whose(p, deck.token) is False:    # twice: who answers may vary
            httpd.shutdown()
            httpd.server_close()
            continue
        return httpd, p
    return None, None


def serve(cfg, repl=None):
    print("\n  starting the Deck…", flush=True)
    deck = Deck(cfg, repl)
    wanted = int((cfg.get("gui") or {}).get("port", 7331) or 7331)
    httpd, port = _listen(deck, wanted)
    if httpd is None:
        print("  could not find a free port for the Deck (tried %d to %d). Close another CHODE Deck, or run "
              "`chode gui --port 7400`." % (wanted, wanted + 19))
        if not deck.owned:
            deck.stop()
        return
    url = f"http://127.0.0.1:{port}/t/{deck.token}/"
    if port != wanted:
        print(f"  port {wanted} is busy (an older CHODE Deck may still be open, or one has only just closed),\n"
              f"  so this Deck is on port {port}. Old links will not open it; the link below will.", flush=True)
    opened = bool((cfg.get("gui") or {}).get("open_browser", True)) and _open_browser(url)
    keys = _Keys()
    print(deck_panel(url, opened, bool(keys.mode)), flush=True)
    t0 = time.time()
    deck.start(wait=False)
    told = False
    try:
        while True:
            if not told and deck.ready.is_set():
                told = True
                took = time.time() - t0
                print("      ready" + (f" (warming up took {took:.0f} s)" if took >= 3 else "") + "\n", flush=True)
            k = keys.read(0.25).lower()
            if k == "q":
                break
            if k in ("o", "\r", "\n"):
                print("      opened the Deck in your browser again" if _open_browser(url)
                      else f"      could not open a browser from here. Paste this link into one: {url}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        keys.close()
        print("\n  closing the Deck…", flush=True)
        closer = threading.Thread(target=_close, args=(httpd, deck), daemon=True)
        closer.start()
        try:
            end = time.time() + 30            # the goodbye may ask the model what to remember; it is not allowed to hold the window
            while closer.is_alive() and time.time() < end:
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass                               # a second Ctrl-C: the session is already saved, so just go
        print("  deck closed", flush=True)


def _close(httpd, deck):
    try:
        stopper = threading.Thread(target=httpd.shutdown, daemon=True)      # waits on the serving thread; never for long
        stopper.start()
        stopper.join(3)
        httpd.server_close()
    except Exception:
        pass
    finally:
        deck.stop()
