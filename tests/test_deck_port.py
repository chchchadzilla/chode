"""The link the Deck prints must open the Deck that printed it.

Reported from Windows on 2.0.3: the terminal said the Deck was open, and the link answered {"error": "not found"}.
That text is a Deck's answer to a key that is not its own. An older Deck was still running on the same port, and on
Windows Python's web server may bind a port another program is listening on (SO_REUSEADDR means that there), so the
new Deck started "successfully" on a port whose visitors went to the old one.
"""
import json
import re
import socket
import threading
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chode import gui
from test_no_freeze import FakeKeys, free_port, wait_for


class OldDeck(BaseHTTPRequestHandler):
    """A Deck left running from before: it knows only its own key, so every other link is "not found"."""

    def do_GET(self):
        body = b'{"error": "not found"}'
        self.send_response(404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def old_deck():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), OldDeck)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def get(port, path, accept=None):
    c = HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", path, headers={"Accept": accept} if accept else {})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, r.getheader("Content-Type") or "", body


@pytest.fixture
def a_deck(project, mock_llm):
    repo, cfg, app = project
    with mock_llm(script=["hi"]) as m:
        cfg.update(provider="local", model="mock-1", mode="ask")
        cfg["base_urls"] = {"local": m.url}
        d = gui.Deck(cfg)
        d.start()
        try:
            yield d, cfg
        finally:
            d.stop()


def like_windows(taken):
    """A server class for which binding the taken port "works", as it does on Windows without exclusive use: the
    bind succeeds and the program that was there first keeps getting the visitors."""
    class TakesItAnyway(gui._DeckServer):
        def __init__(self, addr, handler):
            super().__init__(("127.0.0.1", 0) if addr[1] == taken else addr, handler)
    return TakesItAnyway


def test_the_printed_link_opens_this_deck_even_when_an_older_one_answers_on_its_port(project, mock_llm, monkeypatch, capsys, old_deck):
    repo, cfg, app = project
    FakeKeys.typed, FakeKeys.closed = __import__("queue").Queue(), []
    monkeypatch.setattr(gui, "_Keys", FakeKeys)
    monkeypatch.setattr(gui, "_open_browser", lambda url: True)
    monkeypatch.setattr(gui, "_DeckServer", like_windows(old_deck))
    with mock_llm(script=["hi"]) as m:
        cfg.update(provider="local", model="mock-1", mode="ask")
        cfg["base_urls"] = {"local": m.url}
        cfg["gui"] = {"port": old_deck, "open_browser": True}
        th = threading.Thread(target=gui.serve, args=(cfg,), daemon=True)
        th.start()
        out = [""]

        def said(word):
            out[0] += capsys.readouterr().out
            return word in out[0]
        try:
            wait_for(lambda: said("ready"), secs=15)
            url = re.search(r"http://127\.0\.0\.1:(\d+)(/t/\S+/)", out[0])
            port, path = int(url.group(1)), url.group(2)
            assert port != old_deck, "the Deck printed a link on a port another program answers on"
            status, ctype, page = get(port, path, accept="text/html")
            assert status == 200 and b"<title>" in page, (status, page[:80])       # it was 404 {"error": "not found"}
            assert f"port {old_deck} is busy" in out[0] and f"on port {port}" in out[0]
            assert out[0].index("is busy") < out[0].index("http://")                # said before the link, not after
            assert get(old_deck, path)[0] == 404                                    # the old one is left alone
        finally:
            FakeKeys.typed.put("q")
            th.join(15)
        assert not th.is_alive()


def test_a_port_that_is_really_taken_moves_the_deck_to_the_next_one(a_deck, old_deck):
    d, cfg = a_deck
    httpd, port = gui._listen(d, old_deck)
    try:
        assert httpd is not None and port != old_deck and gui._whose(port, d.token) is True
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_asking_a_port_whose_it_is(a_deck, old_deck):
    d, cfg = a_deck
    httpd, port = gui._listen(d, free_port())
    try:
        assert gui._whose(port, d.token) is True
        assert gui._whose(port, "not-the-key") is False        # a Deck, but not the one that holds this key
        assert gui._whose(old_deck, d.token) is False          # another program answers there
        assert get(port, f"/t/{d.token}/ping")[2] and json.loads(get(port, f"/t/{d.token}/ping")[2])["ok"] is True
        assert get(port, "/t/wrong/ping")[0] == 404            # no key, no answer: the ping tells a stranger nothing
    finally:
        httpd.shutdown()
        httpd.server_close()
    dead = free_port()
    assert gui._whose(dead, d.token) is None                   # nothing listening: nothing is proved


def test_no_port_at_all_is_reported_not_served_wrongly(a_deck, monkeypatch):
    d, cfg = a_deck
    monkeypatch.setattr(gui, "_whose", lambda port, token: False)      # every port is someone else's
    assert gui._listen(d, free_port(), tries=3) == (None, None)


def test_on_windows_the_port_is_asked_for_exclusively_and_never_shared(monkeypatch):
    calls = []

    class Sock:
        def setsockopt(self, level, opt, val):
            calls.append((opt, val))

        def bind(self, addr):
            calls.append(("bind", addr))

        def getsockname(self):
            return ("127.0.0.1", 7331)

        def close(self):
            pass
    monkeypatch.setattr(gui, "_WINDOWS", True)
    monkeypatch.setattr(gui.socket, "SO_EXCLUSIVEADDRUSE", -5, raising=False)       # the Windows-only option
    srv = gui._DeckServer(("127.0.0.1", 7331), BaseHTTPRequestHandler, bind_and_activate=False)
    srv.socket.close()
    srv.socket = Sock()
    srv.server_bind()
    opts = [c[0] for c in calls]
    assert opts == [-5, "bind"], calls                         # exclusive use, set before the bind, and nothing else
    assert socket.SO_REUSEADDR not in opts and srv.allow_reuse_address is False

    # everywhere else nothing changes: a restarted Deck may take its old port back at once
    calls.clear()
    monkeypatch.setattr(gui, "_WINDOWS", False)
    srv2 = gui._DeckServer(("127.0.0.1", 7331), BaseHTTPRequestHandler, bind_and_activate=False)
    srv2.socket.close()
    srv2.socket = Sock()
    srv2.server_bind()
    assert [c[0] for c in calls] == [socket.SO_REUSEADDR, "bind"], calls


def test_an_old_link_opened_in_a_browser_says_what_to_do(a_deck):
    d, cfg = a_deck
    httpd, port = gui._listen(d, free_port())
    try:
        status, ctype, body = get(port, "/t/an-old-key/", accept="text/html,application/xhtml+xml")
        text = body.decode()
        assert status == 404 and ctype.startswith("text/plain")
        assert "earlier CHODE Deck" in text and "press o" in text and d.token not in text
        # the page's own calls, and anything that is not a person in a browser, get the short answer as before
        assert get(port, "/t/an-old-key/state")[2] == b'{"error": "not found"}'
        assert get(port, "/somewhere", accept="text/html")[2] == b'{"error": "not found"}'
    finally:
        httpd.shutdown()
        httpd.server_close()
