"""Things that only bite on Windows, pinned with tests that run anywhere."""
import json
import time

import pytest

from chode import security, tools
from chode.config import CONFIG_FILE, DEFAULT_CONFIG, load_config, save_config

ALLOW = DEFAULT_CONFIG["bash_allow"]


@pytest.mark.parametrize("cmd,ok", [
    ("git status", True),
    ("git status --short", True),
    ("ls -la 2>/dev/null", True),                       # a harmless redirect is not a write
    ("git status 2>&1", True),
    ("git status && git diff", True),
    ("git status & del notes.txt", False),              # cmd.exe / background separator
    ("git status\nrm -rf build", False),                # a newline separates commands too
    ("git status\r\nRemove-Item -Recurse build", False),
    ("echo hi > notes.txt", False),                     # allowlisted word, but it writes a file
    ("echo $(rm -rf build)", False),                    # … or runs something else inside
    ("echo `rm -rf build`", False),
    ("catastrophe.sh", False),                          # `cat` must match as a word
    ("lsblk", False),
    ("git statusx", False),
    ("", False),
])
def test_allowlist_cannot_be_walked_around(cmd, ok):
    assert security.command_matches_prefix(cmd, ALLOW) is ok, cmd


def test_deny_list_sees_every_command_in_the_line():
    assert security.command_denied("git status\nrm -rf build", ["rm -rf"]) == "rm -rf"
    assert security.command_denied("git status & rm -rf build", ["rm -rf"]) == "rm -rf"
    assert security.command_denied("git status 2>&1", ["rm -rf"]) is None
    assert security.command_segments("a && b; c | d & e\nf 2>&1") == ["a", "b", "c", "d", "e", "f"]


def test_edits_keep_the_files_line_endings(project):
    tmp, cfg, app = project
    crlf, lf = tmp / "win.txt", tmp / "unix.sh"
    crlf.write_bytes(b"one\r\ntwo\r\nthree\r\n")
    lf.write_bytes(b"#!/bin/sh\necho one\necho two\n")
    assert tools.tool_edit_file({"path": str(crlf), "old_str": "two\nthree", "new_str": "2\n3"}).startswith("Edited")
    assert crlf.read_bytes() == b"one\r\n2\r\n3\r\n"                     # the model wrote \n; the file stayed CRLF
    assert tools.tool_edit_file({"path": str(crlf), "old_str": "2", "new_str": "2\n2b\n2c"}).startswith("Edited")
    assert crlf.read_bytes() == b"one\r\n2\r\n2b\r\n2c\r\n3\r\n"           # one line in, three out: no bare \n mixed in
    assert tools.tool_edit_file({"path": str(lf), "old_str": "echo two", "new_str": "echo 2"}).startswith("Edited")
    assert lf.read_bytes() == b"#!/bin/sh\necho one\necho 2\n"           # … and LF stayed LF (no \r in a shell script)
    tools.tool_write_file({"path": str(crlf), "content": "a\nb\n"})
    assert crlf.read_bytes() == b"a\r\nb\r\n"                           # overwriting a CRLF file keeps CRLF
    tools.tool_write_file({"path": str(tmp / "new.py"), "content": "x = 1\ny = 2\n"})
    assert (tmp / "new.py").read_bytes() == b"x = 1\ny = 2\n"            # new files are written exactly as given


@pytest.mark.skipif(tools.IS_WIN, reason="POSIX process-group semantics")
def test_shell_returns_at_the_timeout_even_if_a_child_keeps_running(project):
    tmp, cfg, app = project
    t0 = time.time()
    out = tools.tool_bash({"command": "echo started; (sleep 60; touch late.txt) & sleep 60", "timeout": 1})
    assert time.time() - t0 < 12, "the tool hung on a command that left a child running"
    assert "started" in out and "timed out after 1s" in out
    time.sleep(0.3)
    assert not (tmp / "late.txt").exists()
    # nothing is typed for the user: a command that asks a question gets EOF instead of hanging behind the spinner
    assert "got:[]" in tools.tool_bash({"command": "read x; echo got:[$x]", "timeout": 5})


def test_windows_shell_choice(monkeypatch):
    monkeypatch.setattr(tools, "IS_WIN", True)
    monkeypatch.setattr(tools, "_git_bash", lambda: r"C:\Program Files\Git\bin\bash.exe")
    kind, argv, via_shell = tools.shell_argv("npm test && npm run build")
    assert kind == "bash" and argv == [r"C:\Program Files\Git\bin\bash.exe", "-c", "npm test && npm run build"] and not via_shell
    monkeypatch.setattr(tools.shutil, "which", lambda c: r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" if c == "powershell" else None)
    kind, argv, _ = tools.shell_argv("npm -v", pref="powershell")       # the user pinned PowerShell
    assert kind == "powershell" and argv[1:5] == ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
    assert argv[-1].endswith("npm -v") and "UTF8Encoding" in argv[-1]
    monkeypatch.setattr(tools, "_git_bash", lambda: "")
    assert tools.shell_argv("x")[0] == "powershell" and "no `&&`" in tools.SHELL_NOTES["powershell"]
    monkeypatch.setattr(tools.shutil, "which", lambda c: None)
    assert tools.shell_argv("dir") == ("cmd", "dir", True)


def test_at_mentions_and_continuations_understand_windows_paths(monkeypatch):
    from chode import repl
    rx = repl.AT_FILE_RX
    assert rx.search(r"look at @src\main.py please").group(1) == r"src\main.py"
    assert rx.search(r"open @C:\Users\rebec\app\main.py").group(1) == r"C:\Users\rebec\app\main.py"
    assert rx.search("see @docs/readme.md.").group(1).rstrip(".,:;") == "docs/readme.md"
    typed = iter([r"cd C:\Users\rebec\Downloads" + "\\"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    assert repl.read_input() == r"cd C:\Users\rebec\Downloads" + "\\"   # a path ending in \ is not "more to come"
    typed = iter(["first line \\", "second line"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    assert repl.read_input() == "first line \nsecond line"


def test_config_with_a_bom_loads_and_an_unreadable_one_is_kept(project):
    tmp, cfg, app = project
    CONFIG_FILE.write_bytes(b"\xef\xbb\xbf" + json.dumps({"theme": "cyan", "api_keys": {"groq": "gsk_x"}}).encode())
    c = load_config(tmp)                                                # Notepad / PowerShell Out-File add a BOM
    assert c["theme"] == "cyan" and c["api_keys"]["groq"] == "gsk_x"
    CONFIG_FILE.write_text('{"api_keys": {"groq": "gsk_precious"},}', encoding="utf-8")     # hand-edited into invalid JSON
    c = load_config(tmp)
    c["theme"] = "green"
    save_config(c)                                                      # would otherwise overwrite the only copy of the key
    assert "gsk_precious" in CONFIG_FILE.with_name(CONFIG_FILE.name + ".broken").read_text(encoding="utf-8")
    CONFIG_FILE.with_name(CONFIG_FILE.name + ".broken").unlink()
