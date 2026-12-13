"""The fleet's safety layer: snapshots that leave the repo alone, worktrees, and keep/undo that never
overwrite work the user did in the meantime. Real git, no network."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from chode import fleet

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")


def git(args, cwd, check=True):
    p = subprocess.run(["git"] + args, cwd=str(cwd), capture_output=True, text=True)
    assert not check or p.returncode == 0, p.stderr
    return p.stdout.strip()


def commit_all(repo, msg="work"):
    git(["add", "-A"], repo)
    git(["commit", "-q", "-m", msg], repo)


def seed(repo):
    (repo / "app.py").write_text("one\ntwo\nthree\nfour\nfive\n", encoding="utf-8")
    (repo / "sub").mkdir()
    (repo / "sub" / "util.py").write_text("x = 1\n", encoding="utf-8")
    (repo / ".gitignore").write_text("ignored.txt\n.env\n", encoding="utf-8")
    commit_all(repo, "init")


def wt_for(base, name="t"):
    path = fleet.WT_DIR / f"{name}-{os.urandom(3).hex()}"
    return path, fleet.add_copy(base, path, path.name)


def test_snapshot_leaves_the_repo_exactly_as_it_was(project):
    repo, cfg, app = project
    seed(repo)
    head = git(["rev-parse", "HEAD"], repo)
    assert fleet.snapshot(repo).commit == head                      # nothing uncommitted: runners start from HEAD
    (repo / "app.py").write_text("one\ntwo\nDIRTY\nfour\nfive\n", encoding="utf-8")
    (repo / "new.txt").write_text("untracked\n", encoding="utf-8")
    (repo / "ignored.txt").write_text("never snapshotted\n", encoding="utf-8")
    git(["add", "new.txt"], repo)                                    # something staged, too
    before = (git(["status", "--porcelain"], repo), (repo / ".git" / "index").read_bytes(), git(["branch", "-a"], repo),
              git(["stash", "list"], repo))
    base = fleet.snapshot(repo)
    after = (git(["status", "--porcelain"], repo), (repo / ".git" / "index").read_bytes(), git(["branch", "-a"], repo),
             git(["stash", "list"], repo))
    assert before == after and git(["rev-parse", "HEAD"], repo) == head
    assert base.commit != head and base.shadow is None and base.prefix == ""
    names = git(["ls-tree", "-r", "--name-only", base.commit], repo).split()
    assert "new.txt" in names and "ignored.txt" not in names
    assert "DIRTY" in git(["show", f"{base.commit}:app.py"], repo)    # the uncommitted edit is in the snapshot


def test_runner_work_is_seen_kept_and_undone(project):
    repo, cfg, app = project
    seed(repo)
    (repo / "notes.md").write_text("my uncommitted notes\n", encoding="utf-8")
    base = fleet.snapshot(repo)
    path, start = wt_for(base)
    assert start == path and (path / "notes.md").read_text(encoding="utf-8") == "my uncommitted notes\n"
    assert fleet.changes(base, path) == []
    (path / "app.py").write_text("one\ntwo\nthree\nfour\nfive\nsix\n", encoding="utf-8")
    (path / "made.py").write_text("print('hi')\n", encoding="utf-8")
    (path / "sub" / "util.py").unlink()
    git(["add", "made.py"], path)                                    # staged, unstaged, deleted: all count
    rows = {r["path"]: r for r in fleet.changes(base, path)}
    assert {p: r["status"] for p, r in rows.items()} == {"app.py": "M", "made.py": "A", "sub/util.py": "D"}
    assert rows["app.py"]["added"] == 1 and rows["sub/util.py"]["deleted"] == 1
    d = fleet.diff(base, path)
    assert "+six" in d and "made.py" in d and "+six" in fleet.diff(base, path, "app.py") and "made.py" not in fleet.diff(base, path, "app.py")
    status_before = git(["status", "--porcelain"], repo)
    undo = (repo.parent / f"undo-{repo.name}")
    r = fleet.keep(base, path, undo)
    assert r["ok"] and sorted(r["applied"]) == ["app.py", "made.py", "sub/util.py"] and not r["merged"]
    assert (repo / "app.py").read_text(encoding="utf-8").endswith("six\n") and (repo / "made.py").exists()
    assert not (repo / "sub" / "util.py").exists() and (repo / "notes.md").exists()
    assert all(x["state"] == "same" for x in fleet.plan_keep(base, path))        # keeping twice changes nothing
    u = fleet.undo_keep(base, undo)
    assert u["ok"] and sorted(u["restored"]) == ["app.py", "made.py", "sub/util.py"] and not u["skipped"]
    assert git(["status", "--porcelain"], repo) == status_before and not (repo / "made.py").exists()
    assert (repo / "sub" / "util.py").read_text(encoding="utf-8") == "x = 1\n"


def test_keep_merges_your_edits_or_writes_nothing(project):
    repo, cfg, app = project
    seed(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    (path / "app.py").write_text("one\ntwo\nthree\nfour\nFIVE by runner\n", encoding="utf-8")
    (path / "extra.py").write_text("extra\n", encoding="utf-8")
    # meanwhile the user edits a different line of the same file → merged, both edits survive
    (repo / "app.py").write_text("ONE by user\ntwo\nthree\nfour\nfive\n", encoding="utf-8")
    assert {x["path"]: x["state"] for x in fleet.plan_keep(base, path)} == {"app.py": "merge", "extra.py": "take"}
    r = fleet.keep(base, path, (repo.parent / f"undo-{repo.name}"))
    assert r["ok"] and r["merged"] == ["app.py"] and r["applied"] == ["extra.py"]
    assert (repo / "app.py").read_text(encoding="utf-8") == "ONE by user\ntwo\nthree\nfour\nFIVE by runner\n"
    u = fleet.undo_keep(base, (repo.parent / f"undo-{repo.name}"))
    assert (repo / "app.py").read_text(encoding="utf-8") == "ONE by user\ntwo\nthree\nfour\nfive\n" and not (repo / "extra.py").exists()
    # … but when both changed the same line, nothing at all is written (not even the files that were fine)
    (repo / "app.py").write_text("one\ntwo\nthree\nfour\nfive by USER\n", encoding="utf-8")
    r = fleet.keep(base, path, (repo.parent / f"undo2-{repo.name}"))
    assert not r["ok"] and r["conflicts"] == ["app.py"]
    assert (repo / "app.py").read_text(encoding="utf-8") == "one\ntwo\nthree\nfour\nfive by USER\n" and not (repo / "extra.py").exists()
    # a file the runner deleted but the user edited is a clash, never a silent delete
    path2, _ = wt_for(base)
    (path2 / "sub" / "util.py").unlink()
    (repo / "sub" / "util.py").write_text("x = 2  # user\n", encoding="utf-8")
    r = fleet.keep(base, path2, (repo.parent / f"undo3-{repo.name}"))
    assert not r["ok"] and r["conflicts"] == ["sub/util.py"] and (repo / "sub" / "util.py").exists()


def test_undo_leaves_files_you_edited_after_the_keep(project):
    repo, cfg, app = project
    seed(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    (path / "app.py").write_text("runner\n", encoding="utf-8")
    (path / "b.py").write_text("b\n", encoding="utf-8")
    assert fleet.keep(base, path, (repo.parent / f"undo-{repo.name}"))["ok"]
    (repo / "app.py").write_text("runner + my later edit\n", encoding="utf-8")
    u = fleet.undo_keep(base, (repo.parent / f"undo-{repo.name}"))
    assert u["skipped"] == ["app.py"] and u["restored"] == ["b.py"]
    assert (repo / "app.py").read_text(encoding="utf-8") == "runner + my later edit\n" and not (repo / "b.py").exists()


def test_a_failed_write_puts_everything_back(project, monkeypatch):
    repo, cfg, app = project
    seed(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    (path / "app.py").write_text("runner\n", encoding="utf-8")
    (path / "sub" / "util.py").write_text("x = 99\n", encoding="utf-8")
    real, calls = shutil.copy2, []

    def flaky(src, dst, **kw):
        if str(dst).startswith(str(repo)):
            calls.append(dst)
            if len(calls) == 2:
                raise PermissionError(13, "file is open in another program", str(dst))
        return real(src, dst, **kw)
    monkeypatch.setattr(fleet.shutil, "copy2", flaky)
    r = fleet.keep(base, path, (repo.parent / f"undo-{repo.name}"))
    monkeypatch.setattr(fleet.shutil, "copy2", real)
    assert not r["ok"] and "open in another program" in r["error"]
    assert (repo / "app.py").read_text(encoding="utf-8").startswith("one\n") and (repo / "sub" / "util.py").read_text(encoding="utf-8") == "x = 1\n"
    assert git(["status", "--porcelain"], repo) == ""


def test_a_plain_folder_never_gets_a_dot_git(tmp_path_factory, monkeypatch):
    folder = tmp_path_factory.mktemp("plain")
    monkeypatch.chdir(folder)
    (folder / "app.py").write_text("hello\n", encoding="utf-8")
    (folder / "node_modules").mkdir()
    (folder / "node_modules" / "big.js").write_text("x" * 1000, encoding="utf-8")
    (folder / ".env").write_text("KEY=secret\n", encoding="utf-8")
    base = fleet.snapshot(folder)
    assert base.shadow and base.shadow.is_dir() and fleet.FLEET_DIR in base.shadow.parents
    assert not (folder / ".git").exists()
    names = fleet._git(["ls-tree", "-r", "--name-only", base.commit], folder, git_dir=base.shadow).split()
    assert names == ["app.py"]                                       # no node_modules, no secrets in the snapshot
    path, _ = wt_for(base, "plain")
    assert (path / ".env").read_text(encoding="utf-8") == "KEY=secret\n"       # … but the runner still gets its .env
    (path / "app.py").write_text("hello\nworld\n", encoding="utf-8")
    (path / "new.py").write_text("n\n", encoding="utf-8")
    assert sorted(r["path"] for r in fleet.changes(base, path)) == ["app.py", "new.py"]
    r = fleet.keep(base, path, (folder.parent / f"undo-plain-{folder.name}"))
    assert r["ok"] and (folder / "new.py").exists() and (folder / "app.py").read_text(encoding="utf-8") == "hello\nworld\n"
    assert not (folder / ".git").exists()
    again = fleet.snapshot(folder)
    assert again.shadow == base.shadow and again.commit != base.commit
    assert fleet.snapshot(folder).commit == again.commit             # unchanged folder → same snapshot, no new commit
    assert fleet.undo_keep(base, (folder.parent / f"undo-plain-{folder.name}"))["ok"] and not (folder / "new.py").exists()


def test_a_repo_with_no_commits_and_a_subfolder_start(project):
    repo, cfg, app = project
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("a\n", encoding="utf-8")
    base = fleet.snapshot(repo / "pkg")                               # no commit yet, started from a subfolder
    assert base.root == repo.resolve() and base.prefix == "pkg"
    assert git(["rev-parse", "-q", "--verify", "HEAD"], repo, check=False) == ""        # HEAD is still unborn
    path, start = wt_for(base)
    assert start == path / "pkg" and (start / "a.py").exists()


def test_the_whole_home_folder_is_refused(monkeypatch, tmp_path_factory):
    home = Path(os.environ["HOME"])
    with pytest.raises(fleet.FleetError, match="home folder"):
        fleet.snapshot(home)
    big = tmp_path_factory.mktemp("big")
    monkeypatch.setattr(fleet, "PLAIN_MAX_FILES", 3)
    for i in range(5):
        (big / f"f{i}.txt").write_text("x", encoding="utf-8")
    with pytest.raises(fleet.FleetError, match="isn't a git repo"):
        fleet.snapshot(big)


def test_drop_parks_a_patch_and_only_removes_chodes_own_folders(project):
    repo, cfg, app = project
    seed(repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    assert git(["branch", "--list"], repo).split() == ["*", "main"]               # a runner never adds a branch …
    assert f"refs/chode/keep/{path.name}" in git(["for-each-ref", "--format=%(refname)"], repo)   # … only a hidden ref
    (path / "app.py").write_text("changed by a runner that gets dropped\n", encoding="utf-8")
    (path / "bin.dat").write_bytes(bytes(range(256)) * 4)
    patch = fleet.FLEET_DIR / "x" / "trash" / "r-1.patch"
    assert fleet.park(base, path, patch) and patch.stat().st_size > 0
    assert fleet.remove_copy(base, path, path.name) and not path.exists()
    assert "refs/chode" not in git(["for-each-ref", "--format=%(refname)"], repo) and git(["worktree", "list"], repo).count("\n") == 0
    git(["apply", str(patch)], repo)                                 # the parked diff brings the work back
    assert (repo / "bin.dat").read_bytes() == bytes(range(256)) * 4 and "dropped" in (repo / "app.py").read_text(encoding="utf-8")
    with pytest.raises(fleet.FleetError, match="not one of CHODE's copies"):
        fleet.remove_copy(base, repo, "main")                        # never the user's own folder
    assert (repo / "app.py").exists() and "main" in git(["branch"], repo)
    clean, _ = wt_for(base)
    assert fleet.park(base, clean, patch.with_name("none.patch")) is False


def test_chodes_own_scratch_files_never_count_as_changes(project):
    repo, cfg, app = project
    seed(repo)
    (repo / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    (repo / ".chode").mkdir()
    (repo / ".chode" / "index.json").write_text("{}", encoding="utf-8")
    (repo / ".chode" / "hooks.json").write_text("{}", encoding="utf-8")
    base = fleet.snapshot(repo)
    names = git(["ls-tree", "-r", "--name-only", base.commit], repo).split()
    assert ".chode/hooks.json" in names and ".chode/index.json" not in names and ".env" not in names
    path, _ = wt_for(base)
    assert (path / ".env").exists()                                  # ignored, but the runner needs it
    (path / ".chode" / "index.json").write_text('{"big": "index"}', encoding="utf-8")
    assert fleet.changes(base, path) == [] and fleet.plan_keep(base, path) == []


def test_windows_line_endings_survive_a_keep(project):
    """core.autocrlf=true is the Windows default: files are CRLF on disk and LF inside git."""
    repo, cfg, app = project
    git(["config", "core.autocrlf", "true"], repo)
    (repo / "win.txt").write_bytes(b"one\r\ntwo\r\nthree\r\nfour\r\n")
    commit_all(repo, "crlf")
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    assert (path / "win.txt").read_bytes() == b"one\r\ntwo\r\nthree\r\nfour\r\n"
    (path / "win.txt").write_bytes(b"one\r\ntwo\r\nthree\r\nFOUR\r\n")
    assert [r["path"] for r in fleet.changes(base, path)] == ["win.txt"]
    assert fleet.keep(base, path, (repo.parent / f"undo-{repo.name}"))["ok"]
    assert (repo / "win.txt").read_bytes() == b"one\r\ntwo\r\nthree\r\nFOUR\r\n"
    fleet.undo_keep(base, (repo.parent / f"undo-{repo.name}"))
    (repo / "win.txt").write_bytes(b"ONE\r\ntwo\r\nthree\r\nfour\r\n")        # the user edits too → merged, still CRLF
    r = fleet.keep(base, path, (repo.parent / f"undo-{repo.name}"))
    assert r["ok"] and r["merged"] == ["win.txt"]
    assert (repo / "win.txt").read_bytes() == b"ONE\r\ntwo\r\nthree\r\nFOUR\r\n"


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_binary_files_and_the_executable_bit(project):
    repo, cfg, app = project
    seed(repo)
    (repo / "run.sh").write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
    (repo / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(64))
    commit_all(repo, "more")
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    os.chmod(path / "run.sh", 0o755)
    (path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(64)))
    rows = {r["path"]: r for r in fleet.changes(base, path)}
    assert rows["logo.png"]["binary"] and "run.sh" in rows
    assert fleet.keep(base, path, (repo.parent / f"undo-{repo.name}"))["ok"]
    assert os.access(repo / "run.sh", os.X_OK) and (repo / "logo.png").read_bytes().endswith(bytes(range(64)))
    (repo / "logo.png").write_bytes(b"user's own new logo")           # both changed a binary → clash, nothing written
    (path / "logo.png").write_bytes(b"runner's second logo")
    r = fleet.keep(base, path, (repo.parent / f"undo2-{repo.name}"))
    assert not r["ok"] and r["conflicts"] == ["logo.png"] and (repo / "logo.png").read_bytes() == b"user's own new logo"


# --------------------------------------------------------------------------
# Runners: real child processes against the scripted model
# --------------------------------------------------------------------------

def wait_for(run, want, n=None, secs=60):
    import time
    end = time.time() + secs
    while time.time() < end:
        sts = [run.state(i)["status"] for i in ([n] if n else run.numbers())]
        if all(s in want for s in sts):
            return sts
        time.sleep(0.2)
    logs = "\n".join((run.dir / str(i) / "log.txt").read_text(errors="replace")[-1500:] for i in run.numbers())
    raise AssertionError(f"runners never reached {want}: {[run.state(i) for i in run.numbers()]}\n{logs}")


def entry(url, task="make hello", mode="yolo", **kw):
    over = {"base_urls": {"local": url}, "fallbacks": False, "retries": 0, "plan_fallback": False,
            "rag": {"auto_index": False}, "memory": {"auto_reflect": False}, "conscience": {"reflect": False}}
    return {"task": task, "provider": "local", "model": "mock-1", "mode": mode, "overrides": over, **kw}


def test_two_runners_work_in_parallel_without_touching_the_project(project, mock_llm):
    repo, cfg, app = project
    seed(repo)
    from mock_server import per_conversation
    script = per_conversation([{"content": "Creating the file.", "tool_calls": [{"name": "write_file", "arguments": {"path": "hello.txt", "content": "hi from a runner\n"}}]},
                               "Done. Created hello.txt."])
    with mock_llm(script=script) as m:
        run = fleet.new_run([entry(m.url), entry(m.url, hint="Take the simplest approach.")], cwd=repo)
        assert run.numbers() == [1, 2] and [s["status"] for s in run.summaries()] == ["queued", "queued"]
        run.start_all()
        wait_for(run, ("done",))
    assert not (repo / "hello.txt").exists() and git(["status", "--porcelain"], repo) == ""      # the project is untouched
    for n in (1, 2):
        s = run.summary(n)
        assert s["status"] == "done" and s["files"] == 1 and s["added"] == 1 and s["final"].startswith("Done.")
        assert s["provider"] == "local" and s["model"] == "mock-1" and s["tokens_in"] > 0 and s["elapsed"] >= 0
        kinds = [e["kind"] for e in run.events(n)[0]]
        assert kinds[0] == "user" and "tool_start" in kinds and "tool_result" in kinds and kinds[-1] == "end"
        assert "hi from a runner" in run.diff(n) and (run.worktree(n) / "hello.txt").exists()
    assert any("simplest approach" in str(r["messages"]) for r in m.requests)
    assert any("private copy of the project" in str(r["messages"]) for r in m.requests)
    evs, off = run.events(1)
    assert run.events(1, off) == ([], off)                            # nothing new past the end
    r = run.keep(2)
    assert r["ok"] and (repo / "hello.txt").read_text(encoding="utf-8") == "hi from a runner\n" and run.summary(2)["kept"]
    with pytest.raises(fleet.FleetError, match="already kept"):
        run.keep(1)
    assert run.undo()["ok"] and not (repo / "hello.txt").exists() and not fleet.Run(run.dir).meta["kept"]
    parked = run.drop(1)
    assert parked and Path(parked).exists() and run.worktree(1) is None and run.summary(1)["gone"]
    assert f"refs/chode/keep/{run.id}-1" not in git(["for-each-ref", "--format=%(refname)"], repo)
    assert [r.id for r in fleet.list_runs(repo)] == [run.id] and fleet.find_run(repo).id == run.id
    run.drop_all()
    assert "refs/chode" not in git(["for-each-ref", "--format=%(refname)"], repo) and git(["branch", "--list"], repo).split() == ["*", "main"]


def test_a_runner_asks_before_it_acts_and_waits_for_the_answer(project, mock_llm):
    repo, cfg, app = project
    seed(repo)
    script = [{"content": "", "tool_calls": [{"name": "bash", "arguments": {"command": "echo ran > ran.txt"}}]},
              {"content": "", "tool_calls": [{"name": "bash", "arguments": {"command": "echo second > second.txt"}}]},
              "All done."]
    with mock_llm(script=script) as m:
        run = fleet.new_run([entry(m.url, task="run it", mode="ask")], cwd=repo)
        run.start_all()
        wait_for(run, ("waiting",))
        s = run.summary(1)
        assert s["waiting"]["kind"] == "permission" and "bash" in s["waiting"]["summary"]
        ev = [e for e in run.events(1)[0] if e["kind"] == "permission"][-1]
        assert ev["name"] == "bash" and "echo ran" in ev["describe"] and ev["id"] == s["waiting"]["id"]
        assert not run.answer(1, "../../evil", "y")                   # an answer id is hex, never a path
        assert run.answer(1, ev["id"], "y")
        wait_for(run, ("waiting",))                                   # … and it asks again for the next command
        import time
        for _ in range(50):
            ev2 = [e for e in run.events(1)[0] if e["kind"] == "permission"][-1]
            if ev2["id"] != ev["id"]:
                break
            time.sleep(0.1)
        assert ev2["id"] != ev["id"] and (run.worktree(1) / "ran.txt").exists()
        run.answer(1, ev2["id"], "n")
        wait_for(run, ("done",))
    assert not (run.worktree(1) / "second.txt").exists()
    assert any(e["kind"] == "tool_denied" for e in run.events(1)[0])
    run.drop_all()


def test_stop_tell_and_a_failing_model(project, mock_llm):
    repo, cfg, app = project
    seed(repo)
    slow = [{"content": "", "tool_calls": [{"name": "bash", "arguments": {"command": "sleep 30"}}]}, "never reached"]
    with mock_llm(script=slow) as m:
        run = fleet.new_run([entry(m.url, task="sleep")], cwd=repo)
        run.start_all()
        import time
        for _ in range(100):
            if any(e["kind"] == "tool_start" for e in run.events(1)[0]):
                break
            time.sleep(0.1)
        t0 = time.time()
        assert run.stop(1) and time.time() - t0 < 10
        assert run.state(1)["status"] == "stopped" and not run.stop(1)
    with mock_llm(script=[{"content": "", "tool_calls": [{"name": "write_file", "arguments": {"path": "more.txt", "content": "follow-up\n"}}]}, "Added more.txt."]) as m:
        sp = run.spec(1)
        sp["overrides"]["base_urls"]["local"] = m.url
        fleet._write_json(run.dir / "1" / "spec.json", sp)
        assert run.tell(1, "also add more.txt")
        wait_for(run, ("done",))
        assert (run.worktree(1) / "more.txt").exists() and run.summary(1)["final"].startswith("Added")
        sent = str(m.requests[0]["messages"])
        assert "also add more.txt" in sent and "sleep" in sent        # the follow-up continues the same conversation
        assert "private copy of the project" not in m.requests[0]["messages"][-1]["content"]
    run.drop_all()
    with mock_llm(script=["x"], fail_with=[401, 401, 401, 401]) as m:
        run = fleet.new_run([entry(m.url, task="will fail")], cwd=repo)
        run.start_all()
        wait_for(run, ("failed",))
        assert "401" in run.summary(1)["error"] or "auth" in run.summary(1)["error"].lower()
    run.drop_all()
    monkey = os.environ.copy()
    try:
        os.environ["CHODE_FLEET_RUNNER"] = "1"
        with pytest.raises(fleet.FleetError, match="can't start runners"):
            fleet.new_run([{"task": "x"}], cwd=repo)
    finally:
        os.environ.clear()
        os.environ.update(monkey)


def test_a_runner_has_its_own_git_and_cannot_reach_into_yours(project):
    """Worktrees share one stash, one set of branches and one config. A runner's copy shares nothing."""
    repo, cfg, app = project
    seed(repo)
    (repo / "wip.txt").write_text("my half-finished idea\n", encoding="utf-8")
    git(["add", "wip.txt"], repo)
    git(["stash", "-q"], repo)                                       # the user has a stash …
    git(["config", "core.autocrlf", "input"], repo)
    refs_before = git(["for-each-ref"], repo)
    objects_before = git(["count-objects", "-v"], repo)
    base = fleet.snapshot(repo)
    path, _ = wt_for(base)
    assert git(["stash", "list"], path) == ""                        # … the runner cannot see it, pop it or clear it
    (path / "app.py").write_text("runner edit\n", encoding="utf-8")
    git(["stash", "-q"], path)
    git(["stash", "clear"], path)
    git(["branch", "-q", "experiment"], path)
    git(["config", "user.name", "someone else"], path)
    (path / "app.py").write_text("runner edit, committed\n", encoding="utf-8")
    git(["add", "-A"], path)
    git(["commit", "-q", "-m", "runner commit"], path)
    assert subprocess.run(["git", "push"], cwd=path, capture_output=True).returncode != 0   # nowhere to push to
    assert git(["remote"], path) == "" and git(["config", "core.autocrlf"], path) == "input"
    assert len(git(["stash", "list"], repo).splitlines()) == 1 and git(["config", "user.name"], repo) == "tester"
    assert git(["branch", "--list"], repo).split() == ["*", "main"]
    assert git(["count-objects", "-v"], repo) == objects_before      # nothing the runner wrote landed in your repo
    assert [r["path"] for r in fleet.changes(base, path)] == ["app.py"] and "committed" in fleet.diff(base, path)
    assert git(["log", "--oneline"], path).count("\n") >= 1         # … yet it still sees the project's history
    fleet.remove_copy(base, path, path.name)
    assert git(["for-each-ref"], repo) == refs_before and git(["fsck", "--no-dangling"], repo, check=False) == ""
    git(["stash", "pop", "-q"], repo)
    assert (repo / "wip.txt").read_text(encoding="utf-8") == "my half-finished idea\n"


def test_an_edit_made_right_after_the_copy_is_never_missed(project):
    """Same size, same second as the checkout: git's stat cache alone cannot tell the file changed."""
    repo, cfg, app = project
    seed(repo)
    base = fleet.snapshot(repo)
    for i in range(4):
        path, _ = wt_for(base)
        (path / "app.py").write_text("ONE\ntwo\nthree\nfour\nfive\n", encoding="utf-8")      # same length as before
        assert [r["path"] for r in fleet.changes(base, path)] == ["app.py"], f"copy {i}: the edit was not seen"
    (repo / "sub" / "util.py").write_text("x = 7\n", encoding="utf-8")       # … and the same for the user's own edits
    assert "x = 7" in git(["show", f"{fleet.snapshot(repo).commit}:sub/util.py"], repo)


def test_an_ignored_chode_folder_does_not_hide_a_runners_work(project, mock_llm):
    """Found with a real subscription: CHODE's own search index adds `.chode/` to .gitignore, and git then refused
    the snapshot outright. The board read that as "no changes" and cleared the runners away."""
    from mock_server import per_conversation
    repo, cfg, app = project
    seed(repo)
    (repo / ".gitignore").write_text("ignored.txt\n.env\n# chode local state\n.chode/\n", encoding="utf-8")
    (repo / ".chode").mkdir()
    (repo / ".chode" / "index.json").write_text("{}", encoding="utf-8")
    (repo / ".chode" / "hooks.json").write_text("{}", encoding="utf-8")
    commit_all(repo, "ignore chode state")
    base = fleet.snapshot(repo)                                      # this used to raise
    path, _ = wt_for(base)
    assert (path / ".chode" / "hooks.json").exists() and not (path / ".chode" / "index.json").exists()
    (path / ".chode" / "index.json").write_text('{"built": 1}', encoding="utf-8")
    (path / "app.py").write_text("changed\n", encoding="utf-8")
    assert [r["path"] for r in fleet.changes(base, path)] == ["app.py"]
    # the whole way through, with the search index switched ON in the runner (as it is for real users)
    script = per_conversation([{"content": "", "tool_calls": [{"name": "search_codebase", "arguments": {"query": "one two"}}]},
                               {"content": "", "tool_calls": [{"name": "write_file", "arguments": {"path": "found.txt", "content": "ok\n"}}]}, "Done."])
    with mock_llm(script=script) as m:
        e = entry(m.url)
        e["overrides"]["rag"] = {"auto_index": True}
        run = fleet.new_run([e], cwd=repo)
        run.start_all()
        wait_for(run, ("done",))
    s = run.summary(1)
    assert s["files"] == 1 and not s["unread"] and [r["path"] for r in run.changes(1)] == ["found.txt"]
    assert (run.worktree(1) / ".gitignore").read_bytes() == (repo / ".gitignore").read_bytes()    # the runner's CHODE left it alone
    run.drop_all()


def test_a_runner_whose_changes_cannot_be_read_is_never_cleared_away(project, monkeypatch):
    from chode import board
    repo, cfg, app = project
    seed(repo)
    run = fleet.new_run([{"task": "x", "provider": "local", "model": "m", "mode": "edits"}], cwd=repo)
    fleet._write_json(run.dir / "1" / "state.json", {"status": "done", "started": 1, "ended": 2, "heartbeat": 2})
    (run.worktree(1) / "work.txt").write_text("precious\n", encoding="utf-8")
    real = fleet._tree

    def broken(cwd, *a, **kw):
        if str(cwd).startswith(str(fleet.WT_DIR)):
            raise fleet.FleetError("git add failed: disk full")
        return real(cwd, *a, **kw)
    monkeypatch.setattr(fleet, "_tree", broken)
    s = run.summary(1)
    assert s["unread"] and "disk full" in s["unread"] and s["files"] == 0
    assert any("could not read its changes" in ln for ln in board.table(run, board.rows_of(run), width=200))
    with pytest.raises(fleet.FleetError, match="NOT dropped"):
        run.drop(1)
    assert run.drop_all() == [] and run.undropped and (run.worktree(1) / "work.txt").exists()
    assert any("NOT dropped" in ln for ln in board.drop(run, "all")) and run.worktree(1)
    assert board.decide(run) is None and (run.worktree(1) / "work.txt").read_text(encoding="utf-8") == "precious\n"
    monkeypatch.setattr(fleet, "_tree", real)
    assert run.summary(1)["files"] == 1 and run.drop(1)              # readable again → parked, then dropped
