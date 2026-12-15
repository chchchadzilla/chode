"""Nothing CHODE does when it starts may hold the terminal in silence.

A person reported that opening the Deck "froze PowerShell". Three things could do that, and each has a test here:
the Deck did all its start-up work before it printed a word (and on Windows the waits in that work swallow Ctrl-C);
the automatic backup visited every file of a folder before it looked at a limit; and once the Deck ran, the terminal
said one line and then ignored the keyboard, which reads as frozen to anyone who has not run a server in a window.
"""
import json
import os
import queue
import re
import socket
import sys
import threading
import time
import unicodedata
from http.client import HTTPConnection
from pathlib import Path

import pytest

from chode import gui, mcp, menu, order
from chode.config import save_config
from chode.repl import Repl
from chode.ui import SilentUI


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(what, secs=20, step=0.05):
    end = time.time() + secs
    while time.time() < end:
        v = what()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("timed out")


# ---- the menu ----

def test_every_menu_row_starts_in_the_same_column():
    # A terminal gives two columns to a character Unicode marks wide (W) and one to the rest. An icon made of two
    # characters (a heart plus the invisible "draw me as a picture" mark) is counted differently by every terminal.
    for icon, label, _desc, _action in menu.MENU_ITEMS:
        assert len(icon) == 1, f"{label}: the icon {icon!r} is more than one character"
        assert unicodedata.east_asian_width(icon) == "W", f"{label}: the icon {icon!r} is drawn one column narrow"
    rows = [menu._menu_row(item, False) for item in menu.MENU_ITEMS]
    plain = [re.sub(r"\x1b\[[0-9;]*m", "", r) for r in rows]
    assert {r.index(item[1]) for r, item in zip(plain, menu.MENU_ITEMS)} == {5}       # 3 spaces, the icon (one character), a space


# ---- the backup ----

def big_folder(root, n):
    root.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        d = root / f"d{i % 7}"
        d.mkdir(exist_ok=True)
        (d / f"f{i}.txt").write_text("x" * 10)
    return root


def test_auto_backup_gives_up_at_its_limit_instead_of_visiting_every_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = big_folder(tmp_path / "stuff", 120)
    cfg = {"order": {"auto_backup_hours": 24, "auto_backup_max_files": 50}}
    seen = []
    real_walk = os.walk

    def counting_walk(top, *a, **k):
        for step in real_walk(top, *a, **k):
            seen.append(step[0])
            yield step
    monkeypatch.setattr(order.os, "walk", counting_walk)
    r = order.maybe_auto_backup(root, cfg)
    assert r["ok"] is False and "more than 50 files" in r["reason"]
    assert len(seen) < 8, "the walk went on after the limit was passed"        # 7 folders of ~17 files and the top
    assert order.list_backups(root) == []

    cfg["order"]["auto_backup_max_files"] = 500
    r = order.maybe_auto_backup(root, cfg)
    assert r["ok"] and r["files"] == 120 and len(order.list_backups(root)) == 1
    assert not list(Path(r["path"]).parent.glob("*.part"))

    # the size limit is checked while walking too, and says so in megabytes
    big = tmp_path / "heavy"
    big.mkdir()
    for i in range(5):
        (big / f"b{i}.bin").write_bytes(b"0" * 400_000)
    r = order.backup(big, {"order": {}}, max_mb=1)
    assert r["ok"] is False and "more than 1 MB" in r["reason"] and order.list_backups(big) == []


def test_the_home_folder_and_the_top_of_a_drive_are_never_backed_up_automatically(tmp_path, monkeypatch):
    home = big_folder(tmp_path / "home", 10)
    monkeypatch.setattr(order.Path, "home", classmethod(lambda cls: home))

    def no_walk(*a, **k):
        raise AssertionError("the home folder was walked")
    monkeypatch.setattr(order.os, "walk", no_walk)
    r = order.maybe_auto_backup(home, {"order": {"auto_backup_hours": 24}})
    assert r["ok"] is False and "home folder" in r["reason"]
    assert "top of a drive" in order.not_a_project(Path(home.anchor))
    assert order.not_a_project(home / "d1") == ""


def test_a_backup_that_was_cut_off_is_never_listed_as_one(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = big_folder(tmp_path / "proj", 5)
    r = order.backup(root, {"order": {}})
    assert r["ok"]
    bdir = Path(r["path"]).parent
    old, fresh = bdir / "20200101-000000-aaaa.tar.gz.part", bdir / "20990101-000000-bbbb.tar.gz.part"
    old.write_bytes(b"half")
    fresh.write_bytes(b"half")
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    assert len(order.list_backups(root)) == 1                  # the two halves are not backups
    assert order.backup(root, {"order": {}})["ok"]
    assert not old.exists() and fresh.exists()                 # the old half is cleared; one being written now is left alone
    assert len(order.list_backups(root)) == 2


# ---- MCP servers ----

def test_slow_mcp_servers_share_one_clock_and_join_late(monkeypatch):
    started = []

    def slow_start(self):
        started.append(self.name)
        time.sleep(1.5)
        self.tools = [{"name": "t"}]
    monkeypatch.setattr(mcp.McpServer, "start", slow_start)
    mgr = mcp.McpManager({"mcp_servers": {f"s{i}": {"command": "x"} for i in range(5)}})
    t = time.time()
    late = mgr.start_all(quiet=True, timeout=0.4)
    took = time.time() - t
    assert took < 1.2, f"waited {took:.1f}s: every server got its own wait"     # it used to be 5 waits in a row
    assert sorted(late) == [f"s{i}" for i in range(5)] and len(started) == 5
    wait_for(lambda: len(mgr.tool_defs()) == 5, secs=5)                         # they still arrive, a little later
    assert mcp.McpManager({}).start_all() == []


# ---- start-up ----

def test_start_up_does_not_wait_for_a_long_backup(project, mock_llm, monkeypatch):
    repo, cfg, app = project
    done = threading.Event()

    def long_backup(cwd=None, cfg=None):
        time.sleep(4)
        done.set()
    monkeypatch.setattr(order, "maybe_auto_backup", long_backup)
    with mock_llm(script=["hi"]) as m:
        cfg["base_urls"] = {"local": m.url}
        r = Repl(cfg, None, ui=SilentUI())
        t = time.time()
        r.boot(quiet=True)
        took = time.time() - t
        assert took < 3.5 and not done.is_set(), f"start-up waited {took:.1f}s for the backup"
        if r.app.mcp:
            r.app.mcp.stop_all()


# ---- the Deck ----

class FakeKeys:
    """Stands in for the keyboard of the terminal the Deck was started from."""
    mode = "fake"
    typed = queue.Queue()
    closed = []

    def read(self, timeout=0.25):
        try:
            return self.typed.get(timeout=timeout)
        except queue.Empty:
            return ""

    def close(self):
        self.closed.append(1)


def http(port, method, path, body=None):
    c = HTTPConnection("127.0.0.1", port, timeout=10)
    head = {"Host": f"127.0.0.1:{port}", "Content-Type": "application/json"} if body is not None else {"Host": f"127.0.0.1:{port}"}
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=head)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data


def test_the_deck_opens_at_once_and_the_terminal_answers_while_it_runs(project, mock_llm, monkeypatch, capsys):
    repo, cfg, app = project
    (repo / "app.py").write_text("print('hi')\n")
    opened, boots = [], []
    FakeKeys.typed, FakeKeys.closed = queue.Queue(), []
    monkeypatch.setattr(gui, "_Keys", FakeKeys)
    monkeypatch.setattr(gui, "_open_browser", lambda url: opened.append(url) or True)
    real_boot = Repl.boot

    def slow_boot(self, *a, **k):               # a slow MCP server, a slow provider check: whatever start-up has to do
        boots.append(time.time())
        time.sleep(2.0)
        return real_boot(self, *a, **k)
    monkeypatch.setattr(Repl, "boot", slow_boot)
    with mock_llm(script=["Hello from the model."]) as m:
        cfg.update(provider="local", model="mock-1", mode="ask")
        cfg["base_urls"] = {"local": m.url}
        port = free_port()
        cfg["gui"] = {"port": port, "open_browser": True}
        t0 = time.time()
        th = threading.Thread(target=gui.serve, args=(cfg,), daemon=True)
        th.start()
        out = [""]

        def said(word):
            out[0] += capsys.readouterr().out
            return word in out[0]
        wait_for(lambda: said("not frozen"), secs=5)
        up = time.time() - t0
        assert up < 1.5, f"the link took {up:.1f}s to appear: the terminal sat silent through start-up"
        url = re.search(r"http://127\.0\.0\.1:(\d+)/t/(\S+)/", out[0])
        assert url and int(url.group(1)) == port and opened == [url.group(0)]
        assert "starting the Deck" in out[0] and "open in your browser" in out[0] and "stop the Deck" in out[0]
        assert "ready" not in out[0].split("not frozen")[1]            # start-up is still going on behind the page
        base = f"/t/{url.group(2)}/"

        # the page is there and usable while start-up is still running, and says it is busy
        status, page = http(port, "GET", base)
        assert status == 200 and b"<title>" in page
        st = json.loads(http(port, "GET", base + "state")[1])
        assert st["busy"] is True and st["project"] == repo.name
        assert json.loads(http(port, "POST", base + "send", {"message": "hello"})[1])["ok"]
        assert not m.requests                                          # the message waits its turn behind start-up

        def transcript():
            return json.dumps(json.loads(http(port, "GET", base + "state")[1])["transcript"])
        wait_for(lambda: "Warming up" in transcript(), secs=5)         # the page says why nothing has answered yet
        wait_for(lambda: said("ready"), secs=10)
        wait_for(lambda: "Hello from the model." in transcript(), secs=20)
        assert json.loads(http(port, "GET", base + "state")[1])["busy"] is False and len(boots) == 1

        # the window is not dead: a key does something, and q gives the window back
        FakeKeys.typed.put("o")
        wait_for(lambda: said("opened the Deck in your browser again"), secs=5)
        assert len(opened) == 2
        FakeKeys.typed.put("x")                                        # any other key is ignored, not a way out
        time.sleep(0.4)
        assert th.is_alive()
        FakeKeys.typed.put("Q")
        th.join(15)
        assert not th.is_alive(), "q did not stop the Deck"
        assert said("closing the Deck") and said("deck closed") and FakeKeys.closed
        assert "⟨" not in out[0], "a turn in the page printed its status line into the terminal"
        with pytest.raises(OSError):
            http(port, "GET", base + "state")                          # the port is released
        from chode.session import SessionStore
        assert SessionStore.list_sessions(), "the conversation was not saved on the way out"


def test_the_windows_keyboard_is_polled_never_waited_on(monkeypatch):
    # Windows cannot be run here, so its branch is driven with a stand-in for its keyboard module: what matters is
    # that reading never blocks past its timeout (a blocking read is what swallows Ctrl-C there).
    import types
    pending = []
    fake = types.SimpleNamespace(kbhit=lambda: bool(pending), getwch=lambda: pending.pop(0))
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    k = gui._Keys()                 # under pytest there is no terminal, so it starts with no keyboard
    assert k.mode is None
    t = time.time()
    assert k.read(0.2) == "" and 0.15 < time.time() - t < 1
    k.mode = "win"
    t = time.time()
    assert k.read(0.2) == "" and 0.15 < time.time() - t < 1            # nothing typed: back in time, empty-handed
    pending[:] = ["q"]
    assert k.read(0.2) == "q"
    pending[:] = ["\xe0", "H", "o"]                                     # an arrow key comes as two; it is dropped whole
    assert k.read(0.2) == "" and k.read(0.2) == "o"
    pending[:] = ["\x03"]
    with pytest.raises(KeyboardInterrupt):
        k.read(0.2)
    k.close()
    assert k.mode is None


def test_a_deck_that_finds_no_port_says_what_to_do_and_hands_the_chat_back(project, mock_llm, monkeypatch, capsys):
    repo, cfg, app = project

    class Taken:
        def __init__(self, *a, **k):
            raise OSError("in use")
    monkeypatch.setattr(gui, "ThreadingHTTPServer", Taken)
    with mock_llm(script=["hi"]) as m:
        cfg["base_urls"] = {"local": m.url}
        r = Repl(cfg, None, ui=SilentUI())
        before = r.ui
        gui.serve(cfg, r)                       # opened from inside a chat (/gui)
        assert r.ui is before and r.app.ui is before, "the chat was left talking to a Deck that never opened"
    out = capsys.readouterr().out
    assert "could not find a free port" in out and "--port" in out


@pytest.mark.skipif(os.name == "nt", reason="drives a Unix pseudo-terminal")
@pytest.mark.filterwarnings("ignore:.*forkpty.*:DeprecationWarning")      # the child replaces itself at once
@pytest.mark.parametrize("how", ["q", "ctrl-c"])
def test_in_a_real_terminal_the_deck_stops_on_q_or_ctrl_c_and_leaves_the_terminal_usable(project, mock_llm, how):
    import pty
    import select
    import termios
    repo, cfg, app = project
    with mock_llm(script=["hi"]) as m:
        cfg.update(provider="local", model="mock-1", mode="ask")
        cfg["base_urls"] = {"local": m.url}
        cfg["gui"] = {"port": free_port(), "open_browser": False}
        cfg["intro"] = False
        save_config(cfg)
        root = str(Path(__file__).resolve().parent.parent)
        pid, fd = pty.fork()
        if pid == 0:                                                   # the child: CHODE in its own terminal
            os.environ.update(PYTHONPATH=root, CHODE_NO_INTRO="1", PYTHONUNBUFFERED="1", TERM="xterm")
            os.execv(sys.executable, [sys.executable, "-m", "chode", "gui"])
        seen = b""

        def read_until(word, secs):
            nonlocal seen
            end = time.time() + secs
            while word not in seen and time.time() < end:
                if select.select([fd], [], [], 0.2)[0]:
                    try:
                        seen += os.read(fd, 4096)
                    except OSError:
                        break
            return word in seen
        try:
            assert read_until(b"ready", 20), seen.decode("utf-8", "replace")
            text = seen.decode("utf-8", "replace")
            assert "Open this link in your browser" in text and "not frozen" in text and "http://127.0.0.1:" in text
            during = termios.tcgetattr(fd)[3]
            assert not during & termios.ICANON and during & termios.ISIG     # a key at a time; Ctrl-C still works
            os.write(fd, b"q" if how == "q" else b"\x03")
            assert read_until(b"deck closed", 15), seen.decode("utf-8", "replace")
            end = time.time() + 10
            status = None
            while time.time() < end:
                done, status = os.waitpid(pid, os.WNOHANG)
                if done:
                    break
                time.sleep(0.05)
            else:
                raise AssertionError("CHODE did not exit after the Deck closed")
            assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, status
            after = termios.tcgetattr(fd)[3]
            assert after & termios.ICANON and after & termios.ECHO, "the terminal was left in key-at-a-time mode"
        finally:
            try:
                os.kill(pid, 9)
            except OSError:
                pass
            os.close(fd)
