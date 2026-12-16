"""Files and input that git reads must reach it with plain line endings, on Windows too.

Reported from Windows on 2.0.3, from a race:

    git checkout failed: error: object directory C:/Users/.../.git/objects? does not exist;
    check .git/objects/info/alternates

The "?" is a carriage return. A file opened for text on Windows gets "\\r\\n" where the program wrote "\\n", and git
takes every byte before the line feed as the path. Windows cannot be run here, so these tests make text files (and
text handed to a program) behave the way they do there, and then run the real thing with real git.
"""
import builtins
import io
import shutil
import subprocess

import pytest

from chode import fleet
from test_fleet import git, seed, wt_for

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")


@pytest.fixture
def like_windows(monkeypatch):
    """Text written without saying which line ending to use gets "\\r\\n", as on Windows: files and pipes alike."""
    real_open, real_run = io.open, subprocess.run

    def text_open(file, mode="r", buffering=-1, encoding=None, errors=None, newline=None, closefd=True, opener=None):
        if "b" not in mode and newline is None and any(c in mode for c in "wxa"):
            newline = "\r\n"
        return real_open(file, mode, buffering, encoding, errors, newline, closefd, opener)

    def text_run(*a, **k):
        if isinstance(k.get("input"), str):
            k["input"] = k["input"].replace("\n", "\r\n")
        return real_run(*a, **k)
    monkeypatch.setattr(io, "open", text_open)
    monkeypatch.setattr(builtins, "open", text_open)
    monkeypatch.setattr(subprocess, "run", text_run)


def test_the_stand_in_really_writes_windows_line_endings(like_windows, tmp_path):
    f = tmp_path / "t.txt"
    f.write_text("a\nb\n", encoding="utf-8")
    assert f.read_bytes() == b"a\r\nb\r\n"                      # so a pass below means something


def test_a_runners_copy_is_made_and_kept_with_windows_line_endings(project, like_windows):
    repo, cfg, app = project
    seed(repo)
    base = fleet.snapshot(repo)
    path, start = wt_for(base, "win")                           # this is where "git checkout failed" came from
    for alt in (path / ".git" / "objects" / "info" / "alternates", fleet._insp(path) / "objects" / "info" / "alternates"):
        raw = alt.read_bytes()
        assert raw.endswith(b"/objects\n") and b"\r" not in raw, raw
    assert (path / "app.py").exists() and fleet.changes(base, path) == []
    (path / "app.py").write_text("one\ntwo\nthree\nfour\nfive\nsix\n", encoding="utf-8", newline="\n")
    (path / "made.py").write_text("print('hi')\n", encoding="utf-8", newline="\n")
    assert sorted(r["path"] for r in fleet.changes(base, path)) == ["app.py", "made.py"]
    undo = repo.parent / f"undo-{repo.name}"
    r = fleet.keep(base, path, undo)
    assert r["ok"] and sorted(r["applied"]) == ["app.py", "made.py"], r
    assert (repo / "made.py").exists() and (repo / "app.py").read_text(encoding="utf-8").endswith("six\n")
    u = fleet.undo_keep(base, undo)
    assert u["ok"] and not (repo / "made.py").exists() and git(["status", "--porcelain"], repo) == ""


def test_a_plain_folder_races_with_windows_line_endings(tmp_path_factory, monkeypatch, like_windows):
    folder = tmp_path_factory.mktemp("plainwin")
    monkeypatch.chdir(folder)
    (folder / "app.py").write_text("hello\n", encoding="utf-8", newline="\n")
    (folder / "node_modules").mkdir()
    (folder / "node_modules" / "big.js").write_text("x" * 100, encoding="utf-8")
    base = fleet.snapshot(folder)
    names = fleet._git(["ls-tree", "-r", "--name-only", base.commit], folder, git_dir=base.shadow).split()
    assert names == ["app.py"]                                  # the ignore list still works: no node_modules
    for f in (base.shadow / "info" / "exclude",):
        assert b"\r" not in f.read_bytes()
    path, _ = wt_for(base, "plainwin")
    (path / "new.py").write_text("n\n", encoding="utf-8", newline="\n")
    assert [r["path"] for r in fleet.changes(base, path)] == ["new.py"]
    r = fleet.keep(base, path, folder.parent / f"undo-{folder.name}")
    assert r["ok"] and (folder / "new.py").exists() and not (folder / ".git").exists()


def test_text_handed_to_git_keeps_its_line_endings(project, like_windows):
    repo, cfg, app = project
    seed(repo)
    # two paths on two lines: git must be asked about "app.py", not "app.py\\r"
    got = fleet._git(["hash-object", "--stdin-paths"], repo, stdin_text="app.py\nsub/util.py\n").split("\n")
    assert len(got) == 2 and all(len(g) == 40 for g in got), got
    # and what is hashed is exactly what was given: a line feed stays one byte
    assert fleet._git(["hash-object", "--stdin"], repo, stdin_text="a\nb\n") == git(["hash-object", "app2"], _two_lines(repo))


def _two_lines(repo):
    (repo / "app2").write_bytes(b"a\nb\n")
    return repo


@pytest.mark.parametrize("setting", ["true", "input"])
def test_files_stored_with_windows_line_endings_can_still_be_kept(project, setting):
    """Git for Windows turns core.autocrlf on, and many projects hold files that were stored with "\\r\\n" all the
    same. Git leaves those alone, so you have not touched them, and a keep must not say that you have."""
    repo, cfg, app = project
    (repo / "notes.txt").write_bytes(b"one\r\ntwo\r\n")
    (repo / "gone.txt").write_bytes(b"bye\r\n")
    git(["add", "-A"], repo)
    git(["commit", "-qm", "stored as they are"], repo)
    git(["config", "core.autocrlf", setting], repo)
    assert git(["status", "--porcelain"], repo) == ""
    base = fleet.snapshot(repo)
    path, _ = wt_for(base, "crlf")
    assert fleet.changes(base, path) == []
    (path / "notes.txt").write_bytes((path / "notes.txt").read_bytes() + b"three\r\n")
    (path / "gone.txt").unlink()
    assert {r["path"]: r["state"] for r in fleet.plan_keep(base, path)} == {"notes.txt": "take", "gone.txt": "take"}
    undo = repo.parent / f"undo-{repo.name}"
    r = fleet.keep(base, path, undo)
    assert r["ok"] and sorted(r["applied"]) == ["gone.txt", "notes.txt"], r
    assert (repo / "notes.txt").read_bytes() == b"one\r\ntwo\r\nthree\r\n" and not (repo / "gone.txt").exists()
    u = fleet.undo_keep(base, undo)
    assert u["ok"], u
    assert (repo / "notes.txt").read_bytes() == b"one\r\ntwo\r\n" and (repo / "gone.txt").read_bytes() == b"bye\r\n"
    assert git(["status", "--porcelain"], repo) == ""
