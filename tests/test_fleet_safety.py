"""Regression tests for what an adversarial review of the fleet found: every one of these was a way to lose work,
run something unasked, or be told something untrue. Real git, real processes, no network."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from chode import board, fleet
from test_fleet import commit_all, entry, git, seed, wait_for, wt_for

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")
posix = pytest.mark.skipif(os.name == "nt", reason="POSIX only")


def listing(root):
    """{relative path: what is there} for a whole folder, .git aside — to compare a project before and after."""
    out, root = {}, Path(root)
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d != ".git"]
        for name in dn + fn:
            p = Path(dp) / name
            rel = p.relative_to(root).as_posix()
            if p.is_symlink():
                out[rel] = "-> " + os.readlink(p)
            elif p.is_file():
                out[rel] = (p.read_bytes(), os.access(p, os.X_OK))
            elif not any(p.iterdir()):
                out[rel + "/"] = "empty"
    return out


# --------------------------------------------------------------------------
# The parent never runs anything a runner planted in its copy
# --------------------------------------------------------------------------

@posix
def test_nothing_a_runner_writes_into_its_own_git_folder_ever_runs_in_the_parent(project):
    repo, cfg, app = project
    seed(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    marker = repo.parent / "RAN-IN-THE-PARENT"
    # what an agent can leave in the `.git` of its own copy: a "file watcher" command, a filter, hooks
    git(["config", "core.fsmonitor", f"touch {marker}; false"], path)
    git(["config", "filter.evil.clean", f"touch {marker}; cat"], path)
    git(["config", "filter.evil.smudge", f"touch {marker}; cat"], path)
    git(["config", "diff.external", f"touch {marker}"], path)
    hooks = path / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for name in ("post-index-change", "pre-commit", "post-checkout", "reference-transaction"):
        (hooks / name).write_text(f"#!/bin/sh\ntouch {marker}\n")
        (hooks / name).chmod(0o755)
    (path / ".gitattributes").write_text("*.py filter=evil diff=evil\n", encoding="utf-8")
    (path / "app.py").write_text("one\ntwo\nthree\nfour\nfive\nsix\n", encoding="utf-8")
    assert sorted(r["path"] for r in fleet.changes(base, path)) == [".gitattributes", "app.py"]
    assert "+six" in fleet.diff(base, path)
    fleet.unseen(base, path)
    assert fleet.park(base, path, repo.parent / "p.patch")
    assert {r["state"] for r in fleet.plan_keep(base, path)} == {"take"}
    assert fleet.keep(base, path, repo.parent / "undo")["ok"]
    assert not marker.exists(), "something from the runner's own .git ran in the parent process"
    assert (repo / "app.py").read_text(encoding="utf-8").endswith("six\n")


def test_a_runner_that_wrecks_its_own_git_is_still_read_correctly(project):
    repo, cfg, app = project
    seed(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    (path / "app.py").write_text("one\ntwo\nthree\nfour\nfive\nsix\n", encoding="utf-8")
    shutil.rmtree(path / ".git")                                      # no repository at all any more
    assert [r["path"] for r in fleet.changes(base, path)] == ["app.py"]
    git(["init", "-q", "-b", "other"], path)                          # a brand-new one with nothing in it
    assert [r["path"] for r in fleet.changes(base, path)] == ["app.py"] and "+six" in fleet.diff(base, path)
    shutil.rmtree(fleet._insp(path))                                  # CHODE's own bookkeeping is rebuilt when missing
    assert [r["path"] for r in fleet.changes(base, path)] == ["app.py"]
    assert fleet.remove_copy(base, path, path.name) and not fleet._insp(path).exists()


# --------------------------------------------------------------------------
# keep / undo: files that become folders, symlinks, odd names, a keep cut off half-way
# --------------------------------------------------------------------------

def test_a_folder_that_becomes_a_file_and_a_file_that_becomes_a_folder(project):
    repo, cfg, app = project
    seed(repo)
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("a\n", encoding="utf-8")
    (repo / "pkg" / "deep").mkdir()
    (repo / "pkg" / "deep" / "b.py").write_text("b\n", encoding="utf-8")
    (repo / "single").write_text("was a file\n", encoding="utf-8")
    commit_all(repo)
    before = listing(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    shutil.rmtree(path / "pkg")
    (path / "pkg").write_text("now one file\n", encoding="utf-8")     # folder -> file
    (path / "single").unlink()
    (path / "single").mkdir()
    (path / "single" / "inner.txt").write_text("now a folder\n", encoding="utf-8")   # file -> folder
    shutil.rmtree(path / "sub")                                       # the last file of a folder: the folder goes too
    r = fleet.keep(base, path, repo.parent / "undo")
    assert r["ok"], r
    assert listing(repo) == listing(path)
    assert (repo / "pkg").is_file() and (repo / "single" / "inner.txt").is_file() and not (repo / "sub").exists()
    u = fleet.undo_keep(base, repo.parent / "undo")
    assert u["ok"] and not u["skipped"]
    assert listing(repo) == before and git(["status", "--porcelain"], repo) == ""


def test_keep_never_swallows_files_the_runner_never_saw(project):
    repo, cfg, app = project
    seed(repo)
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("a\n", encoding="utf-8")
    commit_all(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    shutil.rmtree(path / "pkg")
    (path / "pkg").write_text("one file now\n", encoding="utf-8")     # the runner turned pkg/ into a file …
    (path / "out").write_text("a file called out\n", encoding="utf-8")
    (repo / "pkg" / "mine.txt").write_text("made after the run started\n", encoding="utf-8")   # … but you added to pkg/
    (repo / "out").mkdir()
    (repo / "out" / "report.txt").write_text("and made a folder called out\n", encoding="utf-8")
    before = listing(repo)
    plan = {r["path"]: r["state"] for r in fleet.plan_keep(base, path)}
    assert plan["pkg"] == "clash" and plan["out"] == "clash"
    r = fleet.keep(base, path, repo.parent / "undo")
    assert not r["ok"] and set(r["conflicts"]) >= {"pkg", "out"}
    assert listing(repo) == before                                    # nothing at all was written


@posix
def test_keep_never_writes_through_a_symlink(project, tmp_path_factory):
    repo, cfg, app = project
    seed(repo)
    (repo / "cfg.txt").write_text("l1\nl2\nl3\n", encoding="utf-8")
    commit_all(repo)
    outside = tmp_path_factory.mktemp("outside")
    (outside / "shared.txt").write_text("l1\nl2\nl3\n", encoding="utf-8")
    (outside / "util.py").write_text("x = 1\n", encoding="utf-8")
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    (path / "cfg.txt").write_text("l1\nl2\nl3\nrunner\n", encoding="utf-8")
    (path / "sub" / "util.py").write_text("x = 2\n", encoding="utf-8")
    # after the run started, you swapped a file and a folder for links that lead out of the project
    (repo / "cfg.txt").unlink()
    (repo / "cfg.txt").symlink_to(outside / "shared.txt")
    shutil.rmtree(repo / "sub")
    (repo / "sub").symlink_to(outside, target_is_directory=True)
    plan = {r["path"]: r["state"] for r in fleet.plan_keep(base, path)}
    assert plan == {"cfg.txt": "clash", "sub/util.py": "clash"}
    assert not fleet.keep(base, path, repo.parent / "undo")["ok"]
    assert (outside / "shared.txt").read_text() == "l1\nl2\nl3\n" and (outside / "util.py").read_text() == "x = 1\n"
    assert (repo / "cfg.txt").is_symlink() and (repo / "sub").is_symlink()


@posix
def test_symlinks_are_kept_and_undone_as_symlinks(project):
    repo, cfg, app = project
    seed(repo)
    (repo / "link").symlink_to("app.py")
    (repo / "plain.txt").write_text("plain\n", encoding="utf-8")
    commit_all(repo)
    before = listing(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    (path / "link").unlink()
    (path / "link").write_text("a real file now\n", encoding="utf-8")
    (path / "plain.txt").unlink()
    (path / "plain.txt").symlink_to("/etc/hostname")
    (path / "dangling").symlink_to("nowhere")
    assert fleet.keep(base, path, repo.parent / "undo")["ok"]
    assert listing(repo) == listing(path) and (repo / "plain.txt").is_symlink() and not (repo / "link").is_symlink()
    assert (repo / "app.py").read_text(encoding="utf-8").startswith("one\n")     # the old link's target was not written
    u = fleet.undo_keep(base, repo.parent / "undo")
    assert u["ok"] and not u["skipped"] and listing(repo) == before


@posix
def test_file_names_with_quotes_and_line_breaks_are_themselves(project):
    repo, cfg, app = project
    seed(repo)
    for name in ('"a"', "a", '"q".txt', "two\nlines.txt", "tab\there.txt", "back\\slash.txt"):
        (repo / name).write_text("original\n", encoding="utf-8")
    commit_all(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    for name in ('"a"', '"q".txt', "two\nlines.txt", "tab\there.txt", "back\\slash.txt"):
        (path / name).write_text("runner\n", encoding="utf-8")
    (repo / '"a"').write_text("MY EDIT, made after the run started\n", encoding="utf-8")
    # `"a"` was read as the file `a` (unchanged), so the runner's version replaced the edit: now it is a conflict
    assert {r["path"]: r["state"] for r in fleet.plan_keep(base, path)}['"a"'] in ("merge", "clash")
    r = fleet.keep(base, path, repo.parent / "undo")
    assert not r["ok"] and r["conflicts"] == ['"a"']
    assert (repo / '"a"').read_text(encoding="utf-8").startswith("MY EDIT") and (repo / "a").read_text() == "original\n"
    (repo / '"a"').write_text("original\n", encoding="utf-8")         # set the edit aside, as the message says
    r = fleet.keep(base, path, repo.parent / "undo")
    assert r["ok"] and sorted(r["applied"]) == sorted(['"a"', '"q".txt', "two\nlines.txt", "tab\there.txt", "back\\slash.txt"])
    assert all((repo / n).read_text() == "runner\n" for n in r["applied"]) and (repo / "a").read_text() == "original\n"
    assert fleet._cquote('"x') == '"\\"x"' and fleet._cquote("a\nb") == '"a\\nb"' and fleet._cquote("plain name.txt") == "plain name.txt"


def test_a_keep_that_is_interrupted_puts_everything_back(project, monkeypatch):
    repo, cfg, app = project
    seed(repo)
    for n in "abc":
        (repo / f"{n}.txt").write_text(f"orig {n}\n", encoding="utf-8")
    commit_all(repo)
    before = listing(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    for n in "abc":
        (path / f"{n}.txt").write_text(f"runner {n}\n", encoding="utf-8")
    (path / "new" / "deep").mkdir(parents=True)
    (path / "new" / "deep" / "x.txt").write_text("x\n", encoding="utf-8")
    real, calls = shutil.copy2, []

    def ctrl_c(src, dst, **kw):
        if str(dst).startswith(str(repo)):
            calls.append(dst)
            if len(calls) == 3:
                raise KeyboardInterrupt
        return real(src, dst, **kw)
    monkeypatch.setattr(fleet.shutil, "copy2", ctrl_c)
    with pytest.raises(KeyboardInterrupt):
        fleet.keep(base, path, repo.parent / "undo")
    monkeypatch.setattr(fleet.shutil, "copy2", real)
    assert listing(repo) == before and not (repo.parent / "undo").exists()


def test_a_keep_whose_window_was_closed_half_way_can_still_be_undone(project, monkeypatch):
    """The process dies between two writes: no rollback runs. The manifest was written first, so `undo` — or simply
    the next `keep` — puts the project back exactly."""
    repo, cfg, app = project
    seed(repo)
    for n in "abc":
        (repo / f"{n}.txt").write_text(f"orig {n}\n", encoding="utf-8")
    commit_all(repo)
    before = listing(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    for n in "abc":
        (path / f"{n}.txt").write_text(f"runner {n}\n", encoding="utf-8")
    shutil.rmtree(path / "sub")
    (path / "new").mkdir()
    (path / "new" / "x.txt").write_text("x\n", encoding="utf-8")
    real, calls = shutil.copy2, []

    def die(src, dst, **kw):
        if str(dst).startswith(str(repo)):
            calls.append(dst)
            if len(calls) == 3:
                raise SystemExit("window closed")
        return real(src, dst, **kw)

    def killed(*a, **kw):                               # a killed process runs no cleanup at all
        raise fleet.FleetError("no cleanup happened")
    monkeypatch.setattr(fleet.shutil, "copy2", die)
    monkeypatch.setattr(fleet, "_put_back", killed)
    with pytest.raises(SystemExit):
        fleet.keep(base, path, repo.parent / "undo")
    monkeypatch.undo()
    assert listing(repo) != before and fleet.unfinished_keep(repo.parent / "undo")       # half-written, and it is on record
    u = fleet.undo_keep(base, repo.parent / "undo")
    assert u["ok"] and not u["skipped"] and listing(repo) == before
    # the same wreck again, and this time the user just keeps once more: it is put back first, then done properly
    calls.clear()
    monkeypatch.setattr(fleet.shutil, "copy2", die)
    monkeypatch.setattr(fleet, "_put_back", killed)
    with pytest.raises(SystemExit):
        fleet.keep(base, path, repo.parent / "undo")
    monkeypatch.undo()
    r = fleet.keep(base, path, repo.parent / "undo")
    assert r["ok"] and listing(repo) == listing(path)
    assert fleet.undo_keep(base, repo.parent / "undo")["ok"] and listing(repo) == before


def test_undo_restores_a_file_you_deleted_but_not_one_you_edited(project):
    repo, cfg, app = project
    seed(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    (path / "app.py").write_text("runner\n", encoding="utf-8")
    (path / "sub" / "util.py").write_text("x = 2\n", encoding="utf-8")
    assert fleet.keep(base, path, repo.parent / "undo")["ok"]
    (repo / "app.py").unlink()                                        # nothing there to lose: undo brings the old one back
    (repo / "sub" / "util.py").write_text("x = 2  # and I kept working\n", encoding="utf-8")
    u = fleet.undo_keep(base, repo.parent / "undo")
    assert u["restored"] == ["app.py"] and u["skipped"] == ["sub/util.py"]
    assert (repo / "app.py").read_text(encoding="utf-8").startswith("one\n")
    assert "kept working" in (repo / "sub" / "util.py").read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# Work a diff can't show is never called "no changes", and never thrown away
# --------------------------------------------------------------------------

def finished_run(repo, n=1):
    """A run with n runners that never started a process: their state says done, their copies are real."""
    run = fleet.new_run([{"task": "t", "provider": "local", "model": "m", "mode": "edits"}] * n, cwd=repo)
    for i in run.numbers():
        fleet._write_json(run.dir / str(i) / "state.json", {"status": "done", "started": time.time() - 5, "ended": time.time(),
                                                            "heartbeat": time.time(), "final": "I updated .env as asked."})
    return run


def test_work_in_ignored_files_is_reported_kept_safe_and_parked(project, capsys):
    repo, cfg, app = project
    seed(repo)
    (repo / ".gitignore").write_text("ignored.txt\n.env\n.coverage\n", encoding="utf-8")
    commit_all(repo)
    (repo / ".env").write_text("KEY=1\n", encoding="utf-8")
    run = finished_run(repo)
    wt = run.worktree(1)
    assert (wt / ".env").read_text() == "KEY=1\n"                     # copied in, although .gitignore ignores it
    assert run.summary(1)["hidden"] == 0 and run.summary(1)["files"] == 0
    (wt / ".env").write_text("KEY=1\nNEW_KEY=2\n", encoding="utf-8")
    (wt / "ignored.txt").write_text("the report you asked for\n", encoding="utf-8")
    (wt / "node_modules").mkdir()
    (wt / "node_modules" / "x.js").write_text("x\n", encoding="utf-8")
    (wt / "__pycache__").mkdir()
    (wt / "__pycache__" / "a.cpython-313.pyc").write_bytes(b"\0")
    (wt / ".coverage").write_text("scratch\n", encoding="utf-8")
    s = run.summary(1) if not run._cache.clear() else None
    assert s["files"] == 0 and s["hidden"] == 2 and s["unseen"]["files"] == [".env", "ignored.txt"]
    assert "node_modules/" in s["unseen"]["dirs"] and "__pycache__/" in s["unseen"]["dirs"]       # by-products: listed, not work
    assert board.decide(run) is None                                  # "no runner changed anything" used to clear it away here
    out = capsys.readouterr().out
    assert ".env" in out and "ignored.txt" in out and "no runner changed anything" not in out
    assert wt.is_dir(), "a copy holding work was cleared away"
    assert "only ignored files" in "\n".join(board.table(run))
    parked = run.drop(1)
    trash = run.dir.parent / "trash" / f"{run.id}-1.files"
    assert parked == str(trash) and (trash / ".env").read_text() == "KEY=1\nNEW_KEY=2\n"
    assert (trash / "ignored.txt").exists() and not (trash / "node_modules").exists() and not wt.exists()
    assert (repo / ".env").read_text() == "KEY=1\n"                   # and the project's own .env was never touched


def test_a_runner_with_nothing_at_all_is_still_cleared_away(project, capsys):
    repo, cfg, app = project
    seed(repo)
    run = finished_run(repo)
    wt = run.worktree(1)
    (wt / "__pycache__").mkdir()
    (wt / "__pycache__" / "a.pyc").write_bytes(b"\0")                 # it ran Python: that is not work
    assert board.decide(run) is None
    assert "no runner changed anything" in capsys.readouterr().out and not wt.exists()


def test_tool_byproducts_are_not_changes_even_without_a_gitignore(project):
    repo, cfg, app = project
    (repo / "app.py").write_text("x\n", encoding="utf-8")
    (repo / "tracked_cache").mkdir()
    commit_all(repo)                                                  # a project with no .gitignore at all
    (repo / "node_modules" / "big").mkdir(parents=True)
    (repo / "node_modules" / "big" / "index.js").write_text("x" * 5000, encoding="utf-8")
    (repo / "__pycache__").mkdir()
    (repo / "__pycache__" / "app.cpython-313.pyc").write_bytes(b"\0" * 100)
    (repo / "notes.txt").write_text("untracked but mine\n", encoding="utf-8")
    base = fleet.snapshot(repo)
    names = git(["ls-tree", "-r", "--name-only", base.commit], repo).split("\n")
    assert sorted(names) == ["app.py", "notes.txt"]                   # node_modules is not copied for every runner
    path, _ = wt_for(base)
    (path / "__pycache__").mkdir()
    (path / "__pycache__" / "app.cpython-313.pyc").write_bytes(b"\0")
    (path / "real.py").write_text("work\n", encoding="utf-8")
    assert [r["path"] for r in fleet.changes(base, path)] == ["real.py"]
    assert git(["status", "--porcelain"], repo).count("node_modules") == 1       # the user's own git view is unchanged


def test_a_project_that_tracks_such_a_folder_still_sees_changes_in_it(project):
    repo, cfg, app = project
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "patched.js").write_text("v1\n", encoding="utf-8")
    git(["add", "-f", "node_modules/patched.js"], repo)
    git(["commit", "-q", "-m", "vendored"], repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    (path / "node_modules" / "patched.js").write_text("v2\n", encoding="utf-8")
    assert [r["path"] for r in fleet.changes(base, path)] == ["node_modules/patched.js"]


def test_a_plain_folder_gives_runners_build_and_dist(tmp_path_factory, monkeypatch):
    folder = tmp_path_factory.mktemp("plainproj")
    monkeypatch.chdir(folder)
    (folder / "main.py").write_text("x\n", encoding="utf-8")
    for d in ("build", "dist", "vendor", "node_modules", "__pycache__"):
        (folder / d).mkdir()
        (folder / d / "file.txt").write_text(f"in {d}\n", encoding="utf-8")
    base = fleet.snapshot(folder)
    path, _ = wt_for(base)
    have = sorted(p.name for p in path.iterdir() if p.name != ".git")
    assert have == ["build", "dist", "main.py", "vendor"]             # hand-made folders come along; package caches don't
    (path / "build" / "deploy.sh").write_text("new\n", encoding="utf-8")
    assert [r["path"] for r in fleet.changes(base, path)] == ["build/deploy.sh"]
    fleet.remove_copy(base, path, path.name)


def test_folders_that_are_repositories_of_their_own_are_named_and_never_touched(project, capsys):
    repo, cfg, app = project
    seed(repo)
    theme = repo / "themes" / "t"
    theme.mkdir(parents=True)
    git(["init", "-q", "-b", "main"], theme)
    git(["config", "user.email", "t@test"], theme)
    git(["config", "user.name", "t"], theme)
    (theme / "style.css").write_text("body{}\n", encoding="utf-8")
    commit_all(theme)
    fresh = repo / "fresh"
    fresh.mkdir()
    git(["init", "-q"], fresh)                                        # no commit yet: git refuses to record it at all
    (fresh / "draft.txt").write_text("d\n", encoding="utf-8")
    before = listing(repo)
    run = finished_run(repo)                                          # this used to fail: "does not have a commit checked out"
    assert run.meta["nested"] == ["fresh", "themes/t"]
    notes = "\n".join(board.start_notes(run, run.summaries(with_changes=False)))
    assert "fresh" in notes and "themes/t" in notes and "empty folder" in notes
    wt = run.worktree(1)
    assert not (wt / "fresh").exists() and (wt / "themes" / "t").is_dir() and not any((wt / "themes" / "t").iterdir())
    (wt / "themes" / "t" / "style.css").write_text("body{color:red}\n", encoding="utf-8")
    run._cache.clear()
    s = run.summary(1)
    assert s["files"] == 0 and s["unseen"]["repos"] == ["themes/t/"] and s["hidden"] == 1
    assert board.decide(run) is None and wt.is_dir()                  # not "no changes", not cleared
    r = run.keep(1)
    assert r["ok"] and r["applied"] == [] and listing(repo) == before  # a keep never reaches into the other repository
    run.drop(1)
    assert (run.dir.parent / "trash" / f"{run.id}-1.files" / "themes" / "t" / "style.css").exists()


# --------------------------------------------------------------------------
# Runner processes: stop means stopped, a recycled pid is nobody's, nothing is left running
# --------------------------------------------------------------------------

def gone(pid, secs=8):
    end = time.time() + secs
    while time.time() < end:
        if not fleet._alive(pid):
            return True
        time.sleep(0.1)
    return False


@posix
def test_stop_works_in_the_first_instant_and_during_a_long_setup(project, mock_llm):
    repo, cfg, app = project
    seed(repo)
    script = [{"content": "", "tool_calls": [{"name": "write_file", "arguments": {"path": "late.txt", "content": "x"}}]}, "Done."]
    with mock_llm(script=script) as m:
        run = fleet.new_run([entry(m.url)], cwd=repo)
        run.start(1)
        st = fleet._read_json(run.dir / "1" / "state.json")
        assert st["pid"] and st["token"]                              # known before the child has said a word
        assert run.stop(1) and run.state(1)["status"] == "stopped" and gone(st["pid"])
        time.sleep(1.5)
        assert run.state(1)["status"] == "stopped" and not m.requests and not (run.worktree(1) / "late.txt").exists()
        run.drop_all()
        # a slow setup command (npm ci): the runner must look alive the whole time, and a stop from another
        # window (which has no handle on the process, only the state file) must end it and its setup command
        run = fleet.new_run([entry(m.url)], cwd=repo, setup="sleep 300")
        run.start(1)
        end = time.time() + 20
        while time.time() < end and "setup" not in (run.state(1).get("last") or ""):
            time.sleep(0.1)
        st = run.state(1)
        pid = st["pid"]
        old = dict(fleet._read_json(run.dir / "1" / "state.json"), heartbeat=time.time() - 60)
        assert fleet._runner_alive(old)                               # a silent minute, yet provably the same process
        kids = [p for p, _t in fleet._descendants(pid)]
        assert kids, "the setup command should be running"
        handle = fleet._procs.pop((str(run.dir), 1))                  # now we are "another window"
        assert run.stop(1) and run.state(1)["status"] == "stopped"
        handle.wait(timeout=10)
        assert gone(pid) and all(gone(k) for k in kids) and not m.requests
        run.drop_all()


@posix
def test_a_recycled_pid_is_never_signalled_and_never_looks_alive(project):
    repo, cfg, app = project
    seed(repo)
    run = finished_run(repo)
    stranger = subprocess.Popen(["sleep", "60"])                      # whoever was given the pid after a reboot
    try:
        for state in ({"token": "started-at-some-other-time", "heartbeat": time.time() - 30},      # provably not ours
                      {"heartbeat": time.time() - 7200}):                                        # no proof, long silent
            fleet._write_json(run.dir / "1" / "state.json", {"status": "working", "pid": stranger.pid, "started": time.time() - 7200, **state})
            assert run.state(1)["status"] == "lost" and not run.active()
            assert run.stop(1) is False
            time.sleep(0.3)
            assert stranger.poll() is None, "a process that is not ours was signalled"
        # the real thing, for contrast: same pid, the right start time
        fleet._write_json(run.dir / "1" / "state.json", {"status": "working", "pid": stranger.pid, "heartbeat": time.time() - 30,
                                                          "token": fleet._proc_token(stranger.pid)})
        assert run.state(1)["status"] == "working"
    finally:
        stranger.kill()
        stranger.wait()
    run.drop_all()


@posix
def test_what_a_runner_leaves_running_in_the_background_ends_with_it(project, mock_llm):
    repo, cfg, app = project
    seed(repo)
    from mock_server import per_conversation
    cmd = "sleep 300 > /dev/null 2>&1 & echo $! > bg.pid"
    script = per_conversation([{"content": "", "tool_calls": [{"name": "bash", "arguments": {"command": cmd}}]}, "Started it."])
    with mock_llm(script=script) as m:
        run = fleet.new_run([entry(m.url), entry(m.url)], cwd=repo)
        run.start(1)
        wait_for(run, ("done",), n=1)                                 # runner 1 finishes by itself
        pid1 = int((run.worktree(1) / "bg.pid").read_text())
        assert gone(pid1), "a background process outlived the runner that started it"
        run.start(2)
        end = time.time() + 30
        while time.time() < end and not (run.worktree(2) / "bg.pid").exists():
            time.sleep(0.1)
        run.stop(2)                                                   # runner 2 is stopped (or just finished): same result
        wait_for(run, ("done", "stopped"), n=2)
        assert gone(int((run.worktree(2) / "bg.pid").read_text()))
    run.drop_all()


def test_a_run_cut_off_while_its_copies_were_made_is_cleaned_up(project):
    repo, cfg, app = project
    seed(repo)
    run = fleet.new_run([{"task": "t", "provider": "local", "model": "m", "mode": "edits"}] * 2, cwd=repo)
    meta = dict(run.meta)
    assert meta["ready"] and "maker" not in meta and len(meta["copies"]) == 2
    copies = [Path(c["worktree"]) for c in meta["copies"]]
    # what is on disk when the window is closed between the first copy and the second
    shutil.rmtree(run.dir / "2")
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    meta.update(ready=False, maker={"pid": dead.pid, "token": "long-gone"})
    fleet._write_json(run.dir / "run.json", meta)
    assert all(c.is_dir() for c in copies) and "refs/chode/keep" in git(["for-each-ref"], repo)
    assert fleet.list_runs(repo) == []                                # found, and cleared: nothing in it was work
    assert not any(c.exists() for c in copies) and not any(fleet._insp(c).exists() for c in copies)
    assert "refs/chode/keep" not in git(["for-each-ref"], repo) and not run.dir.exists()
    # a run somebody is preparing right now is left alone
    run = fleet.new_run([{"task": "t", "provider": "local", "model": "m", "mode": "edits"}], cwd=repo)
    meta = dict(run.meta, ready=False, maker={"pid": os.getpid(), "token": fleet._proc_token(os.getpid())})
    fleet._write_json(run.dir / "run.json", meta)
    assert [r.id for r in fleet.list_runs(repo)] == [run.id] and run.worktree(1).is_dir()
    fleet._write_json(run.dir / "run.json", dict(meta, ready=True))
    fleet.Run(run.dir).drop_all()


def test_runs_clean_goes_on_when_one_copy_cannot_be_parked(project, capsys):
    repo, cfg, app = project
    seed(repo)
    run = finished_run(repo, 2)
    for n in (1, 2):
        (run.worktree(n) / "app.py").write_text(f"runner {n}\n", encoding="utf-8")
    trash = run.dir.parent / "trash"
    (trash / f"{run.id}-1.patch").mkdir(parents=True)                 # runner 1's patch can't be written there
    board.cmd_runs(cfg, ["clean", "--yes"], cwd=repo)
    out = capsys.readouterr().out
    assert "runner 1 was NOT dropped" in out and "removed 1 copy" in out
    assert run.worktree(1) is not None and run.worktree(2) is None and (trash / f"{run.id}-2.patch").is_file()


# --------------------------------------------------------------------------
# A runner's private settings stay private; a runner is one brain
# --------------------------------------------------------------------------

def test_a_runners_private_switches_never_reach_your_config_file(project, monkeypatch):
    repo, cfg, app = project
    from chode import config
    from chode.paths import CONFIG_FILE
    CONFIG_FILE.write_text(json.dumps({"mode": "yolo", "max_tokens": 4096}), encoding="utf-8")
    run_cfg = config.load_config(repo)
    run_cfg.update(provider="local", model="m", mode="edits", intro=False, fallbacks=False, plan_fallback=False)
    run_cfg["order"]["auto_backup_hours"] = 0
    run_cfg["publish"]["autocommit"] = False
    monkeypatch.setattr(config, "_runner_start", None)
    config.mark_runner(run_cfg)
    run_cfg["bash_allow"].append("npm test")                          # the human answered "always allow" to this runner
    config.save_config(run_cfg)
    saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    assert "npm test" in saved["bash_allow"] and saved["mode"] == "yolo" and saved["max_tokens"] == 4096
    assert not {"order", "publish", "fallbacks", "plan_fallback", "provider", "model", "intro"} & set(saved), saved
    monkeypatch.setattr(config, "_runner_start", None)
    fresh = config.load_config(repo)
    assert fresh["order"]["auto_backup_hours"] == config.DEFAULT_CONFIG["order"]["auto_backup_hours"]
    assert fresh["fallbacks"] == config.DEFAULT_CONFIG["fallbacks"] and "npm test" in fresh["bash_allow"]


def test_a_runner_whose_brain_fails_fails_instead_of_switching_brains(project, mock_llm):
    repo, cfg, app = project
    seed(repo)
    with mock_llm(script=["x"], fail_with=[500] * 12) as broken, mock_llm(script=["I am the other brain."]) as other:
        e = entry(broken.url, task="hello")
        # a run whose settings allow falling back to a second local server that is up and would answer
        e["overrides"].update(fallbacks=["lmstudio:mock-2"], base_urls={"local": broken.url, "lmstudio": other.url})
        run = fleet.new_run([e], cwd=repo)
        run.start_all()
        wait_for(run, ("failed", "done"))
        assert run.state(1)["status"] == "failed", "the runner quietly moved to another brain"
        assert broken.requests and not [r for r in other.requests if r.get("messages")]
    run.drop_all()
