"""The Deck: the page's house rules, and the server behind it (in-process, over real HTTP, scripted model)."""
import base64
import http.client
import json
import re
import shutil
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
    for name in ("--need", "--work", "--done", "--fail", "--stale", "--accent", "--bg", "--text"):
        assert tokens.count(name + ":") >= 3, f"{name} needs a dark value and two light ones"


def test_the_page_loads_nothing_from_anywhere():
    assert not re.search(r"""(?:src|href)\s*=\s*["'](?:https?:)?//""", HTML)
    assert not re.search(r"url\(\s*['\"]?(?:https?:)?//", HTML) and "@import" not in HTML
    assert "<script src" not in HTML and "<link rel=\"stylesheet\"" not in HTML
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

    def raw(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers={"Content-Type": "application/json"})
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
    r, _ = c.raw("GET", "/")
    assert r.status == 302 and r.getheader("Location") == f"/t/{d.token}/"
    for path in ("/t/wrong/", "/t/wrong/state", f"/t/{d.token}x/state", "/state", "/t/"):
        assert c.raw("GET", path)[0].status == 404
    assert c.raw("POST", "/t/wrong/send", {"message": "hi"})[0].status == 404
    r, page = c.raw("GET", f"/t/{d.token}/")
    csp = r.getheader("Content-Security-Policy")
    assert r.status == 200 and "default-src 'none'" in csp and "connect-src 'self'" in csp and "frame-ancestors 'none'" in csp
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
    assert up["ok"] and re.fullmatch(r"\.chode/uploads/\d{6}-evil_name__1_\.txt", up["path"])
    assert (repo / up["path"]).read_bytes() == b"hello" and not (repo.parent / "evil name (1).txt").exists()
    assert not c.post("upload", {"name": "x", "data": "!!not base64!!"})["ok"] and not c.post("upload", {"name": "x", "data": ""})["ok"]
    try:                                                              # refused before the body is read: a 413, or the
        assert c.raw("POST", f"/t/{d.token}/upload", {"name": "big", "data": "A" * (gui.UPLOAD_MAX * 2 + 10)})[0].status == 413
    except OSError:                                                   # connection closing under a client still sending
        pass
    assert not list((repo / ".chode" / "uploads").glob("*big*")) and c.get("state")["project"] == repo.name
    assert c.post("nothing-here")["error"] == "not found"
