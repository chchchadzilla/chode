"""The Deck: the page's house rules, and the server behind it (in-process, over real HTTP, scripted model)."""
import base64
import http.client
import json
import re
import shutil
import subprocess
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from chode import gui
from chode.config import save_config
from chode.deck_page import HTML
from test_fleet import git, seed

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")


# --------------------------------------------------------------------------
# The page
# --------------------------------------------------------------------------

def test_every_colour_is_a_token():
    """Colour means state. All of it lives in the :root blocks at the top; nothing below them writes a hex value."""
    style = HTML[HTML.index("<style>"):HTML.index("</style>")]
    last_root = max(m.end() for m in re.finditer(r":root[^{]*\{[^}]*\}", style))
    tokens, rest = style[:last_root], style[last_root:] + HTML[HTML.index("</style>"):]
    assert len(re.findall(r"#[0-9a-fA-F]{6}\b", tokens)) > 30
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b(?![\w-])", re.sub(r"&#\d+;", "", rest)) == []
    assert not re.search(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklch|oklab)\(", rest), "a colour written out below the tokens"
    named = r"(?:color|background|border(?:-\w+)?|outline|fill|stroke)\s*:\s*(?:red|green|blue|yellow|orange|purple|pink|gray|grey|black|white|magenta|cyan)\b"
    assert not re.search(named, rest), "a named colour below the tokens"
    for name in ("--need", "--work", "--done", "--fail", "--stale", "--accent", "--bg", "--text"):
        assert tokens.count(name + ":") >= 3, f"{name} needs a dark value and two light ones"


def test_the_page_loads_nothing_from_anywhere():
    assert not re.search(r"""(?:src|href)\s*=\s*["'](?:https?:)?//""", HTML)
    assert not re.search(r"url\(\s*['\"]?(?:https?:)?//", HTML) and "@import" not in HTML
    assert "<script src" not in HTML and "<link rel=\"stylesheet\"" not in HTML
    # nor may its script reach out: every request it makes goes through api(), which is this same server
    script = HTML[HTML.index("<script>"):]
    assert not re.search(r"""['"`](?:https?|wss?):""", script), "an absolute address in the page's script"
    for reach in ("XMLHttpRequest", "WebSocket", "sendBeacon", "importScripts", "import(", "<iframe", "<object", "<embed", "eval("):
        assert reach not in HTML, f"{reach} in the page"
    assert script.count("fetch(") == script.count("fetch(api(p)") == 2 and script.count("new EventSource(") == script.count("new EventSource(api('events'))") == 1
    assert len(HTML.encode("utf-8")) < 60_000                       # the whole app; Orca's installer is over 200 MB


def test_three_nouns_and_six_state_words():
    visible = re.sub(r"<script>.*?</script>|<style>.*?</style>", " ", HTML, flags=re.S)
    script = HTML[HTML.index("<script>"):]
    for banned in ("worktree", "workspace", "agent", "orchestrat", "swarm", "bot"):
        assert not re.search(rf"\b{banned}", visible, re.I), f"'{banned}' is not one of the Deck's words"
        if banned != "bot":                                           # `bot` is also a CSS class and a method name in the code
            assert not re.search(rf"\b{banned}", script, re.I), f"'{banned}' in the page's script"
    words = re.search(r"const WORD=\{([^}]*)\}", script).group(1)
    assert set(re.findall(r":'([^']+)'", words)) == {"Working", "Checking", "Needs you", "Done", "Failed", "Stopped", "Stale"}
    assert 'aria-live="polite"' in HTML and "prefers-reduced-motion" in HTML and "forced-colors" in HTML and "<main" in HTML


# --------------------------------------------------------------------------
# The server
# --------------------------------------------------------------------------

def reply(body):
    msgs = body.get("messages") or []
    lu = max((i for i, m in enumerate(msgs) if m.get("role") == "user"), default=-1)
    task = str(msgs[lu].get("content")).split("The task:")[-1] if lu >= 0 else ""
    step = sum(1 for m in msgs[lu + 1:] if m.get("role") == "assistant")
    if "ponder" in task and step == 0:
        time.sleep(20)                      # a model that takes a long time to say its first word
    if "slow" in task:
        plan = [{"content": "", "tool_calls": [{"name": "bash", "arguments": {"command": "sleep 30"}}]}, "slept"]
    elif "command" in task:
        plan = [{"content": "", "tool_calls": [{"name": "bash", "arguments": {"command": "echo built > built.txt"}}]}, "Built it."]
    else:
        plan = [{"content": "Adding it.", "tool_calls": [{"name": "write_file", "arguments": {"path": "new.txt", "content": "made\n"}}]}, "Done. Made new.txt."]
    return plan[step] if step < len(plan) else "ok"


class Client:
    def __init__(self, port, token):
        self.port, self.token = port, token

    def raw(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        head = {"Content-Type": "application/json", **(headers or {})}
        if "Host" in head:                  # http.client adds its own Host unless told not to
            c.putrequest(method, path, skip_host=True)
            data = json.dumps(body).encode() if body is not None else b""
            for k, v in {**head, "Content-Length": str(len(data))}.items():
                c.putheader(k, v)
            c.endheaders(data)
        else:
            c.request(method, path, body=json.dumps(body) if body is not None else None, headers=head)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def get(self, path):
        return json.loads(self.raw("GET", f"/t/{self.token}/{path}")[1])

    def post(self, path, body=None):
        return json.loads(self.raw("POST", f"/t/{self.token}/{path}", body or {})[1])

    def until(self, what, secs=60):
        end = time.time() + secs
        while time.time() < end:
            v = what()
            if v:
                return v
            time.sleep(0.15)
        raise AssertionError("timed out: " + json.dumps(self.get("state"))[:1500])


@pytest.fixture
def deck(project, mock_llm):
    repo, cfg, app = project
    seed(repo)
    with mock_llm(script=reply) as m:
        cfg.update(provider="local", model="mock-1", mode="ask")
        cfg["base_urls"] = {"local": m.url}
        cfg["fleet"]["runners"] = 2
        save_config(cfg)                    # runners are separate processes: they read the config from disk
        d = gui.Deck(cfg)
        d.start()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), gui.make_handler(d))
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            yield repo, d, Client(httpd.server_address[1], d.token), m
        finally:
            from chode import fleet
            for run in fleet.list_runs(repo):
                run.drop_all()
            httpd.shutdown()
            httpd.server_close()
            d.stop()


def test_the_token_is_the_door_and_the_page_is_sealed(deck):
    repo, d, c, m = deck
    # the bare address hands out nothing: any program on this computer can ask it, so it must not lead to the key
    r, body = c.raw("GET", "/")
    assert r.status == 404 and r.getheader("Location") is None and d.token.encode() not in body
    assert d.token not in str(r.getheaders()) and b"terminal" in body
    for path in ("/t/wrong/", "/t/wrong/state", f"/t/{d.token}x/state", f"/t/{d.token[:-1]}/state", "/state", "/t/", "/t"):
        assert c.raw("GET", path)[0].status == 404
    assert c.raw("POST", "/t/wrong/send", {"message": "hi"})[0].status == 404
    r, page = c.raw("GET", f"/t/{d.token}/")
    csp = r.getheader("Content-Security-Policy")
    assert r.status == 200 and "default-src 'none'" in csp and "connect-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "base-uri 'none'" in csp and "form-action 'none'" in csp and "http" not in csp and "*" not in csp
    assert r.getheader("X-Content-Type-Options") == "nosniff" and r.getheader("Cache-Control") == "no-store"
    # a page on another site, even one that has pointed its own name at this port, is turned away with the key in hand
    good = f"/t/{d.token}/state"
    port = c.port
    for headers in ({"Host": f"evil.example:{port}"}, {"Host": "evil.example"}, {"Host": f"127.0.0.1.evil.example:{port}"},
                    {"Host": f"localhost.evil.example:{port}"}, {"Host": ""}, {"Host": "localhost:evil.example"},
                    {"Host": f"127.0.0.1:{port}.evil.example"}, {"Host": f"127.0.0.1:{port}@evil.example"},
                    {"Host": f"evil.example@127.0.0.1:{port}"}, {"Host": "127.1"}, {"Host": f"localhost.:{port}"},
                    {"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": f"http://127.0.0.1:{port + 1}"},
                    {"Origin": f"http://localhost:{port}"},                 # another local page: not the Deck's own origin
                    {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}):
        assert c.raw("GET", good, headers=headers)[0].status == 403, headers
        assert c.raw("POST", f"/t/{d.token}/send", {"message": "/mode yolo"}, headers=headers)[0].status == 403, headers
    for headers in ({"Host": f"localhost:{port}"}, {"Origin": f"http://127.0.0.1:{port}"}, {"Sec-Fetch-Site": "same-origin"},
                    {"Sec-Fetch-Site": "none"}, {"Origin": f"http://localhost:{port}", "Host": f"localhost:{port}"},
                    {"Origin": "http://localhost:8000", "Host": "localhost:8000"}):      # reached through a forwarded port
        assert c.raw("GET", good, headers=headers)[0].status == 200, headers
    # what a form on another site could send (no JSON content type) is refused before it is read
    for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data", ""):
        assert c.raw("POST", f"/t/{d.token}/mode", {"mode": "yolo"}, headers={"Content-Type": ctype})[0].status == 415
    assert c.get("state")["mode"] == "ask"
    assert r.getheader("Referrer-Policy") == "no-referrer" and r.getheader("X-Frame-Options") == "DENY"
    assert d.token.encode() in page and b"__TOKEN__" not in page and b"__VERSION__" not in page
    s = c.get("state")
    assert s["project"] == repo.name and s["mode"] == "ask" and s["provider"] == "local" and "/race" in s["slash"]
    assert c.raw("POST", f"/t/{d.token}/send", None)[0].status in (200, 400)


def test_a_turn_asks_waits_and_can_be_stopped(deck):
    repo, d, c, m = deck
    assert c.post("send", {"message": "add a file"})["ok"]
    card = c.until(lambda: next((e for e in c.get("state")["transcript"] if e["kind"] == "permission"), None))
    assert card["name"] == "write_file" and "+made" in card["diff"]
    st = c.get("state")
    assert st["waiting"][0]["id"] == card["id"] and c.get("fleet")["counts"] == {"need": 1, "work": 0, "done": 0, "fail": 0}
    assert not (repo / "new.txt").exists()
    assert c.post("answer", {"id": card["id"], "answer": "y"})["ok"] and not c.post("answer", {"id": "nope", "answer": "y"})["ok"]
    c.until(lambda: any(e["kind"] == "text_end" and "Done. Made new.txt." in e.get("text", "") for e in c.get("state")["transcript"]))
    assert (repo / "new.txt").read_text(encoding="utf-8") == "made\n" and c.get("state")["waiting"] == []
    assert any(e["kind"] == "resolved" and e.get("answer") == "y" for e in c.get("state")["transcript"])
    # stop: a 30-second command ends in well under that
    assert c.post("mode", {"mode": "yolo"})["ok"] and not c.post("mode", {"mode": "godmode"})["ok"]
    assert not c.post("stop")["ok"]                                   # nothing running
    c.post("send", {"message": "do the slow thing"})
    c.until(lambda: any(e["kind"] == "tool_start" and "sleep 30" in e.get("preview", "") for e in c.get("state")["transcript"]))
    t0 = time.time()
    assert c.post("stop")["ok"]
    c.until(lambda: not c.get("state")["busy"], secs=15)
    assert time.time() - t0 < 10 and c.get("state")["busy"] is False
    # history: found by what was said, and resumable; a made-up file name is refused
    hits = c.get("sessions?q=slow+thing")["sessions"]
    assert len(hits) == 1 and hits[0]["title"] == "add a file" and "path" not in hits[0]
    for bad in ("../../etc/passwd", "x.json/../y", "", "nope.json"):
        assert not c.post("resume", {"file": bad})["ok"]
    assert c.post("resume", {"file": hits[0]["file"]})["ok"]
    assert any(e["kind"] == "notice" and "resumed" in e["text"] for e in c.get("state")["transcript"])


def test_a_race_from_the_page_to_keep_and_undo(deck):
    repo, d, c, m = deck
    assert "what should they do" in c.post("fleet/start", {"task": "  "})["error"]
    rid = c.post("fleet/start", {"task": "add a file", "kind": "race"})["run"]
    f = c.until(lambda: (lambda f: f if f["counts"]["done"] == 2 else None)(c.get("fleet")), secs=90)
    run = f["runs"][0]
    assert run["id"] == rid and run["kind"] == "race" and [r["word"] for r in run["runners"]] == ["Done", "Done"]
    assert all(r["files"] == 1 and r["added"] == 1 and r["final"].startswith("Done.") for r in run["runners"])
    assert not (repo / "new.txt").exists() and git(["status", "--porcelain"], repo) == ""
    evs = c.get(f"fleet/events?run={rid}&n=1&from=0")
    assert evs["events"][0]["kind"] == "user" and evs["next"] > 0 and c.get(f"fleet/events?run={rid}&n=1&from={evs['next']}")["events"] == []
    diff = c.get(f"fleet/diff?run={rid}&n=2")
    assert diff["files"] == [{"path": "new.txt", "status": "A", "added": 1, "deleted": 0, "binary": False}] and "+made" in diff["diff"]
    assert "no run" in c.get("fleet/diff?run=nope&n=1")["error"]
    assert c.post("fleet/tell", {"run": rid, "n": 1, "text": "run a command please"})["ok"]       # a follow-up; this one asks
    w = c.until(lambda: next((r for r in c.get("fleet")["runs"][0]["runners"] if r["status"] == "waiting"), None), secs=60)
    assert w["n"] == 1 and "echo built" in w["waiting"]["summary"] and w["waiting"]["danger"] is False
    assert not c.post("fleet/answer", {"run": rid, "n": 1, "id": "../x", "answer": "y"})["ok"]
    assert c.post("fleet/answer", {"run": rid, "n": 1, "id": w["waiting"]["id"], "answer": "y"})["ok"]
    c.until(lambda: c.get("fleet")["counts"]["done"] == 2, secs=60)
    kept = c.post("fleet/keep", {"run": rid, "n": 1})
    assert kept["ok"] and "kept runner 1" in kept["text"] and (repo / "built.txt").exists() and (repo / "new.txt").exists()
    after = c.get("fleet")["runs"][0]
    assert after["kept"] == 1 and after["can_undo"] and all(r["gone"] for r in after["runners"])
    assert "put back 2 files" in c.post("fleet/undo", {"run": rid})["text"] and not (repo / "built.txt").exists()
    assert c.get("fleet")["runs"] == []                               # nothing left to show: the run leaves the wall


def test_slash_race_starts_a_run_and_small_doors_stay_shut(deck):
    repo, d, c, m = deck
    for bad in (c.post("send", {"message": "/race --help"}), c.post("send", {"message": "/side -n 2 --bogus fix it"}),
                c.post("fleet/start", {"task": "--help", "kind": "race"})):      # an option is never a task
        assert not bad["ok"] and "is an option, not a task. Nothing was started" in bad["error"], bad
    assert c.get("fleet")["runs"] == []
    out = c.post("send", {"message": "/side add a file"})
    assert out["ok"] and out["run"]
    c.until(lambda: c.get("fleet")["counts"]["done"] == 1, secs=90)
    assert c.get("fleet")["runs"][0]["kind"] == "side" and len(c.get("fleet")["runs"][0]["runners"]) == 1
    assert c.post("fleet/drop", {"run": out["run"], "n": 0})["text"].startswith("dropped runner 1")
    # settings: a short allow-list, nothing else
    assert c.post("config", {"key": "fleet.runners", "value": "3"})["ok"] and c.get("state")["fleet"]["runners"] == 3
    assert c.post("config", {"key": "fleet.check", "value": "pytest -q"})["ok"] and c.get("state")["fleet"]["check"] == "pytest -q"
    for key, val in (("api_keys.openai", "sk-x"), ("mode", "yolo"), ("bash_allow", "rm"), ("fleet.runners", "99"), ("theme", "plaid")):
        assert not c.post("config", {"key": key, "value": val})["ok"]
    # uploads: the name is flattened, the size is capped, the path is inside the project
    up = c.post("upload", {"name": "../../evil name (1).txt", "data": base64.b64encode(b"hello").decode()})
    assert up["ok"] and re.fullmatch(r"\.chode/uploads/\d{6}-[0-9a-f]{4}-evil_name__1_\.txt", up["path"])
    assert (repo / up["path"]).read_bytes() == b"hello" and not (repo.parent / "evil name (1).txt").exists()
    assert not c.post("upload", {"name": "x", "data": "!!not base64!!"})["ok"] and not c.post("upload", {"name": "x", "data": ""})["ok"]
    try:                                                              # refused before the body is read: a 413, or the
        assert c.raw("POST", f"/t/{d.token}/upload", {"name": "big", "data": "A" * (gui.UPLOAD_MAX * 2 + 10)})[0].status == 413
    except OSError:                                                   # connection closing under a client still sending
        pass
    assert not list((repo / ".chode" / "uploads").glob("*big*")) and c.get("state")["project"] == repo.name
    assert c.post("nothing-here")["error"] == "not found"


def test_stop_is_noticed_while_the_model_has_not_said_a_word(deck):
    """Pressing Stop while "thinking" used to wait for the model's answer (seven seconds, measured)."""
    repo, d, c, m = deck
    c.post("mode", {"mode": "yolo"})
    c.post("send", {"message": "ponder this for a long while"})
    c.until(lambda: c.get("state")["busy"] and m.requests)
    time.sleep(0.5)                                                   # the request is out; nothing has come back
    t0 = time.time()
    assert c.post("stop")["ok"]
    c.until(lambda: not c.get("state")["busy"], secs=10)
    assert time.time() - t0 < 2.0, f"stop took {time.time() - t0:.1f}s"
    assert not any(e["kind"] == "text_end" for e in c.get("state")["transcript"])        # it never got to answer
    # and the session is still usable afterwards
    c.post("send", {"message": "add a file"})
    c.until(lambda: any(e["kind"] == "text_end" and "Done. Made new.txt." in e.get("text", "") for e in c.get("state")["transcript"]))


def test_a_stream_that_goes_quiet_can_be_stopped_and_is_closed():
    from chode import state
    from chode.llm import LLMClient

    class Quiet:
        closed = False

        def iter_lines(self, decode_unicode=True):
            yield "data: {\"a\": 1}"
            while not self.closed:
                time.sleep(0.05)                                      # the model is "thinking" between two words

        def close(self):
            self.closed = True
    app = state.set_app(state.App({}, ui=None))
    try:
        resp = Quiet()
        assert list(zip(range(1), LLMClient._lines(resp))) == [(0, "data: {\"a\": 1}")]      # a terminal: read directly
        resp.closed = True
        app.stoppable = True
        resp = Quiet()
        got, t0 = [], time.time()
        threading.Timer(0.4, app.cancel.set).start()
        with pytest.raises(KeyboardInterrupt):
            for line in LLMClient._lines(resp):
                got.append(line)
        assert got == ["data: {\"a\": 1}"] and time.time() - t0 < 1.5 and resp.closed
        # the same for a call that has not answered at all, and for the wait between two retries
        app.cancel.clear()
        threading.Timer(0.3, app.cancel.set).start()
        t0 = time.time()
        with pytest.raises(KeyboardInterrupt):
            state.interruptible(lambda: time.sleep(10))
        assert time.time() - t0 < 1.5
        with pytest.raises(KeyboardInterrupt):
            state.pause(10)
        app.cancel.clear()
        assert state.interruptible(lambda: 41 + 1) == 42
        with pytest.raises(ZeroDivisionError):
            state.interruptible(lambda: 1 / 0)
    finally:
        state.set_app(None)


def test_resuming_a_session_never_writes_over_the_one_you_left(deck):
    repo, d, c, m = deck
    from chode.session import SessionStore, session_dir_for_cwd
    c.post("mode", {"mode": "yolo"})
    c.post("send", {"message": "add a file"})                         # conversation A, in the Deck's own session file
    c.until(lambda: any(e["kind"] == "text_end" and "Done. Made new.txt." in e.get("text", "") for e in c.get("state")["transcript"]))
    c.until(lambda: not c.get("state")["busy"])
    file_a = Path(d.repl.store.file)
    a_before = SessionStore.load(file_a)
    assert a_before and "add a file" in str(a_before)
    old = session_dir_for_cwd() / "20200101-000000.json"              # conversation B, saved long ago
    old.write_text(json.dumps({"cwd": str(repo), "ts": 1, "meta": {"model": "mock-1"},
                               "history": [{"role": "user", "content": "the old conversation"},
                                           {"role": "assistant", "content": "an old answer", "tool_calls": []}]}), encoding="utf-8")
    assert c.post("resume", {"file": old.name})["ok"]
    assert Path(d.repl.store.file) == old
    c.post("send", {"message": "add a file"})                         # one more turn, now inside B
    c.until(lambda: len([e for e in c.get("state")["transcript"] if e["kind"] == "text_end" and "Done." in e.get("text", "")]) >= 1)
    c.until(lambda: not c.get("state")["busy"])
    assert SessionStore.load(file_a) == a_before, "the conversation you left was overwritten"
    b_now = SessionStore.load(old)
    assert b_now[0]["content"] == "the old conversation" and len(b_now) > 2
    assert c.post("resume", {"file": file_a.name})["ok"] and SessionStore.load(old) == b_now      # and back again


def test_the_terminal_resume_keeps_both_conversations(project, monkeypatch):
    repo, cfg, app = project
    from chode.commands import handle_slash
    from chode.repl import Repl
    from chode.session import SessionStore, session_dir_for_cwd
    repl = Repl(cfg, None)
    repl.history.extend([{"role": "user", "content": "what I was doing"}, {"role": "assistant", "content": "ok", "tool_calls": []}])
    repl.store.save(repl.history)
    mine = Path(repl.store.file)
    old = session_dir_for_cwd() / "20200101-000000.json"
    old.write_text(json.dumps({"cwd": str(repo), "ts": 1, "meta": {}, "history": [{"role": "user", "content": "long ago"}]}), encoding="utf-8")
    monkeypatch.setattr("builtins.input", lambda *_a: "1")
    handle_slash("/resume long ago", repl)
    assert repl.history == [{"role": "user", "content": "long ago"}] and Path(repl.store.file) == old
    repl.history.append({"role": "assistant", "content": "and now more", "tool_calls": []})
    repl.store.save(repl.history)
    assert [m["content"] for m in SessionStore.load(mine)] == ["what I was doing", "ok"]
    assert [m["content"] for m in SessionStore.load(old)] == ["long ago", "and now more"]


def test_a_stop_between_two_tools_leaves_no_call_unanswered(project):
    repo, cfg, app = project
    from chode.repl import Repl
    repl = Repl(cfg, None)
    calls = [{"id": "c1", "name": "bash", "arguments": {}}, {"id": "c2", "name": "bash", "arguments": {}}, {"id": "c3", "name": "bash", "arguments": {}}]
    repl.history.extend([{"role": "user", "content": "go"}, {"role": "assistant", "content": "", "tool_calls": calls},
                         {"role": "tool", "tool_call_id": "c1", "name": "bash", "content": "ran"}])      # stopped right here
    repl._repair_history()
    assert [m.get("tool_call_id") for m in repl.history[2:]] == ["c1", "c2", "c3"]
    assert repl.history[2]["content"] == "ran" and "interrupted" in repl.history[3]["content"]
    before = list(repl.history)
    repl._repair_history()
    assert repl.history == before                                     # nothing to add the second time
    repl.history.append({"role": "assistant", "content": "done", "tool_calls": []})
    repl._repair_history()
    assert repl.history[-1]["content"] == "done"


def test_a_command_that_wants_the_keyboard_never_hangs_the_deck(deck):
    repo, d, c, m = deck
    for cmd in ("/plans", "/resume"):
        t0 = time.time()
        c.post("send", {"message": cmd})
        c.until(lambda: not c.get("state")["busy"], secs=20)
        assert time.time() - t0 < 15
    notes = [e["text"] for e in c.get("state")["transcript"] if e["kind"] == "notice"]
    assert any("/plans" in n and "terminal" in n for n in notes), notes
    assert c.post("send", {"message": "/help"})["ok"]                 # and the worker is still alive
    c.until(lambda: any(e["kind"] == "notice" and "/race" in e["text"] for e in c.get("state")["transcript"]))
    import builtins
    import getpass
    assert builtins.input.__module__ == "builtins" and getpass.getpass.__module__ == "getpass"      # put back afterwards


def test_two_files_dropped_in_the_same_second_keep_their_own_names(project):
    repo, cfg, app = project
    data = base64.b64encode(b"one").decode()
    paths = {gui._upload({"name": "shot.png", "data": data})[0] for _ in range(12)}
    assert len(paths) == 12 and all(p.startswith(".chode/uploads/") and p.endswith("-shot.png") for p in paths)
    assert all((repo / p).read_bytes() == b"one" for p in paths)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node to run the page's own function")
def test_the_diff_view_keeps_lines_that_look_like_file_headers():
    """A removed SQL comment is `--- old comment` in a diff and an added `++i` is `+++i`. The page took those for
    the `---`/`+++` file header, dropped them, and numbered every line after them wrongly."""
    script = HTML[HTML.index("<script>"):]
    fn = script[script.index("function parseDiff(text){"):script.index("async function loadDiff(){")]
    diff = "\n".join([
        "diff --git a/q.sql b/q.sql", "index 1111111..2222222 100644", "--- a/q.sql", "+++ b/q.sql",
        "@@ -1,4 +1,4 @@ select", " select 1;", "--- old comment", "-++ weird", "+-- new comment", "+++ plus", " end;",
        "\\ No newline at end of file",
        "diff --git a/one.txt b/one.txt", "new file mode 100644", "index 0000000..3333333", "--- /dev/null", "+++ b/one.txt",
        "@@ -0,0 +1 @@", "+diff --git a/fake b/fake",
        "diff --git a/pic.png b/pic.png", "index 1..2 100644", "Binary files a/pic.png and b/pic.png differ", ""])
    js = fn + "\nlet d='';process.stdin.on('data',c=>d+=c).on('end',()=>console.log(JSON.stringify(parseDiff(d))))"
    out = subprocess.run(["node", "-e", js], input=diff, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    files = json.loads(out.stdout)
    assert [f["path"] for f in files] == ["q.sql", "one.txt", "pic.png"]
    rows = [(r["t"], r.get("o"), r.get("n"), r["text"]) for r in files[0]["rows"]]
    assert rows == [("hunk", None, None, "@@ -1,4 +1,4 @@ select"), ("ctx", 1, 1, "select 1;"), ("del", 2, None, "-- old comment"),
                    ("del", 3, None, "++ weird"), ("add", None, 2, "-- new comment"), ("add", None, 3, "++ plus"), ("ctx", 4, 4, "end;")]
    assert [(r["t"], r.get("n"), r["text"]) for r in files[1]["rows"]][1:] == [("add", 1, "diff --git a/fake b/fake")]
    assert files[2]["rows"] == [{"t": "hunk", "text": "binary file changed"}]
